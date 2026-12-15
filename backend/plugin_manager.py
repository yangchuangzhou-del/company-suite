from datetime import datetime
import importlib
from typing import Any, Dict, List

from backend.host_config import (
    AE_PLUGIN_ENABLED,
    DB_HOST,
    DB_PASSWORD,
    DB_PORT,
    DB_USER,
    ERP_DB_NAME,
)


def _check_ae_importable() -> bool:
    if not AE_PLUGIN_ENABLED:
        return False
    try:
        importlib.import_module("backend.ae_plugin")
        return True
    except ImportError as exc:
        if getattr(exc, "name", "") != "backend.ae_plugin":
            print(f"[plugin_manager] warning: failed to load ae_plugin dependency: {exc}", flush=True)
        return False


_AE_ACTIVE: bool = _check_ae_importable()


def is_ae_plugin_active() -> bool:
    return _AE_ACTIVE


def get_enabled_plugins() -> List[Dict[str, Any]]:
    plugins: List[Dict[str, Any]] = []
    if _AE_ACTIVE:
        from backend.ae_plugin import PLUGIN_META
        plugins.append(dict(PLUGIN_META))
    return plugins


def safe_get_license_status() -> Dict[str, Any]:
    if not _AE_ACTIVE:
        return {
            "valid": True,
            "status_code": "PURE_ERP",
            "status_text": "纯净版景芯智ERP 运行中",
            "plan": "ERP_CORE",
            "plan_name": "景芯智ERP 基础版",
            "max_shops": 0,
            "max_users": 15,
            "allow_lan": True,
            "days_remaining": 9999,
            "expire_at_str": "永久有效",
            "is_trial": False,
        }
    from backend.license_mgr import get_license_status
    return get_license_status()


def safe_activate_license(token: str) -> Dict[str, Any]:
    if not _AE_ACTIVE:
        return safe_get_license_status()
    from backend.license_mgr import activate_license_token
    return activate_license_token(token)


def build_erp_tenant_sync_params(lic: Dict[str, Any]) -> Dict[str, Any]:
    """Derive jsh_tenant type, expire_time and user_num_limit from current Ed25519 license."""
    valid = bool(lic.get("valid"))
    max_users = int(lic.get("max_users") or 15) if valid else 2
    tenant_type = "0" if lic.get("is_trial") else "1"
    expire_at = int(lic.get("expire_at") or 0)
    if not valid:
        if expire_at > 0:
            expire_time = datetime.fromtimestamp(expire_at).strftime("%Y-%m-%d %H:%M:%S")
        else:
            expire_time = "2000-01-01 00:00:00"
    elif expire_at <= 0:
        expire_time = "2099-12-31 23:59:59"
    else:
        expire_time = datetime.fromtimestamp(expire_at).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "max_users": max(1, max_users),
        "type": tenant_type,
        "expire_time": expire_time,
    }


def sync_license_to_erp_tenant(lic: Dict[str, Any]) -> bool:
    """Sync Ed25519 license state into jsh_erp.jsh_tenant immediately."""
    params = build_erp_tenant_sync_params(lic)
    try:
        import pymysql

        conn = pymysql.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASSWORD,
            database=ERP_DB_NAME,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=3,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE jsh_tenant SET enabled = b'1', type = %s, expire_time = %s, user_num_limit = %s WHERE login_name = 'jsh'",
                    (params["type"], params["expire_time"], params["max_users"]),
                )
        finally:
            conn.close()
        return True
    except Exception as exc:
        print(f"[plugin_manager] warning: failed to sync license to jsh_tenant: {exc}", flush=True)
        return False
