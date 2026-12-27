"""
CompanySuite / 景芯智ERP — 商业授权激活码签发控制台（仅限作者本机使用，严禁打包分发！）

安全设计要点：
1. 仅监听 127.0.0.1 本地回环地址（禁止 0.0.0.0 暴露局域网/公网）。
2. 私钥严格从 keys/ed25519_private.pem 读取，绝不通过接口、响应头或日志外泄。
3. 所有状态变更 POST 接口强制校验 HttpOnly 会话 Cookie + 随机 CSRF Token + 同源校验 + 频控限流。
4. 全量响应强制启用严格 CSP（无 unsafe-inline / unsafe-eval）、X-Frame-Options: DENY、nosniff、no-store。
5. 发卡记录保存在本地 tools/keygen_history.db（已在 .gitignore 排除），遵循审计字段、中文注释与逻辑作废规范。

启动方式：
  python tools/keygen_web.py
  python tools/keygen_web.py --port 18888 --no-browser
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import webbrowser
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import uvicorn
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

# ── 目录与密钥路径（严格限制在本机仓库根目录内）────────────────────────────────
ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(__file__).resolve().parent
KEYS_DIR = (ROOT_DIR / "keys").resolve()
PRIVATE_KEY_PATH = (KEYS_DIR / "ed25519_private.pem").resolve()
PUBLIC_KEY_PATH = (KEYS_DIR / "ed25519_public.pem").resolve()
UI_DIR = (TOOLS_DIR / "keygen_ui").resolve()
HISTORY_DB_PATH = (TOOLS_DIR / "keygen_history.db").resolve()

# 与 backend/license_mgr.py & tools/keygen.py 保持完全一致的套餐规格
PLANS: Dict[str, Dict[str, Any]] = {
    "TRIAL": {
        "code": "TRIAL",
        "name": "30天全功能试用版",
        "max_shops": 1,
        "max_users": 2,
        "allow_lan": False,
        "default_days": 30,
        "desc": "新客短期体验评估，含基础配额",
    },
    "STANDARD": {
        "code": "STANDARD",
        "name": "单店标准版",
        "max_shops": 2,
        "max_users": 2,
        "allow_lan": False,
        "default_days": 365,
        "desc": "个人卖家 / 小型单店日常运营",
    },
    "PRO": {
        "code": "PRO",
        "name": "多店团队专业版",
        "max_shops": 10,
        "max_users": 5,
        "allow_lan": False,
        "default_days": 365,
        "desc": "多店铺与多成员协作（推荐主力套餐）",
    },
    "ENTERPRISE": {
        "code": "ENTERPRISE",
        "name": "企业局域网协同版",
        "max_shops": 10,
        "max_users": 15,
        "allow_lan": True,
        "default_days": 365,
        "desc": "支持企业局域网多终端协同与高配额",
    },
}

MACHINE_ID_STRICT_RE = re.compile(r"^AE-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$")
MACHINE_ID_CUSTOM_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_-]+")

# ── 运行期安全状态（零硬编码密钥；每次启动使用 OS CSPRNG 动态生成）──────────────
# TODO(security): 本工具为作者本机 127.0.0.1 离线发卡控制台，未部署至公网；若未来迁移为远程发卡服务，
# 必须部署在 HTTPS/TLS 之后、启用 Cookie Secure 标记、接入 OAuth2/MFA 身份认证并将私钥迁入 KMS。
_SESSION_COOKIE_NAME = "cs_keygen_sid"
_SESSION_TTL_SEC = 12 * 3600
_SESSIONS_LOCK = threading.Lock()
_SESSIONS: Dict[str, Tuple[str, float]] = {}  # sid -> (csrf_token, expires_at)

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: Dict[str, Deque[float]] = defaultdict(deque)
_RATE_WINDOW_SEC = 60.0
_RATE_MAX_REQUESTS = 120

_BOUND_PORT = 18888


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _format_ts(ts: int) -> str:
    if not ts:
        return "永久有效"
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _load_keypair():
    """加载本地 Ed25519 私钥与公钥，并做路径边界与配对一致性校验。"""
    keys_prefix = str(KEYS_DIR) + os.sep
    if not str(PRIVATE_KEY_PATH).startswith(keys_prefix) or not str(PUBLIC_KEY_PATH).startswith(keys_prefix):
        raise RuntimeError("密钥路径越界，已拒绝加载")
    if not PRIVATE_KEY_PATH.exists():
        raise FileNotFoundError(f"未找到签名私钥: {PRIVATE_KEY_PATH}，请先运行 python tools/keygen.py init-keys")

    priv_key = serialization.load_pem_private_key(PRIVATE_KEY_PATH.read_bytes(), password=None)
    derived_pub_pem = priv_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    pub_matches = True
    if PUBLIC_KEY_PATH.exists():
        pub_matches = hmac.compare_digest(
            PUBLIC_KEY_PATH.read_bytes().strip(),
            derived_pub_pem.strip(),
        )
    fingerprint = hashlib.sha256(derived_pub_pem).hexdigest()[:16].upper()
    return priv_key, priv_key.public_key(), derived_pub_pem.decode("utf-8").strip(), fingerprint, pub_matches


# ── SQLite 发卡历史台账（遵循审计字段 + 中文注释 + 逻辑作废规范）────────────────
def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(HISTORY_DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _init_history_db() -> None:
    with _get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS license_issue_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,                               -- 主键ID
                customer TEXT NOT NULL DEFAULT '',                                  -- 客户名称
                machine_id TEXT NOT NULL,                                           -- 绑定硬件机器码（* 表示不限机器）
                plan TEXT NOT NULL,                                                 -- 套餐代码：TRIAL/STANDARD/PRO/ENTERPRISE
                plan_name TEXT NOT NULL DEFAULT '',                                 -- 套餐中文名称
                max_shops INTEGER NOT NULL DEFAULT 1,                               -- 授权店铺数量上限
                max_users INTEGER NOT NULL DEFAULT 2,                               -- 授权员工账号上限
                allow_lan INTEGER NOT NULL DEFAULT 0,                               -- 是否允许局域网协同：0关闭 1开启
                days INTEGER NOT NULL DEFAULT 365,                                  -- 授权有效天数：0表示永久买断
                issued_at INTEGER NOT NULL DEFAULT 0,                               -- 签发时间戳（秒）
                expire_at INTEGER NOT NULL DEFAULT 0,                               -- 到期时间戳（秒，0表示永久）
                expire_at_str TEXT NOT NULL DEFAULT '永久有效',                      -- 到期时间可读字符串
                token TEXT NOT NULL,                                                -- 完整 Ed25519 签名激活码（AE1.xxx.yyy）
                nonce TEXT NOT NULL DEFAULT '',                                     -- 签发随机盐（防重放与唯一标识）
                remark TEXT NOT NULL DEFAULT '',                                    -- 发卡备注说明
                create_time TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),   -- 创建时间
                update_time TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),   -- 更新时间
                create_user TEXT NOT NULL DEFAULT 'author',                         -- 创建人
                update_user TEXT NOT NULL DEFAULT 'author',                         -- 更新人
                is_valid INTEGER NOT NULL DEFAULT 0                                 -- 是否有效：0有效 1无效（逻辑作废）
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_license_issue_log_valid_id ON license_issue_log (is_valid, id DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_license_issue_log_machine ON license_issue_log (machine_id)"
        )
        conn.commit()


# ── 会话 / CSRF / 频控工具 ─────────────────────────────────────────────────────
def _issue_session() -> Tuple[str, str]:
    now = time.time()
    sid = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    with _SESSIONS_LOCK:
        # 清理已过期会话，限制内存占用
        expired = [k for k, (_, exp) in _SESSIONS.items() if exp <= now]
        for k in expired:
            _SESSIONS.pop(k, None)
        _SESSIONS[sid] = (csrf, now + _SESSION_TTL_SEC)
    return sid, csrf


def _get_session_csrf(sid: Optional[str]) -> Optional[str]:
    if not sid:
        return None
    now = time.time()
    with _SESSIONS_LOCK:
        item = _SESSIONS.get(sid)
        if not item:
            return None
        csrf, exp = item
        if exp <= now:
            _SESSIONS.pop(sid, None)
            return None
        return csrf


def _check_rate_limit(client_ip: str) -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        dq = _RATE_BUCKETS[client_ip]
        while dq and (now - dq[0]) > _RATE_WINDOW_SEC:
            dq.popleft()
        if len(dq) >= _RATE_MAX_REQUESTS:
            return False
        dq.append(now)
        return True


def _is_allowed_host(host_header: str) -> bool:
    h = (host_header or "").strip().lower()
    allowed = {
        f"127.0.0.1:{_BOUND_PORT}",
        f"localhost:{_BOUND_PORT}",
        "127.0.0.1",
        "localhost",
    }
    return h in allowed


def _verify_csrf_and_origin(request: Request) -> None:
    sid = request.cookies.get(_SESSION_COOKIE_NAME)
    expected_csrf = _get_session_csrf(sid)
    if not expected_csrf:
        raise HTTPException(status_code=401, detail="会话已过期，请刷新页面后重试")
    provided_csrf = request.headers.get("X-CSRF-Token", "").strip()
    if not provided_csrf or not hmac.compare_digest(provided_csrf, expected_csrf):
        raise HTTPException(status_code=403, detail="安全校验失败（CSRF 令牌无效），请刷新页面")

    origin = (request.headers.get("Origin") or "").strip().lower()
    allowed_origins = {
        f"http://127.0.0.1:{_BOUND_PORT}",
        f"http://localhost:{_BOUND_PORT}",
    }
    if origin and origin not in allowed_origins:
        raise HTTPException(status_code=403, detail="禁止跨源访问本地发卡控制台")


# ── Pydantic 请求模型（严格白名单校验）──────────────────────────────────────────
class IssueRequest(BaseModel):
    machine_id: str = Field(..., min_length=1, max_length=64)
    allow_custom_machine: bool = False
    plan: str = Field("PRO", min_length=1, max_length=20)
    days: int = Field(365, ge=0, le=36500)
    max_shops: int = Field(0, ge=0, le=9999)
    max_users: int = Field(0, ge=0, le=9999)
    allow_lan: bool = False
    customer: str = Field("", max_length=100)
    remark: str = Field("", max_length=300)


class VerifyRequest(BaseModel):
    token: str = Field(..., min_length=5, max_length=4096)


class InvalidateRequest(BaseModel):
    id: int = Field(..., ge=1)


class DownloadLicRequest(BaseModel):
    token: str = Field(..., min_length=5, max_length=4096)
    customer: str = Field("", max_length=100)
    plan: str = Field("PRO", max_length=20)


# ── FastAPI 应用（关闭 Swagger / OpenAPI 暴露）───────────────────────────────────
app = FastAPI(
    title="CompanySuite 本地发卡控制台",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # 1. 仅允许 GET / POST / HEAD
    if request.method not in ("GET", "POST", "HEAD"):
        return JSONResponse(status_code=405, content={"detail": "不支持的请求方法"})

    # 2. 防止 DNS Rebinding：强制校对 Host 为本机回环
    host = request.headers.get("host", "")
    if host and not _is_allowed_host(host):
        return JSONResponse(status_code=403, content={"detail": "禁止非本机 Host 访问"})

    # 3. 滑动窗口频控
    client_ip = request.client.host if request.client else "127.0.0.1"
    if not _check_rate_limit(client_ip):
        return JSONResponse(status_code=429, content={"detail": "请求过于频繁，请稍后再试"})

    response: Response = await call_next(request)

    # 4. 统一强安全响应头（严格 CSP，禁用内联脚本与框架嵌入）
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


def _safe_static_file(filename: str) -> Path:
    base_name = os.path.basename(filename)
    if base_name != filename or base_name not in ("index.html", "style.css", "app.js"):
        raise HTTPException(status_code=404, detail="资源不存在")
    target = (UI_DIR / base_name).resolve()
    ui_prefix = str(UI_DIR) + os.sep
    if not str(target).startswith(ui_prefix) or not target.is_file():
        raise HTTPException(status_code=404, detail="资源不存在")
    return target


@app.get("/")
def serve_index(request: Request):
    index_path = _safe_static_file("index.html")
    resp = FileResponse(str(index_path), media_type="text/html; charset=utf-8")
    existing_sid = request.cookies.get(_SESSION_COOKIE_NAME)
    if not _get_session_csrf(existing_sid):
        sid, _ = _issue_session()
        resp.set_cookie(
            key=_SESSION_COOKIE_NAME,
            value=sid,
            httponly=True,
            samesite="strict",
            path="/",
            max_age=_SESSION_TTL_SEC,
        )
    return resp


@app.get("/static/{filename}")
def serve_static(filename: str):
    path = _safe_static_file(filename)
    media = "text/css; charset=utf-8" if filename.endswith(".css") else "application/javascript; charset=utf-8"
    return FileResponse(str(path), media_type=media)


@app.get("/api/bootstrap")
def api_bootstrap(request: Request, response: Response):
    sid = request.cookies.get(_SESSION_COOKIE_NAME)
    csrf = _get_session_csrf(sid)
    if not csrf:
        sid, csrf = _issue_session()
        response.set_cookie(
            key=_SESSION_COOKIE_NAME,
            value=sid,
            httponly=True,
            samesite="strict",
            path="/",
            max_age=_SESSION_TTL_SEC,
        )
    try:
        _, _, _, fingerprint, pub_matches = _load_keypair()
        key_ready = True
        key_error = ""
    except Exception:
        fingerprint = ""
        pub_matches = False
        key_ready = False
        key_error = "本地私钥未就绪，请检查 keys/ed25519_private.pem"

    return {
        "csrf_token": csrf,
        "key_ready": key_ready,
        "key_error": key_error,
        "key_fingerprint": fingerprint,
        "pub_matches": pub_matches,
        "plans": list(PLANS.values()),
    }


@app.post("/api/issue")
def api_issue(req: IssueRequest, request: Request):
    _verify_csrf_and_origin(request)

    plan_code = req.plan.strip().upper()
    if plan_code not in PLANS:
        raise HTTPException(status_code=400, detail="不支持的套餐版本")

    machine_id = req.machine_id.strip().upper()
    if machine_id != "*":
        if req.allow_custom_machine:
            if not MACHINE_ID_CUSTOM_RE.match(machine_id):
                raise HTTPException(status_code=400, detail="自定义机器码仅允许 3~64 位字母、数字、连字符或下划线")
        elif not MACHINE_ID_STRICT_RE.match(machine_id):
            raise HTTPException(
                status_code=400,
                detail="机器码格式应为 AE-XXXX-XXXX-XXXX-XXXX（或填写 * 表示通用测试码）",
            )

    try:
        priv_key, _, _, _, _ = _load_keypair()
    except Exception:
        raise HTTPException(status_code=500, detail="本地签名私钥加载失败，请检查 keys/ed25519_private.pem")

    plan_meta = PLANS[plan_code]
    now_ts = int(time.time())
    days = int(req.days)
    expire_at = 0 if days <= 0 else now_ts + days * 86400
    max_shops = int(req.max_shops) if req.max_shops > 0 else int(plan_meta["max_shops"])
    max_users = int(req.max_users) if req.max_users > 0 else int(plan_meta["max_users"])
    allow_lan = bool(req.allow_lan or plan_meta["allow_lan"])
    customer = req.customer.strip()
    remark = req.remark.strip()
    nonce = secrets.token_hex(4)

    payload = {
        "v": 1,
        "machine_id": machine_id,
        "plan": plan_code,
        "max_shops": max_shops,
        "max_users": max_users,
        "allow_lan": allow_lan,
        "issued_at": now_ts,
        "expire_at": expire_at,
        "customer": customer,
        "nonce": nonce,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig_bytes = priv_key.sign(payload_bytes)
    token = f"AE1.{_b64u_encode(payload_bytes)}.{_b64u_encode(sig_bytes)}"
    expire_at_str = _format_ts(expire_at)
    issued_at_str = _format_ts(now_ts)
    now_str = _now_str()

    with _get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO license_issue_log (
                customer, machine_id, plan, plan_name, max_shops, max_users, allow_lan,
                days, issued_at, expire_at, expire_at_str, token, nonce, remark,
                create_time, update_time, create_user, update_user, is_valid
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'author', 'author', 0)
            """,
            (
                customer,
                machine_id,
                plan_code,
                plan_meta["name"],
                max_shops,
                max_users,
                1 if allow_lan else 0,
                days,
                now_ts,
                expire_at,
                expire_at_str,
                token,
                nonce,
                remark,
                now_str,
                now_str,
            ),
        )
        record_id = int(cur.lastrowid)
        conn.commit()

    return {
        "id": record_id,
        "token": token,
        "customer": customer,
        "machine_id": machine_id,
        "plan": plan_code,
        "plan_name": plan_meta["name"],
        "max_shops": max_shops,
        "max_users": max_users,
        "allow_lan": allow_lan,
        "days": days,
        "issued_at": now_ts,
        "issued_at_str": issued_at_str,
        "expire_at": expire_at,
        "expire_at_str": expire_at_str,
        "nonce": nonce,
        "remark": remark,
    }


@app.post("/api/verify")
def api_verify(req: VerifyRequest, request: Request):
    _verify_csrf_and_origin(request)

    token = req.token.strip()
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "AE1":
        return {"valid": False, "reason": "INVALID_FORMAT", "message": "激活码格式无效（必须为 AE1.<载荷>.<签名>）"}

    try:
        _, pub_key, _, _, _ = _load_keypair()
    except Exception:
        raise HTTPException(status_code=500, detail="本地密钥加载失败")

    try:
        payload_bytes = _b64u_decode(parts[1])
        sig_bytes = _b64u_decode(parts[2])
        pub_key.verify(sig_bytes, payload_bytes)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except InvalidSignature:
        return {"valid": False, "reason": "INVALID_SIGNATURE", "message": "Ed25519 签名校验不通过（激活码被篡改、漏复制或非本套私钥签发）"}
    except Exception:
        return {"valid": False, "reason": "MALFORMED_PAYLOAD", "message": "激活码编码损坏，无法解析载荷"}

    now_ts = int(time.time())
    expire_at = int(payload.get("expire_at", 0) or 0)
    issued_at = int(payload.get("issued_at", 0) or 0)
    plan_code = str(payload.get("plan", "")).upper()
    plan_meta = PLANS.get(plan_code, {"name": plan_code, "max_shops": 0, "max_users": 0, "allow_lan": False})
    expired = bool(expire_at > 0 and now_ts > expire_at)
    days_left = 9999 if expire_at <= 0 else max(0, (expire_at - now_ts + 86399) // 86400)

    return {
        "valid": not expired,
        "signature_ok": True,
        "expired": expired,
        "reason": "EXPIRED" if expired else "VALID",
        "message": "签名真实有效，但该授权已过期" if expired else "Ed25519 签名验证通过，授权有效",
        "detail": {
            "version": payload.get("v", 1),
            "customer": str(payload.get("customer", "")),
            "machine_id": str(payload.get("machine_id", "")),
            "plan": plan_code,
            "plan_name": plan_meta["name"],
            "max_shops": int(payload.get("max_shops", plan_meta["max_shops"])),
            "max_users": int(payload.get("max_users", plan_meta["max_users"])),
            "allow_lan": bool(payload.get("allow_lan", plan_meta["allow_lan"])),
            "issued_at_str": _format_ts(issued_at) if issued_at else "-",
            "expire_at_str": _format_ts(expire_at),
            "days_remaining": days_left,
            "nonce": str(payload.get("nonce", "")),
        },
    }


@app.get("/api/history")
def api_history(
    request: Request,
    q: str = "",
    plan: str = "",
    page: int = 1,
    page_size: int = 20,
):
    sid = request.cookies.get(_SESSION_COOKIE_NAME)
    if not _get_session_csrf(sid):
        raise HTTPException(status_code=401, detail="会话无效，请刷新页面")

    safe_page = max(1, int(page))
    safe_size = min(200, max(1, int(page_size)))
    offset = (safe_page - 1) * safe_size

    clauses = ["is_valid = 0"]
    params: List[Any] = []
    kw = q.strip()
    if kw:
        like = f"%{kw}%"
        clauses.append("(customer LIKE ? OR machine_id LIKE ? OR remark LIKE ? OR nonce LIKE ?)")
        params.extend([like, like, like, like])
    plan_clean = plan.strip().upper()
    if plan_clean and plan_clean in PLANS:
        clauses.append("plan = ?")
        params.append(plan_clean)

    where_sql = " AND ".join(clauses)
    with _get_db() as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM license_issue_log WHERE {where_sql}", params).fetchone()[0])
        rows = conn.execute(
            f"""
            SELECT id, customer, machine_id, plan, plan_name, max_shops, max_users, allow_lan,
                   days, issued_at, expire_at, expire_at_str, token, nonce, remark, create_time
            FROM license_issue_log
            WHERE {where_sql}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, safe_size, offset],
        ).fetchall()

        stats_row = conn.execute(
            """
            SELECT COUNT(*) AS total_issued,
                   COUNT(DISTINCT machine_id) AS unique_machines,
                   SUM(CASE WHEN expire_at = 0 THEN 1 ELSE 0 END) AS lifetime_count
            FROM license_issue_log
            WHERE is_valid = 0
            """
        ).fetchone()

    items = []
    now_ts = int(time.time())
    for r in rows:
        exp_ts = int(r["expire_at"] or 0)
        items.append(
            {
                "id": int(r["id"]),
                "customer": str(r["customer"] or ""),
                "machine_id": str(r["machine_id"] or ""),
                "plan": str(r["plan"] or ""),
                "plan_name": str(r["plan_name"] or ""),
                "max_shops": int(r["max_shops"] or 0),
                "max_users": int(r["max_users"] or 0),
                "allow_lan": bool(r["allow_lan"]),
                "days": int(r["days"] or 0),
                "expire_at": exp_ts,
                "expire_at_str": str(r["expire_at_str"] or ""),
                "is_expired": bool(exp_ts > 0 and now_ts > exp_ts),
                "token": str(r["token"] or ""),
                "nonce": str(r["nonce"] or ""),
                "remark": str(r["remark"] or ""),
                "create_time": str(r["create_time"] or ""),
            }
        )

    return {
        "total": total,
        "page": safe_page,
        "page_size": safe_size,
        "items": items,
        "stats": {
            "total_issued": int(stats_row["total_issued"] or 0) if stats_row else 0,
            "unique_machines": int(stats_row["unique_machines"] or 0) if stats_row else 0,
            "lifetime_count": int(stats_row["lifetime_count"] or 0) if stats_row else 0,
        },
    }


@app.post("/api/history/invalidate")
def api_invalidate(req: InvalidateRequest, request: Request):
    """逻辑作废一条发卡记录（仅更新本地台账 is_valid=1，不物理删除）。"""
    _verify_csrf_and_origin(request)
    with _get_db() as conn:
        cur = conn.execute(
            "UPDATE license_issue_log SET is_valid = 1, update_time = ?, update_user = 'author' WHERE id = ? AND is_valid = 0",
            (_now_str(), req.id),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="记录不存在或已作废")
    return {"success": True, "id": req.id}


@app.post("/api/download-lic")
def api_download_lic(req: DownloadLicRequest, request: Request):
    _verify_csrf_and_origin(request)
    token = req.token.strip()
    if not token.startswith("AE1.") or len(token.split(".")) != 3:
        raise HTTPException(status_code=400, detail="无效的激活码格式")

    # 严格净化下载文件名（仅保留安全 ASCII，防止响应头注入与路径遍历）
    plan_slug = SAFE_FILENAME_RE.sub("", req.plan.upper())[:16] or "LICENSE"
    date_slug = datetime.now().strftime("%Y%m%d")
    nonce_slug = hashlib.sha256(token.encode("utf-8")).hexdigest()[:6].upper()
    filename = f"CompanySuite_{plan_slug}_{date_slug}_{nonce_slug}.lic"

    return PlainTextResponse(
        content=token,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


def main() -> None:
    global _BOUND_PORT
    parser = argparse.ArgumentParser(description="CompanySuite 本地商业授权激活码签发控制台")
    parser.add_argument("--port", type=int, default=18888, help="本地监听端口（默认 18888，仅绑定 127.0.0.1）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开系统浏览器")
    args = parser.parse_args()

    _BOUND_PORT = int(args.port)
    _init_history_db()

    url = f"http://127.0.0.1:{_BOUND_PORT}"
    print("============================================================")
    print("  景芯智ERP / CompanySuite 本地发卡控制台（仅限作者本机）")
    print(f"  访问地址: {url}")
    print(f"  私钥位置: {PRIVATE_KEY_PATH}")
    print(f"  台账文件: {HISTORY_DB_PATH}")
    print("  安全提示: 仅绑定 127.0.0.1，严禁将 tools/ 或 keys/ 分发给客户")
    print("============================================================")

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host="127.0.0.1", port=_BOUND_PORT, log_level="warning")


if __name__ == "__main__":
    main()
