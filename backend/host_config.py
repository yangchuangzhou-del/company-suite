import os
import socket
import sys
from pathlib import Path


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False) or os.environ.get("AE_DESKTOP_MODE") == "1")


def get_app_mode() -> str:
    return os.environ.get("APP_MODE", "desktop").strip().lower()


def get_app_env() -> str:
    """Return deployment tier: 'dev' (local dev) or 'prd' (packaged/production)."""
    default_env = "prd" if is_packaged() else "dev"
    raw = os.environ.get("APP_ENV", default_env).strip().lower()
    if raw in ("prd", "prod", "production"):
        return "prd"
    return "dev"


def get_resource_dir() -> Path:
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_user_data_dir() -> Path:
    override = (
        os.environ.get("COMPANY_SUITE_DATA_DIR", "").strip()
        or os.environ.get("AE_DATA_DIR", "").strip()
    )
    if override:
        target = Path(override).expanduser().resolve()
    elif is_packaged():
        base = Path(os.environ.get("APPDATA", Path.home())) if os.name == "nt" else Path.home()
        folder = os.environ.get("CS_DATA_DIR_NAME", "").strip() or (
            "CompanySuite-dev" if get_app_env() == "dev" else "CompanySuite"
        )
        target = (base / folder).resolve()
    else:
        target = Path(__file__).resolve().parent.parent
    target.mkdir(parents=True, exist_ok=True)
    return target


RESOURCE_DIR: Path = get_resource_dir()
USER_DATA_DIR: Path = get_user_data_dir()

DATA_DIR: Path = USER_DATA_DIR / "data"
UPLOADS_DIR: Path = DATA_DIR / "uploads"
SKU_IMAGES_DIR: Path = DATA_DIR / "sku_images"
BACKUPS_DIR: Path = USER_DATA_DIR / "backups"
LOGS_DIR: Path = USER_DATA_DIR / "logs"
FRONTEND_DIST: Path = RESOURCE_DIR / "frontend" / "dist"

DB_HOST: str = os.environ.get("AE_DB_HOST", "127.0.0.1")
DB_PORT: int = int(os.environ.get("AE_DB_PORT", "3306"))
DB_USER: str = os.environ.get("AE_DB_USER", "root")
DB_PASSWORD: str = os.environ.get("AE_DB_PASSWORD", "123456")
DB_NAME: str = os.environ.get("AE_DB_NAME", "aliexpress_erp")
ERP_DB_NAME: str = os.environ.get("ERP_DB_NAME", "jsh_erp")

ERP_PORT: int = int(os.environ.get("ERP_PORT", "9999"))
ERP_BASE_URL: str = os.environ.get("ERP_BASE_URL", f"http://127.0.0.1:{ERP_PORT}/jshERP-boot").rstrip("/")
ERP_INTERNAL_SECRET: str = os.environ.get("ERP_INTERNAL_SECRET", "CompanySuiteInternalSecret2026!")

AE_AUTH_REQUIRED: bool = os.environ.get("AE_AUTH_REQUIRED", "1") == "1"
AE_LICENSE_MODE: str = os.environ.get("AE_LICENSE_MODE", "desktop" if is_packaged() else "off").strip().lower()
AE_ENABLE_DOCS: bool = os.environ.get("AE_ENABLE_DOCS", "0") == "1"
AE_PLUGIN_ENABLED: bool = os.environ.get("AE_PLUGIN_ENABLED", "1").strip() != "0"

def get_mdns_hostname_domain() -> str:
    """Return dynamic RFC 6762 mDNS hostname domain (<machine>.local) without fixed IP."""
    raw = (os.environ.get("CS_MDNS_HOST") or socket.gethostname() or "localhost").strip().lower()
    clean = raw.split(".")[0] or "localhost"
    return f"{clean}.local"


# Unified domain routing (desktop = 127.0.0.1 loopback + LAN IPs; server prd = cloud HTTPS domains)
APP_ENV: str = get_app_env()
ENV_PREFIX: str = f"/{APP_ENV}"
_is_desktop_runtime = get_app_mode() == "desktop"
_default_scheme = "http" if (_is_desktop_runtime or APP_ENV != "prd") else "https"
_mdns_domain: str = get_mdns_hostname_domain()

CS_DEV_DOMAIN: str = os.environ.get("CS_DEV_DOMAIN", _mdns_domain).strip() or _mdns_domain
_default_prd_cs_domain = "127.0.0.1" if _is_desktop_runtime else "prd-suite.example.com"
CS_PRD_DOMAIN: str = os.environ.get("CS_PRD_DOMAIN", _default_prd_cs_domain).strip() or _default_prd_cs_domain
CS_DOMAIN: str = (
    os.environ.get("CS_DOMAIN", "").strip()
    or (CS_PRD_DOMAIN if APP_ENV == "prd" else CS_DEV_DOMAIN)
)
CS_PUBLIC_URL: str = (
    os.environ.get("CS_PUBLIC_URL", "").strip().rstrip("/")
    or f"{_default_scheme}://{CS_DOMAIN}{ENV_PREFIX}"
)

AE_DEV_DOMAIN: str = os.environ.get("AE_DEV_DOMAIN", _mdns_domain).strip() or _mdns_domain
_default_prd_ae_domain = "127.0.0.1" if _is_desktop_runtime else "prd-ae.example.com"
AE_PRD_DOMAIN: str = os.environ.get("AE_PRD_DOMAIN", _default_prd_ae_domain).strip() or _default_prd_ae_domain
AE_DOMAIN: str = (
    os.environ.get("AE_DOMAIN", "").strip()
    or (AE_PRD_DOMAIN if APP_ENV == "prd" else AE_DEV_DOMAIN)
)
_default_dev_ae_url = f"http://{AE_DEV_DOMAIN}{ENV_PREFIX}/ae" if AE_DEV_DOMAIN == CS_DEV_DOMAIN else f"http://{AE_DEV_DOMAIN}{ENV_PREFIX}"
_default_prd_ae_url = f"http://{AE_PRD_DOMAIN}{ENV_PREFIX}/ae" if _is_desktop_runtime else f"{_default_scheme}://{AE_PRD_DOMAIN}{ENV_PREFIX}"
AE_PUBLIC_URL: str = (
    os.environ.get("AE_PUBLIC_URL", "").strip().rstrip("/")
    or (_default_prd_ae_url if APP_ENV == "prd" else _default_dev_ae_url.rstrip("/"))
)

for _d in (DATA_DIR, UPLOADS_DIR, SKU_IMAGES_DIR, BACKUPS_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def bind_dual_stack_socket(port: int) -> socket.socket | None:
    """Bind an IPv4+IPv6 dual-stack listening socket, returning None if port is unavailable."""
    sock_opt = socket.SO_EXCLUSIVEADDRUSE if (os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE")) else socket.SO_REUSEADDR
    sock = None
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, sock_opt, 1)
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.bind(("::", int(port)))
        sock.listen(128)
        return sock
    except OSError:
        if sock is not None:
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


def serve_uvicorn_dual_stack(app_target, port: int, log_level: str = "info") -> None:
    """Bind IPv4+IPv6 dual-stack sockets on explicit port for LAN IP:port access."""
    import uvicorn

    sockets = []
    primary = bind_dual_stack_socket(port)
    if primary is not None:
        sockets.append(primary)

    if sockets:
        host_arg = "::" if primary is not None and primary.family == socket.AF_INET6 else "0.0.0.0"
        config = uvicorn.Config(app_target, host=host_arg, port=int(port), reload=False, log_level=log_level)
        uvicorn.Server(config).run(sockets=sockets)
        return
    uvicorn.run(app_target, host="0.0.0.0", port=int(port), reload=False, log_level=log_level)
