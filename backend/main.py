import hashlib
import json
import subprocess
import sys
import time as _time
from collections import defaultdict, deque
from pathlib import Path
from typing import List, Optional, Tuple

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request as FastApiRequest, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from backend.backup_mgr import (
    create_diagnostics_zip,
    create_migration_or_backup_bundle,
    get_lan_ips,
    list_backups,
)
from backend.erp_bridge import (
    batch_bind_sku_mappings,
    bind_sku_mapping,
    create_extension_key,
    ensure_erp_depots,
    get_or_create_bundled_extension_key,
    get_sku_mappings_with_stock,
    invalidate_token_cache,
    list_extension_keys,
    list_sync_logs,
    revoke_extension_key,
    search_erp_materials,
    sync_cost_from_erp,
    sync_finance_to_erp,
    sync_shipments_to_erp,
    verify_erp_token,
    verify_extension_key,
)
from backend.host_config import (
    AE_AUTH_REQUIRED,
    AE_DOMAIN,
    AE_ENABLE_DOCS,
    AE_LICENSE_MODE,
    AE_PUBLIC_URL,
    APP_ENV,
    BACKUPS_DIR,
    CS_DOMAIN,
    CS_PUBLIC_URL,
    ENV_PREFIX,
    ERP_BASE_URL,
    FRONTEND_DIST,
    RESOURCE_DIR,
    get_app_mode,
)
from backend.erp_bom import (
    adjust_material_stock,
    analyze_bom_optimal_cost,
    apply_optimal_cost_to_bom,
    clone_erp_bom,
    compute_item_and_summary,
    create_production_plan,
    delete_erp_bom,
    delete_production_plan,
    delete_supplier_quote,
    ensure_erp_bom_schema_and_menu,
    export_optimal_bom_xlsx,
    generate_bom_template_xlsx,
    get_bom_config,
    get_erp_bom_detail,
    get_master_material_detail,
    get_production_plan_detail,
    list_erp_boms,
    list_erp_depots,
    list_erp_suppliers,
    list_master_materials,
    list_material_stock_logs,
    list_price_book,
    list_production_plans,
    preview_bom_file,
    push_bom_cost_to_erp_material,
    recalc_boms_using_material,
    save_bom_record,
    set_default_erp_depot,
    update_bom_config,
    update_master_material_meta,
    update_production_plan_status,
    upsert_supplier_quote,
)
from backend.erp_v2_domain import (
    complete_outsource_order,
    create_outsource_order,
    create_partial_receive_batch,
    create_quality_inspection,
    ensure_v2_domain_schema_and_menu,
    get_material_live_stock_breakdown,
    get_outsource_order_detail,
    get_warehouse_stock_matrix,
    record_multi_shelf_putaway,
    get_purchase_order_receiving_summary,
    get_purchase_orders_progress_batch,
    invalidate_outsource_order,
    invalidate_quality_inspection,
    issue_outsource_materials,
    judge_quality_inspection,
    list_outsource_orders,
    list_pending_receive_purchase_orders,
    list_quality_inspections,
    return_outsource_materials,
    update_material_shelf_position,
)
from backend.plugin_manager import (
    get_enabled_plugins,
    is_ae_plugin_active,
    safe_activate_license,
    safe_get_license_status,
    sync_license_to_erp_tenant,
)

BASE_DIR = RESOURCE_DIR
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

AE_PLUGIN_ACTIVE = is_ae_plugin_active()

app = FastAPI(
    title="景芯智ERP 与跨境财务一体化平台",
    version="2.0.0",
    docs_url="/docs" if AE_ENABLE_DOCS else None,
    redoc_url="/redoc" if AE_ENABLE_DOCS else None,
    openapi_url="/openapi.json" if AE_ENABLE_DOCS else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_IP_RATE_BUCKETS: dict = defaultdict(deque)
_BLOCKED_PROBE_EXTS = (".py", ".pyc", ".pyd", ".map", ".sql", ".env", ".yml", ".yaml", ".properties", ".bak", ".lic")
_ROLE_PERM_CACHE: dict = {}
_ROLE_PERM_TTL = 15.0
_APP_VERSION_CACHE: Optional[str] = None
DB_SCHEMA_VERSION = "v2.2026.12.27"


def _resolve_app_version() -> str:
    global _APP_VERSION_CACHE
    if _APP_VERSION_CACHE is not None:
        return _APP_VERSION_CACHE
    try:
        bp = RESOURCE_DIR / "build_profile.json"
        if bp.exists():
            data = json.loads(bp.read_text(encoding="utf-8"))
            v = str(data.get("app_version") or data.get("git_version") or "").strip()
            if v:
                _APP_VERSION_CACHE = v
                return v
    except Exception:
        pass
    try:
        res = subprocess.run(
            ["git", "describe", "--tags", "--always", "--dirty"],
            cwd=str(RESOURCE_DIR),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        v = (res.stdout or "").strip()
        if res.returncode == 0 and v:
            _APP_VERSION_CACHE = v
            return v
    except Exception:
        pass
    _APP_VERSION_CACHE = "2.0.0"
    return _APP_VERSION_CACHE


def _get_user_menu_numbers(tenant_id: int, user_id: int) -> Tuple[bool, set]:
    """查询用户在 jsh_erp 中的角色菜单编号集合；返回 (is_admin, menu_numbers)。"""
    cache_key = (int(tenant_id), int(user_id))
    now = _time.time()
    cached = _ROLE_PERM_CACHE.get(cache_key)
    if cached and now - cached[0] < _ROLE_PERM_TTL:
        return cached[1], cached[2]

    if int(user_id) == int(tenant_id):
        _ROLE_PERM_CACHE[cache_key] = (now, True, set())
        return True, set()

    is_admin = False
    nums: set = set()
    try:
        from backend.erp_bom import _erp_db
        with _erp_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT isystem, ismanager FROM jsh_user WHERE id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (int(user_id),),
                )
                u = cur.fetchone() or {}
                if int(u.get("isystem") or 0) == 1:
                    is_admin = True
                cur.execute(
                    "SELECT value FROM jsh_user_business WHERE type = 'UserRole' AND key_id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (str(user_id),),
                )
                ur = cur.fetchone()
                role_ids = []
                if ur and ur.get("value"):
                    for part in str(ur["value"]).replace("[", "").replace("]", ",").split(","):
                        if part.strip().isdigit():
                            role_ids.append(int(part.strip()))
                if 10 in role_ids or 1 in role_ids:
                    is_admin = True
                if not is_admin and role_ids:
                    ph_r = ",".join(["%s"] * len(role_ids))
                    cur.execute(
                        f"SELECT value FROM jsh_user_business WHERE type = 'RoleFunctions' AND key_id IN ({ph_r}) AND IFNULL(delete_flag,'0')!='1'",
                        [str(r) for r in role_ids],
                    )
                    func_ids = []
                    for rf in cur.fetchall() or []:
                        val = str(rf.get("value") or "")
                        for p in val.replace("[", "").replace("]", ",").split(","):
                            if p.strip().isdigit():
                                func_ids.append(int(p.strip()))
                    if func_ids:
                        ph_f = ",".join(["%s"] * len(func_ids))
                        cur.execute(
                            f"SELECT number FROM jsh_function WHERE id IN ({ph_f}) AND IFNULL(delete_flag,'0')!='1'",
                            func_ids,
                        )
                        for fn in cur.fetchall() or []:
                            n = str(fn.get("number") or "").strip()
                            if n:
                                nums.add(n)
    except Exception:
        pass
    _ROLE_PERM_CACHE[cache_key] = (now, is_admin, nums)
    return is_admin, nums


def _check_path_rbac(path: str, user_ctx: dict) -> Optional[str]:
    """按 ERP 角色菜单权限校验网关敏感接口（财务 0704 / BOM与生产 0106）。"""
    if not user_ctx:
        return None
    tenant_id = int(user_ctx.get("tenantId") or 63)
    user_id = int(user_ctx.get("userId") or tenant_id)
    is_admin, nums = _get_user_menu_numbers(tenant_id, user_id)
    if is_admin:
        return None

    low = path.lower()
    if low.startswith("/api/erp-v2/finance") or low.startswith("/jsherp-boot/account/list") or low.startswith("/jsherp-boot/accounthead"):
        if not any(n.startswith("0704") for n in nums):
            return "当前角色无财务管理访问权限"
    elif low.startswith("/api/erp-bom") and low != "/api/erp-bom/template":
        if low.startswith("/api/erp-bom/depots/") and low.endswith("/default"):
            if not any(n.startswith("0801") for n in nums):
                return "仅仓库管理员允许设置默认仓库"
        elif not any(n.startswith("0106") for n in nums):
            return "当前角色无BOM/生产管理访问权限"
    elif (
        low == "/api/erp-v2/materials/shelf-putaway"
        or (low.startswith("/api/erp-v2/materials/") and low.endswith("/position"))
        or (low.startswith("/api/erp-v2/purchase-orders/") and low.endswith("/partial-receive"))
    ):
        if not any(n.startswith("0801") for n in nums):
            return "仅仓库管理员允许执行收货上架与货架维护操作"
    return None


class UnifiedSecurityMiddleware(BaseHTTPMiddleware):
    EXEMPT_AUTH_PATHS = {
        "/api/health",
        "/ae/api/health",
        "/api/system/plugins",
        "/api/erp-bom/template",
        "/api/auth/login",
        "/api/auth/captcha",
        "/api/auth/logout",
        "/api/license/status",
        "/api/license/activate",
    }
    EXTENSION_KEY_PATHS = {
        "/api/upload",
        "/api/extension/resolve-shop",
        "/api/extension/status",
        "/api/extension/profile-policy",
        "/api/extension/risk-gate/acquire",
        "/api/extension/risk-gate/release",
        "/api/extension/sync-metrics",
        "/api/extension/sync-report",
    }

    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS" and request.headers.get("access-control-request-private-network"):
            return Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": request.headers.get("origin") or "*",
                    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": request.headers.get("access-control-request-headers") or "*",
                    "Access-Control-Allow-Private-Network": "true",
                },
            )
        path = request.url.path
        if path.startswith("/ae/api/") and path != "/ae/api/health":
            path = path[3:]
            request.scope["path"] = path
        low = path.lower()

        if ".." in low or "%2e" in low or any(low.endswith(ext) for ext in _BLOCKED_PROBE_EXTS):
            return JSONResponse(status_code=403, content={"detail": "Forbidden"})

        if not AE_ENABLE_DOCS and (low in ("/docs", "/redoc", "/openapi.json") or low.startswith("/docs/")):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})

        is_static_erp = (
            low in ("/jsherp-boot", "/jsherp-boot/", "/jsherp-boot/index.html", "/jsherp-boot/favicon.ico")
            or low.startswith(("/jsherp-boot/js/", "/jsherp-boot/css/", "/jsherp-boot/img/", "/jsherp-boot/fonts/", "/jsherp-boot/static/"))
        )
        if (path.startswith("/api/") or path.startswith("/jshERP-boot/")) and not is_static_erp:
            client_ip = request.client.host if request.client else "unknown"
            now = _time.time()
            bucket = _IP_RATE_BUCKETS[client_ip]
            while bucket and now - bucket[0] > 10.0:
                bucket.popleft()
            if len(bucket) >= 600:
                return JSONResponse(status_code=429, content={"detail": "请求过于频繁，请稍后再试"})
            bucket.append(now)

        if path.startswith("/api/"):
            ps = request.query_params.get("page_size")
            if ps:
                try:
                    if int(ps) > 200:
                        return JSONResponse(status_code=400, content={"detail": "分页大小超出安全限制(最大200)"})
                except ValueError:
                    pass

        if AE_AUTH_REQUIRED and path.startswith("/api/") and path not in self.EXEMPT_AUTH_PATHS and request.method != "OPTIONS":
            token = request.headers.get("X-Access-Token")
            ext_key = request.headers.get("X-Extension-Key")
            user_ctx = verify_erp_token(token) if token else None
            if not user_ctx and path in self.EXTENSION_KEY_PATHS and ext_key and AE_PLUGIN_ACTIVE:
                ext_ctx = verify_extension_key(ext_key)
                if ext_ctx:
                    request.state.ext_ctx = ext_ctx
                    response = await call_next(request)
                    if request.headers.get("access-control-request-private-network"):
                        response.headers["Access-Control-Allow-Private-Network"] = "true"
                    return response
            if not user_ctx:
                return JSONResponse(status_code=401, content={"detail": "未登录或登录已过期", "code": 401})
            request.state.user = user_ctx
            rbac_err = _check_path_rbac(path, user_ctx)
            if rbac_err:
                return JSONResponse(status_code=403, content={"detail": rbac_err, "code": 403})
        elif AE_AUTH_REQUIRED and (low.startswith("/jsherp-boot/account/list") or low.startswith("/jsherp-boot/accounthead")) and request.method != "OPTIONS":
            token = request.headers.get("X-Access-Token")
            user_ctx = verify_erp_token(token) if token else None
            if user_ctx:
                rbac_err = _check_path_rbac(path, user_ctx)
                if rbac_err:
                    return JSONResponse(status_code=403, content={"detail": rbac_err, "code": 403})

        response = await call_next(request)
        if request.headers.get("access-control-request-private-network"):
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response


class DisallowCacheMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        norm_p = path.rstrip("/")
        if (
            path.startswith("/assets")
            or path.startswith("/ae/assets")
            or norm_p in ("", "/ae", "/dev", "/prd", "/jshERP-boot")
            or norm_p.endswith(("/jshERP-boot", "/ae"))
            or path.endswith(".html")
            or path.endswith(".js")
            or path.endswith(".css")
        ):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response


class LicenseGuardMiddleware(BaseHTTPMiddleware):
    EXEMPT_PATHS = {
        "/api/health",
        "/ae/api/health",
        "/api/system/plugins",
        "/api/license/status",
        "/api/license/activate",
        "/api/auth/login",
        "/api/auth/captcha",
        "/api/auth/me",
        "/api/auth/logout",
    }

    ERP_STATIC_EXTS = (
        ".html", ".js", ".css", ".png", ".jpg", ".jpeg", ".gif",
        ".svg", ".ico", ".woff", ".woff2", ".ttf", ".eot", ".map",
    )
    ERP_EXEMPT_PREFIXES = (
        "/jshERP-boot/platformConfig/getPlatform/",
        "/jshERP-boot/user/logout",
        "/jshERP-boot/user/randomImage",
        "/jshERP-boot/user/infoWithTenant",
    )

    async def dispatch(self, request: Request, call_next):
        if AE_LICENSE_MODE == "off" or not AE_PLUGIN_ACTIVE:
            return await call_next(request)
        path = request.url.path
        if path.startswith("/api/erp-bom"):
            return await call_next(request)
        is_protected_api = path.startswith("/api/") and path not in self.EXEMPT_PATHS
        is_protected_erp = (
            path.startswith("/jshERP-boot/")
            and path not in ("/jshERP-boot/", "/jshERP-boot")
            and not path.lower().endswith(self.ERP_STATIC_EXTS)
            and not any(path.startswith(prefix) for prefix in self.ERP_EXEMPT_PREFIXES)
        )
        if (is_protected_api or is_protected_erp) and request.method != "OPTIONS":
            lic = safe_get_license_status()
            if not lic.get("valid"):
                return JSONResponse(
                    status_code=403,
                    content={
                        "code": 403,
                        "message": lic.get("status_text", "软件未激活或授权已失效"),
                        "detail": lic.get("status_text", "软件未激活或授权已失效"),
                        "license_error": lic.get("status_code", "LICENSE_INVALID"),
                        "license": lic,
                    },
                )
        return await call_next(request)


class EnvPathPrefixMiddleware:
    """Enforce /{APP_ENV} (/dev or /prd) path prefix routing and reject mismatched env prefixes."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        raw_path = scope.get("path", "/") or "/"
        active_prefix = ENV_PREFIX
        other_prefix = "/prd" if APP_ENV == "dev" else "/dev"

        if raw_path == other_prefix or raw_path.startswith(f"{other_prefix}/"):
            resp = JSONResponse(
                status_code=404,
                content={"detail": f"当前服务运行于 {APP_ENV} 环境，请改用 {active_prefix} 路径前缀"},
            )
            await resp(scope, receive, send)
            return

        if raw_path == active_prefix or raw_path.startswith(f"{active_prefix}/"):
            stripped = raw_path[len(active_prefix):] or "/"
            new_scope = dict(scope)
            new_scope["path"] = stripped
            new_scope["env_prefix_matched"] = True
            await self.app(new_scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        if method == "GET":
            if raw_path in ("/", "/jshERP-boot", "/jshERP-boot/"):
                resp = RedirectResponse(url=f"{active_prefix}/jshERP-boot/", status_code=302)
                await resp(scope, receive, send)
                return
            if raw_path in ("/ae", "/ae/"):
                resp = RedirectResponse(url=f"{active_prefix}/ae/", status_code=302)
                await resp(scope, receive, send)
                return

        new_scope = dict(scope)
        new_scope["env_prefix_matched"] = False
        await self.app(new_scope, receive, send)


app.add_middleware(LicenseGuardMiddleware)
app.add_middleware(UnifiedSecurityMiddleware)
app.add_middleware(DisallowCacheMiddleware)
app.add_middleware(EnvPathPrefixMiddleware)


class UnifiedLoginRequest(BaseModel):
    loginName: str
    password: str
    code: Optional[str] = ""
    uuid: Optional[str] = ""


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class CreateBackupRequest(BaseModel):
    secondary_dir: Optional[str] = None


class CreateExtKeyRequest(BaseModel):
    label: str = "Chrome同步插件"
    shop_ids: Optional[List[int]] = None


class BindSkuRequest(BaseModel):
    shop_id: int
    bindings: List[dict]
    default_depot_id: Optional[int] = None


class BatchBindSkusRequest(BaseModel):
    items: List[dict]
    bindings: List[dict]
    default_depot_id: Optional[int] = None
    sync_cost: bool = True


class SyncShipmentsRequest(BaseModel):
    shipment_ids: List[int]
    depot_id: Optional[int] = None
    auto_audit: bool = False


class SyncFinanceRequest(BaseModel):
    shop_id: int
    month: str


class ActivateLicenseRequest(BaseModel):
    token: str


class ErpBomRecalcRequest(BaseModel):
    items: List[dict]
    calc_mode: str = "unit"
    batch_qty: float = 1.0
    factory_markup_pct: float = 0.0
    pricing_mode: str = "MARKUP_PCT"
    pricing_value: Optional[float] = None
    factory_cost: Optional[float] = None
    rounding_mode: str = "NONE"


class ErpBomSaveRequest(BaseModel):
    id: Optional[int] = None
    bom_name: str
    material_bar_code: Optional[str] = ""
    material_name: Optional[str] = ""
    source_type: Optional[str] = "STANDARD"
    source_file: Optional[str] = ""
    calc_mode: str = "unit"
    batch_qty: float = 1.0
    factory_markup_pct: Optional[float] = None
    pricing_mode: Optional[str] = None
    pricing_value: Optional[float] = None
    factory_cost: Optional[float] = None
    rounding_mode: Optional[str] = None
    notes: Optional[str] = ""
    items: List[dict]


class ErpBomPushCostRequest(BaseModel):
    bar_code: str = ""
    material_name: str = ""
    sync_to_ae: bool = False
    factory_markup_pct: Optional[float] = None
    pricing_mode: Optional[str] = None
    pricing_value: Optional[float] = None
    rounding_mode: Optional[str] = None


class ErpBomConfigRequest(BaseModel):
    default_markup_pct: float = 0.0
    apply_to_existing: bool = False
    default_pricing_mode: str = "MARKUP_PCT"
    default_pricing_value: Optional[float] = None
    default_rounding_mode: str = "NONE"


class MasterMaterialUpdateRequest(BaseModel):
    material_code: Optional[str] = None
    part_name: Optional[str] = None
    spec: Optional[str] = None
    footprint: Optional[str] = None
    mpn: Optional[str] = None
    brand: Optional[str] = None
    lcsc_code: Optional[str] = None
    unit: Optional[str] = None
    pack_unit: Optional[str] = None
    pack_qty: Optional[float] = None
    default_supplier: Optional[str] = None
    default_depot_id: Optional[int] = None
    default_loss_rate: Optional[float] = None
    std_price: Optional[float] = None
    notes: Optional[str] = None


class SupplierQuoteUpsertRequest(BaseModel):
    id: Optional[int] = None
    supplier_name: str
    brand: str = ""
    alt_mpn: str = ""
    vendor_sku: str = ""
    moq: float = 1.0
    raw_price: float = 0.0
    tax_included: bool = True
    tax_rate_pct: float = 13.0
    lead_time_days: int = 1
    valid_until: str = ""
    is_preferred: bool = False
    is_active: bool = True
    remark: str = ""


class RecalcUsingMaterialRequest(BaseModel):
    new_price: Optional[float] = None


class MergeMasterMaterialsRequest(BaseModel):
    target_material_id: int
    source_material_ids: List[int]


class OptimalAnalyzeRequest(BaseModel):
    bom_plans: List[dict]
    include_expired: bool = False
    max_lead_time_days: Optional[int] = None


class ApplyOptimalRequest(BaseModel):
    include_expired: bool = False
    max_lead_time_days: Optional[int] = None


_BOM_SCHEMA_INITIALIZED = False
_V2_SCHEMA_INITIALIZED = False


def _ensure_bom_ready():
    global _BOM_SCHEMA_INITIALIZED
    if not _BOM_SCHEMA_INITIALIZED:
        ensure_erp_bom_schema_and_menu()
        _BOM_SCHEMA_INITIALIZED = True


def _ensure_v2_ready():
    global _V2_SCHEMA_INITIALIZED
    if not _V2_SCHEMA_INITIALIZED:
        ensure_v2_domain_schema_and_menu()
        _V2_SCHEMA_INITIALIZED = True


@app.on_event("startup")
def _startup_init_erp_bom():
    try:
        _ensure_bom_ready()
    except Exception:
        pass
    try:
        _ensure_v2_ready()
    except Exception:
        pass


def _get_tenant_id(request: Request) -> int:
    user_ctx = getattr(request.state, "user", None)
    if isinstance(user_ctx, dict) and user_ctx.get("tenantId"):
        return int(user_ctx["tenantId"])
    return 63


def _is_tenant_manager(user_ctx: Optional[dict]) -> bool:
    if not user_ctx:
        return False
    login_name = str(user_ctx.get("loginName", "")).lower()
    return login_name == "admin" or str(user_ctx.get("userId")) == str(user_ctx.get("tenantId"))


def _get_allowed_shop_ids(request: Request) -> Optional[List[int]]:
    ext_ctx = getattr(request.state, "ext_ctx", None)
    if isinstance(ext_ctx, dict) and ext_ctx.get("shop_ids"):
        return [int(x) for x in ext_ctx["shop_ids"]]
    return None


def _with_shop_quota(lic: dict) -> dict:
    used_shops = 0
    if AE_PLUGIN_ACTIVE:
        from backend.database import get_db_connection
        conn = get_db_connection()
        try:
            used_shops = int(conn.execute("SELECT COUNT(*) FROM shops").fetchone()[0])
        finally:
            conn.close()
    max_shops = int(lic.get("max_shops", 0) or 0)
    remaining_shops = max(0, max_shops - used_shops) if lic.get("valid") else 0
    return {
        **lic,
        "used_shops": used_shops,
        "remaining_shops": remaining_shops,
    }


@app.get("/api/health")
def api_health():
    return {
        "status": "ok",
        "service": "company-suite",
        "app_version": _resolve_app_version(),
        "db_schema_version": DB_SCHEMA_VERSION,
        "mode": get_app_mode(),
        "env": APP_ENV,
        "env_prefix": ENV_PREFIX,
        "domain": CS_DOMAIN,
        "public_url": CS_PUBLIC_URL,
        "ae_public_url": AE_PUBLIC_URL,
        "plugins": [p["id"] for p in get_enabled_plugins()],
    }


@app.get("/ae/api/health")
def api_ae_health(request: FastApiRequest):
    if not request.scope.get("env_prefix_matched"):
        raise HTTPException(status_code=404, detail=f"请使用带环境前缀的插件地址 {ENV_PREFIX}/ae")
    return api_health()


@app.get("/api/system/plugins")
def api_system_plugins():
    return {"plugins": get_enabled_plugins()}


@app.get("/api/license/status")
def api_license_status():
    if AE_LICENSE_MODE == "off" or not AE_PLUGIN_ACTIVE:
        return {
            "valid": True,
            "status_code": "DEV_BYPASS",
            "status_text": "开发/测试环境免授权模式",
            "plan_name": "开发测试模式",
            "edition": "dev",
            "days_left": 999,
            "max_shops": 999,
            "used_shops": 0,
            "remaining_shops": 999,
            "license_mode": AE_LICENSE_MODE,
        }
    return _with_shop_quota(safe_get_license_status())


@app.post("/api/license/activate")
def api_activate_license(req: ActivateLicenseRequest):
    try:
        lic = _with_shop_quota(safe_activate_license(req.token))
        sync_license_to_erp_tenant(lic)
        return lic
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/auth/captcha")
async def api_auth_captcha():
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        resp = await client.get(f"{ERP_BASE_URL}/user/randomImage")
    return JSONResponse(status_code=resp.status_code, content=resp.json())


@app.post("/api/auth/login")
async def api_auth_login(req: UnifiedLoginRequest, request: FastApiRequest):
    headers = {"Content-Type": "application/json"}
    if request.client:
        headers["X-Forwarded-For"] = request.client.host
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        resp = await client.post(
            f"{ERP_BASE_URL}/user/login",
            json={"loginName": req.loginName, "password": req.password, "code": req.code, "uuid": req.uuid},
            headers=headers,
        )
    return JSONResponse(status_code=resp.status_code, content=resp.json())


@app.post("/api/auth/logout")
async def api_auth_logout(request: FastApiRequest):
    token = request.headers.get("X-Access-Token")
    invalidate_token_cache(token)
    if token:
        try:
            async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
                await client.get(f"{ERP_BASE_URL}/user/logout", headers={"X-Access-Token": token})
        except Exception:
            pass
    return {"code": 200, "success": True}


@app.post("/api/auth/change-password")
async def api_auth_change_password(req: ChangePasswordRequest, request: FastApiRequest):
    user_ctx = getattr(request.state, "user", None)
    token = request.headers.get("X-Access-Token", "")
    if not user_ctx or not token:
        raise HTTPException(status_code=401, detail="请先登录")
    new_pwd = (req.new_password or "").strip()
    if len(new_pwd) < 6:
        raise HTTPException(status_code=400, detail="新密码长度不能少于 6 位")
    if new_pwd == "123456":
        raise HTTPException(status_code=400, detail="商业生产环境禁止将密码设置为出厂默认密码 123456")
    old_md5 = hashlib.md5((req.old_password or "").encode("utf-8")).hexdigest()
    new_md5 = hashlib.md5(new_pwd.encode("utf-8")).hexdigest()
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        resp = await client.put(
            f"{ERP_BASE_URL}/user/updatePwd",
            headers={"X-Access-Token": token},
            json={
                "userId": user_ctx["userId"],
                "oldpassword": old_md5,
                "password": new_md5,
            },
        )
    body = resp.json()
    status_flag = (body.get("data") or {}).get("status")
    if body.get("code") == 200 and status_flag == 1:
        invalidate_token_cache(token)
        return {"success": True, "message": "密码修改成功"}
    if status_flag == 2:
        raise HTTPException(status_code=400, detail="原密码输入不正确")
    raise HTTPException(status_code=400, detail=str((body.get("data") or {}).get("message") or body.get("data") or "修改密码失败"))


@app.get("/api/auth/me")
def api_auth_me(request: FastApiRequest):
    user_ctx = getattr(request.state, "user", None)
    enriched = dict(user_ctx) if isinstance(user_ctx, dict) else user_ctx
    if isinstance(enriched, dict):
        enriched["isManager"] = _is_tenant_manager(enriched)
    return {
        "user": enriched,
        "app_mode": get_app_mode(),
        "license_mode": AE_LICENSE_MODE,
        "plugins": get_enabled_plugins(),
    }


def _is_local_port_listening(listen_port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.08)
        try:
            return s.connect_ex(("127.0.0.1", int(listen_port))) == 0
        except Exception:
            return False


@app.get("/api/system/lan-info")
def api_system_lan_info(request: FastApiRequest):
    fwd_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    fwd_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    req_port = request.url.port
    if not req_port and ":" in fwd_host:
        try:
            req_port = int(fwd_host.rsplit(":", 1)[1])
        except ValueError:
            req_port = None
    port = req_port or (443 if fwd_proto == "https" else 8000)
    ips = get_lan_ips()

    ip_urls = []
    for ip in ips:
        up = f"http://{ip}:{port}{ENV_PREFIX}"
        if up not in ip_urls:
            ip_urls.append(up)
    if not ip_urls:
        ip_urls.append(f"http://127.0.0.1:{port}{ENV_PREFIX}")

    ae_ip_urls = [f"{u.rstrip('/')}/ae/" for u in ip_urls]

    return {
        "env": APP_ENV,
        "env_prefix": ENV_PREFIX,
        "app_mode": get_app_mode(),
        "domain": "",
        "public_url": f"{ip_urls[0]}/jshERP-boot/",
        "ae_domain": "",
        "ae_public_url": ae_ip_urls[0],
        "port": port,
        "lan_ips": ips,
        "urls": [],
        "ae_domain_urls": [],
        "ip_urls": ip_urls,
        "ae_ip_urls": ae_ip_urls,
    }


@app.get("/api/system/backups")
def api_list_backups():
    return {"backups": list_backups()}


@app.post("/api/system/backups")
def api_create_backup(req: CreateBackupRequest):
    try:
        return create_migration_or_backup_bundle(secondary_dir=req.secondary_dir)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/system/backups/download/{filename}")
def api_download_backup(filename: str):
    safe_name = Path(filename).name
    target = (BACKUPS_DIR / safe_name).resolve()
    if not target.is_relative_to(BACKUPS_DIR.resolve()) or not target.exists():
        raise HTTPException(status_code=404, detail="备份文件不存在")
    return FileResponse(target, filename=safe_name, media_type="application/zip")


@app.get("/api/system/diagnostics")
def api_download_diagnostics():
    data = create_diagnostics_zip()
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=CompanySuite_Diagnostics.zip"},
    )


# ==================== 景芯智ERP 原生 BOM 成本核算（不依赖速卖通插件） ====================
@app.get("/api/erp-bom/template")
def api_erp_bom_template():
    data = generate_bom_template_xlsx()
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=JingXinZhi_ERP_BOM_Template.xlsx"},
    )


@app.get("/api/erp-bom/materials/search")
def api_erp_bom_search_materials(
    q: str = "",
    limit: int = 30,
    material_type: str = "PRODUCT",
    request: FastApiRequest = None,
):
    token = request.headers.get("X-Access-Token", "") if request else ""
    try:
        mt = None if (material_type or "").upper() == "ALL" else (material_type or "PRODUCT")
        return {"items": search_erp_materials(token, q=q, limit=min(max(limit, 1), 100), material_type=mt)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-bom/price-book")
def api_erp_bom_price_book(q: str = "", limit: int = 100, request: FastApiRequest = None):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return {"items": list_price_book(tenant_id=tenant_id, q=q, limit=limit)}


@app.post("/api/erp-bom/preview")
async def api_erp_bom_preview(
    request: FastApiRequest,
    file: UploadFile = File(...),
    custom_name: Optional[str] = Form(None),
):
    _ensure_bom_ready()
    fname = Path(file.filename or "bom.xlsx").name
    ext = Path(fname).suffix.lower()
    if ext not in (".xlsx", ".xls", ".csv"):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx / .xls / .csv 格式的 BOM 表格")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="BOM 文件大小不能超过 15MB")
    tenant_id = _get_tenant_id(request)
    try:
        return preview_bom_file(raw, fname, tenant_id=tenant_id, custom_name=custom_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BOM 解析失败: {e}")


@app.get("/api/erp-bom/config")
def api_erp_bom_get_config(request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return get_bom_config(tenant_id)


@app.post("/api/erp-bom/config")
def api_erp_bom_set_config(req: ErpBomConfigRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    return update_bom_config(
        tenant_id=tenant_id,
        default_markup_pct=req.default_markup_pct,
        apply_to_existing=req.apply_to_existing,
        operator_name=op,
        default_pricing_mode=req.default_pricing_mode,
        default_pricing_value=req.default_pricing_value,
        default_rounding_mode=req.default_rounding_mode,
    )


@app.post("/api/erp-bom/recalc")
def api_erp_bom_recalc(req: ErpBomRecalcRequest):
    return compute_item_and_summary(
        req.items,
        calc_mode=req.calc_mode,
        batch_qty=req.batch_qty,
        factory_markup_pct=req.factory_markup_pct,
        pricing_mode=req.pricing_mode,
        pricing_value=req.pricing_value,
        factory_cost=req.factory_cost,
        rounding_mode=req.rounding_mode,
    )


@app.get("/api/erp-bom")
def api_erp_bom_list(
    q: str = "",
    bar_code: str = "",
    unbound_only: bool = False,
    request: FastApiRequest = None,
):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return {
        "items": list_erp_boms(
            tenant_id=tenant_id,
            q=q,
            bar_code=bar_code,
            unbound_only=unbound_only,
        )
    }


@app.post("/api/erp-bom")
def api_erp_bom_save(req: ErpBomSaveRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    try:
        return save_bom_record(tenant_id=tenant_id, payload=req.dict(), operator_name=op)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-bom/suppliers")
def api_erp_bom_suppliers(request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return {"items": list_erp_suppliers(tenant_id=tenant_id)}


@app.get("/api/erp-bom/depots")
def api_erp_bom_depots(request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return {"items": list_erp_depots(tenant_id=tenant_id)}


@app.put("/api/erp-bom/depots/{depot_id}/default")
def api_erp_bom_set_default_depot(depot_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    try:
        return {"items": set_default_erp_depot(tenant_id=tenant_id, depot_id=depot_id)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-bom/master-materials")
def api_erp_bom_master_materials(q: str = "", request: FastApiRequest = None):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return {"items": list_master_materials(tenant_id=tenant_id, q=q)}


@app.delete("/api/erp-bom/master-materials/quotes/{quote_id}")
def api_erp_bom_delete_quote(quote_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    try:
        return delete_supplier_quote(tenant_id=tenant_id, quote_id=quote_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/erp-bom/master-materials/{material_id}")
def api_erp_bom_master_material_detail(material_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    detail = get_master_material_detail(material_id=material_id, tenant_id=tenant_id)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该公共物料")
    return detail


@app.put("/api/erp-bom/master-materials/{material_id}")
def api_erp_bom_update_master_material(material_id: int, req: MasterMaterialUpdateRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    try:
        return update_master_material_meta(material_id=material_id, tenant_id=tenant_id, payload=req.dict(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-bom/master-materials/{material_id}/quotes")
def api_erp_bom_upsert_quote(material_id: int, req: SupplierQuoteUpsertRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    try:
        return upsert_supplier_quote(tenant_id=tenant_id, material_id=material_id, payload=req.dict())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-bom/master-materials/{material_id}/recalc-boms")
def api_erp_bom_recalc_using_material(material_id: int, req: RecalcUsingMaterialRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    try:
        return recalc_boms_using_material(
            tenant_id=tenant_id,
            material_id=material_id,
            new_price=req.new_price,
            operator_name=op,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-bom/master-materials/{material_id}/stock")
async def api_erp_bom_adjust_stock(material_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    body = await request.json()
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    try:
        return adjust_material_stock(
            tenant_id=tenant_id,
            material_id=material_id,
            warehouse_type=str(body.get("warehouse_type") or "FACTORY"),
            mode=str(body.get("mode") or "SET"),
            qty=float(body.get("qty") or 0.0),
            remark=str(body.get("remark") or ""),
            operator_name=op,
            creator_id=user_ctx.get("userId"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-bom/master-materials/{material_id}/stock-logs")
def api_erp_bom_stock_logs(material_id: int, request: FastApiRequest, limit: int = 50):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return {"items": list_material_stock_logs(tenant_id=tenant_id, material_id=material_id, limit=limit)}


@app.get("/api/erp-bom/production-plans")
def api_erp_production_plans_list(
    request: FastApiRequest,
    q: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
    page_size: int = 20,
):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    return list_production_plans(
        tenant_id=tenant_id,
        q=q,
        status=status,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@app.post("/api/erp-bom/production-plans")
async def api_erp_production_plans_create(request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    body = await request.json()
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    try:
        return create_production_plan(
            tenant_id=tenant_id,
            payload=body,
            operator_name=op,
            creator_id=user_ctx.get("userId"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-bom/production-plans/{plan_id}")
def api_erp_production_plans_detail(plan_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    det = get_production_plan_detail(tenant_id=tenant_id, plan_id=plan_id)
    if not det:
        raise HTTPException(status_code=404, detail="未找到该生产计划")
    return det


@app.put("/api/erp-bom/production-plans/{plan_id}/status")
async def api_erp_production_plans_status(plan_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    body = await request.json()
    try:
        return update_production_plan_status(tenant_id=tenant_id, plan_id=plan_id, status=str(body.get("status") or ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-bom/production-plans/{plan_id}")
def api_erp_production_plans_delete(plan_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    if not delete_production_plan(tenant_id=tenant_id, plan_id=plan_id):
        raise HTTPException(status_code=404, detail="未找到该生产计划")
    return {"success": True}


@app.post("/api/erp-bom/optimal-analyze")
def api_erp_bom_optimal_analyze(req: OptimalAnalyzeRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    try:
        return analyze_bom_optimal_cost(
            tenant_id=tenant_id,
            bom_plans=req.bom_plans,
            include_expired=req.include_expired,
            max_lead_time_days=req.max_lead_time_days,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-bom/optimal-export")
def api_erp_bom_optimal_export(req: OptimalAnalyzeRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    try:
        analysis = analyze_bom_optimal_cost(
            tenant_id=tenant_id,
            bom_plans=req.bom_plans,
            include_expired=req.include_expired,
            max_lead_time_days=req.max_lead_time_days,
        )
        data = export_optimal_bom_xlsx(analysis)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=Optimal_BOM_Cost_Report.xlsx"},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-bom/{bom_id}")
def api_erp_bom_detail(bom_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    detail = get_erp_bom_detail(bom_id, tenant_id=tenant_id)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该 BOM 成本方案")
    return detail


@app.post("/api/erp-bom/{bom_id}/clone")
def api_erp_bom_clone(bom_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    try:
        return clone_erp_bom(bom_id=bom_id, tenant_id=tenant_id, operator_name=op)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-bom/{bom_id}")
def api_erp_bom_delete(bom_id: int, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    if not delete_erp_bom(bom_id, tenant_id=tenant_id):
        raise HTTPException(status_code=404, detail="未找到该 BOM 成本方案")
    return {"success": True}


@app.post("/api/erp-bom/{bom_id}/apply-optimal")
def api_erp_bom_apply_optimal(bom_id: int, req: ApplyOptimalRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    user_ctx = getattr(request.state, "user", None) or {}
    op = str(user_ctx.get("username") or user_ctx.get("loginName") or "")
    try:
        return apply_optimal_cost_to_bom(
            tenant_id=tenant_id,
            bom_id=bom_id,
            include_expired=req.include_expired,
            max_lead_time_days=req.max_lead_time_days,
            operator_name=op,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-bom/{bom_id}/push-erp")
def api_erp_bom_push_erp(bom_id: int, req: ErpBomPushCostRequest, request: FastApiRequest):
    _ensure_bom_ready()
    tenant_id = _get_tenant_id(request)
    token = request.headers.get("X-Access-Token", "")
    try:
        return push_bom_cost_to_erp_material(
            bom_id=bom_id,
            tenant_id=tenant_id,
            bar_code=req.bar_code,
            material_name=req.material_name,
            token=token,
            sync_to_ae=req.sync_to_ae,
            factory_markup_pct=req.factory_markup_pct,
            pricing_mode=req.pricing_mode,
            pricing_value=req.pricing_value,
            rounding_mode=req.rounding_mode,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== V2 领域服务：分批收货 / 质检单(IQC/FQC) / 委外加工单 ====================
def _get_erp_actor(request: FastApiRequest):
    user_ctx = getattr(request.state, "user", None) or {}
    tenant_id = _get_tenant_id(request)
    user_id = int(user_ctx.get("userId") or tenant_id or 63)
    username = str(user_ctx.get("username") or user_ctx.get("loginName") or "admin")
    return tenant_id, user_id, username


@app.get("/api/erp-v2/purchase-orders/pending-receive")
def api_v2_po_pending_receive_list(request: FastApiRequest, q: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return {"items": list_pending_receive_purchase_orders(tenant_id=tenant_id, q=q)}


@app.post("/api/erp-v2/purchase-orders/progress-batch")
async def api_v2_po_progress_batch(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    body = await request.json()
    po_nos = body.get("po_nos") if isinstance(body, dict) else []
    return {"progress": get_purchase_orders_progress_batch(tenant_id=tenant_id, po_nos=po_nos or [])}


@app.get("/api/erp-v2/purchase-orders/{po_no}/receiving")
def api_v2_po_receiving_summary(po_no: str, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    try:
        return get_purchase_order_receiving_summary(tenant_id=tenant_id, po_no=po_no)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/purchase-orders/{po_no}/partial-receive")
async def api_v2_po_partial_receive(po_no: str, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_partial_receive_batch(
            tenant_id=tenant_id,
            user_id=user_id,
            username=username,
            po_no=po_no,
            payload=body if isinstance(body, dict) else {},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/quality-inspections")
def api_v2_qc_list(
    request: FastApiRequest,
    qc_type: str = "",
    status: str = "",
    q: str = "",
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    st_val = int(status) if str(status).strip().isdigit() else None
    return {"items": list_quality_inspections(tenant_id=tenant_id, qc_type=qc_type, status=st_val, q=q)}


@app.post("/api/erp-v2/quality-inspections")
async def api_v2_qc_create(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_quality_inspection(
            tenant_id=tenant_id,
            username=username,
            payload=body if isinstance(body, dict) else {},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/quality-inspections/{qc_id}/judge")
async def api_v2_qc_judge(qc_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return judge_quality_inspection(
            tenant_id=tenant_id,
            user_id=user_id,
            username=username,
            qc_id=qc_id,
            payload=body if isinstance(body, dict) else {},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-v2/quality-inspections/{qc_id}")
def api_v2_qc_invalidate(qc_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    try:
        return invalidate_quality_inspection(tenant_id=tenant_id, username=username, qc_id=qc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/outsource-orders")
def api_v2_outsource_list(request: FastApiRequest, status: str = "", q: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return {"items": list_outsource_orders(tenant_id=tenant_id, status=status, q=q)}


@app.get("/api/erp-v2/outsource-orders/{wo_id}")
def api_v2_outsource_detail(wo_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    try:
        return get_outsource_order_detail(tenant_id=tenant_id, wo_id=wo_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/erp-v2/outsource-orders")
async def api_v2_outsource_create(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_outsource_order(
            tenant_id=tenant_id,
            username=username,
            payload=body if isinstance(body, dict) else {},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/outsource-orders/{wo_id}/issue")
async def api_v2_outsource_issue(wo_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    raw_depot_id = None
    auto_approve = True
    issue_mode = "PACK"
    item_quantities = None
    try:
        body = await request.json()
        if isinstance(body, dict):
            if body.get("raw_depot_id"):
                raw_depot_id = int(body["raw_depot_id"])
            if "auto_approve" in body:
                auto_approve = bool(body["auto_approve"])
            if body.get("issue_mode"):
                issue_mode = str(body["issue_mode"])
            if body.get("item_quantities") is not None:
                item_quantities = body["item_quantities"]
    except Exception:
        pass
    try:
        return issue_outsource_materials(
            tenant_id=tenant_id,
            user_id=user_id,
            username=username,
            wo_id=wo_id,
            raw_depot_id=raw_depot_id,
            auto_approve=auto_approve,
            issue_mode=issue_mode,
            item_quantities=item_quantities,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/outsource-orders/{wo_id}/complete")
async def api_v2_outsource_complete(wo_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return complete_outsource_order(
            tenant_id=tenant_id,
            user_id=user_id,
            username=username,
            wo_id=wo_id,
            payload=body if isinstance(body, dict) else {},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/outsource-orders/{wo_id}/return-materials")
async def api_v2_outsource_return(wo_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return return_outsource_materials(
            tenant_id=tenant_id,
            user_id=user_id,
            username=username,
            wo_id=wo_id,
            payload=body if isinstance(body, dict) else {},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-v2/outsource-orders/{wo_id}")
def api_v2_outsource_invalidate(wo_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    try:
        return invalidate_outsource_order(tenant_id=tenant_id, username=username, wo_id=wo_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/erp-v2/materials/{material_id}/position")
async def api_v2_update_material_position(material_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    body = await request.json()
    pos = str((body or {}).get("shelf_position") or (body or {}).get("position") or "")
    dep_raw = (body or {}).get("depot_id")
    dep_id = int(dep_raw) if dep_raw and str(dep_raw).isdigit() else None
    try:
        return update_material_shelf_position(tenant_id=tenant_id, material_id=material_id, position=pos, depot_id=dep_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== 仓库货架/仓位管理 API ====================
from backend.erp_v2_domain import (
    list_depot_locations,
    get_depot_location_materials,
    create_depot_location,
    batch_generate_depot_locations,
    update_depot_location,
    invalidate_depot_location,
    search_warehouse_materials,
    preview_bom_for_assemble,
)


@app.get("/api/erp-v2/depot-locations")
def api_v2_depot_locations_list(
    request: FastApiRequest,
    depot_id: Optional[int] = None,
    zone: str = "",
    enabled: str = "",
    q: str = "",
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return {"items": list_depot_locations(tenant_id=tenant_id, depot_id=depot_id, zone=zone, enabled=enabled, q=q)}


@app.get("/api/erp-v2/depot-locations/{loc_id}/materials")
def api_v2_depot_location_materials(loc_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    try:
        return get_depot_location_materials(tenant_id=tenant_id, loc_id=loc_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/erp-v2/depot-locations")
async def api_v2_depot_location_create(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_depot_location(tenant_id=tenant_id, username=username, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/depot-locations/batch-generate")
async def api_v2_depot_location_batch_gen(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return batch_generate_depot_locations(tenant_id=tenant_id, username=username, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/erp-v2/depot-locations/{loc_id}")
async def api_v2_depot_location_update(loc_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    try:
        return update_depot_location(tenant_id=tenant_id, username=username, loc_id=loc_id, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-v2/depot-locations/{loc_id}")
def api_v2_depot_location_delete(loc_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    try:
        return invalidate_depot_location(tenant_id=tenant_id, username=username, loc_id=loc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/warehouse/materials")
def api_v2_warehouse_materials(
    request: FastApiRequest,
    depot_id: Optional[int] = None,
    q: str = "",
    material_type: str = "ALL",
    limit: int = 60,
    expand_sku: bool = False,
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return {
        "items": search_warehouse_materials(
            tenant_id=tenant_id,
            depot_id=depot_id,
            q=q,
            material_type=material_type,
            limit=limit,
            expand_sku=expand_sku,
        )
    }


@app.post("/api/erp-v2/materials/shelf-putaway")
async def api_v2_material_shelf_putaway(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    depot_id = int(body.get("depot_id") or 0)
    allocations = body.get("allocations") or []
    try:
        return record_multi_shelf_putaway(
            tenant_id=tenant_id, username=username, depot_id=depot_id, allocations=allocations
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/materials/{material_id}/stock-breakdown")
def api_v2_material_stock_breakdown(material_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return get_material_live_stock_breakdown(tenant_id=tenant_id, material_id=material_id)


@app.get("/api/erp-v2/warehouse/stock-matrix")
def api_v2_warehouse_stock_matrix(
    request: FastApiRequest,
    material_ids: str = "",
    bar_codes: str = "",
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    mids = [int(x.strip()) for x in (material_ids or "").split(",") if x.strip().isdigit()]
    bcs = [x.strip() for x in (bar_codes or "").split(",") if x.strip()]
    return get_warehouse_stock_matrix(tenant_id=tenant_id, material_ids=mids, bar_codes=bcs)


@app.get("/api/erp-v2/warehouse/bom-assemble-preview")
def api_v2_warehouse_bom_assemble_preview(
    request: FastApiRequest,
    bom_id: int,
    qty: float = 1.0,
    raw_depot_id: Optional[int] = None,
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    try:
        return preview_bom_for_assemble(
            tenant_id=tenant_id, bom_id=bom_id, qty=qty, raw_depot_id=raw_depot_id
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== 方案 B：V2 独立订单域 API（请购单 / 采购订单 / 销售订单彻底切离 jsh_depot_head） ====================
import json as _v2_json
from backend.erp_v2_orders import (
    _parse_ids as _v2_parse_ids,
    _fail as _v2_fail,
    v2_list_purchase_applies,
    v2_get_purchase_apply_items,
    v2_save_purchase_apply,
    v2_audit_purchase_applies,
    v2_delete_purchase_applies,
    v2_force_close_purchase_applies,
    v2_list_purchase_orders,
    v2_get_purchase_order_items,
    v2_save_purchase_order,
    v2_audit_purchase_orders,
    v2_update_purchase_order_exec,
    v2_delete_purchase_orders,
    v2_force_close_purchase_orders,
    v2_list_sale_orders,
    v2_get_sale_order_items,
    v2_save_sale_order,
    v2_audit_sale_orders,
    v2_delete_sale_orders,
    v2_force_close_sale_orders,
    v2_find_order_by_number,
    v2_get_downstream_bills,
)


def _v2_parse_info_rows(body: dict):
    info_raw = (body or {}).get("info")
    rows_raw = (body or {}).get("rows")
    info = _v2_json.loads(info_raw) if isinstance(info_raw, str) else (info_raw or {})
    rows = _v2_json.loads(rows_raw) if isinstance(rows_raw, str) else (rows_raw or [])
    return info, rows


# --- 1) 请购单 V2 ---
@app.get("/api/erp-v2/orders/purchase-apply/list")
def api_v2_pa_list(request: FastApiRequest, currentPage: int = 1, pageSize: int = 10, search: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_list_purchase_applies(tenant_id, currentPage, pageSize, search)


@app.get("/api/erp-v2/orders/purchase-apply/items")
def api_v2_pa_items(request: FastApiRequest, headerId: int = 0, isReadOnly: str = "0"):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_get_purchase_apply_items(tenant_id, headerId, isReadOnly)


@app.post("/api/erp-v2/orders/purchase-apply/add")
async def api_v2_pa_add(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    try:
        info, rows = _v2_parse_info_rows(await request.json())
        return v2_save_purchase_apply(tenant_id, user_id, username, info, rows, is_edit=False)
    except ValueError as e:
        return _v2_fail(str(e))


@app.put("/api/erp-v2/orders/purchase-apply/edit")
async def api_v2_pa_edit(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    try:
        info, rows = _v2_parse_info_rows(await request.json())
        return v2_save_purchase_apply(tenant_id, user_id, username, info, rows, is_edit=True)
    except ValueError as e:
        return _v2_fail(str(e))


@app.post("/api/erp-v2/orders/purchase-apply/audit")
async def api_v2_pa_audit(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    ids = _v2_parse_ids((body or {}).get("ids"))
    return v2_audit_purchase_applies(tenant_id, user_id, username, ids, str((body or {}).get("status") or "1"), str((body or {}).get("auditRemark") or ""))


@app.delete("/api/erp-v2/orders/purchase-apply/delete")
def api_v2_pa_delete(request: FastApiRequest, id: int = 0):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    return v2_delete_purchase_applies(tenant_id, username, [id] if id else [])


@app.delete("/api/erp-v2/orders/purchase-apply/deleteBatch")
def api_v2_pa_delete_batch(request: FastApiRequest, ids: str = ""):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    return v2_delete_purchase_applies(tenant_id, username, _v2_parse_ids(ids))


@app.post("/api/erp-v2/orders/purchase-apply/forceCloseBatch")
async def api_v2_pa_force_close(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    return v2_force_close_purchase_applies(tenant_id, username, _v2_parse_ids((body or {}).get("ids")))


# --- 2) 采购订单 V2 ---
@app.get("/api/erp-v2/orders/purchase-order/list")
def api_v2_po_list(request: FastApiRequest, currentPage: int = 1, pageSize: int = 10, search: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_list_purchase_orders(tenant_id, currentPage, pageSize, search)


@app.get("/api/erp-v2/orders/purchase-order/items")
def api_v2_po_items(request: FastApiRequest, headerId: int = 0, isReadOnly: str = "0"):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_get_purchase_order_items(tenant_id, headerId, isReadOnly)


@app.post("/api/erp-v2/orders/purchase-order/add")
async def api_v2_po_add(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    try:
        info, rows = _v2_parse_info_rows(await request.json())
        return v2_save_purchase_order(tenant_id, user_id, username, info, rows, is_edit=False)
    except ValueError as e:
        return _v2_fail(str(e))


@app.put("/api/erp-v2/orders/purchase-order/edit")
async def api_v2_po_edit(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    try:
        info, rows = _v2_parse_info_rows(await request.json())
        return v2_save_purchase_order(tenant_id, user_id, username, info, rows, is_edit=True)
    except ValueError as e:
        return _v2_fail(str(e))


@app.post("/api/erp-v2/orders/purchase-order/audit")
async def api_v2_po_audit(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    ids = _v2_parse_ids((body or {}).get("ids"))
    return v2_audit_purchase_orders(tenant_id, username, ids, str((body or {}).get("status") or "1"), str((body or {}).get("auditRemark") or ""))


@app.post("/api/erp-v2/orders/purchase-order/exec")
async def api_v2_po_exec(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    pid = (body or {}).get("id")
    org = (body or {}).get("organId")
    org_id = int(org) if org and str(org).isdigit() else None
    return v2_update_purchase_order_exec(
        tenant_id, user_id, username,
        [int(pid)] if pid and str(pid).isdigit() else [],
        org_id,
        str((body or {}).get("purchaseChannel") or ""),
        str((body or {}).get("purchasePlatform") or ""),
        str((body or {}).get("externalOrderNo") or ""),
        str((body or {}).get("deliveryMethod") or "EXPRESS"),
        str((body or {}).get("expressCompany") or ""),
        str((body or {}).get("trackingNo") or ""),
        is_batch=False,
    )


@app.post("/api/erp-v2/orders/purchase-order/batch-exec")
async def api_v2_po_batch_exec(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    body = await request.json()
    ids = _v2_parse_ids((body or {}).get("ids"))
    return v2_update_purchase_order_exec(
        tenant_id, user_id, username,
        ids,
        None,
        str((body or {}).get("purchaseChannel") or ""),
        str((body or {}).get("purchasePlatform") or ""),
        str((body or {}).get("externalOrderNo") or ""),
        str((body or {}).get("deliveryMethod") or "EXPRESS"),
        str((body or {}).get("expressCompany") or ""),
        str((body or {}).get("trackingNo") or ""),
        is_batch=True,
    )


@app.delete("/api/erp-v2/orders/purchase-order/delete")
def api_v2_po_delete(request: FastApiRequest, id: int = 0):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    return v2_delete_purchase_orders(tenant_id, username, [id] if id else [])


@app.delete("/api/erp-v2/orders/purchase-order/deleteBatch")
def api_v2_po_delete_batch(request: FastApiRequest, ids: str = ""):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    return v2_delete_purchase_orders(tenant_id, username, _v2_parse_ids(ids))


@app.post("/api/erp-v2/orders/purchase-order/forceCloseBatch")
async def api_v2_po_force_close(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    return v2_force_close_purchase_orders(tenant_id, username, _v2_parse_ids((body or {}).get("ids")))


# --- 3) 销售订单 V2 ---
@app.get("/api/erp-v2/orders/sale-order/list")
def api_v2_so_list(request: FastApiRequest, currentPage: int = 1, pageSize: int = 10, search: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_list_sale_orders(tenant_id, currentPage, pageSize, search)


@app.get("/api/erp-v2/orders/sale-order/items")
def api_v2_so_items(request: FastApiRequest, headerId: int = 0, isReadOnly: str = "0"):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_get_sale_order_items(tenant_id, headerId, isReadOnly)


@app.post("/api/erp-v2/orders/sale-order/add")
async def api_v2_so_add(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    try:
        info, rows = _v2_parse_info_rows(await request.json())
        return v2_save_sale_order(tenant_id, user_id, username, info, rows, is_edit=False)
    except ValueError as e:
        return _v2_fail(str(e))


@app.put("/api/erp-v2/orders/sale-order/edit")
async def api_v2_so_edit(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, username = _get_erp_actor(request)
    try:
        info, rows = _v2_parse_info_rows(await request.json())
        return v2_save_sale_order(tenant_id, user_id, username, info, rows, is_edit=True)
    except ValueError as e:
        return _v2_fail(str(e))


@app.post("/api/erp-v2/orders/sale-order/audit")
async def api_v2_so_audit(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    ids = _v2_parse_ids((body or {}).get("ids"))
    return v2_audit_sale_orders(tenant_id, username, ids, str((body or {}).get("status") or "1"), str((body or {}).get("auditRemark") or ""))


@app.delete("/api/erp-v2/orders/sale-order/delete")
def api_v2_so_delete(request: FastApiRequest, id: int = 0):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    return v2_delete_sale_orders(tenant_id, username, [id] if id else [])


@app.delete("/api/erp-v2/orders/sale-order/deleteBatch")
def api_v2_so_delete_batch(request: FastApiRequest, ids: str = ""):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    return v2_delete_sale_orders(tenant_id, username, _v2_parse_ids(ids))


@app.post("/api/erp-v2/orders/sale-order/forceCloseBatch")
async def api_v2_so_force_close(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, username = _get_erp_actor(request)
    body = await request.json()
    return v2_force_close_sale_orders(tenant_id, username, _v2_parse_ids((body or {}).get("ids")))


# --- 4) 跨订单查询与关联下游 ---
@app.get("/api/erp-v2/orders/by-number")
def api_v2_order_by_number(request: FastApiRequest, number: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_find_order_by_number(tenant_id, number)


@app.get("/api/erp-v2/orders/downstream")
def api_v2_order_downstream(request: FastApiRequest, number: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return v2_get_downstream_bills(tenant_id, number)


# ==================== 可插拔挂载：AliExpress 核心业务 + 跨系统联动 ====================
if AE_PLUGIN_ACTIVE:
    from backend.ae_plugin import mount_ae_plugin

    mount_ae_plugin(
        app,
        get_allowed_shop_ids=_get_allowed_shop_ids,
        get_extension_preset_key=get_or_create_bundled_extension_key,
    )

    @app.get("/api/system/extension-keys")
    def api_list_ext_keys():
        return {"items": list_extension_keys()}

    @app.post("/api/system/extension-keys")
    def api_create_ext_key(req: CreateExtKeyRequest):
        return create_extension_key(req.label, req.shop_ids)

    @app.delete("/api/system/extension-keys/{key_id}")
    def api_revoke_ext_key(key_id: int):
        return {"success": revoke_extension_key(key_id)}

    @app.get("/api/bridge/depots")
    def api_bridge_depots(request: FastApiRequest):
        token = request.headers.get("X-Access-Token", "")
        try:
            return ensure_erp_depots(token)
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/api/bridge/materials/search")
    def api_bridge_search_materials(
        request: FastApiRequest,
        q: str = "",
        depot_id: Optional[int] = None,
        limit: int = 30,
        material_type: str = "PRODUCT",
    ):
        token = request.headers.get("X-Access-Token", "")
        mt = None if (material_type or "").upper() == "ALL" else (material_type or "PRODUCT")
        return {"items": search_erp_materials(token, q=q, depot_id=depot_id, limit=limit, material_type=mt)}

    @app.get("/api/bridge/skus/mappings")
    def api_bridge_sku_mappings(
        request: FastApiRequest,
        shop_id: Optional[int] = None,
        depot_id: Optional[int] = None,
        q: str = "",
        only_unmapped: bool = False,
    ):
        token = request.headers.get("X-Access-Token", "")
        return {
            "items": get_sku_mappings_with_stock(
                token,
                shop_id=shop_id,
                depot_id=depot_id,
                q=q,
                only_unmapped=only_unmapped,
            )
        }

    @app.post("/api/bridge/skus/batch-bind")
    def api_bridge_batch_bind_skus(req: BatchBindSkusRequest, request: FastApiRequest):
        token = request.headers.get("X-Access-Token", "")
        try:
            return batch_bind_sku_mappings(
                token=token,
                items=req.items,
                bindings=req.bindings,
                default_depot_id=req.default_depot_id,
                sync_cost=req.sync_cost,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/bridge/skus/{sku_id}/bind")
    def api_bridge_bind_sku(sku_id: str, req: BindSkuRequest):
        return bind_sku_mapping(sku_id, req.shop_id, req.bindings, req.default_depot_id)

    @app.post("/api/bridge/cost/sync-from-erp")
    def api_bridge_sync_cost_from_erp(request: FastApiRequest, shop_id: Optional[int] = None):
        token = request.headers.get("X-Access-Token", "")
        return sync_cost_from_erp(token, shop_id=shop_id)

    @app.post("/api/bridge/shipments/sync-to-erp")
    def api_bridge_sync_shipments(req: SyncShipmentsRequest, request: FastApiRequest):
        token = request.headers.get("X-Access-Token", "")
        user_ctx = getattr(request.state, "user", None) or {}
        try:
            return sync_shipments_to_erp(
                token, req.shipment_ids, depot_id=req.depot_id, auto_audit=req.auto_audit, operator_user_id=user_ctx.get("userId")
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/bridge/finance/sync-to-erp")
    def api_bridge_sync_finance(req: SyncFinanceRequest, request: FastApiRequest):
        token = request.headers.get("X-Access-Token", "")
        user_ctx = getattr(request.state, "user", None) or {}
        try:
            return sync_finance_to_erp(token, req.shop_id, req.month, operator_user_id=user_ctx.get("userId"))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/bridge/sync-logs")
    def api_bridge_sync_logs(limit: int = 100):
        return {"items": list_sync_logs(limit=limit)}


# ==================== V2 财务管理统一 API（账户实时余额 / 资金流水 / 应收应付核销 / 费用收支） ====================
from backend.erp_v2_finance import (
    get_finance_overview,
    get_finance_ledger,
    create_account_transfer,
    get_receivables_data,
    settle_receivables,
    get_payables_data,
    settle_payables,
    list_expenses_and_income,
    create_expense_or_income,
    audit_finance_voucher,
    invalidate_finance_voucher,
    reverse_finance_voucher,
    list_in_out_items,
    create_in_out_item,
    delete_in_out_item,
)


@app.get("/api/erp-v2/finance/overview")
def api_v2_finance_overview(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return get_finance_overview(tenant_id=tenant_id)


@app.get("/api/erp-v2/finance/ledger")
def api_v2_finance_ledger(
    request: FastApiRequest,
    account_id: Optional[int] = None,
    direction: str = "ALL",
    q: str = "",
    begin_date: str = "",
    end_date: str = "",
    limit: int = 300,
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return get_finance_ledger(
        tenant_id=tenant_id,
        account_id=account_id,
        direction=direction,
        q=q,
        begin_date=begin_date,
        end_date=end_date,
        limit=limit,
    )


@app.post("/api/erp-v2/finance/transfer")
async def api_v2_finance_transfer(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_account_transfer(tenant_id=tenant_id, user_id=user_id, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/finance/receivables")
def api_v2_finance_receivables(
    request: FastApiRequest,
    customer_id: Optional[int] = None,
    q: str = "",
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return get_receivables_data(tenant_id=tenant_id, customer_id=customer_id, q=q)


@app.post("/api/erp-v2/finance/receivables/settle")
async def api_v2_finance_receivables_settle(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return settle_receivables(tenant_id=tenant_id, user_id=user_id, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/finance/payables")
def api_v2_finance_payables(
    request: FastApiRequest,
    supplier_id: Optional[int] = None,
    q: str = "",
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return get_payables_data(tenant_id=tenant_id, supplier_id=supplier_id, q=q)


@app.post("/api/erp-v2/finance/payables/settle")
async def api_v2_finance_payables_settle(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return settle_payables(tenant_id=tenant_id, user_id=user_id, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/finance/expenses")
def api_v2_finance_expenses(
    request: FastApiRequest,
    biz_type: str = "",
    q: str = "",
):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return list_expenses_and_income(tenant_id=tenant_id, biz_type=biz_type, q=q)


@app.post("/api/erp-v2/finance/expenses")
async def api_v2_finance_expenses_create(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_expense_or_income(tenant_id=tenant_id, user_id=user_id, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/finance/vouchers/{ah_id}/audit")
async def api_v2_finance_voucher_audit(ah_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return audit_finance_voucher(
            tenant_id=tenant_id,
            ah_id=ah_id,
            status=str((body or {}).get("status") or ""),
            audit_remark=str((body or {}).get("auditRemark") or (body or {}).get("audit_remark") or ""),
            allow_overdraft=bool((body or {}).get("allow_overdraft", False)),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/erp-v2/finance/vouchers/{ah_id}/reverse")
async def api_v2_finance_voucher_reverse(ah_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, user_id, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return reverse_finance_voucher(
            tenant_id=tenant_id,
            user_id=user_id,
            ah_id=ah_id,
            reason=str((body or {}).get("reason") or (body or {}).get("remark") or ""),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-v2/finance/vouchers/{ah_id}")
def api_v2_finance_voucher_delete(ah_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    try:
        return invalidate_finance_voucher(tenant_id=tenant_id, ah_id=ah_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/erp-v2/finance/in-out-items")
def api_v2_finance_in_out_items_list(request: FastApiRequest, biz_type: str = ""):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    return {"items": list_in_out_items(tenant_id=tenant_id, biz_type=biz_type)}


@app.post("/api/erp-v2/finance/in-out-items")
async def api_v2_finance_in_out_items_create(request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    body = await request.json()
    try:
        return create_in_out_item(tenant_id=tenant_id, payload=body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/erp-v2/finance/in-out-items/{item_id}")
def api_v2_finance_in_out_items_delete(item_id: int, request: FastApiRequest):
    _ensure_v2_ready()
    tenant_id, _, _ = _get_erp_actor(request)
    try:
        return delete_in_out_item(tenant_id=tenant_id, item_id=item_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== 反向代理至 jshERP-boot (景芯智ERP 主系统) ====================
@app.api_route("/jshERP-boot/{proxy_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
async def proxy_jsherp_boot(proxy_path: str, request: FastApiRequest):
    target_url = f"{ERP_BASE_URL}/{proxy_path}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"
    fwd_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in ("host", "content-length", "connection")
    }
    body = await request.body()
    try:
        async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
            upstream = await client.request(
                method=request.method,
                url=target_url,
                headers=fwd_headers,
                content=body,
            )
    except Exception as exc:
        return JSONResponse(status_code=502, content={"code": 502, "data": f"ERP后台服务未就绪: {exc}"})

    excluded = {"content-encoding", "transfer-encoding", "connection", "content-length"}
    resp_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in excluded}
    return Response(content=upstream.content, status_code=upstream.status_code, headers=resp_headers)


# ==================== 主入口跳转至景芯智ERP，速卖通工作台动态挂载在 /{APP_ENV}/ae/ ====================
@app.get("/")
def serve_erp_home():
    return RedirectResponse(url=f"{ENV_PREFIX}/jshERP-boot/", status_code=302)


def _no_cache_file(file_path: Path) -> FileResponse:
    return FileResponse(
        file_path,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/ae")
def redirect_ae_root():
    return RedirectResponse(url=f"{ENV_PREFIX}/ae/", status_code=302)


if AE_PLUGIN_ACTIVE and FRONTEND_DIST.exists():
    frontend_root = FRONTEND_DIST.resolve()
    app.mount("/ae/assets", StaticFiles(directory=str(frontend_root / "assets")), name="ae-assets")
    app.mount("/assets", StaticFiles(directory=str(frontend_root / "assets")), name="assets")

    @app.get("/ae/{full_path:path}")
    def serve_ae_frontend(full_path: str):
        index_file = frontend_root / "index.html"
        if full_path:
            requested_file = (frontend_root / full_path).resolve()
            if requested_file.is_relative_to(frontend_root) and requested_file.exists() and requested_file.is_file():
                return FileResponse(requested_file)
        return _no_cache_file(index_file)

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        if full_path:
            requested_file = (frontend_root / full_path).resolve()
            if requested_file.is_relative_to(frontend_root) and requested_file.exists() and requested_file.is_file():
                return FileResponse(requested_file)
        return RedirectResponse(url=f"{ENV_PREFIX}/jshERP-boot/", status_code=302)
else:
    @app.get("/ae/{full_path:path}")
    def ae_plugin_disabled(full_path: str):
        return HTMLResponse(
            status_code=200,
            headers={"X-AE-Plugin": "disabled"},
            content=f"<html><body style='font-family:sans-serif;padding:40px;background:#f0f2f5;'>"
            "<h3>当前版本为纯净版景芯智ERP</h3><p>尚未安装或未启用「速卖通全托管」业务插件。</p>"
            f"<p><a href='{ENV_PREFIX}/jshERP-boot/'>返回景芯智ERP 主页</a></p></body></html>",
        )

    @app.get("/{full_path:path}")
    def fallback_to_erp(full_path: str):
        return RedirectResponse(url=f"{ENV_PREFIX}/jshERP-boot/", status_code=302)


if __name__ == "__main__":
    import os
    from backend.host_config import serve_uvicorn_dual_stack
    listen_port = int(os.environ.get("CS_PORT") or os.environ.get("PORT") or "8000")
    serve_uvicorn_dual_stack("backend.main:app", port=listen_port, log_level="info")
