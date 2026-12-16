"""
CompanySuite 企业级进销存与跨境财务一体化平台 — 商业桌面总控启动器
特性：
1. 单实例互斥锁 + Edge WebView2 运行时检测 + 禁用开发者工具 (debug=False)
2. Windows DPAPI 本地凭证托管（动态数据库密码 / 内部通信秘钥 / 字节码解密口令）
3. 自动托管 便携 MariaDB -> ClassFinal 加密 jshERP -> FastAPI 统一网关
4. 逆序优雅停机：先停网关与 Java，再执行 mysqladmin shutdown 刷盘防坏库
"""

import atexit
import base64
import ctypes
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

def _apply_build_profile():
    """Load bundled build_profile.json (created by build_desktop.py --env dev|prd) before resolving env/paths."""
    candidates = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS).resolve() / "build_profile.json")
    if getattr(sys, "frozen", False):
        exe_parent = Path(sys.executable).resolve().parent
        candidates.append(exe_parent / "build_profile.json")
        candidates.append(exe_parent / "_internal" / "build_profile.json")
    candidates.append(Path(__file__).resolve().parent / "build_profile.json")
    for pf in candidates:
        if pf.exists():
            try:
                cfg = json.loads(pf.read_text(encoding="utf-8"))
                if isinstance(cfg, dict):
                    if cfg.get("app_env") in ("dev", "prd"):
                        os.environ.setdefault("APP_ENV", cfg["app_env"])
                    if cfg.get("data_dir_name"):
                        os.environ.setdefault("CS_DATA_DIR_NAME", str(cfg["data_dir_name"]).strip())
                    if cfg.get("cs_public_url"):
                        os.environ.setdefault("CS_PUBLIC_URL", str(cfg["cs_public_url"]).strip())
                    if cfg.get("ae_public_url"):
                        os.environ.setdefault("AE_PUBLIC_URL", str(cfg["ae_public_url"]).strip())
                break
            except Exception:
                pass


_apply_build_profile()
os.environ["AE_DESKTOP_MODE"] = "1"
os.environ.setdefault("APP_MODE", "desktop")
os.environ.setdefault("APP_ENV", "prd")


def _resolve_user_data_dir() -> Path:
    override = (
        os.environ.get("COMPANY_SUITE_DATA_DIR", "").strip()
        or os.environ.get("AE_DATA_DIR", "").strip()
    )
    if override:
        target = Path(override).expanduser().resolve()
    else:
        _app_base = Path(os.environ.get("APPDATA", Path.home())) if os.name == "nt" else Path.home()
        folder = os.environ.get("CS_DATA_DIR_NAME", "").strip() or (
            "CompanySuite-dev" if os.environ.get("APP_ENV", "prd").strip().lower() == "dev" else "CompanySuite"
        )
        target = (_app_base / folder).resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target


USER_DATA_DIR = _resolve_user_data_dir()
os.environ.setdefault("COMPANY_SUITE_DATA_DIR", str(USER_DATA_DIR))


def _ensure_stdio_streams():
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = USER_DATA_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = open(log_dir / "desktop.log", "w", encoding="utf-8", buffering=1)
    except Exception:
        log_file = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


_ensure_stdio_streams()

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

if hasattr(sys, "_MEIPASS"):
    RESOURCE_DIR = Path(sys._MEIPASS).resolve()
elif getattr(sys, "frozen", False):
    RESOURCE_DIR = Path(sys.executable).resolve().parent
else:
    RESOURCE_DIR = BASE_DIR

APP_DISPLAY_NAME = "景芯智ERP 企业进销存与跨境财务一体平台"
WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_DOWNLOAD_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
_SINGLE_INSTANCE_MUTEX = None
_CHILD_PROCS: list[subprocess.Popen] = []
_MARIADB_CTX: dict = {}


def show_windows_alert(title: str, message: str, flags: int = 0x10) -> int:
    if sys.platform == "win32":
        try:
            return int(ctypes.windll.user32.MessageBoxW(0, message, title, flags))
        except Exception:
            pass
    print(f"[{title}] {message}", file=sys.stderr)
    return 1


def acquire_single_instance_mutex() -> bool:
    global _SINGLE_INSTANCE_MUTEX
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        env_tag = os.environ.get("APP_ENV", "prd").strip().lower() or "prd"
        handle = kernel32.CreateMutexW(None, False, f"Local\\CompanySuite_Desktop_{env_tag}_SingleInstance")
        last_err = kernel32.GetLastError()
        _SINGLE_INSTANCE_MUTEX = handle
        if last_err == 183:
            return False
    except Exception:
        pass
    return True


def is_webview2_installed() -> bool:
    if sys.platform != "win32":
        return True
    import winreg
    reg_targets = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
    ]
    for root, subkey in reg_targets:
        try:
            with winreg.OpenKey(root, subkey) as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
                if str(pv or "").strip():
                    return True
        except OSError:
            continue
    return False


def _dpapi_protect(raw: bytes) -> bytes:
    if sys.platform != "win32":
        return base64.b64encode(raw)

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    in_buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    in_blob = DATA_BLOB(len(raw), in_buf)
    out_blob = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise RuntimeError("DPAPI protect failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(enc: bytes) -> bytes:
    if sys.platform != "win32":
        return base64.b64decode(enc)

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    in_buf = (ctypes.c_ubyte * len(enc)).from_buffer_copy(enc)
    in_blob = DATA_BLOB(len(enc), in_buf)
    out_blob = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise RuntimeError("DPAPI unprotect failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def load_or_create_local_secrets() -> dict:
    """Persist machine-bound DB & internal bridge secrets via Windows DPAPI."""
    secret_file = USER_DATA_DIR / ".secrets.dpapi"
    if secret_file.exists():
        try:
            raw = _dpapi_unprotect(secret_file.read_bytes())
            return json.loads(raw.decode("utf-8"))
        except Exception:
            pass
    data = {
        "db_password": os.environ.get("AE_DB_PASSWORD", "123456"),
        "internal_secret": secrets.token_hex(24),
    }
    try:
        secret_file.write_bytes(_dpapi_protect(json.dumps(data).encode("utf-8")))
    except Exception:
        pass
    return data


def find_free_port(preferred: int, host: str = "127.0.0.1") -> int:
    candidates = [preferred, 8080, 8088, 18000, 0] if preferred == 8000 else [preferred, preferred + 1, preferred + 2, 0]
    for p in candidates:
        if p > 0:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.1)
                    if probe.connect_ex(("127.0.0.1", p)) == 0:
                        continue
            except OSError:
                pass
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                s.bind((host, p))
                return int(s.getsockname()[1])
        except OSError:
            continue
    return preferred


def _popen_hidden(cmd: list, cwd: Path, env: dict, log_path: Path | None = None) -> subprocess.Popen:
    kwargs = {}
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = si
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    out_stream = subprocess.DEVNULL
    err_stream = subprocess.DEVNULL
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        out_f = open(log_path, "w", encoding="utf-8", errors="replace", buffering=1)
        out_stream = out_f
        err_stream = subprocess.STDOUT
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=out_stream,
        stderr=err_stream,
        **kwargs,
    )
    _CHILD_PROCS.append(proc)
    return proc


def _resolve_runtime_dir(rel: str) -> Path | None:
    for base in (Path(sys.executable).resolve().parent, RESOURCE_DIR, BASE_DIR):
        cand = base / rel
        if cand.exists():
            return cand
    return None


def start_portable_mariadb(db_port: int, db_password: str) -> bool:
    """Start bundled portable MariaDB if present; return False if using external local MySQL/MariaDB."""
    mariadb_dir = _resolve_runtime_dir("runtime/mariadb")
    if not mariadb_dir:
        return False

    mysqld = mariadb_dir / "bin" / "mysqld.exe"
    install_db = mariadb_dir / "bin" / "mariadb-install-db.exe"
    mysql_cli = mariadb_dir / "bin" / "mysql.exe"
    mysqladmin = mariadb_dir / "bin" / "mysqladmin.exe"
    if not mysqld.exists():
        return False

    db_data_dir = USER_DATA_DIR / "mysql"
    db_tmp_dir = USER_DATA_DIR / "mysql_tmp"
    first_init = not (db_data_dir / "mysql").exists()
    need_erp_schema = not (db_data_dir / "jsh_erp").exists()
    db_data_dir.mkdir(parents=True, exist_ok=True)
    db_tmp_dir.mkdir(parents=True, exist_ok=True)

    if first_init and install_db.exists():
        subprocess.run(
            [str(install_db), f"--datadir={db_data_dir}"],
            cwd=str(mariadb_dir),
            check=True,
        )

    my_ini = USER_DATA_DIR / "my_desktop.ini"
    my_ini.write_text(
        f"""[mysqld]
port={db_port}
bind-address=127.0.0.1
datadir={db_data_dir.as_posix()}
tmpdir={db_tmp_dir.as_posix()}
character-set-server=utf8mb4
collation-server=utf8mb4_general_ci
innodb_buffer_pool_size=128M
innodb_flush_log_at_trx_commit=1
max_connections=80
skip-name-resolve
""",
        encoding="utf-8",
    )

    _popen_hidden([str(mysqld), f"--defaults-file={my_ini}"], cwd=mariadb_dir, env=os.environ.copy())
    _MARIADB_CTX["mysqladmin"] = str(mysqladmin)
    _MARIADB_CTX["port"] = db_port
    _MARIADB_CTX["password"] = db_password

    # Wait for MariaDB ready
    for _ in range(60):
        try:
            with socket.create_connection(("127.0.0.1", db_port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.25)

    # Ensure root@127.0.0.1 and root@localhost accept db_password cleanly (mariadb-install-db leaves root passwordless)
    if mysql_cli.exists():
        safe_pwd = db_password.replace("'", "''")
        grant_sql = (
            f"CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '{safe_pwd}'; "
            f"GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION; "
            f"CREATE USER IF NOT EXISTS 'root'@'localhost' IDENTIFIED BY '{safe_pwd}'; "
            f"GRANT ALL PRIVILEGES ON *.* TO 'root'@'localhost' WITH GRANT OPTION; "
            f"ALTER USER 'root'@'127.0.0.1' IDENTIFIED BY '{safe_pwd}'; "
            f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{safe_pwd}'; "
            "FLUSH PRIVILEGES;"
        )
        no_pwd_env = os.environ.copy()
        no_pwd_env.pop("MYSQL_PWD", None)
        no_pwd_res = subprocess.run(
            [str(mysql_cli), "-h", "127.0.0.1", "-P", str(db_port), "-u", "root", "-e", grant_sql],
            env=no_pwd_env,
            capture_output=True,
            check=False,
        )
        if no_pwd_res.returncode != 0:
            # Try via localhost in case 127.0.0.1 host row wasn't created yet
            subprocess.run(
                [str(mysql_cli), "-h", "localhost", "-P", str(db_port), "-u", "root", "-e", grant_sql],
                env=no_pwd_env,
                capture_output=True,
                check=False,
            )

    # First-time (or interrupted) ERP schema bootstrap
    if (first_init or need_erp_schema) and mysql_cli.exists():
        erp_sql = _resolve_runtime_dir("services/erp/jsh_erp.sql") or (BASE_DIR / "erp-boot" / "docs" / "jsh_erp.sql")
        pwd_env = os.environ.copy()
        if db_password:
            pwd_env["MYSQL_PWD"] = db_password
        subprocess.run(
            [str(mysql_cli), "-h", "127.0.0.1", "-P", str(db_port), "-u", "root",
             "-e", "CREATE DATABASE IF NOT EXISTS jsh_erp DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;"],
            env=pwd_env,
            check=True,
        )
        if erp_sql and erp_sql.exists():
            with open(erp_sql, "rb") as f:
                subprocess.run(
                    [str(mysql_cli), "-h", "127.0.0.1", "-P", str(db_port), "-u", "root", "--default-character-set=utf8mb4", "jsh_erp"],
                    stdin=f,
                    env=pwd_env,
                    check=True,
                )
    return True


def _resolve_java_exe() -> Path:
    jre_dir = _resolve_runtime_dir("runtime/jre8")
    if jre_dir and (jre_dir / "bin" / "java.exe").exists():
        return jre_dir / "bin" / "java.exe"
    if os.name == "nt":
        for cand in (
            Path.home() / ".jdks" / "jdk8u514-b01" / "jre" / "bin" / "java.exe",
            Path.home() / ".jdks" / "jdk8u514-b01" / "bin" / "java.exe",
        ):
            if cand.exists():
                return cand
    return Path("java")


def start_erp_boot(
    erp_port: int,
    db_port: int,
    db_password: str,
    internal_secret: str,
    max_users: int = 15,
    tenant_type: str = "1",
    tenant_expire_time: str = "2099-12-31 23:59:59",
) -> subprocess.Popen:
    java_exe = _resolve_java_exe()

    enc_jar = _resolve_runtime_dir("services/erp/jshERP-encrypted.jar") or (BASE_DIR / "erp-boot" / "target" / "jshERP-encrypted.jar")
    plain_jar = _resolve_runtime_dir("services/erp/jshERP.jar") or (BASE_DIR / "erp-boot" / "target" / "jshERP.jar")
    jar_path = enc_jar if enc_jar and enc_jar.exists() else plain_jar
    if not jar_path or not jar_path.exists():
        raise RuntimeError("未找到 ERP 后端核心程序包 (jshERP-encrypted.jar / jshERP.jar)")

    erp_data = USER_DATA_DIR / "data" / "erp"
    erp_logs = USER_DATA_DIR / "logs"
    erp_data.mkdir(parents=True, exist_ok=True)
    erp_logs.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["SPRING_PROFILES_ACTIVE"] = "desktop"
    env["ERP_PORT"] = str(erp_port)
    env["ERP_BIND_HOST"] = "127.0.0.1"
    env["ERP_DB_URL"] = f"jdbc:mysql://127.0.0.1:{db_port}/jsh_erp?useUnicode=true&characterEncoding=utf8&useCursorFetch=true&defaultFetchSize=500&allowMultiQueries=true&rewriteBatchedStatements=true&useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai"
    env["ERP_DB_USER"] = "root"
    env["ERP_DB_PASSWORD"] = db_password
    env["ERP_DATA_DIR"] = str(erp_data)
    env["ERP_INTERNAL_SECRET"] = internal_secret
    env["ERP_TENANT_SELF_REGISTER"] = "false"
    env["ERP_TENANT_MAX_USERS"] = str(max(1, int(max_users)))
    env["ERP_TENANT_TYPE"] = "0" if str(tenant_type) == "0" else "1"
    env["ERP_TENANT_EXPIRE_TIME"] = str(tenant_expire_time or "2099-12-31 23:59:59")

    cmd = [
        str(java_exe),
        "-Xms128m",
        "-Xmx512m",
        "-XX:+UseG1GC",
        "-XX:TieredStopAtLevel=1",
        f"-Dlogs.home={erp_logs}",
    ]
    if jar_path.name.endswith("-encrypted.jar"):
        cf_pwd = os.environ.get("CLASSFINAL_PASSWORD", "CompanySuite2026!Secret")
        cmd.extend([f"-javaagent:{jar_path}=-pwd {cf_pwd}"])
    cmd.extend(["-jar", str(jar_path)])

    print(f"[desktop] launching ERP: java={java_exe} jar={jar_path} port={erp_port}", flush=True)
    return _popen_hidden(cmd, cwd=jar_path.parent, env=env, log_path=erp_logs / "erp-boot-console.log")


def shutdown_all_services():
    # Stop Java / child processes first, then gracefully shutdown MariaDB
    for proc in reversed(_CHILD_PROCS):
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
    if _MARIADB_CTX.get("mysqladmin"):
        try:
            stop_env = os.environ.copy()
            if _MARIADB_CTX.get("password"):
                stop_env["MYSQL_PWD"] = str(_MARIADB_CTX["password"])
            subprocess.run(
                [_MARIADB_CTX["mysqladmin"], "-h", "127.0.0.1", "-P", str(_MARIADB_CTX["port"]), "-u", "root", "shutdown"],
                env=stop_env,
                timeout=8,
                check=False,
            )
        except Exception:
            pass


atexit.register(shutdown_all_services)

_SERVER_ERROR: list[str] = []


def wait_for_http(url: str, timeout: float = 35.0) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _SERVER_ERROR:
            return False
        try:
            with opener.open(url, timeout=1.0) as resp:
                if resp.status in (200, 401, 403):
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _bind_dual_stack_socket(port: int):
    sock_opt = socket.SO_EXCLUSIVEADDRUSE if (os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE")) else socket.SO_REUSEADDR
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, sock_opt, 1)
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.bind(("::", int(port)))
        sock.listen(128)
        return sock
    except OSError:
        try:
            sock.close()
        except Exception:
            pass
        try:
            sock4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock4.setsockopt(socket.SOL_SOCKET, sock_opt, 1)
            sock4.bind(("0.0.0.0", int(port)))
            sock4.listen(128)
            return sock4
        except OSError:
            try:
                sock4.close()
            except Exception:
                pass
            return None


def start_api_server(app_obj, host: str, port: int, app_env: str = "dev"):
    import traceback
    try:
        import uvicorn
        sockets = []
        primary = _bind_dual_stack_socket(port) if host == "0.0.0.0" else None
        if primary is not None:
            sockets.append(primary)

        host_arg = host
        if primary is not None:
            host_arg = "::" if primary.family == socket.AF_INET6 else "0.0.0.0"
        config = uvicorn.Config(
            app_obj,
            host=host_arg,
            port=port,
            log_level="warning",
            log_config=None,
            use_colors=False,
            access_log=False,
        )
        server = uvicorn.Server(config)
        if sockets:
            server.run(sockets=sockets)
        else:
            server.run()
    except Exception:
        _SERVER_ERROR.append(traceback.format_exc())


def _build_shell_html() -> str:
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; }
  body { background: #f1f5f9; color: #0f172a; padding: 18px; }
  .card { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px 18px; margin-bottom: 12px; }
  .warn { background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; }
  .warn-title { font-size: 16px; font-weight: 700; margin-bottom: 6px; }
  .warn-desc { font-size: 13px; line-height: 1.6; color: #dc2626; }
  .head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
  .title { font-size: 15px; font-weight: 700; }
  .badge { font-size: 12px; padding: 2px 10px; border-radius: 999px; background: #dcfce7; color: #15803d; font-weight: 600; }
  .badge-boot { background: #fef3c7; color: #b45309; }
  .badge-err { background: #fee2e2; color: #b91c1c; }
  .status-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; font-size: 12px; color: #475569; }
  .status-box { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 10px; }
  .status-box b { display: block; color: #0f172a; margin-bottom: 2px; }
  .btn-row { display: flex; gap: 8px; flex-wrap: wrap; }
  button { border: none; border-radius: 6px; padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer; }
  .btn-primary { background: #1890ff; color: #fff; flex: 1; }
  .btn-primary:hover { background: #096dd9; }
  .btn-ae { background: #0f766e; color: #fff; flex: 1; }
  .btn-ae:hover { background: #115e59; }
  .btn-ghost { background: #e2e8f0; color: #334155; }
  .url-title { font-size: 13px; font-weight: 600; margin-bottom: 8px; color: #334155; }
  .url-row { display: flex; align-items: center; gap: 8px; padding: 6px 8px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; margin-bottom: 6px; font-size: 12px; }
  .url-row code { color: #1d4ed8; word-break: break-all; font-family: Consolas, monospace; }
  .tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; background: #e2e8f0; color: #334155; flex-shrink: 0; }
  .tag-green { background: #dcfce7; color: #15803d; }
  .tag-blue { background: #dbeafe; color: #1d4ed8; }
  .foot-tip { font-size: 12px; color: #dc2626; font-weight: 500; text-align: center; margin-top: 4px; }
  .boot-steps { display: flex; flex-direction: column; gap: 10px; margin: 12px 0; }
  .step-item { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 8px; background: #f8fafc; border: 1px solid #e2e8f0; font-size: 13px; color: #475569; }
  .step-item.active { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; font-weight: 600; }
  .step-item.done { background: #f0fdf4; border-color: #bbf7d0; color: #15803d; }
  .step-item.err { background: #fef2f2; border-color: #fecaca; color: #b91c1c; }
  .prog-track { height: 6px; background: #e2e8f0; border-radius: 999px; overflow: hidden; margin-top: 8px; }
  .prog-fill { height: 100%; width: 15%; background: linear-gradient(90deg, #1890ff, #0f766e); transition: width 0.35s ease; }
  .boot-err { display: none; margin-top: 10px; padding: 10px 12px; border-radius: 8px; background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; font-size: 12px; white-space: pre-wrap; word-break: break-all; }
</style>
</head>
<body>
  <div id="boot-view">
    <div class="card">
      <div class="head">
        <div class="title">🚀 景芯智 ERP 与跨境财务平台启动中</div>
        <span class="badge badge-boot" id="boot-badge">● 正在初始化...</span>
      </div>
      <div style="font-size:12px;color:#64748b;margin-bottom:8px;">
        程序正在并发拉起数据库、ERP 引擎与统一网关（通常耗时 5~12 秒），完成后将自动打开默认浏览器。
      </div>
      <div class="prog-track"><div class="prog-fill" id="boot-progress"></div></div>
      <div class="boot-steps">
        <div class="step-item active" id="st-1"><span>⏳</span><span id="st-1-txt">1. 校验本地安全凭证与数据库连接</span></div>
        <div class="step-item" id="st-2"><span>⌛</span><span id="st-2-txt">2. 并发启动 ERP 核心引擎与 Web 统一网关</span></div>
        <div class="step-item" id="st-3"><span>⌛</span><span id="st-3-txt">3. 检测局域网 IP 与服务端口</span></div>
        <div class="step-item" id="st-4"><span>⌛</span><span id="st-4-txt">4. 打开默认浏览器进入登录页</span></div>
      </div>
      <div class="boot-err" id="boot-err"></div>
      <div class="btn-row" style="margin-top: 10px;">
        <button class="btn-ghost" style="flex:1;" onclick="pywebview.api.minimize_win()">最小化到任务栏</button>
      </div>
    </div>
  </div>

  <div id="console-view" style="display:none;">
    <div class="card warn">
      <div class="warn-title">⚠️ 服务端运行中 — 使用系统期间请勿关闭本应用！</div>
      <div class="warn-desc">
        本程序作为「景芯智 ERP + 速卖通全托管」本地/局域网后台服务端运行，关闭本窗口将立即中断所有服务与跨机访问。如需腾出桌面空间，请点击下方「最小化窗口」。
      </div>
    </div>

    <div class="card">
      <div class="head">
        <div class="title" id="console-plan-title">🖥️ 服务运行状态</div>
        <span class="badge">● 运行正常</span>
      </div>
      <div class="status-grid">
        <div class="status-box"><b>ERP 核心引擎</b><span id="status-erp">-</span></div>
        <div class="status-box"><b>Web 统一网关</b><span id="status-gw">-</span></div>
      </div>
      <div class="btn-row">
        <button class="btn-primary" onclick="pywebview.api.open_erp()">🌐 打开浏览器登录页</button>
        <button class="btn-ae" onclick="pywebview.api.open_ae()">🚀 打开速卖通财务</button>
        <button class="btn-ghost" onclick="pywebview.api.minimize_win()">最小化窗口</button>
      </div>
    </div>

    <div class="card">
      <div class="url-title">浏览器访问地址（已自动打开默认浏览器）</div>
      <div id="url-list"></div>
    </div>

    <div class="foot-tip">提示：局域网其他电脑通过 IP:端口 访问若超时，请检查本机防火墙放行端口，并关闭系统/VPN 代理（或配置绕过内网 IP 192.168.* / 10.*）。</div>
  </div>

<script>
  window.__bootStep = function(idx, stateCls, text, pct) {
    var el = document.getElementById('st-' + idx);
    if (el) {
      el.className = 'step-item ' + stateCls;
      var icon = stateCls === 'done' ? '✅' : (stateCls === 'err' ? '❌' : (stateCls === 'active' ? '⏳' : '⌛'));
      el.children[0].textContent = icon;
      if (text) el.children[1].textContent = text;
    }
    if (typeof pct === 'number') {
      document.getElementById('boot-progress').style.width = pct + '%';
    }
  };
  window.__bootFail = function(msg) {
    var b = document.getElementById('boot-badge');
    if (b) { b.textContent = '● 启动异常'; b.className = 'badge badge-err'; }
    var errBox = document.getElementById('boot-err');
    if (errBox) { errBox.style.display = 'block'; errBox.textContent = msg || '未知错误'; }
  };
  window.__showConsole = function(payload) {
    document.getElementById('console-plan-title').textContent = '🖥️ 服务运行状态（' + payload.planName + '）';
    document.getElementById('status-erp').textContent = payload.erpStatus;
    document.getElementById('status-gw').textContent = payload.gwStatus;
    document.getElementById('url-list').innerHTML = payload.urlRowsHtml;
    document.getElementById('boot-view').style.display = 'none';
    document.getElementById('console-view').style.display = 'block';
  };
</script>
</body>
</html>"""


def main():
    try:
        if not acquire_single_instance_mutex():
            show_windows_alert(APP_DISPLAY_NAME, "软件已经在运行中，请查看任务栏或勿重复双开。", 0x30)
            return

        if not is_webview2_installed():
            choice = show_windows_alert(
                f"{APP_DISPLAY_NAME} - 缺少运行组件",
                "当前系统缺少 Microsoft Edge WebView2 运行时组件。\n点击“确定”立即打开官方下载页面。",
                0x31,
            )
            if choice == 1:
                webbrowser.open(WEBVIEW2_DOWNLOAD_URL)
            return

        import html as html_lib
        import webview

        state = {
            "ready": False,
            "stopping": False,
            "erp_url": "",
            "ae_url": "",
        }

        class _ServerPanelApi:
            def open_erp(self):
                if state["erp_url"]:
                    webbrowser.open(state["erp_url"])

            def open_ae(self):
                if state["ae_url"]:
                    webbrowser.open(state["ae_url"])

            def minimize_win(self):
                win.minimize()

        win = webview.create_window(
            title=f"{APP_DISPLAY_NAME} - 正在启动服务端...",
            html=_build_shell_html(),
            js_api=_ServerPanelApi(),
            width=660,
            height=560,
            min_size=(560, 480),
            text_select=True,
        )

        def _push_js(script: str):
            if state["stopping"]:
                return
            try:
                win.evaluate_js(script)
            except Exception:
                pass

        def _bootstrap_and_transition():
            try:
                _push_js("window.__bootStep(1, 'active', '1. 正在加载安全凭证并连接数据库...', 18);")
                local_secrets = load_or_create_local_secrets()
                db_password = local_secrets["db_password"]
                internal_secret = local_secrets["internal_secret"]

                mariadb_dir = _resolve_runtime_dir("runtime/mariadb")
                db_port = find_free_port(13306) if mariadb_dir else 3306
                if mariadb_dir:
                    start_portable_mariadb(db_port, db_password)

                erp_port = find_free_port(19999)

                os.environ.setdefault("AE_HOST_APP", "company-suite")
                os.environ["AE_DB_TYPE"] = "mysql"
                os.environ["AE_DB_HOST"] = "127.0.0.1"
                os.environ["AE_DB_PORT"] = str(db_port)
                os.environ["AE_DB_USER"] = "root"
                os.environ["AE_DB_PASSWORD"] = db_password
                os.environ["ERP_PORT"] = str(erp_port)
                os.environ["ERP_BASE_URL"] = f"http://127.0.0.1:{erp_port}/jshERP-boot"
                os.environ["ERP_INTERNAL_SECRET"] = internal_secret

                _push_js("window.__bootStep(1, 'done', '1. 安全凭证与数据库就绪', 32); window.__bootStep(2, 'active', '2. 正在并发启动 ERP 核心引擎与 Web 网关...', 45);")

                from backend.host_config import APP_ENV, CS_PUBLIC_URL, ERP_BASE_URL
                from backend.plugin_manager import build_erp_tenant_sync_params, is_ae_plugin_active, safe_get_license_status
                lic = safe_get_license_status()
                tenant_sync = build_erp_tenant_sync_params(lic)

                # Start Java erp-boot immediately so JVM warms up in parallel with FastAPI/DB init
                erp_proc = start_erp_boot(
                    erp_port,
                    db_port,
                    db_password,
                    internal_secret,
                    max_users=tenant_sync["max_users"],
                    tenant_type=tenant_sync["type"],
                    tenant_expire_time=tenant_sync["expire_time"],
                )

                from backend.main import app
                print(f"[desktop] env={APP_ENV} public_url={CS_PUBLIC_URL} ERP_BASE_URL={ERP_BASE_URL} ae_plugin={is_ae_plugin_active()}", flush=True)

                if is_ae_plugin_active():
                    from backend.license_mgr import is_debugger_attached
                    from backend.database import init_db
                    if is_debugger_attached():
                        _push_js("window.__bootStep(2, 'err', '2. 检测到非法调试环境'); window.__bootFail('检测到非法调试环境，程序已安全退出。');")
                        show_windows_alert(APP_DISPLAY_NAME, "检测到非法调试环境，程序已安全退出。", 0x10)
                        win.destroy()
                        return
                    init_db()

                allow_lan = ("--local-only" not in sys.argv and "--no-lan" not in sys.argv)
                bind_host = "0.0.0.0" if allow_lan else "127.0.0.1"
                gw_port = find_free_port(8000, host="0.0.0.0" if allow_lan else "127.0.0.1")

                _SERVER_ERROR.clear()
                print(f"[desktop] starting FastAPI gateway on {bind_host}:{gw_port}", flush=True)
                threading.Thread(target=start_api_server, args=(app, bind_host, gw_port, APP_ENV), daemon=True).start()
                if not wait_for_http(f"http://127.0.0.1:{gw_port}/api/health", timeout=20.0):
                    raise RuntimeError(f"统一网关启动异常：\n{_SERVER_ERROR[-1] if _SERVER_ERROR else '超时'}")

                _push_js("window.__bootStep(2, 'active', '2. Web 网关已就绪，正在等待 ERP 引擎完成初始化...', 72);")

                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                erp_url = f"http://127.0.0.1:{erp_port}/jshERP-boot/platformConfig/getPlatform/name"
                deadline = time.time() + 45.0
                erp_ready = False
                while time.time() < deadline and not state["stopping"]:
                    if erp_proc.poll() is not None:
                        raise RuntimeError(f"ERP 内部服务提前退出 (exit={erp_proc.returncode})，请检查 {USER_DATA_DIR / 'logs' / 'erp-boot-console.log'}。")
                    try:
                        with opener.open(erp_url, timeout=1.0) as resp:
                            if resp.status in (200, 401, 403):
                                erp_ready = True
                                break
                    except Exception:
                        time.sleep(0.2)
                if state["stopping"]:
                    return
                if not erp_ready:
                    raise RuntimeError(f"ERP 内部服务启动超时，请检查 {USER_DATA_DIR / 'logs' / 'erp-boot-console.log'}。")

                _push_js("window.__bootStep(2, 'done', '2. ERP 核心引擎与 Web 网关已就绪', 86); window.__bootStep(3, 'active', '3. 正在生成局域网 IP+端口 访问入口...', 92);")

                from backend.backup_mgr import get_lan_ips
                lan_ips = get_lan_ips()
                env_prefix = f"/{APP_ENV}"
                local_erp_url = f"http://127.0.0.1:{gw_port}{env_prefix}/jshERP-boot/"
                local_ae_url = f"http://127.0.0.1:{gw_port}{env_prefix}/ae/"
                ip_erp_urls = [f"http://{ip}:{gw_port}{env_prefix}/jshERP-boot/" for ip in lan_ips]

                state["erp_url"] = local_erp_url
                state["ae_url"] = local_ae_url
                state["ready"] = True

                _push_js("window.__bootStep(3, 'done', '3. 访问入口已就绪', 96); window.__bootStep(4, 'active', '4. 正在打开默认浏览器...', 100);")

                if "--no-browser" not in sys.argv:
                    print(f"[desktop] opening default browser -> {local_erp_url}", flush=True)
                    webbrowser.open(local_erp_url)

                ip_rows = "".join(
                    f'<div class="url-row"><span class="tag tag-blue">局域网 IP</span><code>{html_lib.escape(u)}</code></div>'
                    for u in ip_erp_urls
                ) or '<div class="url-row"><span class="tag">提示</span><span>未检测到局域网 IP，仅本机可用</span></div>'
                url_rows_html = (
                    f'<div class="url-row"><span class="tag tag-green">本机登录</span><code>{html_lib.escape(local_erp_url)}</code></div>'
                    f'<div class="url-row"><span class="tag tag-green">速卖通财务</span><code>{html_lib.escape(local_ae_url)}</code></div>'
                    f'{ip_rows}'
                )
                port_badge = str(gw_port)
                plan_name = str(lic.get("plan_name", "桌面版"))
                payload = {
                    "planName": plan_name,
                    "erpStatus": f"127.0.0.1:{erp_port} 已就绪",
                    "gwStatus": f"端口 {port_badge}（{'局域网+本机' if allow_lan else '仅本机'}）",
                    "urlRowsHtml": url_rows_html,
                }
                win.set_title(f"{APP_DISPLAY_NAME} - 服务端控制台 ({plan_name})")
                _push_js(f"window.__showConsole({json.dumps(payload, ensure_ascii=False)});")
            except Exception as exc:
                import traceback
                traceback.print_exc()
                if not state["stopping"]:
                    err_txt = str(exc)
                    _push_js(f"window.__bootStep(2, 'err', '启动失败'); window.__bootFail({json.dumps(err_txt, ensure_ascii=False)});")
                    show_windows_alert(f"{APP_DISPLAY_NAME} - 启动异常", f"程序启动失败：\n{err_txt}", 0x10)

        def _on_closing():
            prompt = (
                "系统正在运行中！使用 ERP 与速卖通全托管期间请勿关闭本应用。\n\n"
                "若只需隐藏窗口，请点击“否”后最小化到任务栏；\n"
                "确定要停止后台服务并退出吗？"
                if state["ready"]
                else "后台服务正在启动初始化中，确定要取消启动并退出吗？"
            )
            choice = show_windows_alert(
                f"{APP_DISPLAY_NAME} - 确认停止服务端？",
                prompt,
                0x34,
            )
            allow_close = (choice == 6)
            if allow_close:
                state["stopping"] = True
            return allow_close

        win.events.closing += _on_closing
        # debug=False disables F12 DevTools and Inspect Element in production
        webview.start(_bootstrap_and_transition, debug=False)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        show_windows_alert(f"{APP_DISPLAY_NAME} - 启动异常", f"程序启动失败：\n{exc}", 0x10)
    finally:
        shutdown_all_services()


if __name__ == "__main__":
    main()
