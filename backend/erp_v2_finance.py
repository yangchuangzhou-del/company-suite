# -*- coding: utf-8 -*-
"""
V2 财务管理领域服务（严格复用 jsh_account / jsh_account_head / jsh_account_item / jsh_in_out_item，
并与 jsh_depot_head / erp_sale_order / erp_outsource_order 实时资金流水和应收应付强对齐）：
1. 资金账户与全量资金流水（概览 KPI + 实时余额 + 合并业务/财务流水 + 账户转账）
2. 应收与客户收款（待收款出库单/退货挂账 + 一键合并收款核销 + 收款流水）
3. 应付与供应商付款（待付款采购入库单 + 委外贴片加工费结算 + 一键合并付款核销 + 付款流水）
4. 费用支出与其它收入 + 收支科目维护
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from backend.erp_bom import _erp_db, _clean_str
from backend.erp_v2_domain import _to_float, _serialize_row, _next_jsh_bill_no


DEFAULT_IN_OUT_ITEMS = [
    ("物流快递费", "支出"),
    ("打样与研发费", "支出"),
    ("房租水电", "支出"),
    ("贴片加工费", "支出"),
    ("办公与耗材", "支出"),
    ("平台佣金与推广", "支出"),
    ("平台补贴与返佣", "收入"),
    ("其它营业外收入", "收入"),
]


def _ensure_default_in_out_items(cur, tenant_id: int) -> None:
    for name, typ in DEFAULT_IN_OUT_ITEMS:
        cur.execute(
            "SELECT id FROM jsh_in_out_item WHERE tenant_id = %s AND name = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
            (tenant_id, name),
        )
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO jsh_in_out_item (name, type, remark, enabled, sort, tenant_id, delete_flag, is_valid)
                VALUES (%s, %s, '系统默认科目', b'1', '10', %s, '0', 0)
                """,
                (name, typ, tenant_id),
            )


def _round2(val: Any) -> float:
    return round(_to_float(val, 0.0), 2)


def _month_start_str() -> str:
    now = datetime.datetime.now()
    return now.strftime("%Y-%m-01 00:00:00")


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _compute_account_balances(cur, tenant_id: int) -> List[Dict[str, Any]]:
    month_start = _month_start_str()
    cur.execute(
        """
        SELECT id, name, serial_no, initial_amount, remark, enabled, sort, is_default
        FROM jsh_account
        WHERE tenant_id = %s AND IFNULL(delete_flag,'0') != '1'
        ORDER BY is_default DESC, sort ASC, id ASC
        """,
        (tenant_id,),
    )
    accounts = cur.fetchall() or []
    result = []
    for a in accounts:
        aid = int(a["id"])
        init_amt = _round2(a.get("initial_amount"))

        # 1. jsh_depot_head (audited bills only: status in 1,2,3)
        cur.execute(
            """
            SELECT COALESCE(SUM(change_amount), 0) AS tot,
                   COALESCE(SUM(CASE WHEN oper_time >= %s AND change_amount > 0 THEN change_amount ELSE 0 END), 0) AS m_in,
                   COALESCE(SUM(CASE WHEN oper_time >= %s AND change_amount < 0 THEN ABS(change_amount) ELSE 0 END), 0) AS m_out
            FROM jsh_depot_head
            WHERE tenant_id = %s AND account_id = %s AND IFNULL(pay_type,'') != '预付款'
              AND status IN ('1','2','3') AND IFNULL(delete_flag,'0') != '1'
            """,
            (month_start, month_start, tenant_id, aid),
        )
        r_dh = cur.fetchone() or {}

        # 2. V2 erp_sale_order deposit (audited)
        cur.execute(
            """
            SELECT COALESCE(SUM(deposit), 0) AS tot,
                   COALESCE(SUM(CASE WHEN create_time >= %s THEN deposit ELSE 0 END), 0) AS m_in
            FROM erp_sale_order
            WHERE tenant_id = %s AND account_id = %s AND audit_status = 1 AND is_valid = 0 AND IFNULL(deposit, 0) > 0
            """,
            (month_start, tenant_id, aid),
        )
        r_so = cur.fetchone() or {}

        # 3. jsh_account_head (main account: 收入/支出/转账转出; status = '1')
        cur.execute(
            """
            SELECT COALESCE(SUM(change_amount), 0) AS tot,
                   COALESCE(SUM(CASE WHEN bill_time >= %s AND change_amount > 0 THEN change_amount ELSE 0 END), 0) AS m_in,
                   COALESCE(SUM(CASE WHEN bill_time >= %s AND change_amount < 0 THEN ABS(change_amount) ELSE 0 END), 0) AS m_out
            FROM jsh_account_head
            WHERE tenant_id = %s AND account_id = %s AND status = '1' AND IFNULL(delete_flag,'0') != '1'
            """,
            (month_start, month_start, tenant_id, aid),
        )
        r_ah = cur.fetchone() or {}

        # 4. jsh_account_item (detail account: 收款/付款/转账转入; header status = '1')
        cur.execute(
            """
            SELECT COALESCE(SUM(ai.each_amount), 0) AS tot,
                   COALESCE(SUM(CASE WHEN ah.bill_time >= %s AND ai.each_amount > 0 THEN ai.each_amount ELSE 0 END), 0) AS m_in,
                   COALESCE(SUM(CASE WHEN ah.bill_time >= %s AND ai.each_amount < 0 THEN ABS(ai.each_amount) ELSE 0 END), 0) AS m_out
            FROM jsh_account_head ah
            JOIN jsh_account_item ai ON ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0') != '1'
            WHERE ah.tenant_id = %s AND ai.account_id = %s AND ah.status = '1' AND IFNULL(ah.delete_flag,'0') != '1'
            """,
            (month_start, month_start, tenant_id, aid),
        )
        r_ai = cur.fetchone() or {}

        bal = round(
            init_amt
            + _to_float(r_dh.get("tot"))
            + _to_float(r_so.get("tot"))
            + _to_float(r_ah.get("tot"))
            + _to_float(r_ai.get("tot")),
            2,
        )
        m_in = round(
            _to_float(r_dh.get("m_in"))
            + _to_float(r_so.get("m_in"))
            + _to_float(r_ah.get("m_in"))
            + _to_float(r_ai.get("m_in")),
            2,
        )
        m_out = round(
            _to_float(r_dh.get("m_out"))
            + _to_float(r_ah.get("m_out"))
            + _to_float(r_ai.get("m_out")),
            2,
        )
        result.append(
            {
                "id": aid,
                "name": _clean_str(a.get("name")),
                "serial_no": _clean_str(a.get("serial_no")),
                "initial_amount": init_amt,
                "current_balance": bal,
                "month_in": m_in,
                "month_out": m_out,
                "remark": _clean_str(a.get("remark")),
                "enabled": bool(a.get("enabled") in (True, 1, b"\x01")),
                "is_default": bool(a.get("is_default") in (True, 1, b"\x01")),
                "sort": _clean_str(a.get("sort")),
            }
        )
    return result


def get_finance_overview(tenant_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            _ensure_default_in_out_items(cur, tenant_id)
            conn.commit()
            accounts = _compute_account_balances(cur, tenant_id)

    rec = get_receivables_data(tenant_id)
    pay = get_payables_data(tenant_id)
    total_balance = round(sum(a["current_balance"] for a in accounts if a["enabled"]), 2)
    month_in = round(sum(a["month_in"] for a in accounts if a["enabled"]), 2)
    month_out = round(sum(a["month_out"] for a in accounts if a["enabled"]), 2)
    return {
        "kpis": {
            "total_balance": total_balance,
            "month_in": month_in,
            "month_out": month_out,
            "total_receivable": rec["summary"]["total_pending"],
            "pending_receivable_count": rec["summary"]["pending_count"],
            "total_payable": pay["summary"]["total_pending"],
            "pending_payable_count": pay["summary"]["pending_count"],
        },
        "accounts": accounts,
    }


def get_finance_ledger(
    tenant_id: int,
    account_id: Optional[int] = None,
    direction: str = "ALL",
    q: str = "",
    begin_date: str = "",
    end_date: str = "",
    limit: int = 300,
) -> Dict[str, Any]:
    """统一资金流水：合并业务单据实收/实退 + V2 销售订单预收订金 + 财务收付款/费用/转账（仅已审核）。"""
    rows: List[Dict[str, Any]] = []
    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 1. jsh_depot_head
            cur.execute(
                """
                SELECT dh.id, dh.number AS bill_no, dh.type, dh.sub_type, dh.change_amount AS amount,
                       dh.oper_time AS biz_time, dh.account_id, IFNULL(a.name,'') AS account_name,
                       IFNULL(s.supplier,'') AS partner_name, IFNULL(dh.remark,'') AS remark,
                       'BILL' AS source
                FROM jsh_depot_head dh
                LEFT JOIN jsh_account a ON a.id = dh.account_id
                LEFT JOIN jsh_supplier s ON s.id = dh.organ_id
                WHERE dh.tenant_id = %s AND dh.status IN ('1','2','3')
                  AND IFNULL(dh.delete_flag,'0') != '1'
                  AND IFNULL(dh.pay_type,'') != '预付款'
                  AND dh.account_id IS NOT NULL
                  AND IFNULL(dh.change_amount, 0) != 0
                """,
                (tenant_id,),
            )
            for r in cur.fetchall() or []:
                amt = _round2(r.get("amount"))
                st = _clean_str(r.get("sub_type"))
                tp = _clean_str(r.get("type"))
                biz_label = f"{st}{tp}"
                if st == "销售" and tp == "出库":
                    biz_label = "销售出库收款"
                elif st == "销售退货":
                    biz_label = "销售退货退款"
                elif st == "采购" and tp == "入库":
                    biz_label = "采购入库现付"
                elif st == "采购退货":
                    biz_label = "采购退货退款"
                rows.append(
                    {
                        "uid": f"dh_{r['id']}",
                        "bill_no": _clean_str(r.get("bill_no")),
                        "biz_type": biz_label,
                        "source": "业务单据",
                        "account_id": int(r["account_id"]),
                        "account_name": _clean_str(r.get("account_name")),
                        "partner_name": _clean_str(r.get("partner_name")),
                        "amount": amt,
                        "direction": "IN" if amt > 0 else "OUT",
                        "biz_time": _serialize_row({"t": r.get("biz_time")})["t"],
                        "remark": _clean_str(r.get("remark")),
                    }
                )

            # 2. V2 erp_sale_order deposit
            cur.execute(
                """
                SELECT so.id, so.so_no AS bill_no, so.deposit AS amount, so.create_time AS biz_time,
                       so.account_id, IFNULL(a.name,'') AS account_name,
                       IFNULL(s.supplier,'') AS partner_name, IFNULL(so.remark,'') AS remark
                FROM erp_sale_order so
                LEFT JOIN jsh_account a ON a.id = so.account_id
                LEFT JOIN jsh_supplier s ON s.id = so.customer_id
                WHERE so.tenant_id = %s AND so.is_valid = 0 AND so.audit_status = 1
                  AND so.account_id IS NOT NULL AND IFNULL(so.deposit, 0) > 0
                """,
                (tenant_id,),
            )
            for r in cur.fetchall() or []:
                amt = _round2(r.get("amount"))
                rows.append(
                    {
                        "uid": f"so_{r['id']}",
                        "bill_no": _clean_str(r.get("bill_no")),
                        "biz_type": "销售订单预收订金",
                        "source": "销售订单",
                        "account_id": int(r["account_id"]),
                        "account_name": _clean_str(r.get("account_name")),
                        "partner_name": _clean_str(r.get("partner_name")),
                        "amount": amt,
                        "direction": "IN",
                        "biz_time": _serialize_row({"t": r.get("biz_time")})["t"],
                        "remark": _clean_str(r.get("remark")),
                    }
                )

            # 3. jsh_account_head main account (收入 / 支出 / 转账转出)
            cur.execute(
                """
                SELECT ah.id, ah.bill_no, ah.type, ah.change_amount AS amount, ah.bill_time AS biz_time,
                       ah.account_id, IFNULL(a.name,'') AS account_name,
                       IFNULL(s.supplier,'') AS partner_name, IFNULL(ah.remark,'') AS remark,
                       (SELECT GROUP_CONCAT(DISTINCT ioi.name SEPARATOR ',')
                        FROM jsh_account_item ai2
                        LEFT JOIN jsh_in_out_item ioi ON ioi.id = ai2.in_out_item_id
                        WHERE ai2.header_id = ah.id AND IFNULL(ai2.delete_flag,'0')!='1') AS item_names
                FROM jsh_account_head ah
                LEFT JOIN jsh_account a ON a.id = ah.account_id
                LEFT JOIN jsh_supplier s ON s.id = ah.organ_id
                WHERE ah.tenant_id = %s AND ah.status = '1' AND IFNULL(ah.delete_flag,'0') != '1'
                  AND ah.account_id IS NOT NULL AND IFNULL(ah.change_amount, 0) != 0
                """,
                (tenant_id,),
            )
            for r in cur.fetchall() or []:
                amt = _round2(r.get("amount"))
                t = _clean_str(r.get("type"))
                item_names = _clean_str(r.get("item_names"))
                biz_type = "账户转账(转出)" if t == "转账" else (f"{t}·{item_names}" if item_names else t)
                rows.append(
                    {
                        "uid": f"ah_{r['id']}",
                        "bill_no": _clean_str(r.get("bill_no")),
                        "biz_type": biz_type,
                        "source": "财务单据",
                        "account_id": int(r["account_id"]),
                        "account_name": _clean_str(r.get("account_name")),
                        "partner_name": _clean_str(r.get("partner_name")),
                        "amount": amt,
                        "direction": "IN" if amt > 0 else "OUT",
                        "biz_time": _serialize_row({"t": r.get("biz_time")})["t"],
                        "remark": _clean_str(r.get("remark")),
                    }
                )

            # 4. jsh_account_item detail account (收款 / 付款 / 转账转入)
            cur.execute(
                """
                SELECT ai.id, ah.bill_no, ah.type, ai.each_amount AS amount, ah.bill_time AS biz_time,
                       ai.account_id, IFNULL(a.name,'') AS account_name,
                       IFNULL(s.supplier,'') AS partner_name,
                       COALESCE(NULLIF(ai.remark,''), ah.remark, '') AS remark
                FROM jsh_account_head ah
                JOIN jsh_account_item ai ON ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0') != '1'
                LEFT JOIN jsh_account a ON a.id = ai.account_id
                LEFT JOIN jsh_supplier s ON s.id = ah.organ_id
                WHERE ah.tenant_id = %s AND ah.status = '1' AND IFNULL(ah.delete_flag,'0') != '1'
                  AND ai.account_id IS NOT NULL AND IFNULL(ai.each_amount, 0) != 0
                """,
                (tenant_id,),
            )
            for r in cur.fetchall() or []:
                amt = _round2(r.get("amount"))
                t = _clean_str(r.get("type"))
                biz_type = "账户转账(转入)" if t == "转账" else ("客户收款核销" if t == "收款" else ("供应商付款核销" if t == "付款" else t))
                rows.append(
                    {
                        "uid": f"ai_{r['id']}",
                        "bill_no": _clean_str(r.get("bill_no")),
                        "biz_type": biz_type,
                        "source": "财务核销",
                        "account_id": int(r["account_id"]),
                        "account_name": _clean_str(r.get("account_name")),
                        "partner_name": _clean_str(r.get("partner_name")),
                        "amount": amt,
                        "direction": "IN" if amt > 0 else "OUT",
                        "biz_time": _serialize_row({"t": r.get("biz_time")})["t"],
                        "remark": _clean_str(r.get("remark")),
                    }
                )

    kw = _clean_str(q).lower()
    dir_up = _clean_str(direction or "ALL").upper()
    b_date = _clean_str(begin_date)
    e_date = _clean_str(end_date)

    filtered = []
    for r in rows:
        if account_id and int(r["account_id"]) != int(account_id):
            continue
        if dir_up in ("IN", "OUT") and r["direction"] != dir_up:
            continue
        bt = str(r.get("biz_time") or "")
        if b_date and bt[:10] < b_date[:10]:
            continue
        if e_date and bt[:10] > e_date[:10]:
            continue
        if kw:
            hay = f"{r['bill_no']} {r['biz_type']} {r['account_name']} {r['partner_name']} {r['remark']}".lower()
            if kw not in hay:
                continue
        filtered.append(r)

    filtered.sort(key=lambda x: str(x.get("biz_time") or ""), reverse=True)
    total_in = round(sum(r["amount"] for r in filtered if r["amount"] > 0), 2)
    total_out = round(sum(abs(r["amount"]) for r in filtered if r["amount"] < 0), 2)
    return {
        "items": filtered[: max(1, min(int(limit or 300), 1000))],
        "summary": {
            "count": len(filtered),
            "total_in": total_in,
            "total_out": total_out,
            "net": round(total_in - total_out, 2),
        },
    }


def _check_account_sufficient_balance(cur, tenant_id: int, account_id: int, outflow_amount: float, allow_overdraft: bool = False) -> None:
    """校验资金账户余额充足（禁止静默透支为负，除非显式传入 allow_overdraft=True）。"""
    if allow_overdraft or outflow_amount <= 0 or not account_id:
        return
    balances = _compute_account_balances(cur, tenant_id)
    acc = next((a for a in balances if int(a["id"]) == int(account_id)), None)
    if not acc:
        return
    cur_bal = _round2(acc.get("current_balance"))
    if cur_bal + 0.005 < outflow_amount:
        raise ValueError(
            f"账户「{acc['name']}」余额不足：当前余额 ¥{cur_bal:.2f}，本次支出 ¥{outflow_amount:.2f}，禁止透支"
        )


def create_account_transfer(tenant_id: int, user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """账户间内部转账（写入 jsh_account_head type='转账' + jsh_account_item，自动审核生效）。"""
    from_id = int(payload.get("from_account_id") or 0)
    to_id = int(payload.get("to_account_id") or 0)
    amount = _round2(payload.get("amount"))
    remark = _clean_str(payload.get("remark"))[:500]
    allow_overdraft = bool(payload.get("allow_overdraft", False))
    if not from_id or not to_id:
        raise ValueError("请选择转出账户和转入账户")
    if from_id == to_id:
        raise ValueError("转出账户和转入账户不能相同")
    if amount <= 0:
        raise ValueError("转账金额必须大于 0")

    now = _now_str()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name FROM jsh_account WHERE id IN (%s, %s) AND tenant_id = %s AND IFNULL(delete_flag,'0')!='1'",
                (from_id, to_id, tenant_id),
            )
            acc_map = {int(r["id"]): r["name"] for r in (cur.fetchall() or [])}
            if from_id not in acc_map or to_id not in acc_map:
                raise ValueError("所选账户不存在或已停用")
            _check_account_sufficient_balance(cur, tenant_id, from_id, amount, allow_overdraft=allow_overdraft)
            bill_no = _next_jsh_bill_no(cur, "ZZ")
            full_remark = remark or f"{acc_map[from_id]} 转入 {acc_map[to_id]}"
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, creator, change_amount, discount_money, total_price,
                  account_id, bill_no, bill_time, remark, file_name, status, source,
                  tenant_id, delete_flag, is_valid
                ) VALUES ('转账', %s, %s, 0, %s, %s, %s, %s, %s, '', '1', '0', %s, '0', 0)
                """,
                (user_id, -amount, amount, from_id, bill_no, now, full_remark, tenant_id),
            )
            ah_id = int(cur.lastrowid)
            cur.execute(
                """
                INSERT INTO jsh_account_item (
                  header_id, account_id, each_amount, remark, tenant_id, delete_flag, is_valid
                ) VALUES (%s, %s, %s, %s, %s, '0', 0)
                """,
                (ah_id, to_id, amount, full_remark, tenant_id),
            )
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": amount}


def get_receivables_data(tenant_id: int, customer_id: Optional[int] = None, q: str = "") -> Dict[str, Any]:
    """应收与客户收款：Tab1 待收款/应收账款（已审核销售出库欠款 & 挂账退货），Tab2 客户收款核销单与随单收款。"""
    kw = _clean_str(q).lower()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 1. Audited sales out bills with debt (deducting audited linked sales returns)
            cur.execute(
                """
                SELECT dh.id, dh.number AS bill_no, dh.sub_type, dh.organ_id AS customer_id,
                       IFNULL(s.supplier, '未指定客户') AS customer_name,
                       dh.link_number, dh.oper_time AS bill_time, dh.remark,
                       ABS(IFNULL(dh.discount_last_money, dh.total_price)) + IFNULL(dh.other_money, 0) - IFNULL(dh.deposit, 0) AS orig_need_amount,
                       IFNULL((
                           SELECT SUM(GREATEST(0, ABS(IFNULL(rt.discount_last_money, rt.total_price)) - ABS(IFNULL(rt.change_amount, 0))))
                           FROM jsh_depot_head rt
                           WHERE rt.tenant_id = dh.tenant_id AND rt.type = '入库' AND rt.sub_type = '销售退货'
                             AND rt.link_number = dh.number AND rt.status IN ('1','2','3')
                             AND IFNULL(rt.delete_flag,'0') != '1'
                       ), 0) AS returned_amount,
                       ABS(IFNULL(dh.change_amount, 0)) AS paid_on_bill,
                       IFNULL((
                           SELECT SUM(ai.each_amount)
                           FROM jsh_account_item ai
                           JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                           WHERE ai.bill_id = dh.id AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                       ), 0) AS settled_amount
                FROM jsh_depot_head dh
                LEFT JOIN jsh_supplier s ON s.id = dh.organ_id
                WHERE dh.tenant_id = %s AND dh.type = '出库' AND dh.sub_type = '销售'
                  AND dh.status IN ('1','2','3') AND IFNULL(dh.delete_flag,'0') != '1'
                ORDER BY dh.id DESC
                LIMIT 500
                """,
                (tenant_id,),
            )
            pending_bills = []
            by_customer: Dict[int, Dict[str, Any]] = {}
            for r in cur.fetchall() or []:
                orig_need = _round2(r.get("orig_need_amount"))
                ret_amt = _round2(r.get("returned_amount"))
                need = round(max(0.0, orig_need - ret_amt), 2)
                paid = round(_to_float(r.get("paid_on_bill")) + _to_float(r.get("settled_amount")), 2)
                remain = round(max(0.0, need - paid), 2)
                if remain <= 0.005:
                    continue
                cid = int(r.get("customer_id") or 0)
                cname = _clean_str(r.get("customer_name"))
                if customer_id and cid != int(customer_id):
                    continue
                if kw and kw not in f"{r.get('bill_no')} {r.get('link_number')} {cname} {r.get('remark')}".lower():
                    continue
                pending_bills.append(
                    {
                        "bill_id": int(r["id"]),
                        "bill_no": _clean_str(r.get("bill_no")),
                        "bill_type": "销售出库欠款",
                        "link_number": _clean_str(r.get("link_number")),
                        "customer_id": cid,
                        "customer_name": cname,
                        "bill_time": _serialize_row({"t": r.get("bill_time")})["t"],
                        "need_amount": need,
                        "paid_amount": paid,
                        "remain_amount": remain,
                        "remark": _clean_str(r.get("remark")),
                    }
                )
                if cid not in by_customer:
                    by_customer[cid] = {"customer_id": cid, "customer_name": cname, "bill_count": 0, "remain_amount": 0.0}
                by_customer[cid]["bill_count"] += 1
                by_customer[cid]["remain_amount"] = round(by_customer[cid]["remain_amount"] + remain, 2)

            # 2. Settlement vouchers (jsh_account_head type='收款') + direct receipts
            cur.execute(
                """
                SELECT ah.id, ah.bill_no, ah.organ_id AS customer_id, IFNULL(s.supplier,'') AS customer_name,
                       ah.total_price AS amount, ah.bill_time, ah.status, IFNULL(ah.audit_remark,'') AS audit_remark,
                       IFNULL(ah.remark,'') AS remark,
                       (SELECT GROUP_CONCAT(DISTINCT a.name SEPARATOR ',')
                        FROM jsh_account_item ai LEFT JOIN jsh_account a ON a.id = ai.account_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS account_name,
                       (SELECT GROUP_CONCAT(DISTINCT dh2.number SEPARATOR ',')
                        FROM jsh_account_item ai LEFT JOIN jsh_depot_head dh2 ON dh2.id = ai.bill_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS linked_bills
                FROM jsh_account_head ah
                LEFT JOIN jsh_supplier s ON s.id = ah.organ_id
                WHERE ah.tenant_id = %s AND ah.type = '收款' AND IFNULL(ah.delete_flag,'0') != '1'
                ORDER BY ah.id DESC
                LIMIT 200
                """,
                (tenant_id,),
            )
            vouchers = []
            for r in cur.fetchall() or []:
                cid = int(r.get("customer_id") or 0)
                if customer_id and cid != int(customer_id):
                    continue
                if kw and kw not in f"{r.get('bill_no')} {r.get('customer_name')} {r.get('linked_bills')} {r.get('remark')}".lower():
                    continue
                vouchers.append(
                    {
                        "id": int(r["id"]),
                        "bill_no": _clean_str(r.get("bill_no")),
                        "source": "收款核销单",
                        "customer_id": cid,
                        "customer_name": _clean_str(r.get("customer_name")),
                        "account_name": _clean_str(r.get("account_name")),
                        "linked_bills": _clean_str(r.get("linked_bills")),
                        "amount": _round2(abs(_to_float(r.get("amount")))),
                        "bill_time": _serialize_row({"t": r.get("bill_time")})["t"],
                        "status": _clean_str(r.get("status") or "0"),
                        "audit_remark": _clean_str(r.get("audit_remark")),
                        "remark": _clean_str(r.get("remark")),
                        "can_manage": True,
                    }
                )

            # Also include direct cash receipts from sale orders (deposit) & sale out bills
            cur.execute(
                """
                SELECT so.id, so.so_no AS bill_no, so.customer_id, IFNULL(s.supplier,'') AS customer_name,
                       IFNULL(a.name,'') AS account_name, so.deposit AS amount, so.create_time AS bill_time,
                       IFNULL(so.remark,'') AS remark
                FROM erp_sale_order so
                LEFT JOIN jsh_supplier s ON s.id = so.customer_id
                LEFT JOIN jsh_account a ON a.id = so.account_id
                WHERE so.tenant_id = %s AND so.is_valid = 0 AND so.audit_status = 1 AND IFNULL(so.deposit, 0) > 0
                UNION ALL
                SELECT dh.id, dh.number AS bill_no, dh.organ_id AS customer_id, IFNULL(s.supplier,'') AS customer_name,
                       IFNULL(a.name,'') AS account_name, dh.change_amount AS amount, dh.oper_time AS bill_time,
                       IFNULL(dh.remark,'') AS remark
                FROM jsh_depot_head dh
                LEFT JOIN jsh_supplier s ON s.id = dh.organ_id
                LEFT JOIN jsh_account a ON a.id = dh.account_id
                WHERE dh.tenant_id = %s AND dh.type = '出库' AND dh.sub_type = '销售'
                  AND dh.status IN ('1','2','3') AND IFNULL(dh.delete_flag,'0')!='1'
                  AND IFNULL(dh.change_amount, 0) > 0
                ORDER BY bill_time DESC
                LIMIT 200
                """,
                (tenant_id, tenant_id),
            )
            for r in cur.fetchall() or []:
                cid = int(r.get("customer_id") or 0)
                if customer_id and cid != int(customer_id):
                    continue
                bno = _clean_str(r.get("bill_no"))
                if kw and kw not in f"{bno} {r.get('customer_name')} {r.get('remark')}".lower():
                    continue
                vouchers.append(
                    {
                        "id": f"direct_{bno}_{r['id']}",
                        "bill_no": bno,
                        "source": "销售订单订金" if bno.startswith("XSDD") else "销售出库现收",
                        "customer_id": cid,
                        "customer_name": _clean_str(r.get("customer_name")),
                        "account_name": _clean_str(r.get("account_name")),
                        "linked_bills": bno,
                        "amount": _round2(r.get("amount")),
                        "bill_time": _serialize_row({"t": r.get("bill_time")})["t"],
                        "status": "1",
                        "audit_remark": "",
                        "remark": _clean_str(r.get("remark")),
                        "can_manage": False,
                    }
                )

    vouchers.sort(key=lambda x: str(x.get("bill_time") or ""), reverse=True)
    return {
        "pending": pending_bills,
        "by_customer": sorted(by_customer.values(), key=lambda x: x["remain_amount"], reverse=True),
        "records": vouchers,
        "summary": {
            "pending_count": len(pending_bills),
            "total_pending": round(sum(x["remain_amount"] for x in pending_bills), 2),
            "total_received": round(sum(x["amount"] for x in vouchers if x["status"] == "1"), 2),
        },
    }


def settle_receivables(tenant_id: int, user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """一键核销客户应收账款（写入 jsh_account_head type='收款' + jsh_account_item，并同步 jsh_depot_head.last_debt）。"""
    customer_id = int(payload.get("customer_id") or 0)
    account_id = int(payload.get("account_id") or 0)
    items = payload.get("items") or []
    remark = _clean_str(payload.get("remark"))[:500]
    status = "1" if str(payload.get("status", "1")) == "1" else "0"
    if not customer_id:
        raise ValueError("请选择收款客户")
    if not account_id:
        raise ValueError("请选择收款账户")
    if not items:
        raise ValueError("请至少勾选一笔待收款单据")

    now = _now_str()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            total_amt = 0.0
            parsed = []
            for it in items:
                bid = int(it.get("bill_id") or 0)
                amt = _round2(it.get("amount"))
                if not bid or amt <= 0:
                    continue
                cur.execute(
                    """
                    SELECT dh.id, dh.number, dh.organ_id,
                           ABS(IFNULL(dh.discount_last_money, dh.total_price)) + IFNULL(dh.other_money, 0) - IFNULL(dh.deposit, 0) - ABS(IFNULL(dh.change_amount, 0))
                           - IFNULL((
                               SELECT SUM(GREATEST(0, ABS(IFNULL(rt.discount_last_money, rt.total_price)) - ABS(IFNULL(rt.change_amount, 0))))
                               FROM jsh_depot_head rt
                               WHERE rt.tenant_id = dh.tenant_id AND rt.type = '入库' AND rt.sub_type = '销售退货'
                                 AND rt.link_number = dh.number AND rt.status IN ('1','2','3')
                                 AND IFNULL(rt.delete_flag,'0') != '1'
                           ), 0) AS orig_debt
                    FROM jsh_depot_head dh
                    WHERE dh.id = %s AND dh.tenant_id = %s AND dh.type = '出库' AND dh.sub_type = '销售'
                      AND dh.status IN ('1','2','3') AND IFNULL(dh.delete_flag,'0')!='1'
                    LIMIT 1
                    """,
                    (bid, tenant_id),
                )
                dh = cur.fetchone()
                if not dh:
                    raise ValueError(f"销售出库单ID={bid} 不存在或未审核")
                cur.execute(
                    """
                    SELECT COALESCE(SUM(ai.each_amount), 0) AS settled
                    FROM jsh_account_item ai
                    JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                    WHERE ai.bill_id = %s AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                    """,
                    (bid,),
                )
                already = _to_float((cur.fetchone() or {}).get("settled"))
                orig_debt = max(0.0, _to_float(dh.get("orig_debt")))
                remain = round(max(0.0, orig_debt - already), 2)
                if amt > remain + 0.01:
                    raise ValueError(f"单据「{dh['number']}」本次收款 ¥{amt:.2f} 超过剩余欠款 ¥{remain:.2f}")
                total_amt = round(total_amt + amt, 2)
                parsed.append((bid, orig_debt, already, amt))

            if not parsed or total_amt <= 0:
                raise ValueError("本次核销金额必须大于 0")

            bill_no = _next_jsh_bill_no(cur, "SK")
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, organ_id, creator, change_amount, discount_money, total_price,
                  account_id, bill_no, bill_time, remark, file_name, status, source,
                  tenant_id, delete_flag, is_valid
                ) VALUES ('收款', %s, %s, %s, 0, %s, NULL, %s, %s, %s, '', %s, '0', %s, '0', 0)
                """,
                (customer_id, user_id, total_amt, total_amt, bill_no, now, remark, status, tenant_id),
            )
            ah_id = int(cur.lastrowid)
            for bid, orig_debt, already, amt in parsed:
                cur.execute(
                    """
                    INSERT INTO jsh_account_item (
                      header_id, account_id, bill_id, need_debt, finish_debt, each_amount, remark,
                      tenant_id, delete_flag, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '0', 0)
                    """,
                    (ah_id, account_id, bid, orig_debt, already, amt, remark, tenant_id),
                )
                if status == "1":
                    new_last = round(max(0.0, orig_debt - already - amt), 2)
                    cur.execute("UPDATE jsh_depot_head SET last_debt = %s WHERE id = %s", (new_last, bid))
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": total_amt}


def get_payables_data(tenant_id: int, supplier_id: Optional[int] = None, q: str = "") -> Dict[str, Any]:
    """应付与供应商付款：Tab1 待付款（已审核采购入库单 + 已完工/加工中委外单），Tab2 供应商付款流水。"""
    kw = _clean_str(q).lower()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 1. Audited purchase-in bills with unpaid balance (deducting audited linked purchase returns)
            cur.execute(
                """
                SELECT dh.id, dh.number AS bill_no, dh.organ_id AS supplier_id,
                       IFNULL(s.supplier, '未指定供应商') AS supplier_name,
                       dh.link_number, dh.oper_time AS bill_time, dh.remark,
                       ABS(IFNULL(dh.discount_last_money, dh.total_price)) + IFNULL(dh.other_money, 0) - IFNULL(dh.deposit, 0)
                       - IFNULL((
                           SELECT SUM(GREATEST(0, ABS(IFNULL(rt.discount_last_money, rt.total_price)) - ABS(IFNULL(rt.change_amount, 0))))
                           FROM jsh_depot_head rt
                           WHERE rt.tenant_id = dh.tenant_id AND rt.type = '出库' AND rt.sub_type = '采购退货'
                             AND rt.link_number = dh.number AND rt.status IN ('1','2','3')
                             AND IFNULL(rt.delete_flag,'0') != '1'
                       ), 0) AS need_amount,
                       ABS(IFNULL(dh.change_amount, 0)) AS paid_on_bill,
                       IFNULL((
                           SELECT SUM(-ai.each_amount)
                           FROM jsh_account_item ai
                           JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                           WHERE ai.bill_id = dh.id AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                       ), 0) AS settled_amount,
                       (SELECT GROUP_CONCAT(DISTINCT CONCAT('[#', m.id, '] ', IFNULL(m.name,'')) SEPARATOR '、')
                        FROM jsh_depot_item di LEFT JOIN jsh_material m ON m.id = di.material_id
                        WHERE di.header_id = dh.id AND IFNULL(di.delete_flag,'0')!='1') AS materials_summary
                FROM jsh_depot_head dh
                LEFT JOIN jsh_supplier s ON s.id = dh.organ_id
                WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                  AND dh.status IN ('1','2','3') AND IFNULL(dh.delete_flag,'0') != '1'
                ORDER BY dh.id DESC
                LIMIT 500
                """,
                (tenant_id,),
            )
            pending_bills = []
            by_supplier: Dict[int, Dict[str, Any]] = {}
            for r in cur.fetchall() or []:
                need = _round2(r.get("need_amount"))
                paid = round(_to_float(r.get("paid_on_bill")) + _to_float(r.get("settled_amount")), 2)
                remain = round(max(0.0, need - paid), 2)
                if remain <= 0.005:
                    continue
                sid = int(r.get("supplier_id") or 0)
                sname = _clean_str(r.get("supplier_name"))
                if supplier_id and sid != int(supplier_id):
                    continue
                mats = _clean_str(r.get("materials_summary"))
                if kw and kw not in f"{r.get('bill_no')} {r.get('link_number')} {sname} {mats} {r.get('remark')}".lower():
                    continue
                pending_bills.append(
                    {
                        "kind": "PURCHASE_IN",
                        "bill_id": int(r["id"]),
                        "bill_no": _clean_str(r.get("bill_no")),
                        "bill_type": "采购入库应付",
                        "link_number": _clean_str(r.get("link_number")),
                        "supplier_id": sid,
                        "supplier_name": sname,
                        "materials_summary": mats[:120],
                        "bill_time": _serialize_row({"t": r.get("bill_time")})["t"],
                        "need_amount": need,
                        "paid_amount": paid,
                        "remain_amount": remain,
                        "remark": _clean_str(r.get("remark")),
                    }
                )
                if sid not in by_supplier:
                    by_supplier[sid] = {"supplier_id": sid, "supplier_name": sname, "bill_count": 0, "remain_amount": 0.0}
                by_supplier[sid]["bill_count"] += 1
                by_supplier[sid]["remain_amount"] = round(by_supplier[sid]["remain_amount"] + remain, 2)

            # 2. Outsource orders eligible for batch processing-fee settlement
            cur.execute(
                """
                SELECT wo.id, wo.wo_no, wo.vendor_id AS supplier_id,
                       COALESCE(NULLIF(wo.vendor_name,''), s.supplier, '贴片厂') AS supplier_name,
                       wo.bom_name, wo.plan_qty, wo.completed_qty, wo.status,
                       IFNULL(wo.total_process_fee, 0) AS payable_fee,
                       IFNULL(wo.paid_process_fee, 0) AS paid_fee,
                       wo.create_time
                FROM erp_outsource_order wo
                LEFT JOIN jsh_supplier s ON s.id = wo.vendor_id
                WHERE wo.tenant_id = %s AND wo.is_valid = 0 AND wo.status IN ('ISSUED', 'PARTIAL_DONE', 'PARTIAL_COMPLETED', 'COMPLETED')
                ORDER BY wo.id DESC
                LIMIT 100
                """,
                (tenant_id,),
            )
            outsource_orders = []
            for wo in cur.fetchall() or []:
                sid = int(wo.get("supplier_id") or 0)
                if supplier_id and sid != int(supplier_id):
                    continue
                payable_fee = _round2(wo.get("payable_fee"))
                paid_fee = _round2(wo.get("paid_fee"))
                remain_fee = round(max(0.0, payable_fee - paid_fee), 2)
                outsource_orders.append(
                    {
                        "id": int(wo["id"]),
                        "wo_no": _clean_str(wo.get("wo_no")),
                        "supplier_id": sid,
                        "supplier_name": _clean_str(wo.get("supplier_name")),
                        "bom_name": _clean_str(wo.get("bom_name")),
                        "plan_qty": int(round(_to_float(wo.get("plan_qty")))),
                        "completed_qty": int(round(_to_float(wo.get("completed_qty")))),
                        "status": _clean_str(wo.get("status")),
                        "payable_fee": payable_fee,
                        "paid_fee": paid_fee,
                        "remain_fee": remain_fee,
                        "create_time": _serialize_row({"t": wo.get("create_time")})["t"],
                    }
                )

            # 3. Payment vouchers (jsh_account_head type='付款')
            cur.execute(
                """
                SELECT ah.id, ah.bill_no, ah.organ_id AS supplier_id, IFNULL(s.supplier,'') AS supplier_name,
                       ah.total_price AS amount, ah.bill_time, ah.status, IFNULL(ah.audit_remark,'') AS audit_remark,
                       IFNULL(ah.remark,'') AS remark,
                       (SELECT GROUP_CONCAT(DISTINCT a.name SEPARATOR ',')
                        FROM jsh_account_item ai LEFT JOIN jsh_account a ON a.id = ai.account_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS account_name,
                       (SELECT GROUP_CONCAT(DISTINCT dh2.number SEPARATOR ',')
                        FROM jsh_account_item ai LEFT JOIN jsh_depot_head dh2 ON dh2.id = ai.bill_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS linked_bills
                FROM jsh_account_head ah
                LEFT JOIN jsh_supplier s ON s.id = ah.organ_id
                WHERE ah.tenant_id = %s AND ah.type = '付款' AND IFNULL(ah.delete_flag,'0') != '1'
                ORDER BY ah.id DESC
                LIMIT 200
                """,
                (tenant_id,),
            )
            records = []
            for r in cur.fetchall() or []:
                sid = int(r.get("supplier_id") or 0)
                if supplier_id and sid != int(supplier_id):
                    continue
                if kw and kw not in f"{r.get('bill_no')} {r.get('supplier_name')} {r.get('linked_bills')} {r.get('remark')}".lower():
                    continue
                records.append(
                    {
                        "id": int(r["id"]),
                        "bill_no": _clean_str(r.get("bill_no")),
                        "source": "供应商付款单",
                        "supplier_id": sid,
                        "supplier_name": _clean_str(r.get("supplier_name")),
                        "account_name": _clean_str(r.get("account_name")),
                        "linked_bills": _clean_str(r.get("linked_bills")),
                        "amount": _round2(abs(_to_float(r.get("amount")))),
                        "bill_time": _serialize_row({"t": r.get("bill_time")})["t"],
                        "status": _clean_str(r.get("status") or "0"),
                        "audit_remark": _clean_str(r.get("audit_remark")),
                        "remark": _clean_str(r.get("remark")),
                        "can_manage": True,
                    }
                )

    return {
        "pending": pending_bills,
        "by_supplier": sorted(by_supplier.values(), key=lambda x: x["remain_amount"], reverse=True),
        "outsource_orders": outsource_orders,
        "records": records,
        "summary": {
            "pending_count": len(pending_bills),
            "total_pending": round(sum(x["remain_amount"] for x in pending_bills), 2),
            "total_paid": round(sum(x["amount"] for x in records if x["status"] == "1"), 2),
        },
    }


def settle_payables(tenant_id: int, user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """一键合并付款核销采购入库应付单，或结算委外加工批次加工费（写入 jsh_account_head type='付款'）。"""
    supplier_id = int(payload.get("supplier_id") or 0)
    account_id = int(payload.get("account_id") or 0)
    items = payload.get("items") or []
    outsource_id = int(payload.get("outsource_id") or 0)
    outsource_fee = _round2(payload.get("outsource_fee"))
    remark = _clean_str(payload.get("remark"))[:500]
    status = "1" if str(payload.get("status", "1")) == "1" else "0"

    if not account_id:
        raise ValueError("请选择付款账户")
    if not items and not (outsource_id and outsource_fee > 0):
        raise ValueError("请勾选待付款采购入库单或填写委外加工费金额")

    now = _now_str()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if outsource_id and outsource_fee > 0:
                allow_overdraft = bool(payload.get("allow_overdraft", False))
                cur.execute(
                    """
                    SELECT id, wo_no, vendor_id, vendor_name,
                           IFNULL(total_process_fee, 0) AS payable_fee,
                           IFNULL(paid_process_fee, 0) AS paid_fee
                    FROM erp_outsource_order
                    WHERE id = %s AND tenant_id = %s AND is_valid = 0
                    LIMIT 1 FOR UPDATE
                    """,
                    (outsource_id, tenant_id),
                )
                wo = cur.fetchone()
                if not wo:
                    raise ValueError("委外加工单不存在")
                sid = supplier_id or int(wo.get("vendor_id") or 0)
                if not sid:
                    raise ValueError("委外加工单未绑定供应商/贴片厂")
                payable_fee = _round2(wo.get("payable_fee"))
                if payable_fee <= 0:
                    raise ValueError(f"委外单「{wo['wo_no']}」尚未产生应付加工费，请先完工入库并填写批次加工费")
                # 汇总已审核及待审核的该委外单付款凭证（同时自动扣减对应的红字冲销单），防超付及重复草稿付款
                cur.execute(
                    """
                    SELECT ah.id, ah.bill_no, ah.change_amount, ah.remark
                    FROM jsh_account_head ah
                    WHERE ah.tenant_id = %s AND ah.type = '付款' AND IFNULL(ah.delete_flag,'0') != '1'
                      AND ah.status != '4' AND ah.remark LIKE %s
                    """,
                    (tenant_id, f"%[委外加工费 {wo['wo_no']}]%"),
                )
                wo_vouchers = cur.fetchall() or []
                settled_vouchers = 0.0
                for v in wo_vouchers:
                    v_no = _clean_str(v.get("bill_no"))
                    v_rmk = _clean_str(v.get("remark"))
                    if v_no.startswith("HC"):
                        settled_vouchers += -_to_float(v.get("change_amount"))
                    else:
                        # 若原单已有未带委外标签的历史红冲单，也自动扣除，避免死锁
                        cur.execute(
                            """
                            SELECT 1 FROM jsh_account_head
                            WHERE tenant_id = %s AND IFNULL(delete_flag,'0') != '1' AND status = '1'
                              AND remark LIKE %s AND remark NOT LIKE %s
                            LIMIT 1
                            """,
                            (tenant_id, f"%[红冲 {v_no}]%", f"%[委外加工费 {wo['wo_no']}]%"),
                        )
                        if cur.fetchone():
                            continue
                        settled_vouchers += -_to_float(v.get("change_amount"))
                settled_vouchers = _round2(max(0.0, settled_vouchers))
                already_paid = max(_round2(wo.get("paid_fee")), settled_vouchers)
                remain_fee = round(max(0.0, payable_fee - already_paid), 2)
                if outsource_fee > remain_fee + 0.01:
                    raise ValueError(
                        f"委外单「{wo['wo_no']}」本次付款 ¥{outsource_fee:.2f} 超过剩余应付加工费 ¥{remain_fee:.2f}"
                    )
                if status == "1":
                    _check_account_sufficient_balance(cur, tenant_id, account_id, outsource_fee, allow_overdraft=allow_overdraft)
                bill_no = _next_jsh_bill_no(cur, "FK")
                full_remark = f"[委外加工费 {wo['wo_no']}]" + (f" {remark}" if remark else "")
                cur.execute(
                    """
                    INSERT INTO jsh_account_head (
                      type, organ_id, creator, change_amount, discount_money, total_price,
                      account_id, bill_no, bill_time, remark, file_name, status, source,
                      tenant_id, delete_flag, is_valid
                    ) VALUES ('付款', %s, %s, %s, 0, %s, NULL, %s, %s, %s, '', %s, '0', %s, '0', 0)
                    """,
                    (sid, user_id, -outsource_fee, -outsource_fee, bill_no, now, full_remark, status, tenant_id),
                )
                ah_id = int(cur.lastrowid)
                cur.execute(
                    """
                    INSERT INTO jsh_account_item (
                      header_id, account_id, each_amount, remark, tenant_id, delete_flag, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, '0', 0)
                    """,
                    (ah_id, account_id, -outsource_fee, full_remark, tenant_id),
                )
                if status == "1":
                    cur.execute(
                        "UPDATE erp_outsource_order SET paid_process_fee = IFNULL(paid_process_fee, 0) + %s WHERE id = %s",
                        (outsource_fee, outsource_id),
                    )
                conn.commit()
                return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": outsource_fee}

            if not supplier_id:
                raise ValueError("请选择付款供应商")
            allow_overdraft = bool(payload.get("allow_overdraft", False))
            total_amt = 0.0
            parsed = []
            for it in items:
                bid = int(it.get("bill_id") or 0)
                amt = _round2(it.get("amount"))
                if not bid or amt <= 0:
                    continue
                cur.execute(
                    """
                    SELECT dh.id, dh.number, dh.organ_id,
                           ABS(IFNULL(dh.discount_last_money, dh.total_price)) + IFNULL(dh.other_money, 0) - IFNULL(dh.deposit, 0) - ABS(IFNULL(dh.change_amount, 0))
                           - IFNULL((
                               SELECT SUM(GREATEST(0, ABS(IFNULL(rt.discount_last_money, rt.total_price)) - ABS(IFNULL(rt.change_amount, 0))))
                               FROM jsh_depot_head rt
                               WHERE rt.tenant_id = dh.tenant_id AND rt.type = '出库' AND rt.sub_type = '采购退货'
                                 AND rt.link_number = dh.number AND rt.status IN ('1','2','3')
                                 AND IFNULL(rt.delete_flag,'0') != '1'
                           ), 0) AS orig_debt
                    FROM jsh_depot_head dh
                    WHERE dh.id = %s AND dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                      AND dh.status IN ('1','2','3') AND IFNULL(dh.delete_flag,'0')!='1'
                    LIMIT 1
                    """,
                    (bid, tenant_id),
                )
                dh = cur.fetchone()
                if not dh:
                    raise ValueError(f"采购入库单ID={bid} 不存在或未审核")
                cur.execute(
                    """
                    SELECT COALESCE(SUM(-ai.each_amount), 0) AS settled
                    FROM jsh_account_item ai
                    JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                    WHERE ai.bill_id = %s AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                    """,
                    (bid,),
                )
                already = _to_float((cur.fetchone() or {}).get("settled"))
                orig_debt = max(0.0, _to_float(dh.get("orig_debt")))
                remain = round(max(0.0, orig_debt - already), 2)
                if amt > remain + 0.01:
                    raise ValueError(f"单据「{dh['number']}」本次付款 ¥{amt:.2f} 超过剩余应付 ¥{remain:.2f}")
                total_amt = round(total_amt + amt, 2)
                parsed.append((bid, orig_debt, already, amt))

            if not parsed or total_amt <= 0:
                raise ValueError("本次付款金额必须大于 0")
            if status == "1":
                _check_account_sufficient_balance(cur, tenant_id, account_id, total_amt, allow_overdraft=allow_overdraft)

            bill_no = _next_jsh_bill_no(cur, "FK")
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, organ_id, creator, change_amount, discount_money, total_price,
                  account_id, bill_no, bill_time, remark, file_name, status, source,
                  tenant_id, delete_flag, is_valid
                ) VALUES ('付款', %s, %s, %s, 0, %s, NULL, %s, %s, %s, '', %s, '0', %s, '0', 0)
                """,
                (supplier_id, user_id, -total_amt, -total_amt, bill_no, now, remark, status, tenant_id),
            )
            ah_id = int(cur.lastrowid)
            for bid, orig_debt, already, amt in parsed:
                cur.execute(
                    """
                    INSERT INTO jsh_account_item (
                      header_id, account_id, bill_id, need_debt, finish_debt, each_amount, remark,
                      tenant_id, delete_flag, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '0', 0)
                    """,
                    (ah_id, account_id, bid, orig_debt, already, -amt, remark, tenant_id),
                )
                if status == "1":
                    new_last = round(max(0.0, orig_debt - already - amt), 2)
                    cur.execute("UPDATE jsh_depot_head SET last_debt = %s WHERE id = %s", (new_last, bid))
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": total_amt}


def list_expenses_and_income(tenant_id: int, biz_type: str = "", q: str = "") -> Dict[str, Any]:
    """费用支出与其它收入统一列表。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            _ensure_default_in_out_items(cur, tenant_id)
            conn.commit()
            clauses = ["ah.tenant_id = %s", "ah.type IN ('支出', '收入')", "IFNULL(ah.delete_flag,'0') != '1'"]
            params: List[Any] = [tenant_id]
            if biz_type in ("支出", "收入"):
                clauses.append("ah.type = %s")
                params.append(biz_type)
            kw = _clean_str(q)
            if kw:
                like = f"%{kw}%"
                clauses.append("(ah.bill_no LIKE %s OR IFNULL(ah.remark,'') LIKE %s OR IFNULL(a.name,'') LIKE %s)")
                params.extend([like, like, like])
            cur.execute(
                f"""
                SELECT ah.id, ah.bill_no, ah.type, ah.change_amount, ah.total_price,
                       ah.account_id, IFNULL(a.name,'') AS account_name,
                       ah.bill_time, ah.status, IFNULL(ah.audit_remark,'') AS audit_remark,
                       IFNULL(ah.remark,'') AS remark,
                       (SELECT GROUP_CONCAT(DISTINCT ioi.name SEPARATOR '、')
                        FROM jsh_account_item ai LEFT JOIN jsh_in_out_item ioi ON ioi.id = ai.in_out_item_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS category_name
                FROM jsh_account_head ah
                LEFT JOIN jsh_account a ON a.id = ah.account_id
                WHERE {' AND '.join(clauses)}
                ORDER BY ah.id DESC
                LIMIT 300
                """,
                params,
            )
            items = []
            tot_exp = 0.0
            tot_inc = 0.0
            for r in cur.fetchall() or []:
                amt = _round2(abs(_to_float(r.get("total_price") or r.get("change_amount"))))
                st = _clean_str(r.get("status") or "0")
                if st == "1":
                    if r.get("type") == "支出":
                        tot_exp = round(tot_exp + amt, 2)
                    else:
                        tot_inc = round(tot_inc + amt, 2)
                items.append(
                    {
                        "id": int(r["id"]),
                        "bill_no": _clean_str(r.get("bill_no")),
                        "type": _clean_str(r.get("type")),
                        "category_name": _clean_str(r.get("category_name")),
                        "account_id": int(r["account_id"]) if r.get("account_id") else None,
                        "account_name": _clean_str(r.get("account_name")),
                        "amount": amt,
                        "bill_time": _serialize_row({"t": r.get("bill_time")})["t"],
                        "status": st,
                        "audit_remark": _clean_str(r.get("audit_remark")),
                        "remark": _clean_str(r.get("remark")),
                    }
                )
    return {
        "items": items,
        "summary": {
            "total_expense": tot_exp,
            "total_income": tot_inc,
            "net": round(tot_inc - tot_exp, 2),
        },
    }


def create_expense_or_income(tenant_id: int, user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    biz_type = _clean_str(payload.get("type") or "支出")
    if biz_type not in ("支出", "收入"):
        raise ValueError("类型仅支持「支出」或「收入」")
    account_id = int(payload.get("account_id") or 0)
    in_out_item_id = int(payload.get("in_out_item_id") or 0)
    amount = _round2(payload.get("amount"))
    remark = _clean_str(payload.get("remark"))[:500]
    status = "1" if str(payload.get("status", "0")) == "1" else "0"
    if not account_id:
        raise ValueError("请选择结算账户")
    if not in_out_item_id:
        raise ValueError("请选择收支科目")
    if amount <= 0:
        raise ValueError("金额必须大于 0")

    signed = -amount if biz_type == "支出" else amount
    prefix = "ZC" if biz_type == "支出" else "SR"
    allow_overdraft = bool(payload.get("allow_overdraft", False))
    now = _now_str()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if biz_type == "支出" and status == "1":
                _check_account_sufficient_balance(cur, tenant_id, account_id, amount, allow_overdraft=allow_overdraft)
            bill_no = _next_jsh_bill_no(cur, prefix)
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, creator, change_amount, discount_money, total_price,
                  account_id, bill_no, bill_time, remark, file_name, status, source,
                  tenant_id, delete_flag, is_valid
                ) VALUES (%s, %s, %s, 0, %s, %s, %s, %s, %s, '', %s, '0', %s, '0', 0)
                """,
                (biz_type, user_id, signed, amount, account_id, bill_no, now, remark, status, tenant_id),
            )
            ah_id = int(cur.lastrowid)
            cur.execute(
                """
                INSERT INTO jsh_account_item (
                  header_id, in_out_item_id, each_amount, remark, tenant_id, delete_flag, is_valid
                ) VALUES (%s, %s, %s, %s, %s, '0', 0)
                """,
                (ah_id, in_out_item_id, amount, remark, tenant_id),
            )
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": amount}


def audit_finance_voucher(tenant_id: int, ah_id: int, status: str, audit_remark: str = "", allow_overdraft: bool = False) -> Dict[str, Any]:
    st = _clean_str(status)
    if st not in ("1", "4"):
        raise ValueError("审核状态仅支持 1(通过) 或 4(不通过)")
    ar = _clean_str(audit_remark)[:500]
    if st == "4" and not ar:
        raise ValueError("审核不通过时必须填写不通过原因")
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, type, account_id, change_amount, remark FROM jsh_account_head WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (int(ah_id), tenant_id),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("财务单据不存在")
            if row.get("status") not in ("0", "4"):
                raise ValueError("仅未审核或审核不通过的单据允许重新审核")
            if st == "1":
                if row.get("type") == "支出" and row.get("account_id"):
                    _check_account_sufficient_balance(
                        cur, tenant_id, int(row["account_id"]), abs(_to_float(row.get("change_amount"))), allow_overdraft=allow_overdraft
                    )
                elif row.get("type") == "付款":
                    cur.execute(
                        "SELECT account_id, SUM(ABS(each_amount)) AS amt FROM jsh_account_item WHERE header_id = %s AND account_id IS NOT NULL AND IFNULL(delete_flag,'0')!='1' GROUP BY account_id",
                        (int(ah_id),),
                    )
                    for it_a in cur.fetchall() or []:
                        _check_account_sufficient_balance(
                            cur, tenant_id, int(it_a["account_id"]), _to_float(it_a.get("amt")), allow_overdraft=allow_overdraft
                        )
            cur.execute(
                "UPDATE jsh_account_head SET status = %s, audit_remark = %s WHERE id = %s AND tenant_id = %s",
                (st, ar if st == "4" else "", int(ah_id), tenant_id),
            )
            if st == "1" and row.get("type") in ("收款", "付款"):
                # 若为委外加工费付款草稿审核通过，同步累加 paid_process_fee
                rmk = _clean_str(row.get("remark"))
                if row.get("type") == "付款" and rmk.startswith("[委外加工费 "):
                    end_idx = rmk.find("]")
                    if end_idx > 7:
                        wo_no = rmk[7:end_idx].strip()
                        pay_amt = abs(_to_float(row.get("change_amount")))
                        cur.execute(
                            "UPDATE erp_outsource_order SET paid_process_fee = IFNULL(paid_process_fee, 0) + %s WHERE tenant_id = %s AND wo_no = %s AND is_valid = 0",
                            (pay_amt, tenant_id, wo_no),
                        )
                cur.execute(
                    "SELECT bill_id FROM jsh_account_item WHERE header_id = %s AND bill_id IS NOT NULL AND IFNULL(delete_flag,'0')!='1'",
                    (int(ah_id),),
                )
                for it in cur.fetchall() or []:
                    bid = int(it["bill_id"])
                    cur.execute(
                        """
                        SELECT ABS(IFNULL(discount_last_money, total_price)) + IFNULL(other_money, 0) - IFNULL(deposit, 0) - ABS(IFNULL(change_amount, 0)) AS orig_debt
                        FROM jsh_depot_head WHERE id = %s LIMIT 1
                        """,
                        (bid,),
                    )
                    dh = cur.fetchone()
                    if dh:
                        cur.execute(
                            """
                            SELECT COALESCE(SUM(ABS(ai.each_amount)), 0) AS settled
                            FROM jsh_account_item ai
                            JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                            WHERE ai.bill_id = %s AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status = '1'
                            """,
                            (bid,),
                        )
                        settled = _to_float((cur.fetchone() or {}).get("settled"))
                        new_last = round(max(0.0, _to_float(dh.get("orig_debt")) - settled), 2)
                        cur.execute("UPDATE jsh_depot_head SET last_debt = %s WHERE id = %s", (new_last, bid))
            conn.commit()
    return {"success": True, "id": int(ah_id), "status": st}


def invalidate_finance_voucher(tenant_id: int, ah_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status FROM jsh_account_head WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (int(ah_id), tenant_id),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("财务单据不存在")
            if row.get("status") != "0":
                raise ValueError("仅未审核的财务单据允许失效")
            cur.execute(
                "UPDATE jsh_account_head SET delete_flag = '1', is_valid = 1 WHERE id = %s AND tenant_id = %s",
                (int(ah_id), tenant_id),
            )
            cur.execute(
                "UPDATE jsh_account_item SET delete_flag = '1', is_valid = 1 WHERE header_id = %s AND tenant_id = %s",
                (int(ah_id), tenant_id),
            )
            conn.commit()
    return {"success": True, "id": int(ah_id), "is_valid": 1}


def reverse_finance_voucher(tenant_id: int, user_id: int, ah_id: int, reason: str) -> Dict[str, Any]:
    """已审核财务单据红字冲销：不删除原单，自动生成反向红字凭证冲回资金账户余额与应收/应付/委外加工费。"""
    rsn = _clean_str(reason)[:300]
    if not rsn:
        raise ValueError("红字冲销必须填写冲销原因")
    now = _now_str()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM jsh_account_head WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1 FOR UPDATE",
                (int(ah_id), tenant_id),
            )
            orig = cur.fetchone()
            if not orig:
                raise ValueError("原财务单据不存在")
            if _clean_str(orig.get("status")) != "1":
                raise ValueError("仅已审核生效的财务单据支持红字冲销（未审核单据请直接作废）")
            orig_no = _clean_str(orig.get("bill_no"))
            if orig_no.startswith("HC"):
                raise ValueError("红字冲销单本身不允许再次红冲")
            tag = f"[红冲 {orig_no}]"
            cur.execute(
                "SELECT id FROM jsh_account_head WHERE tenant_id = %s AND remark LIKE %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (tenant_id, f"{tag}%"),
            )
            if cur.fetchone():
                raise ValueError(f"财务单据「{orig_no}」已红字冲销，禁止重复冲销")

            cur.execute(
                "SELECT * FROM jsh_account_item WHERE header_id = %s AND IFNULL(delete_flag,'0')!='1'",
                (int(ah_id),),
            )
            orig_items = cur.fetchall() or []

            rev_no = _next_jsh_bill_no(cur, "HC")
            rev_change = -_round2(orig.get("change_amount"))
            rev_total = -_round2(orig.get("total_price"))
            orig_rmk = _clean_str(orig.get("remark"))
            wo_prefix = ""
            if orig.get("type") == "付款" and "[委外加工费 " in orig_rmk:
                st_idx = orig_rmk.find("[委外加工费 ")
                ed_idx = orig_rmk.find("]", st_idx)
                if ed_idx > st_idx:
                    wo_prefix = orig_rmk[st_idx : ed_idx + 1] + " "
            rev_remark = f"{wo_prefix}{tag} 原因：{rsn}"[:500]
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, organ_id, creator, change_amount, discount_money, total_price,
                  account_id, bill_no, bill_time, remark, file_name, status, source,
                  tenant_id, delete_flag, is_valid
                ) VALUES (%s, %s, %s, %s, 0, %s, %s, %s, %s, %s, '', '1', '0', %s, '0', 0)
                """,
                (
                    orig.get("type"), orig.get("organ_id"), user_id, rev_change, rev_total,
                    orig.get("account_id"), rev_no, now, rev_remark, tenant_id,
                ),
            )
            rev_id = int(cur.lastrowid)
            for it in orig_items:
                rev_each = -_round2(it.get("each_amount"))
                cur.execute(
                    """
                    INSERT INTO jsh_account_item (
                      header_id, account_id, in_out_item_id, bill_id, need_debt, finish_debt,
                      each_amount, remark, tenant_id, delete_flag, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, '0', 0)
                    """,
                    (
                        rev_id, it.get("account_id"), it.get("in_out_item_id"), it.get("bill_id"),
                        it.get("need_debt"), it.get("finish_debt"), rev_each, rev_remark, tenant_id,
                    ),
                )
            # 若原单是委外加工费付款，同步冲回 paid_process_fee
            orig_rmk = _clean_str(orig.get("remark"))
            if orig.get("type") == "付款" and orig_rmk.startswith("[委外加工费 "):
                end_idx = orig_rmk.find("]")
                if end_idx > 7:
                    wo_no = orig_rmk[7:end_idx].strip()
                    pay_amt = abs(_to_float(orig.get("change_amount")))
                    cur.execute(
                        "UPDATE erp_outsource_order SET paid_process_fee = GREATEST(0, IFNULL(paid_process_fee, 0) - %s) WHERE tenant_id = %s AND wo_no = %s AND is_valid = 0",
                        (pay_amt, tenant_id, wo_no),
                    )
            conn.commit()
    return {"success": True, "id": rev_id, "bill_no": rev_no, "reversed_bill_no": orig_no, "amount": abs(rev_change)}


def list_in_out_items(tenant_id: int, biz_type: str = "") -> List[Dict[str, Any]]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            _ensure_default_in_out_items(cur, tenant_id)
            conn.commit()
            clauses = ["tenant_id = %s", "IFNULL(delete_flag,'0') != '1'"]
            params: List[Any] = [tenant_id]
            if biz_type in ("支出", "收入"):
                clauses.append("type = %s")
                params.append(biz_type)
            cur.execute(
                f"SELECT id, name, type, remark, enabled FROM jsh_in_out_item WHERE {' AND '.join(clauses)} ORDER BY type ASC, id ASC",
                params,
            )
            return [
                {
                    "id": int(r["id"]),
                    "name": _clean_str(r.get("name")),
                    "type": _clean_str(r.get("type")),
                    "remark": _clean_str(r.get("remark")),
                    "enabled": bool(r.get("enabled") in (True, 1, b"\x01")),
                }
                for r in (cur.fetchall() or [])
            ]


def create_in_out_item(tenant_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    name = _clean_str(payload.get("name"))[:50]
    typ = _clean_str(payload.get("type") or "支出")
    remark = _clean_str(payload.get("remark"))[:100]
    if not name:
        raise ValueError("科目名称不能为空")
    if typ not in ("支出", "收入"):
        raise ValueError("科目类型仅支持「支出」或「收入」")
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM jsh_in_out_item WHERE tenant_id = %s AND name = %s AND type = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (tenant_id, name, typ),
            )
            if cur.fetchone():
                raise ValueError(f"科目「{name}」({typ})已存在")
            cur.execute(
                """
                INSERT INTO jsh_in_out_item (name, type, remark, enabled, sort, tenant_id, delete_flag, is_valid)
                VALUES (%s, %s, %s, b'1', '10', %s, '0', 0)
                """,
                (name, typ, remark, tenant_id),
            )
            item_id = int(cur.lastrowid)
            conn.commit()
    return {"success": True, "id": item_id, "name": name, "type": typ}


def delete_in_out_item(tenant_id: int, item_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM jsh_account_item WHERE tenant_id = %s AND in_out_item_id = %s AND IFNULL(delete_flag,'0')!='1'",
                (tenant_id, int(item_id)),
            )
            if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                raise ValueError("该收支科目已有记账记录，不允许删除")
            cur.execute(
                "UPDATE jsh_in_out_item SET delete_flag = '1', is_valid = 1 WHERE id = %s AND tenant_id = %s",
                (int(item_id), tenant_id),
            )
            conn.commit()
    return {"success": True, "id": int(item_id)}
