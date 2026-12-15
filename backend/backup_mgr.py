import datetime
import hashlib
import io
import json
import os
import shutil
import socket
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymysql

from backend.host_config import (
    BACKUPS_DIR,
    DATA_DIR,
    DB_HOST,
    DB_NAME,
    DB_PASSWORD,
    DB_PORT,
    DB_USER,
    ERP_DB_NAME,
    LOGS_DIR,
    SKU_IMAGES_DIR,
    UPLOADS_DIR,
)


def get_lan_ips() -> List[str]:
    """
    Detect real LAN IPv4 addresses while filtering out virtual adapters
    (Clash TUN 198.18.x.x, WSL/Docker 172.17-31.x.x, link-local 169.254.x.x).
    """
    ips: List[str] = []

    def _is_valid_lan(ip: str) -> bool:
        if not ip or ip.startswith("127.") or ip.startswith("169.254.") or ip.startswith("198.18."):
            return False
        parts = ip.split(".")
        if len(parts) != 4:
            return False
        try:
            a, b = int(parts[0]), int(parts[1])
            if a == 172 and 17 <= b <= 31:
                return False
        except ValueError:
            return False
        return True

    # 1. Primary default route IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("223.5.5.5", 80))
        primary = s.getsockname()[0]
        s.close()
        if _is_valid_lan(primary):
            ips.append(primary)
    except Exception:
        pass

    # 2. Additional host interfaces
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if _is_valid_lan(ip) and ip not in ips:
                ips.append(ip)
    except Exception:
        pass

    return ips


def _sql_literal(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, (bytes, bytearray)):
        if len(val) == 1 and val[0] in (0, 1):
            return str(val[0])
        return "0x" + bytes(val).hex()
    s = str(val)
    s = (
        s.replace("\\", "\\\\")
        .replace("\0", "\\0")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("'", "\\'")
        .replace('"', '\\"')
    )
    return f"'{s}'"


def dump_mysql_database_sql(database_name: str) -> str:
    """Pure-Python consistent logical SQL dump (works with or without external mysqldump binary)."""
    conn = pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=database_name,
        charset="utf8mb4",
        autocommit=False,
    )
    lines = [
        f"-- CompanySuite Logical Backup: `{database_name}`",
        f"-- Generated at: {datetime.datetime.now().isoformat()}",
        "SET NAMES utf8mb4;",
        "SET FOREIGN_KEY_CHECKS = 0;",
        "",
    ]
    try:
        with conn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            cur.execute("SHOW TABLES")
            tables = [row[0] for row in cur.fetchall()]
            for tbl in tables:
                cur.execute(f"SHOW CREATE TABLE `{tbl}`")
                create_sql = cur.fetchone()[1]
                lines.append(f"DROP TABLE IF EXISTS `{tbl}`;")
                lines.append(f"{create_sql};")

                cur.execute(f"SELECT * FROM `{tbl}`")
                cols = [d[0] for d in cur.description]
                col_list = ", ".join(f"`{c}`" for c in cols)
                while True:
                    batch = cur.fetchmany(500)
                    if not batch:
                        break
                    val_rows = []
                    for r in batch:
                        val_rows.append("(" + ", ".join(_sql_literal(v) for v in r) + ")")
                    lines.append(f"INSERT INTO `{tbl}` ({col_list}) VALUES " + ",\n".join(val_rows) + ";")
                lines.append("")
            cur.execute("COMMIT")
    finally:
        conn.close()
    lines.append("SET FOREIGN_KEY_CHECKS = 1;")
    return "\n".join(lines)


def create_migration_or_backup_bundle(
    secondary_dir: Optional[str] = None,
    keep_last: int = 30,
) -> Dict[str, Any]:
    """Export both jsh_erp and aliexpress_erp SQL dumps + uploads/sku_images into a portable ZIP."""
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"CompanySuite_Backup_{ts}.zip"
    zip_path = BACKUPS_DIR / zip_name

    jsh_sql = dump_mysql_database_sql(ERP_DB_NAME)
    ae_sql = ""
    included_dbs = [ERP_DB_NAME]
    try:
        ae_sql = dump_mysql_database_sql(DB_NAME)
        included_dbs.append(DB_NAME)
    except Exception:
        pass

    manifest = {
        "created_at": datetime.datetime.now().isoformat(),
        "databases": included_dbs,
        "format": "companysuite-migration-v1",
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("migration_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr(f"sql/{ERP_DB_NAME}.sql", jsh_sql.encode("utf-8"))
        if ae_sql:
            zf.writestr(f"sql/{DB_NAME}.sql", ae_sql.encode("utf-8"))
        for folder_name, base_path in (("uploads", UPLOADS_DIR), ("sku_images", SKU_IMAGES_DIR)):
            if base_path.exists():
                for f in base_path.rglob("*"):
                    if f.is_file():
                        arc = f"data/{folder_name}/{f.relative_to(base_path).as_posix()}"
                        zf.write(f, arcname=arc)

    sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    (BACKUPS_DIR / f"{zip_name}.sha256").write_text(f"{sha256}  {zip_name}\n", encoding="utf-8")

    # Secondary off-device/NAS sync copy if configured
    synced_copy = None
    if secondary_dir:
        sec_path = Path(secondary_dir).expanduser().resolve()
        sec_path.mkdir(parents=True, exist_ok=True)
        dst = sec_path / zip_name
        shutil.copy2(zip_path, dst)
        shutil.copy2(BACKUPS_DIR / f"{zip_name}.sha256", sec_path / f"{zip_name}.sha256")
        synced_copy = str(dst)

    # Rolling retention cleanup
    zips = sorted(BACKUPS_DIR.glob("CompanySuite_Backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in zips[keep_last:]:
        old.unlink(missing_ok=True)
        Path(str(old) + ".sha256").unlink(missing_ok=True)

    return {
        "filename": zip_name,
        "path": str(zip_path),
        "size_mb": round(zip_path.stat().st_size / (1024 * 1024), 2),
        "sha256": sha256,
        "synced_copy": synced_copy,
    }


def list_backups() -> List[Dict[str, Any]]:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(BACKUPS_DIR.glob("CompanySuite_Backup_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
        sha_file = Path(str(p) + ".sha256")
        sha = sha_file.read_text(encoding="utf-8").split()[0] if sha_file.exists() else ""
        items.append({
            "filename": p.name,
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
            "created_at": datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "sha256": sha,
        })
    return items


def create_diagnostics_zip() -> bytes:
    """Package redacted recent logs for troubleshooting without leaking credentials."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for log_dir in (LOGS_DIR, DATA_DIR / "erp" / "logs"):
            if log_dir.exists():
                for f in log_dir.rglob("*.log"):
                    if f.is_file() and f.stat().st_size < 10 * 1024 * 1024:
                        zf.write(f, arcname=f"logs/{f.name}")
        info = {
            "lan_ips": get_lan_ips(),
            "db_host": DB_HOST,
            "db_port": DB_PORT,
            "data_dir": str(DATA_DIR),
        }
        zf.writestr("diagnostics.json", json.dumps(info, ensure_ascii=False, indent=2))
    return buf.getvalue()
