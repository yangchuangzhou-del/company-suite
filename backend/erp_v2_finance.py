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
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

QUANT_6 = Decimal("0.000001")
ZERO_D = Decimal("0")
EPS_6 = Decimal("0.000001")


def _to_dec(val: Any) -> Decimal:
    if val is None or val == "":
        return ZERO_D
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except Exception:
        return ZERO_D


def _d6(val: Any) -> Decimal:
    return _to_dec(val).quantize(QUANT_6, rounding=ROUND_HALF_UP)


def _round2(val: Any) -> float:
    """全链路统一保留 6 位定点小数（与数据库 DECIMAL(24,6) 完全一致，杜绝元器件小额吞没）。"""
    return float(_d6(val))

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
    ("外部资金转入", "收入"),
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
            SELECT COUNT(*) AS cnt,
                   COALESCE(SUM(change_amount), 0) AS tot,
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
            SELECT COUNT(*) AS cnt,
                   COALESCE(SUM(deposit), 0) AS tot,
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
            SELECT COUNT(*) AS cnt,
                   COALESCE(SUM(change_amount), 0) AS tot,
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
            SELECT COUNT(*) AS cnt,
                   COALESCE(SUM(ai.each_amount), 0) AS tot,
                   COALESCE(SUM(CASE WHEN ah.bill_time >= %s AND ai.each_amount > 0 THEN ai.each_amount ELSE 0 END), 0) AS m_in,
                   COALESCE(SUM(CASE WHEN ah.bill_time >= %s AND ai.each_amount < 0 THEN ABS(ai.each_amount) ELSE 0 END), 0) AS m_out
            FROM jsh_account_head ah
            JOIN jsh_account_item ai ON ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0') != '1'
            WHERE ah.tenant_id = %s AND ai.account_id = %s AND ah.status = '1' AND IFNULL(ah.delete_flag,'0') != '1'
            """,
            (month_start, month_start, tenant_id, aid),
        )
        r_ai = cur.fetchone() or {}

        tx_cnt = int(r_dh.get("cnt") or 0) + int(r_so.get("cnt") or 0) + int(r_ah.get("cnt") or 0) + int(r_ai.get("cnt") or 0)

        bal = float(_d6(
            _to_dec(init_amt)
            + _to_dec(r_dh.get("tot"))
            + _to_dec(r_so.get("tot"))
            + _to_dec(r_ah.get("tot"))
            + _to_dec(r_ai.get("tot"))
        ))
        m_in = float(_d6(
            _to_dec(r_dh.get("m_in"))
            + _to_dec(r_so.get("m_in"))
            + _to_dec(r_ah.get("m_in"))
            + _to_dec(r_ai.get("m_in"))
        ))
        m_out = float(_d6(
            _to_dec(r_dh.get("m_out"))
            + _to_dec(r_ah.get("m_out"))
            + _to_dec(r_ai.get("m_out"))
        ))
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
                "has_transactions": bool(tx_cnt > 0),
            }
        )
    return result


def _account_has_transactions(cur, tenant_id: int, account_id: int) -> bool:
    aid = int(account_id)
    cur.execute(
        """
        SELECT 1 FROM jsh_depot_head
        WHERE tenant_id = %s AND account_id = %s AND IFNULL(pay_type,'') != '预付款'
          AND status IN ('1','2','3') AND IFNULL(delete_flag,'0') != '1'
        LIMIT 1
        """,
        (tenant_id, aid),
    )
    if cur.fetchone():
        return True
    cur.execute(
        """
        SELECT 1 FROM erp_sale_order
        WHERE tenant_id = %s AND account_id = %s AND audit_status = 1 AND is_valid = 0 AND IFNULL(deposit, 0) > 0
        LIMIT 1
        """,
        (tenant_id, aid),
    )
    if cur.fetchone():
        return True
    cur.execute(
        """
        SELECT 1 FROM jsh_account_head
        WHERE tenant_id = %s AND account_id = %s AND status = '1' AND IFNULL(delete_flag,'0') != '1'
        LIMIT 1
        """,
        (tenant_id, aid),
    )
    if cur.fetchone():
        return True
    cur.execute(
        """
        SELECT 1 FROM jsh_account_head ah
        JOIN jsh_account_item ai ON ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0') != '1'
        WHERE ah.tenant_id = %s AND ai.account_id = %s AND ah.status = '1' AND IFNULL(ah.delete_flag,'0') != '1'
        LIMIT 1
        """,
        (tenant_id, aid),
    )
    return bool(cur.fetchone())


def save_finance_account(
    tenant_id: int,
    username: str,
    payload: Dict[str, Any],
    account_id: Optional[int] = None,
) -> Dict[str, Any]:
    """新增或编辑资金账户：已产生任意资金流水后，严格锁定 initial_amount 禁止修改。"""
    name = _clean_str(payload.get("name"))[:50]
    if not name:
        raise ValueError("请输入账户名称")
    serial_no = _clean_str(payload.get("serialNo") if "serialNo" in payload else payload.get("serial_no"))[:50]
    remark = _clean_str(payload.get("remark"))[:100]
    raw_init = payload.get("initialAmount") if "initialAmount" in payload else payload.get("initial_amount", 0)
    init_amt = float(_d6(_to_dec(raw_init)))

    with _erp_db() as conn:
        with conn.cursor() as cur:
            if account_id:
                aid = int(account_id)
                cur.execute(
                    "SELECT id, initial_amount FROM jsh_account WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1 FOR UPDATE",
                    (aid, tenant_id),
                )
                ex = cur.fetchone()
                if not ex:
                    raise ValueError("资金账户不存在")
                cur.execute(
                    "SELECT id FROM jsh_account WHERE tenant_id=%s AND name=%s AND id!=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (tenant_id, name, aid),
                )
                if cur.fetchone():
                    raise ValueError(f"账户名称「{name}」已存在")
                old_init = float(_d6(_to_dec(ex.get("initial_amount"))))
                locked = _account_has_transactions(cur, tenant_id, aid)
                if locked and abs(init_amt - old_init) > 1e-6:
                    raise ValueError("该账户已产生资金流水，期初金额已永久锁定不可修改；如需调账请通过「费用与其它收支」录单")
                if locked:
                    cur.execute(
                        "UPDATE jsh_account SET name=%s, serial_no=%s, remark=%s, update_user=%s WHERE id=%s AND tenant_id=%s",
                        (name, serial_no, remark, username[:64], aid, tenant_id),
                    )
                else:
                    cur.execute(
                        "UPDATE jsh_account SET name=%s, serial_no=%s, initial_amount=%s, current_amount=%s, remark=%s, update_user=%s WHERE id=%s AND tenant_id=%s",
                        (name, serial_no, init_amt, init_amt, remark, username[:64], aid, tenant_id),
                    )
                conn.commit()
                return {"success": True, "id": aid, "has_transactions": locked}
            else:
                cur.execute(
                    "SELECT id FROM jsh_account WHERE tenant_id=%s AND name=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (tenant_id, name),
                )
                if cur.fetchone():
                    raise ValueError(f"账户名称「{name}」已存在")
                cur.execute(
                    """
                    INSERT INTO jsh_account (
                      name, serial_no, initial_amount, current_amount, remark,
                      enabled, is_default, tenant_id, delete_flag, is_valid, create_user, update_user
                    ) VALUES (%s, %s, %s, %s, %s, 1, 0, %s, '0', 0, %s, %s)
                    """,
                    (name, serial_no, init_amt, init_amt, remark, tenant_id, username[:64], username[:64]),
                )
                aid = int(cur.lastrowid)
                conn.commit()
                return {"success": True, "id": aid, "has_transactions": False}


def get_finance_overview(tenant_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            _ensure_default_in_out_items(cur, tenant_id)
            conn.commit()
            accounts = _compute_account_balances(cur, tenant_id)

    rec = get_receivables_data(tenant_id)
    pay = get_payables_data(tenant_id)
    total_balance = float(_d6(sum((_to_dec(a["current_balance"]) for a in accounts if a["enabled"]), ZERO_D)))
    month_in = float(_d6(sum((_to_dec(a["month_in"]) for a in accounts if a["enabled"]), ZERO_D)))
    month_out = float(_d6(sum((_to_dec(a["month_out"]) for a in accounts if a["enabled"]), ZERO_D)))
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
    total_in_d = _d6(sum((_to_dec(r["amount"]) for r in filtered if _to_dec(r["amount"]) > ZERO_D), ZERO_D))
    total_out_d = _d6(sum((abs(_to_dec(r["amount"])) for r in filtered if _to_dec(r["amount"]) < ZERO_D), ZERO_D))
    return {
        "items": filtered[: max(1, min(int(limit or 300), 1000))],
        "summary": {
            "count": len(filtered),
            "total_in": float(total_in_d),
            "total_out": float(total_out_d),
            "net": float(_d6(total_in_d - total_out_d)),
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
    cur_bal_d = _d6(acc.get("current_balance"))
    out_d = _d6(outflow_amount)
    if cur_bal_d + EPS_6 < out_d:
        raise ValueError(
            f"账户「{acc['name']}」余额不足：当前余额 ¥{cur_bal_d}，本次支出 ¥{out_d}，禁止透支"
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
                orig_need_d = _d6(r.get("orig_need_amount"))
                ret_amt_d = _d6(r.get("returned_amount"))
                need_d = max(ZERO_D, _d6(orig_need_d - ret_amt_d))
                paid_d = _d6(_to_dec(r.get("paid_on_bill")) + _to_dec(r.get("settled_amount")))
                remain_d = max(ZERO_D, _d6(need_d - paid_d))
                if remain_d <= ZERO_D:
                    continue
                need = float(need_d)
                paid = float(paid_d)
                remain = float(remain_d)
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
                by_customer[cid]["remain_amount"] = float(_d6(_to_dec(by_customer[cid]["remain_amount"]) + _to_dec(remain)))

            # 2. Settlement vouchers (jsh_account_head type='收款') + direct receipts
            cur.execute(
                """
                SELECT ah.id, ah.bill_no, ah.organ_id AS customer_id, IFNULL(s.supplier,'') AS customer_name,
                       ah.total_price AS amount, ah.bill_time, ah.status, IFNULL(ah.audit_remark,'') AS audit_remark,
                       IFNULL(ah.remark,'') AS remark,
                       (SELECT GROUP_CONCAT(DISTINCT a.name SEPARATOR ',')
                        FROM jsh_account_item ai LEFT JOIN jsh_account a ON a.id = ai.account_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS account_name,
                       (SELECT GROUP_CONCAT(DISTINCT COALESCE(dh2.number, po2.po_no) SEPARATOR ',')
                        FROM jsh_account_item ai
                        LEFT JOIN jsh_depot_head dh2 ON dh2.id = ai.bill_id
                        LEFT JOIN erp_purchase_order po2 ON po2.id = ai.po_id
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
            "total_pending": float(_d6(sum((_to_dec(x["remain_amount"]) for x in pending_bills), ZERO_D))),
            "total_received": float(_d6(sum((_to_dec(x["amount"]) for x in vouchers if x["status"] == "1"), ZERO_D))),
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
                already_d = _d6((cur.fetchone() or {}).get("settled"))
                orig_debt_d = max(ZERO_D, _d6(dh.get("orig_debt")))
                remain_d = max(ZERO_D, _d6(orig_debt_d - already_d))
                amt_d = _d6(amt)
                if amt_d > remain_d + EPS_6:
                    raise ValueError(f"单据「{dh['number']}」本次收款 ¥{amt_d} 超过剩余欠款 ¥{remain_d}")
                total_amt = float(_d6(_to_dec(total_amt) + amt_d))
                parsed.append((bid, float(orig_debt_d), float(already_d), float(amt_d)))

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
                    new_last = float(max(ZERO_D, _d6(_to_dec(orig_debt) - _to_dec(already) - _to_dec(amt))))
                    cur.execute("UPDATE jsh_depot_head SET last_debt = %s WHERE id = %s", (new_last, bid))
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": total_amt}


def _compute_po_prepaid_allocations(cur, tenant_id: int, po_nos: List[str]) -> Dict[int, Decimal]:
    """按 FIFO 顺序将采购订单已付金额分摊到其下游已审核采购入库单（返回 {depot_head_id: po_prepaid_share}）。"""
    clean_nos = sorted({ _clean_str(x) for x in po_nos if _clean_str(x) })
    if not clean_nos:
        return {}
    ph = ",".join(["%s"] * len(clean_nos))
    cur.execute(
        f"""
        SELECT po.id, po.po_no,
               GREATEST(
                   IFNULL(po.paid_amount, 0),
                   IFNULL((
                       SELECT SUM(-ai.each_amount)
                       FROM jsh_account_item ai
                       JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                       WHERE ai.po_id = po.id AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                   ), 0)
               ) AS po_paid
        FROM erp_purchase_order po
        WHERE po.tenant_id = %s AND po.is_valid = 0 AND po.po_no IN ({ph})
        """,
        [tenant_id, *clean_nos],
    )
    po_paid_map: Dict[str, Decimal] = {}
    for r in cur.fetchall() or []:
        p = max(ZERO_D, _d6(r.get("po_paid")))
        if p > ZERO_D:
            po_paid_map[_clean_str(r.get("po_no"))] = p
    if not po_paid_map:
        return {}

    paid_nos = list(po_paid_map.keys())
    ph2 = ",".join(["%s"] * len(paid_nos))
    cur.execute(
        f"""
        SELECT dh.id, dh.link_number,
               ABS(IFNULL(dh.discount_last_money, dh.total_price)) + IFNULL(dh.other_money, 0) - IFNULL(dh.deposit, 0)
               - IFNULL((
                   SELECT SUM(GREATEST(0, ABS(IFNULL(rt.discount_last_money, rt.total_price)) - ABS(IFNULL(rt.change_amount, 0))))
                   FROM jsh_depot_head rt
                   WHERE rt.tenant_id = dh.tenant_id AND rt.type = '出库' AND rt.sub_type = '采购退货'
                     AND rt.link_number = dh.number AND rt.status IN ('1','2','3')
                     AND IFNULL(rt.delete_flag,'0') != '1'
               ), 0) AS need_amount
        FROM jsh_depot_head dh
        WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
          AND dh.link_number IN ({ph2}) AND IFNULL(dh.delete_flag,'0') != '1'
          AND dh.status != '4'
        ORDER BY CASE WHEN dh.status IN ('1','2','3') THEN 0 ELSE 1 END, dh.id ASC
        """,
        [tenant_id, *paid_nos],
    )
    alloc: Dict[int, Decimal] = {}
    remaining = dict(po_paid_map)
    for r in cur.fetchall() or []:
        pno = _clean_str(r.get("link_number"))
        rem = remaining.get(pno, ZERO_D)
        if rem <= ZERO_D:
            continue
        need = max(ZERO_D, _d6(r.get("need_amount")))
        share = min(rem, need)
        alloc[int(r["id"])] = _d6(share)
        remaining[pno] = _d6(rem - share)
    return alloc


def get_payables_data(
    tenant_id: int,
    supplier_id: Optional[int] = None,
    q: str = "",
    apply_no: str = "",
    settlement_type: str = "",
) -> Dict[str, Any]:
    """应付与供应商付款：Tab1 待财务审核/待付款（采购已审订单 + 已审核采购入库单，严格去重），Tab2 委外加工费，Tab3 请购单查询，Tab4 付款流水。"""
    kw = _clean_str(q).lower()
    ap_kw = _clean_str(apply_no).lower()
    st_filter = _clean_str(settlement_type).upper()
    if st_filter not in ("PREPAY", "CREDIT"):
        st_filter = ""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            pending_bills = []
            by_supplier: Dict[int, Dict[str, Any]] = {}

            # 1A. Purchase Orders that PASSED procurement audit (order_status >= PENDING_FINANCE) and need finance audit/payment
            cur.execute(
                """
                SELECT po.id, po.po_no, IFNULL(po.apply_no, '') AS apply_no, po.supplier_id,
                       IFNULL(s.supplier, '未指定供应商') AS supplier_name,
                       IFNULL(po.settlement_type, 'PREPAY') AS settlement_type,
                       po.order_status,
                       IFNULL(po.finance_remark, '') AS finance_remark,
                       po.total_amount, po.paid_amount, po.create_time, po.remark,
                       IFNULL((
                           SELECT SUM(-ai.each_amount)
                           FROM jsh_account_item ai
                           JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                           WHERE ai.po_id = po.id AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                       ), 0) AS settled_amount,
                       IFNULL((
                           SELECT SUM(ABS(IFNULL(dh2.discount_last_money, dh2.total_price)) + IFNULL(dh2.other_money, 0) - IFNULL(dh2.deposit, 0))
                           FROM jsh_depot_head dh2
                           WHERE dh2.tenant_id = po.tenant_id AND dh2.type = '入库' AND dh2.sub_type = '采购'
                             AND dh2.link_number = po.po_no AND dh2.status IN ('1','2','3')
                             AND IFNULL(dh2.delete_flag,'0') != '1'
                       ), 0) AS received_in_amount,
                       (SELECT GROUP_CONCAT(DISTINCT CONCAT('[#', m.id, '] ', IFNULL(m.name,'')) SEPARATOR '、')
                        FROM erp_purchase_order_item poi LEFT JOIN jsh_material m ON m.id = poi.material_id
                        WHERE poi.po_id = po.id AND poi.is_valid = 0) AS materials_summary
                FROM erp_purchase_order po
                LEFT JOIN jsh_supplier s ON s.id = po.supplier_id
                WHERE po.tenant_id = %s AND po.is_valid = 0
                  AND po.order_status NOT IN ('PENDING_AUDIT', 'AUDIT_REJECTED', 'FINANCE_REJECTED')
                  AND IFNULL(po.total_amount, 0) > 0
                ORDER BY (CASE WHEN po.order_status = 'PENDING_FINANCE' THEN 0 ELSE 1 END) ASC, po.id DESC
                LIMIT 500
                """,
                (tenant_id,),
            )
            for r in cur.fetchall() or []:
                po_total_d = _d6(r.get("total_amount"))
                rec_in_d = _d6(r.get("received_in_amount"))
                unreceived_need_d = max(ZERO_D, _d6(po_total_d - rec_in_d))
                if unreceived_need_d <= ZERO_D:
                    continue
                po_paid_total_d = max(_d6(r.get("paid_amount")), _d6(r.get("settled_amount")))
                paid_for_unreceived_d = max(ZERO_D, _d6(po_paid_total_d - rec_in_d))
                remain_d = max(ZERO_D, _d6(unreceived_need_d - paid_for_unreceived_d))
                po_st = _clean_str(r.get("order_status") or "PENDING_AUDIT").upper()
                fin_st = 0 if po_st == "PENDING_FINANCE" else 1
                stype = _clean_str(r.get("settlement_type") or "PREPAY").upper()
                if st_filter and stype != st_filter:
                    continue
                # 严格权责发生制：货到月结(非PREPAY)在财务审批通过后、仓库尚未审核上架(CGRK)前，
                # 仅属于采购承诺，不计入应付账款池；待仓库 CGRK 上架后由 1B 分支按实收精确挂账。
                if stype != "PREPAY" and fin_st == 1:
                    continue
                if remain_d <= ZERO_D and fin_st == 1:
                    continue
                sid = int(r.get("supplier_id") or 0)
                sname = _clean_str(r.get("supplier_name"))
                if supplier_id and sid != int(supplier_id):
                    continue
                a_no = _clean_str(r.get("apply_no"))
                if ap_kw and ap_kw not in a_no.lower():
                    continue
                mats = _clean_str(r.get("materials_summary"))
                if fin_st == 0:
                    st_label = "待财务审核 · 先款后货" if stype == "PREPAY" else "待财务审核 · 货到月结"
                else:
                    st_label = "采购订单应付 · 先款后货" if stype == "PREPAY" else "采购订单应付 · 货到月结"
                if kw and kw not in f"{r.get('po_no')} {a_no} {sname} {mats} {r.get('remark')} {st_label}".lower():
                    continue
                need = float(unreceived_need_d)
                paid = float(paid_for_unreceived_d)
                remain = float(remain_d)
                is_real_liability = not (stype != "PREPAY" and fin_st == 0)
                pending_bills.append(
                    {
                        "kind": "PURCHASE_ORDER",
                        "po_id": int(r["id"]),
                        "bill_id": int(r["id"]),
                        "bill_no": _clean_str(r.get("po_no")),
                        "apply_no": a_no,
                        "bill_type": st_label,
                        "settlement_type": stype,
                        "finance_status": fin_st,
                        "finance_remark": _clean_str(r.get("finance_remark")),
                        "link_number": "",
                        "supplier_id": sid,
                        "supplier_name": sname,
                        "materials_summary": mats[:120],
                        "bill_time": _serialize_row({"t": r.get("create_time")})["t"],
                        "need_amount": need,
                        "paid_amount": paid,
                        "remain_amount": remain,
                        "counts_as_payable": is_real_liability,
                        "remark": _clean_str(r.get("remark")),
                    }
                )
                if is_real_liability:
                    if sid not in by_supplier:
                        by_supplier[sid] = {"supplier_id": sid, "supplier_name": sname, "bill_count": 0, "remain_amount": 0.0}
                    by_supplier[sid]["bill_count"] += 1
                    by_supplier[sid]["remain_amount"] = float(_d6(_to_dec(by_supplier[sid]["remain_amount"]) + remain_d))

            # 1B. Audited purchase-in bills with unpaid balance (deducting audited linked purchase returns + PO prepaid share)
            cur.execute(
                """
                SELECT dh.id, dh.number AS bill_no, dh.organ_id AS supplier_id,
                       IFNULL(s.supplier, '未指定供应商') AS supplier_name,
                       dh.link_number,
                       COALESCE((SELECT po4.settlement_type FROM erp_purchase_order po4 WHERE po4.tenant_id = dh.tenant_id AND po4.po_no = dh.link_number AND po4.is_valid = 0 LIMIT 1), 'CREDIT') AS settlement_type,
                       COALESCE(NULLIF(dh.link_apply, ''), (SELECT po3.apply_no FROM erp_purchase_order po3 WHERE po3.tenant_id = dh.tenant_id AND po3.po_no = dh.link_number AND po3.is_valid = 0 LIMIT 1), '') AS apply_no,
                       dh.oper_time AS bill_time, dh.remark,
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
            cgrk_rows = cur.fetchall() or []
            po_alloc_map = _compute_po_prepaid_allocations(cur, tenant_id, [r.get("link_number") for r in cgrk_rows if r.get("link_number")])
            for r in cgrk_rows:
                dh_id = int(r["id"])
                need_d = _d6(r.get("need_amount"))
                paid_d = _d6(_to_dec(r.get("paid_on_bill")) + _to_dec(r.get("settled_amount")) + po_alloc_map.get(dh_id, ZERO_D))
                remain_d = max(ZERO_D, _d6(need_d - paid_d))
                if remain_d <= ZERO_D:
                    continue
                need = float(need_d)
                paid = float(paid_d)
                remain = float(remain_d)
                sid = int(r.get("supplier_id") or 0)
                sname = _clean_str(r.get("supplier_name"))
                if supplier_id and sid != int(supplier_id):
                    continue
                a_no = _clean_str(r.get("apply_no"))
                if ap_kw and ap_kw not in a_no.lower():
                    continue
                cgrk_stype = _clean_str(r.get("settlement_type") or "CREDIT").upper()
                if st_filter and cgrk_stype != st_filter:
                    continue
                mats = _clean_str(r.get("materials_summary"))
                if kw and kw not in f"{r.get('bill_no')} {r.get('link_number')} {a_no} {sname} {mats} {r.get('remark')}".lower():
                    continue
                pending_bills.append(
                    {
                        "kind": "PURCHASE_IN",
                        "bill_id": dh_id,
                        "bill_no": _clean_str(r.get("bill_no")),
                        "apply_no": a_no,
                        "bill_type": "采购入库应付 · 先款后货" if cgrk_stype == "PREPAY" else "采购入库应付 · 货到月结",
                        "settlement_type": cgrk_stype,
                        "finance_status": 1,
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
                by_supplier[sid]["remain_amount"] = float(_d6(_to_dec(by_supplier[sid]["remain_amount"]) + remain_d))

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
                       (SELECT GROUP_CONCAT(DISTINCT COALESCE(dh2.number, po2.po_no) SEPARATOR ',')
                        FROM jsh_account_item ai
                        LEFT JOIN jsh_depot_head dh2 ON dh2.id = ai.bill_id
                        LEFT JOIN erp_purchase_order po2 ON po2.id = ai.po_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS linked_bills,
                       (SELECT GROUP_CONCAT(DISTINCT COALESCE(NULLIF(dh2.link_apply,''), po2.apply_no) SEPARATOR ',')
                        FROM jsh_account_item ai
                        LEFT JOIN jsh_depot_head dh2 ON dh2.id = ai.bill_id
                        LEFT JOIN erp_purchase_order po2 ON po2.id = ai.po_id
                        WHERE ai.header_id = ah.id AND IFNULL(ai.delete_flag,'0')!='1') AS linked_applies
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
                la_str = _clean_str(r.get("linked_applies"))
                if ap_kw and ap_kw not in la_str.lower():
                    continue
                if kw and kw not in f"{r.get('bill_no')} {r.get('supplier_name')} {r.get('linked_bills')} {la_str} {r.get('remark')}".lower():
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
            "total_pending": float(_d6(sum((_to_dec(x["remain_amount"]) for x in pending_bills if x.get("counts_as_payable", True)), ZERO_D))),
            "total_paid": float(_d6(sum((_to_dec(x["amount"]) for x in records if x["status"] == "1"), ZERO_D))),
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

            allow_overdraft = bool(payload.get("allow_overdraft", False))
            total_amt = 0.0
            parsed = []
            for it in items:
                kind = _clean_str(it.get("kind") or "PURCHASE_IN").upper()
                amt = _round2(it.get("amount"))
                if amt <= 0:
                    continue
                if kind == "PURCHASE_ORDER" or it.get("po_id"):
                    po_id = int(it.get("po_id") or it.get("bill_id") or 0)
                    if not po_id:
                        continue
                    cur.execute(
                        """
                        SELECT po.id, po.po_no, po.supplier_id, IFNULL(po.settlement_type, 'PREPAY') AS settlement_type,
                               po.total_amount, IFNULL(po.paid_amount, 0) AS paid_amount
                        FROM erp_purchase_order po
                        WHERE po.id = %s AND po.tenant_id = %s AND po.is_valid = 0
                          AND po.order_status NOT IN ('AUDIT_REJECTED', 'FINANCE_REJECTED')
                        LIMIT 1 FOR UPDATE
                        """,
                        (po_id, tenant_id),
                    )
                    po = cur.fetchone()
                    if not po:
                        raise ValueError(f"采购订单ID={po_id} 不存在或已失效")
                    if _clean_str(po.get("settlement_type") or "PREPAY").upper() != "PREPAY":
                        raise ValueError(f"采购订单「{po['po_no']}」为货到月结，请在仓库审核上架（CGRK）后按实际入库单核销付款")
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(-ai.each_amount), 0) AS settled
                        FROM jsh_account_item ai
                        JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                        WHERE ai.po_id = %s AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status != '4'
                        """,
                        (po_id,),
                    )
                    already_d = max(_d6(po.get("paid_amount")), _d6((cur.fetchone() or {}).get("settled")))
                    orig_debt_d = max(ZERO_D, _d6(po.get("total_amount")))
                    remain_d = max(ZERO_D, _d6(orig_debt_d - already_d))
                    amt_d = _d6(amt)
                    if amt_d > remain_d + EPS_6:
                        raise ValueError(f"采购订单「{po['po_no']}」本次付款 ¥{amt_d} 超过剩余应付 ¥{remain_d}")
                    if not supplier_id and po.get("supplier_id"):
                        supplier_id = int(po["supplier_id"])
                    total_amt = float(_d6(_to_dec(total_amt) + amt_d))
                    parsed.append(("PURCHASE_ORDER", po_id, float(orig_debt_d), float(already_d), float(amt_d)))
                    continue

                bid = int(it.get("bill_id") or 0)
                if not bid:
                    continue
                cur.execute(
                    """
                    SELECT dh.id, dh.number, dh.organ_id, dh.link_number,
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
                po_alloc = _compute_po_prepaid_allocations(cur, tenant_id, [dh.get("link_number")] if dh.get("link_number") else [])
                already_d = _d6(_to_dec((cur.fetchone() or {}).get("settled")) + po_alloc.get(bid, ZERO_D))
                orig_debt_d = max(ZERO_D, _d6(dh.get("orig_debt")))
                remain_d = max(ZERO_D, _d6(orig_debt_d - already_d))
                amt_d = _d6(amt)
                if amt_d > remain_d + EPS_6:
                    raise ValueError(f"单据「{dh['number']}」本次付款 ¥{amt_d} 超过剩余应付 ¥{remain_d}")
                total_amt = float(_d6(_to_dec(total_amt) + amt_d))
                parsed.append(("PURCHASE_IN", bid, float(orig_debt_d), float(already_d), float(amt_d)))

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
                (supplier_id or None, user_id, -total_amt, -total_amt, bill_no, now, remark, status, tenant_id),
            )
            ah_id = int(cur.lastrowid)
            for item_kind, ref_id, orig_debt, already, amt in parsed:
                if item_kind == "PURCHASE_ORDER":
                    cur.execute(
                        """
                        INSERT INTO jsh_account_item (
                          header_id, account_id, bill_id, po_id, need_debt, finish_debt, each_amount, remark,
                          tenant_id, delete_flag, is_valid
                        ) VALUES (%s, %s, NULL, %s, %s, %s, %s, %s, %s, '0', 0)
                        """,
                        (ah_id, account_id, ref_id, orig_debt, already, -amt, remark, tenant_id),
                    )
                    if status == "1":
                        cur.execute(
                            """
                            UPDATE erp_purchase_order
                            SET paid_amount = IFNULL(paid_amount, 0) + %s,
                                order_status = CASE WHEN order_status = 'PENDING_FINANCE' AND IFNULL(paid_amount, 0) + %s + 0.000001 >= IFNULL(total_amount, 0) THEN 'WAIT_PURCHASE' ELSE order_status END
                            WHERE id = %s AND tenant_id = %s
                            """,
                            (amt, amt, ref_id, tenant_id),
                        )
                else:
                    cur.execute(
                        """
                        INSERT INTO jsh_account_item (
                          header_id, account_id, bill_id, po_id, need_debt, finish_debt, each_amount, remark,
                          tenant_id, delete_flag, is_valid
                        ) VALUES (%s, %s, %s, NULL, %s, %s, %s, %s, %s, '0', 0)
                        """,
                        (ah_id, account_id, ref_id, orig_debt, already, -amt, remark, tenant_id),
                    )
                    if status == "1":
                        new_last = float(max(ZERO_D, _d6(_to_dec(orig_debt) - _to_dec(already) - _to_dec(amt))))
                        cur.execute("UPDATE jsh_depot_head SET last_debt = %s WHERE id = %s", (new_last, ref_id))
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "amount": total_amt}


def finance_audit_purchase_orders(tenant_id: int, user_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """财务审核采购订单（DDD Stage 2）：
    - APPROVE: 先款后货自动生成 FK 付款单扣款并置 finance_status=1；货到/月结直接审批挂账通过置 finance_status=1。
    - REJECT: 必填驳回原因，置 finance_status=4 且回退 audit_status=4 由采购修改重提。
    """
    action = _clean_str(payload.get("action") or "APPROVE").upper()
    po_ids = [int(x) for x in (payload.get("po_ids") or []) if str(x).isdigit() and int(x) > 0]
    account_id = int(payload.get("account_id") or 0)
    remark = _clean_str(payload.get("remark"))[:400]
    allow_overdraft = bool(payload.get("allow_overdraft", False))

    if not po_ids:
        raise ValueError("请先选择待财务审核的采购订单")
    if action == "REJECT" and not remark:
        raise ValueError("财务驳回时必须填写驳回原因")

    now = _now_str()
    ph = ",".join(["%s"] * len(po_ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, po_no, supplier_id, total_amount, IFNULL(paid_amount, 0) AS paid_amount,
                       IFNULL(settlement_type, 'PREPAY') AS settlement_type,
                       order_status
                FROM erp_purchase_order
                WHERE tenant_id = %s AND is_valid = 0 AND id IN ({ph})
                FOR UPDATE
                """,
                [tenant_id, *po_ids],
            )
            pos = cur.fetchall() or []
            if not pos:
                raise ValueError("未找到目标采购订单")

            if action == "REJECT":
                for po in pos:
                    if _clean_str(po.get("order_status")).upper() not in ("PENDING_FINANCE", "PENDING_AUDIT", "AUDIT_REJECTED", "FINANCE_REJECTED"):
                        raise ValueError(f"采购订单 {po['po_no']} 已财务审核通过，禁止驳回")
                cur.execute(
                    f"""
                    UPDATE erp_purchase_order
                    SET order_status = 'FINANCE_REJECTED', finance_remark = %s,
                        audit_remark = %s, update_user = %s
                    WHERE tenant_id = %s AND is_valid = 0 AND id IN ({ph})
                    """,
                    [remark, f"[财务驳回] {remark}"[:500], username[:64], tenant_id, *po_ids],
                )
                conn.commit()
                return {"success": True, "action": "REJECT", "count": len(pos)}

            # APPROVE
            prepay_items = []
            credit_ids = []
            total_pay_d = ZERO_D
            first_supplier_id = None
            for po in pos:
                po_st = _clean_str(po.get("order_status") or "PENDING_AUDIT").upper()
                if po_st in ("PENDING_AUDIT", "AUDIT_REJECTED"):
                    raise ValueError(f"采购订单 {po['po_no']} 尚未通过「核准提财」")
                if po_st != "PENDING_FINANCE":
                    raise ValueError(f"采购订单 {po['po_no']} 已完成财务审核，请勿重复审核")
                stype = _clean_str(po.get("settlement_type") or "PREPAY").upper()
                tot_d = max(ZERO_D, _d6(po.get("total_amount")))
                paid_d = max(ZERO_D, _d6(po.get("paid_amount")))
                remain_d = max(ZERO_D, _d6(tot_d - paid_d))
                if stype == "PREPAY" and remain_d > ZERO_D:
                    prepay_items.append((int(po["id"]), po["po_no"], float(tot_d), float(paid_d), float(remain_d)))
                    total_pay_d = _d6(total_pay_d + remain_d)
                    if not first_supplier_id and po.get("supplier_id"):
                        first_supplier_id = int(po["supplier_id"])
                else:
                    credit_ids.append(int(po["id"]))

            created_bill_no = ""
            if prepay_items:
                if not account_id:
                    raise ValueError("「先款后货」采购订单财务审核通过必须选择付款账户")
                _check_account_sufficient_balance(cur, tenant_id, account_id, float(total_pay_d), allow_overdraft=allow_overdraft)
                created_bill_no = _next_jsh_bill_no(cur, "FK")
                pay_remark = f"[财务审核付款] {remark}".strip()
                cur.execute(
                    """
                    INSERT INTO jsh_account_head (
                      type, organ_id, creator, change_amount, discount_money, total_price,
                      account_id, bill_no, bill_time, remark, file_name, status, source,
                      tenant_id, delete_flag, is_valid
                    ) VALUES ('付款', %s, %s, %s, 0, %s, NULL, %s, %s, %s, '', '1', '0', %s, '0', 0)
                    """,
                    (first_supplier_id, user_id, -float(total_pay_d), -float(total_pay_d), created_bill_no, now, pay_remark[:500], tenant_id),
                )
                ah_id = int(cur.lastrowid)
                for pid, pno, tot_f, paid_f, rem_f in prepay_items:
                    cur.execute(
                        """
                        INSERT INTO jsh_account_item (
                          header_id, account_id, bill_id, po_id, need_debt, finish_debt, each_amount, remark,
                          tenant_id, delete_flag, is_valid
                        ) VALUES (%s, %s, NULL, %s, %s, %s, %s, %s, %s, '0', 0)
                        """,
                        (ah_id, account_id, pid, tot_f, paid_f, -rem_f, pay_remark[:255], tenant_id),
                    )
                    cur.execute(
                        """
                        UPDATE erp_purchase_order
                        SET paid_amount = IFNULL(paid_amount, 0) + %s,
                            order_status = 'WAIT_PURCHASE', finance_remark = %s, update_user = %s
                        WHERE id = %s AND tenant_id = %s
                        """,
                        (rem_f, remark, username[:64], pid, tenant_id),
                    )

            if credit_ids:
                cph = ",".join(["%s"] * len(credit_ids))
                cur.execute(
                    f"""
                    UPDATE erp_purchase_order
                    SET order_status = 'WAIT_PURCHASE', finance_remark = %s, update_user = %s
                    WHERE tenant_id = %s AND id IN ({cph})
                    """,
                    [remark or "货到/月结财务审批通过", username[:64], tenant_id, *credit_ids],
                )
            conn.commit()
    return {
        "success": True,
        "action": "APPROVE",
        "approved_count": len(prepay_items) + len(credit_ids),
        "paid_bill_no": created_bill_no,
        "paid_amount": float(total_pay_d),
    }


def list_finance_purchase_applies(
    tenant_id: int,
    q: str = "",
    apply_no: str = "",
    settlement_type: str = "",
) -> Dict[str, Any]:
    """财务管理 → 请购单查询：按请购单维度追踪拆分采购单数、总金额、财务已审数、已付金额与待付金额。"""
    kw = _clean_str(q)
    ap_kw = _clean_str(apply_no)
    st_filter = _clean_str(settlement_type).upper()
    clauses = ["pa.tenant_id = %s", "pa.is_valid = 0"]
    params: List[Any] = [tenant_id]
    if ap_kw:
        clauses.append("pa.apply_no LIKE %s")
        params.append(f"%{ap_kw}%")
    if st_filter in ("PREPAY", "CREDIT"):
        clauses.append(
            "(IFNULL(pa.settlement_type, 'PREPAY') = %s OR EXISTS (SELECT 1 FROM erp_purchase_order po_st WHERE po_st.tenant_id = pa.tenant_id AND po_st.apply_no = pa.apply_no AND po_st.is_valid = 0 AND IFNULL(po_st.settlement_type, 'PREPAY') = %s))"
        )
        params.extend([st_filter, st_filter])
    if kw:
        like = f"%{kw}%"
        clauses.append("(pa.apply_no LIKE %s OR IFNULL(pa.remark,'') LIKE %s OR IFNULL(pa.create_user,'') LIKE %s)")
        params.extend([like, like, like])
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT pa.id, pa.apply_no, pa.audit_status, IFNULL(pa.settlement_type, 'PREPAY') AS settlement_type,
                       pa.total_amount, pa.remark,
                       pa.create_user, pa.create_time,
                       (SELECT COUNT(*) FROM erp_purchase_order po
                        WHERE po.tenant_id = pa.tenant_id AND po.apply_no = pa.apply_no AND po.is_valid = 0) AS po_count,
                       (SELECT COUNT(*) FROM erp_purchase_order po
                        WHERE po.tenant_id = pa.tenant_id AND po.apply_no = pa.apply_no AND po.is_valid = 0
                          AND po.order_status NOT IN ('PENDING_AUDIT', 'AUDIT_REJECTED', 'FINANCE_REJECTED')) AS po_audited_count,
                       (SELECT COUNT(*) FROM erp_purchase_order po
                        WHERE po.tenant_id = pa.tenant_id AND po.apply_no = pa.apply_no AND po.is_valid = 0
                          AND po.order_status IN ('WAIT_PURCHASE', 'PURCHASING', 'SHIPPED', 'PARTIAL_IN', 'COMPLETED_IN')) AS po_fin_approved_count,
                       (SELECT COALESCE(SUM(po.total_amount), 0) FROM erp_purchase_order po
                        WHERE po.tenant_id = pa.tenant_id AND po.apply_no = pa.apply_no AND po.is_valid = 0
                          AND po.order_status NOT IN ('AUDIT_REJECTED', 'FINANCE_REJECTED')) AS po_total_amount,
                       (SELECT COALESCE(SUM(po.paid_amount), 0) FROM erp_purchase_order po
                        WHERE po.tenant_id = pa.tenant_id AND po.apply_no = pa.apply_no AND po.is_valid = 0
                          AND po.order_status NOT IN ('AUDIT_REJECTED', 'FINANCE_REJECTED')) AS po_paid_amount
                FROM erp_purchase_apply pa
                WHERE {' AND '.join(clauses)}
                ORDER BY pa.id DESC
                LIMIT 200
                """,
                params,
            )
            items = []
            for r in cur.fetchall() or []:
                po_tot = _d6(r.get("po_total_amount") or r.get("total_amount"))
                po_paid = _d6(r.get("po_paid_amount"))
                po_rem = max(ZERO_D, _d6(po_tot - po_paid))
                items.append(
                    {
                        "id": int(r["id"]),
                        "apply_no": _clean_str(r.get("apply_no")),
                        "audit_status": str(int(r.get("audit_status") or 0)),
                        "settlement_type": _clean_str(r.get("settlement_type") or "PREPAY").upper(),
                        "apply_amount": float(_d6(r.get("total_amount"))),
                        "po_count": int(r.get("po_count") or 0),
                        "po_audited_count": int(r.get("po_audited_count") or 0),
                        "po_fin_approved_count": int(r.get("po_fin_approved_count") or 0),
                        "po_total_amount": float(po_tot),
                        "po_paid_amount": float(po_paid),
                        "po_remain_amount": float(po_rem),
                        "create_user": _clean_str(r.get("create_user")),
                        "create_time": _serialize_row({"t": r.get("create_time")})["t"],
                        "remark": _clean_str(r.get("remark")),
                    }
                )
    return {"items": items}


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
            tot_exp_d = ZERO_D
            tot_inc_d = ZERO_D
            for r in cur.fetchall() or []:
                amt_d = _d6(abs(_to_dec(r.get("total_price") or r.get("change_amount"))))
                amt = float(amt_d)
                st = _clean_str(r.get("status") or "0")
                if st == "1":
                    if r.get("type") == "支出":
                        tot_exp_d = _d6(tot_exp_d + amt_d)
                    else:
                        tot_inc_d = _d6(tot_inc_d + amt_d)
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
            "total_expense": float(tot_exp_d),
            "total_income": float(tot_inc_d),
            "net": float(_d6(tot_inc_d - tot_exp_d)),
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


def create_external_inflow(
    tenant_id: int,
    user_id: int,
    username: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """外部资金转入账户（如股东注资、外部对公/个人打款、退税补贴、银行利息等）：
    自动生成已审核的收入凭证（SR...）并记入全量资金流水，严格满足财务对账恒等式。
    """
    account_id = int(payload.get("account_id") or 0)
    amount = _round2(payload.get("amount"))
    inflow_type = _clean_str(payload.get("inflow_type") or "外部转账")[:40] or "外部转账"
    source_party = _clean_str(payload.get("source_party"))[:100]
    remark = _clean_str(payload.get("remark"))[:300]
    if not account_id:
        raise ValueError("请选择转入账户")
    if amount <= 0:
        raise ValueError("转入金额必须大于 0")

    parts = [f"[{inflow_type}]"]
    if source_party:
        parts.append(f"来源：{source_party}")
    if remark:
        parts.append(remark)
    full_remark = " ".join(parts)[:500]
    now = _now_str()

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name FROM jsh_account WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (account_id, tenant_id),
            )
            acc = cur.fetchone()
            if not acc:
                raise ValueError("目标资金账户不存在或已失效")

            _ensure_default_in_out_items(cur, tenant_id)
            cur.execute(
                "SELECT id FROM jsh_in_out_item WHERE tenant_id=%s AND name='外部资金转入' AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (tenant_id,),
            )
            io_row = cur.fetchone()
            io_id = int(io_row["id"]) if io_row else None

            bill_no = _next_jsh_bill_no(cur, "SR")
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, creator, change_amount, discount_money, total_price,
                  account_id, bill_no, bill_time, remark, file_name, status, source,
                  tenant_id, delete_flag, is_valid, create_user, update_user
                ) VALUES ('收入', %s, %s, 0, %s, %s, %s, %s, %s, '', '1', '0', %s, '0', 0, %s, %s)
                """,
                (user_id, amount, amount, account_id, bill_no, now, full_remark, tenant_id, username[:64], username[:64]),
            )
            ah_id = int(cur.lastrowid)
            cur.execute(
                """
                INSERT INTO jsh_account_item (
                  header_id, in_out_item_id, each_amount, remark, tenant_id, delete_flag, is_valid, create_user, update_user
                ) VALUES (%s, %s, %s, %s, %s, '0', 0, %s, %s)
                """,
                (ah_id, io_id, amount, full_remark[:255], tenant_id, username[:64], username[:64]),
            )
            conn.commit()
    return {"success": True, "id": ah_id, "bill_no": bill_no, "account_name": _clean_str(acc.get("name")), "amount": amount}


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
                    "SELECT DISTINCT po_id FROM jsh_account_item WHERE header_id = %s AND po_id IS NOT NULL AND IFNULL(delete_flag,'0')!='1'",
                    (int(ah_id),),
                )
                for it_po in cur.fetchall() or []:
                    pid = int(it_po["po_id"])
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(-ai.each_amount), 0) AS settled
                        FROM jsh_account_item ai
                        JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                        WHERE ai.po_id = %s AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status = '1'
                        """,
                        (pid,),
                    )
                    po_settled = float(max(ZERO_D, _d6((cur.fetchone() or {}).get("settled"))))
                    cur.execute(
                        "UPDATE erp_purchase_order SET paid_amount = %s WHERE id = %s AND tenant_id = %s",
                        (po_settled, pid, tenant_id),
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
                      header_id, account_id, in_out_item_id, bill_id, po_id, need_debt, finish_debt,
                      each_amount, remark, tenant_id, delete_flag, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '0', 0)
                    """,
                    (
                        rev_id, it.get("account_id"), it.get("in_out_item_id"), it.get("bill_id"), it.get("po_id"),
                        it.get("need_debt"), it.get("finish_debt"), rev_each, rev_remark, tenant_id,
                    ),
                )
                if it.get("po_id"):
                    pid = int(it["po_id"])
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(-ai.each_amount), 0) AS settled
                        FROM jsh_account_item ai
                        JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0')!='1'
                        WHERE ai.po_id = %s AND IFNULL(ai.delete_flag,'0')!='1' AND ah.status = '1'
                        """,
                        (pid,),
                    )
                    po_settled = float(max(ZERO_D, _d6((cur.fetchone() or {}).get("settled"))))
                    cur.execute(
                        "UPDATE erp_purchase_order SET paid_amount = %s WHERE id = %s AND tenant_id = %s",
                        (po_settled, pid, tenant_id),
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


def get_apply_purchase_and_payment_detail(tenant_id: int, apply_no: str) -> Dict[str, Any]:
    """查询指定请购单下拆分的全部采购订单明细及关联付款流水（支持已付清请购单全链路溯源）。"""
    ano = _clean_str(apply_no)
    if not ano:
        raise ValueError("请提供请购单号")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, apply_no, total_amount, audit_status, create_user, create_time, remark
                FROM erp_purchase_apply
                WHERE tenant_id = %s AND apply_no = %s AND is_valid = 0
                LIMIT 1
                """,
                (tenant_id, ano),
            )
            ap = cur.fetchone()
            if not ap:
                raise ValueError(f"未找到请购单：{ano}")

            cur.execute(
                """
                SELECT po.id, po.po_no, po.supplier_id, IFNULL(s.supplier, '') AS supplier_name,
                       po.total_amount, po.paid_amount, po.settlement_type,
                       po.order_status,
                       po.create_time, po.remark
                FROM erp_purchase_order po
                LEFT JOIN jsh_supplier s ON s.id = po.supplier_id
                WHERE po.tenant_id = %s AND po.apply_no = %s AND po.is_valid = 0
                ORDER BY po.id ASC
                """,
                (tenant_id, ano),
            )
            po_rows = cur.fetchall() or []
            po_ids = [int(p["id"]) for p in po_rows]
            po_nos = [_clean_str(p.get("po_no")) for p in po_rows if _clean_str(p.get("po_no"))]

            # 1. 各采购单物料明细汇总
            po_items_map: Dict[int, List[Dict[str, Any]]] = {}
            if po_ids:
                ph = ",".join(["%s"] * len(po_ids))
                cur.execute(
                    f"""
                    SELECT poi.po_id, poi.material_id, IFNULL(m.name, '') AS material_name,
                           IFNULL(m.standard, '') AS standard,
                           poi.ordered_qty, poi.received_qty, poi.unit_price, poi.amount AS all_price
                    FROM erp_purchase_order_item poi
                    LEFT JOIN jsh_material m ON m.id = poi.material_id
                    WHERE poi.po_id IN ({ph}) AND poi.is_valid = 0
                    ORDER BY poi.id ASC
                    """,
                    po_ids,
                )
                for it in (cur.fetchall() or []):
                    pid = int(it["po_id"])
                    po_items_map.setdefault(pid, []).append({
                        "material_id": int(it["material_id"]),
                        "material_name": _clean_str(it.get("material_name")),
                        "standard": _clean_str(it.get("standard")),
                        "ordered_qty": _to_float(it.get("ordered_qty"), 0.0),
                        "received_qty": _to_float(it.get("received_qty"), 0.0),
                        "unit_price": round(_to_float(it.get("unit_price"), 0.0), 6),
                        "all_price": round(_to_float(it.get("all_price"), 0.0), 6),
                    })

            # 2. 查找关联付款单（经 jsh_account_item.po_id 或关联采购入库单 bill_id 或备注匹配）
            po_pay_bills_map: Dict[int, List[str]] = {}
            ah_ids: set = set()
            if po_ids:
                ph = ",".join(["%s"] * len(po_ids))
                cur.execute(
                    f"""
                    SELECT ai.po_id, ah.id AS ah_id, ah.bill_no
                    FROM jsh_account_item ai
                    JOIN jsh_account_head ah ON ah.id = ai.header_id
                    WHERE ah.tenant_id = %s AND ai.po_id IN ({ph})
                      AND IFNULL(ai.delete_flag,'0') != '1'
                      AND IFNULL(ah.delete_flag,'0') != '1'
                    """,
                    [tenant_id, *po_ids],
                )
                for r in (cur.fetchall() or []):
                    pid = int(r["po_id"])
                    bno = _clean_str(r.get("bill_no"))
                    if bno and bno not in po_pay_bills_map.setdefault(pid, []):
                        po_pay_bills_map[pid].append(bno)
                    ah_ids.add(int(r["ah_id"]))

            if po_nos:
                ph_nos = ",".join(["%s"] * len(po_nos))
                cur.execute(
                    f"""
                    SELECT DISTINCT ah.id AS ah_id, dh.link_number AS po_no, ah.bill_no
                    FROM jsh_depot_head dh
                    JOIN jsh_account_item ai ON ai.bill_id = dh.id AND IFNULL(ai.delete_flag,'0') != '1'
                    JOIN jsh_account_head ah ON ah.id = ai.header_id AND IFNULL(ah.delete_flag,'0') != '1'
                    WHERE dh.tenant_id = %s AND dh.link_number IN ({ph_nos})
                      AND IFNULL(dh.delete_flag,'0') != '1'
                    """,
                    [tenant_id, *po_nos],
                )
                po_id_by_no = {_clean_str(p.get("po_no")): int(p["id"]) for p in po_rows}
                for r in (cur.fetchall() or []):
                    ah_ids.add(int(r["ah_id"]))
                    pid = po_id_by_no.get(_clean_str(r.get("po_no")))
                    bno = _clean_str(r.get("bill_no"))
                    if pid and bno and bno not in po_pay_bills_map.setdefault(pid, []):
                        po_pay_bills_map[pid].append(bno)

            # 兜底按备注匹配请购单号
            cur.execute(
                """
                SELECT id FROM jsh_account_head
                WHERE tenant_id = %s AND type = '付款' AND IFNULL(delete_flag,'0') != '1'
                  AND IFNULL(remark, '') LIKE %s
                """,
                (tenant_id, f"%{ano}%"),
            )
            for r in (cur.fetchall() or []):
                ah_ids.add(int(r["id"]))

            purchase_orders = []
            tot_po_amt = 0.0
            tot_paid_amt = 0.0
            for p in po_rows:
                pid = int(p["id"])
                amt = round(_to_float(p.get("total_amount"), 0.0), 6)
                paid = round(_to_float(p.get("paid_amount"), 0.0), 6)
                remain = max(0.0, round(amt - paid, 6))
                tot_po_amt = round(tot_po_amt + amt, 6)
                tot_paid_amt = round(tot_paid_amt + paid, 6)
                its = po_items_map.get(pid, [])
                qty_sum = round(sum(x["ordered_qty"] for x in its), 4)
                summary = "；".join(
                    f"{x['material_name']}{' ' + x['standard'] if x['standard'] else ''} × {int(x['ordered_qty']) if abs(x['ordered_qty'] - round(x['ordered_qty'])) < 1e-6 else x['ordered_qty']}"
                    for x in its
                )
                po_st = _clean_str(p.get("order_status") or "PENDING_AUDIT").upper()
                purchase_orders.append({
                    "id": pid,
                    "po_no": _clean_str(p.get("po_no")),
                    "supplier_id": p.get("supplier_id"),
                    "supplier_name": _clean_str(p.get("supplier_name")),
                    "materials_summary": summary,
                    "total_qty": qty_sum,
                    "total_price": amt,
                    "paid_amount": paid,
                    "remain_amount": remain,
                    "settlement_type": _clean_str(p.get("settlement_type") or "PREPAY"),
                    "order_status": po_st,
                    "audit_status": 0 if po_st == "PENDING_AUDIT" else (4 if po_st in ("AUDIT_REJECTED", "FINANCE_REJECTED") else 1),
                    "finance_status": 4 if po_st == "FINANCE_REJECTED" else (0 if po_st in ("PENDING_AUDIT", "AUDIT_REJECTED", "PENDING_FINANCE") else 1),
                    "exec_status": {"COMPLETED_IN": 2, "PARTIAL_IN": 4, "SHIPPED": 3, "PURCHASING": 1}.get(po_st, 0),
                    "pay_bill_nos": ", ".join(po_pay_bills_map.get(pid, [])),
                    "create_time": str(p.get("create_time") or ""),
                    "items": its,
                })

            payment_records = []
            if ah_ids:
                ph_ah = ",".join(["%s"] * len(ah_ids))
                cur.execute(
                    f"""
                    SELECT ah.id, ah.bill_no, ah.organ_id, IFNULL(s.supplier, '') AS supplier_name,
                           ah.account_id, IFNULL(a.name, '') AS account_name,
                           ABS(COALESCE(ah.total_price, ah.change_amount, 0)) AS amount,
                           ah.status, ah.bill_time, ah.remark
                    FROM jsh_account_head ah
                    LEFT JOIN jsh_supplier s ON s.id = ah.organ_id
                    LEFT JOIN jsh_account a ON a.id = ah.account_id
                    WHERE ah.id IN ({ph_ah}) AND IFNULL(ah.delete_flag,'0') != '1'
                    ORDER BY ah.id DESC
                    """,
                    list(ah_ids),
                )
                for r in (cur.fetchall() or []):
                    payment_records.append({
                        "id": int(r["id"]),
                        "bill_no": _clean_str(r.get("bill_no")),
                        "supplier_name": _clean_str(r.get("supplier_name")),
                        "account_name": _clean_str(r.get("account_name")),
                        "amount": round(_to_float(r.get("amount"), 0.0), 6),
                        "status": str(r.get("status") or "0"),
                        "bill_time": str(r.get("bill_time") or ""),
                        "remark": _clean_str(r.get("remark")),
                    })

    return {
        "apply": {
            "id": int(ap["id"]),
            "apply_no": _clean_str(ap.get("apply_no")),
            "apply_amount": round(_to_float(ap.get("total_amount"), 0.0), 6),
            "po_count": len(purchase_orders),
            "po_total_amount": tot_po_amt,
            "po_paid_amount": tot_paid_amt,
            "po_remain_amount": max(0.0, round(tot_po_amt - tot_paid_amt, 6)),
            "create_user": _clean_str(ap.get("create_user")),
            "create_time": str(ap.get("create_time") or ""),
            "remark": _clean_str(ap.get("remark")),
        },
        "purchase_orders": purchase_orders,
        "payment_records": payment_records,
    }


def get_sale_out_receipt_summary(tenant_id: int, depot_head_ids: List[int]) -> Dict[str, Dict[str, Any]]:
    """批量查询销售出库单(XSCK)的真实收款状态：订金抵扣 + 出库现收 + 财务收款核销。"""
    ids = [int(x) for x in (depot_head_ids or []) if str(x).isdigit()]
    if not ids:
        return {}
    ph = ",".join(["%s"] * len(ids))
    out: Dict[str, Dict[str, Any]] = {}
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT dh.id, dh.link_number,
                       ABS(COALESCE(dh.total_price, dh.discount_last_money, 0)) AS total_amount,
                       ABS(COALESCE(dh.deposit, 0)) AS deposit_deduct,
                       ABS(COALESCE(dh.change_amount, 0)) AS cash_received,
                       (SELECT COALESCE(SUM(ABS(IFNULL(ai.each_amount, 0))), 0)
                        FROM jsh_account_item ai
                        JOIN jsh_account_head ah ON ah.id = ai.header_id
                        WHERE ai.bill_id = dh.id AND IFNULL(ai.delete_flag,'0') != '1'
                          AND ah.type = '收款' AND ah.status = '1' AND IFNULL(ah.delete_flag,'0') != '1') AS fin_received,
                       (SELECT COALESCE(SUM(ABS(IFNULL(ai2.each_amount, 0))), 0)
                        FROM jsh_account_item ai2
                        JOIN jsh_account_head ah2 ON ah2.id = ai2.header_id
                        WHERE ai2.bill_id = dh.id AND IFNULL(ai2.delete_flag,'0') != '1'
                          AND ah2.type = '收款' AND ah2.status = '0' AND IFNULL(ah2.delete_flag,'0') != '1') AS pending_audit_received
                FROM jsh_depot_head dh
                WHERE dh.tenant_id = %s AND dh.id IN ({ph}) AND IFNULL(dh.delete_flag,'0') != '1'
                """,
                [tenant_id, *ids],
            )
            rows = cur.fetchall() or []
            # 若出库单未填 deposit 抵扣，则参考关联销售订单预收定金
            link_nos = list({_clean_str(r.get("link_number")) for r in rows if _clean_str(r.get("link_number"))})
            so_dep_map: Dict[str, float] = {}
            if link_nos:
                ph_l = ",".join(["%s"] * len(link_nos))
                cur.execute(
                    f"SELECT so_no, COALESCE(deposit, 0) AS dep FROM erp_sale_order WHERE tenant_id=%s AND so_no IN ({ph_l}) AND is_valid=0",
                    [tenant_id, *link_nos],
                )
                for sr in (cur.fetchall() or []):
                    so_dep_map[_clean_str(sr.get("so_no"))] = _to_float(sr.get("dep"), 0.0)

            for r in rows:
                hid = int(r["id"])
                tot = round(_to_float(r.get("total_amount"), 0.0), 6)
                dep = _to_float(r.get("deposit_deduct"), 0.0)
                if dep <= 0 and _clean_str(r.get("link_number")):
                    dep = so_dep_map.get(_clean_str(r.get("link_number")), 0.0)
                rec = round(dep + _to_float(r.get("cash_received"), 0.0) + _to_float(r.get("fin_received"), 0.0), 6)
                if tot > 0:
                    rec = min(tot, rec)
                rem = round(max(0.0, tot - rec), 6)
                st = "PAID" if (tot > 0 and rem <= 1e-4) else ("PARTIAL" if rec > 1e-4 else "UNPAID")
                out[str(hid)] = {
                    "total_amount": tot,
                    "received_amount": rec,
                    "remain_amount": rem,
                    "pending_audit_amount": round(_to_float(r.get("pending_audit_received"), 0.0), 6),
                    "payment_status": st,
                }
    return out


def register_sale_receipt(
    tenant_id: int,
    user_id: int,
    username: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    销售登记客户回款（严格遵守 DDD 边界：财务审核入账完全内聚在财务管理）：
    - 仅生成 status='0'（待财务核账）的收款凭证，不动资金账户余额、不消减欠款；
    - 统一由财务人员在「财务管理 → 应收与客户收款」确认到账并审核入账。
    """
    amount = round(_to_float(payload.get("amount"), 0.0), 6)
    if amount <= 0:
        raise ValueError("回款金额必须大于 0")
    account_id = int(payload.get("account_id") or 0)
    if not account_id:
        raise ValueError("请选择收款账户")
    customer_id = int(payload.get("customer_id") or 0) or None
    bill_id = int(payload.get("bill_id") or 0) or None
    sale_order_no = _clean_str(payload.get("sale_order_no"))[:64]
    remark = _clean_str(payload.get("remark"))[:400]
    status_str = "0"

    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 若仅传了销售订单号，自动关联其最近一张有效销售出库单以便财务精准核销
            if not bill_id and sale_order_no:
                cur.execute(
                    """
                    SELECT id, organ_id FROM jsh_depot_head
                    WHERE tenant_id=%s AND link_number=%s AND type='出库' AND sub_type='销售'
                      AND IFNULL(delete_flag,'0')!='1' AND status != '4'
                    ORDER BY id DESC LIMIT 1
                    """,
                    (tenant_id, sale_order_no),
                )
                dh = cur.fetchone()
                if dh:
                    bill_id = int(dh["id"])
                    if not customer_id and dh.get("organ_id"):
                        customer_id = int(dh["organ_id"])

            if not customer_id and bill_id:
                cur.execute("SELECT organ_id FROM jsh_depot_head WHERE id=%s AND tenant_id=%s LIMIT 1", (bill_id, tenant_id))
                dh2 = cur.fetchone()
                if dh2 and dh2.get("organ_id"):
                    customer_id = int(dh2["organ_id"])

            bill_no = _next_account_bill_no(cur, "SK")
            tag_prefix = f"[销售回款登记:{sale_order_no}]" if sale_order_no else "[销售回款登记]"
            full_remark = f"{tag_prefix} {remark}".strip()[:500]
            cur.execute(
                """
                INSERT INTO jsh_account_head (
                  type, organ_id, hands_person_id, creator, change_amount, total_price,
                  account_id, bill_no, bill_time, remark, status, tenant_id, delete_flag, is_valid,
                  create_user, update_user
                ) VALUES ('收款', %s, %s, %s, %s, %s, %s, %s, NOW(), %s, %s, %s, '0', 0, %s, %s)
                """,
                (
                    customer_id, user_id, user_id, amount, amount,
                    account_id, bill_no, full_remark, status_str, tenant_id,
                    username[:64], username[:64],
                ),
            )
            ah_id = int(cur.lastrowid)
            cur.execute(
                """
                INSERT INTO jsh_account_item (
                  header_id, account_id, each_amount, bill_id, need_debt, finish_debt,
                  remark, tenant_id, delete_flag, is_valid, create_user, update_user
                ) VALUES (%s, %s, %s, %s, %s, 0, %s, %s, '0', 0, %s, %s)
                """,
                (
                    ah_id, account_id, amount, bill_id, amount,
                    full_remark[:200], tenant_id, username[:64], username[:64],
                ),
            )
            conn.commit()
    return {
        "success": True,
        "id": ah_id,
        "bill_no": bill_no,
        "status": status_str,
        "amount": amount,
        "message": f"已提交回款凭证 {bill_no}，等待财务在「应收与客户收款」核账入账",
    }
