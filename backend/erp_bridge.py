import hashlib
import json
import secrets
import time
from typing import Any, Dict, List, Optional

import httpx

try:
    from backend.database import get_db_connection, is_mysql_backend
except ImportError:
    get_db_connection = None  # type: ignore

    def is_mysql_backend() -> bool:
        return True

from backend.host_config import DATA_DIR, ERP_BASE_URL, ERP_INTERNAL_SECRET

# Short-lived in-memory cache for verified X-Access-Token sessions
_TOKEN_CACHE: Dict[str, Dict[str, Any]] = {}
_TOKEN_CACHE_TTL = 20.0


def _internal_headers(token: Optional[str] = None) -> Dict[str, str]:
    headers = {"X-Internal-Secret": ERP_INTERNAL_SECRET}
    if token:
        headers["X-Access-Token"] = token
    return headers


def verify_erp_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    now = time.time()
    cached = _TOKEN_CACHE.get(token)
    if cached and now - cached["ts"] < _TOKEN_CACHE_TTL:
        return cached["user"]

    try:
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            resp = client.get(f"{ERP_BASE_URL}/bridge/auth/verify", headers=_internal_headers(token))
        if resp.status_code != 200:
            return None
        payload = resp.json()
        if payload.get("code") == 200 and isinstance(payload.get("data"), dict) and payload["data"].get("valid"):
            user_info = dict(payload["data"])
            _TOKEN_CACHE[token] = {"ts": now, "user": user_info}
            return user_info
    except Exception:
        return None
    return None


def invalidate_token_cache(token: Optional[str] = None):
    if token:
        _TOKEN_CACHE.pop(token, None)
    else:
        _TOKEN_CACHE.clear()


def create_extension_key(label: str, shop_ids: Optional[List[int]] = None) -> Dict[str, Any]:
    raw_key = "CSK_" + secrets.token_urlsafe(24)
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    meta = {"label": label.strip() or "Chrome同步插件", "shop_ids": shop_ids or [], "prefix": raw_key[:10] + "..."}
    conn = get_db_connection()
    try:
        cur = conn.execute(
            "INSERT INTO sys_integration_auth (auth_type, subject_id, secret_hash, scope_json, enabled) VALUES ('EXTENSION_KEY', ?, ?, ?, 1)",
            (meta["label"], key_hash, json.dumps(meta, ensure_ascii=False)),
        )
        conn.commit()
        return {"id": cur.lastrowid, "key": raw_key, "label": meta["label"]}
    finally:
        conn.close()


def verify_extension_key(raw_key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw_key:
        return None
    key_hash = hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT id, subject_id, scope_json FROM sys_integration_auth WHERE auth_type = 'EXTENSION_KEY' AND secret_hash = ? AND enabled = 1",
            (key_hash,),
        ).fetchone()
        if not row:
            return None
        meta = json.loads(row["scope_json"] or "{}")
        return {"id": row["id"], "label": row["subject_id"], "meta": meta, "shop_ids": meta.get("shop_ids") or []}
    finally:
        conn.close()


def list_extension_keys() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT id, subject_id, scope_json, enabled, created_at FROM sys_integration_auth WHERE auth_type = 'EXTENSION_KEY' ORDER BY id DESC"
        ).fetchall()
        out = []
        for r in rows:
            meta = json.loads(r["scope_json"] or "{}")
            out.append({
                "id": r["id"],
                "label": r["subject_id"],
                "prefix": meta.get("prefix", "CSK_***"),
                "enabled": bool(r["enabled"]),
                "created_at": str(r["created_at"]),
            })
        return out
    finally:
        conn.close()


def revoke_extension_key(key_id: int) -> bool:
    conn = get_db_connection()
    try:
        cur = conn.execute(
            "UPDATE sys_integration_auth SET enabled = 0 WHERE id = ? AND auth_type = 'EXTENSION_KEY'",
            (key_id,),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_or_create_bundled_extension_key() -> str:
    """Return a reusable active X-Extension-Key for extension ZIP downloads."""
    key_file = DATA_DIR / ".ext_default_key"
    try:
        if key_file.exists():
            saved = key_file.read_text(encoding="utf-8").strip()
            if saved and verify_extension_key(saved):
                return saved
    except Exception:
        pass
    created = create_extension_key("浏览器插件自动授权")
    raw_key = str(created.get("key") or "").strip()
    if raw_key:
        try:
            key_file.parent.mkdir(parents=True, exist_ok=True)
            key_file.write_text(raw_key, encoding="utf-8")
        except Exception:
            pass
    return raw_key


def _erp_get(path: str, token: Optional[str] = None, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    with httpx.Client(timeout=15.0, trust_env=False) as client:
        resp = client.get(f"{ERP_BASE_URL}{path}", headers=_internal_headers(token), params=params)
    resp.raise_for_status()
    return resp.json()


def _erp_post(path: str, token: Optional[str] = None, json_body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    with httpx.Client(timeout=20.0, trust_env=False) as client:
        resp = client.post(f"{ERP_BASE_URL}{path}", headers=_internal_headers(token), json=json_body or {})
    resp.raise_for_status()
    return resp.json()


def ensure_erp_depots(token: str) -> Dict[str, Any]:
    res = _erp_get("/bridge/depots/ensure-ae", token=token)
    if res.get("code") != 200:
        raise RuntimeError(str(res.get("data", "无法获取ERP仓库")))
    return res["data"]


def search_erp_materials(
    token: str,
    q: str = "",
    depot_id: Optional[int] = None,
    limit: int = 30,
    material_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {"q": q, "limit": limit}
    if depot_id is not None:
        params["depotId"] = depot_id
    if material_type:
        params["materialType"] = material_type
    res = _erp_get("/bridge/materials/search", token=token, params=params)
    if res.get("code") != 200:
        return []
    return res.get("data") or []


def bind_sku_mapping(
    sku_id: str,
    shop_id: int,
    bindings: List[Dict[str, Any]],
    default_depot_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Bind one AE SKU to a single ERP material."""
    if not bindings or len(bindings) != 1:
        raise ValueError("仅允许单选 1 个 ERP 商品进行绑定保存")
    conn = get_db_connection()
    try:
        sku_row = conn.execute("SELECT sku_code FROM product_skus WHERE sku_id = ?", (sku_id,)).fetchone()
        sku_code = sku_row["sku_code"] if sku_row else ""
        conn.execute("DELETE FROM sku_erp_mapping WHERE sku_id = ?", (sku_id,))
        for b in bindings:
            conn.execute(
                """
                INSERT INTO sku_erp_mapping
                    (shop_id, sku_id, sku_code, erp_material_id, erp_material_extend_id, erp_bar_code, deduct_qty, default_depot_id, auto_sync_cost)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    shop_id,
                    sku_id,
                    sku_code,
                    int(b["erp_material_id"]),
                    int(b["erp_material_extend_id"]) if b.get("erp_material_extend_id") else None,
                    str(b["erp_bar_code"]),
                    float(b.get("deduct_qty") or 1.0),
                    default_depot_id,
                    1 if b.get("auto_sync_cost", True) else 0,
                ),
            )
        conn.commit()
        return {"success": True, "count": len(bindings)}
    finally:
        conn.close()


def batch_bind_sku_mappings(
    token: str,
    items: List[Dict[str, Any]],
    bindings: List[Dict[str, Any]],
    default_depot_id: Optional[int] = None,
    sync_cost: bool = True,
) -> Dict[str, Any]:
    """Batch bind N cross-shop AE SKUs to 1 ERP material (or 1:N combo) and optionally sync cost_price."""
    clean_items: List[Dict[str, Any]] = []
    seen_skus = set()
    for it in items or []:
        sid = str(it.get("sku_id") or "").strip()
        if not sid or sid in seen_skus:
            continue
        seen_skus.add(sid)
        clean_items.append({"sku_id": sid, "shop_id": it.get("shop_id")})

    if not clean_items:
        raise ValueError("请先勾选至少一个速卖通 SKU")
    if not bindings or len(bindings) != 1:
        raise ValueError("仅允许单选 1 个 ERP 商品进行绑定保存")

    ref_cost: Optional[float] = None
    if sync_cost and bindings:
        bc_list = list({str(b.get("erp_bar_code") or "").strip() for b in bindings if b.get("erp_bar_code")})
        stock_info: Dict[str, Dict[str, Any]] = {}
        if bc_list:
            res = _erp_post(
                "/bridge/materials/stock-batch",
                token=token,
                json_body={"barCodes": bc_list, "depotId": default_depot_id},
            )
            if res.get("code") == 200 and isinstance(res.get("data"), dict):
                stock_info.update(res["data"])
        cost_sum = 0.0
        for b in bindings:
            bc = str(b.get("erp_bar_code") or "").strip()
            qty_needed = float(b.get("deduct_qty") or 1.0)
            erp_price = float((stock_info.get(bc) or {}).get("purchaseDecimal") or 0.0)
            cost_sum += erp_price * qty_needed
        if cost_sum > 0:
            ref_cost = round(cost_sum, 4)

    conn = get_db_connection()
    bound_skus = 0
    cost_updated = 0
    try:
        for it in clean_items:
            sku_id = it["sku_id"]
            sku_row = conn.execute(
                "SELECT shop_id, sku_code FROM product_skus WHERE sku_id = ?",
                (sku_id,),
            ).fetchone()
            if not sku_row:
                continue
            shop_id = int(it["shop_id"]) if it.get("shop_id") is not None else int(sku_row["shop_id"] or 0)
            sku_code = sku_row["sku_code"] or ""
            conn.execute("DELETE FROM sku_erp_mapping WHERE sku_id = ?", (sku_id,))
            for b in bindings:
                conn.execute(
                    """
                    INSERT INTO sku_erp_mapping
                        (shop_id, sku_id, sku_code, erp_material_id, erp_material_extend_id, erp_bar_code, deduct_qty, default_depot_id, auto_sync_cost)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        shop_id,
                        sku_id,
                        sku_code,
                        int(b["erp_material_id"]),
                        int(b["erp_material_extend_id"]) if b.get("erp_material_extend_id") else None,
                        str(b["erp_bar_code"]),
                        float(b.get("deduct_qty") or 1.0),
                        default_depot_id,
                        1 if b.get("auto_sync_cost", True) else 0,
                    ),
                )
            bound_skus += 1
            if ref_cost is not None and ref_cost > 0:
                conn.execute(
                    "UPDATE product_skus SET cost_price = ?, updated_at = CURRENT_TIMESTAMP WHERE sku_id = ?",
                    (ref_cost, sku_id),
                )
                cost_updated += 1
        conn.commit()
        return {
            "success": True,
            "bound_skus": bound_skus,
            "binding_items_per_sku": len(bindings),
            "cost_updated": cost_updated,
            "ref_cost": ref_cost,
        }
    finally:
        conn.close()


def get_sku_mappings_with_stock(
    token: str,
    shop_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    q: str = "",
    only_unmapped: bool = False,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        where = []
        params: List[Any] = []
        if shop_id is not None:
            where.append("s.shop_id = ?")
            params.append(shop_id)
        if only_unmapped:
            where.append("NOT EXISTS (SELECT 1 FROM sku_erp_mapping m WHERE m.sku_id = s.sku_id)")
        if q.strip():
            like_q = f"%{q.strip()}%"
            where.append(
                "(s.sku_id LIKE ? OR s.sku_code LIKE ? OR s.product_title LIKE ? OR s.barcode LIKE ? OR s.color_spec LIKE ?)"
            )
            params.extend([like_q, like_q, like_q, like_q, like_q])
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        safe_limit = min(max(int(limit or 500), 1), 2000)
        skus = conn.execute(
            f"""
            SELECT s.sku_id, s.shop_id, sh.shop_name, s.product_title, s.sku_code, s.barcode,
                   s.color_spec, s.cost_price, s.supply_price, s.listing_status, s.safety_stock_days
            FROM product_skus s
            LEFT JOIN shops sh ON sh.shop_id = s.shop_id
            {where_sql}
            ORDER BY s.updated_at DESC
            LIMIT {safe_limit}
            """,
            params,
        ).fetchall()

        maps = conn.execute("SELECT * FROM sku_erp_mapping").fetchall()
        map_by_sku: Dict[str, List[Dict[str, Any]]] = {}
        bar_codes = set()
        for m in maps:
            d = dict(m)
            map_by_sku.setdefault(m["sku_id"], []).append(d)
            bar_codes.add(m["erp_bar_code"])

        stock_info: Dict[str, Dict[str, Any]] = {}
        bc_list = list(bar_codes)
        for i in range(0, len(bc_list), 100):
            res = _erp_post(
                "/bridge/materials/stock-batch",
                token=token,
                json_body={"barCodes": bc_list[i : i + 100], "depotId": depot_id},
            )
            if res.get("code") == 200 and isinstance(res.get("data"), dict):
                stock_info.update(res["data"])

        # 30-day avg daily sales
        sales_rows = conn.execute(
            """
            SELECT sku_id, SUM(GREATEST(quantity - COALESCE(cancel_quantity, 0), 0)) as qty_30d
            FROM order_items
            GROUP BY sku_id
            """
        ).fetchall()
        sales_map = {r["sku_id"]: float(r["qty_30d"] or 0) for r in sales_rows}

        out = []
        for s in skus:
            d = dict(s)
            bindings = map_by_sku.get(s["sku_id"], [])
            enriched_bindings = []
            min_sellable_sets = None
            erp_cost_sum = 0.0
            for b in bindings:
                st = stock_info.get(b["erp_bar_code"], {})
                qty_needed = float(b.get("deduct_qty") or 1.0)
                depot_stock = float(st.get("depotStock") or 0.0)
                total_stock = float(st.get("totalStock") or 0.0)
                erp_price = float(st.get("purchaseDecimal") or 0.0)
                erp_cost_sum += erp_price * qty_needed
                sets_avail = depot_stock / qty_needed if qty_needed > 0 else depot_stock
                min_sellable_sets = sets_avail if min_sellable_sets is None else min(min_sellable_sets, sets_avail)
                enriched_bindings.append({
                    **b,
                    "erp_name": st.get("name", ""),
                    "erp_unit": st.get("unit", ""),
                    "erp_purchase_price": erp_price,
                    "depot_stock": depot_stock,
                    "total_stock": total_stock,
                })

            d["bindings"] = enriched_bindings
            d["mapped"] = len(enriched_bindings) > 0
            d["erp_available_stock"] = round(min_sellable_sets or 0.0, 2) if enriched_bindings else None
            d["erp_ref_cost"] = round(erp_cost_sum, 4) if enriched_bindings else None
            avg_daily = round(sales_map.get(s["sku_id"], 0.0) / 30.0, 2)
            d["avg_daily_sales"] = avg_daily
            if enriched_bindings and avg_daily > 0:
                cover_days = round((min_sellable_sets or 0.0) / avg_daily, 1)
                safe_days = int(s["safety_stock_days"] or 15)
                d["days_of_cover"] = cover_days
                d["need_reorder"] = cover_days < safe_days
                d["suggested_reorder_qty"] = max(0, int(round(avg_daily * safe_days - (min_sellable_sets or 0.0))))
            else:
                d["days_of_cover"] = None
                d["need_reorder"] = False
                d["suggested_reorder_qty"] = 0
            out.append(d)
        return out
    finally:
        conn.close()


def sync_cost_from_erp(token: str, shop_id: Optional[int] = None) -> Dict[str, Any]:
    """Update product_skus.cost_price from mapped ERP materials' purchaseDecimal."""
    rows = get_sku_mappings_with_stock(token, shop_id=shop_id, limit=2000)
    conn = get_db_connection()
    updated = 0
    try:
        for r in rows:
            if not r["mapped"] or not r["bindings"]:
                continue
            if not any(b.get("auto_sync_cost", 1) for b in r["bindings"]):
                continue
            ref_cost = float(r.get("erp_ref_cost") or 0.0)
            if ref_cost > 0:
                conn.execute(
                    "UPDATE product_skus SET cost_price = ?, updated_at = CURRENT_TIMESTAMP WHERE sku_id = ?",
                    (round(ref_cost, 4), r["sku_id"]),
                )
                updated += 1
        conn.commit()
        return {"updated": updated}
    finally:
        conn.close()


def sync_shipments_to_erp(
    token: str,
    shipment_ids: List[int],
    depot_id: Optional[int] = None,
    auto_audit: bool = False,
    operator_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Idempotently generate ERP Sales Outbound (JIT) or Depot Transfer (WAREHOUSE_INBOUND -> 速卖通平台托管仓).
    """
    if not shipment_ids:
        raise ValueError("请至少选择一条发货记录")

    depots_meta = ensure_erp_depots(token)
    ae_depot_id = depots_meta.get("aeDepotId")
    src_depot_id = depot_id or depots_meta.get("defaultDepotId")

    conn = get_db_connection()
    results = []
    try:
        placeholders = ", ".join(["?"] * len(shipment_ids))
        rows = conn.execute(
            f"SELECT * FROM fulfillment_shipments WHERE id IN ({placeholders})",
            shipment_ids,
        ).fetchall()

        # Group by (fulfillment_type, waybill_no or inbound_no or order_id or id)
        groups: Dict[str, List[Any]] = {}
        for r in rows:
            ftype = str(r["fulfillment_type"] or "JIT").upper()
            doc_key = str(r["waybill_no"] or r["inbound_no"] or r["order_id"] or f"ID_{r['id']}")
            groups.setdefault(f"{ftype}::{doc_key}", []).append(r)

        for gkey, grp_rows in groups.items():
            ftype, doc_key = gkey.split("::", 1)
            idem_key = f"AE_SHIP:{ftype}:{doc_key}"
            existing = conn.execute(
                "SELECT * FROM sync_task_log WHERE idempotency_key = ?",
                (idem_key,),
            ).fetchone()
            if existing and existing["status"] == "SUCCESS":
                results.append({
                    "group": doc_key,
                    "status": "SKIPPED",
                    "billNo": existing["target_erp_no"],
                    "message": f"已生成过ERP单据 {existing['target_erp_no']}（幂等防重复）",
                })
                continue

            biz_type = "OUTBOUND_TRANSFER" if ftype == "WAREHOUSE_INBOUND" else "OUTBOUND_SALE"
            bill_type = "DEPOT_TRANSFER" if ftype == "WAREHOUSE_INBOUND" else "SALE_OUT"

            erp_items = []
            missing_skus = []
            for r in grp_rows:
                sku_id = str(r["sku_id"] or "")
                qty = float(r["quantity"] or 0.0)
                if qty <= 0:
                    continue
                maps = conn.execute("SELECT * FROM sku_erp_mapping WHERE sku_id = ?", (sku_id,)).fetchall()
                if not maps:
                    missing_skus.append(str(r["sku_code"] or sku_id))
                    continue
                for m in maps:
                    erp_items.append({
                        "barCode": m["erp_bar_code"],
                        "operNumber": round(qty * float(m["deduct_qty"] or 1.0), 4),
                        "remark": f"速卖通{ftype}单:{doc_key}",
                    })

            if missing_skus:
                err = f"以下SKU未绑定ERP商品: {', '.join(sorted(set(missing_skus)))}"
                _upsert_sync_log(conn, idem_key, biz_type, doc_key, None, None, "FAILED", err, operator_user_id)
                results.append({"group": doc_key, "status": "FAILED", "message": err})
                continue

            if not erp_items:
                continue

            try:
                res = _erp_post(
                    "/bridge/bill/create",
                    token=token,
                    json_body={
                        "billType": bill_type,
                        "depotId": src_depot_id,
                        "anotherDepotId": ae_depot_id if bill_type == "DEPOT_TRANSFER" else None,
                        "status": "1" if auto_audit else "0",
                        "remark": f"速卖通{ftype}同步单据[{doc_key}]",
                        "items": erp_items,
                    },
                )
                if res.get("code") != 200:
                    raise RuntimeError(str(res.get("data", "ERP单据创建失败")))
                bdata = res["data"]
                _upsert_sync_log(
                    conn, idem_key, biz_type, doc_key,
                    bdata.get("id"), bdata.get("number"), "SUCCESS", "", operator_user_id
                )
                results.append({
                    "group": doc_key,
                    "status": "SUCCESS",
                    "billNo": bdata.get("number"),
                    "billType": bill_type,
                })
            except Exception as exc:
                err = str(exc)
                _upsert_sync_log(conn, idem_key, biz_type, doc_key, None, None, "FAILED", err, operator_user_id)
                results.append({"group": doc_key, "status": "FAILED", "message": err})

        conn.commit()
        return {"results": results}
    finally:
        conn.close()


def sync_finance_to_erp(
    token: str,
    shop_id: int,
    month: str,
    operator_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Push monthly AE settlement income, freight expense, and other expenses into jshERP finance bills."""
    from backend.analytics import get_dashboard_overview

    overview = get_dashboard_overview(shop_id=shop_id, month=month)
    kpis = overview.get("kpis") or {}
    settled_income = float(kpis.get("total_settled_amount") or 0.0)
    freight_cost = float(kpis.get("total_freight_cost") or 0.0)
    other_cost = float(kpis.get("total_other_expense") or 0.0)

    posts = [
        ("INCOME", "收入", "速卖通结算回款", settled_income),
        ("FREIGHT", "支出", "速卖通物流运费", freight_cost),
        ("OTHER_EXPENSE", "支出", "速卖通运营杂费", other_cost),
    ]

    conn = get_db_connection()
    results = []
    try:
        for kind, erp_type, item_name, amount in posts:
            if amount <= 0:
                continue
            idem_key = f"AE_FIN:{shop_id}:{month}:{kind}"
            existing = conn.execute(
                "SELECT * FROM sync_task_log WHERE idempotency_key = ?",
                (idem_key,),
            ).fetchone()
            if existing and existing["status"] == "SUCCESS":
                results.append({"kind": item_name, "status": "SKIPPED", "billNo": existing["target_erp_no"]})
                continue
            try:
                res = _erp_post(
                    "/bridge/finance/create",
                    token=token,
                    json_body={
                        "type": erp_type,
                        "inOutItemName": item_name,
                        "amount": round(amount, 2),
                        "status": "0",
                        "remark": f"速卖通店铺#{shop_id} {month} 月度汇总同步",
                    },
                )
                if res.get("code") != 200:
                    raise RuntimeError(str(res.get("data", "财务同步失败")))
                bdata = res["data"]
                _upsert_sync_log(
                    conn, idem_key, f"FINANCE_{kind}", f"{shop_id}:{month}",
                    None, bdata.get("billNo"), "SUCCESS", "", operator_user_id
                )
                results.append({"kind": item_name, "status": "SUCCESS", "billNo": bdata.get("billNo"), "amount": round(amount, 2)})
            except Exception as exc:
                _upsert_sync_log(conn, idem_key, f"FINANCE_{kind}", f"{shop_id}:{month}", None, None, "FAILED", str(exc), operator_user_id)
                results.append({"kind": item_name, "status": "FAILED", "message": str(exc)})
        conn.commit()
        return {"results": results}
    finally:
        conn.close()


def _upsert_sync_log(conn, idem_key, biz_type, source_id, target_erp_id, target_erp_no, status, error_msg, operator_user_id):
    if is_mysql_backend():
        conn.execute(
            """
            INSERT INTO sync_task_log
                (idempotency_key, biz_type, source_id, target_erp_id, target_erp_no, status, error_msg, operator_user_id, retry_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            ON DUPLICATE KEY UPDATE
                target_erp_id = VALUES(target_erp_id),
                target_erp_no = VALUES(target_erp_no),
                status = VALUES(status),
                error_msg = VALUES(error_msg),
                retry_count = retry_count + 1
            """,
            (idem_key, biz_type, source_id, target_erp_id, target_erp_no, status, error_msg, operator_user_id),
        )
    else:
        conn.execute(
            """
            INSERT INTO sync_task_log
                (idempotency_key, biz_type, source_id, target_erp_id, target_erp_no, status, error_msg, operator_user_id, retry_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            ON CONFLICT(idempotency_key) DO UPDATE SET
                target_erp_id = excluded.target_erp_id,
                target_erp_no = excluded.target_erp_no,
                status = excluded.status,
                error_msg = excluded.error_msg,
                retry_count = retry_count + 1
            """,
            (idem_key, biz_type, source_id, target_erp_id, target_erp_no, status, error_msg, operator_user_id),
        )


def list_sync_logs(limit: int = 100) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM sync_task_log ORDER BY id DESC LIMIT ?",
            (min(max(limit, 1), 200),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
