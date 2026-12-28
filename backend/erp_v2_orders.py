# -*- coding: utf-8 -*-
"""
V2 订单域完整引擎（方案 B：请购单 / 采购订单 / 销售订单彻底切离 jsh_depot_head）：
- 请购单：erp_purchase_apply / erp_purchase_apply_item
- 采购订单：erp_purchase_order / erp_purchase_order_item
- 销售订单：erp_sale_order / erp_sale_order_item
- jsh_depot_head / jsh_depot_item 仅承载真实仓储出入库凭证（CGRK / CGTH / XSCK / XSTH / QTRK / QTCK / DBCK / ZZD）
"""
from __future__ import annotations

import datetime
import json
import math
from typing import Any, Dict, List, Optional, Tuple

from backend.erp_bom import _erp_db, _clean_str
from backend.erp_v2_domain import (
    _to_float,
    _serialize_row,
    _next_jsh_bill_no,
    _create_jsh_voucher_in_tx,
    _get_material_stock_in_depot,
)


def _ok(data: Any = None) -> Dict[str, Any]:
    return {"code": 200, "data": data if data is not None else {"message": "成功"}}


def _fail(msg: str, code: int = 500) -> Dict[str, Any]:
    return {"code": code, "data": {"message": msg}}


def _parse_ids(raw: Any) -> List[int]:
    if raw is None:
        return []
    if isinstance(raw, list):
        parts = raw
    else:
        parts = str(raw).split(",")
    out: List[int] = []
    for p in parts:
        s = str(p).strip()
        if s.isdigit():
            out.append(int(s))
    return out


def _parse_search(search_raw: str) -> Dict[str, Any]:
    if not search_raw:
        return {}
    if isinstance(search_raw, dict):
        return search_raw
    try:
        obj = json.loads(search_raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _fmt_dt(val: Any) -> str:
    if not val:
        return ""
    if isinstance(val, datetime.datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, datetime.date):
        return val.strftime("%Y-%m-%d 00:00:00")
    return str(val)[:19]


def _resolve_material_row(cur, tenant_id: int, row: Dict[str, Any]) -> Tuple[int, Optional[int], str, Optional[int]]:
    """根据前端传入明细行解析 (material_id, material_extend_id, unit, default_supplier_id)。"""
    mid = row.get("materialId") or row.get("material_id")
    me_id = row.get("materialExtendId") or row.get("material_extend_id")
    bar_code = _clean_str(row.get("barCode") or row.get("bar_code"))
    unit = _clean_str(row.get("unit") or row.get("materialUnit") or "")

    mat_id_int = int(mid) if mid and str(mid).isdigit() else 0
    me_id_int = int(me_id) if me_id and str(me_id).isdigit() else 0

    if not mat_id_int and bar_code:
        cur.execute(
            """
            SELECT me.id AS me_id, me.material_id, me.commodity_unit
            FROM jsh_material_extend me
            WHERE me.bar_code = %s AND IFNULL(me.delete_flag,'0') != '1'
            ORDER BY me.tenant_id = %s DESC, me.id ASC
            LIMIT 1
            """,
            (bar_code, tenant_id),
        )
        er = cur.fetchone()
        if er:
            mat_id_int = int(er["material_id"])
            if not me_id_int:
                me_id_int = int(er["me_id"])
            if not unit:
                unit = _clean_str(er.get("commodity_unit"))

    if not mat_id_int:
        raise ValueError(f"无法识别商品/物料条码：{bar_code or '(空)'}")

    if not me_id_int:
        cur.execute(
            """
            SELECT id, commodity_unit FROM jsh_material_extend
            WHERE material_id = %s AND IFNULL(delete_flag,'0') != '1'
            ORDER BY default_flag DESC, id ASC LIMIT 1
            """,
            (mat_id_int,),
        )
        er = cur.fetchone()
        if er:
            me_id_int = int(er["id"])
            if not unit:
                unit = _clean_str(er.get("commodity_unit"))

    cur.execute(
        "SELECT unit, default_supplier_id FROM jsh_material WHERE id = %s LIMIT 1",
        (mat_id_int,),
    )
    mr = cur.fetchone() or {}
    if not unit:
        unit = _clean_str(mr.get("unit")) or "PCS"
    def_sup_id = int(mr["default_supplier_id"]) if mr.get("default_supplier_id") else None
    return mat_id_int, (me_id_int or None), unit[:32], def_sup_id


def _build_date_filter(clauses: List[str], params: List[Any], alias: str, search: Dict[str, Any]) -> None:
    bt = _clean_str(search.get("beginTime"))
    et = _clean_str(search.get("endTime"))
    if bt:
        if len(bt) == 10:
            bt += " 00:00:00"
        clauses.append(f"{alias}.create_time >= %s")
        params.append(bt)
    if et:
        if len(et) == 10:
            et += " 23:59:59"
        clauses.append(f"{alias}.create_time <= %s")
        params.append(et)


def _build_valid_filter(clauses: List[str], alias: str, search: Dict[str, Any]) -> None:
    iv = _clean_str(search.get("isValid"))
    if iv == "1":
        clauses.append(f"{alias}.is_valid = 1")
    elif iv == "all":
        pass
    else:
        clauses.append(f"{alias}.is_valid = 0")


# ==============================================================================
# 1. 请购单（erp_purchase_apply / erp_purchase_apply_item）
# ==============================================================================

def _format_apply_head(r: Dict[str, Any]) -> Dict[str, Any]:
    d = _serialize_row(r)
    ct = _fmt_dt(d.get("create_time"))
    ut = _fmt_dt(d.get("update_time")) or ct
    tot = round(_to_float(d.get("total_amount"), 0.0), 6)
    st = str(int(d.get("audit_status") or 0))
    ex = int(d.get("exec_status") or 0)
    is_v = int(d.get("is_valid") or 0)
    return {
        "id": int(d["id"]),
        "number": d.get("apply_no") or "",
        "defaultNumber": d.get("apply_no") or "",
        "planNo": d.get("plan_no") or "",
        "type": "其它",
        "subType": "请购单",
        "depotHeadType": "其它请购单",
        "status": st,
        "execStatus": ex,
        "auditRemark": d.get("audit_remark") or "",
        "totalPrice": tot,
        "materialsList": d.get("materials_list") or "",
        "materialCount": round(_to_float(d.get("material_count"), 0.0), 4),
        "creator": d.get("creator_id"),
        "userName": d.get("user_name") or d.get("create_user") or "",
        "creatorName": d.get("user_name") or d.get("create_user") or "",
        "remark": d.get("remark") or "",
        "fileName": d.get("file_name") or "",
        "createTimeStr": ct,
        "operTimeStr": ct,
        "updateTimeStr": ut,
        "deleteFlag": "1" if is_v == 1 else "0",
        "isValid": is_v,
    }


def v2_list_purchase_applies(
    tenant_id: int,
    current_page: int = 1,
    page_size: int = 10,
    search_raw: str = "",
) -> Dict[str, Any]:
    page = max(1, int(current_page or 1))
    size = min(200, max(1, int(page_size or 10)))
    offset = (page - 1) * size
    s = _parse_search(search_raw)

    clauses = ["pa.tenant_id = %s"]
    params: List[Any] = [tenant_id]
    _build_valid_filter(clauses, "pa", s)
    _build_date_filter(clauses, params, "pa", s)

    num = _clean_str(s.get("number"))
    if num:
        clauses.append("pa.apply_no LIKE %s")
        params.append(f"%{num}%")
    st = _clean_str(s.get("status"))
    if st:
        sts = [int(x) for x in st.split(",") if x.strip().isdigit()]
        if sts:
            clauses.append(f"pa.audit_status IN ({','.join(['%s'] * len(sts))})")
            params.extend(sts)
    exs = _clean_str(s.get("execStatus"))
    if exs:
        ex_list = [int(x) for x in exs.split(",") if x.strip().isdigit()]
        if ex_list:
            clauses.append(f"pa.exec_status IN ({','.join(['%s'] * len(ex_list))})")
            params.extend(ex_list)
    creator = _clean_str(s.get("creator"))
    if creator and creator.isdigit():
        clauses.append("pa.creator_id = %s")
        params.append(int(creator))
    remark = _clean_str(s.get("remark"))
    if remark:
        clauses.append("pa.remark LIKE %s")
        params.append(f"%{remark}%")
    mp = _clean_str(s.get("materialParam"))
    if mp:
        like = f"%{mp}%"
        clauses.append(
            """
            EXISTS (
              SELECT 1 FROM erp_purchase_apply_item pai2
              LEFT JOIN jsh_material m2 ON m2.id = pai2.material_id
              LEFT JOIN jsh_material_extend me2 ON me2.id = pai2.material_extend_id
              WHERE pai2.apply_id = pa.id AND pai2.is_valid = 0
                AND (IFNULL(me2.bar_code,'') LIKE %s OR IFNULL(m2.name,'') LIKE %s
                     OR IFNULL(m2.standard,'') LIKE %s OR IFNULL(m2.model,'') LIKE %s
                     OR IFNULL(m2.brand,'') LIKE %s OR IFNULL(m2.mnemonic,'') LIKE %s)
            )
            """
        )
        params.extend([like, like, like, like, like, like])

    where_sql = " AND ".join(clauses)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM erp_purchase_apply pa WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(
                f"""
                SELECT pa.*,
                       IFNULL(u.username, pa.create_user) AS user_name,
                       (SELECT GROUP_CONCAT(CONCAT('[#', m.id, '] ', IFNULL(m.name,''), IF(IFNULL(m.standard,'') != '' AND m.standard != m.name, CONCAT(' ', m.standard), '')) SEPARATOR '，')
                        FROM erp_purchase_apply_item pai
                        LEFT JOIN jsh_material m ON m.id = pai.material_id
                        WHERE pai.apply_id = pa.id AND pai.is_valid = 0) AS materials_list,
                       (SELECT COALESCE(SUM(pai.qty), 0)
                        FROM erp_purchase_apply_item pai
                        WHERE pai.apply_id = pa.id AND pai.is_valid = 0) AS material_count
                FROM erp_purchase_apply pa
                LEFT JOIN jsh_user u ON u.id = pa.creator_id
                WHERE {where_sql}
                ORDER BY pa.update_time DESC, pa.id DESC
                LIMIT %s OFFSET %s
                """,
                [*params, size, offset],
            )
            rows = [_format_apply_head(r) for r in (cur.fetchall() or [])]
    return _ok({"total": total, "rows": rows})


def v2_get_purchase_apply_items(tenant_id: int, apply_id: int, is_read_only: str = "0") -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT pai.*, m.name, m.standard, m.model, m.brand, m.color, m.mfrs, m.img_name, m.position,
                       m.default_supplier_id AS mat_default_supplier_id,
                       me.bar_code,
                       s.supplier AS default_supplier_name,
                       (SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs
                        WHERE cs.tenant_id = pai.tenant_id AND cs.material_id = pai.material_id
                          AND IFNULL(cs.delete_flag,'0') != '1') AS live_stock
                FROM erp_purchase_apply_item pai
                LEFT JOIN jsh_material m ON m.id = pai.material_id
                LEFT JOIN jsh_material_extend me ON me.id = pai.material_extend_id
                LEFT JOIN jsh_supplier s ON s.id = COALESCE(pai.default_supplier_id, m.default_supplier_id)
                WHERE pai.apply_id = %s AND pai.tenant_id = %s AND pai.is_valid = 0
                ORDER BY pai.id ASC
                """,
                (int(apply_id), tenant_id),
            )
            raw_rows = cur.fetchall() or []

    rows = []
    sum_qty = 0.0
    sum_amt = 0.0
    for r in raw_rows:
        d = _serialize_row(r)
        qty = round(_to_float(d.get("qty"), 0.0), 4)
        up = round(_to_float(d.get("unit_price"), 0.0), 6)
        amt = round(_to_float(d.get("amount"), qty * up), 6)
        sum_qty += qty
        sum_amt += amt
        rows.append({
            "id": int(d["id"]),
            "headerId": int(d["apply_id"]),
            "materialId": int(d["material_id"]),
            "materialExtendId": d.get("material_extend_id"),
            "barCode": d.get("bar_code") or "",
            "name": d.get("name") or "",
            "standard": d.get("standard") or "",
            "model": d.get("model") or "",
            "brand": d.get("brand") or "",
            "color": d.get("color") or "",
            "mfrs": d.get("mfrs") or "",
            "unit": d.get("unit") or "PCS",
            "materialUnit": d.get("unit") or "PCS",
            "operNumber": qty,
            "preNumber": qty,
            "finishNumber": 0,
            "unitPrice": up,
            "taxUnitPrice": up,
            "allPrice": amt,
            "taxRate": 0,
            "taxMoney": 0,
            "taxLastMoney": amt,
            "stock": round(_to_float(d.get("live_stock"), 0.0), 4),
            "defaultSupplierId": d.get("default_supplier_id") or d.get("mat_default_supplier_id"),
            "defaultSupplierName": d.get("default_supplier_name") or "",
            "imgName": d.get("img_name") or "",
            "position": d.get("position") or "",
            "remark": d.get("remark") or "",
            "mType": "普通",
        })

    if str(is_read_only) == "1" and rows:
        rows.append({
            "barCode": "",
            "name": "合计",
            "operNumber": round(sum_qty, 4),
            "allPrice": round(sum_amt, 2),
            "taxMoney": 0,
            "taxLastMoney": round(sum_amt, 2),
            "mType": "",
        })
    return _ok({"total": len(raw_rows), "rows": rows})


def v2_save_purchase_apply(
    tenant_id: int,
    user_id: int,
    username: str,
    info: Dict[str, Any],
    rows: List[Dict[str, Any]],
    is_edit: bool = False,
) -> Dict[str, Any]:
    if not rows:
        return _fail("请至少添加一条请购商品明细")
    remark = _clean_str(info.get("remark"))[:500]
    file_name = _clean_str(info.get("fileName"))[:1000]
    plan_no = _clean_str(info.get("planNo") or info.get("plan_no"))[:64]
    want_audit = str(info.get("status") or "0") == "1"

    with _erp_db() as conn:
        with conn.cursor() as cur:
            resolved_items = []
            total_amt = 0.0
            for r in rows:
                qty = int(round(_to_float(r.get("operNumber") or r.get("qty"), 0.0)))
                if qty <= 0:
                    raise ValueError("请购数量必须为正整数")
                mid, me_id, unit, def_sup_id = _resolve_material_row(cur, tenant_id, r)
                up = round(_to_float(r.get("unitPrice") or r.get("unit_price"), 0.0), 6)
                amt = round(_to_float(r.get("allPrice") or r.get("amount"), qty * up), 6)
                if amt <= 0 and up > 0:
                    amt = round(qty * up, 6)
                total_amt += amt
                resolved_items.append((mid, me_id, def_sup_id, unit, qty, up, amt, _clean_str(r.get("remark"))[:255]))

            if is_edit:
                apply_id = int(info.get("id") or 0)
                cur.execute(
                    "SELECT id, audit_status FROM erp_purchase_apply WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (apply_id, tenant_id),
                )
                ex = cur.fetchone()
                if not ex:
                    return _fail("未找到要修改的请购单")
                if int(ex.get("audit_status") or 0) == 1:
                    return _fail("已审核的请购单不允许修改")
                cur.execute(
                    """
                    UPDATE erp_purchase_apply
                    SET total_amount = %s, remark = %s, file_name = %s,
                        audit_status = 0, audit_remark = '', update_user = %s
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (round(total_amt, 6), remark, file_name, username[:64], apply_id, tenant_id),
                )
                cur.execute("UPDATE erp_purchase_apply_item SET is_valid = 1 WHERE apply_id = %s AND is_valid = 0", (apply_id,))
            else:
                apply_no = _clean_str(info.get("number"))
                if not apply_no:
                    apply_no = _next_jsh_bill_no(cur, "QGD")
                else:
                    cur.execute("SELECT 1 FROM erp_purchase_apply WHERE tenant_id = %s AND apply_no = %s LIMIT 1", (tenant_id, apply_no))
                    if cur.fetchone():
                        apply_no = _next_jsh_bill_no(cur, "QGD")
                cur.execute(
                    """
                    INSERT INTO erp_purchase_apply (
                      tenant_id, apply_no, plan_no, total_amount, audit_status, audit_remark, exec_status,
                      remark, file_name, creator_id, create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, %s, 0, '', 0, %s, %s, %s, %s, %s, 0)
                    """,
                    (tenant_id, apply_no, plan_no, round(total_amt, 6), remark, file_name, user_id, username[:64], username[:64]),
                )
                apply_id = int(cur.lastrowid)

            cur.executemany(
                """
                INSERT INTO erp_purchase_apply_item (
                  tenant_id, apply_id, material_id, material_extend_id, default_supplier_id,
                  unit, qty, unit_price, amount, remark, create_user, update_user, is_valid
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                """,
                [(tenant_id, apply_id, *it, username[:64], username[:64]) for it in resolved_items],
            )
            conn.commit()

    if want_audit:
        return v2_audit_purchase_applies(tenant_id, user_id, username, [apply_id], "1", "")
    return _ok({"id": apply_id, "message": "保存成功"})


def _auto_create_v2_pos_from_apply_in_tx(cur, tenant_id: int, user_id: int, username: str, apply_row: Dict[str, Any]) -> List[str]:
    """请购单审核通过后，按每条物料明细各自在 erp_purchase_order 中生成一张独立采购订单（不合并、快照默认供应商）。"""
    apply_id = int(apply_row["id"])
    apply_no = _clean_str(apply_row.get("apply_no"))
    if not apply_no:
        return []
    cur.execute(
        "SELECT COUNT(*) AS cnt FROM erp_purchase_order WHERE tenant_id = %s AND apply_no = %s AND is_valid = 0",
        (tenant_id, apply_no),
    )
    if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
        cur.execute("UPDATE erp_purchase_apply SET exec_status = 2 WHERE id = %s", (apply_id,))
        return []

    cur.execute(
        """
        SELECT pai.*, m.default_supplier_id AS mat_def_sup, me.purchase_decimal
        FROM erp_purchase_apply_item pai
        LEFT JOIN jsh_material m ON m.id = pai.material_id
        LEFT JOIN jsh_material_extend me ON me.id = pai.material_extend_id
        WHERE pai.apply_id = %s AND pai.is_valid = 0
        ORDER BY pai.id ASC
        """,
        (apply_id,),
    )
    items = cur.fetchall() or []
    created_nos: List[str] = []
    for src in items:
        po_no = _next_jsh_bill_no(cur, "CGDD")
        qty = _to_float(src.get("qty"), 0.0)
        up = _to_float(src.get("unit_price"), 0.0)
        if up <= 0:
            up = _to_float(src.get("purchase_decimal"), 0.0)
        amt = _to_float(src.get("amount"), 0.0)
        if amt <= 0 and up > 0:
            amt = round(qty * up, 6)
        sup_id = src.get("mat_def_sup") or src.get("default_supplier_id")
        base_remark = f"由请购单 {apply_no} 审核自动生成"
        sub_r = _clean_str(src.get("remark")) or _clean_str(apply_row.get("remark"))
        if sub_r:
            base_remark = f"{base_remark} | {sub_r}"
        cur.execute(
            """
            INSERT INTO erp_purchase_order (
              tenant_id, po_no, apply_no, supplier_id, total_amount,
              audit_status, audit_remark, exec_status, remark,
              creator_id, create_user, update_user, is_valid
            ) VALUES (%s, %s, %s, %s, %s, 0, '', 0, %s, %s, %s, %s, 0)
            """,
            (
                tenant_id, po_no, apply_no, sup_id, round(amt, 6),
                base_remark[:500], apply_row.get("creator_id") or user_id, username[:64], username[:64],
            ),
        )
        po_id = int(cur.lastrowid)
        cur.execute(
            """
            INSERT INTO erp_purchase_order_item (
              tenant_id, po_id, material_id, material_extend_id, unit,
              ordered_qty, received_qty, unit_price, amount, remark,
              create_user, update_user, is_valid
            ) VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, 0)
            """,
            (
                tenant_id, po_id, int(src["material_id"]), src.get("material_extend_id"),
                _clean_str(src.get("unit")) or "PCS",
                qty, round(up, 6), round(amt, 6), _clean_str(src.get("remark"))[:255],
                username[:64], username[:64],
            ),
        )
        created_nos.append(po_no)

    cur.execute(
        "UPDATE erp_purchase_apply SET exec_status = 2, update_user = %s WHERE id = %s",
        (username[:64], apply_id),
    )
    return created_nos


def v2_audit_purchase_applies(
    tenant_id: int,
    user_id: int,
    username: str,
    ids: List[int],
    status: str,
    audit_remark: str = "",
) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择请购单")
    st_clean = str(status).strip()
    rem = _clean_str(audit_remark)[:500]
    if st_clean == "4" and not rem:
        return _fail("审核不通过时必须填写不通过原因")
    st_int = 4 if st_clean == "4" else (1 if st_clean == "1" else 0)

    created_pos: List[str] = []
    with _erp_db() as conn:
        with conn.cursor() as cur:
            for aid in ids:
                cur.execute(
                    "SELECT * FROM erp_purchase_apply WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (aid, tenant_id),
                )
                row = cur.fetchone()
                if not row:
                    continue
                cur.execute(
                    """
                    UPDATE erp_purchase_apply
                    SET audit_status = %s, audit_remark = %s, update_user = %s
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (st_int, rem if st_int == 4 else "", username[:64], aid, tenant_id),
                )
                if st_int == 1:
                    created_pos.extend(_auto_create_v2_pos_from_apply_in_tx(cur, tenant_id, user_id, username, row))
            conn.commit()
    return _ok({"message": "操作成功", "createdPurchaseOrders": created_pos})


def v2_delete_purchase_applies(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择要失效的请购单")
    with _erp_db() as conn:
        with conn.cursor() as cur:
            for aid in ids:
                cur.execute(
                    "SELECT audit_status FROM erp_purchase_apply WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (aid, tenant_id),
                )
                row = cur.fetchone()
                if not row:
                    continue
                if int(row.get("audit_status") or 0) == 1:
                    return _fail("已审核的请购单不允许置为失效")
                cur.execute(
                    "UPDATE erp_purchase_apply SET is_valid = 1, update_user = %s WHERE id = %s AND tenant_id = %s",
                    (username[:64], aid, tenant_id),
                )
                cur.execute("UPDATE erp_purchase_apply_item SET is_valid = 1 WHERE apply_id = %s", (aid,))
            conn.commit()
    return _ok({"message": "已置为失效"})


def v2_force_close_purchase_applies(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择请购单")
    ph = ",".join(["%s"] * len(ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE erp_purchase_apply SET exec_status = 2, update_user = %s WHERE tenant_id = %s AND id IN ({ph})",
                [username[:64], tenant_id, *ids],
            )
            conn.commit()
    return _ok({"message": "已强制结单"})


# ==============================================================================
# 2. 采购订单（erp_purchase_order / erp_purchase_order_item）
# ==============================================================================

def _format_po_head(r: Dict[str, Any]) -> Dict[str, Any]:
    d = _serialize_row(r)
    ct = _fmt_dt(d.get("create_time"))
    ut = _fmt_dt(d.get("update_time")) or ct
    tot = round(_to_float(d.get("total_amount"), 0.0), 6)
    st = str(int(d.get("audit_status") or 0))
    ex = int(d.get("exec_status") or 0)
    is_v = int(d.get("is_valid") or 0)
    return {
        "id": int(d["id"]),
        "number": d.get("po_no") or "",
        "defaultNumber": d.get("po_no") or "",
        "linkApply": d.get("apply_no") or "",
        "organId": d.get("supplier_id"),
        "organName": d.get("supplier_name") or "",
        "accountId": d.get("account_id"),
        "accountName": d.get("account_name") or "",
        "type": "其它",
        "subType": "采购订单",
        "depotHeadType": "其它采购订单",
        "status": st,
        "execStatus": ex,
        "auditRemark": d.get("audit_remark") or "",
        "purchaseChannel": d.get("purchase_channel") or "",
        "purchasePlatform": d.get("purchase_platform") or "",
        "externalOrderNo": d.get("external_order_no") or "",
        "deliveryMethod": d.get("delivery_method") or "EXPRESS",
        "expressCompany": d.get("express_company") or "",
        "trackingNo": d.get("tracking_no") or "",
        "totalPrice": tot,
        "discount": 0,
        "discountMoney": 0,
        "discountLastMoney": tot,
        "otherMoney": 0,
        "changeAmount": 0,
        "deposit": 0,
        "finishDeposit": 0,
        "lastDeposit": 0,
        "materialsList": d.get("materials_list") or "",
        "materialCount": round(_to_float(d.get("material_count"), 0.0), 4),
        "creator": d.get("creator_id"),
        "userName": d.get("user_name") or d.get("create_user") or "",
        "creatorName": d.get("user_name") or d.get("create_user") or "",
        "remark": d.get("remark") or "",
        "fileName": d.get("file_name") or "",
        "createTimeStr": ct,
        "operTimeStr": ct,
        "updateTimeStr": ut,
        "deleteFlag": "1" if is_v == 1 else "0",
        "isValid": is_v,
    }


def v2_list_purchase_orders(
    tenant_id: int,
    current_page: int = 1,
    page_size: int = 10,
    search_raw: str = "",
) -> Dict[str, Any]:
    page = max(1, int(current_page or 1))
    size = min(200, max(1, int(page_size or 10)))
    offset = (page - 1) * size
    s = _parse_search(search_raw)

    clauses = ["po.tenant_id = %s"]
    params: List[Any] = [tenant_id]
    _build_valid_filter(clauses, "po", s)
    _build_date_filter(clauses, params, "po", s)

    num = _clean_str(s.get("number"))
    if num:
        clauses.append("po.po_no LIKE %s")
        params.append(f"%{num}%")
    la = _clean_str(s.get("linkApply"))
    if la:
        clauses.append("po.apply_no LIKE %s")
        params.append(f"%{la}%")
    oid = _clean_str(s.get("organId"))
    if oid and oid.isdigit():
        clauses.append("po.supplier_id = %s")
        params.append(int(oid))
    aid = _clean_str(s.get("accountId"))
    if aid and aid.isdigit():
        clauses.append("po.account_id = %s")
        params.append(int(aid))
    st = _clean_str(s.get("status"))
    if st:
        sts = [int(x) for x in st.split(",") if x.strip().isdigit()]
        if sts:
            clauses.append(f"po.audit_status IN ({','.join(['%s'] * len(sts))})")
            params.extend(sts)
        if st == "1,3":
            clauses.append("IFNULL(po.exec_status, 0) != 2")
    exs = _clean_str(s.get("execStatus"))
    if exs:
        ex_list = [int(x) for x in exs.split(",") if x.strip().isdigit()]
        if ex_list:
            clauses.append(f"po.exec_status IN ({','.join(['%s'] * len(ex_list))})")
            params.extend(ex_list)
    creator = _clean_str(s.get("creator"))
    if creator and creator.isdigit():
        clauses.append("po.creator_id = %s")
        params.append(int(creator))
    remark = _clean_str(s.get("remark"))
    if remark:
        clauses.append("po.remark LIKE %s")
        params.append(f"%{remark}%")
    mp = _clean_str(s.get("materialParam"))
    if mp:
        like = f"%{mp}%"
        clauses.append(
            """
            EXISTS (
              SELECT 1 FROM erp_purchase_order_item poi2
              LEFT JOIN jsh_material m2 ON m2.id = poi2.material_id
              LEFT JOIN jsh_material_extend me2 ON me2.id = poi2.material_extend_id
              WHERE poi2.po_id = po.id AND poi2.is_valid = 0
                AND (IFNULL(me2.bar_code,'') LIKE %s OR IFNULL(m2.name,'') LIKE %s
                     OR IFNULL(m2.standard,'') LIKE %s OR IFNULL(m2.model,'') LIKE %s
                     OR IFNULL(m2.brand,'') LIKE %s OR IFNULL(m2.mnemonic,'') LIKE %s)
            )
            """
        )
        params.extend([like, like, like, like, like, like])

    where_sql = " AND ".join(clauses)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM erp_purchase_order po WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(
                f"""
                SELECT po.*,
                       IFNULL(s.supplier, '') AS supplier_name,
                       IFNULL(a.name, '') AS account_name,
                       IFNULL(u.username, po.create_user) AS user_name,
                       (SELECT GROUP_CONCAT(CONCAT('[#', m.id, '] ', IFNULL(m.name,''), IF(IFNULL(m.standard,'') != '' AND m.standard != m.name, CONCAT(' ', m.standard), '')) SEPARATOR '，')
                        FROM erp_purchase_order_item poi
                        LEFT JOIN jsh_material m ON m.id = poi.material_id
                        WHERE poi.po_id = po.id AND poi.is_valid = 0) AS materials_list,
                       (SELECT COALESCE(SUM(poi.ordered_qty), 0)
                        FROM erp_purchase_order_item poi
                        WHERE poi.po_id = po.id AND poi.is_valid = 0) AS material_count
                FROM erp_purchase_order po
                LEFT JOIN jsh_supplier s ON s.id = po.supplier_id
                LEFT JOIN jsh_account a ON a.id = po.account_id
                LEFT JOIN jsh_user u ON u.id = po.creator_id
                WHERE {where_sql}
                ORDER BY po.update_time DESC, po.id DESC
                LIMIT %s OFFSET %s
                """,
                [*params, size, offset],
            )
            rows = [_format_po_head(r) for r in (cur.fetchall() or [])]
    return _ok({"total": total, "rows": rows})


def v2_get_purchase_order_items(tenant_id: int, po_id: int, is_read_only: str = "0") -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT po_no, supplier_id FROM erp_purchase_order WHERE id = %s AND tenant_id = %s LIMIT 1", (int(po_id), tenant_id))
            po_head = cur.fetchone() or {}
            po_no = _clean_str(po_head.get("po_no"))
            cur.execute(
                """
                SELECT poi.*, m.name, m.standard, m.model, m.brand, m.color, m.mfrs, m.img_name, m.position,
                       m.default_supplier_id AS mat_default_supplier_id,
                       me.bar_code,
                       s.supplier AS default_supplier_name,
                       (SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs
                        WHERE cs.tenant_id = poi.tenant_id AND cs.material_id = poi.material_id
                          AND IFNULL(cs.delete_flag,'0') != '1') AS live_stock
                FROM erp_purchase_order_item poi
                LEFT JOIN jsh_material m ON m.id = poi.material_id
                LEFT JOIN jsh_material_extend me ON me.id = poi.material_extend_id
                LEFT JOIN jsh_supplier s ON s.id = COALESCE(%s, m.default_supplier_id)
                WHERE poi.po_id = %s AND poi.tenant_id = %s AND poi.is_valid = 0
                ORDER BY poi.id ASC
                """,
                (po_head.get("supplier_id"), int(po_id), tenant_id),
            )
            raw_rows = cur.fetchall() or []

            # 实时核算该采购单各物料累计已审入库数量
            rec_map: Dict[int, float] = {}
            if po_no:
                cur.execute(
                    """
                    SELECT di.material_id, COALESCE(SUM(di.oper_number), 0) AS rq
                    FROM jsh_depot_head dh
                    JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
                    WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                      AND dh.status = '1' AND dh.link_number = %s AND IFNULL(dh.delete_flag,'0') != '1'
                    GROUP BY di.material_id
                    """,
                    (tenant_id, po_no),
                )
                for rr in cur.fetchall() or []:
                    rec_map[int(rr["material_id"])] = _to_float(rr.get("rq"), 0.0)

    rows = []
    sum_qty = 0.0
    sum_amt = 0.0
    for r in raw_rows:
        d = _serialize_row(r)
        mid = int(d["material_id"])
        qty = round(_to_float(d.get("ordered_qty"), 0.0), 4)
        fin = round(rec_map.get(mid, _to_float(d.get("received_qty"), 0.0)), 4)
        up = round(_to_float(d.get("unit_price"), 0.0), 6)
        amt = round(_to_float(d.get("amount"), qty * up), 6)
        sum_qty += qty
        sum_amt += amt
        rows.append({
            "id": int(d["id"]),
            "headerId": int(d["po_id"]),
            "materialId": mid,
            "materialExtendId": d.get("material_extend_id"),
            "barCode": d.get("bar_code") or "",
            "name": d.get("name") or "",
            "standard": d.get("standard") or "",
            "model": d.get("model") or "",
            "brand": d.get("brand") or "",
            "color": d.get("color") or "",
            "mfrs": d.get("mfrs") or "",
            "unit": d.get("unit") or "PCS",
            "materialUnit": d.get("unit") or "PCS",
            "operNumber": qty,
            "preNumber": qty,
            "finishNumber": fin,
            "unitPrice": up,
            "taxUnitPrice": up,
            "allPrice": amt,
            "taxRate": 0,
            "taxMoney": 0,
            "taxLastMoney": amt,
            "stock": round(_to_float(d.get("live_stock"), 0.0), 4),
            "rowOrganId": str(po_head.get("supplier_id")) if po_head.get("supplier_id") else "",
            "defaultSupplierId": po_head.get("supplier_id") or d.get("mat_default_supplier_id"),
            "defaultSupplierName": d.get("default_supplier_name") or "",
            "imgName": d.get("img_name") or "",
            "position": d.get("position") or "",
            "remark": d.get("remark") or "",
            "mType": "普通",
        })

    if str(is_read_only) == "1" and rows:
        rows.append({
            "barCode": "",
            "name": "合计",
            "operNumber": round(sum_qty, 4),
            "allPrice": round(sum_amt, 2),
            "taxMoney": 0,
            "taxLastMoney": round(sum_amt, 2),
            "mType": "",
        })
    return _ok({"total": len(raw_rows), "rows": rows})


def v2_save_purchase_order(
    tenant_id: int,
    user_id: int,
    username: str,
    info: Dict[str, Any],
    rows: List[Dict[str, Any]],
    is_edit: bool = False,
) -> Dict[str, Any]:
    if not rows:
        return _fail("请至少添加一条采购商品明细")
    remark = _clean_str(info.get("remark"))[:500]
    file_name = _clean_str(info.get("fileName"))[:1000]
    apply_no = _clean_str(info.get("linkApply"))[:64]
    head_organ_raw = info.get("organId")
    head_organ_id = int(head_organ_raw) if head_organ_raw and str(head_organ_raw).isdigit() else None
    acc_raw = info.get("accountId")
    acc_id = int(acc_raw) if acc_raw and str(acc_raw).isdigit() and int(acc_raw) > 0 else None
    want_audit = str(info.get("status") or "0") == "1"

    created_ids: List[int] = []
    with _erp_db() as conn:
        with conn.cursor() as cur:
            parsed = []
            for r in rows:
                qty = int(round(_to_float(r.get("operNumber") or r.get("qty"), 0.0)))
                if qty <= 0:
                    raise ValueError("采购数量必须为正整数")
                mid, me_id, unit, def_sup_id = _resolve_material_row(cur, tenant_id, r)
                up = round(_to_float(r.get("unitPrice") or r.get("unit_price"), 0.0), 6)
                amt = round(_to_float(r.get("allPrice") or r.get("amount"), qty * up), 6)
                if amt <= 0 and up > 0:
                    amt = round(qty * up, 6)
                row_org_raw = r.get("rowOrganId")
                row_sup_id = int(row_org_raw) if row_org_raw and str(row_org_raw).isdigit() else (head_organ_id or def_sup_id)
                parsed.append({
                    "mid": mid, "me_id": me_id, "unit": unit, "qty": qty,
                    "up": up, "amt": amt, "sup_id": row_sup_id,
                    "remark": _clean_str(r.get("remark"))[:255],
                })

            if is_edit:
                po_id = int(info.get("id") or 0)
                cur.execute(
                    "SELECT id, audit_status FROM erp_purchase_order WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (po_id, tenant_id),
                )
                ex = cur.fetchone()
                if not ex:
                    return _fail("未找到要修改的采购订单")
                if int(ex.get("audit_status") or 0) == 1:
                    return _fail("已审核的采购订单不允许修改")
                tot = sum(x["amt"] for x in parsed)
                sup_id = head_organ_id or (parsed[0]["sup_id"] if parsed else None)
                cur.execute(
                    """
                    UPDATE erp_purchase_order
                    SET apply_no = %s, supplier_id = %s, account_id = %s, total_amount = %s,
                        remark = %s, file_name = %s, audit_status = 0, audit_remark = '', update_user = %s
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (apply_no, sup_id, acc_id, round(tot, 6), remark, file_name, username[:64], po_id, tenant_id),
                )
                cur.execute("UPDATE erp_purchase_order_item SET is_valid = 1 WHERE po_id = %s AND is_valid = 0", (po_id,))
                cur.executemany(
                    """
                    INSERT INTO erp_purchase_order_item (
                      tenant_id, po_id, material_id, material_extend_id, unit,
                      ordered_qty, received_qty, unit_price, amount, remark,
                      create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, 0)
                    """,
                    [
                        (tenant_id, po_id, x["mid"], x["me_id"], x["unit"], x["qty"], x["up"], x["amt"], x["remark"], username[:64], username[:64])
                        for x in parsed
                    ],
                )
                created_ids.append(po_id)
            else:
                # 延续单物料不合并原则：新增时每行生成独立采购订单（各自独立跟踪审核/供应商/物流）
                first_no = _clean_str(info.get("number"))
                for idx, x in enumerate(parsed):
                    po_no = first_no if (idx == 0 and first_no) else _next_jsh_bill_no(cur, "CGDD")
                    cur.execute("SELECT 1 FROM erp_purchase_order WHERE tenant_id = %s AND po_no = %s LIMIT 1", (tenant_id, po_no))
                    if cur.fetchone():
                        po_no = _next_jsh_bill_no(cur, "CGDD")
                    cur.execute(
                        """
                        INSERT INTO erp_purchase_order (
                          tenant_id, po_no, apply_no, supplier_id, account_id, total_amount,
                          audit_status, audit_remark, exec_status, remark, file_name,
                          creator_id, create_user, update_user, is_valid
                        ) VALUES (%s, %s, %s, %s, %s, %s, 0, '', 0, %s, %s, %s, %s, %s, 0)
                        """,
                        (
                            tenant_id, po_no, apply_no, x["sup_id"], acc_id, round(x["amt"], 6),
                            remark, file_name, user_id, username[:64], username[:64],
                        ),
                    )
                    po_id = int(cur.lastrowid)
                    cur.execute(
                        """
                        INSERT INTO erp_purchase_order_item (
                          tenant_id, po_id, material_id, material_extend_id, unit,
                          ordered_qty, received_qty, unit_price, amount, remark,
                          create_user, update_user, is_valid
                        ) VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, 0)
                        """,
                        (
                            tenant_id, po_id, x["mid"], x["me_id"], x["unit"],
                            x["qty"], x["up"], x["amt"], x["remark"], username[:64], username[:64],
                        ),
                    )
                    created_ids.append(po_id)
            conn.commit()

    if want_audit and created_ids:
        return v2_audit_purchase_orders(tenant_id, username, created_ids, "1", "")
    return _ok({"id": created_ids[0] if created_ids else None, "ids": created_ids, "message": "保存成功"})


def v2_audit_purchase_orders(
    tenant_id: int,
    username: str,
    ids: List[int],
    status: str,
    audit_remark: str = "",
) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择采购订单")
    st_clean = str(status).strip()
    rem = _clean_str(audit_remark)[:500]
    if st_clean == "4" and not rem:
        return _fail("审核不通过时必须填写不通过原因")
    st_int = 4 if st_clean == "4" else (1 if st_clean == "1" else 0)
    ph = ",".join(["%s"] * len(ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE erp_purchase_order
                SET audit_status = %s, audit_remark = %s, update_user = %s
                WHERE tenant_id = %s AND is_valid = 0 AND id IN ({ph})
                """,
                [st_int, rem if st_int == 4 else "", username[:64], tenant_id, *ids],
            )
            conn.commit()
    return _ok({"message": "审核操作成功"})


def _auto_create_pending_cgrk_for_v2_po_in_tx(
    cur,
    tenant_id: int,
    user_id: int,
    po_row: Dict[str, Any],
) -> Optional[str]:
    """V2 采购订单发货后，按剩余待收数量在仓储凭证表 jsh_depot_head/item 生成一张待审核采购入库单（depot_id=NULL，不越界预填仓库）。"""
    po_no = _clean_str(po_row.get("po_no"))
    po_id = int(po_row["id"])
    if not po_no:
        return None
    # 幂等：已存在未审核的关联 CGRK 则不重复创建
    cur.execute(
        """
        SELECT id FROM jsh_depot_head
        WHERE tenant_id = %s AND type = '入库' AND sub_type = '采购'
          AND link_number = %s AND status = '0' AND IFNULL(delete_flag,'0') != '1'
        LIMIT 1
        """,
        (tenant_id, po_no),
    )
    if cur.fetchone():
        return None

    cur.execute(
        "SELECT * FROM erp_purchase_order_item WHERE po_id = %s AND is_valid = 0 ORDER BY id ASC",
        (po_id,),
    )
    po_items = cur.fetchall() or []
    if not po_items:
        return None

    # 汇总已审 CGRK 实收数
    cur.execute(
        """
        SELECT di.material_id, COALESCE(SUM(di.oper_number), 0) AS rq
        FROM jsh_depot_head dh
        JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
        WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
          AND dh.link_number = %s AND dh.status = '1' AND IFNULL(dh.delete_flag,'0') != '1'
        GROUP BY di.material_id
        """,
        (tenant_id, po_no),
    )
    rec_map = {int(r["material_id"]): _to_float(r.get("rq"), 0.0) for r in (cur.fetchall() or [])}

    voucher_items = []
    for it in po_items:
        mid = int(it["material_id"])
        ordered = _to_float(it.get("ordered_qty"), 0.0)
        already = rec_map.get(mid, 0.0)
        remain = round(ordered - already, 4)
        if remain <= 0:
            continue
        rec_map[mid] = 0.0
        up = _to_float(it.get("unit_price"), 0.0)
        voucher_items.append({
            "material_id": mid,
            "material_extend_id": it.get("material_extend_id"),
            "depot_id": None,  # 守住仓储边界：不预填仓库，由仓管审核入库时指定
            "unit": _clean_str(it.get("unit")) or "PCS",
            "qty": remain,
            "unit_price": up,
            "all_price": round(remain * up, 6),
            "remark": _clean_str(it.get("remark")),
        })
    if not voucher_items:
        return None

    base_remark = f"由采购订单 {po_no} 发货自动生成待收货入库单"
    if _clean_str(po_row.get("remark")):
        base_remark = f"{base_remark} | {_clean_str(po_row.get('remark'))}"
    _, bill_no = _create_jsh_voucher_in_tx(
        cur=cur,
        tenant_id=tenant_id,
        user_id=int(po_row.get("creator_id") or user_id),
        bill_type="入库",
        sub_type="采购",
        prefix="CGRK",
        organ_id=po_row.get("supplier_id"),
        link_number=po_no,
        link_apply=_clean_str(po_row.get("apply_no")),
        remark=base_remark[:200],
        items=voucher_items,
        auto_approve=False,
        delivery_method=_clean_str(po_row.get("delivery_method")) or "EXPRESS",
        express_company=_clean_str(po_row.get("express_company")),
        tracking_no=_clean_str(po_row.get("tracking_no")),
    )
    return bill_no


def v2_update_purchase_order_exec(
    tenant_id: int,
    user_id: int,
    username: str,
    ids: List[int],
    organ_id: Optional[int],
    purchase_channel: str,
    purchase_platform: str,
    external_order_no: str,
    delivery_method: str,
    express_company: str,
    tracking_no: str,
    is_batch: bool = False,
) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择采购订单")
    ch = _clean_str(purchase_channel)
    plat = _clean_str(purchase_platform)
    ext_no = _clean_str(external_order_no)[:120]
    dm = "SELF_DELIVERY" if _clean_str(delivery_method) == "SELF_DELIVERY" else "EXPRESS"
    exp_co = "" if dm == "SELF_DELIVERY" else _clean_str(express_company)[:64]
    track = "" if dm == "SELF_DELIVERY" else _clean_str(tracking_no)[:120]

    if ch == "ECOMMERCE" and not plat:
        return _fail("电商平台采购必须选择采购平台")

    is_shipped = (dm == "SELF_DELIVERY") or bool(track)
    created_cgrks: List[str] = []

    with _erp_db() as conn:
        with conn.cursor() as cur:
            for pid in ids:
                cur.execute(
                    "SELECT * FROM erp_purchase_order WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (pid, tenant_id),
                )
                po = cur.fetchone()
                if not po:
                    continue
                if int(po.get("audit_status") or 0) != 1:
                    return _fail(f"采购订单 {po.get('po_no')} 尚未审核通过，无法登记采购/物流")

                cur_exec = int(po.get("exec_status") or 0)
                next_exec = cur_exec
                if cur_exec not in (2, 4):
                    if is_shipped:
                        next_exec = 3
                    elif ext_no or ch:
                        next_exec = 1
                    else:
                        next_exec = 0

                # 批量模式绝不覆盖原供应商；单条模式仅当显式传入 organ_id 时才更新
                new_sup_id = po.get("supplier_id")
                if not is_batch and ch == "SUPPLIER" and organ_id:
                    new_sup_id = int(organ_id)

                cur.execute(
                    """
                    UPDATE erp_purchase_order
                    SET supplier_id = %s,
                        purchase_channel = %s,
                        purchase_platform = %s,
                        external_order_no = %s,
                        delivery_method = %s,
                        express_company = %s,
                        tracking_no = %s,
                        exec_status = %s,
                        update_user = %s
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (
                        new_sup_id, ch, plat if ch == "ECOMMERCE" else "", ext_no,
                        dm, exp_co, track, next_exec, username[:64], pid, tenant_id,
                    ),
                )

                po_no = _clean_str(po.get("po_no"))
                # 同步关联未审核 CGRK 物流信息，或在发货时自动生成待收货 CGRK（不预填仓库）
                cur.execute(
                    """
                    SELECT id FROM jsh_depot_head
                    WHERE tenant_id = %s AND type = '入库' AND sub_type = '采购'
                      AND link_number = %s AND status = '0' AND IFNULL(delete_flag,'0') != '1'
                    """,
                    (tenant_id, po_no),
                )
                pending_ins = cur.fetchall() or []
                if pending_ins:
                    for pi in pending_ins:
                        cur.execute(
                            """
                            UPDATE jsh_depot_head
                            SET organ_id = %s, delivery_method = %s, express_company = %s, tracking_no = %s
                            WHERE id = %s
                            """,
                            (new_sup_id, dm, exp_co, track, int(pi["id"])),
                        )
                elif is_shipped and cur_exec != 2:
                    cur.execute("SELECT * FROM erp_purchase_order WHERE id = %s", (pid,))
                    refreshed = cur.fetchone()
                    if refreshed:
                        cgrk_no = _auto_create_pending_cgrk_for_v2_po_in_tx(cur, tenant_id, user_id, refreshed)
                        if cgrk_no:
                            created_cgrks.append(cgrk_no)
            conn.commit()
    return _ok({"message": "保存成功", "createdPurchaseIns": created_cgrks})


def v2_delete_purchase_orders(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择要失效的采购订单")
    with _erp_db() as conn:
        with conn.cursor() as cur:
            for pid in ids:
                cur.execute(
                    "SELECT audit_status FROM erp_purchase_order WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (pid, tenant_id),
                )
                row = cur.fetchone()
                if not row:
                    continue
                if int(row.get("audit_status") or 0) == 1:
                    return _fail("已审核的采购订单不允许置为失效")
                cur.execute(
                    "UPDATE erp_purchase_order SET is_valid = 1, update_user = %s WHERE id = %s AND tenant_id = %s",
                    (username[:64], pid, tenant_id),
                )
                cur.execute("UPDATE erp_purchase_order_item SET is_valid = 1 WHERE po_id = %s", (pid,))
            conn.commit()
    return _ok({"message": "已置为失效"})


def v2_force_close_purchase_orders(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择采购订单")
    ph = ",".join(["%s"] * len(ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE erp_purchase_order SET exec_status = 2, update_user = %s WHERE tenant_id = %s AND id IN ({ph})",
                [username[:64], tenant_id, *ids],
            )
            conn.commit()
    return _ok({"message": "已强制结单"})


# ==============================================================================
# 3. 销售订单（erp_sale_order / erp_sale_order_item）
# ==============================================================================

def _format_so_head(r: Dict[str, Any]) -> Dict[str, Any]:
    d = _serialize_row(r)
    ct = _fmt_dt(d.get("create_time"))
    ut = _fmt_dt(d.get("update_time")) or ct
    tot = round(_to_float(d.get("total_amount"), 0.0), 6)
    dep = round(_to_float(d.get("deposit"), 0.0), 6)
    st = str(int(d.get("audit_status") or 0))
    ex = int(d.get("exec_status") or 0)
    is_v = int(d.get("is_valid") or 0)
    mat_cnt = round(_to_float(d.get("material_count"), 0.0), 4)
    alloc_out = round(_to_float(d.get("allocated_out_qty"), 0.0), 4)
    pend_cnt = int(d.get("pending_out_count") or 0)
    rem_ship = round(max(0.0, mat_cnt - alloc_out), 4)
    fin_dep = round(_to_float(d.get("finish_deposit"), 0.0), 6)
    return {
        "id": int(d["id"]),
        "number": d.get("so_no") or "",
        "defaultNumber": d.get("so_no") or "",
        "organId": d.get("customer_id"),
        "organName": d.get("customer_name") or "",
        "accountId": d.get("account_id"),
        "accountName": d.get("account_name") or "",
        "type": "其它",
        "subType": "销售订单",
        "depotHeadType": "其它销售订单",
        "status": st,
        "execStatus": ex,
        "auditRemark": d.get("audit_remark") or "",
        "totalPrice": tot,
        "discountLastMoney": tot,
        "otherMoney": 0,
        "changeAmount": dep,
        "deposit": dep,
        "finishDeposit": fin_dep,
        "lastDeposit": round(max(0.0, dep - fin_dep), 6),
        "materialsList": d.get("materials_list") or "",
        "materialCount": mat_cnt,
        "allocatedOutQty": alloc_out,
        "pendingOutCount": pend_cnt,
        "remainingToShipQty": rem_ship,
        "creator": d.get("creator_id"),
        "userName": d.get("user_name") or d.get("create_user") or "",
        "creatorName": d.get("user_name") or d.get("create_user") or "",
        "remark": d.get("remark") or "",
        "createTimeStr": ct,
        "operTimeStr": ct,
        "updateTimeStr": ut,
        "deleteFlag": "1" if is_v == 1 else "0",
        "isValid": is_v,
    }


def v2_list_sale_orders(
    tenant_id: int,
    current_page: int = 1,
    page_size: int = 10,
    search_raw: str = "",
) -> Dict[str, Any]:
    page = max(1, int(current_page or 1))
    size = min(200, max(1, int(page_size or 10)))
    offset = (page - 1) * size
    s = _parse_search(search_raw)

    clauses = ["so.tenant_id = %s"]
    params: List[Any] = [tenant_id]
    _build_valid_filter(clauses, "so", s)
    _build_date_filter(clauses, params, "so", s)

    num = _clean_str(s.get("number"))
    if num:
        clauses.append("so.so_no LIKE %s")
        params.append(f"%{num}%")
    oid = _clean_str(s.get("organId"))
    if oid and oid.isdigit():
        clauses.append("so.customer_id = %s")
        params.append(int(oid))
    aid = _clean_str(s.get("accountId"))
    if aid and aid.isdigit():
        clauses.append("so.account_id = %s")
        params.append(int(aid))
    st = _clean_str(s.get("status"))
    if st:
        sts = [int(x) for x in st.split(",") if x.strip().isdigit()]
        if sts:
            clauses.append(f"so.audit_status IN ({','.join(['%s'] * len(sts))})")
            params.extend(sts)
    exs = _clean_str(s.get("execStatus"))
    if exs:
        ex_list = [int(x) for x in exs.split(",") if x.strip().isdigit()]
        if ex_list:
            clauses.append(f"so.exec_status IN ({','.join(['%s'] * len(ex_list))})")
            params.extend(ex_list)
    creator = _clean_str(s.get("creator"))
    if creator and creator.isdigit():
        clauses.append("so.creator_id = %s")
        params.append(int(creator))
    remark = _clean_str(s.get("remark"))
    if remark:
        clauses.append("so.remark LIKE %s")
        params.append(f"%{remark}%")
    mp = _clean_str(s.get("materialParam"))
    if mp:
        like = f"%{mp}%"
        clauses.append(
            """
            EXISTS (
              SELECT 1 FROM erp_sale_order_item soi2
              LEFT JOIN jsh_material m2 ON m2.id = soi2.material_id
              LEFT JOIN jsh_material_extend me2 ON me2.id = soi2.material_extend_id
              WHERE soi2.so_id = so.id AND soi2.is_valid = 0
                AND (IFNULL(me2.bar_code,'') LIKE %s OR IFNULL(m2.name,'') LIKE %s
                     OR IFNULL(m2.standard,'') LIKE %s OR IFNULL(m2.model,'') LIKE %s
                     OR IFNULL(m2.brand,'') LIKE %s OR IFNULL(m2.mnemonic,'') LIKE %s)
            )
            """
        )
        params.extend([like, like, like, like, like, like])

    where_sql = " AND ".join(clauses)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM erp_sale_order so WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(
                f"""
                SELECT so.*,
                       IFNULL(s.supplier, '') AS customer_name,
                       IFNULL(a.name, '') AS account_name,
                       IFNULL(u.username, so.create_user) AS user_name,
                       (SELECT GROUP_CONCAT(CONCAT('[#', m.id, '] ', IFNULL(m.name,''), IF(IFNULL(m.standard,'') != '' AND m.standard != m.name, CONCAT(' ', m.standard), '')) SEPARATOR '，')
                        FROM erp_sale_order_item soi
                        LEFT JOIN jsh_material m ON m.id = soi.material_id
                        WHERE soi.so_id = so.id AND soi.is_valid = 0) AS materials_list,
                       (SELECT COALESCE(SUM(soi.ordered_qty), 0)
                        FROM erp_sale_order_item soi
                        WHERE soi.so_id = so.id AND soi.is_valid = 0) AS material_count,
                       (SELECT COALESCE(SUM(di.oper_number), 0)
                        FROM jsh_depot_head dh
                        JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
                        WHERE dh.tenant_id = so.tenant_id AND dh.link_number = so.so_no
                          AND dh.type = '出库' AND dh.sub_type = '销售'
                          AND IFNULL(dh.delete_flag,'0') != '1' AND IFNULL(dh.status,'0') != '4') AS allocated_out_qty,
                       (SELECT COUNT(*)
                        FROM jsh_depot_head dh
                        WHERE dh.tenant_id = so.tenant_id AND dh.link_number = so.so_no
                          AND dh.type = '出库' AND dh.sub_type = '销售'
                          AND IFNULL(dh.delete_flag,'0') != '1' AND IFNULL(dh.status,'0') = '0') AS pending_out_count,
                       (SELECT COALESCE(SUM(IFNULL(dh.deposit, 0)), 0)
                        FROM jsh_depot_head dh
                        WHERE dh.tenant_id = so.tenant_id AND dh.link_number = so.so_no
                          AND dh.type = '出库' AND dh.sub_type = '销售'
                          AND IFNULL(dh.delete_flag,'0') != '1' AND IFNULL(dh.status,'0') != '4') AS finish_deposit
                FROM erp_sale_order so
                LEFT JOIN jsh_supplier s ON s.id = so.customer_id
                LEFT JOIN jsh_account a ON a.id = so.account_id
                LEFT JOIN jsh_user u ON u.id = so.creator_id
                WHERE {where_sql}
                ORDER BY so.update_time DESC, so.id DESC
                LIMIT %s OFFSET %s
                """,
                [*params, size, offset],
            )
            rows = [_format_so_head(r) for r in (cur.fetchall() or [])]
    return _ok({"total": total, "rows": rows})


def v2_get_sale_order_items(tenant_id: int, so_id: int, is_read_only: str = "0") -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT so_no FROM erp_sale_order WHERE id = %s AND tenant_id = %s LIMIT 1", (int(so_id), tenant_id))
            so_head = cur.fetchone() or {}
            so_no = _clean_str(so_head.get("so_no"))
            cur.execute(
                """
                SELECT soi.*, m.name, m.standard, m.model, m.brand, m.color, m.mfrs, m.img_name, m.position,
                       me.bar_code,
                       (SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs
                        WHERE cs.tenant_id = soi.tenant_id AND cs.material_id = soi.material_id
                          AND IFNULL(cs.delete_flag,'0') != '1') AS live_stock
                FROM erp_sale_order_item soi
                LEFT JOIN jsh_material m ON m.id = soi.material_id
                LEFT JOIN jsh_material_extend me ON me.id = soi.material_extend_id
                WHERE soi.so_id = %s AND soi.tenant_id = %s AND soi.is_valid = 0
                ORDER BY soi.id ASC
                """,
                (int(so_id), tenant_id),
            )
            raw_rows = cur.fetchall() or []

            deliv_map: Dict[int, float] = {}
            if so_no:
                cur.execute(
                    """
                    SELECT di.material_id, COALESCE(SUM(di.oper_number), 0) AS dq
                    FROM jsh_depot_head dh
                    JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
                    WHERE dh.tenant_id = %s AND dh.type = '出库' AND dh.sub_type = '销售'
                      AND dh.status = '1' AND dh.link_number = %s AND IFNULL(dh.delete_flag,'0') != '1'
                    GROUP BY di.material_id
                    """,
                    (tenant_id, so_no),
                )
                for rr in cur.fetchall() or []:
                    deliv_map[int(rr["material_id"])] = _to_float(rr.get("dq"), 0.0)

    rows = []
    sum_qty = 0.0
    sum_amt = 0.0
    sum_tax = 0.0
    sum_tax_last = 0.0
    for r in raw_rows:
        d = _serialize_row(r)
        mid = int(d["material_id"])
        qty = round(_to_float(d.get("ordered_qty"), 0.0), 4)
        fin = round(deliv_map.get(mid, _to_float(d.get("delivered_qty"), 0.0)), 4)
        up = round(_to_float(d.get("unit_price"), 0.0), 6)
        amt = round(_to_float(d.get("amount"), qty * up), 6)
        sum_qty += qty
        sum_amt += amt
        sum_tax_last += amt
        rows.append({
            "id": int(d["id"]),
            "headerId": int(d["so_id"]),
            "materialId": mid,
            "materialExtendId": d.get("material_extend_id"),
            "barCode": d.get("bar_code") or "",
            "name": d.get("name") or "",
            "standard": d.get("standard") or "",
            "model": d.get("model") or "",
            "brand": d.get("brand") or "",
            "mfrs": d.get("mfrs") or "",
            "unit": d.get("unit") or "个",
            "materialUnit": d.get("unit") or "个",
            "operNumber": qty,
            "preNumber": qty,
            "finishNumber": fin,
            "finishPurchaseNumber": 0,
            "unitPrice": up,
            "taxUnitPrice": up,
            "allPrice": amt,
            "taxRate": 0,
            "taxMoney": 0,
            "taxLastMoney": amt,
            "stock": round(_to_float(d.get("live_stock"), 0.0), 4),
            "imgName": d.get("img_name") or "",
            "position": d.get("position") or "",
            "remark": d.get("remark") or "",
            "mType": "普通",
        })

    if str(is_read_only) == "1" and rows:
        rows.append({
            "barCode": "",
            "name": "合计",
            "operNumber": round(sum_qty, 4),
            "allPrice": round(sum_amt, 2),
            "taxMoney": round(sum_tax, 2),
            "taxLastMoney": round(sum_tax_last, 2),
            "mType": "",
        })
    return _ok({"total": len(raw_rows), "rows": rows})


def v2_save_sale_order(
    tenant_id: int,
    user_id: int,
    username: str,
    info: Dict[str, Any],
    rows: List[Dict[str, Any]],
    is_edit: bool = False,
) -> Dict[str, Any]:
    if not rows:
        return _fail("请至少添加一条销售商品明细")
    cust_raw = info.get("organId")
    cust_id = int(cust_raw) if cust_raw and str(cust_raw).isdigit() else None
    if not cust_id:
        return _fail("请选择客户")
    acc_raw = info.get("accountId")
    acc_id = int(acc_raw) if acc_raw and str(acc_raw).isdigit() and int(acc_raw) > 0 else None
    deposit = round(abs(_to_float(info.get("changeAmount") or info.get("deposit"), 0.0)), 6)
    remark = _clean_str(info.get("remark"))[:500]
    want_audit = str(info.get("status") or "0") == "1"

    with _erp_db() as conn:
        with conn.cursor() as cur:
            parsed = []
            need_by_mat: Dict[int, float] = {}
            for r in rows:
                qty = int(round(_to_float(r.get("operNumber") or r.get("qty"), 0.0)))
                if qty <= 0:
                    return _fail("销售数量必须为正整数")
                mid, me_id, unit, _ = _resolve_material_row(cur, tenant_id, r)
                up = round(_to_float(r.get("unitPrice") or r.get("unit_price"), 0.0), 6)
                amt = round(_to_float(r.get("allPrice") or r.get("amount"), qty * up), 6)
                need_by_mat[mid] = need_by_mat.get(mid, 0.0) + qty
                parsed.append((mid, me_id, unit, qty, up, amt, _clean_str(r.get("remark"))[:255]))

            # 严控超卖：校验每个商品实时库存是否充足
            for mid, req_qty in need_by_mat.items():
                live_stk = _get_material_stock_in_depot(cur, tenant_id, mid, None)
                if req_qty > live_stk + 1e-6:
                    cur.execute("SELECT name, standard FROM jsh_material WHERE id = %s LIMIT 1", (mid,))
                    mr = cur.fetchone() or {}
                    m_label = _clean_str(mr.get("name")) or f"商品ID={mid}"
                    return _fail(f"商品【{m_label}】实时库存不足：当前可用库存 {int(live_stk)}，下单数量 {int(req_qty)}")

            tot_amt = round(sum(x[5] for x in parsed), 6)

            if is_edit:
                so_id = int(info.get("id") or 0)
                cur.execute(
                    "SELECT id, audit_status FROM erp_sale_order WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (so_id, tenant_id),
                )
                ex = cur.fetchone()
                if not ex:
                    return _fail("未找到要修改的销售订单")
                if int(ex.get("audit_status") or 0) == 1:
                    return _fail("已审核的销售订单不允许修改")
                cur.execute(
                    """
                    UPDATE erp_sale_order
                    SET customer_id = %s, account_id = %s,
                        total_amount = %s, deposit = %s,
                        remark = %s, audit_status = 0, audit_remark = '', update_user = %s
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (
                        cust_id, acc_id, tot_amt, deposit,
                        remark, username[:64], so_id, tenant_id,
                    ),
                )
                cur.execute("UPDATE erp_sale_order_item SET is_valid = 1 WHERE so_id = %s AND is_valid = 0", (so_id,))
            else:
                so_no = _clean_str(info.get("number"))
                if not so_no:
                    so_no = _next_jsh_bill_no(cur, "XSDD")
                else:
                    cur.execute("SELECT 1 FROM erp_sale_order WHERE tenant_id = %s AND so_no = %s LIMIT 1", (tenant_id, so_no))
                    if cur.fetchone():
                        so_no = _next_jsh_bill_no(cur, "XSDD")
                cur.execute(
                    """
                    INSERT INTO erp_sale_order (
                      tenant_id, so_no, customer_id, account_id,
                      total_amount, deposit,
                      audit_status, audit_remark, exec_status, remark,
                      creator_id, create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, 0, '', 0, %s, %s, %s, %s, 0)
                    """,
                    (
                        tenant_id, so_no, cust_id, acc_id,
                        tot_amt, deposit,
                        remark, user_id, username[:64], username[:64],
                    ),
                )
                so_id = int(cur.lastrowid)

            cur.executemany(
                """
                INSERT INTO erp_sale_order_item (
                  tenant_id, so_id, material_id, material_extend_id, unit,
                  ordered_qty, delivered_qty, unit_price, amount, remark,
                  create_user, update_user, is_valid
                ) VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, 0)
                """,
                [
                    (tenant_id, so_id, x[0], x[1], x[2], x[3], x[4], x[5], x[6], username[:64], username[:64])
                    for x in parsed
                ],
            )
            conn.commit()

    if want_audit:
        return v2_audit_sale_orders(tenant_id, username, [so_id], "1", "")
    return _ok({"id": so_id, "message": "保存成功"})


def v2_audit_sale_orders(
    tenant_id: int,
    username: str,
    ids: List[int],
    status: str,
    audit_remark: str = "",
) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择销售订单")
    st_clean = str(status).strip()
    rem = _clean_str(audit_remark)[:500]
    if st_clean == "4" and not rem:
        return _fail("审核不通过时必须填写不通过原因")
    st_int = 4 if st_clean == "4" else (1 if st_clean == "1" else 0)
    ph = ",".join(["%s"] * len(ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE erp_sale_order
                SET audit_status = %s, audit_remark = %s, update_user = %s
                WHERE tenant_id = %s AND is_valid = 0 AND id IN ({ph})
                """,
                [st_int, rem if st_int == 4 else "", username[:64], tenant_id, *ids],
            )
            conn.commit()
    return _ok({"message": "审核操作成功"})


def v2_delete_sale_orders(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择要失效的销售订单")
    with _erp_db() as conn:
        with conn.cursor() as cur:
            for sid in ids:
                cur.execute(
                    "SELECT audit_status FROM erp_sale_order WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                    (sid, tenant_id),
                )
                row = cur.fetchone()
                if not row:
                    continue
                if int(row.get("audit_status") or 0) == 1:
                    return _fail("已审核的销售订单不允许置为失效")
                cur.execute(
                    "UPDATE erp_sale_order SET is_valid = 1, update_user = %s WHERE id = %s AND tenant_id = %s",
                    (username[:64], sid, tenant_id),
                )
                cur.execute("UPDATE erp_sale_order_item SET is_valid = 1 WHERE so_id = %s", (sid,))
            conn.commit()
    return _ok({"message": "已置为失效"})


def v2_force_close_sale_orders(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    if not ids:
        return _fail("请先选择销售订单")
    ph = ",".join(["%s"] * len(ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE erp_sale_order SET exec_status = 2, update_user = %s WHERE tenant_id = %s AND id IN ({ph})",
                [username[:64], tenant_id, *ids],
            )
            conn.commit()
    return _ok({"message": "已强制结单"})


# ==============================================================================
# 4. 跨订单按业务单号查询 & 下游关联凭证查询（供 BillDetail.vue 使用）
# ==============================================================================

def v2_find_order_by_number(tenant_id: int, number: str) -> Dict[str, Any]:
    num = _clean_str(number)
    if not num:
        return _fail("业务单号不能为空", 400)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if num.startswith("QGD"):
                cur.execute(
                    """
                    SELECT pa.*, IFNULL(u.username, pa.create_user) AS user_name
                    FROM erp_purchase_apply pa
                    LEFT JOIN jsh_user u ON u.id = pa.creator_id
                    WHERE pa.tenant_id = %s AND pa.apply_no = %s LIMIT 1
                    """,
                    (tenant_id, num),
                )
                row = cur.fetchone()
                if row:
                    return _ok(_format_apply_head(row))
            elif num.startswith("CGDD"):
                cur.execute(
                    """
                    SELECT po.*, IFNULL(s.supplier, '') AS supplier_name,
                           IFNULL(a.name, '') AS account_name,
                           IFNULL(u.username, po.create_user) AS user_name
                    FROM erp_purchase_order po
                    LEFT JOIN jsh_supplier s ON s.id = po.supplier_id
                    LEFT JOIN jsh_account a ON a.id = po.account_id
                    LEFT JOIN jsh_user u ON u.id = po.creator_id
                    WHERE po.tenant_id = %s AND po.po_no = %s LIMIT 1
                    """,
                    (tenant_id, num),
                )
                row = cur.fetchone()
                if row:
                    return _ok(_format_po_head(row))
            elif num.startswith("XSDD"):
                cur.execute(
                    """
                    SELECT so.*, IFNULL(s.supplier, '') AS customer_name,
                           IFNULL(a.name, '') AS account_name,
                           IFNULL(u.username, so.create_user) AS user_name
                    FROM erp_sale_order so
                    LEFT JOIN jsh_supplier s ON s.id = so.customer_id
                    LEFT JOIN jsh_account a ON a.id = so.account_id
                    LEFT JOIN jsh_user u ON u.id = so.creator_id
                    WHERE so.tenant_id = %s AND so.so_no = %s LIMIT 1
                    """,
                    (tenant_id, num),
                )
                row = cur.fetchone()
                if row:
                    return _ok(_format_so_head(row))
    return _fail(f"未找到业务单号：{num}", 404)


def v2_get_downstream_bills(tenant_id: int, number: str) -> Dict[str, Any]:
    num = _clean_str(number)
    out = []
    if not num:
        return _ok(out)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if num.startswith("QGD"):
                cur.execute(
                    "SELECT po_no AS number FROM erp_purchase_order WHERE tenant_id = %s AND apply_no = %s AND is_valid = 0 ORDER BY id DESC",
                    (tenant_id, num),
                )
                for r in cur.fetchall() or []:
                    out.append({"number": r["number"]})
            else:
                cur.execute(
                    "SELECT number FROM jsh_depot_head WHERE tenant_id = %s AND link_number = %s AND IFNULL(delete_flag,'0') != '1' ORDER BY id DESC",
                    (tenant_id, num),
                )
                for r in cur.fetchall() or []:
                    out.append({"number": r["number"]})
    return _ok(out)
