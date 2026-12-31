# -*- coding: utf-8 -*-
"""
V2 领域拆表（方案 A：请购单 / 采购订单 / 销售订单独立领域表）与三大制造扩展模块：
1. 分批收货（Partial Receiving）
2. 委外加工单（Outsource Order / SMT 贴片加工单）
3. 质检单（Quality Inspection：IQC 来料检验 / FQC 成品检验）

所有表严格遵循全局规范：
- 标准化审计列：create_time / update_time / create_user / update_user / is_valid (0有效 1无效)
- 全表全列中文 COMMENT
- 逻辑失效代替物理删除
- 启动幂等 DDL + 历史数据增量迁移（不删除 jsh_depot_head 历史数据，100% 可回滚）
"""
from __future__ import annotations

import datetime
import json
import math
import threading
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from backend.erp_bom import _erp_db, _clean_str, _is_exclusive_fee_only

_v2_init_lock = threading.Lock()
_v2_initialized = False


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except Exception:
        return default


def _serialize_row(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        return {}
    out: Dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, (datetime.datetime, datetime.date)):
            out[k] = v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime.datetime) else v.strftime("%Y-%m-%d")
        elif isinstance(v, (bytes, bytearray)):
            out[k] = int.from_bytes(v, "big") if len(v) <= 2 else v.decode("utf-8", errors="ignore")
        else:
            out[k] = v
    return out


def _next_seq_no(cur, prefix: str, table: str, col: str) -> str:
    day = datetime.datetime.now().strftime("%Y%m%d")
    like = f"{prefix}{day}%"
    cur.execute(f"SELECT COUNT(*) AS cnt FROM `{table}` WHERE `{col}` LIKE %s", (like,))
    cnt = int((cur.fetchone() or {}).get("cnt") or 0) + 1
    while True:
        cand = f"{prefix}{day}{cnt:04d}"
        cur.execute(f"SELECT 1 FROM `{table}` WHERE `{col}` = %s LIMIT 1", (cand,))
        if not cur.fetchone():
            return cand
        cnt += 1


def _next_jsh_bill_no(cur, prefix: str) -> str:
    """生成与 jshERP 兼容的唯一单号（如 CGRK / QTCK / QTRK / CGTH）。"""
    cur.execute("SELECT current_val FROM jsh_sequence WHERE seq_name = 'depot_number_seq' LIMIT 1")
    row = cur.fetchone()
    if row and row.get("current_val") is not None:
        nxt = int(row["current_val"]) + 1
        cur.execute("UPDATE jsh_sequence SET current_val = %s WHERE seq_name = 'depot_number_seq'", (nxt,))
        return f"{prefix}{nxt:011d}"
    ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    return f"{prefix}{ts}"


def _get_default_depot_id(cur, tenant_id: int, preferred_type: str = "RAW") -> Optional[int]:
    """按仓库类型（RAW 原材料仓 / FINISHED 成品仓）优先选取有效仓库。"""
    cur.execute(
        """
        SELECT id, depot_type, is_default
        FROM jsh_depot
        WHERE tenant_id = %s AND IFNULL(delete_flag, '0') != '1' AND IFNULL(enabled, 1) = 1
        ORDER BY
          CASE WHEN depot_type = %s THEN 0 WHEN is_default = 1 THEN 1 ELSE 2 END,
          id ASC
        LIMIT 1
        """,
        (tenant_id, preferred_type),
    )
    row = cur.fetchone()
    return int(row["id"]) if row and row.get("id") else None


def _get_material_stock_in_depot(cur, tenant_id: int, material_id: int, depot_id: Optional[int] = None) -> float:
    if depot_id:
        cur.execute(
            """
            SELECT COALESCE(SUM(current_number), 0) AS qty
            FROM jsh_material_current_stock
            WHERE tenant_id = %s AND material_id = %s AND depot_id = %s AND IFNULL(delete_flag, '0') != '1'
            """,
            (tenant_id, material_id, depot_id),
        )
    else:
        cur.execute(
            """
            SELECT COALESCE(SUM(current_number), 0) AS qty
            FROM jsh_material_current_stock
            WHERE tenant_id = %s AND material_id = %s AND IFNULL(delete_flag, '0') != '1'
            """,
            (tenant_id, material_id),
        )
    return _to_float((cur.fetchone() or {}).get("qty"), 0.0)


def _adjust_material_stock(cur, tenant_id: int, material_id: int, depot_id: int, delta_qty: float) -> float:
    """
    原子增减 jsh_material_current_stock 并返回变动后库存（严格防并发超卖与负库存）：
    - 使用 SELECT ... FOR UPDATE 行级悲观锁锁定当前仓库存记录
    - 扣减时叠加原子条件 UPDATE ... WHERE id = %s AND current_number >= %s 双重兜底
    """
    cur.execute(
        """
        SELECT id, current_number FROM jsh_material_current_stock
        WHERE tenant_id = %s AND material_id = %s AND depot_id = %s AND IFNULL(delete_flag, '0') != '1'
        LIMIT 1 FOR UPDATE
        """,
        (tenant_id, material_id, depot_id),
    )
    row = cur.fetchone()
    cur_num = _to_float(row.get("current_number"), 0.0) if row else 0.0
    after_num = round(cur_num + delta_qty, 6)
    if delta_qty < 0:
        need_qty = round(abs(delta_qty), 6)
        if not row or not row.get("id") or after_num < -1e-6:
            raise ValueError(f"物料ID={material_id} 在仓库ID={depot_id} 实时库存不足：当前可用 {cur_num}，需要扣减 {need_qty}")
        cur.execute(
            """
            UPDATE jsh_material_current_stock
            SET current_number = ROUND(current_number - %s, 6)
            WHERE id = %s AND current_number + 1e-6 >= %s
            """,
            (need_qty, int(row["id"]), need_qty),
        )
        if cur.rowcount != 1:
            raise ValueError(f"物料ID={material_id} 并发扣减库存冲突或实时库存不足，请刷新页面后重试")
        return max(0.0, after_num)
    if row and row.get("id"):
        cur.execute(
            "UPDATE jsh_material_current_stock SET current_number = ROUND(current_number + %s, 6) WHERE id = %s",
            (round(delta_qty, 6), int(row["id"])),
        )
    else:
        cur.execute(
            """
            INSERT INTO jsh_material_current_stock (material_id, depot_id, current_number, tenant_id, delete_flag)
            VALUES (%s, %s, %s, %s, '0')
            """,
            (material_id, depot_id, after_num, tenant_id),
        )
    return after_num


def _create_jsh_voucher_in_tx(
    cur,
    tenant_id: int,
    user_id: int,
    bill_type: str,
    sub_type: str,
    prefix: str,
    organ_id: Optional[int],
    link_number: str,
    link_apply: str,
    remark: str,
    items: List[Dict[str, Any]],
    auto_approve: bool = True,
    delivery_method: str = "",
    express_company: str = "",
    tracking_no: str = "",
) -> Tuple[int, str]:
    """在 jsh_depot_head / jsh_depot_item 中创建真实出入库凭证，并按需直接审核过账更新库存。"""
    bill_no = _next_jsh_bill_no(cur, prefix)
    now = datetime.datetime.now()
    total_abs = sum(abs(_to_float(it.get("all_price"), _to_float(it.get("unit_price")) * _to_float(it.get("qty")))) for it in items)
    signed_total = -round(total_abs, 6) if bill_type == "入库" else round(total_abs, 6)
    status = "1" if auto_approve else "0"

    cur.execute(
        """
        INSERT INTO jsh_depot_head (
          type, sub_type, default_number, number, create_time, oper_time,
          organ_id, creator, total_price, discount, discount_money, discount_last_money,
          change_amount, link_number, link_apply, status, exec_status,
          delivery_method, express_company, tracking_no,
          remark, source, tenant_id, delete_flag, is_valid
        ) VALUES (
          %s, %s, %s, %s, %s, %s,
          %s, %s, %s, 0, 0, %s,
          0, %s, %s, %s, 0,
          %s, %s, %s,
          %s, '0', %s, '0', 0
        )
        """,
        (
            bill_type, sub_type, bill_no, bill_no, now, now,
            organ_id, user_id, signed_total, round(total_abs, 6),
            link_number[:120], link_apply[:120], status,
            delivery_method[:32], express_company[:64], tracking_no[:120],
            remark[:200], tenant_id,
        ),
    )
    header_id = int(cur.lastrowid)

    for it in items:
        mat_id = int(it["material_id"])
        me_id = it.get("material_extend_id")
        if not me_id:
            cur.execute(
                "SELECT id, commodity_unit FROM jsh_material_extend WHERE material_id = %s AND IFNULL(delete_flag,'0')!='1' ORDER BY default_flag DESC, id ASC LIMIT 1",
                (mat_id,),
            )
            me_row = cur.fetchone()
            me_id = int(me_row["id"]) if me_row and me_row.get("id") else None
            unit = it.get("unit") or (me_row.get("commodity_unit") if me_row else "PCS") or "PCS"
        else:
            unit = it.get("unit") or "PCS"
        depot_id = int(it["depot_id"]) if it.get("depot_id") else None
        qty = round(_to_float(it["qty"]), 6)
        unit_price = round(_to_float(it.get("unit_price"), 0.0), 6)
        all_price = round(_to_float(it.get("all_price"), qty * unit_price), 6)
        cur.execute(
            """
            INSERT INTO jsh_depot_item (
              header_id, material_id, material_extend_id, material_unit,
              oper_number, basic_number, unit_price, tax_unit_price, all_price,
              remark, depot_id, tax_rate, tax_money, tax_last_money,
              tenant_id, delete_flag, is_valid
            ) VALUES (
              %s, %s, %s, %s,
              %s, %s, %s, %s, %s,
              %s, %s, 0, 0, %s,
              %s, '0', 0
            )
            """,
            (
                header_id, mat_id, me_id, unit[:32],
                qty, qty, unit_price, unit_price, all_price,
                _clean_str(it.get("remark"))[:200], depot_id, all_price,
                tenant_id,
            ),
        )
        if auto_approve and depot_id:
            delta = qty if bill_type == "入库" else -qty
            _adjust_material_stock(cur, tenant_id, mat_id, depot_id, delta)

    return header_id, bill_no


def ensure_v2_domain_schema_and_menu(force: bool = False) -> None:
    """幂等创建 V2 领域表（请购/采购/销售订单、质检单、委外加工单）、迁移历史订单数据并注册菜单。"""
    global _v2_initialized
    if _v2_initialized and not force:
        return
    with _v2_init_lock:
        if _v2_initialized and not force:
            return
        with _erp_db() as conn:
            with conn.cursor() as cur:
                # 1. 请购单领域主表与明细表
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_purchase_apply` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `apply_no` VARCHAR(64) NOT NULL COMMENT '请购单号',
                      `plan_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '关联生产计划单号',
                      `total_amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '请购金额合计',
                      `audit_status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '审核状态：0未审核 1已审核 4审核不通过',
                      `audit_remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '审核意见/不通过原因',
                      `exec_status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '转采购状态：0未转采购 1部分转采购 2已转采购',
                      `remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
                      `legacy_depot_head_id` BIGINT(20) DEFAULT NULL COMMENT '历史兼容jsh_depot_head主键ID',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_apply_tenant_no` (`tenant_id`, `apply_no`),
                      KEY `idx_apply_legacy` (`legacy_depot_head_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2请购单主表'
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_purchase_apply_item` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `apply_id` BIGINT(20) NOT NULL COMMENT '关联请购单主表ID',
                      `material_id` BIGINT(20) NOT NULL COMMENT '物料ID（关联jsh_material.id）',
                      `material_extend_id` BIGINT(20) DEFAULT NULL COMMENT '物料扩展条码ID',
                      `default_supplier_id` BIGINT(20) DEFAULT NULL COMMENT '快照默认供应商ID',
                      `unit` VARCHAR(32) NOT NULL DEFAULT 'PCS' COMMENT '计量单位',
                      `qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '请购数量',
                      `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '预估采购单价',
                      `amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '行金额合计',
                      `remark` VARCHAR(255) NOT NULL DEFAULT '' COMMENT '明细备注',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      KEY `idx_apply_item_pid` (`apply_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2请购单明细表'
                    """
                )

                # 2. 采购订单领域主表与明细表（内置分批收货跟踪字段）
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_purchase_order` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `po_no` VARCHAR(64) NOT NULL COMMENT '采购单号',
                      `apply_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '关联请购单号',
                      `supplier_id` BIGINT(20) DEFAULT NULL COMMENT '快照供应商ID（关联jsh_supplier.id）',
                      `total_amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '采购金额合计',
                      `purchase_channel` VARCHAR(32) NOT NULL DEFAULT '' COMMENT '购买途径：SUPPLIER供应商直采 ECOMMERCE电商平台采购',
                      `purchase_platform` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '采购平台名称',
                      `external_order_no` VARCHAR(120) NOT NULL DEFAULT '' COMMENT '外部采购订单号',
                      `delivery_method` VARCHAR(32) NOT NULL DEFAULT '' COMMENT '配送方式：EXPRESS快递物流 SELF_DELIVERY供应商送货上门',
                      `express_company` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '物流/快递公司',
                      `tracking_no` VARCHAR(120) NOT NULL DEFAULT '' COMMENT '快递单号',
                      `order_status` VARCHAR(32) NOT NULL DEFAULT 'PENDING_AUDIT' COMMENT '订单状态：PENDING_AUDIT待采购审核/AUDIT_REJECTED采购驳回/PENDING_FINANCE待财务审核/FINANCE_REJECTED财务驳回/WAIT_PURCHASE待采购/PURCHASING采购中/SHIPPED已发货/PARTIAL_IN部分入库/COMPLETED_IN已入库',
                      `audit_remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '审核意见/不通过原因',
                      `remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
                      `legacy_depot_head_id` BIGINT(20) DEFAULT NULL COMMENT '历史兼容jsh_depot_head主键ID',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_po_tenant_no` (`tenant_id`, `po_no`),
                      KEY `idx_po_apply` (`apply_no`),
                      KEY `idx_po_legacy` (`legacy_depot_head_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2采购订单主表（支持分批收货）'
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_purchase_order_item` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `po_id` BIGINT(20) NOT NULL COMMENT '关联采购订单主表ID',
                      `material_id` BIGINT(20) NOT NULL COMMENT '物料ID（关联jsh_material.id）',
                      `material_extend_id` BIGINT(20) DEFAULT NULL COMMENT '物料扩展条码ID',
                      `unit` VARCHAR(32) NOT NULL DEFAULT 'PCS' COMMENT '计量单位',
                      `ordered_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '采购下单数量',
                      `received_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '累计已入库数量（分批收货累加）',
                      `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '采购单价',
                      `amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '行采购金额',
                      `remark` VARCHAR(255) NOT NULL DEFAULT '' COMMENT '明细备注',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      KEY `idx_po_item_pid` (`po_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2采购订单明细表（支持分批收货）'
                    """
                )

                # 3. 销售订单领域主表与明细表
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_sale_order` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `so_no` VARCHAR(64) NOT NULL COMMENT '销售单号',
                      `customer_id` BIGINT(20) DEFAULT NULL COMMENT '客户ID（关联jsh_supplier.id）',
                      `account_id` BIGINT(20) DEFAULT NULL COMMENT '结算账户ID',
                      `total_amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '销售金额合计',
                      `deposit` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '收取订金',
                      `audit_status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '审核状态：0未审核 1已审核 4审核不通过',
                      `audit_remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '审核意见/不通过原因',
                      `exec_status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '执行状态：0待出库 1部分出库 2已出库',
                      `remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
                      `creator_id` BIGINT(20) DEFAULT NULL COMMENT '制单人ID',
                      `legacy_depot_head_id` BIGINT(20) DEFAULT NULL COMMENT '历史兼容jsh_depot_head主键ID',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_so_tenant_no` (`tenant_id`, `so_no`),
                      KEY `idx_so_legacy` (`legacy_depot_head_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2销售订单主表'
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_sale_order_item` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `so_id` BIGINT(20) NOT NULL COMMENT '关联销售订单主表ID',
                      `material_id` BIGINT(20) NOT NULL COMMENT '商品ID（关联jsh_material.id）',
                      `material_extend_id` BIGINT(20) DEFAULT NULL COMMENT '商品扩展条码ID',
                      `unit` VARCHAR(32) NOT NULL DEFAULT '个' COMMENT '计量单位',
                      `ordered_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '销售下单数量',
                      `delivered_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '累计已出库数量',
                      `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '销售单价',
                      `amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '行销售金额',
                      `remark` VARCHAR(255) NOT NULL DEFAULT '' COMMENT '明细备注',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      KEY `idx_so_item_pid` (`so_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2销售订单明细表'
                    """
                )

                # 4. 质检单表（IQC 来料检验 / FQC 成品检验）
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_quality_inspection` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `qc_no` VARCHAR(64) NOT NULL COMMENT '质检单号',
                      `qc_type` VARCHAR(16) NOT NULL DEFAULT 'IQC' COMMENT '检验类型：IQC来料检验 FQC成品检验',
                      `source_bill_type` VARCHAR(32) NOT NULL DEFAULT '' COMMENT '来源单据类型：PURCHASE_IN采购入库 OUTSOURCE委外加工 MANUAL手工检验',
                      `source_bill_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '来源业务单号（入库单号/委外加工单号等）',
                      `material_id` BIGINT(20) NOT NULL COMMENT '检验物料/商品ID',
                      `material_name` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '物料/商品名称快照',
                      `material_spec` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '规格型号快照',
                      `supplier_id` BIGINT(20) DEFAULT NULL COMMENT '供应商/加工厂ID',
                      `supplier_name` VARCHAR(120) NOT NULL DEFAULT '' COMMENT '供应商/加工厂名称快照',
                      `depot_id` BIGINT(20) DEFAULT NULL COMMENT '目标入库仓库ID',
                      `inspect_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '送检数量',
                      `qualified_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '合格数量',
                      `unqualified_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '不合格数量',
                      `defect_reason` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '不良现象/不合格原因',
                      `disposition` VARCHAR(32) NOT NULL DEFAULT 'PENDING' COMMENT '处置结论：PENDING待判定 ACCEPT合格入库 CONCESSION让步接收 REJECT拒收退货 REWORK返工',
                      `status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '质检状态：0待检 1已判定 2已执行入库/退货',
                      `result_in_bill_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '合格生成入库单号',
                      `result_return_bill_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '不合格生成退货单号',
                      `inspector` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '检验员',
                      `remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_qc_tenant_no` (`tenant_id`, `qc_no`),
                      KEY `idx_qc_source` (`source_bill_no`),
                      KEY `idx_qc_type_status` (`tenant_id`, `qc_type`, `status`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2质检单表（IQC来料检验/FQC成品检验）'
                    """
                )

                # 5. 委外加工单主表与发料明细表
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_outsource_order` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `wo_no` VARCHAR(64) NOT NULL COMMENT '委外加工单号',
                      `bom_id` BIGINT(20) DEFAULT NULL COMMENT '关联BOM表ID',
                      `bom_name` VARCHAR(200) NOT NULL DEFAULT '' COMMENT 'BOM名称快照',
                      `plan_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '关联生产计划单号',
                      `vendor_id` BIGINT(20) DEFAULT NULL COMMENT '委外加工厂/贴片厂ID（关联jsh_supplier.id）',
                      `vendor_name` VARCHAR(120) NOT NULL DEFAULT '' COMMENT '委外加工厂名称快照',
                      `product_material_id` BIGINT(20) DEFAULT NULL COMMENT '关联成品物料ID（由BOM绑定自动带出，关联jsh_material.id）',
                      `product_name` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '关联成品名称快照',
                      `plan_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '计划委外加工套数',
                      `completed_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '累计已完工入库套数',
                      `bom_unit_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '单套BOM原料成本快照',
                      `total_process_fee` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '累计批次委外加工费（完工入库时按批次报价录入）',
                      `issue_bill_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '关联发料出库单号',
                      `complete_bill_nos` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '关联完工入库单号集合（逗号分隔）',
                      `return_bill_nos` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '关联退料入库单号集合（逗号分隔）',
                      `status` VARCHAR(24) NOT NULL DEFAULT 'DRAFT' COMMENT '状态：DRAFT待发料 ISSUED加工中 PARTIAL_DONE部分完工 COMPLETED已完工 CLOSED强制结案',
                      `remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_wo_tenant_no` (`tenant_id`, `wo_no`),
                      KEY `idx_wo_status` (`tenant_id`, `status`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2委外加工单主表（SMT贴片/委外代工）'
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_outsource_material` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `outsource_id` BIGINT(20) NOT NULL COMMENT '关联委外加工单主表ID',
                      `material_id` BIGINT(20) NOT NULL COMMENT '原材料ID（关联jsh_material.id）',
                      `material_name` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '原材料名称快照',
                      `material_spec` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '规格型号快照',
                      `unit` VARCHAR(32) NOT NULL DEFAULT 'PCS' COMMENT '计量单位',
                      `unit_qty` DECIMAL(18,6) NOT NULL DEFAULT 1.000000 COMMENT '单套用量',
                      `required_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '应发总数量',
                      `issued_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '累计已发料数量',
                      `returned_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '累计已退料数量',
                      `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000 COMMENT '原料单价快照',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      KEY `idx_wo_mat_pid` (`outsource_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2委外加工单原料发料明细表'
                    """
                )

                # 5.0.5 V2 仓库未知快递/包裹直接上架暂存表
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_unknown_parcel` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `parcel_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '未知包裹登记单号（BG前缀）',
                      `tracking_no` VARCHAR(120) NOT NULL DEFAULT '' COMMENT '快递单号/运单号',
                      `express_company` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '快递公司名称',
                      `package_desc` TEXT COMMENT '包裹外观/特征/富文本描述',
                      `package_qty` DECIMAL(18,4) NOT NULL DEFAULT 1.0000 COMMENT '包裹件数',
                      `depot_id` BIGINT(20) DEFAULT NULL COMMENT '存放仓库ID（关联jsh_depot.id）',
                      `depot_name` VARCHAR(120) NOT NULL DEFAULT '' COMMENT '存放仓库名称快照',
                      `location_code` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '上架货架位编码',
                      `status` VARCHAR(32) NOT NULL DEFAULT 'ON_SHELF' COMMENT '状态：ON_SHELF在架待认领 / CLAIMED已认领入库 / RETURNED已退回处理',
                      `claimed_material_name` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '认领后确认的商品/物料名称',
                      `claimed_bill_no` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '认领后关联的正式入库单号',
                      `remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注说明',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_unknown_parcel_no` (`parcel_no`),
                      KEY `idx_unknown_parcel_tenant_status` (`tenant_id`, `status`, `is_valid`),
                      KEY `idx_unknown_parcel_loc` (`tenant_id`, `location_code`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='仓库未知快递/包裹直接上架暂存表'
                    """
                )
                # 幂等将已有 erp_unknown_parcel.package_desc 升级为 TEXT 以支持富文本描述
                cur.execute(
                    """
                    SELECT DATA_TYPE FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'erp_unknown_parcel' AND COLUMN_NAME = 'package_desc'
                    """
                )
                pd_col = cur.fetchone() or {}
                if str(pd_col.get("DATA_TYPE") or "").lower() != "text":
                    cur.execute(
                        """
                        ALTER TABLE `erp_unknown_parcel`
                        MODIFY COLUMN `package_desc` TEXT COMMENT '包裹外观/特征/富文本描述'
                        """
                    )

                # 5.1 幂等清理委外加工单非生产边界冗余字段（output_type / process_unit_fee / raw_depot_id / finished_depot_id）
                for drop_col in ("output_type", "process_unit_fee", "raw_depot_id", "finished_depot_id"):
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'erp_outsource_order' AND COLUMN_NAME = %s
                        """,
                        (drop_col,),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                        cur.execute(f"ALTER TABLE `erp_outsource_order` DROP COLUMN `{drop_col}`")

                # 5.1.5 方案B扩展列：为 V2 采购订单表幂等补齐 supplier_name 冗余快照列
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'erp_purchase_order' AND COLUMN_NAME = 'supplier_name'
                    """
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        """
                        ALTER TABLE `erp_purchase_order`
                        ADD COLUMN `supplier_name` VARCHAR(120) NOT NULL DEFAULT ''
                        COMMENT '供应商名称冗余快照' AFTER `supplier_id`
                        """
                    )
                cur.execute(
                    """
                    UPDATE erp_purchase_order po
                    JOIN jsh_supplier s ON s.id = po.supplier_id
                    SET po.supplier_name = LEFT(IFNULL(s.supplier, ''), 120)
                    WHERE po.supplier_id IS NOT NULL AND IFNULL(po.supplier_name, '') = ''
                    """
                )

                # 5.1.5a 为 jsh_depot_item 幂等补齐 shelf_location 列，精准记录每条入库明细的上架货架位以保证换架守恒
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_depot_item' AND COLUMN_NAME = 'shelf_location'
                    """
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        """
                        ALTER TABLE `jsh_depot_item`
                        ADD COLUMN `shelf_location` VARCHAR(64) NOT NULL DEFAULT ''
                        COMMENT '上架货架位编码' AFTER `depot_id`
                        """
                    )

                # 5.1.5b 全库统一审计与软失效字段兜底巡检（确保全库每张表均包含 5 个标准审计字段及中文注释）
                cur.execute(
                    """
                    SELECT TABLE_NAME FROM information_schema.TABLES
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE'
                    """
                )
                _all_tbls = [r["TABLE_NAME"] for r in (cur.fetchall() or [])]
                _audit_defs = [
                    ("create_time", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间'"),
                    ("update_time", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间'"),
                    ("create_user", "VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人'"),
                    ("update_user", "VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人'"),
                    ("is_valid", "TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效'"),
                ]
                for _tname in _all_tbls:
                    cur.execute(
                        "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                        (_tname,),
                    )
                    _existing_cols = {str(c["COLUMN_NAME"]).lower() for c in (cur.fetchall() or [])}
                    _alter_parts = [f"ADD COLUMN `{col}` {defn}" for col, defn in _audit_defs if col not in _existing_cols]
                    if _alter_parts:
                        try:
                            cur.execute(f"ALTER TABLE `{_tname}` " + ", ".join(_alter_parts))
                        except Exception:
                            for col, defn in _audit_defs:
                                if col not in _existing_cols:
                                    try:
                                        cur.execute(f"ALTER TABLE `{_tname}` ADD COLUMN `{col}` {defn}")
                                    except Exception:
                                        pass

                # 5.1.5c 合作伙伴类型字段（jsh_supplier.partner_role）幂等扩展
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_supplier' AND COLUMN_NAME = 'partner_role'
                    """
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        """
                        ALTER TABLE `jsh_supplier`
                        ADD COLUMN `partner_role` VARCHAR(64) NOT NULL DEFAULT '供应商'
                        COMMENT '合作伙伴类型（供应商/工厂/分销商/代理商/代工厂等可配置）' AFTER `type`
                        """
                    )
                cur.execute(
                    """
                    UPDATE jsh_supplier
                    SET partner_role = '供应商'
                    WHERE type = '供应商' AND TRIM(IFNULL(partner_role, '')) = ''
                    """
                )

                # 5.1.6 V2 仓库货架/仓位主数据表 & 仓库编码 depot_code 幂等扩展
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_depot' AND COLUMN_NAME = 'depot_code'
                    """
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        """
                        ALTER TABLE `jsh_depot`
                        ADD COLUMN `depot_code` VARCHAR(32) NOT NULL DEFAULT ''
                        COMMENT '仓库编码（如R01/S01/F01/G01，自动作为货架编码前缀）' AFTER `name`
                        """
                    )
                # 幂等为尚未设置编码的现有仓库自动分配规范仓库编码（按仓库类型分组递增）
                cur.execute(
                    """
                    SELECT id, tenant_id, COALESCE(depot_type, 'GENERAL') AS depot_type, TRIM(IFNULL(depot_code, '')) AS depot_code
                    FROM jsh_depot
                    WHERE IFNULL(delete_flag, '0') != '1'
                    ORDER BY tenant_id ASC, id ASC
                    """
                )
                all_deps = cur.fetchall() or []
                prefix_by_type = {"RAW": "R", "SEMI": "S", "FINISHED": "F", "PLATFORM": "P", "GENERAL": "G"}
                used_codes = {(int(r.get("tenant_id") or 63), r["depot_code"].upper()) for r in all_deps if r.get("depot_code")}
                for r in all_deps:
                    if r.get("depot_code"):
                        continue
                    tid = int(r.get("tenant_id") or 63)
                    pfx = prefix_by_type.get(str(r.get("depot_type") or "GENERAL").upper(), "G")
                    idx = 1
                    while True:
                        cand = f"{pfx}{idx:02d}"
                        if (tid, cand) not in used_codes:
                            used_codes.add((tid, cand))
                            cur.execute("UPDATE jsh_depot SET depot_code = %s WHERE id = %s", (cand, int(r["id"])))
                            break
                        idx += 1

                # 幂等补充 erp_purchase_apply_item 最小采购包装快照字段（pack_qty / pack_unit / pack_count / net_shortage_qty）
                for col_name, col_def in (
                    ("pack_qty", "DECIMAL(18,4) NOT NULL DEFAULT 1.0000 COMMENT '最小采购包装量(MPQ)'"),
                    ("pack_unit", "VARCHAR(32) NOT NULL DEFAULT '个' COMMENT '采购包装单位'"),
                    ("pack_count", "INT(11) NOT NULL DEFAULT 0 COMMENT '请购包装件数'"),
                    ("net_shortage_qty", "DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '原净缺口数量'"),
                ):
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'erp_purchase_apply_item' AND COLUMN_NAME = %s
                        """,
                        (col_name,),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                        cur.execute(f"ALTER TABLE `erp_purchase_apply_item` ADD COLUMN `{col_name}` {col_def}")

                # 幂等补充 erp_outsource_order.paid_process_fee（区分应付加工费 total_process_fee 与累计已付 paid_process_fee）
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'erp_outsource_order' AND COLUMN_NAME = 'paid_process_fee'
                    """
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        """
                        ALTER TABLE `erp_outsource_order`
                        ADD COLUMN `paid_process_fee` DECIMAL(18,6) NOT NULL DEFAULT 0.000000
                        COMMENT '累计已付加工费(元)' AFTER `total_process_fee`
                        """
                    )

                # 幂等预置标准「库区」字典（jsh_platform_config.depot_zone_list）
                cur.execute("SELECT COUNT(*) AS cnt FROM jsh_platform_config WHERE platform_key = 'depot_zone_list'")
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        "INSERT INTO jsh_platform_config (platform_key, platform_key_info, platform_value, is_valid) VALUES (%s, %s, %s, 0)",
                        ("depot_zone_list", "仓库库区", "电子料区,贴片料区,结构包材区,半成品区,成品区,待检区,不良品区,通用区"),
                    )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_depot_location` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `depot_id` BIGINT(20) NOT NULL COMMENT '所属仓库ID（关联jsh_depot.id）',
                      `location_code` VARCHAR(64) NOT NULL COMMENT '货架/仓位编码（同仓库唯一，如 R-A01-1-01）',
                      `zone` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '所属库区（如电子料区/贴片区/成品区）',
                      `rack_no` VARCHAR(32) NOT NULL DEFAULT '' COMMENT '货架编号（如A01）',
                      `level_no` VARCHAR(16) NOT NULL DEFAULT '' COMMENT '层号（如1/2/3）',
                      `slot_no` VARCHAR(16) NOT NULL DEFAULT '' COMMENT '位号（如01/02）',
                      `usage_type` VARCHAR(24) NOT NULL DEFAULT 'NORMAL' COMMENT '货架用途：NORMAL常规储位 RECEIVING待检暂存 DEFECTIVE不良品位',
                      `enabled` TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用：1启用 0停用',
                      `remark` VARCHAR(255) NOT NULL DEFAULT '' COMMENT '备注说明',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_loc_tenant_depot_code` (`tenant_id`, `depot_id`, `location_code`),
                      KEY `idx_loc_depot_enabled` (`tenant_id`, `depot_id`, `enabled`, `is_valid`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='V2仓库货架/仓位主数据表'
                    """
                )
                # 幂等回填已有物料的非空货架位到 erp_depot_location，避免历史货架不可选
                cur.execute(
                    """
                    SELECT DISTINCT m.tenant_id, TRIM(m.position) AS pos,
                           COALESCE(
                             (SELECT cs.depot_id FROM jsh_material_current_stock cs
                              WHERE cs.tenant_id = m.tenant_id AND cs.material_id = m.id AND IFNULL(cs.delete_flag,'0')!='1'
                              ORDER BY cs.current_number DESC LIMIT 1),
                             (SELECT d.id FROM jsh_depot d
                              WHERE d.tenant_id = m.tenant_id AND IFNULL(d.delete_flag,'0')!='1' AND IFNULL(d.depot_type,'GENERAL') != 'PLATFORM'
                              ORDER BY CASE WHEN d.depot_type='RAW' THEN 0 WHEN d.is_default=1 THEN 1 ELSE 2 END, d.id ASC LIMIT 1)
                           ) AS depot_id
                    FROM jsh_material m
                    WHERE IFNULL(m.delete_flag,'0') != '1' AND m.position IS NOT NULL AND TRIM(m.position) != ''
                    """
                )
                for mloc in cur.fetchall() or []:
                    if mloc.get("depot_id") and mloc.get("pos"):
                        tid = int(mloc["tenant_id"] or 63)
                        did = int(mloc["depot_id"])
                        for raw_code in str(mloc["pos"]).replace("，", ",").split(","):
                            single_code = raw_code.strip()[:64]
                            if not single_code or "," in single_code:
                                continue
                            # 若该货架编码已在当前租户任一仓库中存在，不再跨仓重复回填到默认库区
                            cur.execute(
                                "SELECT 1 FROM erp_depot_location WHERE tenant_id = %s AND location_code = %s AND is_valid = 0 LIMIT 1",
                                (tid, single_code),
                            )
                            if cur.fetchone():
                                continue
                            cur.execute(
                                """
                                INSERT IGNORE INTO erp_depot_location (tenant_id, depot_id, location_code, zone, usage_type, enabled, remark, create_user, update_user, is_valid)
                                VALUES (%s, %s, %s, '默认库区', 'NORMAL', 1, '历史物料货架自动迁移', 'system', 'system', 0)
                                """,
                                (tid, did, single_code),
                            )
                # 幂等软失效历史因多货架逗号拼接误迁移产生的脏货架记录（location_code 含逗号）
                cur.execute(
                    """
                    UPDATE erp_depot_location
                    SET is_valid = 1, enabled = 0, update_user = 'system'
                    WHERE is_valid = 0 AND (location_code LIKE '%,%' OR location_code LIKE '%，%')
                    """
                )
                # 7. 货架库存明细表（支持一物多货架拆行上架与按货架精准找货）
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `erp_material_location_stock` (
                      `id` BIGINT(20) NOT NULL AUTO_INCREMENT COMMENT '主键ID',
                      `tenant_id` BIGINT(20) NOT NULL DEFAULT 63 COMMENT '租户ID',
                      `depot_id` BIGINT(20) NOT NULL COMMENT '所属仓库ID（关联jsh_depot.id）',
                      `material_id` BIGINT(20) NOT NULL COMMENT '商品ID（关联jsh_material.id）',
                      `material_extend_id` BIGINT(20) NOT NULL DEFAULT 0 COMMENT 'SKU条码ID（关联jsh_material_extend.id，0表示主商品）',
                      `bar_code` VARCHAR(64) NOT NULL DEFAULT '' COMMENT 'SKU条码',
                      `location_code` VARCHAR(64) NOT NULL COMMENT '货架编码（如F01-A01-1-01）',
                      `qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000 COMMENT '该货架位当前存放数量',
                      `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                      `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                      `create_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                      `update_user` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                      `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_mls_unique` (`tenant_id`, `depot_id`, `material_id`, `material_extend_id`, `location_code`),
                      KEY `idx_mls_mat` (`tenant_id`, `material_id`),
                      KEY `idx_mls_loc` (`tenant_id`, `depot_id`, `location_code`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='货架位物料存放明细表（支持一物多货架）'
                    """
                )

                v2_extra_cols = (
                    ("erp_purchase_apply", "creator_id", "BIGINT(20) DEFAULT NULL COMMENT '制单人ID'"),
                    ("erp_purchase_apply", "file_name", "VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '附件文件路径'"),
                    ("erp_purchase_apply", "settlement_type", "VARCHAR(24) NOT NULL DEFAULT 'PREPAY' COMMENT '结算方式：PREPAY先款后货 CREDIT货到月结'"),
                    ("erp_purchase_order", "creator_id", "BIGINT(20) DEFAULT NULL COMMENT '制单人ID'"),
                    ("erp_purchase_order", "file_name", "VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '附件文件路径'"),
                    ("erp_purchase_order", "account_id", "BIGINT(20) DEFAULT NULL COMMENT '结算账户ID'"),
                    ("erp_purchase_order", "settlement_type", "VARCHAR(24) NOT NULL DEFAULT 'PREPAY' COMMENT '结算方式：PREPAY先款后货 CREDIT货到月结'"),
                    ("erp_purchase_order", "paid_amount", "DECIMAL(24,6) NOT NULL DEFAULT 0.000000 COMMENT '采购订单累计已付金额'"),
                    ("erp_purchase_order", "order_status", "VARCHAR(32) NOT NULL DEFAULT 'PENDING_AUDIT' COMMENT '订单状态：PENDING_AUDIT待采购审核/AUDIT_REJECTED采购驳回/PENDING_FINANCE待财务审核/FINANCE_REJECTED财务驳回/WAIT_PURCHASE待采购/PURCHASING采购中/SHIPPED已发货/PARTIAL_IN部分入库/COMPLETED_IN已入库'"),
                    ("erp_purchase_order", "finance_remark", "VARCHAR(500) NOT NULL DEFAULT '' COMMENT '财务审核/驳回备注'"),
                    ("jsh_account_item", "po_id", "BIGINT(20) DEFAULT NULL COMMENT '关联采购订单ID（订单应付核销）'"),
                    ("erp_sale_order", "creator_id", "BIGINT(20) DEFAULT NULL COMMENT '制单人ID'"),
                    ("erp_sale_order", "account_id", "BIGINT(20) DEFAULT NULL COMMENT '结算账户ID'"),
                    ("jsh_material_extend", "sku_img", "VARCHAR(500) NOT NULL DEFAULT '' COMMENT 'SKU规格图片路径'"),
                    ("erp_outsource_material", "item_scope", "VARCHAR(16) NOT NULL DEFAULT 'SHARED' COMMENT '物料归属：SHARED通用物料 EXCLUSIVE本品专属'"),
                )
                for v_tbl, v_col, v_ddl in v2_extra_cols:
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
                        """,
                        (v_tbl, v_col),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                        cur.execute(f"ALTER TABLE `{v_tbl}` ADD COLUMN `{v_col}` {v_ddl}")

                # 采购订单状态机三合一迁移：由 (audit_status, finance_status, exec_status) 零丢失回填至单一 order_status，再删除旧三列
                cur.execute(
                    """
                    SELECT COLUMN_NAME FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'erp_purchase_order'
                      AND COLUMN_NAME IN ('audit_status', 'finance_status', 'exec_status')
                    """
                )
                old_po_st_cols = {r["COLUMN_NAME"] for r in (cur.fetchall() or [])}
                if old_po_st_cols:
                    has_a = "audit_status" in old_po_st_cols
                    has_f = "finance_status" in old_po_st_cols
                    has_e = "exec_status" in old_po_st_cols
                    a_expr = "IFNULL(audit_status, 0)" if has_a else "0"
                    f_expr = "IFNULL(finance_status, 0)" if has_f else "0"
                    e_expr = "IFNULL(exec_status, 0)" if has_e else "0"
                    cur.execute(
                        f"""
                        UPDATE erp_purchase_order
                        SET order_status = CASE
                          WHEN {e_expr} = 2 THEN 'COMPLETED_IN'
                          WHEN {e_expr} = 4 THEN 'PARTIAL_IN'
                          WHEN {e_expr} = 3 THEN 'SHIPPED'
                          WHEN {e_expr} = 1 THEN 'PURCHASING'
                          WHEN {f_expr} = 4 THEN 'FINANCE_REJECTED'
                          WHEN {a_expr} = 4 THEN 'AUDIT_REJECTED'
                          WHEN {a_expr} = 1 AND {f_expr} = 1 THEN 'WAIT_PURCHASE'
                          WHEN {a_expr} = 1 AND {f_expr} = 0 THEN 'PENDING_FINANCE'
                          ELSE 'PENDING_AUDIT'
                        END
                        WHERE IFNULL(order_status, '') IN ('', 'PENDING_AUDIT')
                        """
                    )
                    for oc in ("audit_status", "finance_status", "exec_status"):
                        if oc in old_po_st_cols:
                            cur.execute(f"ALTER TABLE `erp_purchase_order` DROP COLUMN `{oc}`")

                # 清理已确认废弃的 V2 销售订单冗余字段（幂等检查后移除）
                v2_drop_cols = (
                    ("erp_sale_order", "sales_man"),
                    ("erp_sale_order", "discount"),
                    ("erp_sale_order", "discount_money"),
                    ("erp_sale_order", "discount_last_money"),
                    ("erp_sale_order", "file_name"),
                    ("erp_sale_order_item", "tax_rate"),
                    ("erp_sale_order_item", "tax_money"),
                    ("erp_sale_order_item", "tax_last_money"),
                    ("jsh_supplier", "begin_need_pay"),
                    ("jsh_supplier", "fax"),
                    ("jsh_supplier", "tax_rate"),
                    ("jsh_supplier", "sort"),
                )
                for d_tbl, d_col in v2_drop_cols:
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
                        """,
                        (d_tbl, d_col),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                        cur.execute(f"ALTER TABLE `{d_tbl}` DROP COLUMN `{d_col}`")

                # 5.2 幂等刷新全库缺失/过时的表与字段中文 COMMENT（去「单据」化，不改变列类型与默认值）
                _sync_v2_column_comments_in_tx(cur)

                # 6. 幂等迁移历史订单数据（仅增量导入尚未迁移的记录，保留 jsh_depot_head 原样不动）
                _backfill_legacy_orders_in_tx(cur)

                # 7. 幂等注册新菜单：生产管理 -> 委外加工单、质检管理
                _ensure_v2_menus_in_tx(cur)
                _reconcile_shelf_stock_in_tx(cur)
                # 8. 幂等校准历史生产计划状态（已关联委外单的自动同步 IN_PROGRESS / COMPLETED）
                cur.execute(
                    """
                    SELECT DISTINCT tenant_id, plan_no FROM erp_outsource_order
                    WHERE is_valid = 0 AND IFNULL(plan_no, '') != ''
                    """
                )
                for p_row in (cur.fetchall() or []):
                    _sync_production_plan_status_in_tx(cur, int(p_row["tenant_id"]), _clean_str(p_row["plan_no"]), "system")
                # 9. 幂等自动关联快递单号一致的未知包裹与采购订单
                cur.execute(
                    """
                    SELECT id, tenant_id, tracking_no FROM erp_unknown_parcel
                    WHERE is_valid = 0 AND TRIM(IFNULL(tracking_no, '')) != '' AND TRIM(IFNULL(claimed_bill_no, '')) = ''
                    """
                )
                for up_row in (cur.fetchall() or []):
                    _auto_match_parcel_to_po_in_tx(
                        cur, int(up_row["tenant_id"]), int(up_row["id"]), _clean_str(up_row["tracking_no"]), "system"
                    )

            conn.commit()
        _v2_initialized = True


_TABLE_COMMENT_UPDATES: Tuple[Tuple[str, str], ...] = (
    ("jsh_depot_head", "仓储出入库凭证主表（采购入库/退货、销售出库/退货、领料/完工、调拨、组装）"),
    ("jsh_depot_item", "仓储出入库凭证明细表"),
    ("jsh_sequence", "业务单号序列表"),
)

_COLUMN_COMMENT_UPDATES: Tuple[Tuple[str, str, str], ...] = (
    # 1) 补齐空备注主键列
    ("jsh_material_attribute", "id", "主键ID"),
    ("jsh_platform_config", "id", "主键ID"),
    # 2) 更新重构后含义变化的业务字段备注（彻底去「单据」化）
    ("jsh_depot", "depot_type", "仓库类型：RAW原材料仓 SEMI半成品仓 FINISHED成品仓 PLATFORM第三方平台仓 GENERAL通用仓"),
    ("jsh_depot_head", "type", "出入库方向：入库 / 出库（订单类已彻底迁出至V2独立领域表）"),
    ("jsh_depot_head", "sub_type", "仓储凭证子类型：采购 / 采购退货 / 销售 / 销售退货 / 其它 / 调拨 / 组装 / 拆卸"),
    ("jsh_depot_head", "number", "仓储凭证业务单号（入库单号/出库单号/退货单号/调拨单号/组装单号）"),
    ("jsh_depot_head", "oper_time", "业务发生时间（默认与创建时间一致，新增页已隐藏手工修改）"),
    ("jsh_depot_head", "organ_id", "往来单位ID（供应商或客户，关联jsh_supplier.id）"),
    ("jsh_depot_head", "status", "审核状态：0未审核 1已审核 4审核不通过 9审核中"),
    ("jsh_depot_head", "link_number", "关联上游业务单号（采购入库关联采购单号、采购退货关联入库单号、销售出库关联销售单号）"),
    ("jsh_depot_head", "link_apply", "关联请购单号"),
    ("jsh_depot_head", "source", "录入来源：0-PC端 1-移动端"),
    ("jsh_material", "position", "实体仓位货架编码（如 R-A01-2-05，用于扫码上架与备料秒找实物）"),
    ("erp_outsource_order", "product_material_id", "关联成品物料ID（由BOM绑定自动带出，关联jsh_material.id）"),
    ("erp_outsource_order", "product_name", "关联成品名称快照"),
    ("erp_outsource_order", "total_process_fee", "累计批次委外加工费（完工入库时按批次报价录入）"),
    ("erp_quality_inspection", "source_bill_type", "来源业务类型：PURCHASE_IN采购入库 OUTSOURCE委外加工 MANUAL手工检验"),
    ("erp_quality_inspection", "source_bill_no", "来源业务单号（入库单号/委外加工单号等）"),
    ("cs_erp_production_plan", "apply_bill_no", "关联请购单号（对应erp_purchase_apply.apply_no）"),
    # 3) 标注 jsh_depot_head 原生兼容保留字段（MyBatis强绑定，不物理删列）
    ("jsh_depot_head", "default_number", "初始业务单号【原生兼容保留，与number保持一致】"),
    ("jsh_depot_head", "back_amount", "找零金额【零售原生兼容保留，B2B流程不使用】"),
    ("jsh_depot_head", "pay_type", "付款类型【零售原生兼容保留，B2B流程不使用】"),
    ("jsh_depot_head", "bill_type", "凭证归属标识【原生兼容保留】"),
    ("jsh_depot_head", "account_id_list", "多账户ID列表【原生兼容保留，表单已精简】"),
    ("jsh_depot_head", "account_money_list", "多账户金额列表【原生兼容保留，表单已精简】"),
    ("jsh_depot_head", "discount", "整单优惠率(%)【原生兼容保留，采购表单已精简】"),
    ("jsh_depot_head", "discount_money", "整单优惠金额【原生兼容保留，采购表单已精简】"),
    ("jsh_depot_head", "discount_last_money", "优惠后金额【原生兼容保留】"),
    ("jsh_depot_head", "other_money", "其它费用合计【原生兼容保留，采购表单已精简】"),
    ("jsh_depot_head", "last_deposit", "剩余订金【原生兼容保留】"),
    ("jsh_depot_head", "purchase_status", "旧版采购状态【原生兼容保留，已由exec_status替代】"),
)


def _sync_v2_column_comments_in_tx(cur) -> None:
    """幂等刷新重构涉及表及空备注列的中文 COMMENT，严格保留原有列类型、空值约束与默认值。"""
    for tbl_name, target_tcmt in _TABLE_COMMENT_UPDATES:
        cur.execute(
            "SELECT TABLE_COMMENT FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s LIMIT 1",
            (tbl_name,),
        )
        trow = cur.fetchone()
        if trow and (trow.get("TABLE_COMMENT") or "").strip() != target_tcmt:
            safe_tcmt = target_tcmt.replace("'", "''")
            cur.execute(f"ALTER TABLE `{tbl_name}` COMMENT = '{safe_tcmt}'")

    for tbl_name, col_name, target_cmt in _COLUMN_COMMENT_UPDATES:
        cur.execute(
            """
            SELECT COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, COLUMN_COMMENT
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
            LIMIT 1
            """,
            (tbl_name, col_name),
        )
        crow = cur.fetchone()
        if not crow or (crow.get("COLUMN_COMMENT") or "").strip() == target_cmt:
            continue
        ctype = crow["COLUMN_TYPE"]
        null_sql = "NULL" if crow["IS_NULLABLE"] == "YES" else "NOT NULL"
        extra = (crow.get("EXTRA") or "").strip()
        default_val = crow.get("COLUMN_DEFAULT")
        default_sql = ""
        if default_val is not None:
            raw_d = str(default_val).strip()
            upper_d = raw_d.upper()
            if upper_d == "NULL":
                if crow["IS_NULLABLE"] == "YES" and "auto_increment" not in extra.lower():
                    default_sql = "DEFAULT NULL"
            elif upper_d.startswith("CURRENT_TIMESTAMP") or "DEFAULT_GENERATED" in extra.upper() or upper_d.startswith("B'"):
                default_sql = f"DEFAULT {raw_d}"
            elif len(raw_d) >= 2 and raw_d.startswith("'") and raw_d.endswith("'"):
                default_sql = f"DEFAULT {raw_d}"
            else:
                esc_d = raw_d.replace("\\", "\\\\").replace("'", "''")
                default_sql = f"DEFAULT '{esc_d}'"
        elif crow["IS_NULLABLE"] == "YES" and "auto_increment" not in extra.lower():
            default_sql = "DEFAULT NULL"
        extra_parts = []
        if "auto_increment" in extra.lower():
            extra_parts.append("AUTO_INCREMENT")
        if "on update current_timestamp" in extra.lower():
            extra_parts.append("ON UPDATE CURRENT_TIMESTAMP")
        safe_cmt = target_cmt.replace("'", "''")
        parts = [f"ALTER TABLE `{tbl_name}` MODIFY COLUMN `{col_name}` {ctype} {null_sql}"]
        if default_sql:
            parts.append(default_sql)
        if extra_parts:
            parts.append(" ".join(extra_parts))
        parts.append(f"COMMENT '{safe_cmt}'")
        cur.execute(" ".join(parts))


def _backfill_legacy_orders_in_tx(cur) -> None:
    """将 jsh_depot_head 中历史请购单、采购订单、销售订单幂等同步到 V2 独立领域表。"""
    # 1) 请购单
    cur.execute(
        """
        INSERT IGNORE INTO erp_purchase_apply (
          tenant_id, apply_no, total_amount, audit_status, audit_remark, exec_status,
          remark, legacy_depot_head_id, create_time, create_user, is_valid
        )
        SELECT
          IFNULL(dh.tenant_id, 63), dh.number, ABS(IFNULL(dh.total_price, 0)),
          CASE WHEN dh.status = '4' THEN 4 WHEN dh.status IN ('1','2','3') THEN 1 ELSE 0 END,
          IFNULL(dh.audit_remark, ''),
          IFNULL(dh.exec_status, 0),
          LEFT(IFNULL(dh.remark, ''), 500),
          dh.id,
          IFNULL(dh.create_time, NOW()),
          IFNULL(u.username, ''),
          CASE WHEN IFNULL(dh.delete_flag, '0') = '1' OR IFNULL(dh.is_valid, 0) = 1 THEN 1 ELSE 0 END
        FROM jsh_depot_head dh
        LEFT JOIN jsh_user u ON u.id = dh.creator
        WHERE dh.type = '其它' AND dh.sub_type = '请购单'
        """
    )
    # 同步请购单明细（仅对尚未写入明细的请购单）
    cur.execute(
        """
        INSERT INTO erp_purchase_apply_item (
          tenant_id, apply_id, material_id, material_extend_id, default_supplier_id,
          unit, qty, unit_price, amount, remark, is_valid
        )
        SELECT
          pa.tenant_id, pa.id, di.material_id, di.material_extend_id, m.default_supplier_id,
          IFNULL(NULLIF(di.material_unit, ''), 'PCS'),
          IFNULL(di.oper_number, 0),
          IFNULL(di.unit_price, 0),
          ABS(IFNULL(di.all_price, 0)),
          LEFT(IFNULL(di.remark, ''), 255),
          CASE WHEN IFNULL(di.delete_flag, '0') = '1' THEN 1 ELSE 0 END
        FROM erp_purchase_apply pa
        JOIN jsh_depot_item di ON di.header_id = pa.legacy_depot_head_id
        LEFT JOIN jsh_material m ON m.id = di.material_id
        WHERE pa.legacy_depot_head_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM erp_purchase_apply_item x WHERE x.apply_id = pa.id)
        """
    )

    # 2) 采购订单
    cur.execute(
        """
        INSERT IGNORE INTO erp_purchase_order (
          tenant_id, po_no, apply_no, supplier_id, total_amount,
          purchase_channel, purchase_platform, external_order_no,
          delivery_method, express_company, tracking_no,
          order_status, audit_remark,
          remark, legacy_depot_head_id, create_time, create_user, is_valid
        )
        SELECT
          IFNULL(dh.tenant_id, 63), dh.number, IFNULL(dh.link_apply, ''), dh.organ_id, ABS(IFNULL(dh.total_price, 0)),
          IFNULL(dh.purchase_channel, ''), IFNULL(dh.purchase_platform, ''), IFNULL(dh.external_order_no, ''),
          IFNULL(dh.delivery_method, ''), IFNULL(dh.express_company, ''), IFNULL(dh.tracking_no, ''),
          CASE
            WHEN IFNULL(dh.exec_status, 0) = 2 THEN 'COMPLETED_IN'
            WHEN IFNULL(dh.exec_status, 0) = 4 THEN 'PARTIAL_IN'
            WHEN IFNULL(dh.exec_status, 0) = 3 THEN 'SHIPPED'
            WHEN IFNULL(dh.exec_status, 0) = 1 THEN 'PURCHASING'
            WHEN dh.status = '4' THEN 'AUDIT_REJECTED'
            WHEN dh.status IN ('1','2','3') THEN 'WAIT_PURCHASE'
            ELSE 'PENDING_AUDIT'
          END,
          IFNULL(dh.audit_remark, ''),
          LEFT(IFNULL(dh.remark, ''), 500),
          dh.id,
          IFNULL(dh.create_time, NOW()),
          IFNULL(u.username, ''),
          CASE WHEN IFNULL(dh.delete_flag, '0') = '1' OR IFNULL(dh.is_valid, 0) = 1 THEN 1 ELSE 0 END
        FROM jsh_depot_head dh
        LEFT JOIN jsh_user u ON u.id = dh.creator
        WHERE dh.type = '其它' AND dh.sub_type = '采购订单'
        """
    )
    # 方案 B：V2 领域表已成为唯一事实源，仅对尚未补齐 creator_id / file_name 的历史迁移行做一次性无覆盖回填
    cur.execute(
        """
        UPDATE erp_purchase_apply pa
        JOIN jsh_depot_head dh ON dh.id = pa.legacy_depot_head_id
        SET pa.creator_id = COALESCE(pa.creator_id, dh.creator),
            pa.file_name = IF(pa.file_name = '', IFNULL(dh.file_name, ''), pa.file_name)
        WHERE pa.legacy_depot_head_id IS NOT NULL AND pa.creator_id IS NULL
        """
    )
    cur.execute(
        """
        UPDATE erp_purchase_order po
        JOIN jsh_depot_head dh ON dh.id = po.legacy_depot_head_id
        SET po.creator_id = COALESCE(po.creator_id, dh.creator),
            po.account_id = COALESCE(po.account_id, dh.account_id),
            po.file_name = IF(po.file_name = '', IFNULL(dh.file_name, ''), po.file_name)
        WHERE po.legacy_depot_head_id IS NOT NULL AND po.creator_id IS NULL
        """
    )
    cur.execute(
        """
        UPDATE erp_sale_order so
        JOIN jsh_depot_head dh ON dh.id = so.legacy_depot_head_id
        SET so.creator_id = COALESCE(so.creator_id, dh.creator),
            so.account_id = COALESCE(so.account_id, dh.account_id)
        WHERE so.legacy_depot_head_id IS NOT NULL AND so.creator_id IS NULL
        """
    )
    # 同步采购订单明细（仅对尚未写入明细的订单）
    cur.execute(
        """
        INSERT INTO erp_purchase_order_item (
          tenant_id, po_id, material_id, material_extend_id, unit,
          ordered_qty, received_qty, unit_price, amount, remark, is_valid
        )
        SELECT
          po.tenant_id, po.id, di.material_id, di.material_extend_id,
          IFNULL(NULLIF(di.material_unit, ''), 'PCS'),
          IFNULL(di.oper_number, 0),
          COALESCE((
            SELECT SUM(di2.oper_number)
            FROM jsh_depot_head dh2
            JOIN jsh_depot_item di2 ON di2.header_id = dh2.id AND IFNULL(di2.delete_flag,'0') != '1'
            WHERE dh2.type = '入库' AND dh2.sub_type = '采购'
              AND dh2.link_number = po.po_no
              AND dh2.status = '1'
              AND IFNULL(dh2.delete_flag,'0') != '1'
              AND di2.material_id = di.material_id
          ), 0),
          IFNULL(di.unit_price, 0),
          ABS(IFNULL(di.all_price, 0)),
          LEFT(IFNULL(di.remark, ''), 255),
          CASE WHEN IFNULL(di.delete_flag, '0') = '1' THEN 1 ELSE 0 END
        FROM erp_purchase_order po
        JOIN jsh_depot_item di ON di.header_id = po.legacy_depot_head_id
        WHERE po.legacy_depot_head_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM erp_purchase_order_item x WHERE x.po_id = po.id)
        """
    )

    # 3) 销售订单
    cur.execute(
        """
        INSERT IGNORE INTO erp_sale_order (
          tenant_id, so_no, customer_id, account_id, total_amount, deposit,
          audit_status, audit_remark, exec_status,
          remark, legacy_depot_head_id, creator_id, create_time, create_user, is_valid
        )
        SELECT
          IFNULL(dh.tenant_id, 63), dh.number, dh.organ_id, dh.account_id,
          ABS(IFNULL(dh.total_price, 0)), IFNULL(dh.deposit, 0),
          CASE WHEN dh.status = '4' THEN 4 WHEN dh.status IN ('1','2','3') THEN 1 ELSE 0 END,
          IFNULL(dh.audit_remark, ''),
          CASE WHEN dh.status = '2' THEN 2 WHEN dh.status = '3' THEN 1 ELSE 0 END,
          LEFT(IFNULL(dh.remark, ''), 500),
          dh.id,
          dh.creator,
          IFNULL(dh.create_time, NOW()),
          IFNULL(u.username, ''),
          CASE WHEN IFNULL(dh.delete_flag, '0') = '1' OR IFNULL(dh.is_valid, 0) = 1 THEN 1 ELSE 0 END
        FROM jsh_depot_head dh
        LEFT JOIN jsh_user u ON u.id = dh.creator
        WHERE dh.type = '其它' AND dh.sub_type = '销售订单'
        """
    )
    # 同步销售订单明细（仅对尚未写入明细的销售订单）
    cur.execute(
        """
        INSERT INTO erp_sale_order_item (
          tenant_id, so_id, material_id, material_extend_id, unit,
          ordered_qty, delivered_qty, unit_price, amount, remark, is_valid
        )
        SELECT
          so.tenant_id, so.id, di.material_id, di.material_extend_id,
          IFNULL(NULLIF(di.material_unit, ''), '个'),
          IFNULL(di.oper_number, 0),
          COALESCE((
            SELECT SUM(di2.oper_number)
            FROM jsh_depot_head dh2
            JOIN jsh_depot_item di2 ON di2.header_id = dh2.id AND IFNULL(di2.delete_flag,'0') != '1'
            WHERE dh2.type = '出库' AND dh2.sub_type = '销售'
              AND dh2.link_number = so.so_no
              AND dh2.status = '1'
              AND IFNULL(dh2.delete_flag,'0') != '1'
              AND di2.material_id = di.material_id
          ), 0),
          IFNULL(di.unit_price, 0),
          ABS(IFNULL(di.all_price, 0)),
          LEFT(IFNULL(di.remark, ''), 255),
          CASE WHEN IFNULL(di.delete_flag, '0') = '1' THEN 1 ELSE 0 END
        FROM erp_sale_order so
        JOIN jsh_depot_item di ON di.header_id = so.legacy_depot_head_id
        WHERE so.legacy_depot_head_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM erp_sale_order_item x WHERE x.so_id = so.id)
        """
    )


def _ensure_v2_menus_in_tx(cur) -> None:
    """幂等注册「生产管理 -> 委外加工单 / 质检管理」及「仓库管理 -> 货架管理」菜单并赋权。"""
    cur.execute("SELECT number FROM jsh_function WHERE name = '生产管理' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
    parent_row = cur.fetchone()
    prod_parent = parent_row["number"] if parent_row and parent_row.get("number") else "0106"

    cur.execute("SELECT number FROM jsh_function WHERE name = '仓库管理' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
    wms_row = cur.fetchone()
    wms_parent = wms_row["number"] if wms_row and wms_row.get("number") else "0801"

    menus = [
        (prod_parent, "010606", "委外加工单", "/production/outsource_order", "/production/OutsourceOrderList", "0666", "tool"),
        (prod_parent, "010607", "质检管理", "/production/quality_inspection", "/production/QualityInspectionList", "0667", "safety-certificate"),
        (wms_parent, "080102", "货架管理", "/warehouse/locations", "/warehouse/DepotLocationList", "0802", "appstore"),
    ]
    new_ids: List[int] = []
    for pnum, num, name, url, comp, sort, icon in menus:
        cur.execute("SELECT id FROM jsh_function WHERE url = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1", (url,))
        row = cur.fetchone()
        if row and row.get("id"):
            fid = int(row["id"])
            cur.execute(
                "UPDATE jsh_function SET name=%s, parent_number=%s, component=%s, sort=%s, enabled=b'1', icon=%s WHERE id=%s",
                (name, pnum, comp, sort, icon, fid),
            )
            new_ids.append(fid)
        else:
            cur.execute(
                """
                INSERT INTO jsh_function (number, name, parent_number, url, component, state, sort, enabled, type, push_btn, icon, delete_flag)
                VALUES (%s, %s, %s, %s, %s, b'0', %s, b'1', '电脑版', '1,2,3', %s, '0')
                """,
                (num, name, pnum, url, comp, sort, icon),
            )
            new_ids.append(int(cur.lastrowid))

    # 仅自动赋权给管理员角色（key_id in ('1','10')），严禁越权污染自定义岗位角色
    if new_ids:
        cur.execute("SELECT id, value FROM jsh_user_business WHERE type = 'RoleFunctions' AND key_id IN ('1', '10') AND IFNULL(delete_flag,'0')!='1'")
        for rb in cur.fetchall() or []:
            val = str(rb.get("value") or "")
            changed = False
            for fid in new_ids:
                token = f"[{fid}]"
                if token not in val:
                    val += token
                    changed = True
            if changed:
                cur.execute("UPDATE jsh_user_business SET value = %s WHERE id = %s", (val, int(rb["id"])))


# ==============================================================================
# 一、分批收货（Partial Receiving）领域服务
# ==============================================================================

def get_purchase_orders_progress_batch(tenant_id: int, po_nos: List[str]) -> Dict[str, Dict[str, float]]:
    """批量查询一组采购单号的采购总量、累计已审入库量、剩余待收量（供列表页零 N+1 展示收货进度）。"""
    clean_nos = list({ _clean_str(x) for x in (po_nos or []) if _clean_str(x) })[:200]
    if not clean_nos:
        return {}
    placeholders = ",".join(["%s"] * len(clean_nos))
    out: Dict[str, Dict[str, float]] = {}
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT po.po_no, COALESCE(SUM(poi.ordered_qty), 0) AS ordered_qty
                FROM erp_purchase_order po
                JOIN erp_purchase_order_item poi ON poi.po_id = po.id AND poi.is_valid = 0
                WHERE po.tenant_id = %s AND po.po_no IN ({placeholders}) AND po.is_valid = 0
                GROUP BY po.po_no
                """,
                [tenant_id] + clean_nos,
            )
            for r in cur.fetchall() or []:
                po_no = r["po_no"]
                oq = round(_to_float(r.get("ordered_qty"), 0.0), 4)
                out[po_no] = {"ordered_qty": oq, "received_qty": 0.0, "pending_qty": oq}

            cur.execute(
                f"""
                SELECT dh.link_number AS po_no, COALESCE(SUM(di.oper_number), 0) AS received_qty
                FROM jsh_depot_head dh
                JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0')!='1'
                WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                  AND dh.status = '1' AND dh.link_number IN ({placeholders})
                  AND IFNULL(dh.delete_flag,'0')!='1'
                GROUP BY dh.link_number
                """,
                [tenant_id] + clean_nos,
            )
            for r in cur.fetchall() or []:
                po_no = r["po_no"]
                rq = round(_to_float(r.get("received_qty"), 0.0), 4)
                if po_no not in out:
                    out[po_no] = {"ordered_qty": 0.0, "received_qty": rq, "pending_qty": 0.0}
                else:
                    out[po_no]["received_qty"] = rq
                    out[po_no]["pending_qty"] = max(0.0, round(out[po_no]["ordered_qty"] - rq, 4))
    return out


def get_purchase_order_receiving_summary(tenant_id: int, po_no: str) -> Dict[str, Any]:
    """查询某采购订单的分批收货进度（采购总量、累计已入库量、剩余待收量及全部收货批次列表）。"""
    po_no_clean = _clean_str(po_no)
    if not po_no_clean:
        raise ValueError("采购单号不能为空")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 优先从 jsh_depot_head 同步最新采购订单记录到 erp_purchase_order（保证实时一致）
            _backfill_legacy_orders_in_tx(cur)
            cur.execute(
                """
                SELECT po.*, s.supplier AS supplier_name
                FROM erp_purchase_order po
                LEFT JOIN jsh_supplier s ON s.id = po.supplier_id
                WHERE po.tenant_id = %s AND po.po_no = %s AND po.is_valid = 0
                LIMIT 1
                """,
                (tenant_id, po_no_clean),
            )
            po = cur.fetchone()
            if not po:
                raise ValueError(f"未找到采购订单：{po_no_clean}")
            po_id = int(po["id"])

            cur.execute(
                """
                SELECT poi.*, m.name AS material_name, m.standard, m.model, m.brand,
                       IFNULL(m.position, '') AS shelf_position,
                       me.bar_code
                FROM erp_purchase_order_item poi
                LEFT JOIN jsh_material m ON m.id = poi.material_id
                LEFT JOIN jsh_material_extend me ON me.id = poi.material_extend_id
                WHERE poi.po_id = %s AND poi.is_valid = 0
                ORDER BY poi.id ASC
                """,
                (po_id,),
            )
            items = []
            for r in cur.fetchall() or []:
                mid = int(r["material_id"])
                # 实时核算该采购订单下已审核入库量（避免任何缓存漂移）
                cur.execute(
                    """
                    SELECT COALESCE(SUM(di.oper_number), 0) AS rec_qty
                    FROM jsh_depot_head dh
                    JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0')!='1'
                    WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                      AND dh.link_number = %s AND dh.status = '1'
                      AND IFNULL(dh.delete_flag,'0')!='1'
                      AND di.material_id = %s
                    """,
                    (tenant_id, po_no_clean, mid),
                )
                rec_qty = _to_float((cur.fetchone() or {}).get("rec_qty"), 0.0)
                ordered_qty = _to_float(r.get("ordered_qty"), 0.0)
                pending_qty = max(0.0, round(ordered_qty - rec_qty, 4))
                cur.execute("UPDATE erp_purchase_order_item SET received_qty = %s WHERE id = %s", (rec_qty, int(r["id"])))
                d = _serialize_row(r)
                d["received_qty"] = rec_qty
                d["pending_qty"] = pending_qty
                d["live_stock"] = _get_material_stock_in_depot(cur, tenant_id, mid, None)
                items.append(d)

            # 查询该采购单关联的全部入库批次
            cur.execute(
                """
                SELECT dh.id, dh.number, dh.number AS in_bill_no, dh.status, dh.delivery_method,
                       dh.express_company, dh.tracking_no, dh.create_time, dh.remark,
                       COALESCE(SUM(di.oper_number), 0) AS batch_qty,
                       MAX(dp.name) AS depot_name
                FROM jsh_depot_head dh
                LEFT JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0')!='1'
                LEFT JOIN jsh_depot dp ON dp.id = di.depot_id
                WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                  AND dh.link_number = %s AND IFNULL(dh.delete_flag,'0')!='1'
                GROUP BY dh.id
                ORDER BY dh.id DESC
                """,
                (tenant_id, po_no_clean),
            )
            batches = [_serialize_row(b) for b in (cur.fetchall() or [])]
            conn.commit()

    return {
        "order": _serialize_row(po),
        "items": items,
        "batches": batches,
    }


def create_partial_receive_batch(
    tenant_id: int,
    user_id: int,
    username: str,
    po_no: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    从已审核采购订单发起一批分批收货入库：
    - 校验订单必须已审核
    - 严格防超收：本次收货数量 <= 剩余待收数量（ordered_qty - received_qty）
    - 生成真实采购入库单（CGRK），支持直接审核入库（auto_approve=True）或待检入库（auto_approve=False）
    - 自动更新库存、更新 erp_purchase_order_item.received_qty 与采购订单执行状态（部分入库=4 / 已入库=2）
    """
    po_no_clean = _clean_str(po_no)
    req_items = payload.get("items") or []
    depot_id = payload.get("depot_id")
    auto_approve = bool(payload.get("auto_approve", True))
    delivery_method = _clean_str(payload.get("delivery_method") or "EXPRESS")
    express_company = _clean_str(payload.get("express_company"))
    tracking_no = _clean_str(payload.get("tracking_no"))
    remark = _clean_str(payload.get("remark")) or f"采购订单 {po_no_clean} 分批收货"

    if not req_items:
        raise ValueError("请填写至少一条本次收货明细")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            _backfill_legacy_orders_in_tx(cur)
            cur.execute(
                "SELECT * FROM erp_purchase_order WHERE tenant_id = %s AND po_no = %s AND is_valid = 0 LIMIT 1 FOR UPDATE",
                (tenant_id, po_no_clean),
            )
            po = cur.fetchone()
            if not po:
                raise ValueError(f"采购订单 {po_no_clean} 不存在")
            po_st = _clean_str(po.get("order_status") or "PENDING_AUDIT").upper()
            if po_st in ("PENDING_AUDIT", "AUDIT_REJECTED"):
                raise ValueError("仅已通过「核准提财」的采购订单支持确认到货")
            if po_st in ("PENDING_FINANCE", "FINANCE_REJECTED"):
                raise ValueError(f"采购订单 {po_no_clean} 尚未通过财务审核，暂不允许确认到货")
            if po_st == "COMPLETED_IN":
                raise ValueError(f"采购订单 {po_no_clean} 已全部入库结案，不可继续确认到货")
            if po_st not in ("SHIPPED", "PARTIAL_IN"):
                st_label = {"WAIT_PURCHASE": "待采购", "PURCHASING": "采购中"}.get(po_st, po_st)
                raise ValueError(
                    f"采购订单 {po_no_clean} 当前处于「{st_label}」状态，请先登记「采购/物流」（填写快递单号或选择送货上门推进为「已发货」）后再确认到货"
                )

            # 若已有未审核的待入库单（例如历史物流登记自动生成的），明确提示仓管直接去审核入库，避免困惑的“禁止超收”报错
            cur.execute(
                """
                SELECT number FROM jsh_depot_head
                WHERE tenant_id = %s AND type = '入库' AND sub_type = '采购'
                  AND link_number = %s AND status = '0' AND IFNULL(delete_flag,'0') != '1'
                ORDER BY id DESC LIMIT 1
                """,
                (tenant_id, po_no_clean),
            )
            existing_pending = cur.fetchone()
            if existing_pending and not auto_approve:
                raise ValueError(
                    f"采购订单 {po_no_clean} 已有待审核采购入库单（{existing_pending['number']}），"
                    f"请直接通知仓库管理员前往「采购入库」清点实收数量并审核上架"
                )

            target_depot_id = int(depot_id) if depot_id else (None if not auto_approve else _get_default_depot_id(cur, tenant_id, "RAW"))
            if auto_approve and not target_depot_id:
                raise ValueError("直接审核入库时请先选择入库仓库")

            po_id = int(po["id"])
            cur.execute(
                "SELECT * FROM erp_purchase_order_item WHERE po_id = %s AND is_valid = 0 FOR UPDATE",
                (po_id,),
            )
            po_items_map = {int(r["material_id"]): r for r in (cur.fetchall() or [])}

            voucher_items: List[Dict[str, Any]] = []
            for req in req_items:
                mat_id = int(req["material_id"])
                recv_qty = round(_to_float(req.get("receive_qty"), 0.0), 4)
                if recv_qty <= 0:
                    continue
                po_item = po_items_map.get(mat_id)
                if not po_item:
                    raise ValueError(f"物料ID={mat_id} 不属于采购订单 {po_no_clean}")

                ordered_qty = _to_float(po_item.get("ordered_qty"), 0.0)
                cur.execute(
                    """
                    SELECT COALESCE(SUM(di.oper_number), 0) AS rec_qty
                    FROM jsh_depot_head dh
                    JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0')!='1'
                    WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                      AND dh.link_number = %s AND dh.status IN ('0', '1')
                      AND IFNULL(dh.delete_flag,'0')!='1'
                      AND di.material_id = %s
                    """,
                    (tenant_id, po_no_clean, mat_id),
                )
                already_qty = _to_float((cur.fetchone() or {}).get("rec_qty"), 0.0)
                pending_qty = round(ordered_qty - already_qty, 4)
                if recv_qty > pending_qty + 1e-6:
                    raise ValueError(f"禁止超收：物料ID={mat_id} 剩余待收 {pending_qty}，本次提交 {recv_qty}")

                u_price = _to_float(po_item.get("unit_price"), 0.0)
                shelf_pos = _clean_str(req.get("shelf_position"))[:64]
                if shelf_pos:
                    cur.execute(
                        """
                        SELECT id FROM erp_depot_location
                        WHERE tenant_id = %s AND depot_id = %s AND location_code = %s AND enabled = 1 AND is_valid = 0
                        LIMIT 1
                        """,
                        (tenant_id, target_depot_id, shelf_pos),
                    )
                    if not cur.fetchone():
                        raise ValueError(f"上架货架位「{shelf_pos}」在所选仓库中不存在或已停用")
                item_rmk = _clean_str(req.get("remark")) or remark
                if shelf_pos and f"[货架:{shelf_pos}]" not in item_rmk:
                    item_rmk = f"{item_rmk} [货架:{shelf_pos}]".strip()[:200]
                voucher_items.append(
                    {
                        "material_id": mat_id,
                        "material_extend_id": po_item.get("material_extend_id"),
                        "unit": po_item.get("unit") or "PCS",
                        "depot_id": target_depot_id,
                        "qty": recv_qty,
                        "unit_price": u_price,
                        "all_price": round(recv_qty * u_price, 6),
                        "remark": item_rmk,
                        "_shelf_pos": shelf_pos,
                    }
                )

            if not voucher_items:
                raise ValueError("本次收货数量均大于 0 的明细为空")

            in_header_id, in_bill_no = _create_jsh_voucher_in_tx(
                cur=cur,
                tenant_id=tenant_id,
                user_id=user_id,
                bill_type="入库",
                sub_type="采购",
                prefix="CGRK",
                organ_id=po.get("supplier_id"),
                link_number=po_no_clean,
                link_apply=_clean_str(po.get("apply_no")),
                remark=remark,
                items=voucher_items,
                auto_approve=auto_approve,
                delivery_method=delivery_method,
                express_company=express_company,
                tracking_no=tracking_no,
            )

            # 多次分批入库支持落入不同货架：累计写入 erp_material_location_stock，并将全部占用货架逗号拼接回写 jsh_material.position
            if auto_approve:
                touched_shelf_mids = set()
                for vi in voucher_items:
                    sp = _clean_str(vi.get("_shelf_pos"))
                    if not sp:
                        continue
                    mid = int(vi["material_id"])
                    me_id = int(vi.get("material_extend_id") or 0)
                    bc = ""
                    if me_id:
                        cur.execute("SELECT bar_code FROM jsh_material_extend WHERE id = %s LIMIT 1", (me_id,))
                        me_r = cur.fetchone()
                        bc = _clean_str(me_r.get("bar_code")) if me_r else ""
                    cur.execute(
                        """
                        INSERT INTO erp_material_location_stock
                          (tenant_id, depot_id, material_id, material_extend_id, bar_code, location_code, qty, create_user, update_user, is_valid)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                        ON DUPLICATE KEY UPDATE
                          qty = qty + VALUES(qty),
                          bar_code = IF(VALUES(bar_code) != '', VALUES(bar_code), bar_code),
                          update_user = VALUES(update_user),
                          is_valid = 0
                        """,
                        (tenant_id, target_depot_id, mid, me_id, bc[:64], sp, float(vi["qty"]), username[:64], username[:64]),
                    )
                    touched_shelf_mids.add(mid)
                for mid in touched_shelf_mids:
                    cur.execute(
                        """
                        SELECT location_code FROM erp_material_location_stock
                        WHERE tenant_id = %s AND material_id = %s AND is_valid = 0 AND qty > 0
                        GROUP BY location_code
                        ORDER BY MIN(id) ASC
                        """,
                        (tenant_id, mid),
                    )
                    locs = [str(r["location_code"]).strip() for r in (cur.fetchall() or []) if str(r.get("location_code") or "").strip()]
                    if locs:
                        cur.execute(
                            "UPDATE jsh_material SET position = %s WHERE id = %s AND tenant_id = %s",
                            (",".join(locs)[:250], mid, tenant_id),
                        )

            # 同步更新采购订单累计入库数量与执行状态（4=部分入库, 2=已入库）
            if auto_approve:
                all_done = True
                any_received = False
                for mid, po_item in po_items_map.items():
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(di.oper_number), 0) AS rec_qty
                        FROM jsh_depot_head dh
                        JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0')!='1'
                        WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                          AND dh.link_number = %s AND dh.status = '1'
                          AND IFNULL(dh.delete_flag,'0')!='1'
                          AND di.material_id = %s
                        """,
                        (tenant_id, po_no_clean, mid),
                    )
                    total_rec = _to_float((cur.fetchone() or {}).get("rec_qty"), 0.0)
                    cur.execute("UPDATE erp_purchase_order_item SET received_qty = %s WHERE id = %s", (total_rec, int(po_item["id"])))
                    if total_rec > 0:
                        any_received = True
                    if total_rec + 1e-6 < _to_float(po_item.get("ordered_qty"), 0.0):
                        all_done = False

                next_po_st = "COMPLETED_IN" if (any_received and all_done) else ("PARTIAL_IN" if any_received else _clean_str(po.get("order_status") or "SHIPPED").upper())
                cur.execute(
                    "UPDATE erp_purchase_order SET order_status = %s, update_user = %s WHERE id = %s",
                    (next_po_st, username[:64], po_id),
                )
                if po.get("legacy_depot_head_id"):
                    legacy_exec = 2 if next_po_st == "COMPLETED_IN" else (4 if next_po_st == "PARTIAL_IN" else 3)
                    cur.execute(
                        "UPDATE jsh_depot_head SET exec_status = %s WHERE id = %s",
                        (legacy_exec, int(po["legacy_depot_head_id"])),
                    )
            conn.commit()

    summary = get_purchase_order_receiving_summary(tenant_id, po_no_clean)
    summary["created_in_bill_no"] = in_bill_no
    summary["created_in_header_id"] = in_header_id
    return summary


def batch_confirm_arrival_purchase_orders(
    tenant_id: int,
    user_id: int,
    username: str,
    po_nos: List[str],
    tracking_no: str = "",
    remark: str = "",
) -> Dict[str, Any]:
    """批量确认采购订单到货（单连接单事务 + 批量 IN 查询 + executemany 批量写入 jsh_depot_head/item，纯采购域不预填仓库/货架）。"""
    clean_nos: List[str] = []
    seen = set()
    for raw in (po_nos or []):
        pno = _clean_str(raw)
        if pno and pno not in seen:
            seen.add(pno)
            clean_nos.append(pno)
    if not clean_nos:
        raise ValueError("请先选择至少一张待确认到货的采购订单")
    if len(clean_nos) > 100:
        raise ValueError("单次批量确认到货最多支持 100 张采购订单")

    succeeded: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []
    override_track = _clean_str(tracking_no)
    base_remark = _clean_str(remark)
    now = _now_str()
    ph_nos = ",".join(["%s"] * len(clean_nos))

    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 1) 批量锁行读取目标采购订单
            cur.execute(
                f"""
                SELECT * FROM erp_purchase_order
                WHERE tenant_id = %s AND is_valid = 0 AND po_no IN ({ph_nos})
                FOR UPDATE
                """,
                [tenant_id, *clean_nos],
            )
            po_map: Dict[str, Dict[str, Any]] = {
                _clean_str(r.get("po_no")): r for r in (cur.fetchall() or [])
            }

            # 2) 批量检查是否已有待审 CGRK
            cur.execute(
                f"""
                SELECT link_number, MAX(number) AS pending_no
                FROM jsh_depot_head
                WHERE tenant_id = %s AND type = '入库' AND sub_type = '采购'
                  AND status = '0' AND IFNULL(delete_flag,'0') != '1'
                  AND link_number IN ({ph_nos})
                GROUP BY link_number
                """,
                [tenant_id, *clean_nos],
            )
            pending_cgrk_map: Dict[str, str] = {
                _clean_str(r.get("link_number")): _clean_str(r.get("pending_no"))
                for r in (cur.fetchall() or [])
            }

            # 3) 内存批量校验状态机
            eligible_pos: List[Dict[str, Any]] = []
            for pno in clean_nos:
                po = po_map.get(pno)
                if not po:
                    failed.append({"po_no": pno, "reason": "采购订单不存在或已失效"})
                    continue
                po_st = _clean_str(po.get("order_status") or "PENDING_AUDIT").upper()
                if po_st in ("PENDING_AUDIT", "AUDIT_REJECTED"):
                    failed.append({"po_no": pno, "reason": "尚未通过「核准提财」"})
                    continue
                if po_st in ("PENDING_FINANCE", "FINANCE_REJECTED"):
                    failed.append({"po_no": pno, "reason": "尚未通过财务审核"})
                    continue
                if po_st == "COMPLETED_IN":
                    failed.append({"po_no": pno, "reason": "已全部入库结案"})
                    continue
                if po_st not in ("SHIPPED", "PARTIAL_IN"):
                    st_label = {"WAIT_PURCHASE": "待采购", "PURCHASING": "采购中"}.get(po_st, po_st)
                    failed.append({"po_no": pno, "reason": f"当前处于「{st_label}」，请先登记采购/物流"})
                    continue
                if pending_cgrk_map.get(pno):
                    failed.append({"po_no": pno, "reason": f"已有待审核入库单（{pending_cgrk_map[pno]}）"})
                    continue
                eligible_pos.append(po)

            if not eligible_pos:
                raise ValueError(f"批量确认到货全部失败：{failed[0]['po_no']} - {failed[0]['reason']}")

            # 4) 批量读取所有合格订单的明细与历史已收/待审数量
            po_ids = [int(po["id"]) for po in eligible_pos]
            el_nos = [_clean_str(po["po_no"]) for po in eligible_pos]
            ph_ids = ",".join(["%s"] * len(po_ids))
            ph_el = ",".join(["%s"] * len(el_nos))

            cur.execute(
                f"""
                SELECT * FROM erp_purchase_order_item
                WHERE po_id IN ({ph_ids}) AND is_valid = 0
                ORDER BY id ASC
                """,
                po_ids,
            )
            items_by_po_id: Dict[int, List[Dict[str, Any]]] = {}
            missing_me_mids = set()
            for it in (cur.fetchall() or []):
                items_by_po_id.setdefault(int(it["po_id"]), []).append(it)
                if not it.get("material_extend_id") and it.get("material_id"):
                    missing_me_mids.add(int(it["material_id"]))

            cur.execute(
                f"""
                SELECT dh.link_number, di.material_id, COALESCE(SUM(di.oper_number), 0) AS used_qty
                FROM jsh_depot_head dh
                JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
                WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '采购'
                  AND dh.status IN ('0', '1') AND IFNULL(dh.delete_flag,'0') != '1'
                  AND dh.link_number IN ({ph_el})
                GROUP BY dh.link_number, di.material_id
                """,
                [tenant_id, *el_nos],
            )
            used_qty_map: Dict[Tuple[str, int], float] = {
                (_clean_str(r.get("link_number")), int(r["material_id"])): _to_float(r.get("used_qty"), 0.0)
                for r in (cur.fetchall() or [])
                if r.get("material_id")
            }

            # 若有明细缺少 material_extend_id，一次性批量补齐
            me_fallback: Dict[int, Tuple[Optional[int], str]] = {}
            if missing_me_mids:
                m_list = sorted(missing_me_mids)
                ph_m = ",".join(["%s"] * len(m_list))
                cur.execute(
                    f"""
                    SELECT material_id, id, commodity_unit
                    FROM jsh_material_extend
                    WHERE material_id IN ({ph_m}) AND IFNULL(delete_flag,'0') != '1'
                    ORDER BY default_flag DESC, id ASC
                    """,
                    m_list,
                )
                for mr in (cur.fetchall() or []):
                    mid = int(mr["material_id"])
                    if mid not in me_fallback:
                        me_fallback[mid] = (int(mr["id"]), _clean_str(mr.get("commodity_unit")) or "PCS")

            # 5) 组装待写入单头与明细（过滤掉剩余待收=0的订单）
            ready_batches: List[Tuple[Dict[str, Any], List[Dict[str, Any]], float]] = []
            for po in eligible_pos:
                pno = _clean_str(po["po_no"])
                po_items = items_by_po_id.get(int(po["id"]), [])
                v_items: List[Dict[str, Any]] = []
                total_abs = 0.0
                for it in po_items:
                    mid = int(it["material_id"])
                    ordered = _to_float(it.get("ordered_qty"), 0.0)
                    used = used_qty_map.get((pno, mid), 0.0)
                    rem = round(ordered - used, 4)
                    if rem <= 1e-6:
                        continue
                    up = round(_to_float(it.get("unit_price"), 0.0), 6)
                    ap = round(rem * up, 6)
                    me_id = it.get("material_extend_id")
                    unit_s = _clean_str(it.get("unit"))
                    if not me_id and mid in me_fallback:
                        me_id, fb_unit = me_fallback[mid]
                        unit_s = unit_s or fb_unit
                    v_items.append({
                        "material_id": mid,
                        "material_extend_id": me_id,
                        "unit": (unit_s or "PCS")[:32],
                        "qty": rem,
                        "unit_price": up,
                        "all_price": ap,
                        "remark": _clean_str(it.get("remark"))[:200],
                    })
                    total_abs += ap
                if not v_items:
                    failed.append({"po_no": pno, "reason": "剩余待收数量为 0，无需重复确认到货"})
                    continue
                ready_batches.append((po, v_items, round(total_abs, 6)))

            if not ready_batches:
                raise ValueError(f"批量确认到货全部失败：{failed[0]['po_no']} - {failed[0]['reason']}")

            # 6) 一次性原子分配 N 个 CGRK 单号
            n_bills = len(ready_batches)
            cur.execute("SELECT current_val FROM jsh_sequence WHERE seq_name = 'depot_number_seq' LIMIT 1 FOR UPDATE")
            seq_row = cur.fetchone()
            bill_nos: List[str] = []
            if seq_row and seq_row.get("current_val") is not None:
                start_val = int(seq_row["current_val"])
                cur.execute(
                    "UPDATE jsh_sequence SET current_val = %s WHERE seq_name = 'depot_number_seq'",
                    (start_val + n_bills,),
                )
                bill_nos = [f"CGRK{(start_val + i + 1):011d}" for i in range(n_bills)]
            else:
                ts_base = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
                bill_nos = [f"CGRK{ts_base}{i:02d}" for i in range(n_bills)]

            # 7) executemany 批量写入 jsh_depot_head
            head_rows = []
            for idx, (po, _v_items, total_abs) in enumerate(ready_batches):
                pno = _clean_str(po["po_no"])
                bno = bill_nos[idx]
                rem_txt = base_remark or f"采购批量确认到货（{pno}）"
                head_rows.append((
                    "入库", "采购", bno, bno, now, now,
                    po.get("supplier_id"), user_id, -round(total_abs, 6), round(total_abs, 6),
                    pno[:120], _clean_str(po.get("apply_no"))[:120], "0",
                    (_clean_str(po.get("delivery_method")) or "EXPRESS")[:32],
                    _clean_str(po.get("express_company"))[:64],
                    (override_track or _clean_str(po.get("tracking_no")))[:120],
                    rem_txt[:200], tenant_id,
                ))
            cur.executemany(
                """
                INSERT INTO jsh_depot_head (
                  type, sub_type, default_number, number, create_time, oper_time,
                  organ_id, creator, total_price, discount, discount_money, discount_last_money,
                  change_amount, link_number, link_apply, status, exec_status,
                  delivery_method, express_company, tracking_no,
                  remark, source, tenant_id, delete_flag, is_valid
                ) VALUES (
                  %s, %s, %s, %s, %s, %s,
                  %s, %s, %s, 0, 0, %s,
                  0, %s, %s, %s, 0,
                  %s, %s, %s,
                  %s, '0', %s, '0', 0
                )
                """,
                head_rows,
            )

            # 8) 一次查询取回所有新单头 ID，再 executemany 批量写入 jsh_depot_item
            ph_bnos = ",".join(["%s"] * len(bill_nos))
            cur.execute(
                f"SELECT id, number FROM jsh_depot_head WHERE tenant_id = %s AND number IN ({ph_bnos})",
                [tenant_id, *bill_nos],
            )
            bno_to_hid = {_clean_str(r["number"]): int(r["id"]) for r in (cur.fetchall() or [])}

            item_rows = []
            for idx, (po, v_items, _total_abs) in enumerate(ready_batches):
                bno = bill_nos[idx]
                hid = bno_to_hid[bno]
                pno = _clean_str(po["po_no"])
                for it in v_items:
                    item_rows.append((
                        hid, it["material_id"], it["material_extend_id"], it["unit"],
                        it["qty"], it["qty"], it["unit_price"], it["unit_price"], it["all_price"],
                        it["remark"], None, it["all_price"], tenant_id,
                    ))
                succeeded.append({"po_no": pno, "created_in_bill_no": bno})

            cur.executemany(
                """
                INSERT INTO jsh_depot_item (
                  header_id, material_id, material_extend_id, material_unit,
                  oper_number, basic_number, unit_price, tax_unit_price, all_price,
                  remark, depot_id, tax_rate, tax_money, tax_last_money,
                  tenant_id, delete_flag, is_valid
                ) VALUES (
                  %s, %s, %s, %s,
                  %s, %s, %s, %s, %s,
                  %s, %s, 0, 0, %s,
                  %s, '0', 0
                )
                """,
                item_rows,
            )
            conn.commit()

    return {
        "success": True,
        "succeeded_count": len(succeeded),
        "failed_count": len(failed),
        "succeeded": succeeded,
        "failed": failed,
    }


# ==============================================================================
# 二、质检单（IQC 来料检验 / FQC 成品检验）领域服务
# ==============================================================================

def list_quality_inspections(
    tenant_id: int,
    qc_type: str = "",
    status: Optional[int] = None,
    q: str = "",
    is_valid: str = "0",
) -> List[Dict[str, Any]]:
    iv = _clean_str(is_valid).lower()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            clauses = ["tenant_id = %s"]
            if iv == "1":
                clauses.append("is_valid = 1")
            elif iv != "all":
                clauses.append("is_valid = 0")
            params: List[Any] = [tenant_id]
            if qc_type and qc_type != "ALL":
                clauses.append("qc_type = %s")
                params.append(qc_type)
            if status is not None and str(status) != "":
                clauses.append("status = %s")
                params.append(int(status))
            kw = _clean_str(q)
            if kw:
                like = f"%{kw}%"
                clauses.append("(qc_no LIKE %s OR source_bill_no LIKE %s OR material_name LIKE %s OR supplier_name LIKE %s)")
                params.extend([like, like, like, like])
            cur.execute(
                f"SELECT * FROM erp_quality_inspection WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT 200",
                params,
            )
            return [_serialize_row(r) for r in (cur.fetchall() or [])]


def create_quality_inspection(tenant_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    qc_type = _clean_str(payload.get("qc_type") or "IQC").upper()
    if qc_type not in ("IQC", "FQC"):
        raise ValueError("检验类型仅支持 IQC 或 FQC")
    material_id = payload.get("material_id")
    if not material_id:
        raise ValueError("请选择待检验的物料/商品")
    inspect_qty = round(_to_float(payload.get("inspect_qty"), 0.0), 4)
    if inspect_qty <= 0:
        raise ValueError("送检数量必须大于 0")

    source_bill_no = _clean_str(payload.get("source_bill_no"))[:64]
    source_bill_type = _clean_str(payload.get("source_bill_type") or "MANUAL")[:32]

    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 校验来源单号必须真实存在（防止虚构单号与收货单脱钩）
            if source_bill_no:
                if qc_type == "IQC":
                    cur.execute(
                        """
                        SELECT id, number, status FROM jsh_depot_head
                        WHERE tenant_id = %s AND number = %s AND IFNULL(delete_flag,'0') != '1'
                        LIMIT 1
                        """,
                        (tenant_id, source_bill_no),
                    )
                    if not cur.fetchone():
                        cur.execute(
                            "SELECT id FROM erp_purchase_order WHERE tenant_id = %s AND po_no = %s AND is_valid = 0 LIMIT 1",
                            (tenant_id, source_bill_no),
                        )
                        if not cur.fetchone():
                            raise ValueError(f"来源单号「{source_bill_no}」不存在，请关联真实的采购收货单或采购订单")
                else:
                    cur.execute(
                        "SELECT id FROM erp_outsource_order WHERE tenant_id = %s AND wo_no = %s AND is_valid = 0 LIMIT 1",
                        (tenant_id, source_bill_no),
                    )
                    if not cur.fetchone():
                        cur.execute(
                            "SELECT id FROM jsh_depot_head WHERE tenant_id = %s AND number = %s AND IFNULL(delete_flag,'0') != '1' LIMIT 1",
                            (tenant_id, source_bill_no),
                        )
                        if not cur.fetchone():
                            raise ValueError(f"来源单号「{source_bill_no}」不存在")

            cur.execute("SELECT id, name, standard, model FROM jsh_material WHERE id = %s LIMIT 1", (int(material_id),))
            mat = cur.fetchone()
            if not mat:
                raise ValueError("未找到对应的物料/商品")

            sup_id = payload.get("supplier_id")
            sup_name = _clean_str(payload.get("supplier_name"))
            if sup_id and not sup_name:
                cur.execute("SELECT supplier FROM jsh_supplier WHERE id = %s AND tenant_id = %s LIMIT 1", (int(sup_id), tenant_id))
                sr = cur.fetchone()
                sup_name = _clean_str(sr.get("supplier")) if sr else ""

            depot_id = payload.get("depot_id")
            if not depot_id:
                depot_id = _get_default_depot_id(cur, tenant_id, "RAW" if qc_type == "IQC" else "FINISHED")

            qc_no = _next_seq_no(cur, "ZJD", "erp_quality_inspection", "qc_no")
            spec_str = " ".join([x for x in [_clean_str(mat.get("standard")), _clean_str(mat.get("model"))] if x])
            cur.execute(
                """
                INSERT INTO erp_quality_inspection (
                  tenant_id, qc_no, qc_type, source_bill_type, source_bill_no,
                  material_id, material_name, material_spec, supplier_id, supplier_name,
                  depot_id, inspect_qty, qualified_qty, unqualified_qty,
                  defect_reason, disposition, status, inspector, remark,
                  create_user, update_user, is_valid
                ) VALUES (
                  %s, %s, %s, %s, %s,
                  %s, %s, %s, %s, %s,
                  %s, %s, 0, 0,
                  '', 'PENDING', 0, %s, %s,
                  %s, %s, 0
                )
                """,
                (
                    tenant_id, qc_no, qc_type,
                    _clean_str(payload.get("source_bill_type") or "MANUAL")[:32],
                    _clean_str(payload.get("source_bill_no"))[:64],
                    int(material_id), _clean_str(mat.get("name"))[:200], spec_str[:200],
                    int(sup_id) if sup_id else None, sup_name[:120],
                    int(depot_id) if depot_id else None, inspect_qty,
                    _clean_str(payload.get("inspector") or username)[:64],
                    _clean_str(payload.get("remark"))[:500],
                    username[:64], username[:64],
                ),
            )
            new_id = int(cur.lastrowid)
            cur.execute("SELECT * FROM erp_quality_inspection WHERE id = %s", (new_id,))
            row = cur.fetchone()
            conn.commit()
    return _serialize_row(row)


def judge_quality_inspection(
    tenant_id: int,
    user_id: int,
    username: str,
    qc_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    判定质检结果并可选自动执行出入库/退货：
    - 严格校验 qualified_qty + unqualified_qty == inspect_qty
    - 若 unqualified_qty > 0，必填 defect_reason
    - execute_stock=True 时：
      * 合格数 > 0 且 disposition in ('ACCEPT', 'CONCESSION') -> 自动生成入库凭证并增加仓库库存
      * 不合格数 > 0 且 disposition == 'REJECT' 且 qc_type == 'IQC' -> 自动生成采购退货单记录
    """
    qualified_qty = round(_to_float(payload.get("qualified_qty"), 0.0), 4)
    unqualified_qty = round(_to_float(payload.get("unqualified_qty"), 0.0), 4)
    disposition = _clean_str(payload.get("disposition") or "ACCEPT").upper()
    defect_reason = _clean_str(payload.get("defect_reason"))
    execute_stock = bool(payload.get("execute_stock", True))
    unit_price = _to_float(payload.get("unit_price"), 0.0)

    if qualified_qty < 0 or unqualified_qty < 0:
        raise ValueError("合格数量与不合格数量不能为负数")
    if disposition not in ("ACCEPT", "REJECT", "REWORK"):
        raise ValueError("处置结论无效，仅支持合格入库(ACCEPT)、拒收退货(REJECT)或返工(REWORK)")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_quality_inspection WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1 FOR UPDATE",
                (qc_id, tenant_id),
            )
            qc = cur.fetchone()
            if not qc:
                raise ValueError("质检单不存在")
            if int(qc.get("status") or 0) > 0:
                raise ValueError("该质检单已完成判定或入库处置，不可重复提交")

            inspect_qty = _to_float(qc.get("inspect_qty"), 0.0)
            # 拒收退货 / 返工：强制整单退回全部送检数量（合格=0，不合格=送检数）
            if disposition in ("REJECT", "REWORK"):
                qualified_qty = 0.0
                unqualified_qty = inspect_qty
            # 先校验数量守恒，再校验不良原因（避免误导性提示）
            if abs((qualified_qty + unqualified_qty) - inspect_qty) > 1e-4:
                raise ValueError(f"数量不守恒：合格数({qualified_qty}) + 不合格数({unqualified_qty}) 必须等于送检数({inspect_qty})")
            if unqualified_qty > 0 and not defect_reason:
                raise ValueError("存在不合格品时必须填写不良原因")

            if unit_price <= 0:
                cur.execute(
                    "SELECT purchase_decimal FROM jsh_material_extend WHERE material_id = %s AND IFNULL(delete_flag,'0')!='1' ORDER BY default_flag DESC, id ASC LIMIT 1",
                    (int(qc["material_id"]),),
                )
                me = cur.fetchone()
                unit_price = _to_float(me.get("purchase_decimal"), 0.0) if me else 0.0

            depot_id = payload.get("depot_id") or qc.get("depot_id") or _get_default_depot_id(
                cur, tenant_id, "RAW" if qc.get("qc_type") == "IQC" else "FINISHED"
            )
            result_in_no = _clean_str(qc.get("result_in_bill_no"))
            result_ret_no = _clean_str(qc.get("result_return_bill_no"))
            next_status = 1
            src_no = _clean_str(qc.get("source_bill_no"))

            if execute_stock and depot_id:
                in_qty = qualified_qty if disposition == "ACCEPT" else (inspect_qty if disposition == "CONCESSION" else 0.0)
                # 若 IQC 关联了既有的采购入库收货单（CGRK），直接基于原收货单放行/调整数量/驳回，避免重复入库与重复应付
                linked_cgrk = None
                if qc.get("qc_type") == "IQC" and src_no:
                    cur.execute(
                        """
                        SELECT id, number, status, type, sub_type FROM jsh_depot_head
                        WHERE tenant_id = %s AND number = %s AND type = '入库' AND sub_type = '采购'
                          AND IFNULL(delete_flag,'0') != '1'
                        LIMIT 1
                        """,
                        (tenant_id, src_no),
                    )
                    linked_cgrk = cur.fetchone()

                if linked_cgrk:
                    cgrk_id = int(linked_cgrk["id"])
                    cgrk_status = _clean_str(linked_cgrk.get("status") or "0")
                    if cgrk_status == "0":
                        if in_qty > 0 and not result_in_no:
                            cur.execute(
                                """
                                SELECT id, unit_price, depot_id FROM jsh_depot_item
                                WHERE header_id = %s AND material_id = %s AND IFNULL(delete_flag,'0') != '1'
                                LIMIT 1
                                """,
                                (cgrk_id, int(qc["material_id"])),
                            )
                            di = cur.fetchone()
                            eff_price = _to_float(di.get("unit_price"), unit_price) if di else unit_price
                            eff_depot = int(di.get("depot_id") or depot_id) if di else int(depot_id)
                            new_all_price = round(in_qty * eff_price, 6)
                            if di:
                                cur.execute(
                                    """
                                    UPDATE jsh_depot_item
                                    SET oper_number = %s, basic_number = %s, all_price = %s, tax_last_money = %s, depot_id = %s
                                    WHERE id = %s
                                    """,
                                    (in_qty, in_qty, new_all_price, new_all_price, eff_depot, int(di["id"])),
                                )
                            cur.execute(
                                "SELECT COALESCE(SUM(ABS(all_price)), 0) AS tot FROM jsh_depot_item WHERE header_id = %s AND IFNULL(delete_flag,'0') != '1'",
                                (cgrk_id,),
                            )
                            tot_abs = round(_to_float((cur.fetchone() or {}).get("tot"), new_all_price), 6)
                            cur.execute(
                                """
                                UPDATE jsh_depot_head
                                SET status = '1', total_price = %s, discount_last_money = %s,
                                    remark = CONCAT(IFNULL(remark,''), %s)
                                WHERE id = %s
                                """,
                                (-tot_abs, tot_abs, f" [IQC:{qc['qc_no']}合格{in_qty}]", cgrk_id),
                            )
                            _adjust_material_stock(cur, tenant_id, int(qc["material_id"]), eff_depot, in_qty)
                            result_in_no = src_no
                            next_status = 2
                        elif in_qty <= 0:
                            # 整单拒收：直接将原待检草稿收货单置为审核不通过(4)，防止后续被误审导致重复入库
                            cur.execute(
                                "UPDATE jsh_depot_head SET status = '4', audit_remark = %s WHERE id = %s",
                                (f"IQC质检单 {qc['qc_no']} 拒收：{defect_reason}"[:500], cgrk_id),
                            )
                            next_status = 2
                    elif cgrk_status in ("1", "2", "3"):
                        # 原收货单已审核入库，不再重复创建入库单
                        result_in_no = src_no
                        next_status = 2
                else:
                    if in_qty > 0 and not result_in_no:
                        sub_type = "采购" if qc.get("qc_type") == "IQC" else "其它"
                        prefix = "CGRK" if qc.get("qc_type") == "IQC" else ("WGRK" if qc.get("source_bill_type") == "OUTSOURCE" else "QTRK")
                        _, result_in_no = _create_jsh_voucher_in_tx(
                            cur=cur,
                            tenant_id=tenant_id,
                            user_id=user_id,
                            bill_type="入库",
                            sub_type=sub_type,
                            prefix=prefix,
                            organ_id=qc.get("supplier_id"),
                            link_number=src_no or qc["qc_no"],
                            link_apply="",
                            remark=f"质检单 {qc['qc_no']} 判定入库（{disposition}）",
                            items=[
                                {
                                    "material_id": int(qc["material_id"]),
                                    "depot_id": int(depot_id),
                                    "qty": in_qty,
                                    "unit_price": unit_price,
                                }
                            ],
                            auto_approve=False,
                        )
                        next_status = 2

                # 若 FQC 来源于委外加工单且存在不合格品（含整单拒收/返工），同步扣回委外单已完工套数，避免不合格品计入完工
                if qc.get("qc_type") == "FQC" and qc.get("source_bill_type") == "OUTSOURCE" and src_no and unqualified_qty > 0:
                    cur.execute(
                        "SELECT id, plan_no, plan_qty, completed_qty FROM erp_outsource_order WHERE tenant_id=%s AND wo_no=%s AND is_valid=0 LIMIT 1",
                        (tenant_id, src_no),
                    )
                    wo_row = cur.fetchone()
                    if wo_row:
                        new_done = max(0.0, round(_to_float(wo_row.get("completed_qty"), 0.0) - unqualified_qty, 4))
                        p_qty = _to_float(wo_row.get("plan_qty"), 0.0)
                        wo_st = "COMPLETED" if new_done + 1e-6 >= p_qty else ("PARTIAL_DONE" if new_done > 0 else "ISSUED")
                        cur.execute(
                            "UPDATE erp_outsource_order SET completed_qty=%s, status=%s, update_user=%s WHERE id=%s",
                            (new_done, wo_st, username[:64], int(wo_row["id"])),
                        )
                        _sync_production_plan_status_in_tx(cur, tenant_id, _clean_str(wo_row.get("plan_no")), username)

                if unqualified_qty > 0 and qc.get("qc_type") == "IQC" and disposition in ("REJECT", "REWORK", "ACCEPT") and not result_ret_no:
                    # 生成采购退货单草稿供退回供应商（不良品闭环追溯）
                    _, result_ret_no = _create_jsh_voucher_in_tx(
                        cur=cur,
                        tenant_id=tenant_id,
                        user_id=user_id,
                        bill_type="出库",
                        sub_type="采购退货",
                        prefix="CGTH",
                        organ_id=qc.get("supplier_id"),
                        link_number=src_no or qc["qc_no"],
                        link_apply="",
                        remark=f"质检单 {qc['qc_no']} 不良品退货({disposition})：{defect_reason}",
                        items=[
                            {
                                "material_id": int(qc["material_id"]),
                                "depot_id": int(depot_id),
                                "qty": unqualified_qty,
                                "unit_price": unit_price,
                            }
                        ],
                        auto_approve=False,
                    )
                    next_status = 2

            cur.execute(
                """
                UPDATE erp_quality_inspection
                SET qualified_qty=%s, unqualified_qty=%s, defect_reason=%s, disposition=%s,
                    depot_id=%s, status=%s, result_in_bill_no=%s, result_return_bill_no=%s,
                    inspector=%s, update_user=%s
                WHERE id=%s AND tenant_id=%s
                """,
                (
                    qualified_qty, unqualified_qty, defect_reason[:500], disposition,
                    int(depot_id) if depot_id else None, next_status, result_in_no[:64], result_ret_no[:64],
                    _clean_str(payload.get("inspector") or qc.get("inspector") or username)[:64],
                    username[:64], qc_id, tenant_id,
                ),
            )
            cur.execute("SELECT * FROM erp_quality_inspection WHERE id = %s", (qc_id,))
            updated = cur.fetchone()
            conn.commit()
    return _serialize_row(updated)


def invalidate_quality_inspection(tenant_id: int, username: str, qc_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM erp_quality_inspection WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                (qc_id, tenant_id),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("质检单不存在")
            if int(row.get("status") or 0) != 0:
                raise ValueError("仅待检状态的质检单允许失效")
            cur.execute(
                "UPDATE erp_quality_inspection SET is_valid = 1, update_user = %s WHERE id = %s AND tenant_id = %s",
                (username[:64], qc_id, tenant_id),
            )
            conn.commit()
    return {"success": True, "id": qc_id, "is_valid": 1}


# ==============================================================================
# 三、委外加工单（Outsource / SMT 贴片加工单）领域服务
# ==============================================================================

def list_outsource_orders(tenant_id: int, status: str = "", q: str = "", is_valid: str = "0") -> List[Dict[str, Any]]:
    iv = _clean_str(is_valid).lower()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            clauses = ["tenant_id = %s"]
            if iv == "1":
                clauses.append("is_valid = 1")
            elif iv != "all":
                clauses.append("is_valid = 0")
            params: List[Any] = [tenant_id]
            if status and status != "ALL":
                clauses.append("status = %s")
                params.append(status)
            kw = _clean_str(q)
            if kw:
                like = f"%{kw}%"
                clauses.append("(wo_no LIKE %s OR bom_name LIKE %s OR vendor_name LIKE %s OR product_name LIKE %s OR plan_no LIKE %s)")
                params.extend([like, like, like, like, like])
            cur.execute(
                f"SELECT * FROM erp_outsource_order WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT 200",
                params,
            )
            return [_serialize_row(r) for r in (cur.fetchall() or [])]


def _get_factory_depot_stock_rows(cur, tenant_id: int, material_id: int) -> List[Dict[str, Any]]:
    """查询物料在全部本厂非平台仓的实时库存明细（与生产计划 _get_live_erp_stock_map 口径完全一致）。"""
    cur.execute(
        """
        SELECT d.id AS depot_id, d.name AS depot_name, COALESCE(d.depot_type, 'GENERAL') AS depot_type,
               COALESCE(SUM(cs.current_number), 0) AS qty
        FROM jsh_material_current_stock cs
        JOIN jsh_depot d ON d.id = cs.depot_id AND IFNULL(d.delete_flag, '0') != '1' AND IFNULL(d.enabled, 1) = 1
        WHERE cs.tenant_id = %s AND cs.material_id = %s AND IFNULL(cs.delete_flag, '0') != '1'
          AND IFNULL(d.depot_type, '') != 'PLATFORM'
          AND d.name NOT LIKE '%%速卖通%%' AND d.name != '贴片厂寄售仓'
        GROUP BY d.id, d.name, d.depot_type
        HAVING qty > 0
        ORDER BY
          CASE d.depot_type WHEN 'RAW' THEN 0 WHEN 'GENERAL' THEN 1 WHEN 'SEMI' THEN 2 ELSE 3 END,
          d.id ASC
        """,
        (tenant_id, material_id),
    )
    return cur.fetchall() or []


def _get_factory_stock_total(cur, tenant_id: int, material_id: int) -> float:
    """本厂全部非平台仓合计实时库存（与新增生产计划仓库剩余数量保持完全一致）。"""
    rows = _get_factory_depot_stock_rows(cur, tenant_id, material_id)
    return round(sum(_to_float(r.get("qty"), 0.0) for r in rows), 4)


def _get_material_mpq_map(cur, tenant_id: int, erp_material_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """查询 ERP 物料对应的最小包装量 (pack_qty, pack_unit)，优先取首选供应商同步后的物料主档 MPQ。"""
    mids = list({int(x) for x in (erp_material_ids or []) if x})
    if not mids:
        return {}
    ph = ",".join(["%s"] * len(mids))
    out: Dict[int, Dict[str, Any]] = {}
    try:
        cur.execute(
            f"""
            SELECT erp_material_id, pack_qty, pack_unit
            FROM cs_erp_bom_material
            WHERE tenant_id = %s AND erp_material_id IN ({ph}) AND is_valid = 0
            ORDER BY id DESC
            """,
            [tenant_id, *mids],
        )
        for r in cur.fetchall() or []:
            emid = int(r["erp_material_id"])
            if emid not in out:
                out[emid] = {
                    "pack_qty": max(1.0, _to_float(r.get("pack_qty"), 1.0)),
                    "pack_unit": _clean_str(r.get("pack_unit") or "盘") or "盘",
                }
    except Exception:
        pass
    return out


def _calc_pack_issue_qty(req_qty: float, pack_qty: float) -> Tuple[float, int]:
    """按最小包装向上取整计算整包发料数量与包数 (suggested_qty, pack_count)。"""
    need = max(0.0, float(req_qty or 0.0))
    pq = max(1.0, float(pack_qty or 1.0))
    if need <= 1e-9:
        return 0.0, 0
    if pq <= 1.0 + 1e-9:
        q = float(math.ceil(need - 1e-9))
        return q, int(q)
    packs = int(math.ceil(need / pq - 1e-9))
    return round(packs * pq, 4), packs


def get_outsource_order_detail(tenant_id: int, wo_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (wo_id, tenant_id),
            )
            wo = cur.fetchone()
            if not wo:
                raise ValueError("委外加工单不存在")
            cur.execute(
                """
                SELECT om.*, IFNULL(m.position, '') AS shelf_position
                FROM erp_outsource_material om
                LEFT JOIN jsh_material m ON m.id = om.material_id
                WHERE om.outsource_id = %s AND om.is_valid = 0
                ORDER BY CASE WHEN IFNULL(m.position, '') = '' THEN 1 ELSE 0 END, m.position ASC, om.id ASC
                """,
                (wo_id,),
            )
            raw_mats = cur.fetchall() or []
            mpq_map = _get_material_mpq_map(cur, tenant_id, [int(m["material_id"]) for m in raw_mats if m.get("material_id")])
            mats = []
            for m in raw_mats:
                d = _serialize_row(m)
                emid = int(m["material_id"])
                d["live_stock"] = _get_factory_stock_total(cur, tenant_id, emid)
                mpq = mpq_map.get(emid) or {"pack_qty": 1.0, "pack_unit": "盘"}
                pq = max(1.0, float(mpq["pack_qty"]))
                pu = mpq["pack_unit"]
                req_q = _to_float(m.get("required_qty"), 0.0)
                sug_q, packs = _calc_pack_issue_qty(req_q, pq)
                d["pack_qty"] = pq
                d["pack_unit"] = pu
                d["pack_count"] = packs if pq > 1.0 + 1e-9 else 0
                d["suggested_issue_qty"] = sug_q
                mats.append(d)

            # 查询该委外单的分批完工入库单（QTRK）与 FQC 送检记录（ZJD）
            wo_no_str = _clean_str(wo.get("wo_no"))
            completions: List[Dict[str, Any]] = []
            cur.execute(
                """
                SELECT dh.id, dh.number AS bill_no, dh.status, dh.oper_time, dh.remark,
                       di.oper_number AS qty, di.unit_price, di.all_price,
                       IFNULL(d.name, '') AS depot_name, IFNULL(m.name, '') AS material_name
                FROM jsh_depot_head dh
                JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
                LEFT JOIN jsh_depot d ON d.id = di.depot_id
                LEFT JOIN jsh_material m ON m.id = di.material_id
                WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '其它'
                  AND dh.link_number = %s AND IFNULL(dh.delete_flag,'0') != '1'
                  AND (IFNULL(dh.remark,'') LIKE %s OR di.material_id = %s)
                ORDER BY dh.id DESC
                """,
                (tenant_id, wo_no_str, "%完工%", int(wo.get("product_material_id") or 0)),
            )
            for cr in cur.fetchall() or []:
                s = _serialize_row(cr)
                completions.append({
                    "record_type": "INBOUND",
                    "type_label": "完工直接入库",
                    "bill_no": _clean_str(s.get("bill_no")),
                    "depot_name": _clean_str(s.get("depot_name")),
                    "material_name": _clean_str(s.get("material_name")),
                    "qty": round(_to_float(s.get("qty"), 0.0), 4),
                    "unit_price": round(_to_float(s.get("unit_price"), 0.0), 6),
                    "all_price": round(_to_float(s.get("all_price"), 0.0), 6),
                    "status_label": "已审核入库" if str(s.get("status")) == "1" else "待仓库审核上架",
                    "oper_time": s.get("oper_time") or "",
                    "remark": _clean_str(s.get("remark")),
                })
            # 查询该委外单的多余原料退库记录（兼容历史 QTRK 及新前缀 TLRK）
            returns: List[Dict[str, Any]] = []
            cur.execute(
                """
                SELECT dh.id, dh.number AS bill_no, dh.status, dh.oper_time, dh.remark,
                       di.oper_number AS qty,
                       IFNULL(d.name, '') AS depot_name,
                       IFNULL(m.name, '') AS material_name,
                       IFNULL(m.standard, '') AS material_spec
                FROM jsh_depot_head dh
                JOIN jsh_depot_item di ON di.header_id = dh.id AND IFNULL(di.delete_flag,'0') != '1'
                LEFT JOIN jsh_depot d ON d.id = di.depot_id
                LEFT JOIN jsh_material m ON m.id = di.material_id
                WHERE dh.tenant_id = %s AND dh.type = '入库' AND dh.sub_type = '其它'
                  AND dh.link_number = %s AND IFNULL(dh.delete_flag,'0') != '1'
                  AND (dh.number LIKE 'TLRK%%' OR IFNULL(dh.remark,'') LIKE '%%退库%%' OR IFNULL(dh.remark,'') LIKE '%%退料%%')
                ORDER BY dh.id DESC, di.id ASC
                """,
                (tenant_id, wo_no_str),
            )
            for rr in cur.fetchall() or []:
                s = _serialize_row(rr)
                returns.append({
                    "bill_no": _clean_str(s.get("bill_no")),
                    "depot_name": _clean_str(s.get("depot_name")),
                    "material_name": _clean_str(s.get("material_name")),
                    "material_spec": _clean_str(s.get("material_spec")),
                    "qty": round(_to_float(s.get("qty"), 0.0), 4),
                    "status_label": "已审核入库" if str(s.get("status")) == "1" else "待仓库审核上架",
                    "oper_time": s.get("oper_time") or "",
                    "remark": _clean_str(s.get("remark")),
                })
            cur.execute(
                """
                SELECT q.id, q.qc_no AS bill_no, q.status, q.disposition, q.inspect_qty,
                       q.qualified_qty, q.unqualified_qty, q.material_name, q.remark, q.create_time,
                       q.result_in_bill_no, q.defect_reason,
                       IFNULL(d.name, '') AS depot_name
                FROM erp_quality_inspection q
                LEFT JOIN jsh_depot d ON d.id = q.depot_id
                WHERE q.tenant_id = %s AND q.source_bill_type = 'OUTSOURCE'
                  AND q.source_bill_no = %s AND q.is_valid = 0
                ORDER BY q.id DESC
                """,
                (tenant_id, wo_no_str),
            )
            for qr in cur.fetchall() or []:
                s = _serialize_row(qr)
                qst = int(s.get("status") or 0)
                disp = _clean_str(s.get("disposition")).upper()
                q_qty = round(_to_float(s.get("qualified_qty"), 0.0), 4)
                uq_qty = round(_to_float(s.get("unqualified_qty"), 0.0), 4)
                res_in_no = _clean_str(s.get("result_in_bill_no"))
                if qst == 0:
                    st_lbl = "FQC待检"
                elif disp == "REJECT":
                    st_lbl = "质检不合格(拒收)"
                elif disp == "REWORK":
                    st_lbl = "质检不合格(返工)"
                elif disp == "ACCEPT" and q_qty > 0:
                    st_lbl = "部分合格待上架" if uq_qty > 0 else "已合格待上架"
                    if res_in_no:
                        cur.execute(
                            "SELECT status FROM jsh_depot_head WHERE tenant_id=%s AND number=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                            (tenant_id, res_in_no),
                        )
                        if str((cur.fetchone() or {}).get("status") or "0") == "1":
                            st_lbl = "部分合格已入库" if uq_qty > 0 else "已合格入库"
                else:
                    st_lbl = "质检不合格"
                rem_txt = _clean_str(s.get("defect_reason")) or _clean_str(s.get("remark"))
                completions.append({
                    "record_type": "FQC",
                    "type_label": "FQC 成品送检",
                    "bill_no": _clean_str(s.get("bill_no")),
                    "depot_name": _clean_str(s.get("depot_name")),
                    "material_name": _clean_str(s.get("material_name")),
                    "qty": round(_to_float(s.get("inspect_qty"), 0.0), 4),
                    "qualified_qty": q_qty,
                    "unqualified_qty": uq_qty,
                    "unit_price": round(_to_float(wo.get("bom_unit_cost"), 0.0), 6),
                    "all_price": 0.0,
                    "status_label": st_lbl,
                    "oper_time": s.get("create_time") or "",
                    "remark": rem_txt,
                })
            completions.sort(key=lambda x: str(x.get("oper_time") or ""), reverse=True)
    order_dict = _serialize_row(wo)
    return {**order_dict, "order": order_dict, "materials": mats, "completions": completions, "returns": returns}


def _sync_production_plan_status_in_tx(cur, tenant_id: int, plan_no: str, username: str = "system") -> None:
    """根据关联的多条委外加工单进度自动同步生产计划状态（支持分厂并行与半成品->成品多工序串行）：
    - 0 条有效委外单 -> PENDING
    - 有有效委外单且全部 COMPLETED，且目标为最终成品(非SEMI)的累计完工套数 >= 计划套数 -> COMPLETED
    - 其余情况（含仅半成品工序完工或仍有进行中委外单）-> IN_PROGRESS
    """
    pno = _clean_str(plan_no)
    if not pno:
        return
    cur.execute(
        "SELECT id, plan_qty, status FROM cs_erp_production_plan WHERE tenant_id = %s AND plan_no = %s AND is_valid = 0 LIMIT 1",
        (tenant_id, pno),
    )
    plan = cur.fetchone()
    if not plan:
        return
    cur_st = _clean_str(plan.get("status")).upper()
    if cur_st == "CANCELLED":
        return
    cur.execute(
        """
        SELECT wo.status,
               COALESCE(wo.completed_qty, 0) AS completed_qty,
               UPPER(IFNULL(m.material_type, 'PRODUCT')) AS target_type
        FROM erp_outsource_order wo
        LEFT JOIN jsh_material m ON m.id = wo.product_material_id
        WHERE wo.tenant_id = %s AND wo.plan_no = %s AND wo.is_valid = 0
        """,
        (tenant_id, pno),
    )
    wos = cur.fetchall() or []
    if not wos:
        next_st = "PENDING"
    else:
        all_completed = all(_clean_str(w.get("status")).upper() == "COMPLETED" for w in wos)
        product_done = sum(
            _to_float(w.get("completed_qty"), 0.0)
            for w in wos
            if _clean_str(w.get("target_type") or "PRODUCT").upper() != "SEMI"
        )
        plan_qty = _to_float(plan.get("plan_qty"), 0.0)
        if all_completed and product_done > 0 and (plan_qty <= 0 or product_done + 1e-6 >= plan_qty):
            next_st = "COMPLETED"
        else:
            next_st = "IN_PROGRESS"
    if next_st != cur_st:
        cur.execute(
            "UPDATE cs_erp_production_plan SET status = %s, update_user = %s WHERE id = %s",
            (next_st, _clean_str(username)[:64], int(plan["id"])),
        )


def create_outsource_order(tenant_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """创建委外加工单（严守生产领域边界：仅管理生产计划/BOM、加工厂与加工套数，不耦合仓库配置）。"""
    bom_id = payload.get("bom_id")
    plan_qty = round(_to_float(payload.get("plan_qty"), 0.0), 4)
    if plan_qty <= 0:
        raise ValueError("计划委外加工数量必须大于 0")
    vendor_id = payload.get("vendor_id")
    vendor_name = _clean_str(payload.get("vendor_name"))
    if not vendor_id:
        raise ValueError("请选择委外加工厂")
    product_material_id = payload.get("product_material_id")
    if not product_material_id or not str(product_material_id).isdigit() or int(product_material_id) <= 0:
        raise ValueError("请选择或新建目标产品（半成品 / 成品）")
    product_material_id = int(product_material_id)
    plan_no = _clean_str(payload.get("plan_no"))
    remark = _clean_str(payload.get("remark"))
    material_scope = _clean_str(payload.get("material_scope") or "ALL").upper()
    if material_scope not in ("ALL", "SHARED", "EXCLUSIVE"):
        material_scope = "ALL"

    with _erp_db() as conn:
        with conn.cursor() as cur:
            if vendor_id and not vendor_name:
                cur.execute("SELECT supplier FROM jsh_supplier WHERE id = %s AND tenant_id = %s LIMIT 1", (int(vendor_id), tenant_id))
                vr = cur.fetchone()
                vendor_name = _clean_str(vr.get("supplier")) if vr else ""

            bom_name = ""
            product_material_id = payload.get("product_material_id")
            product_name = _clean_str(payload.get("product_name"))
            bom_unit_cost = 0.0
            mat_rows_to_insert: List[Dict[str, Any]] = []

            if bom_id:
                cur.execute(
                    "SELECT id, bom_name, material_bar_code, material_name, total_cost FROM cs_erp_bom WHERE id = %s AND tenant_id = %s LIMIT 1",
                    (int(bom_id), tenant_id),
                )
                bom = cur.fetchone()
                if not bom:
                    raise ValueError("所选 BOM 不存在")
                bom_name = _clean_str(bom.get("bom_name"))
                bar_code = _clean_str(bom.get("material_bar_code"))
                if not product_material_id and bar_code:
                    cur.execute(
                        "SELECT material_id FROM jsh_material_extend WHERE tenant_id = %s AND bar_code = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                        (tenant_id, bar_code),
                    )
                    me_r = cur.fetchone()
                    if me_r and me_r.get("material_id"):
                        product_material_id = int(me_r["material_id"])
                if not product_name:
                    product_name = _clean_str(bom.get("material_name")) or bom_name
                bom_unit_cost = _to_float(bom.get("total_cost"), 0.0)

                cur.execute(
                    """
                    SELECT bi.id, bi.unit_qty, bi.loss_rate, bi.unit_price, bi.part_name, bi.spec, bi.unit,
                           bi.lcsc_code, bi.mpn, bi.footprint,
                           COALESCE(bi.item_scope, 'SHARED') AS item_scope,
                           bm.erp_material_id
                    FROM cs_erp_bom_item bi
                    LEFT JOIN cs_erp_bom_material bm ON bm.id = bi.master_material_id
                    WHERE bi.bom_id = %s AND bi.is_valid = 0 AND IFNULL(bi.supply_status, 'NORMAL') != 'DNP'
                    ORDER BY bi.id ASC
                    """,
                    (int(bom_id),),
                )
                unbound_parts: List[str] = []
                for bi in cur.fetchall() or []:
                    bi_scope = _clean_str(bi.get("item_scope") or "SHARED").upper()
                    if bi_scope not in ("SHARED", "EXCLUSIVE"):
                        bi_scope = "SHARED"
                    if material_scope in ("SHARED", "EXCLUSIVE") and bi_scope != material_scope:
                        continue
                    part_name = _clean_str(bi.get("part_name") or bi.get("spec"))
                    spec = _clean_str(bi.get("spec"))
                    erp_mid = bi.get("erp_material_id")
                    # 若未绑定或绑定到了已失效物料，按条码/名称自动匹配 ERP 原生主档
                    if erp_mid:
                        cur.execute(
                            "SELECT id FROM jsh_material WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0') != '1' LIMIT 1",
                            (int(erp_mid), tenant_id),
                        )
                        if not cur.fetchone():
                            erp_mid = None
                    if not erp_mid:
                        codes = [c for c in dict.fromkeys([_clean_str(bi.get("lcsc_code")), _clean_str(bi.get("mpn"))]) if c]
                        if codes:
                            ph = ",".join(["%s"] * len(codes))
                            cur.execute(
                                f"""
                                SELECT me.material_id FROM jsh_material_extend me
                                JOIN jsh_material m ON m.id = me.material_id
                                WHERE me.tenant_id = %s AND me.bar_code IN ({ph})
                                  AND IFNULL(me.delete_Flag,'0') != '1' AND IFNULL(m.delete_flag,'0') != '1'
                                ORDER BY CASE WHEN IFNULL(m.remark,'') != 'BOM物料中心自动同步' THEN 0 ELSE 1 END, m.id ASC
                                LIMIT 1
                                """,
                                [tenant_id, *codes],
                            )
                            r_c = cur.fetchone()
                            if r_c and r_c.get("material_id"):
                                erp_mid = int(r_c["material_id"])
                    if not erp_mid and part_name:
                        if spec:
                            # 含规格时必须严格匹配规格，避免同名不同规格物料（如多种电容/电阻/电感/IC）串绑
                            cur.execute(
                                """
                                SELECT m.id FROM jsh_material m
                                WHERE m.tenant_id = %s AND m.name = %s
                                  AND TRIM(IFNULL(m.standard, '')) = %s
                                  AND IFNULL(m.delete_flag,'0') != '1'
                                ORDER BY
                                  CASE WHEN IFNULL(m.remark,'') != 'BOM物料中心自动同步' THEN 0 ELSE 1 END,
                                  m.id ASC
                                LIMIT 1
                                """,
                                (tenant_id, part_name, spec),
                            )
                        else:
                            cur.execute(
                                """
                                SELECT m.id FROM jsh_material m
                                WHERE m.tenant_id = %s AND m.name = %s
                                  AND TRIM(IFNULL(m.standard, '')) = ''
                                  AND IFNULL(m.delete_flag,'0') != '1'
                                ORDER BY
                                  CASE WHEN IFNULL(m.remark,'') != 'BOM物料中心自动同步' THEN 0 ELSE 1 END,
                                  m.id ASC
                                LIMIT 1
                                """,
                                (tenant_id, part_name),
                            )
                        r_n = cur.fetchone()
                        if r_n and r_n.get("id"):
                            erp_mid = int(r_n["id"])
                    if not erp_mid:
                        # 纯人工/加工费项无需发实物原料；实物原料若尚未关联则自动补齐物料主档并回写绑定
                        if _is_exclusive_fee_only(part_name, spec):
                            continue
                        from backend.erp_bom import _resolve_master_material_id, _ensure_erp_material_for_bom_material
                        auto_mid = _resolve_master_material_id(cur, tenant_id, bi, create_if_missing=True)
                        if auto_mid:
                            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (int(auto_mid), tenant_id))
                            mrow = cur.fetchone()
                            if mrow:
                                erp_mid = _ensure_erp_material_for_bom_material(cur, tenant_id, mrow)
                                if bi.get("id"):
                                    cur.execute("UPDATE cs_erp_bom_item SET master_material_id = %s WHERE id = %s", (int(auto_mid), int(bi["id"])))
                        if not erp_mid:
                            unbound_parts.append(part_name or spec or "未命名物料")
                            continue
                    u_qty = _to_float(bi.get("unit_qty"), 0.0)
                    loss = _to_float(bi.get("loss_rate"), 0.0)
                    raw_req = round(u_qty * plan_qty * (1.0 + loss / 100.0), 4)
                    if raw_req <= 0:
                        continue
                    # 损耗尾数小于 0.05 且已有整数基数时不虚高进位（例如 10.002 -> 10，10.2 -> 11）
                    if raw_req - math.floor(raw_req) < 0.05 and math.floor(raw_req) >= 1:
                        req_qty = float(math.floor(raw_req))
                    else:
                        req_qty = float(math.ceil(raw_req - 1e-9))
                    mat_rows_to_insert.append(
                        {
                            "material_id": int(erp_mid),
                            "material_name": part_name[:200],
                            "material_spec": spec[:200],
                            "unit": _clean_str(bi.get("unit") or "PCS")[:32],
                            "unit_qty": u_qty,
                            "required_qty": float(req_qty),
                            "unit_price": _to_float(bi.get("unit_price"), 0.0),
                            "item_scope": bi_scope,
                        }
                    )
                if unbound_parts:
                    raise ValueError("以下 BOM 原料尚未关联 ERP 物料主档，禁止创建委外单：" + "、".join(unbound_parts[:5]))
                if material_scope in ("SHARED", "EXCLUSIVE") and not mat_rows_to_insert:
                    lbl = "通用物料" if material_scope == "SHARED" else "本品专属"
                    raise ValueError(f"当前 BOM 下没有可发的「{lbl}」实物原料，请先在 BOM 中维护或切换发料范围")
            elif payload.get("materials"):
                for m in payload["materials"]:
                    mid = int(m["material_id"])
                    cur.execute("SELECT name, standard, unit FROM jsh_material WHERE id = %s LIMIT 1", (mid,))
                    mr = cur.fetchone() or {}
                    req_qty = round(_to_float(m.get("required_qty"), 0.0), 4)
                    if req_qty <= 0:
                        continue
                    u_price = _to_float(m.get("unit_price"), 0.0)
                    u_qty = _to_float(m.get("unit_qty"), req_qty / plan_qty)
                    bom_unit_cost += u_qty * u_price
                    mat_rows_to_insert.append(
                        {
                            "material_id": mid,
                            "material_name": _clean_str(m.get("material_name") or mr.get("name"))[:200],
                            "material_spec": _clean_str(m.get("material_spec") or mr.get("standard"))[:200],
                            "unit": _clean_str(m.get("unit") or mr.get("unit") or "PCS")[:32],
                            "unit_qty": u_qty,
                            "required_qty": req_qty,
                            "unit_price": u_price,
                        }
                    )

            if product_material_id and not product_name:
                cur.execute("SELECT name FROM jsh_material WHERE id = %s LIMIT 1", (int(product_material_id),))
                pr = cur.fetchone()
                product_name = _clean_str(pr.get("name")) if pr else ""

            wo_no = _next_seq_no(cur, "WWJG", "erp_outsource_order", "wo_no")
            cur.execute(
                """
                INSERT INTO erp_outsource_order (
                  tenant_id, wo_no, bom_id, bom_name, plan_no,
                  vendor_id, vendor_name, product_material_id, product_name,
                  plan_qty, completed_qty, bom_unit_cost, total_process_fee,
                  status, remark, create_user, update_user, is_valid
                ) VALUES (
                  %s, %s, %s, %s, %s,
                  %s, %s, %s, %s,
                  %s, 0, %s, 0,
                  'DRAFT', %s, %s, %s, 0
                )
                """,
                (
                    tenant_id, wo_no, int(bom_id) if bom_id else None, bom_name[:200], plan_no[:64],
                    int(vendor_id) if vendor_id else None, vendor_name[:120],
                    int(product_material_id) if product_material_id else None, product_name[:200],
                    plan_qty, round(bom_unit_cost, 6),
                    remark[:500], username[:64], username[:64],
                ),
            )
            wo_id = int(cur.lastrowid)

            for mr in mat_rows_to_insert:
                cur.execute(
                    """
                    INSERT INTO erp_outsource_material (
                      tenant_id, outsource_id, material_id, material_name, material_spec,
                      unit, unit_qty, required_qty, issued_qty, returned_qty, unit_price,
                      item_scope, create_user, update_user, is_valid
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0,0,%s,%s,%s,%s,0)
                    """,
                    (
                        tenant_id, wo_id, mr["material_id"], mr["material_name"], mr["material_spec"],
                        mr["unit"], mr["unit_qty"], mr["required_qty"], mr["unit_price"],
                        mr.get("item_scope") or "SHARED", username[:64], username[:64],
                    ),
                )
            if plan_no:
                _sync_production_plan_status_in_tx(cur, tenant_id, plan_no, username)
            conn.commit()
    return get_outsource_order_detail(tenant_id, wo_id)


def issue_outsource_materials(
    tenant_id: int,
    user_id: int,
    username: str,
    wo_id: int,
    raw_depot_id: Optional[int] = None,
    auto_approve: bool = True,
    issue_mode: str = "PACK",
    item_quantities: Optional[Any] = None,
) -> Dict[str, Any]:
    """委外加工单发料：支持按最小包装整包发料(PACK)或按BOM理论数量发料(EXACT)及逐行手工微调；校验全厂库存充足 -> 生成其它出库单(QTCK)。"""
    mode = _clean_str(issue_mode or "PACK").upper()
    if mode not in ("PACK", "EXACT"):
        mode = "PACK"
    override_map: Dict[int, float] = {}
    if isinstance(item_quantities, dict):
        for k, v in item_quantities.items():
            try:
                qv = _to_float(v, 0.0)
                if qv > 0:
                    override_map[int(k)] = round(qv, 4)
            except Exception:
                pass
    elif isinstance(item_quantities, list):
        for row in item_quantities:
            if isinstance(row, dict) and row.get("id") is not None:
                try:
                    qv = _to_float(row.get("issue_qty"), 0.0)
                    if qv > 0:
                        override_map[int(row["id"])] = round(qv, 4)
                except Exception:
                    pass

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1 FOR UPDATE",
                (wo_id, tenant_id),
            )
            wo = cur.fetchone()
            if not wo:
                raise ValueError("委外加工单不存在")
            if wo.get("status") != "DRAFT":
                raise ValueError("当前状态不允许重复发料")

            explicit_depot_id = int(raw_depot_id) if raw_depot_id else None

            cur.execute(
                """
                SELECT om.*, IFNULL(m.position, '') AS shelf_position
                FROM erp_outsource_material om
                LEFT JOIN jsh_material m ON m.id = om.material_id
                WHERE om.outsource_id = %s AND om.is_valid = 0
                ORDER BY CASE WHEN IFNULL(m.position, '') = '' THEN 1 ELSE 0 END, m.position ASC, om.id ASC
                """,
                (wo_id,),
            )
            mats = cur.fetchall() or []
            if not mats:
                raise ValueError("委外加工单没有可发料的原料明细")

            mpq_map = _get_material_mpq_map(cur, tenant_id, [int(m["material_id"]) for m in mats if m.get("material_id")])

            # 先全量预校验库存，确保原子性，不出现部分扣减（未指定单一仓库时按本厂非平台仓自动分配扣库，与生产计划口径一致）
            shortages: List[str] = []
            voucher_items: List[Dict[str, Any]] = []
            issued_qty_by_row: Dict[int, float] = {}
            for m in mats:
                om_id = int(m["id"])
                mid = int(m["material_id"])
                req_qty = _to_float(m.get("required_qty"), 0.0)
                if req_qty <= 0:
                    continue
                mpq = mpq_map.get(mid) or {"pack_qty": 1.0, "pack_unit": "盘"}
                pq = max(1.0, float(mpq["pack_qty"]))
                pu = mpq["pack_unit"]
                if om_id in override_map:
                    issue_qty = override_map[om_id]
                elif mode == "PACK" and pq > 1.0 + 1e-9:
                    issue_qty, _ = _calc_pack_issue_qty(req_qty, pq)
                else:
                    issue_qty = req_qty
                issued_qty_by_row[om_id] = issue_qty

                item_remark = f"委外加工 {wo['wo_no']} 发料"
                if pq > 1.0 + 1e-9 and abs(issue_qty - req_qty) > 1e-6:
                    packs_label = round(issue_qty / pq, 2)
                    packs_str = str(int(packs_label)) if abs(packs_label - int(packs_label)) < 1e-6 else f"{packs_label:g}"
                    item_remark = f"委外加工 {wo['wo_no']} 整包发料({packs_str}{pu}×{pq:g}{m.get('unit') or 'PCS'}, 理论需{req_qty:g})"

                item_unit_price = _to_float(m.get("unit_price"), 0.0)
                if item_unit_price <= 0:
                    cur.execute(
                        """
                        SELECT COALESCE(
                            NULLIF((SELECT bm.std_price FROM cs_erp_bom_material bm WHERE bm.tenant_id=%s AND bm.erp_material_id=%s AND bm.is_valid=0 ORDER BY bm.id DESC LIMIT 1), 0),
                            (SELECT me.purchase_decimal FROM jsh_material_extend me WHERE me.material_id=%s AND IFNULL(me.delete_flag,'0')!='1' ORDER BY me.default_flag DESC, me.id ASC LIMIT 1),
                            0
                        ) AS up
                        """,
                        (tenant_id, mid, mid),
                    )
                    item_unit_price = round(_to_float((cur.fetchone() or {}).get("up"), 0.0), 6)

                if explicit_depot_id:
                    live_stock = _get_material_stock_in_depot(cur, tenant_id, mid, explicit_depot_id)
                    if live_stock + 1e-6 < issue_qty:
                        shortages.append(f"{m.get('material_name') or mid}(实发{issue_qty:g}, 存{live_stock:g})")
                    else:
                        voucher_items.append(
                            {
                                "material_id": mid,
                                "depot_id": explicit_depot_id,
                                "unit": m.get("unit") or "PCS",
                                "qty": issue_qty,
                                "unit_price": item_unit_price,
                                "all_price": round(issue_qty * item_unit_price, 6),
                                "remark": item_remark,
                            }
                        )
                else:
                    depot_rows = _get_factory_depot_stock_rows(cur, tenant_id, mid)
                    live_stock = round(sum(_to_float(r.get("qty"), 0.0) for r in depot_rows), 4)
                    if live_stock + 1e-6 < issue_qty:
                        shortages.append(f"{m.get('material_name') or mid}(实发{issue_qty:g}, 存{live_stock:g})")
                    else:
                        need_left = issue_qty
                        for dr in depot_rows:
                            if need_left <= 1e-6:
                                break
                            avail = _to_float(dr.get("qty"), 0.0)
                            take = round(min(need_left, avail), 4)
                            if take > 0:
                                voucher_items.append(
                                    {
                                        "material_id": mid,
                                        "depot_id": int(dr["depot_id"]),
                                        "unit": m.get("unit") or "PCS",
                                        "qty": take,
                                        "unit_price": item_unit_price,
                                        "all_price": round(take * item_unit_price, 6),
                                        "remark": item_remark,
                                    }
                                )
                                need_left = round(need_left - take, 4)
            if shortages:
                raise ValueError("原材料仓库存不足，禁止发料：" + "；".join(shortages[:5]))

            mode_tag = "整包发料" if mode == "PACK" else "按需发料"
            _, issue_bill_no = _create_jsh_voucher_in_tx(
                cur=cur,
                tenant_id=tenant_id,
                user_id=user_id,
                bill_type="出库",
                sub_type="其它",
                prefix="QTCK",
                organ_id=wo.get("vendor_id"),
                link_number=wo["wo_no"],
                link_apply="",
                remark=f"委外加工单 {wo['wo_no']} {mode_tag}出库至 {wo.get('vendor_name') or '加工厂'}",
                items=voucher_items,
                auto_approve=bool(auto_approve),
            )
            for m in mats:
                om_id = int(m["id"])
                actual_q = issued_qty_by_row.get(om_id, _to_float(m.get("required_qty"), 0.0))
                cur.execute(
                    "UPDATE erp_outsource_material SET issued_qty = %s, update_user = %s WHERE id = %s",
                    (actual_q, username[:64], om_id),
                )
            cur.execute(
                "UPDATE erp_outsource_order SET status = 'ISSUED', issue_bill_no = %s, update_user = %s WHERE id = %s",
                (issue_bill_no, username[:64], wo_id),
            )
            conn.commit()
    return get_outsource_order_detail(tenant_id, wo_id)


def complete_outsource_order(
    tenant_id: int,
    user_id: int,
    username: str,
    wo_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """委外加工单分批完工入库：生成成品其它入库单(QTRK)增加成品仓库存，按 BOM料费+加工费 核算入库成本。"""
    complete_qty = round(_to_float(payload.get("complete_qty"), 0.0), 4)
    if complete_qty <= 0:
        raise ValueError("本次完工数量必须大于 0")
    need_fqc = bool(payload.get("need_fqc", False))

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1 FOR UPDATE",
                (wo_id, tenant_id),
            )
            wo = cur.fetchone()
            if not wo:
                raise ValueError("委外加工单不存在")
            if wo.get("status") not in ("ISSUED", "PARTIAL_DONE"):
                raise ValueError("仅「加工中」或「部分完工」状态的委外加工单支持完工入库")
            if not wo.get("product_material_id"):
                # 1) 优先取前端完工弹窗选择的成品ID；2) 其次尝试按 BOM product_barcode 查找；3) 仍未绑定则自动创建成品主档并回绑
                resolved_pm_id = int(payload.get("product_material_id") or 0)
                resolved_pm_name = ""
                if resolved_pm_id > 0:
                    cur.execute(
                        "SELECT id, name FROM jsh_material WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                        (resolved_pm_id, tenant_id),
                    )
                    mr = cur.fetchone()
                    if mr:
                        resolved_pm_name = _clean_str(mr.get("name"))
                    else:
                        resolved_pm_id = 0
                if not resolved_pm_id and wo.get("bom_id"):
                    cur.execute("SELECT material_bar_code, bom_name FROM cs_erp_bom WHERE id=%s AND tenant_id=%s LIMIT 1", (int(wo["bom_id"]), tenant_id))
                    br = cur.fetchone() or {}
                    pbc = _clean_str(br.get("material_bar_code"))
                    if pbc:
                        cur.execute(
                            """
                            SELECT m.id, m.name FROM jsh_material_extend me
                            JOIN jsh_material m ON m.id = me.material_id
                            WHERE me.tenant_id=%s AND me.bar_code=%s AND IFNULL(me.delete_flag,'0')!='1' AND IFNULL(m.delete_flag,'0')!='1'
                            LIMIT 1
                            """,
                            (tenant_id, pbc),
                        )
                        mr2 = cur.fetchone()
                        if mr2:
                            resolved_pm_id = int(mr2["id"])
                            resolved_pm_name = _clean_str(mr2.get("name"))
                if not resolved_pm_id:
                    auto_name = _clean_str(wo.get("bom_name") or f"委外成品-{wo['wo_no']}")[:100]
                    auto_bc = allocate_next_material_barcodes(tenant_id, 1, "FG-")[0]
                    bom_cost = round(max(0.01, _to_float(wo.get("bom_unit_cost"), 0.0)), 6)
                    cur.execute(
                        """
                        INSERT INTO jsh_material (name, unit, material_type, enabled, tenant_id, delete_flag, is_valid, remark)
                        VALUES (%s, '套', 'PRODUCT', b'1', %s, '0', 0, %s)
                        """,
                        (auto_name, tenant_id, f"委外加工单 {wo['wo_no']} 完工自动创建成品"),
                    )
                    resolved_pm_id = int(cur.lastrowid)
                    resolved_pm_name = auto_name
                    cur.execute(
                        """
                        INSERT INTO jsh_material_extend (
                          material_id, bar_code, commodity_unit, purchase_decimal, commodity_decimal,
                          wholesale_decimal, low_decimal, default_flag, create_time, create_serial,
                          update_serial, tenant_id, delete_flag, is_valid
                        ) VALUES (%s, %s, '套', %s, %s, %s, %s, '1', NOW(), %s, %s, %s, '0', 0)
                        """,
                        (resolved_pm_id, auto_bc, bom_cost, bom_cost, bom_cost, bom_cost, username[:64], username[:64], tenant_id),
                    )
                    if wo.get("bom_id"):
                        cur.execute(
                            "UPDATE cs_erp_bom SET material_bar_code=%s, material_name=%s WHERE id=%s AND tenant_id=%s",
                            (auto_bc, auto_name[:200], int(wo["bom_id"]), tenant_id),
                        )
                cur.execute(
                    "UPDATE erp_outsource_order SET product_material_id=%s, product_name=%s WHERE id=%s AND tenant_id=%s",
                    (resolved_pm_id, resolved_pm_name[:200], wo_id, tenant_id),
                )
                wo["product_material_id"] = resolved_pm_id
                wo["product_name"] = resolved_pm_name

            plan_qty = _to_float(wo.get("plan_qty"), 0.0)
            done_qty = _to_float(wo.get("completed_qty"), 0.0)
            remain_qty = round(plan_qty - done_qty, 4)
            if complete_qty > remain_qty + 1e-6:
                raise ValueError(f"禁止超完工：剩余待完工 {remain_qty}，本次提交 {complete_qty}")

            fin_depot_id = int(payload["finished_depot_id"]) if payload.get("finished_depot_id") else _get_default_depot_id(cur, tenant_id, "FINISHED")
            if not fin_depot_id:
                raise ValueError("未配置入库仓库")

            batch_fee = round(max(0.0, _to_float(payload.get("batch_process_fee"), 0.0)), 6)
            unit_fee = round(batch_fee / complete_qty, 6) if batch_fee > 0 else 0.0
            unit_cost = round(_to_float(wo.get("bom_unit_cost"), 0.0) + unit_fee, 6)
            created_qc_no = ""
            created_in_no = ""

            if need_fqc:
                # 发起 FQC 成品检验单，待检验通过后再由质检单自动入库
                qc_no = _next_seq_no(cur, "ZJD", "erp_quality_inspection", "qc_no")
                cur.execute(
                    """
                    INSERT INTO erp_quality_inspection (
                      tenant_id, qc_no, qc_type, source_bill_type, source_bill_no,
                      material_id, material_name, supplier_id, supplier_name, depot_id,
                      inspect_qty, disposition, status, inspector, remark,
                      create_user, update_user, is_valid
                    ) VALUES (%s,%s,'FQC','OUTSOURCE',%s,%s,%s,%s,%s,%s,%s,'PENDING',0,%s,%s,%s,%s,0)
                    """,
                    (
                        tenant_id, qc_no, wo["wo_no"],
                        int(wo["product_material_id"]), _clean_str(wo.get("product_name"))[:200],
                        wo.get("vendor_id"), _clean_str(wo.get("vendor_name"))[:120],
                        fin_depot_id, complete_qty, username[:64],
                        f"委外加工单 {wo['wo_no']} 完工送检", username[:64], username[:64],
                    ),
                )
                created_qc_no = qc_no
            else:
                _, created_in_no = _create_jsh_voucher_in_tx(
                    cur=cur,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    bill_type="入库",
                    sub_type="其它",
                    prefix="WGRK",
                    organ_id=wo.get("vendor_id"),
                    link_number=wo["wo_no"],
                    link_apply="",
                    remark=f"委外加工单 {wo['wo_no']} 完工入库" + (f"（本批加工费¥{batch_fee}）" if batch_fee > 0 else ""),
                    items=[
                        {
                            "material_id": int(wo["product_material_id"]),
                            "depot_id": fin_depot_id,
                            "qty": complete_qty,
                            "unit_price": unit_cost,
                        }
                    ],
                    auto_approve=False,
                )

            new_done = round(done_qty + complete_qty, 4)
            next_status = "COMPLETED" if new_done + 1e-6 >= plan_qty else "PARTIAL_DONE"
            old_nos = _clean_str(wo.get("complete_bill_nos"))
            tag = created_in_no or created_qc_no
            next_nos = ",".join([x for x in [old_nos, tag] if x])[:500]
            next_total_fee = round(_to_float(wo.get("total_process_fee"), 0.0) + batch_fee, 6)
            cur.execute(
                """
                UPDATE erp_outsource_order
                SET completed_qty = %s, status = %s, complete_bill_nos = %s, total_process_fee = %s, update_user = %s
                WHERE id = %s
                """,
                (new_done, next_status, next_nos, next_total_fee, username[:64], wo_id),
            )
            _sync_production_plan_status_in_tx(cur, tenant_id, _clean_str(wo.get("plan_no")), username)
            conn.commit()
    detail = get_outsource_order_detail(tenant_id, wo_id)
    detail["created_in_bill_no"] = created_in_no
    detail["created_qc_no"] = created_qc_no
    return detail


def return_outsource_materials(
    tenant_id: int,
    user_id: int,
    username: str,
    wo_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """委外加工多余原料退回原材料仓：生成其它入库单(QTRK)并回加原材料仓库存。"""
    req_items = payload.get("items") or []
    if not req_items:
        raise ValueError("请填写至少一条退料明细")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1 FOR UPDATE",
                (wo_id, tenant_id),
            )
            wo = cur.fetchone()
            if not wo:
                raise ValueError("委外加工单不存在")
            raw_depot_id = int(payload["raw_depot_id"]) if payload.get("raw_depot_id") else _get_default_depot_id(cur, tenant_id, "RAW")
            if not raw_depot_id:
                raise ValueError("未配置原材料仓")

            cur.execute("SELECT * FROM erp_outsource_material WHERE outsource_id = %s AND is_valid = 0 FOR UPDATE", (wo_id,))
            mat_map = {int(r["material_id"]): r for r in (cur.fetchall() or [])}
            voucher_items: List[Dict[str, Any]] = []
            for it in req_items:
                mid = int(it["material_id"])
                ret_qty = round(_to_float(it.get("return_qty"), 0.0), 4)
                if ret_qty <= 0:
                    continue
                m = mat_map.get(mid)
                if not m:
                    raise ValueError(f"物料ID={mid} 不在该委外加工单发料清单中")
                max_ret = round(_to_float(m.get("issued_qty"), 0.0) - _to_float(m.get("returned_qty"), 0.0), 4)
                if ret_qty > max_ret + 1e-6:
                    raise ValueError(f"退料超限：物料 {m.get('material_name')} 最多可退 {max_ret}")
                voucher_items.append(
                    {
                        "material_id": mid,
                        "depot_id": raw_depot_id,
                        "unit": m.get("unit") or "PCS",
                        "qty": ret_qty,
                        "unit_price": _to_float(m.get("unit_price"), 0.0),
                        "remark": f"委外加工 {wo['wo_no']} 退料",
                    }
                )
                cur.execute(
                    "UPDATE erp_outsource_material SET returned_qty = returned_qty + %s, update_user = %s WHERE id = %s",
                    (ret_qty, username[:64], int(m["id"])),
                )

            if not voucher_items:
                raise ValueError("退料数量必须大于 0")

            _, ret_bill_no = _create_jsh_voucher_in_tx(
                cur=cur,
                tenant_id=tenant_id,
                user_id=user_id,
                bill_type="入库",
                sub_type="其它",
                prefix="TLRK",
                organ_id=wo.get("vendor_id"),
                link_number=wo["wo_no"],
                link_apply="",
                remark=f"委外加工单 {wo['wo_no']} 多余原料退库",
                items=voucher_items,
                auto_approve=False,
            )
            old_ret = _clean_str(wo.get("return_bill_nos"))
            next_ret = ",".join([x for x in [old_ret, ret_bill_no] if x])[:500]
            cur.execute(
                "UPDATE erp_outsource_order SET return_bill_nos = %s, update_user = %s WHERE id = %s",
                (next_ret, username[:64], wo_id),
            )
            conn.commit()
    detail = get_outsource_order_detail(tenant_id, wo_id)
    detail["created_return_bill_no"] = ret_bill_no
    return detail


def update_material_shelf_position(tenant_id: int, material_id: int, position: str, depot_id: Optional[int] = None) -> Dict[str, Any]:
    """维护物料/商品的实体仓库货架位置（jsh_material.position），强制校验所选货架已存在于货架管理中。"""
    pos = _clean_str(position)[:64]
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM jsh_material WHERE id = %s AND tenant_id = %s LIMIT 1",
                (int(material_id), tenant_id),
            )
            if not cur.fetchone():
                raise ValueError("未找到对应物料/商品")
            if pos:
                if depot_id:
                    cur.execute(
                        """
                        SELECT id FROM erp_depot_location
                        WHERE tenant_id = %s AND depot_id = %s AND location_code = %s AND enabled = 1 AND is_valid = 0
                        LIMIT 1
                        """,
                        (tenant_id, int(depot_id), pos),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id FROM erp_depot_location
                        WHERE tenant_id = %s AND location_code = %s AND enabled = 1 AND is_valid = 0
                        LIMIT 1
                        """,
                        (tenant_id, pos),
                    )
                if not cur.fetchone():
                    raise ValueError(f"货架编码「{pos}」不存在或已停用，请先在「仓库管理 -> 货架管理」中维护后再选择")
            cur.execute(
                "UPDATE jsh_material SET position = %s WHERE id = %s AND tenant_id = %s",
                (pos, int(material_id), tenant_id),
            )
            conn.commit()
    return {"success": True, "material_id": int(material_id), "shelf_position": pos}


# ==============================================================================
# 四、仓库货架/仓位管理（erp_depot_location）
# ==============================================================================

def list_depot_locations(
    tenant_id: int,
    depot_id: Optional[int] = None,
    zone: str = "",
    enabled: str = "",
    q: str = "",
    is_valid: str = "0",
) -> List[Dict[str, Any]]:
    iv = _clean_str(is_valid).lower()
    clauses = ["loc.tenant_id = %s"]
    if iv == "1":
        clauses.append("loc.is_valid = 1")
    elif iv != "all":
        clauses.append("loc.is_valid = 0")
    params: List[Any] = [tenant_id]
    if depot_id:
        clauses.append("loc.depot_id = %s")
        params.append(int(depot_id))
    z = _clean_str(zone)
    if z:
        clauses.append("loc.zone LIKE %s")
        params.append(f"%{z}%")
    en = _clean_str(enabled)
    if en in ("0", "1"):
        clauses.append("loc.enabled = %s")
        params.append(int(en))
    kw = _clean_str(q)
    if kw:
        like = f"%{kw}%"
        clauses.append("(loc.location_code LIKE %s OR loc.zone LIKE %s OR loc.rack_no LIKE %s OR loc.remark LIKE %s)")
        params.extend([like, like, like, like])

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT loc.*,
                       IFNULL(d.name, '') AS depot_name,
                       IFNULL(d.depot_code, '') AS depot_code,
                       IFNULL(d.depot_type, 'GENERAL') AS depot_type,
                       (SELECT COUNT(DISTINCT m.id)
                        FROM jsh_material m
                        JOIN jsh_material_current_stock cs ON cs.material_id = m.id AND cs.tenant_id = m.tenant_id
                         AND cs.depot_id = loc.depot_id AND IFNULL(cs.delete_flag,'0') != '1'
                        WHERE m.tenant_id = loc.tenant_id AND IFNULL(m.delete_flag,'0') != '1'
                          AND cs.current_number > 0
                          AND (
                            EXISTS (
                              SELECT 1 FROM erp_material_location_stock ls
                              WHERE ls.tenant_id = loc.tenant_id AND ls.depot_id = loc.depot_id
                                AND ls.material_id = m.id AND ls.location_code = loc.location_code
                                AND ls.is_valid = 0 AND ls.qty > 0
                            )
                            OR (
                              FIND_IN_SET(loc.location_code, REPLACE(IFNULL(m.position, ''), ' ', '')) > 0
                              AND NOT EXISTS (
                                SELECT 1 FROM erp_material_location_stock ls2
                                WHERE ls2.tenant_id = loc.tenant_id AND ls2.depot_id = loc.depot_id
                                  AND ls2.material_id = m.id AND ls2.is_valid = 0 AND ls2.qty > 0
                              )
                            )
                          )) AS material_count,
                       COALESCE(
                         NULLIF((SELECT SUM(ls3.qty)
                                 FROM erp_material_location_stock ls3
                                 JOIN jsh_material_current_stock cs3 ON cs3.material_id = ls3.material_id
                                  AND cs3.tenant_id = ls3.tenant_id AND cs3.depot_id = ls3.depot_id
                                  AND IFNULL(cs3.delete_flag,'0') != '1' AND cs3.current_number > 0
                                 WHERE ls3.tenant_id = loc.tenant_id AND ls3.depot_id = loc.depot_id
                                   AND ls3.location_code = loc.location_code AND ls3.is_valid = 0 AND ls3.qty > 0), 0),
                         (SELECT COALESCE(SUM(cs.current_number), 0)
                          FROM jsh_material m
                          JOIN jsh_material_current_stock cs ON cs.material_id = m.id AND cs.tenant_id = m.tenant_id
                           AND cs.depot_id = loc.depot_id AND IFNULL(cs.delete_flag,'0') != '1'
                          WHERE m.tenant_id = loc.tenant_id AND IFNULL(m.delete_flag,'0') != '1'
                            AND FIND_IN_SET(loc.location_code, REPLACE(IFNULL(m.position, ''), ' ', '')) > 0)
                       ) AS total_stock
                FROM erp_depot_location loc
                LEFT JOIN jsh_depot d ON d.id = loc.depot_id
                WHERE {' AND '.join(clauses)}
                ORDER BY loc.depot_id ASC, loc.zone ASC, loc.rack_no ASC, loc.level_no ASC, loc.slot_no ASC, loc.location_code ASC
                LIMIT 1000
                """,
                params,
            )
            return [_serialize_row(r) for r in (cur.fetchall() or [])]


def _reconcile_shelf_stock_in_tx(cur) -> int:
    """幂等校准货架库存表 erp_material_location_stock：当出库/采购退货导致仓库实时库存低于货架合计库存时，按 FIFO 扣减超额货架数（最低归零）。"""
    cur.execute(
        """
        SELECT ls.tenant_id, ls.depot_id, ls.material_id,
               SUM(ls.qty) AS shelf_sum,
               IFNULL(cs.current_number, 0) AS depot_stock
        FROM erp_material_location_stock ls
        LEFT JOIN jsh_material_current_stock cs
          ON cs.material_id = ls.material_id
         AND cs.depot_id = ls.depot_id
         AND IFNULL(cs.delete_flag, '0') != '1'
        WHERE ls.is_valid = 0 AND ls.qty > 0
        GROUP BY ls.tenant_id, ls.depot_id, ls.material_id, cs.current_number
        HAVING SUM(ls.qty) - IFNULL(cs.current_number, 0) > 1e-4
        """
    )
    drifted = cur.fetchall() or []
    fixed = 0
    for d in drifted:
        excess = round(float(d["shelf_sum"] or 0.0) - max(0.0, float(d["depot_stock"] or 0.0)), 4)
        if excess <= 1e-4:
            continue
        cur.execute(
            """
            SELECT id, qty FROM erp_material_location_stock
            WHERE tenant_id = %s AND depot_id = %s AND material_id = %s AND is_valid = 0 AND qty > 0
            ORDER BY id ASC
            """,
            (int(d["tenant_id"]), int(d["depot_id"]), int(d["material_id"])),
        )
        for row in cur.fetchall() or []:
            if excess <= 1e-4:
                break
            cur_q = float(row["qty"] or 0.0)
            deduct = min(cur_q, excess)
            next_q = round(max(0.0, cur_q - deduct), 4)
            cur.execute(
                "UPDATE erp_material_location_stock SET qty = %s, update_user = 'system_reconcile' WHERE id = %s",
                (next_q, int(row["id"])),
            )
            excess = round(excess - deduct, 4)
            fixed += 1
    return fixed


def get_depot_location_materials(tenant_id: int, loc_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if _reconcile_shelf_stock_in_tx(cur) > 0:
                conn.commit()
            cur.execute(
                """
                SELECT loc.*, IFNULL(d.name, '') AS depot_name
                FROM erp_depot_location loc
                LEFT JOIN jsh_depot d ON d.id = loc.depot_id
                WHERE loc.id = %s AND loc.tenant_id = %s AND loc.is_valid = 0
                LIMIT 1
                """,
                (int(loc_id), tenant_id),
            )
            loc = cur.fetchone()
            if not loc:
                raise ValueError("货架记录不存在")
            cur.execute(
                """
                SELECT m.id, m.name, m.standard, m.model, m.brand, m.unit, m.material_type,
                       (SELECT me.bar_code FROM jsh_material_extend me
                        WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                        ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code,
                       (SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs
                        WHERE cs.tenant_id = m.tenant_id AND cs.material_id = m.id
                          AND cs.depot_id = %s AND IFNULL(cs.delete_flag,'0')!='1') AS depot_stock,
                       (SELECT COALESCE(SUM(cs2.current_number), 0) FROM jsh_material_current_stock cs2
                        WHERE cs2.tenant_id = m.tenant_id AND cs2.material_id = m.id
                          AND IFNULL(cs2.delete_flag,'0')!='1') AS total_stock
                FROM jsh_material m
                WHERE m.tenant_id = %s AND IFNULL(m.delete_flag,'0') != '1'
                  AND TRIM(IFNULL(m.position, '')) = %s
                ORDER BY depot_stock DESC, m.id ASC
                """,
                (int(loc["depot_id"]), tenant_id, loc["location_code"]),
            )
            mats = [
                _serialize_row(r)
                for r in (cur.fetchall() or [])
                if _to_float(r.get("depot_stock"), 0.0) > 0
            ]
            cur.execute(
                """
                SELECT id, parcel_no, tracking_no, express_company, package_desc, package_qty,
                       depot_id, depot_name, location_code, status, create_user, create_time, remark
                FROM erp_unknown_parcel
                WHERE tenant_id = %s AND location_code = %s AND status = 'ON_SHELF' AND is_valid = 0
                ORDER BY id DESC
                """,
                (tenant_id, loc["location_code"]),
            )
            parcels = [_serialize_row(p) for p in (cur.fetchall() or [])]
    return {"location": _serialize_row(loc), "materials": mats, "parcels": parcels}


def create_depot_location(tenant_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    depot_id = int(payload.get("depot_id") or 0)
    if not depot_id:
        raise ValueError("请选择所属仓库")
    code = _clean_str(payload.get("location_code")).upper()[:64]
    if not code:
        raise ValueError("货架编码不能为空")
    zone = _clean_str(payload.get("zone"))[:64]
    rack_no = _clean_str(payload.get("rack_no")).upper()[:32]
    level_no = _clean_str(payload.get("level_no"))[:16]
    slot_no = _clean_str(payload.get("slot_no"))[:16]
    usage_type = _clean_str(payload.get("usage_type") or "NORMAL").upper()
    if usage_type not in ("NORMAL", "RECEIVING", "DEFECTIVE"):
        usage_type = "NORMAL"
    enabled = 0 if str(payload.get("enabled", "1")) in ("0", "False", "false") else 1
    remark = _clean_str(payload.get("remark"))[:255]

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM jsh_depot WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1", (depot_id, tenant_id))
            if not cur.fetchone():
                raise ValueError("所属仓库不存在")
            cur.execute(
                "SELECT id, is_valid FROM erp_depot_location WHERE tenant_id = %s AND depot_id = %s AND location_code = %s LIMIT 1",
                (tenant_id, depot_id, code),
            )
            ex = cur.fetchone()
            if ex:
                if int(ex.get("is_valid") or 0) == 0:
                    raise ValueError(f"当前仓库已存在货架编码「{code}」")
                loc_id = int(ex["id"])
                cur.execute(
                    """
                    UPDATE erp_depot_location
                    SET zone=%s, rack_no=%s, level_no=%s, slot_no=%s, usage_type=%s, enabled=%s,
                        remark=%s, update_user=%s, is_valid=0
                    WHERE id=%s
                    """,
                    (zone, rack_no, level_no, slot_no, usage_type, enabled, remark, username[:64], loc_id),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO erp_depot_location (
                      tenant_id, depot_id, location_code, zone, rack_no, level_no, slot_no,
                      usage_type, enabled, remark, create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                    """,
                    (tenant_id, depot_id, code, zone, rack_no, level_no, slot_no, usage_type, enabled, remark, username[:64], username[:64]),
                )
                loc_id = int(cur.lastrowid)
            conn.commit()
    return {"success": True, "id": loc_id, "location_code": code}


def batch_generate_depot_locations(tenant_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """按「仓库编码-架号-层-位」批量生成标准货架编码（自动读取仓库编码作为前缀，单次上限 500 个）。"""
    depot_id = int(payload.get("depot_id") or 0)
    if not depot_id:
        raise ValueError("请选择所属仓库")
    zone = _clean_str(payload.get("zone"))[:64]
    if not zone:
        raise ValueError("请选择所属库区")
    rack_prefix = _clean_str(payload.get("rack_prefix") or "A").upper()[:8]
    rack_start = max(1, int(payload.get("rack_start") or 1))
    rack_end = max(rack_start, int(payload.get("rack_end") or rack_start))
    level_count = max(1, min(20, int(payload.get("level_count") or 1)))
    slot_count = max(1, min(50, int(payload.get("slot_count") or 1)))
    usage_type = _clean_str(payload.get("usage_type") or "NORMAL").upper()
    if usage_type not in ("NORMAL", "RECEIVING", "DEFECTIVE"):
        usage_type = "NORMAL"

    total_planned = (rack_end - rack_start + 1) * level_count * slot_count
    if total_planned > 500:
        raise ValueError(f"单次批量生成最多支持 500 个货架，当前组合将生成 {total_planned} 个，请分批生成")

    created = 0
    skipped = 0
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, TRIM(IFNULL(depot_code, '')) AS depot_code, COALESCE(depot_type, 'GENERAL') AS depot_type "
                "FROM jsh_depot WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (depot_id, tenant_id),
            )
            dep = cur.fetchone()
            if not dep:
                raise ValueError("所属仓库不存在")
            prefix = _clean_str(dep.get("depot_code")).upper()[:16]
            if not prefix:
                pfx_map = {"RAW": "R01", "SEMI": "S01", "FINISHED": "F01", "PLATFORM": "P01", "GENERAL": "G01"}
                prefix = pfx_map.get(str(dep.get("depot_type") or "GENERAL").upper(), "G01")
            for r_idx in range(rack_start, rack_end + 1):
                rack_no = f"{rack_prefix}{r_idx:02d}"
                for lv in range(1, level_count + 1):
                    lv_str = str(lv)
                    for sl in range(1, slot_count + 1):
                        sl_str = f"{sl:02d}"
                        parts = [p for p in (prefix, rack_no, lv_str, sl_str) if p]
                        code = "-".join(parts)[:64]
                        cur.execute(
                            "SELECT id, is_valid FROM erp_depot_location WHERE tenant_id = %s AND depot_id = %s AND location_code = %s LIMIT 1",
                            (tenant_id, depot_id, code),
                        )
                        ex = cur.fetchone()
                        if ex:
                            if int(ex.get("is_valid") or 0) == 1:
                                cur.execute(
                                    "UPDATE erp_depot_location SET zone=%s, rack_no=%s, level_no=%s, slot_no=%s, usage_type=%s, enabled=1, is_valid=0, update_user=%s WHERE id=%s",
                                    (zone, rack_no, lv_str, sl_str, usage_type, username[:64], int(ex["id"])),
                                )
                                created += 1
                            else:
                                skipped += 1
                        else:
                            cur.execute(
                                """
                                INSERT INTO erp_depot_location (
                                  tenant_id, depot_id, location_code, zone, rack_no, level_no, slot_no,
                                  usage_type, enabled, remark, create_user, update_user, is_valid
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1, '', %s, %s, 0)
                                """,
                                (tenant_id, depot_id, code, zone, rack_no, lv_str, sl_str, usage_type, username[:64], username[:64]),
                            )
                            created += 1
            conn.commit()
    return {"success": True, "created": created, "skipped": skipped, "total": total_planned}


def update_depot_location(tenant_id: int, username: str, loc_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_depot_location WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (int(loc_id), tenant_id),
            )
            ex = cur.fetchone()
            if not ex:
                raise ValueError("货架记录不存在")
            zone = _clean_str(payload.get("zone") if "zone" in payload else ex.get("zone"))[:64]
            rack_no = _clean_str(payload.get("rack_no") if "rack_no" in payload else ex.get("rack_no")).upper()[:32]
            level_no = _clean_str(payload.get("level_no") if "level_no" in payload else ex.get("level_no"))[:16]
            slot_no = _clean_str(payload.get("slot_no") if "slot_no" in payload else ex.get("slot_no"))[:16]
            usage_type = _clean_str(payload.get("usage_type") if "usage_type" in payload else ex.get("usage_type")).upper()
            if usage_type not in ("NORMAL", "RECEIVING", "DEFECTIVE"):
                usage_type = "NORMAL"
            enabled = int(ex.get("enabled") or 1)
            if "enabled" in payload:
                enabled = 0 if str(payload.get("enabled")) in ("0", "False", "false") else 1
            remark = _clean_str(payload.get("remark") if "remark" in payload else ex.get("remark"))[:255]

            if enabled == 0:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM jsh_material WHERE tenant_id = %s AND IFNULL(delete_flag,'0')!='1' AND TRIM(IFNULL(position,'')) = %s",
                    (tenant_id, ex["location_code"]),
                )
                bound_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
                if bound_cnt > 0:
                    raise ValueError(f"货架「{ex['location_code']}」当前仍绑定了 {bound_cnt} 种物料，请先移至其他货架后再停用")

            cur.execute(
                """
                UPDATE erp_depot_location
                SET zone=%s, rack_no=%s, level_no=%s, slot_no=%s, usage_type=%s, enabled=%s, remark=%s, update_user=%s
                WHERE id=%s AND tenant_id=%s
                """,
                (zone, rack_no, level_no, slot_no, usage_type, enabled, remark, username[:64], int(loc_id), tenant_id),
            )
            conn.commit()
    return {"success": True, "id": int(loc_id)}


def invalidate_depot_location(tenant_id: int, username: str, loc_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, depot_id, location_code FROM erp_depot_location WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (int(loc_id), tenant_id),
            )
            ex = cur.fetchone()
            if not ex:
                raise ValueError("货架记录不存在")
            loc_code = _clean_str(ex.get("location_code"))
            # 含逗号的历史误迁移脏货架记录直接放行置为失效
            if "," not in loc_code and "，" not in loc_code:
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM erp_material_location_stock
                    WHERE tenant_id = %s AND depot_id = %s AND location_code = %s AND qty > 0 AND is_valid = 0
                    """,
                    (tenant_id, int(ex["depot_id"]), loc_code),
                )
                shelf_stk_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
                if shelf_stk_cnt > 0:
                    raise ValueError(f"货架「{loc_code}」当前仍有 {shelf_stk_cnt} 种物料正库存，请先出库或移库后再失效")
            cur.execute(
                "UPDATE erp_depot_location SET is_valid = 1, enabled = 0, update_user = %s WHERE id = %s AND tenant_id = %s",
                (username[:64], int(loc_id), tenant_id),
            )
            conn.commit()
    return {"success": True, "id": int(loc_id), "is_valid": 1}


def invalidate_outsource_order(tenant_id: int, username: str, wo_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                (wo_id, tenant_id),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("委外加工单不存在")
            if row.get("status") != "DRAFT":
                raise ValueError("仅待发料状态的委外加工单允许失效")
            cur.execute(
                "UPDATE erp_outsource_order SET is_valid = 1, update_user = %s WHERE id = %s AND tenant_id = %s",
                (username[:64], wo_id, tenant_id),
            )
            conn.commit()
    return {"success": True, "id": wo_id, "is_valid": 1}


# ==============================================================================
# 五、仓库出入库 / 组装加工 / 销售开单通用查询辅助（实时库存 + 货架 + BOM 展开）
# ==============================================================================

def allocate_next_material_barcodes(
    tenant_id: int,
    count: int = 1,
    prefix: str = "",
) -> List[str]:
    """生成租户内绝对不重复的连续商品/SKU条码（支持纯数字大号段自增或自定义前缀，如 NK-0001）。"""
    import re as _re
    cnt = max(1, min(int(count or 1), 500))
    pfx = _clean_str(prefix)[:24]
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if pfx:
                cur.execute(
                    "SELECT bar_code FROM jsh_material_extend WHERE tenant_id = %s AND bar_code LIKE %s",
                    (tenant_id, f"{pfx}%"),
                )
                existing = { _clean_str(r.get("bar_code")) for r in (cur.fetchall() or []) }
                max_seq = 0
                pat = _re.compile(r"^" + _re.escape(pfx) + r"(\d+)$")
                for bc in existing:
                    m = pat.match(bc)
                    if m:
                        max_seq = max(max_seq, int(m.group(1)))
                out: List[str] = []
                seq = max_seq
                while len(out) < cnt:
                    seq += 1
                    cand = f"{pfx}{seq:04d}"
                    if cand not in existing:
                        existing.add(cand)
                        out.append(cand)
                return out

            cur.execute(
                """
                SELECT MAX(CAST(bar_code AS UNSIGNED)) AS max_num
                FROM jsh_material_extend
                WHERE tenant_id = %s AND bar_code REGEXP '^[0-9]+$'
                """,
                (tenant_id,),
            )
            max_num = int((cur.fetchone() or {}).get("max_num") or 0)
            start = max(100001, max_num + 1)
            cur.execute(
                "SELECT bar_code FROM jsh_material_extend WHERE tenant_id = %s AND bar_code REGEXP '^[0-9]+$'",
                (tenant_id,),
            )
            existing = { _clean_str(r.get("bar_code")) for r in (cur.fetchall() or []) }
            out = []
            cur_n = start
            while len(out) < cnt:
                cand = str(cur_n)
                cur_n += 1
                if cand not in existing:
                    existing.add(cand)
                    out.append(cand)
            return out


def search_warehouse_materials(
    tenant_id: int,
    depot_id: Optional[int] = None,
    q: str = "",
    material_type: str = "ALL",
    limit: int = 60,
    expand_sku: bool = False,
    supplier_id: Optional[int] = None,
    supplier_only: bool = False,
    hide_price: bool = False,
    page: int = 0,
    page_size: int = 20,
    only_in_stock: bool = False,
    with_total: bool = False,
) -> Any:
    """检索商品/物料，支持按商品ID/名称/规格/条码/货架/供应商检索及真分页；expand_sku=True 时按多SKU展开。"""
    use_paging = int(page or 0) >= 1
    pg = max(1, int(page or 1))
    ps = max(1, min(int(page_size or 20), 200))
    lim = ps if use_paging else max(1, min(int(limit or 60), 120))
    offset = (pg - 1) * ps if use_paging else 0
    mt = _clean_str(material_type or "ALL").upper()
    kw = _clean_str(q)

    supplier_name = ""
    if supplier_id:
        with _erp_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT supplier FROM jsh_supplier WHERE id = %s AND tenant_id = %s AND IFNULL(delete_flag,'0') != '1' LIMIT 1",
                    (int(supplier_id), tenant_id),
                )
                srow = cur.fetchone()
                supplier_name = _clean_str((srow or {}).get("supplier"))

    clauses = ["m.tenant_id = %s", "IFNULL(m.delete_flag, '0') != '1'", "IFNULL(m.enabled, 1) = 1"]
    params: List[Any] = [tenant_id]
    if supplier_only and supplier_name:
        clauses.append(
            "EXISTS ("
            "  SELECT 1 FROM cs_erp_bom_material bm "
            "  WHERE bm.tenant_id = m.tenant_id AND bm.erp_material_id = m.id AND bm.is_valid = 0 "
            "    AND ("
            "      TRIM(IFNULL(bm.default_supplier, '')) = %s "
            "      OR EXISTS ("
            "        SELECT 1 FROM cs_erp_bom_supplier_quote sq "
            "        WHERE sq.tenant_id = m.tenant_id AND sq.material_id = bm.id "
            "          AND sq.is_valid = 0 AND IFNULL(sq.is_active, 1) = 1 "
            "          AND TRIM(IFNULL(sq.supplier_name, '')) = %s"
            "      )"
            "    )"
            ")"
        )
        params.extend([supplier_name, supplier_name])
    if mt == "PRODUCT":
        clauses.append("UPPER(IFNULL(m.material_type, 'PRODUCT')) IN ('PRODUCT', 'SEMI')")
    elif mt in ("RAW", "MATERIAL"):
        clauses.append("UPPER(IFNULL(m.material_type, 'PRODUCT')) IN ('RAW', 'MATERIAL')")
    elif mt == "SEMI":
        clauses.append("UPPER(IFNULL(m.material_type, 'PRODUCT')) = 'SEMI'")
    if kw:
        like = f"%{kw}%"
        if kw.isdigit():
            clauses.append(
                "(m.id = %s OR m.name LIKE %s OR IFNULL(m.standard,'') LIKE %s OR IFNULL(m.model,'') LIKE %s "
                "OR IFNULL(m.position,'') LIKE %s "
                "OR EXISTS (SELECT 1 FROM jsh_material_extend me2 WHERE me2.material_id = m.id AND IFNULL(me2.delete_flag,'0')!='1' AND me2.bar_code LIKE %s))"
            )
            params.extend([int(kw), like, like, like, like, like])
        else:
            clauses.append(
                "(m.name LIKE %s OR IFNULL(m.standard,'') LIKE %s OR IFNULL(m.model,'') LIKE %s "
                "OR IFNULL(m.position,'') LIKE %s "
                "OR EXISTS (SELECT 1 FROM jsh_material_extend me2 WHERE me2.material_id = m.id AND IFNULL(me2.delete_flag,'0')!='1' AND (me2.bar_code LIKE %s OR IFNULL(me2.sku,'') LIKE %s)))"
            )
            params.extend([like, like, like, like, like, like])

    depot_stock_sql = (
        "(SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs "
        "WHERE cs.tenant_id = m.tenant_id AND cs.material_id = m.id AND cs.depot_id = %s AND IFNULL(cs.delete_flag,'0')!='1')"
        if depot_id
        else "(SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs "
        "WHERE cs.tenant_id = m.tenant_id AND cs.material_id = m.id AND IFNULL(cs.delete_flag,'0')!='1')"
    )
    if only_in_stock:
        if depot_id:
            clauses.append(
                "(SELECT COALESCE(SUM(cs_f.current_number), 0) FROM jsh_material_current_stock cs_f "
                "WHERE cs_f.tenant_id = m.tenant_id AND cs_f.material_id = m.id AND cs_f.depot_id = %s AND IFNULL(cs_f.delete_flag,'0')!='1') > 0"
            )
            params.append(int(depot_id))
        else:
            clauses.append(
                "(SELECT COALESCE(SUM(cs_f.current_number), 0) FROM jsh_material_current_stock cs_f "
                "WHERE cs_f.tenant_id = m.tenant_id AND cs_f.material_id = m.id AND IFNULL(cs_f.delete_flag,'0')!='1') > 0"
            )
    sql_params: List[Any] = []
    if depot_id:
        sql_params.append(int(depot_id))
    sql_params.extend(params)
    sql_params.extend([lim, offset] if use_paging else [lim])
    limit_sql = "LIMIT %s OFFSET %s" if use_paging else "LIMIT %s"

    total_count = 0
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if expand_sku:
                if with_total or use_paging:
                    cur.execute(
                        f"""
                        SELECT COUNT(*) AS cnt
                        FROM jsh_material m
                        JOIN jsh_material_extend me ON me.material_id = m.id AND IFNULL(me.delete_flag,'0') != '1'
                        WHERE {' AND '.join(clauses)} AND IFNULL(me.bar_code, '') != ''
                        """,
                        params,
                    )
                    total_count = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(
                    f"""
                    SELECT m.id,
                           me.id AS me_id,
                           m.name,
                           IFNULL(m.standard, '') AS standard,
                           IFNULL(m.model, '') AS model,
                           IFNULL(NULLIF(me.commodity_unit, ''), IFNULL(m.unit, 'PCS')) AS unit,
                           UPPER(IFNULL(m.material_type, 'PRODUCT')) AS material_type,
                           TRIM(IFNULL(m.position, '')) AS position,
                           me.bar_code,
                           IFNULL(me.sku, '') AS sku,
                           IFNULL(NULLIF(me.sku_img, ''), IFNULL(m.img_name, '')) AS sku_img,
                           COALESCE(me.purchase_decimal, 0) AS purchase_price,
                           COALESCE(me.wholesale_decimal, 0) AS wholesale_price,
                           COALESCE(me.commodity_decimal, 0) AS retail_price,
                           COALESCE(me.low_decimal, 0) AS low_price,
                           COALESCE(NULLIF(me.wholesale_decimal, 0), NULLIF(me.commodity_decimal, 0), 0) AS sale_price,
                           {depot_stock_sql} AS depot_stock,
                           (SELECT COALESCE(SUM(cs2.current_number), 0) FROM jsh_material_current_stock cs2
                            WHERE cs2.tenant_id = m.tenant_id AND cs2.material_id = m.id AND IFNULL(cs2.delete_flag,'0')!='1') AS total_stock
                    FROM jsh_material m
                    JOIN jsh_material_extend me ON me.material_id = m.id AND IFNULL(me.delete_flag,'0') != '1'
                    WHERE {' AND '.join(clauses)} AND IFNULL(me.bar_code, '') != ''
                    ORDER BY depot_stock DESC, total_stock DESC, m.id DESC, me.default_flag DESC, me.id ASC
                    {limit_sql}
                    """,
                    sql_params,
                )
                rows = [_serialize_row(r) for r in (cur.fetchall() or [])]
            else:
                if with_total or use_paging:
                    cur.execute(
                        f"""
                        SELECT COUNT(*) AS cnt
                        FROM jsh_material m
                        WHERE {' AND '.join(clauses)}
                          AND EXISTS (SELECT 1 FROM jsh_material_extend me WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1' AND IFNULL(me.bar_code,'') != '')
                        """,
                        params,
                    )
                    total_count = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(
                    f"""
                    SELECT m.id,
                           (SELECT me.id FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS me_id,
                           m.name,
                           IFNULL(m.standard, '') AS standard,
                           IFNULL(m.model, '') AS model,
                           IFNULL(m.unit, 'PCS') AS unit,
                           UPPER(IFNULL(m.material_type, 'PRODUCT')) AS material_type,
                           TRIM(IFNULL(m.position, '')) AS position,
                           (SELECT me.bar_code FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code,
                           (SELECT IFNULL(me.sku, '') FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS sku,
                           (SELECT IFNULL(NULLIF(me.sku_img, ''), IFNULL(m.img_name, '')) FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS sku_img,
                           (SELECT COALESCE(me.purchase_decimal, 0) FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS purchase_price,
                           (SELECT COALESCE(me.wholesale_decimal, 0) FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS wholesale_price,
                           (SELECT COALESCE(me.commodity_decimal, 0) FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS retail_price,
                           (SELECT COALESCE(me.low_decimal, 0) FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS low_price,
                           (SELECT COALESCE(NULLIF(me.wholesale_decimal, 0), NULLIF(me.commodity_decimal, 0), 0) FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS sale_price,
                           {depot_stock_sql} AS depot_stock,
                           (SELECT COALESCE(SUM(cs2.current_number), 0) FROM jsh_material_current_stock cs2
                            WHERE cs2.tenant_id = m.tenant_id AND cs2.material_id = m.id AND IFNULL(cs2.delete_flag,'0')!='1') AS total_stock
                    FROM jsh_material m
                    WHERE {' AND '.join(clauses)}
                    HAVING bar_code IS NOT NULL AND bar_code != ''
                    ORDER BY depot_stock DESC, total_stock DESC, m.id DESC
                    {limit_sql}
                    """,
                    sql_params,
                )
                rows = [_serialize_row(r) for r in (cur.fetchall() or [])]

            if rows and supplier_name:
                mids = [int(r["id"]) for r in rows if r.get("id")]
                ph = ",".join(["%s"] * len(mids))
                cur.execute(
                    f"""
                    SELECT bm.erp_material_id,
                           bm.std_price,
                           bm.pack_qty AS bm_pack_qty,
                           bm.pack_unit AS bm_pack_unit,
                           bm.default_supplier,
                           sq.effective_unit_price AS quote_price,
                           sq.pack_qty AS quote_pack_qty,
                           sq.pack_unit AS quote_pack_unit,
                           sq.is_preferred
                    FROM cs_erp_bom_material bm
                    LEFT JOIN cs_erp_bom_supplier_quote sq
                      ON sq.tenant_id = bm.tenant_id
                     AND sq.material_id = bm.id
                     AND sq.is_valid = 0
                     AND IFNULL(sq.is_active, 1) = 1
                     AND TRIM(IFNULL(sq.supplier_name, '')) = %s
                    WHERE bm.tenant_id = %s
                      AND bm.is_valid = 0
                      AND bm.erp_material_id IN ({ph})
                    ORDER BY sq.is_preferred DESC, sq.id DESC
                    """,
                    [supplier_name, tenant_id, *mids],
                )
                qmap: Dict[int, Dict[str, Any]] = {}
                for qr in cur.fetchall() or []:
                    emid = int(qr["erp_material_id"] or 0)
                    if emid and emid not in qmap:
                        qmap[emid] = qr
                for r in rows:
                    emid = int(r.get("id") or 0)
                    qr = qmap.get(emid)
                    if qr and (qr.get("quote_price") is not None or _clean_str(qr.get("default_supplier")) == supplier_name):
                        r["supplier_quoted"] = True
                        r["supplier_name"] = supplier_name
                        r["supplier_unit_price"] = float(qr.get("quote_price") if qr.get("quote_price") is not None else (qr.get("std_price") or r.get("purchase_price") or 0))
                        r["supplier_pack_qty"] = float(qr.get("quote_pack_qty") or qr.get("bm_pack_qty") or 1)
                        r["supplier_pack_unit"] = _clean_str(qr.get("quote_pack_unit") or qr.get("bm_pack_unit") or r.get("unit") or "PCS")
                    else:
                        r["supplier_quoted"] = False
                        r["supplier_name"] = ""
                        r["supplier_unit_price"] = float(r.get("purchase_price") or 0)
                        r["supplier_pack_qty"] = 1
                        r["supplier_pack_unit"] = r.get("unit") or "PCS"
                rows.sort(key=lambda x: (0 if x.get("supplier_quoted") else 1, -float(x.get("depot_stock") or 0), -int(x.get("id") or 0)))
                for r in rows:
                    if hide_price:
                        for pk in ("purchase_price", "wholesale_price", "retail_price", "low_price", "sale_price", "supplier_unit_price"):
                            r.pop(pk, None)
            elif hide_price:
                for r in rows:
                    for pk in ("purchase_price", "wholesale_price", "retail_price", "low_price", "sale_price", "supplier_unit_price"):
                        r.pop(pk, None)
            if with_total:
                return rows, (total_count if (with_total or use_paging) else len(rows))
            return rows


def quick_create_material(
    tenant_id: int,
    username: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """在委外加工单等业务场景中快速创建半成品(SEMI)或成品(PRODUCT)主档并自动生成条码。"""
    name = _clean_str(payload.get("name"))[:120]
    if not name:
        raise ValueError("请输入产品名称")
    mtype = _clean_str(payload.get("material_type") or "SEMI").upper()
    if mtype not in ("SEMI", "PRODUCT", "RAW"):
        mtype = "SEMI"
    standard = _clean_str(payload.get("standard"))[:120]
    unit = _clean_str(payload.get("unit") or "PCS")[:24] or "PCS"
    req_barcode = _clean_str(payload.get("bar_code"))[:64]
    remark = _clean_str(payload.get("remark"))[:255]

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT m.id, m.name, IFNULL(m.standard, '') AS standard, IFNULL(m.unit, 'PCS') AS unit,
                       UPPER(IFNULL(m.material_type, 'PRODUCT')) AS material_type,
                       (SELECT me.id FROM jsh_material_extend me WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1' ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS me_id,
                       (SELECT me.bar_code FROM jsh_material_extend me WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1' ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code
                FROM jsh_material m
                WHERE m.tenant_id = %s AND m.name = %s AND IFNULL(m.standard, '') = %s
                  AND IFNULL(m.delete_flag, '0') != '1'
                LIMIT 1
                """,
                (tenant_id, name, standard),
            )
            existing = cur.fetchone()
            if existing:
                return {
                    **_serialize_row(existing),
                    "id": int(existing["id"]),
                    "total_stock": 0,
                    "depot_stock": 0,
                    "existed": True,
                }

            prefix = "SEMI" if mtype == "SEMI" else ("FG" if mtype == "PRODUCT" else "MAT")
            bar_code = req_barcode
            if not bar_code:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM jsh_material_extend WHERE tenant_id = %s AND bar_code LIKE %s",
                    (tenant_id, f"{prefix}-%"),
                )
                seq = int((cur.fetchone() or {}).get("cnt") or 0) + 1
                while True:
                    cand = f"{prefix}-{seq:04d}"
                    cur.execute(
                        "SELECT id FROM jsh_material_extend WHERE tenant_id = %s AND bar_code = %s LIMIT 1",
                        (tenant_id, cand),
                    )
                    if not cur.fetchone():
                        bar_code = cand
                        break
                    seq += 1
            else:
                cur.execute(
                    "SELECT id FROM jsh_material_extend WHERE tenant_id = %s AND bar_code = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (tenant_id, bar_code),
                )
                if cur.fetchone():
                    raise ValueError(f"条码「{bar_code}」已存在，请更换或留空自动生成")

            cur.execute(
                """
                INSERT INTO jsh_material (
                  name, standard, unit, material_type, remark,
                  enabled, tenant_id, delete_flag, is_valid, create_user, update_user
                ) VALUES (%s, %s, %s, %s, %s, b'1', %s, '0', 0, %s, %s)
                """,
                (name, standard, unit, mtype, remark or "委外加工快速建档", tenant_id, username[:64], username[:64]),
            )
            mid = int(cur.lastrowid)
            cur.execute(
                """
                INSERT INTO jsh_material_extend (
                  material_id, bar_code, commodity_unit,
                  purchase_decimal, commodity_decimal, wholesale_decimal, low_decimal,
                  default_flag, tenant_id, delete_Flag, is_valid, create_user, update_user
                ) VALUES (%s, %s, %s, 0, 0, 0, 0, '1', %s, '0', 0, %s, %s)
                """,
                (mid, bar_code, unit, tenant_id, username[:64], username[:64]),
            )
            me_id = int(cur.lastrowid)
            conn.commit()
    return {
        "id": mid,
        "me_id": me_id,
        "name": name,
        "standard": standard,
        "unit": unit,
        "material_type": mtype,
        "bar_code": bar_code,
        "sku": "",
        "total_stock": 0,
        "depot_stock": 0,
        "existed": False,
    }


def list_semi_materials(
    tenant_id: int,
    q: str = "",
    is_valid: str = "0",
    page: int = 1,
    page_size: int = 20,
) -> Dict[str, Any]:
    """半成品中心列表：专管 material_type='SEMI' 的生产中间半成品档案、实时库存与最新单位加工成本。"""
    pg = max(1, int(page or 1))
    ps = max(1, min(int(page_size or 20), 200))
    offset = (pg - 1) * ps
    iv = _clean_str(is_valid or "0").lower()
    clauses = ["m.tenant_id = %s", "UPPER(IFNULL(m.material_type, '')) = 'SEMI'"]
    params: List[Any] = [tenant_id]
    if iv == "1":
        clauses.append("(IFNULL(m.delete_flag, '0') = '1' OR IFNULL(m.is_valid, 0) = 1)")
    elif iv != "all":
        clauses.append("(IFNULL(m.delete_flag, '0') != '1' AND IFNULL(m.is_valid, 0) = 0)")
    kw = _clean_str(q)
    if kw:
        like = f"%{kw}%"
        clauses.append(
            "(m.name LIKE %s OR IFNULL(m.standard,'') LIKE %s OR IFNULL(m.remark,'') LIKE %s "
            "OR EXISTS (SELECT 1 FROM jsh_material_extend me2 WHERE me2.material_id = m.id AND me2.bar_code LIKE %s))"
        )
        params.extend([like, like, like, like])
    where_sql = " AND ".join(clauses)

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_material m WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(
                f"""
                SELECT m.id, m.name, IFNULL(m.standard, '') AS standard, IFNULL(m.unit, 'PCS') AS unit,
                       TRIM(IFNULL(m.position, '')) AS position,
                       IFNULL(m.remark, '') AS remark,
                       m.enabled, m.delete_flag, m.is_valid,
                       m.create_time, m.update_time, m.create_user, m.update_user,
                       (SELECT me.bar_code FROM jsh_material_extend me
                        WHERE me.material_id = m.id ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code,
                       (SELECT COALESCE(me.purchase_decimal, 0) FROM jsh_material_extend me
                        WHERE me.material_id = m.id ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS latest_cost,
                       (SELECT COALESCE(SUM(cs.current_number), 0) FROM jsh_material_current_stock cs
                        WHERE cs.tenant_id = m.tenant_id AND cs.material_id = m.id AND IFNULL(cs.delete_flag,'0')!='1') AS total_stock,
                       (SELECT COUNT(*) FROM erp_outsource_order wo
                        WHERE wo.tenant_id = m.tenant_id AND wo.product_material_id = m.id AND wo.is_valid = 0) AS outsource_count
                FROM jsh_material m
                WHERE {where_sql}
                ORDER BY m.id DESC
                LIMIT %s OFFSET %s
                """,
                [*params, ps, offset],
            )
            items = []
            for r in (cur.fetchall() or []):
                d = _serialize_row(r)
                is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                items.append({
                    "id": int(d["id"]),
                    "bar_code": _clean_str(d.get("bar_code")),
                    "name": _clean_str(d.get("name")),
                    "standard": _clean_str(d.get("standard")),
                    "unit": _clean_str(d.get("unit") or "PCS"),
                    "position": _clean_str(d.get("position")),
                    "remark": _clean_str(d.get("remark")),
                    "latest_cost": round(_to_float(d.get("latest_cost"), 0.0), 6),
                    "total_stock": round(_to_float(d.get("total_stock"), 0.0), 4),
                    "outsource_count": int(d.get("outsource_count") or 0),
                    "create_time": d.get("create_time") or "",
                    "update_time": d.get("update_time") or "",
                    "create_user": _clean_str(d.get("create_user")),
                    "update_user": _clean_str(d.get("update_user")),
                    "deleteFlag": "1" if is_inv else "0",
                    "is_valid": 1 if is_inv else 0,
                })
    return {"items": items, "total": total, "page": pg, "page_size": ps}


def update_semi_material(tenant_id: int, username: str, material_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    name = _clean_str(payload.get("name"))[:120]
    if not name:
        raise ValueError("请输入半成品名称")
    standard = _clean_str(payload.get("standard"))[:120]
    unit = _clean_str(payload.get("unit") or "PCS")[:24] or "PCS"
    bar_code = _clean_str(payload.get("bar_code"))[:64]
    remark = _clean_str(payload.get("remark"))[:255]
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM jsh_material WHERE id=%s AND tenant_id=%s AND UPPER(IFNULL(material_type,''))='SEMI' AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (int(material_id), tenant_id),
            )
            if not cur.fetchone():
                raise ValueError("半成品不存在")
            cur.execute(
                "UPDATE jsh_material SET name=%s, standard=%s, unit=%s, remark=%s, update_user=%s WHERE id=%s AND tenant_id=%s",
                (name, standard, unit, remark, username[:64], int(material_id), tenant_id),
            )
            if bar_code:
                cur.execute(
                    "SELECT id FROM jsh_material_extend WHERE tenant_id=%s AND bar_code=%s AND material_id!=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (tenant_id, bar_code, int(material_id)),
                )
                if cur.fetchone():
                    raise ValueError(f"条码「{bar_code}」已被其它产品占用")
                cur.execute(
                    "UPDATE jsh_material_extend SET bar_code=%s, commodity_unit=%s, update_user=%s WHERE material_id=%s AND tenant_id=%s",
                    (bar_code, unit, username[:64], int(material_id), tenant_id),
                )
            conn.commit()
    return {"success": True, "id": int(material_id)}


def invalidate_semi_material(tenant_id: int, username: str, material_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE jsh_material SET delete_flag='1', is_valid=1, update_user=%s WHERE id=%s AND tenant_id=%s AND UPPER(IFNULL(material_type,''))='SEMI'",
                (username[:64], int(material_id), tenant_id),
            )
            if cur.rowcount == 0:
                raise ValueError("半成品不存在")
            cur.execute(
                "UPDATE jsh_material_extend SET delete_Flag='1', is_valid=1, update_user=%s WHERE material_id=%s AND tenant_id=%s",
                (username[:64], int(material_id), tenant_id),
            )
            conn.commit()
    return {"success": True}


def record_multi_shelf_putaway(
    tenant_id: int,
    username: str,
    depot_id: int,
    allocations: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """记录一物多货架上架明细，并将商品全部占用货架位逗号拼接同步回 jsh_material.position。"""
    if not depot_id or not allocations:
        return {"updated": 0}
    touched_mids = set()
    updated = 0
    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 1. 先校验所有目标货架位必须真实存在且处于启用状态，并按物料聚合增量校验不超过该仓库实时库存
            parsed_allocs: List[Tuple[int, int, str, str, float]] = []
            delta_by_mid: Dict[int, float] = {}
            for al in allocations:
                mid = int(al.get("material_id") or 0)
                bc = _clean_str(al.get("bar_code"))
                loc = _clean_str(al.get("location_code"))[:64]
                qty = round(_to_float(al.get("qty"), 0.0), 4)
                if not mid and bc:
                    cur.execute(
                        "SELECT material_id, id FROM jsh_material_extend WHERE tenant_id=%s AND bar_code=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                        (tenant_id, bc),
                    )
                    me_r = cur.fetchone()
                    if me_r:
                        mid = int(me_r["material_id"])
                        al["material_extend_id"] = int(me_r["id"])
                me_id = int(al.get("material_extend_id") or 0)
                if not mid or not loc or qty <= 0:
                    continue
                cur.execute(
                    """
                    SELECT id FROM erp_depot_location
                    WHERE tenant_id = %s AND depot_id = %s AND location_code = %s AND enabled = 1 AND is_valid = 0
                    LIMIT 1
                    """,
                    (tenant_id, int(depot_id), loc),
                )
                if not cur.fetchone():
                    raise ValueError(f"货架位「{loc}」在当前仓库中不存在或已停用，禁止上架")
                if not me_id and bc:
                    cur.execute(
                        "SELECT id FROM jsh_material_extend WHERE tenant_id=%s AND material_id=%s AND bar_code=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                        (tenant_id, mid, bc),
                    )
                    me_r2 = cur.fetchone()
                    if me_r2:
                        me_id = int(me_r2["id"])
                parsed_allocs.append((mid, me_id, bc, loc, qty))
                delta_by_mid[mid] = round(delta_by_mid.get(mid, 0.0) + qty, 4)

            for mid, add_qty in delta_by_mid.items():
                live_stock = _get_material_stock_in_depot(cur, tenant_id, mid, int(depot_id))
                cur.execute(
                    """
                    SELECT COALESCE(SUM(qty), 0) AS shelf_sum
                    FROM erp_material_location_stock
                    WHERE tenant_id = %s AND depot_id = %s AND material_id = %s AND is_valid = 0
                    """,
                    (tenant_id, int(depot_id), mid),
                )
                existing_shelf = _to_float((cur.fetchone() or {}).get("shelf_sum"), 0.0)
                if existing_shelf + add_qty > live_stock + 1e-4:
                    raise ValueError(
                        f"上架数量超限：物料(ID={mid})当前仓库库存 {live_stock}，已上架 {existing_shelf}，本次上架 {add_qty} 超过可上架余量 {max(0.0, round(live_stock - existing_shelf, 4))}"
                    )

            for mid, me_id, bc, loc, qty in parsed_allocs:
                cur.execute(
                    """
                    INSERT INTO erp_material_location_stock
                      (tenant_id, depot_id, material_id, material_extend_id, bar_code, location_code, qty, create_user, update_user, is_valid)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                    ON DUPLICATE KEY UPDATE
                      qty = qty + VALUES(qty),
                      bar_code = IF(VALUES(bar_code) != '', VALUES(bar_code), bar_code),
                      update_user = VALUES(update_user),
                      is_valid = 0
                    """,
                    (tenant_id, int(depot_id), mid, me_id, bc[:64], loc, qty, username[:64], username[:64]),
                )
                touched_mids.add(mid)
                updated += 1

            for mid in touched_mids:
                cur.execute(
                    """
                    SELECT location_code FROM erp_material_location_stock
                    WHERE tenant_id = %s AND material_id = %s AND is_valid = 0 AND qty > 0
                    GROUP BY location_code
                    ORDER BY MIN(id) ASC
                    """,
                    (tenant_id, mid),
                )
                locs = [str(r["location_code"]).strip() for r in (cur.fetchall() or []) if str(r.get("location_code") or "").strip()]
                if locs:
                    joined = ",".join(locs)[:250]
                    cur.execute(
                        "UPDATE jsh_material SET position = %s WHERE id = %s AND tenant_id = %s",
                        (joined, mid, tenant_id),
                    )
            conn.commit()
    return {"updated": updated, "materials": list(touched_mids)}


def get_material_live_stock_breakdown(tenant_id: int, material_id: int) -> Dict[str, Any]:
    """返回单个商品的各仓实时库存、货架分布明细、以及按 SKU 维度的实时库存明细。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.id AS depot_id, d.name AS depot_name, IFNULL(d.depot_code, '') AS depot_code,
                       COALESCE(SUM(cs.current_number), 0) AS current_number
                FROM jsh_depot d
                LEFT JOIN jsh_material_current_stock cs
                  ON cs.depot_id = d.id AND cs.material_id = %s AND cs.tenant_id = %s AND IFNULL(cs.delete_flag,'0') != '1'
                WHERE d.tenant_id = %s AND IFNULL(d.delete_flag,'0') != '1'
                  AND UPPER(IFNULL(d.depot_type,'GENERAL')) != 'PLATFORM'
                GROUP BY d.id, d.name, d.depot_code
                ORDER BY current_number DESC, d.id ASC
                """,
                (material_id, tenant_id, tenant_id),
            )
            by_depot = [_serialize_row(r) for r in (cur.fetchall() or [])]

            cur.execute(
                """
                SELECT mls.id, mls.depot_id, IFNULL(d.name, '') AS depot_name, IFNULL(d.depot_code, '') AS depot_code,
                       mls.location_code, mls.bar_code, IFNULL(me.sku, '') AS sku, mls.qty
                FROM erp_material_location_stock mls
                LEFT JOIN jsh_depot d ON d.id = mls.depot_id
                LEFT JOIN jsh_material_extend me ON me.id = mls.material_extend_id
                WHERE mls.tenant_id = %s AND mls.material_id = %s AND mls.is_valid = 0 AND mls.qty > 0
                ORDER BY mls.depot_id ASC, mls.location_code ASC
                """,
                (tenant_id, material_id),
            )
            by_shelf = [_serialize_row(r) for r in (cur.fetchall() or [])]

            cur.execute(
                """
                SELECT me.id AS me_id, me.bar_code, IFNULL(me.sku, '') AS sku,
                       IFNULL(me.commodity_unit, '') AS unit, IFNULL(me.sku_img, '') AS sku_img,
                       COALESCE((
                         SELECT SUM(CASE
                           WHEN dh.type = '入库' THEN ABS(IFNULL(di.basic_number, di.oper_number))
                           WHEN dh.type = '出库' THEN -ABS(IFNULL(di.basic_number, di.oper_number))
                           ELSE 0 END)
                         FROM jsh_depot_item di
                         JOIN jsh_depot_head dh ON dh.id = di.header_id AND IFNULL(dh.delete_flag,'0') != '1'
                         WHERE di.material_extend_id = me.id AND IFNULL(di.delete_flag,'0') != '1'
                           AND dh.status IN ('1','2','3')
                       ), 0) AS sku_stock
                FROM jsh_material_extend me
                WHERE me.tenant_id = %s AND me.material_id = %s AND IFNULL(me.delete_flag,'0') != '1'
                ORDER BY me.default_flag DESC, me.id ASC
                """,
                (tenant_id, material_id),
            )
            by_sku = [_serialize_row(r) for r in (cur.fetchall() or [])]

    total_stock = round(sum(_to_float(x.get("current_number")) for x in by_depot), 4)
    return {
        "material_id": material_id,
        "total_stock": total_stock,
        "by_depot": by_depot,
        "by_shelf": by_shelf,
        "by_sku": by_sku,
    }


def get_warehouse_stock_matrix(
    tenant_id: int,
    material_ids: Optional[List[int]] = None,
    bar_codes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """一次查询多个商品/物料在所有实体仓库中的实时库存与货架，供逐行选择出库仓库使用。"""
    mids = [int(x) for x in (material_ids or []) if str(x).isdigit() and int(x) > 0]
    bcs = [_clean_str(x) for x in (bar_codes or []) if _clean_str(x)]

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, IFNULL(depot_code, '') AS depot_code,
                       UPPER(IFNULL(depot_type, 'GENERAL')) AS depot_type,
                       IFNULL(is_default, 0) AS is_default
                FROM jsh_depot
                WHERE tenant_id = %s AND IFNULL(delete_flag, '0') != '1'
                  AND IFNULL(enabled, 1) = 1
                  AND UPPER(IFNULL(depot_type, 'GENERAL')) != 'PLATFORM'
                ORDER BY is_default DESC, id ASC
                """,
                (tenant_id,),
            )
            depots = [_serialize_row(d) for d in (cur.fetchall() or [])]
            depot_ids = [int(d["id"]) for d in depots]

            if bcs:
                ph = ",".join(["%s"] * len(bcs))
                cur.execute(
                    f"""
                    SELECT DISTINCT material_id, bar_code
                    FROM jsh_material_extend
                    WHERE tenant_id = %s AND IFNULL(delete_flag, '0') != '1'
                      AND bar_code IN ({ph})
                    """,
                    [tenant_id, *bcs],
                )
                for rr in cur.fetchall() or []:
                    mid_v = int(rr["material_id"])
                    if mid_v not in mids:
                        mids.append(mid_v)

            if not mids or not depot_ids:
                return {"depots": depots, "by_material": {}, "by_barcode": {}}

            ph_m = ",".join(["%s"] * len(mids))
            cur.execute(
                f"""
                SELECT m.id, TRIM(IFNULL(m.position, '')) AS position,
                       (SELECT me.bar_code FROM jsh_material_extend me
                        WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                        ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code
                FROM jsh_material m
                WHERE m.tenant_id = %s AND m.id IN ({ph_m})
                """,
                [tenant_id, *mids],
            )
            mat_meta: Dict[int, Dict[str, Any]] = {}
            for r in cur.fetchall() or []:
                mat_meta[int(r["id"])] = {
                    "position": _clean_str(r.get("position")),
                    "bar_code": _clean_str(r.get("bar_code")),
                }

            # 查找已知货架位归属仓库（便于准确在对应仓库下展示货架）
            loc_depot_map: Dict[str, int] = {}
            cur.execute(
                """
                SELECT location_code, depot_id FROM erp_depot_location
                WHERE tenant_id = %s AND is_valid = 0
                """,
                (tenant_id,),
            )
            for lr in cur.fetchall() or []:
                lc = _clean_str(lr.get("location_code"))
                if lc and lr.get("depot_id"):
                    loc_depot_map[lc] = int(lr["depot_id"])

            ph_d = ",".join(["%s"] * len(depot_ids))
            cur.execute(
                f"""
                SELECT material_id, depot_id, COALESCE(SUM(current_number), 0) AS qty
                FROM jsh_material_current_stock
                WHERE tenant_id = %s AND IFNULL(delete_flag, '0') != '1'
                  AND material_id IN ({ph_m}) AND depot_id IN ({ph_d})
                GROUP BY material_id, depot_id
                """,
                [tenant_id, *mids, *depot_ids],
            )
            stock_map: Dict[Tuple[int, int], float] = {}
            for sr in cur.fetchall() or []:
                stock_map[(int(sr["material_id"]), int(sr["depot_id"]))] = round(_to_float(sr.get("qty"), 0.0), 4)

            # 同步查询真实货架台账 erp_material_location_stock（含多货架在架数量，按库存降序）
            depot_name_map = {int(d["id"]): _clean_str(d.get("name")) for d in depots}
            cur.execute(
                f"""
                SELECT material_id, depot_id, location_code, COALESCE(qty, 0) AS qty
                FROM erp_material_location_stock
                WHERE tenant_id = %s AND is_valid = 0 AND COALESCE(qty, 0) > 0
                  AND material_id IN ({ph_m})
                ORDER BY qty DESC, id DESC
                """,
                [tenant_id, *mids],
            )
            shelves_by_mid: Dict[int, List[Dict[str, Any]]] = {}
            shelf_by_mid_depot: Dict[Tuple[int, int], str] = {}
            for lr2 in cur.fetchall() or []:
                m_i = int(lr2["material_id"])
                d_i = int(lr2["depot_id"])
                lc_i = _clean_str(lr2.get("location_code"))
                if not lc_i:
                    continue
                shelves_by_mid.setdefault(m_i, []).append({
                    "depot_id": d_i,
                    "depot_name": depot_name_map.get(d_i, ""),
                    "location_code": lc_i,
                    "qty": round(_to_float(lr2.get("qty"), 0.0), 4),
                })
                if (m_i, d_i) not in shelf_by_mid_depot:
                    shelf_by_mid_depot[(m_i, d_i)] = lc_i

            by_material: Dict[str, Any] = {}
            by_barcode: Dict[str, Any] = {}
            for mid in mids:
                meta = mat_meta.get(mid) or {}
                m_shelves = shelves_by_mid.get(mid) or []
                pos = (m_shelves[0]["location_code"] if m_shelves else "") or meta.get("position", "")
                pos_depot = (m_shelves[0]["depot_id"] if m_shelves else None) or loc_depot_map.get(pos)
                d_info: Dict[str, Any] = {}
                best_depot_id = None
                best_score = (-1, -1.0, -1)
                for idx, d in enumerate(depots):
                    did = int(d["id"])
                    qty = stock_map.get((mid, did), 0.0)
                    show_pos = shelf_by_mid_depot.get((mid, did)) or (pos if (pos and (pos_depot == did or pos_depot is None)) else "")
                    d_info[str(did)] = {"stock": qty, "position": show_pos}
                    # 优先选择有库存最多的仓；库存相同时成品仓/默认仓优先
                    score = (
                        1 if qty > 0 else 0,
                        qty,
                        2 if d.get("depot_type") == "FINISHED" else (1 if d.get("is_default") else 0),
                        -idx,
                    )
                    if best_depot_id is None or score > best_score:
                        best_score = score
                        best_depot_id = did
                entry = {
                    "material_id": mid,
                    "bar_code": meta.get("bar_code", ""),
                    "position": pos,
                    "primary_depot_id": pos_depot or best_depot_id,
                    "best_depot_id": best_depot_id,
                    "shelves": m_shelves,
                    "depots": d_info,
                }
                by_material[str(mid)] = entry
                if entry["bar_code"]:
                    by_barcode[entry["bar_code"]] = entry
            return {"depots": depots, "by_material": by_material, "by_barcode": by_barcode}


def preview_bom_for_assemble(
    tenant_id: int,
    bom_id: int,
    qty: float = 1.0,
    raw_depot_id: Optional[int] = None,
) -> Dict[str, Any]:
    """按 BOM 展开组装加工所需的目标成品与全部子件物料（含本仓实时库存、货架位与缺料预警）。"""
    assemble_qty = max(1, int(round(_to_float(qty, 1.0))))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, bom_name, material_bar_code, material_name, total_cost FROM cs_erp_bom "
                "WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (int(bom_id), tenant_id),
            )
            bom = cur.fetchone()
            if not bom:
                raise ValueError("所选 BOM 清单不存在")

            target_product = None
            bcode = _clean_str(bom.get("material_bar_code"))
            if bcode:
                cur.execute(
                    """
                    SELECT m.id, m.name, IFNULL(m.standard,'') AS standard, IFNULL(m.unit,'PCS') AS unit,
                           TRIM(IFNULL(m.position,'')) AS position, me.bar_code,
                           COALESCE(me.purchase_decimal, 0) AS purchase_price
                    FROM jsh_material_extend me
                    JOIN jsh_material m ON m.id = me.material_id AND IFNULL(m.delete_flag,'0')!='1'
                    WHERE me.bar_code = %s AND IFNULL(me.delete_flag,'0')!='1'
                    LIMIT 1
                    """,
                    (bcode,),
                )
                tp = cur.fetchone()
                if tp:
                    target_product = _serialize_row(tp)

            cur.execute(
                """
                SELECT bi.unit_qty, bi.loss_rate, bi.unit_price, bi.part_name, bi.spec, bi.unit,
                       bm.erp_material_id
                FROM cs_erp_bom_item bi
                LEFT JOIN cs_erp_bom_material bm ON bm.id = bi.master_material_id
                WHERE bi.bom_id = %s AND bi.is_valid = 0 AND IFNULL(bi.supply_status, 'NORMAL') != 'DNP'
                ORDER BY bi.id ASC
                """,
                (int(bom_id),),
            )
            merged: Dict[int, Dict[str, Any]] = {}
            for bi in cur.fetchall() or []:
                erp_mid = bi.get("erp_material_id")
                if not erp_mid:
                    continue
                mid = int(erp_mid)
                u_qty = _to_float(bi.get("unit_qty"), 0.0)
                loss = _to_float(bi.get("loss_rate"), 0.0)
                req_qty = math.ceil(u_qty * assemble_qty * (1.0 + loss / 100.0))
                if req_qty <= 0:
                    continue
                if mid in merged:
                    merged[mid]["required_qty"] += req_qty
                    merged[mid]["unit_qty"] = round(merged[mid]["unit_qty"] + u_qty, 4)
                    continue
                cur.execute(
                    """
                    SELECT m.id, m.name, IFNULL(m.standard,'') AS standard, IFNULL(m.unit,'PCS') AS unit,
                           TRIM(IFNULL(m.position,'')) AS position,
                           (SELECT me.bar_code FROM jsh_material_extend me
                            WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                            ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code
                    FROM jsh_material m
                    WHERE m.id = %s AND m.tenant_id = %s AND IFNULL(m.delete_flag,'0')!='1'
                    LIMIT 1
                    """,
                    (mid, tenant_id),
                )
                mr = cur.fetchone()
                if not mr or not mr.get("bar_code"):
                    continue
                depot_stk = _get_material_stock_in_depot(cur, tenant_id, mid, int(raw_depot_id) if raw_depot_id else None)
                merged[mid] = {
                    "material_id": mid,
                    "bar_code": _clean_str(mr.get("bar_code")),
                    "name": _clean_str(mr.get("name") or bi.get("part_name")),
                    "standard": _clean_str(mr.get("standard") or bi.get("spec")),
                    "unit": _clean_str(mr.get("unit") or bi.get("unit") or "PCS"),
                    "position": _clean_str(mr.get("position")),
                    "unit_qty": round(u_qty, 4),
                    "required_qty": int(req_qty),
                    "depot_stock": float(depot_stk),
                    "unit_price": round(_to_float(bi.get("unit_price"), 0.0), 4),
                }

            components = []
            for item in merged.values():
                item["shortage"] = max(0, int(item["required_qty"]) - int(math.floor(item["depot_stock"])))
                components.append(item)

            return {
                "bom_id": int(bom["id"]),
                "bom_name": _clean_str(bom.get("bom_name")),
                "assemble_qty": assemble_qty,
                "bom_unit_cost": round(_to_float(bom.get("total_cost"), 0.0), 4),
                "target_product": target_product,
                "components": components,
            }


# ==============================================================================
# 通用传统 jsh_* 列表查询（支持筛选有效 / 已失效 / 全部，严格 tenant_id 隔离）
# ==============================================================================

def list_legacy_jsh_records(
    tenant_id: int,
    resource: str,
    current_page: int = 1,
    page_size: int = 20,
    search_raw: str = "",
    is_valid: str = "1",
) -> Dict[str, Any]:
    res = _clean_str(resource)
    page = max(1, int(current_page or 1))
    size = min(200, max(1, int(page_size or 20)))
    offset = (page - 1) * size
    iv = _clean_str(is_valid or "1").lower()

    s: Dict[str, Any] = {}
    if search_raw:
        try:
            parsed = json.loads(search_raw)
            if isinstance(parsed, dict):
                s = parsed
        except Exception:
            s = {}

    def _valid_clause(alias: str, has_is_valid: bool = True) -> Optional[str]:
        if iv == "all":
            return None
        if iv == "1":
            return f"(IFNULL({alias}.delete_flag,'0') = '1'" + (f" OR IFNULL({alias}.is_valid, 0) = 1)" if has_is_valid else ")")
        return f"(IFNULL({alias}.delete_flag,'0') != '1'" + (f" AND IFNULL({alias}.is_valid, 0) = 0)" if has_is_valid else ")")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            if res == "depotHead":
                clauses = ["dh.tenant_id = %s"]
                params: List[Any] = [tenant_id]
                vc = _valid_clause("dh", True)
                if vc:
                    clauses.append(vc)
                if _clean_str(s.get("type")):
                    clauses.append("dh.type = %s")
                    params.append(_clean_str(s.get("type")))
                if _clean_str(s.get("subType")):
                    clauses.append("dh.sub_type = %s")
                    params.append(_clean_str(s.get("subType")))
                if _clean_str(s.get("number")):
                    clauses.append("dh.number LIKE %s")
                    params.append(f"%{_clean_str(s.get('number'))}%")
                if _clean_str(s.get("status")):
                    clauses.append("dh.status = %s")
                    params.append(_clean_str(s.get("status")))
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_depot_head dh WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(
                    f"""
                    SELECT dh.*,
                           IFNULL(sup.supplier, '') AS organName,
                           IFNULL(u.username, '') AS userName,
                           IFNULL(acc.name, '') AS accountName,
                           (SELECT GROUP_CONCAT(CONCAT(IFNULL(m.name,''), IF(IFNULL(m.standard,'')!='', CONCAT(' ', m.standard), '')) SEPARATOR ', ')
                            FROM jsh_depot_item di LEFT JOIN jsh_material m ON m.id = di.material_id
                            WHERE di.header_id = dh.id) AS materialsList
                    FROM jsh_depot_head dh
                    LEFT JOIN jsh_supplier sup ON sup.id = dh.organ_id
                    LEFT JOIN jsh_user u ON u.id = dh.creator
                    LEFT JOIN jsh_account acc ON acc.id = dh.account_id
                    WHERE {w}
                    ORDER BY dh.id DESC LIMIT %s OFFSET %s
                    """,
                    [*params, size, offset],
                )
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    row_item = {
                        "id": int(d["id"]),
                        "number": d.get("number") or "",
                        "defaultNumber": d.get("default_number") or d.get("number") or "",
                        "type": d.get("type") or "",
                        "subType": d.get("sub_type") or "",
                        "organId": d.get("organ_id"),
                        "organName": d.get("organName") or "",
                        "materialsList": d.get("materialsList") or "",
                        "status": str(d.get("status") or "0"),
                        "linkNumber": d.get("link_number") or "",
                        "linkApply": d.get("link_apply") or "",
                        "expressCompany": d.get("express_company") or "",
                        "trackingNo": d.get("tracking_no") or "",
                        "deliveryMethod": d.get("delivery_method") or "",
                        "remark": d.get("remark") or "",
                        "userName": d.get("userName") or "",
                        "accountName": d.get("accountName") or "",
                        "operTimeStr": str(d.get("oper_time") or d.get("create_time") or ""),
                        "createTimeStr": str(d.get("create_time") or ""),
                        "updateTimeStr": str(d.get("update_time") or d.get("create_time") or ""),
                        "createUser": d.get("create_user") or d.get("userName") or "",
                        "updateUser": d.get("update_user") or d.get("create_user") or d.get("userName") or "",
                        "deleteFlag": "1" if is_inv else "0",
                        "isValid": 1 if is_inv else 0,
                    }
                    if not s.get("hidePrice"):
                        row_item["totalPrice"] = _to_float(d.get("total_price"), 0.0)
                        row_item["discountLastMoney"] = _to_float(d.get("discount_last_money"), 0.0)
                        row_item["changeAmount"] = _to_float(d.get("change_amount"), 0.0)
                    rows.append(row_item)
                return {"rows": rows, "total": total}

            if res == "supplier":
                clauses = ["s.tenant_id = %s"]
                params = [tenant_id]
                vc = _valid_clause("s", True)
                if vc:
                    clauses.append(vc)
                if _clean_str(s.get("type")):
                    clauses.append("s.type = %s")
                    params.append(_clean_str(s.get("type")))
                if _clean_str(s.get("supplier")):
                    clauses.append("s.supplier LIKE %s")
                    params.append(f"%{_clean_str(s.get('supplier'))}%")
                if _clean_str(s.get("phonenum")):
                    clauses.append("s.phone_num LIKE %s")
                    params.append(f"%{_clean_str(s.get('phonenum'))}%")
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_supplier s WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(f"SELECT s.* FROM jsh_supplier s WHERE {w} ORDER BY s.id DESC LIMIT %s OFFSET %s", [*params, size, offset])
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    rows.append({
                        "id": int(d["id"]),
                        "supplier": d.get("supplier") or "",
                        "contacts": d.get("contacts") or "",
                        "phoneNum": d.get("phone_num") or "",
                        "telephone": d.get("telephone") or "",
                        "email": d.get("email") or "",
                        "type": d.get("type") or "",
                        "enabled": bool(d.get("enabled")),
                        "allNeedPay": _to_float(d.get("all_need_pay"), 0.0),
                        "allNeedGet": _to_float(d.get("all_need_get"), 0.0),
                        "description": d.get("description") or "",
                        "deleteFlag": "1" if is_inv else "0",
                        "isValid": 1 if is_inv else 0,
                    })
                return {"rows": rows, "total": total}

            if res == "depot":
                clauses = ["d.tenant_id = %s"]
                params = [tenant_id]
                vc = _valid_clause("d", True)
                if vc:
                    clauses.append(vc)
                if _clean_str(s.get("name")):
                    clauses.append("d.name LIKE %s")
                    params.append(f"%{_clean_str(s.get('name'))}%")
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_depot d WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(f"SELECT d.* FROM jsh_depot d WHERE {w} ORDER BY d.id DESC LIMIT %s OFFSET %s", [*params, size, offset])
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    rows.append({
                        "id": int(d["id"]),
                        "name": d.get("name") or "",
                        "address": d.get("address") or "",
                        "warehousing": _to_float(d.get("warehousing"), 0.0),
                        "truckage": _to_float(d.get("truckage"), 0.0),
                        "remark": d.get("remark") or "",
                        "isDefault": bool(d.get("is_default")),
                        "enabled": bool(d.get("enabled")),
                        "depotType": d.get("depot_type") or "GENERAL",
                        "deleteFlag": "1" if is_inv else "0",
                        "isValid": 1 if is_inv else 0,
                    })
                return {"rows": rows, "total": total}

            if res == "material":
                clauses = ["m.tenant_id = %s"]
                params = [tenant_id]
                vc = _valid_clause("m", True)
                if vc:
                    clauses.append(vc)
                kw = _clean_str(s.get("materialParam"))
                if kw:
                    clauses.append("(m.name LIKE %s OR m.standard LIKE %s OR m.model LIKE %s)")
                    params.extend([f"%{kw}%", f"%{kw}%", f"%{kw}%"])
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_material m WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(
                    f"""
                    SELECT m.*,
                           (SELECT me.bar_code FROM jsh_material_extend me WHERE me.material_id = m.id ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS mBarCode,
                           (SELECT me.purchase_decimal FROM jsh_material_extend me WHERE me.material_id = m.id ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS purchaseDecimal,
                           (SELECT me.commodity_decimal FROM jsh_material_extend me WHERE me.material_id = m.id ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS commodityDecimal,
                           (SELECT me.wholesale_decimal FROM jsh_material_extend me WHERE me.material_id = m.id ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS wholesaleDecimal
                    FROM jsh_material m WHERE {w} ORDER BY m.id DESC LIMIT %s OFFSET %s
                    """,
                    [*params, size, offset],
                )
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    rows.append({
                        "id": int(d["id"]),
                        "name": d.get("name") or "",
                        "standard": d.get("standard") or "",
                        "model": d.get("model") or "",
                        "unit": d.get("unit") or "",
                        "mBarCode": d.get("mBarCode") or "",
                        "purchaseDecimal": _to_float(d.get("purchaseDecimal"), 0.0),
                        "commodityDecimal": _to_float(d.get("commodityDecimal"), 0.0),
                        "wholesaleDecimal": _to_float(d.get("wholesaleDecimal"), 0.0),
                        "stock": 0,
                        "enabled": bool(d.get("enabled")),
                        "deleteFlag": "1" if is_inv else "0",
                        "isValid": 1 if is_inv else 0,
                    })
                return {"rows": rows, "total": total}

            if res == "account":
                clauses = ["a.tenant_id = %s"]
                params = [tenant_id]
                vc = _valid_clause("a", True)
                if vc:
                    clauses.append(vc)
                if _clean_str(s.get("name")):
                    clauses.append("a.name LIKE %s")
                    params.append(f"%{_clean_str(s.get('name'))}%")
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_account a WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(f"SELECT a.* FROM jsh_account a WHERE {w} ORDER BY a.id DESC LIMIT %s OFFSET %s", [*params, size, offset])
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    rows.append({
                        "id": int(d["id"]),
                        "name": d.get("name") or "",
                        "serialNo": d.get("serial_no") or "",
                        "initialAmount": _to_float(d.get("initial_amount"), 0.0),
                        "currentAmount": _to_float(d.get("current_amount"), 0.0),
                        "isDefault": bool(d.get("is_default")),
                        "enabled": bool(d.get("enabled")),
                        "remark": d.get("remark") or "",
                        "deleteFlag": "1" if is_inv else "0",
                        "isValid": 1 if is_inv else 0,
                    })
                return {"rows": rows, "total": total}

            if res == "accountHead":
                clauses = ["ah.tenant_id = %s"]
                params = [tenant_id]
                vc = _valid_clause("ah", True)
                if vc:
                    clauses.append(vc)
                if _clean_str(s.get("type")):
                    clauses.append("ah.type = %s")
                    params.append(_clean_str(s.get("type")))
                if _clean_str(s.get("billNo")):
                    clauses.append("ah.bill_no LIKE %s")
                    params.append(f"%{_clean_str(s.get('billNo'))}%")
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_account_head ah WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(
                    f"""
                    SELECT ah.*, IFNULL(sup.supplier,'') AS organName, IFNULL(u.username,'') AS userName, IFNULL(acc.name,'') AS accountName
                    FROM jsh_account_head ah
                    LEFT JOIN jsh_supplier sup ON sup.id = ah.organ_id
                    LEFT JOIN jsh_user u ON u.id = ah.creator
                    LEFT JOIN jsh_account acc ON acc.id = ah.account_id
                    WHERE {w} ORDER BY ah.id DESC LIMIT %s OFFSET %s
                    """,
                    [*params, size, offset],
                )
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    rows.append({
                        "id": int(d["id"]),
                        "billNo": d.get("bill_no") or "",
                        "type": d.get("type") or "",
                        "organName": d.get("organName") or "",
                        "accountName": d.get("accountName") or "",
                        "totalPrice": _to_float(d.get("total_price"), 0.0),
                        "changeAmount": _to_float(d.get("change_amount"), 0.0),
                        "status": str(d.get("status") or "0"),
                        "remark": d.get("remark") or "",
                        "userName": d.get("userName") or "",
                        "billTimeStr": str(d.get("bill_time") or ""),
                        "deleteFlag": "1" if is_inv else "0",
                        "isValid": 1 if is_inv else 0,
                    })
                return {"rows": rows, "total": total}

            table_map = {
                "unit": ("jsh_unit", "name"),
                "materialAttribute": ("jsh_material_attribute", "attribute_name"),
                "role": ("jsh_role", "name"),
                "person": ("jsh_person", "name"),
                "user": ("jsh_user", "username"),
            }
            if res in table_map:
                tbl, name_col = table_map[res]
                clauses = ["t.tenant_id = %s"]
                params = [tenant_id]
                vc = _valid_clause("t", True)
                if vc:
                    clauses.append(vc)
                kw = _clean_str(s.get("name") or s.get("userName") or s.get("loginName"))
                if kw:
                    clauses.append(f"t.{name_col} LIKE %s")
                    params.append(f"%{kw}%")
                w = " AND ".join(clauses)
                cur.execute(f"SELECT COUNT(*) AS cnt FROM {tbl} t WHERE {w}", params)
                total = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(f"SELECT t.* FROM {tbl} t WHERE {w} ORDER BY t.id DESC LIMIT %s OFFSET %s", [*params, size, offset])
                rows = []
                for r in (cur.fetchall() or []):
                    d = _serialize_row(r)
                    is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                    d["deleteFlag"] = "1" if is_inv else "0"
                    d["isValid"] = 1 if is_inv else 0
                    if "login_name" in d:
                        d["loginName"] = d["login_name"]
                    if "attribute_name" in d:
                        d["attributeName"] = d["attribute_name"]
                    if "attribute_value" in d:
                        d["attributeValue"] = d["attribute_value"]
                    rows.append(d)
                return {"rows": rows, "total": total}

            raise ValueError(f"不支持的资源类型: {res}")


# ==================== 委外多余原料退库：导入解析 ====================

def parse_outsource_return_file(tenant_id: int, wo_id: int, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
    """解析委外多余原料退库 Excel (.xlsx) 或 CSV 文件，按物料ID/名称+规格匹配本委外单可退原料。"""
    import csv
    import io

    if not raw_bytes:
        raise ValueError("上传文件为空")
    fname = (filename or "").lower()

    rows_raw: List[List[str]] = []
    if fname.endswith(".xlsx") or fname.endswith(".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
            ws = wb.active
            for r in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip() for v in r]
                if any(vals):
                    rows_raw.append(vals)
        except Exception as exc:
            raise ValueError(f"Excel 文件解析失败：{exc}")
    elif fname.endswith(".csv") or fname.endswith(".txt"):
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
            try:
                text = raw_bytes.decode(enc)
                break
            except Exception:
                continue
        if not text:
            raise ValueError("CSV 编码无法识别，请另存为 UTF-8 CSV 或 Excel (.xlsx)")
        reader = csv.reader(io.StringIO(text))
        for r in reader:
            vals = [str(v or "").strip() for v in r]
            if any(vals):
                rows_raw.append(vals)
    else:
        raise ValueError("仅支持 .xlsx 或 .csv 格式的退料清单文件")

    if len(rows_raw) < 2:
        raise ValueError("文件内容不足，至少需要表头行与一条退料数据")

    # 识别表头列索引
    header = [c.strip().lower() for c in rows_raw[0]]
    col_mid = col_name = col_spec = col_qty = -1
    for idx, h in enumerate(header):
        if col_mid < 0 and any(k in h for k in ("物料id", "原料id", "material_id", "商品id")):
            col_mid = idx
        elif col_qty < 0 and any(k in h for k in ("本次退料", "退料数量", "退库数量", "return_qty", "退回数量")):
            col_qty = idx
        elif col_name < 0 and any(k in h for k in ("原料名称", "物料名称", "商品名称", "名称", "name")):
            col_name = idx
        elif col_spec < 0 and any(k in h for k in ("规格", "型号", "spec", "standard")):
            col_spec = idx
    if col_qty < 0:
        for idx, h in enumerate(header):
            if "数量" in h or h == "qty":
                col_qty = idx
                break
    if col_qty < 0 or (col_mid < 0 and col_name < 0 and col_spec < 0):
        raise ValueError("未能识别表头，请使用「下载退料模板」生成的列（原料名称 / 规格 / 本次退料数量）")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, wo_no FROM erp_outsource_order WHERE id=%s AND tenant_id=%s AND is_valid=0 LIMIT 1",
                (int(wo_id), tenant_id),
            )
            if not cur.fetchone():
                raise ValueError("委外加工单不存在")
            cur.execute(
                """
                SELECT id, material_id, material_name, material_spec, issued_qty, returned_qty
                FROM erp_outsource_material
                WHERE outsource_id=%s AND tenant_id=%s AND is_valid=0
                ORDER BY id ASC
                """,
                (int(wo_id), tenant_id),
            )
            wo_mats = cur.fetchall() or []

    # 按 material_id 汇总本单可退上限
    mat_by_id: Dict[int, Dict[str, Any]] = {}
    for m in wo_mats:
        mid = int(m["material_id"])
        max_ret = max(0.0, _to_float(m.get("issued_qty"), 0.0) - _to_float(m.get("returned_qty"), 0.0))
        if mid not in mat_by_id:
            mat_by_id[mid] = {
                "material_id": mid,
                "material_name": _clean_str(m.get("material_name")),
                "material_spec": _clean_str(m.get("material_spec")),
                "max_return": max_ret,
            }
        else:
            mat_by_id[mid]["max_return"] = round(mat_by_id[mid]["max_return"] + max_ret, 4)

    def _norm(s: str) -> str:
        return " ".join(str(s or "").strip().lower().split())

    by_name_spec: Dict[tuple, int] = {}
    by_spec_list: Dict[str, List[int]] = {}
    by_name_list: Dict[str, List[int]] = {}
    for mid, info in mat_by_id.items():
        nk = _norm(info["material_name"])
        sk = _norm(info["material_spec"])
        by_name_spec[(nk, sk)] = mid
        if sk:
            by_spec_list.setdefault(sk, []).append(mid)
        if nk:
            by_name_list.setdefault(nk, []).append(mid)

    qty_acc: Dict[int, float] = {}
    skipped: List[str] = []
    for row_idx, r in enumerate(rows_raw[1:], start=2):
        def _cell(ci: int) -> str:
            return r[ci].strip() if 0 <= ci < len(r) else ""

        qty_str = _cell(col_qty).replace(",", "")
        if not qty_str:
            continue
        try:
            qty = float(qty_str)
        except Exception:
            skipped.append(f"第{row_idx}行数量「{qty_str}」格式无效")
            continue
        if qty <= 0:
            continue

        matched_mid = None
        if col_mid >= 0 and _cell(col_mid).isdigit():
            cand = int(_cell(col_mid))
            if cand in mat_by_id:
                matched_mid = cand

        nk = _norm(_cell(col_name)) if col_name >= 0 else ""
        sk = _norm(_cell(col_spec)) if col_spec >= 0 else ""
        if matched_mid is None and (nk or sk):
            if (nk, sk) in by_name_spec:
                matched_mid = by_name_spec[(nk, sk)]
            elif sk and len(by_spec_list.get(sk, [])) == 1:
                matched_mid = by_spec_list[sk][0]
            elif nk and len(by_name_list.get(nk, [])) == 1:
                matched_mid = by_name_list[nk][0]

        if matched_mid is None:
            skipped.append(f"第{row_idx}行「{_cell(col_name)} / {_cell(col_spec)}」未匹配本委外单原料")
            continue

        qty_acc[matched_mid] = round(qty_acc.get(matched_mid, 0.0) + qty, 4)

    matched = []
    for mid, req_qty in qty_acc.items():
        info = mat_by_id[mid]
        max_ret = info["max_return"]
        if max_ret <= 0:
            skipped.append(f"「{info['material_name']} {info['material_spec']}」当前可退上限为 0")
            continue
        final_qty = min(req_qty, max_ret)
        matched.append({
            "material_id": mid,
            "material_name": info["material_name"],
            "material_spec": info["material_spec"],
            "return_qty": round(final_qty, 4),
            "max_return": max_ret,
            "capped": req_qty > max_ret,
        })

    return {
        "matched": matched,
        "matched_count": len(matched),
        "skipped": skipped[:30],
    }


# ==================== 物料真实库存报表（在仓库存 + 委外外发在厂库存） ====================

def list_real_stock_report(
    tenant_id: int,
    q: str = "",
    page: int = 1,
    page_size: int = 20,
    material_type: str = "",
    hide_price: bool = False,
) -> Dict[str, Any]:
    """查询物料/商品真实库存：真实总库存 = 各仓库在库库存 + 委外加工厂外发未耗未退库存。"""
    pg = max(1, int(page or 1))
    sz = max(1, min(200, int(page_size or 20)))
    offset = (pg - 1) * sz
    kw = _clean_str(q)
    mtype = _clean_str(material_type).upper()

    clauses = ["m.tenant_id = %s", "IFNULL(m.delete_flag, '0') != '1'"]
    params: List[Any] = [tenant_id]
    if mtype in ("RAW", "PRODUCT", "SEMI"):
        clauses.append("UPPER(IFNULL(m.material_type, 'PRODUCT')) = %s")
        params.append(mtype)
    if kw:
        like = f"%{kw}%"
        clauses.append(
            "(m.name LIKE %s OR IFNULL(m.standard,'') LIKE %s OR IFNULL(m.model,'') LIKE %s "
            "OR IFNULL(m.position,'') LIKE %s "
            "OR EXISTS (SELECT 1 FROM erp_material_location_stock ls WHERE ls.tenant_id=m.tenant_id AND ls.material_id=m.id AND ls.is_valid=0 AND ls.qty > 0 AND ls.location_code LIKE %s) "
            "OR EXISTS (SELECT 1 FROM jsh_material_extend me2 WHERE me2.material_id=m.id AND IFNULL(me2.delete_flag,'0')!='1' AND me2.bar_code LIKE %s))"
        )
        params.extend([like, like, like, like, like, like])
    where_sql = " AND ".join(clauses)

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_material m WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)

            cur.execute(
                f"""
                SELECT m.id, m.name, m.standard, m.model, m.unit,
                       COALESCE(
                           NULLIF((SELECT GROUP_CONCAT(DISTINCT ls2.location_code ORDER BY ls2.qty DESC SEPARATOR ', ')
                                   FROM erp_material_location_stock ls2
                                   WHERE ls2.tenant_id = m.tenant_id AND ls2.material_id = m.id
                                     AND ls2.is_valid = 0 AND ls2.qty > 0), ''),
                           IFNULL(m.position, '')
                       ) AS position,
                       UPPER(IFNULL(m.material_type, 'PRODUCT')) AS material_type,
                       (SELECT me.bar_code FROM jsh_material_extend me
                        WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                        ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code,
                       COALESCE(
                           NULLIF((SELECT me.purchase_decimal FROM jsh_material_extend me
                                   WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                                   ORDER BY me.default_flag DESC, me.id ASC LIMIT 1), 0),
                           0
                       ) AS unit_price,
                       COALESCE(dep.in_depot_stock, 0) AS in_depot_stock,
                       COALESCE(os.outsource_stock, 0) AS outsource_stock,
                       (COALESCE(dep.in_depot_stock, 0) + COALESCE(os.outsource_stock, 0)) AS real_total_stock
                FROM jsh_material m
                LEFT JOIN (
                    SELECT cs.material_id, SUM(cs.current_number) AS in_depot_stock
                    FROM jsh_material_current_stock cs
                    WHERE cs.tenant_id = %s AND IFNULL(cs.delete_flag,'0')!='1'
                    GROUP BY cs.material_id
                ) dep ON dep.material_id = m.id
                LEFT JOIN (
                    SELECT om.material_id,
                           SUM(GREATEST(0,
                               COALESCE(om.issued_qty, 0)
                               - COALESCE(om.returned_qty, 0)
                               - (CASE WHEN COALESCE(wo.plan_qty, 0) > 0
                                       THEN (COALESCE(wo.completed_qty, 0) / wo.plan_qty) * COALESCE(om.required_qty, 0)
                                       ELSE 0 END)
                           )) AS outsource_stock
                    FROM erp_outsource_material om
                    JOIN erp_outsource_order wo ON wo.id = om.outsource_id
                    WHERE wo.tenant_id = %s AND wo.is_valid = 0 AND om.is_valid = 0
                      AND wo.status IN ('ISSUED', 'PARTIAL_DONE', 'COMPLETED')
                    GROUP BY om.material_id
                ) os ON os.material_id = m.id
                WHERE {where_sql}
                ORDER BY real_total_stock DESC, m.id DESC
                LIMIT %s OFFSET %s
                """,
                [tenant_id, tenant_id, *params, sz, offset],
            )
            items = []
            for r in (cur.fetchall() or []):
                d = _serialize_row(r)
                in_stock = round(_to_float(d.get("in_depot_stock"), 0.0), 4)
                out_stock = round(_to_float(d.get("outsource_stock"), 0.0), 4)
                real_stock = round(in_stock + out_stock, 4)
                price = round(_to_float(d.get("unit_price"), 0.0), 6)
                d["in_depot_stock"] = in_stock
                d["outsource_stock"] = out_stock
                d["real_total_stock"] = real_stock
                if hide_price:
                    d.pop("unit_price", None)
                else:
                    d["unit_price"] = price
                    d["real_stock_value"] = round(real_stock * price, 6)
                items.append(d)

    return {"items": items, "total": total, "page": pg, "page_size": sz}


def get_real_stock_material_detail(tenant_id: int, material_id: int, hide_price: bool = False) -> Dict[str, Any]:
    """查询单个物料/商品的详细库存分布：各仓库在库明细 + 委外加工厂外发在厂明细。"""
    mid = int(material_id)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT m.id, m.name, m.standard, m.model, m.unit, m.position,
                       UPPER(IFNULL(m.material_type, 'PRODUCT')) AS material_type,
                       (SELECT me.bar_code FROM jsh_material_extend me
                        WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                        ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS bar_code,
                       COALESCE(
                           NULLIF((SELECT me.purchase_decimal FROM jsh_material_extend me
                                   WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                                   ORDER BY me.default_flag DESC, me.id ASC LIMIT 1), 0),
                           0
                       ) AS unit_price
                FROM jsh_material m
                WHERE m.id = %s AND m.tenant_id = %s AND IFNULL(m.delete_flag,'0')!='1'
                LIMIT 1
                """,
                (mid, tenant_id),
            )
            mat = cur.fetchone()
            if not mat:
                raise ValueError("物料/商品不存在")

            cur.execute(
                """
                SELECT depot_id, location_code, SUM(qty) AS shelf_qty
                FROM erp_material_location_stock
                WHERE tenant_id = %s AND material_id = %s AND is_valid = 0 AND qty > 0
                GROUP BY depot_id, location_code
                ORDER BY shelf_qty DESC, location_code ASC
                """,
                (tenant_id, mid),
            )
            shelves_by_depot: Dict[int, List[Dict[str, Any]]] = {}
            for sr in (cur.fetchall() or []):
                did = int(sr["depot_id"])
                code = _clean_str(sr.get("location_code"))
                sq = round(_to_float(sr.get("shelf_qty"), 0.0), 4)
                if code and sq > 0:
                    shelves_by_depot.setdefault(did, []).append({"location_code": code, "qty": sq})

            by_depot = []
            in_depot_total = 0.0
            cur.execute(
                """
                SELECT cs.depot_id, IFNULL(d.name, '') AS depot_name, IFNULL(d.depot_code, '') AS depot_code,
                       cs.current_number
                FROM jsh_material_current_stock cs
                LEFT JOIN jsh_depot d ON d.id = cs.depot_id
                WHERE cs.tenant_id = %s AND cs.material_id = %s AND IFNULL(cs.delete_flag,'0')!='1'
                  AND COALESCE(cs.current_number, 0) != 0
                ORDER BY cs.current_number DESC, cs.depot_id ASC
                """,
                (tenant_id, mid),
            )
            for r in (cur.fetchall() or []):
                did = int(r["depot_id"])
                qty = round(_to_float(r.get("current_number"), 0.0), 4)
                in_depot_total = round(in_depot_total + qty, 4)
                dep_shelves = shelves_by_depot.get(did, [])
                shelf_sum = round(sum(x["qty"] for x in dep_shelves), 4)
                unalloc = round(max(0.0, qty - shelf_sum), 4)
                by_depot.append({
                    "depot_id": did,
                    "depot_name": r.get("depot_name") or f"仓库#{did}",
                    "depot_code": r.get("depot_code") or "",
                    "position": ", ".join(x["location_code"] for x in dep_shelves),
                    "shelves": dep_shelves,
                    "shelf_total_qty": shelf_sum,
                    "unallocated_qty": unalloc,
                    "current_number": qty,
                })

            cur.execute(
                """
                SELECT wo.id AS wo_id, wo.wo_no, wo.vendor_name, wo.bom_name, wo.status,
                       wo.plan_qty, wo.completed_qty,
                       SUM(COALESCE(om.required_qty, 0)) AS required_qty,
                       SUM(COALESCE(om.issued_qty, 0)) AS issued_qty,
                       SUM(COALESCE(om.returned_qty, 0)) AS returned_qty,
                       SUM(CASE WHEN COALESCE(wo.plan_qty, 0) > 0
                                THEN (COALESCE(wo.completed_qty, 0) / wo.plan_qty) * COALESCE(om.required_qty, 0)
                                ELSE 0 END) AS consumed_qty,
                       SUM(GREATEST(0,
                           COALESCE(om.issued_qty, 0)
                           - COALESCE(om.returned_qty, 0)
                           - (CASE WHEN COALESCE(wo.plan_qty, 0) > 0
                                   THEN (COALESCE(wo.completed_qty, 0) / wo.plan_qty) * COALESCE(om.required_qty, 0)
                                   ELSE 0 END)
                       )) AS wip_qty
                FROM erp_outsource_material om
                JOIN erp_outsource_order wo ON wo.id = om.outsource_id
                WHERE wo.tenant_id = %s AND om.material_id = %s
                  AND wo.is_valid = 0 AND om.is_valid = 0
                  AND wo.status IN ('ISSUED', 'PARTIAL_DONE', 'COMPLETED')
                GROUP BY wo.id, wo.wo_no, wo.vendor_name, wo.bom_name, wo.status, wo.plan_qty, wo.completed_qty
                HAVING wip_qty > 0
                ORDER BY wo.id DESC
                """,
                (tenant_id, mid),
            )
            by_outsource = []
            outsource_total = 0.0
            for r in (cur.fetchall() or []):
                wip = round(_to_float(r.get("wip_qty"), 0.0), 4)
                outsource_total = round(outsource_total + wip, 4)
                by_outsource.append({
                    "wo_id": int(r["wo_id"]),
                    "wo_no": r.get("wo_no") or "",
                    "vendor_name": r.get("vendor_name") or "",
                    "bom_name": r.get("bom_name") or "",
                    "status": r.get("status") or "",
                    "plan_qty": round(_to_float(r.get("plan_qty"), 0.0), 4),
                    "completed_qty": round(_to_float(r.get("completed_qty"), 0.0), 4),
                    "required_qty": round(_to_float(r.get("required_qty"), 0.0), 4),
                    "issued_qty": round(_to_float(r.get("issued_qty"), 0.0), 4),
                    "returned_qty": round(_to_float(r.get("returned_qty"), 0.0), 4),
                    "consumed_qty": round(_to_float(r.get("consumed_qty"), 0.0), 4),
                    "wip_qty": wip,
                })

    mat_d = _serialize_row(mat)
    price = round(_to_float(mat_d.get("unit_price"), 0.0), 6)
    real_total = round(in_depot_total + outsource_total, 4)
    mat_d["in_depot_stock"] = in_depot_total
    mat_d["outsource_stock"] = outsource_total
    mat_d["real_total_stock"] = real_total
    if hide_price:
        mat_d.pop("unit_price", None)
    else:
        mat_d["unit_price"] = price
        mat_d["real_stock_value"] = round(real_total * price, 6)
    return {
        "material": mat_d,
        "by_depot": by_depot,
        "by_outsource": by_outsource,
    }


# ==================== 仓库入库单审核上架 / 货架调整 ====================

def putaway_and_audit_voucher(
    tenant_id: int,
    user_id: int,
    username: str,
    header_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    仓库管理员执行入库单「审核上架」或已审核入库单「上架 / 调整货架位」：
    - 若原单据为待审核(status='0') 且 audit=True：按确认的仓库/数量/货架位过账增加库存、写入货架台账并置 status='1'
    - 若原单据已审核(status='1')：仅更新入库明细货架归属与物料主档货架位（不重复加库存）
    """
    hid = int(header_id)
    do_audit = bool(payload.get("audit", True))
    decision = _clean_str(payload.get("decision") or "APPROVE").upper()
    audit_remark = _clean_str(payload.get("audit_remark"))[:500]
    req_tracking_no = _clean_str(payload.get("tracking_no"))[:120] if "tracking_no" in payload else None
    need_iqc = bool(payload.get("need_iqc", False))
    req_depot_id = int(payload.get("depot_id") or 0)
    req_items = payload.get("items") or []

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM jsh_depot_head WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1 FOR UPDATE",
                (hid, tenant_id),
            )
            dh = cur.fetchone()
            if not dh:
                raise ValueError("入库单据不存在")
            if _clean_str(dh.get("type")) != "入库":
                raise ValueError("仅入库单据支持上架操作")

            cur_status = _clean_str(dh.get("status") or "0")
            if cur_status == "1":
                raise ValueError("该入库单已审核上架，不允许重复上架或换架")
            if do_audit and decision == "REJECT":
                if not audit_remark:
                    raise ValueError("审核不通过时请填写驳回原因")
                cur.execute(
                    "UPDATE jsh_depot_head SET status='4', audit_remark=%s WHERE id=%s",
                    (audit_remark, hid),
                )
                conn.commit()
                return {"success": True, "id": hid, "number": _clean_str(dh.get("number")), "audited": False, "rejected": True}

            cur.execute(
                "SELECT * FROM jsh_depot_item WHERE header_id=%s AND IFNULL(delete_flag,'0')!='1' ORDER BY id ASC",
                (hid,),
            )
            db_items = cur.fetchall() or []
            if not db_items:
                raise ValueError("该入库单无明细行")

            can_post = cur_status in ("0", "4") and do_audit
            if not can_post:
                raise ValueError("仅待审核入库单支持审核上架")
            item_override = {int(x.get("item_id") or x.get("id") or 0): x for x in req_items if isinstance(x, dict)}
            shelf_moves = []
            touched_mids = set()
            total_abs = 0.0

            for di in db_items:
                di_id = int(di["id"])
                mid = int(di["material_id"])
                ov = item_override.get(di_id) or {}
                eff_depot = int(ov.get("depot_id") or req_depot_id or di.get("depot_id") or 0)
                if not eff_depot:
                    raise ValueError("请选择入库仓库")
                shelf_pos = _clean_str(ov.get("shelf_position") or ov.get("position")).upper()[:64]
                orig_qty = _to_float(di.get("oper_number"), 0.0)
                eff_qty = round(_to_float(ov.get("oper_number"), orig_qty), 6)
                if eff_qty <= 0:
                    raise ValueError("入库数量必须大于 0")
                u_price = _to_float(di.get("unit_price"), 0.0)
                new_all = round(eff_qty * u_price, 6)
                total_abs = round(total_abs + new_all, 6)

                cur.execute(
                    """
                    UPDATE jsh_depot_item
                    SET depot_id=%s, shelf_location=%s, oper_number=%s, basic_number=%s, all_price=%s, tax_last_money=%s
                    WHERE id=%s
                    """,
                    (eff_depot, shelf_pos, eff_qty, eff_qty, new_all, new_all, di_id),
                )
                _adjust_material_stock(cur, tenant_id, mid, eff_depot, eff_qty)
                if shelf_pos:
                    shelf_moves.append({
                        "material_id": mid,
                        "from_depot_id": 0,
                        "from_location": "",
                        "to_depot_id": eff_depot,
                        "to_location": shelf_pos,
                        "qty": eff_qty,
                    })
                    touched_mids.add(mid)

            if can_post:
                upd_track = req_tracking_no if req_tracking_no is not None else _clean_str(dh.get("tracking_no"))
                cur.execute(
                    """
                    UPDATE jsh_depot_head
                    SET status='1', total_price=%s, discount_last_money=%s, tracking_no=%s, audit_remark=%s
                    WHERE id=%s
                    """,
                    (-total_abs, total_abs, upd_track, audit_remark, hid),
                )
                # 若为采购入库单(CGRK)，自动回推上游采购订单已收数量与执行状态（4部分入库 / 2已入库）
                link_po_no = _clean_str(dh.get("link_number"))
                if _clean_str(dh.get("sub_type")) == "采购" and link_po_no:
                    cur.execute(
                        "SELECT id FROM erp_purchase_order WHERE tenant_id=%s AND po_no=%s AND is_valid=0 LIMIT 1",
                        (tenant_id, link_po_no),
                    )
                    po_row = cur.fetchone()
                    if po_row:
                        po_id = int(po_row["id"])
                        cur.execute(
                            """
                            SELECT di.material_id, COALESCE(SUM(di.oper_number), 0) AS rq
                            FROM jsh_depot_head dh2
                            JOIN jsh_depot_item di ON di.header_id = dh2.id AND IFNULL(di.delete_flag,'0')!='1'
                            WHERE dh2.tenant_id=%s AND dh2.type='入库' AND dh2.sub_type='采购'
                              AND dh2.status='1' AND dh2.link_number=%s AND IFNULL(dh2.delete_flag,'0')!='1'
                            GROUP BY di.material_id
                            """,
                            (tenant_id, link_po_no),
                        )
                        rec_by_mid = {int(r["material_id"]): round(_to_float(r.get("rq"), 0.0), 4) for r in (cur.fetchall() or [])}
                        cur.execute(
                            "SELECT id, material_id, ordered_qty FROM erp_purchase_order_item WHERE po_id=%s AND is_valid=0",
                            (po_id,),
                        )
                        po_items = cur.fetchall() or []
                        all_received = bool(po_items)
                        any_received = False
                        for pi in po_items:
                            rq = rec_by_mid.get(int(pi["material_id"]), 0.0)
                            if rq > 0:
                                any_received = True
                            if rq + 1e-6 < _to_float(pi.get("ordered_qty"), 0.0):
                                all_received = False
                            cur.execute(
                                "UPDATE erp_purchase_order_item SET received_qty=%s, update_user=%s WHERE id=%s",
                                (rq, username[:64], int(pi["id"])),
                            )
                        new_po_st = "COMPLETED_IN" if all_received else ("PARTIAL_IN" if any_received else "SHIPPED")
                        cur.execute(
                            "UPDATE erp_purchase_order SET order_status=%s, update_user=%s WHERE id=%s",
                            (new_po_st, username[:64], po_id),
                        )

            # 写入/守恒迁移货架分布台账
            for mv in shelf_moves:
                if mv["from_location"] and mv["from_depot_id"]:
                    cur.execute(
                        """
                        SELECT id, qty FROM erp_material_location_stock
                        WHERE tenant_id=%s AND material_id=%s AND depot_id=%s AND location_code=%s AND is_valid=0
                        LIMIT 1 FOR UPDATE
                        """,
                        (tenant_id, mv["material_id"], mv["from_depot_id"], mv["from_location"]),
                    )
                    old_loc = cur.fetchone()
                    if old_loc:
                        rem_old = round(_to_float(old_loc.get("qty"), 0.0) - mv["qty"], 4)
                        if rem_old <= 1e-6:
                            cur.execute(
                                "UPDATE erp_material_location_stock SET qty=0, is_valid=1, update_user=%s WHERE id=%s",
                                (username[:64], int(old_loc["id"])),
                            )
                        else:
                            cur.execute(
                                "UPDATE erp_material_location_stock SET qty=%s, update_user=%s WHERE id=%s",
                                (rem_old, username[:64], int(old_loc["id"])),
                            )

                if mv["to_location"] and mv["to_depot_id"]:
                    cur.execute(
                        """
                        SELECT id, qty FROM erp_material_location_stock
                        WHERE tenant_id=%s AND material_id=%s AND depot_id=%s AND location_code=%s AND is_valid=0
                        LIMIT 1 FOR UPDATE
                        """,
                        (tenant_id, mv["material_id"], mv["to_depot_id"], mv["to_location"]),
                    )
                    ex_loc = cur.fetchone()
                    if ex_loc:
                        new_q = round(_to_float(ex_loc.get("qty"), 0.0) + mv["qty"], 4)
                        cur.execute(
                            "UPDATE erp_material_location_stock SET qty=%s, update_user=%s WHERE id=%s",
                            (new_q, username[:64], int(ex_loc["id"])),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO erp_material_location_stock
                              (tenant_id, material_id, depot_id, location_code, qty, create_user, update_user, is_valid)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, 0)
                            """,
                            (tenant_id, mv["material_id"], mv["to_depot_id"], mv["to_location"], mv["qty"], username[:64], username[:64]),
                        )

            # 同步更新 jsh_material.position 为该物料所有在架非零货架集合
            for mid in touched_mids:
                cur.execute(
                    """
                    SELECT location_code
                    FROM erp_material_location_stock
                    WHERE tenant_id=%s AND material_id=%s AND is_valid=0 AND qty > 0
                    GROUP BY location_code
                    ORDER BY SUM(qty) DESC, MIN(id) ASC
                    """,
                    (tenant_id, mid),
                )
                active_codes = [_clean_str(r.get("location_code")) for r in (cur.fetchall() or []) if _clean_str(r.get("location_code"))]
                cur.execute(
                    "UPDATE jsh_material SET position=%s WHERE id=%s AND tenant_id=%s",
                    (",".join(active_codes)[:250], mid, tenant_id),
                )

            conn.commit()
    return {"success": True, "id": hid, "number": _clean_str(dh.get("number")), "audited": bool(can_post)}


def pick_and_audit_out_voucher(
    tenant_id: int,
    user_id: int,
    username: str,
    header_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    仓库管理员执行出库单「拣货选架 + 批量审核出库」（支持其它出库 QTCK、销售出库 XSCK、采购退货 CGTH）：
    - 单事务原子执行：行级锁校验并扣减仓库总库存（jsh_material_current_stock）
    - 同步批量扣减所选货架位库存（erp_material_location_stock），耗尽归零则自动软失效释放货架
    - 自动刷新 jsh_material.position 在架货架集合；若为销售出库同步回写 erp_sale_order.exec_status
    """
    hid = int(header_id)
    decision = _clean_str(payload.get("decision") or "APPROVE").upper()
    audit_remark = _clean_str(payload.get("audit_remark"))[:500]
    req_depot_id = int(payload.get("depot_id") or 0)
    req_items = payload.get("items") or []

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM jsh_depot_head WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1 FOR UPDATE",
                (hid, tenant_id),
            )
            dh = cur.fetchone()
            if not dh:
                raise ValueError("出库单据不存在")
            if _clean_str(dh.get("type")) != "出库":
                raise ValueError("仅出库单据支持拣货出库操作")

            cur_status = _clean_str(dh.get("status") or "0")
            if cur_status == "1":
                raise ValueError("该出库单已审核出库，不允许重复扣减库存")
            if cur_status not in ("0", "4"):
                raise ValueError(f"当前单据状态({cur_status})不允许审核出库")

            if decision == "REJECT":
                if not audit_remark:
                    raise ValueError("驳回出库单时请填写驳回原因")
                cur.execute(
                    "UPDATE jsh_depot_head SET status='4', audit_remark=%s WHERE id=%s",
                    (audit_remark, hid),
                )
                conn.commit()
                return {"success": True, "id": hid, "number": _clean_str(dh.get("number")), "audited": False, "rejected": True}

            cur.execute(
                """
                SELECT di.*, IFNULL(m.name, '') AS material_name
                FROM jsh_depot_item di
                LEFT JOIN jsh_material m ON m.id = di.material_id
                WHERE di.header_id=%s AND IFNULL(di.delete_flag,'0')!='1'
                ORDER BY di.id ASC
                """,
                (hid,),
            )
            db_items = cur.fetchall() or []
            if not db_items:
                raise ValueError("该出库单无明细行")

            item_override = {int(x.get("item_id") or x.get("id") or 0): x for x in req_items if isinstance(x, dict)}
            # 预先批量查出本单涉及物料是否有在架库存（有在架库存的物料必须指定出库货架）
            item_mids = sorted({int(di["material_id"]) for di in db_items if di.get("material_id")})
            mids_with_shelves = set()
            if item_mids:
                ph = ",".join(["%s"] * len(item_mids))
                cur.execute(
                    f"""
                    SELECT DISTINCT material_id
                    FROM erp_material_location_stock
                    WHERE tenant_id=%s AND material_id IN ({ph}) AND is_valid=0 AND qty > 0
                    """,
                    [tenant_id, *item_mids],
                )
                mids_with_shelves = {int(r["material_id"]) for r in (cur.fetchall() or [])}

            plan_rows = []
            for di in db_items:
                di_id = int(di["id"])
                mid = int(di["material_id"])
                mname = _clean_str(di.get("material_name")) or f"物料#{mid}"
                ov = item_override.get(di_id) or {}
                orig_qty = _to_float(di.get("oper_number"), 0.0)
                eff_qty = round(_to_float(ov.get("oper_number"), orig_qty), 6)
                if eff_qty <= 0:
                    raise ValueError(f"「{mname}」出库数量必须大于 0")

                raw_allocs = ov.get("allocations")
                allocs: List[Dict[str, Any]] = []
                if isinstance(raw_allocs, list) and raw_allocs:
                    for al in raw_allocs:
                        if not isinstance(al, dict):
                            continue
                        a_dep = int(al.get("depot_id") or ov.get("depot_id") or req_depot_id or di.get("depot_id") or 0)
                        a_loc = _clean_str(al.get("shelf_position") or al.get("location_code") or al.get("position")).upper()[:64]
                        a_qty = round(_to_float(al.get("qty"), 0.0), 6)
                        if a_qty <= 0:
                            continue
                        if not a_dep or not a_loc:
                            raise ValueError(f"「{mname}」存在未指定仓库或货架的拣货行")
                        allocs.append({"depot_id": a_dep, "shelf_pos": a_loc, "qty": a_qty})
                    if not allocs:
                        raise ValueError(f"请为「{mname}」指定至少 1 个出库货架及扣减数量")
                    alloc_sum = round(sum(a["qty"] for a in allocs), 6)
                    if abs(alloc_sum - eff_qty) > 1e-4:
                        raise ValueError(f"「{mname}」各货架拣货数量合计({alloc_sum:g})与实出数量({eff_qty:g})不一致")
                    eff_depot = allocs[0]["depot_id"]
                    shelf_codes_joined = ",".join(dict.fromkeys(a["shelf_pos"] for a in allocs))[:64]
                else:
                    eff_depot = int(ov.get("depot_id") or req_depot_id or di.get("depot_id") or 0)
                    if not eff_depot:
                        raise ValueError(f"请为「{mname}」选择出库仓库")
                    shelf_pos = _clean_str(ov.get("shelf_position") or ov.get("position")).upper()[:64]
                    if shelf_pos:
                        allocs = [{"depot_id": eff_depot, "shelf_pos": shelf_pos, "qty": eff_qty}]
                        shelf_codes_joined = shelf_pos
                    else:
                        if mid in mids_with_shelves:
                            raise ValueError(f"「{mname}」存在在架库存，请指定至少 1 个出库货架")
                        shelf_codes_joined = ""

                u_price = _to_float(di.get("unit_price"), 0.0)
                plan_rows.append({
                    "di_id": di_id,
                    "material_id": mid,
                    "material_name": mname,
                    "depot_id": eff_depot,
                    "shelf_pos": shelf_codes_joined,
                    "allocs": allocs,
                    "qty": eff_qty,
                    "all_price": round(eff_qty * u_price, 6),
                })

            # 1. 按 (material_id, depot_id) 升序聚合校验并原子扣减仓库总库存（支持跨仓多货架拆分）
            depot_deduct: Dict[Tuple[int, int], Dict[str, Any]] = {}
            for r in plan_rows:
                if r["allocs"]:
                    for al in r["allocs"]:
                        k = (r["material_id"], al["depot_id"])
                        if k not in depot_deduct:
                            depot_deduct[k] = {"qty": 0.0, "name": r["material_name"]}
                        depot_deduct[k]["qty"] = round(depot_deduct[k]["qty"] + al["qty"], 6)
                else:
                    k = (r["material_id"], r["depot_id"])
                    if k not in depot_deduct:
                        depot_deduct[k] = {"qty": 0.0, "name": r["material_name"]}
                    depot_deduct[k]["qty"] = round(depot_deduct[k]["qty"] + r["qty"], 6)

            for (mid, did) in sorted(depot_deduct.keys()):
                info = depot_deduct[(mid, did)]
                try:
                    _adjust_material_stock(cur, tenant_id, mid, did, -info["qty"])
                except ValueError as ve:
                    raise ValueError(f"「{info['name']}」{ve}")

            # 2. 按 (material_id, depot_id, shelf_pos) 升序批量扣减货架库存台账
            shelf_deduct: Dict[Tuple[int, int, str], Dict[str, Any]] = {}
            touched_mids = set()
            for r in plan_rows:
                for al in r["allocs"]:
                    sk = (r["material_id"], al["depot_id"], al["shelf_pos"])
                    if sk not in shelf_deduct:
                        shelf_deduct[sk] = {"qty": 0.0, "name": r["material_name"]}
                    shelf_deduct[sk]["qty"] = round(shelf_deduct[sk]["qty"] + al["qty"], 6)
                    touched_mids.add(r["material_id"])

            for (mid, did, loc_code) in sorted(shelf_deduct.keys()):
                info = shelf_deduct[(mid, did, loc_code)]
                cur.execute(
                    """
                    SELECT id, qty FROM erp_material_location_stock
                    WHERE tenant_id=%s AND material_id=%s AND depot_id=%s AND location_code=%s AND is_valid=0
                    LIMIT 1 FOR UPDATE
                    """,
                    (tenant_id, mid, did, loc_code),
                )
                loc_row = cur.fetchone()
                if loc_row:
                    cur_q = _to_float(loc_row.get("qty"), 0.0)
                    if cur_q + 1e-6 < info["qty"]:
                        raise ValueError(
                            f"「{info['name']}」货架 {loc_code} 当前在架库存 {cur_q:g} 不足以扣减 {info['qty']:g}，请重新选择货架"
                        )
                    rem_q = round(cur_q - info["qty"], 4)
                    if rem_q <= 1e-6:
                        cur.execute(
                            "UPDATE erp_material_location_stock SET qty=0, is_valid=1, update_user=%s WHERE id=%s",
                            (username[:64], int(loc_row["id"])),
                        )
                    else:
                        cur.execute(
                            "UPDATE erp_material_location_stock SET qty=%s, update_user=%s WHERE id=%s",
                            (rem_q, username[:64], int(loc_row["id"])),
                        )

            # 3. 批量回写明细与主表状态
            total_abs = 0.0
            for r in plan_rows:
                total_abs = round(total_abs + r["all_price"], 6)
                cur.execute(
                    """
                    UPDATE jsh_depot_item
                    SET depot_id=%s, shelf_location=%s, oper_number=%s, basic_number=%s, all_price=%s, tax_last_money=%s
                    WHERE id=%s
                    """,
                    (r["depot_id"], r["shelf_pos"], r["qty"], r["qty"], r["all_price"], r["all_price"], r["di_id"]),
                )

            cur.execute(
                """
                UPDATE jsh_depot_head
                SET status='1', total_price=%s, discount_last_money=%s, audit_remark=%s
                WHERE id=%s
                """,
                (total_abs, total_abs, audit_remark, hid),
            )

            # 4. 刷新受影响物料的 jsh_material.position 在架货架集合
            for mid in sorted(touched_mids):
                cur.execute(
                    """
                    SELECT location_code
                    FROM erp_material_location_stock
                    WHERE tenant_id=%s AND material_id=%s AND is_valid=0 AND qty > 0
                    GROUP BY location_code
                    ORDER BY SUM(qty) DESC, MIN(id) ASC
                    """,
                    (tenant_id, mid),
                )
                active_codes = [_clean_str(r.get("location_code")) for r in (cur.fetchall() or []) if _clean_str(r.get("location_code"))]
                cur.execute(
                    "UPDATE jsh_material SET position=%s WHERE id=%s AND tenant_id=%s",
                    (",".join(active_codes)[:250], mid, tenant_id),
                )

            # 5. 若为销售出库单，同步更新关联销售订单执行状态
            link_no = _clean_str(dh.get("link_number"))
            if _clean_str(dh.get("sub_type")) == "销售" and link_no:
                cur.execute(
                    "SELECT id FROM erp_sale_order WHERE tenant_id=%s AND so_no=%s AND is_valid=0 LIMIT 1",
                    (tenant_id, link_no),
                )
                so_row = cur.fetchone()
                if so_row:
                    so_id = int(so_row["id"])
                    cur.execute(
                        "SELECT COALESCE(SUM(ordered_qty), 0) AS oq FROM erp_sale_order_item WHERE so_id=%s AND is_valid=0",
                        (so_id,),
                    )
                    ord_qty = _to_float((cur.fetchone() or {}).get("oq"), 0.0)
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(di.oper_number), 0) AS sq
                        FROM jsh_depot_head dh2
                        JOIN jsh_depot_item di ON di.header_id = dh2.id AND IFNULL(di.delete_flag,'0')!='1'
                        WHERE dh2.tenant_id=%s AND dh2.link_number=%s AND dh2.type='出库' AND dh2.sub_type='销售'
                          AND dh2.status='1' AND IFNULL(dh2.delete_flag,'0')!='1'
                        """,
                        (tenant_id, link_no),
                    )
                    shipped_qty = _to_float((cur.fetchone() or {}).get("sq"), 0.0)
                    new_exec = 2 if (ord_qty > 0 and shipped_qty + 1e-6 >= ord_qty) else (1 if shipped_qty > 0 else 0)
                    cur.execute(
                        "UPDATE erp_sale_order SET exec_status=%s, update_user=%s WHERE id=%s",
                        (new_exec, username[:64], so_id),
                    )

            conn.commit()
    return {
        "success": True,
        "id": hid,
        "number": _clean_str(dh.get("number")),
        "audited": True,
        "item_count": len(plan_rows),
    }


# ==================== 仓库未知快递/包裹直接上架暂存 ====================

def list_unknown_parcels(
    tenant_id: int,
    q: str = "",
    status: str = "",
    depot_id: Optional[int] = None,
    is_valid: str = "0",
) -> List[Dict[str, Any]]:
    iv = _clean_str(is_valid).lower()
    clauses = ["tenant_id = %s"]
    params: List[Any] = [tenant_id]
    if iv == "1":
        clauses.append("is_valid = 1")
    elif iv != "all":
        clauses.append("is_valid = 0")
    st = _clean_str(status).upper()
    if st in ("ON_SHELF", "CLAIMED", "RETURNED"):
        clauses.append("status = %s")
        params.append(st)
    if depot_id:
        clauses.append("depot_id = %s")
        params.append(int(depot_id))
    kw = _clean_str(q)
    if kw:
        like = f"%{kw}%"
        clauses.append(
            "(parcel_no LIKE %s OR tracking_no LIKE %s OR express_company LIKE %s "
            "OR package_desc LIKE %s OR location_code LIKE %s OR claimed_material_name LIKE %s OR remark LIKE %s)"
        )
        params.extend([like] * 7)

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT * FROM erp_unknown_parcel WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT 200",
                params,
            )
            return [_serialize_row(r) for r in (cur.fetchall() or [])]


def count_unclaimed_unknown_parcels(tenant_id: int) -> int:
    """统计当前租户尚未认领（ON_SHELF 且有效）的未知包裹数量。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM erp_unknown_parcel
                WHERE tenant_id = %s AND is_valid = 0 AND status = 'ON_SHELF'
                """,
                (tenant_id,),
            )
            return int((cur.fetchone() or {}).get("cnt") or 0)


def _auto_match_parcel_to_po_in_tx(cur, tenant_id: int, parcel_id: int, tracking_no: str, username: str = "system") -> Optional[str]:
    """按快递单号精准匹配采购订单：若一致则自动将未知包裹关联至该采购订单并回填认领单号与商品摘要。"""
    tno = _clean_str(tracking_no)
    if not tno:
        return None
    cur.execute(
        """
        SELECT po.id, po.po_no,
               (SELECT GROUP_CONCAT(IFNULL(m.name, '') SEPARATOR '、')
                FROM erp_purchase_order_item poi
                LEFT JOIN jsh_material m ON m.id = poi.material_id
                WHERE poi.po_id = po.id AND poi.is_valid = 0) AS mat_names
        FROM erp_purchase_order po
        WHERE po.tenant_id = %s AND po.is_valid = 0 AND TRIM(IFNULL(po.tracking_no, '')) = %s
        ORDER BY po.id DESC LIMIT 1
        """,
        (tenant_id, tno),
    )
    po = cur.fetchone()
    if not po:
        return None
    po_no = _clean_str(po.get("po_no"))[:64]
    mat_names = _clean_str(po.get("mat_names"))[:200]
    cur.execute(
        """
        UPDATE erp_unknown_parcel
        SET status = 'CLAIMED',
            claimed_bill_no = %s,
            claimed_material_name = CASE WHEN IFNULL(claimed_material_name, '') = '' THEN %s ELSE claimed_material_name END,
            update_user = %s
        WHERE id = %s AND tenant_id = %s AND is_valid = 0
        """,
        (po_no, mat_names, _clean_str(username)[:64], int(parcel_id), tenant_id),
    )
    return po_no


def create_unknown_parcel(tenant_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    depot_id = int(payload.get("depot_id") or 0)
    location_code = _clean_str(payload.get("location_code")).upper()[:64]
    package_desc = _clean_str(payload.get("package_desc"))[:20000]
    tracking_no = _clean_str(payload.get("tracking_no"))[:120]
    express_company = _clean_str(payload.get("express_company"))[:64]
    package_qty = round(max(1.0, _to_float(payload.get("package_qty"), 1.0)), 4)
    remark = _clean_str(payload.get("remark"))[:500]

    if not depot_id:
        raise ValueError("请选择存放仓库")
    if not location_code:
        raise ValueError("请选择上架货架位")
    if not package_desc and not tracking_no:
        raise ValueError("请至少填写快递单号或包裹外观/特征描述")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name FROM jsh_depot WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                (depot_id, tenant_id),
            )
            dep = cur.fetchone()
            if not dep:
                raise ValueError("所选仓库不存在")
            depot_name = _clean_str(dep.get("name"))[:120]
            parcel_no = _next_seq_no(cur, "BG", "erp_unknown_parcel", "parcel_no")
            cur.execute(
                """
                INSERT INTO erp_unknown_parcel (
                  tenant_id, parcel_no, tracking_no, express_company, package_desc, package_qty,
                  depot_id, depot_name, location_code, status, remark,
                  create_user, update_user, is_valid
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'ON_SHELF',%s,%s,%s,0)
                """,
                (
                    tenant_id, parcel_no, tracking_no, express_company,
                    package_desc or f"未知包裹({tracking_no})", package_qty,
                    depot_id, depot_name, location_code, remark,
                    username[:64], username[:64],
                ),
            )
            pid = int(cur.lastrowid)
            if tracking_no:
                _auto_match_parcel_to_po_in_tx(cur, tenant_id, pid, tracking_no, username)
            cur.execute("SELECT * FROM erp_unknown_parcel WHERE id=%s", (pid,))
            row = cur.fetchone()
            conn.commit()
    return _serialize_row(row)


def update_unknown_parcel(tenant_id: int, username: str, parcel_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    pid = int(parcel_id)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_unknown_parcel WHERE id=%s AND tenant_id=%s AND is_valid=0 LIMIT 1",
                (pid, tenant_id),
            )
            ex = cur.fetchone()
            if not ex:
                raise ValueError("未知包裹记录不存在")
            depot_id = int(payload.get("depot_id") or ex.get("depot_id") or 0)
            depot_name = _clean_str(ex.get("depot_name"))
            if depot_id and depot_id != int(ex.get("depot_id") or 0):
                cur.execute("SELECT name FROM jsh_depot WHERE id=%s AND tenant_id=%s LIMIT 1", (depot_id, tenant_id))
                dr = cur.fetchone()
                if dr:
                    depot_name = _clean_str(dr.get("name"))[:120]
            location_code = _clean_str(payload.get("location_code") if "location_code" in payload else ex.get("location_code")).upper()[:64]
            tracking_no = _clean_str(payload.get("tracking_no") if "tracking_no" in payload else ex.get("tracking_no"))[:120]
            express_company = _clean_str(payload.get("express_company") if "express_company" in payload else ex.get("express_company"))[:64]
            package_desc = _clean_str(payload.get("package_desc") if "package_desc" in payload else ex.get("package_desc"))[:20000]
            package_qty = round(max(1.0, _to_float(payload.get("package_qty") if "package_qty" in payload else ex.get("package_qty"), 1.0)), 4)
            status = _clean_str(payload.get("status") if "status" in payload else ex.get("status")).upper()
            if status not in ("ON_SHELF", "CLAIMED", "RETURNED"):
                status = "ON_SHELF"
            claimed_name = _clean_str(payload.get("claimed_material_name") if "claimed_material_name" in payload else ex.get("claimed_material_name"))[:200]
            claimed_bill = _clean_str(payload.get("claimed_bill_no") if "claimed_bill_no" in payload else ex.get("claimed_bill_no"))[:64]
            remark = _clean_str(payload.get("remark") if "remark" in payload else ex.get("remark"))[:500]
            cur.execute(
                """
                UPDATE erp_unknown_parcel
                SET tracking_no=%s, express_company=%s, package_desc=%s, package_qty=%s,
                    depot_id=%s, depot_name=%s, location_code=%s, status=%s,
                    claimed_material_name=%s, claimed_bill_no=%s, remark=%s, update_user=%s
                WHERE id=%s AND tenant_id=%s
                """,
                (
                    tracking_no, express_company, package_desc, package_qty,
                    depot_id, depot_name, location_code, status,
                    claimed_name, claimed_bill, remark, username[:64],
                    pid, tenant_id,
                ),
            )
            if tracking_no and not claimed_bill:
                _auto_match_parcel_to_po_in_tx(cur, tenant_id, pid, tracking_no, username)
            cur.execute("SELECT * FROM erp_unknown_parcel WHERE id=%s", (pid,))
            row = cur.fetchone()
            conn.commit()
    return _serialize_row(row)


def invalidate_unknown_parcel(tenant_id: int, username: str, parcel_id: int) -> Dict[str, Any]:
    pid = int(parcel_id)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE erp_unknown_parcel SET is_valid=1, update_user=%s WHERE id=%s AND tenant_id=%s",
                (username[:64], pid, tenant_id),
            )
            conn.commit()
    return {"success": True, "id": pid, "is_valid": 1}


# ==================== 销售出库单事务审核（行锁实时库存校验 + 防并发超卖） ====================

def audit_sale_out_voucher_safe(
    tenant_id: int,
    user_id: int,
    username: str,
    header_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    销售出库单(XSCK)高并发安全审核：
    1. SELECT ... FOR UPDATE 锁定 jsh_depot_head 防止同一单据并发重复审核扣库
    2. 驳回(status='4')直接更新状态并记录驳回原因
    3. 通过(status='1')按 (material_id, depot_id) 升序加行锁（避免死锁）实时校验并原子扣减库存
    4. 同步回写关联销售订单(erp_sale_order)的执行状态(部分出库/已出库)
    """
    hid = int(header_id)
    target_status = _clean_str(payload.get("status") or "1")
    audit_remark = _clean_str(payload.get("auditRemark") or payload.get("audit_remark"))[:500]
    req_items = payload.get("itemQuantities") or payload.get("items") or []

    if target_status not in ("1", "4"):
        raise ValueError("审核状态无效，仅支持通过(1)或驳回(4)")
    if target_status == "4" and not audit_remark:
        raise ValueError("审核不通过时请填写驳回原因")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM jsh_depot_head WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1 FOR UPDATE",
                (hid, tenant_id),
            )
            dh = cur.fetchone()
            if not dh:
                raise ValueError("销售出库单不存在")
            if _clean_str(dh.get("type")) != "出库" or _clean_str(dh.get("sub_type")) != "销售":
                raise ValueError("仅支持销售出库单审核")
            cur_st = _clean_str(dh.get("status") or "0")
            if cur_st == "1":
                raise ValueError(f"销售出库单 {dh.get('number')} 已审核出库，禁止重复扣减库存")
            if cur_st not in ("0", "4"):
                raise ValueError(f"当前单据状态({cur_st})不允许审核")

            if target_status == "4":
                cur.execute(
                    "UPDATE jsh_depot_head SET status='4', audit_remark=%s WHERE id=%s",
                    (audit_remark, hid),
                )
                conn.commit()
                return {"success": True, "id": hid, "number": _clean_str(dh.get("number")), "status": "4"}

            cur.execute(
                """
                SELECT di.*, IFNULL(m.name, '') AS material_name
                FROM jsh_depot_item di
                LEFT JOIN jsh_material m ON m.id = di.material_id
                WHERE di.header_id=%s AND IFNULL(di.delete_flag,'0')!='1'
                ORDER BY di.id ASC
                """,
                (hid,),
            )
            db_items = cur.fetchall() or []
            if not db_items:
                raise ValueError("该销售出库单无商品明细")

            ov_map = {int(x.get("id") or x.get("item_id") or 0): x for x in req_items if isinstance(x, dict)}
            plan_rows = []
            for di in db_items:
                di_id = int(di["id"])
                mid = int(di["material_id"])
                ov = ov_map.get(di_id) or {}
                eff_depot = int(ov.get("depotId") or ov.get("depot_id") or di.get("depot_id") or 0)
                eff_qty = round(_to_float(ov.get("operNumber") if "operNumber" in ov else ov.get("oper_number"), _to_float(di.get("oper_number"), 0.0)), 6)
                if eff_qty < 0:
                    raise ValueError(f"「{di.get('material_name')}」出库数量不能为负数")
                if eff_qty > 0 and not eff_depot:
                    raise ValueError(f"请为「{di.get('material_name')}」指定出库仓库")
                u_price = _to_float(di.get("unit_price"), 0.0)
                plan_rows.append({
                    "di_id": di_id,
                    "material_id": mid,
                    "material_name": _clean_str(di.get("material_name")) or f"商品#{mid}",
                    "depot_id": eff_depot,
                    "qty": eff_qty,
                    "unit_price": u_price,
                    "all_price": round(eff_qty * u_price, 6),
                })

            if not any(r["qty"] > 0 for r in plan_rows):
                raise ValueError("至少需要一项出库数量大于 0")

            # 按 (material_id, depot_id) 升序聚合扣减，防止并发多单互相死锁
            deduct_agg: Dict[Tuple[int, int], Dict[str, Any]] = {}
            for r in plan_rows:
                if r["qty"] <= 0:
                    continue
                k = (r["material_id"], r["depot_id"])
                if k not in deduct_agg:
                    deduct_agg[k] = {"qty": 0.0, "name": r["material_name"]}
                deduct_agg[k]["qty"] = round(deduct_agg[k]["qty"] + r["qty"], 6)

            for (mid, did) in sorted(deduct_agg.keys()):
                info = deduct_agg[(mid, did)]
                try:
                    _adjust_material_stock(cur, tenant_id, mid, did, -info["qty"])
                except ValueError as ve:
                    raise ValueError(f"「{info['name']}」{ve}")

            total_abs = 0.0
            for r in plan_rows:
                total_abs = round(total_abs + r["all_price"], 6)
                cur.execute(
                    """
                    UPDATE jsh_depot_item
                    SET depot_id=%s, oper_number=%s, basic_number=%s, all_price=%s, tax_last_money=%s
                    WHERE id=%s
                    """,
                    (r["depot_id"], r["qty"], r["qty"], r["all_price"], r["all_price"], r["di_id"]),
                )

            cur.execute(
                """
                UPDATE jsh_depot_head
                SET status='1', total_price=%s, discount_last_money=%s, audit_remark=%s
                WHERE id=%s
                """,
                (total_abs, total_abs, audit_remark, hid),
            )

            # 同步更新关联销售订单(erp_sale_order)的执行状态
            link_no = _clean_str(dh.get("link_number"))
            if link_no:
                cur.execute(
                    "SELECT id FROM erp_sale_order WHERE tenant_id=%s AND so_no=%s AND is_valid=0 LIMIT 1",
                    (tenant_id, link_no),
                )
                so_row = cur.fetchone()
                if so_row:
                    so_id = int(so_row["id"])
                    cur.execute(
                        "SELECT COALESCE(SUM(ordered_qty), 0) AS oq FROM erp_sale_order_item WHERE so_id=%s AND is_valid=0",
                        (so_id,),
                    )
                    ord_qty = _to_float((cur.fetchone() or {}).get("oq"), 0.0)
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(di.oper_number), 0) AS sq
                        FROM jsh_depot_head dh2
                        JOIN jsh_depot_item di ON di.header_id = dh2.id AND IFNULL(di.delete_flag,'0')!='1'
                        WHERE dh2.tenant_id=%s AND dh2.link_number=%s AND dh2.type='出库' AND dh2.sub_type='销售'
                          AND dh2.status='1' AND IFNULL(dh2.delete_flag,'0')!='1'
                        """,
                        (tenant_id, link_no),
                    )
                    shipped_qty = _to_float((cur.fetchone() or {}).get("sq"), 0.0)
                    new_exec = 2 if (ord_qty > 0 and shipped_qty + 1e-6 >= ord_qty) else (1 if shipped_qty > 0 else 0)
                    cur.execute(
                        "UPDATE erp_sale_order SET exec_status=%s, update_user=%s WHERE id=%s",
                        (new_exec, username[:64], so_id),
                    )

            conn.commit()
    return {"success": True, "id": hid, "number": _clean_str(dh.get("number")), "status": "1"}


# ==================== 合作伙伴（供应商/工厂/分销商/代理商/代工厂）领域服务 ====================

def list_partners(
    tenant_id: int,
    partner_role: str = "",
    q: str = "",
    contacts: str = "",
    telephone: str = "",
    phonenum: str = "",
    is_valid: str = "0",
    page: int = 1,
    page_size: int = 20,
    only_enabled: bool = False,
) -> Dict[str, Any]:
    """查询合作伙伴列表（支持按合作类型 partner_role 筛选）。"""
    pg = max(1, int(page or 1))
    sz = max(1, min(200, int(page_size or 20)))
    offset = (pg - 1) * sz
    iv = _clean_str(is_valid).lower()
    clauses = ["tenant_id = %s", "type = '供应商'"]
    params: List[Any] = [tenant_id]
    if iv == "1":
        clauses.append("(IFNULL(delete_flag,'0') = '1' OR IFNULL(is_valid, 0) = 1)")
    elif iv != "all":
        clauses.append("IFNULL(delete_flag,'0') != '1' AND IFNULL(is_valid, 0) = 0")
    if only_enabled:
        clauses.append("IFNULL(enabled, 1) = 1")
    role = _clean_str(partner_role)
    if role:
        clauses.append("IFNULL(NULLIF(TRIM(partner_role), ''), '供应商') = %s")
        params.append(role)
    kw = _clean_str(q)
    if kw:
        like = f"%{kw}%"
        clauses.append("(supplier LIKE %s OR IFNULL(contacts,'') LIKE %s OR IFNULL(telephone,'') LIKE %s OR IFNULL(partner_role,'') LIKE %s)")
        params.extend([like, like, like, like])
    if _clean_str(contacts):
        clauses.append("IFNULL(contacts,'') LIKE %s")
        params.append(f"%{_clean_str(contacts)}%")
    if _clean_str(telephone):
        clauses.append("IFNULL(telephone,'') LIKE %s")
        params.append(f"%{_clean_str(telephone)}%")
    if _clean_str(phonenum):
        clauses.append("IFNULL(phone_num,'') LIKE %s")
        params.append(f"%{_clean_str(phonenum)}%")

    where_sql = " AND ".join(clauses)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM jsh_supplier WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(
                f"""
                SELECT * FROM jsh_supplier
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT %s OFFSET %s
                """,
                [*params, sz, offset],
            )
            items = []
            for r in (cur.fetchall() or []):
                d = _serialize_row(r)
                is_inv = str(d.get("delete_flag") or "0") == "1" or int(d.get("is_valid") or 0) == 1
                en = d.get("enabled")
                enabled_bool = bool(en in (True, 1, b"\x01", "1"))
                p_role = _clean_str(d.get("partner_role")) or "供应商"
                items.append({
                    "id": int(d["id"]),
                    "supplier": _clean_str(d.get("supplier")),
                    "name": _clean_str(d.get("supplier")),
                    "type": "供应商",
                    "partnerRole": p_role,
                    "partner_role": p_role,
                    "contacts": _clean_str(d.get("contacts")),
                    "telephone": _clean_str(d.get("telephone")),
                    "phoneNum": _clean_str(d.get("phone_num")),
                    "email": _clean_str(d.get("email")),
                    "allNeedPay": round(_to_float(d.get("all_need_pay"), 0.0), 6),
                    "taxNum": _clean_str(d.get("tax_num")),
                    "bankName": _clean_str(d.get("bank_name")),
                    "accountNumber": _clean_str(d.get("account_number")),
                    "address": _clean_str(d.get("address")),
                    "description": _clean_str(d.get("description")),
                    "enabled": enabled_bool,
                    "create_time": d.get("create_time") or "",
                    "update_time": d.get("update_time") or "",
                    "create_user": _clean_str(d.get("create_user")),
                    "update_user": _clean_str(d.get("update_user")),
                    "deleteFlag": "1" if is_inv else "0",
                    "isValid": 1 if is_inv else 0,
                    "is_valid": 1 if is_inv else 0,
                })
    return {"items": items, "rows": items, "total": total, "page": pg, "page_size": sz}


def save_partner(
    tenant_id: int,
    username: str,
    payload: Dict[str, Any],
    partner_id: Optional[int] = None,
) -> Dict[str, Any]:
    name = _clean_str(payload.get("supplier") or payload.get("name"))[:120]
    partner_role = _clean_str(payload.get("partnerRole") or payload.get("partner_role"))[:64]
    if not name:
        raise ValueError("请输入合作伙伴名称")
    if not partner_role:
        raise ValueError("请选择合作伙伴类型")

    contacts = _clean_str(payload.get("contacts"))[:100]
    telephone = _clean_str(payload.get("telephone"))[:30]
    phone_num = _clean_str(payload.get("phoneNum") or payload.get("phone_num"))[:30]
    email = _clean_str(payload.get("email"))[:50]
    tax_num = _clean_str(payload.get("taxNum") or payload.get("tax_num"))[:50]
    bank_name = _clean_str(payload.get("bankName") or payload.get("bank_name"))[:50]
    account_number = _clean_str(payload.get("accountNumber") or payload.get("account_number"))[:50]
    address = _clean_str(payload.get("address"))[:150]
    desc = _clean_str(payload.get("description"))[:500]

    with _erp_db() as conn:
        with conn.cursor() as cur:
            if partner_id:
                pid = int(partner_id)
                cur.execute(
                    "SELECT id FROM jsh_supplier WHERE id=%s AND tenant_id=%s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                    (pid, tenant_id),
                )
                if not cur.fetchone():
                    raise ValueError("合作伙伴不存在")
                cur.execute(
                    """
                    UPDATE jsh_supplier
                    SET supplier=%s, partner_role=%s, contacts=%s, telephone=%s, phone_num=%s,
                        email=%s, tax_num=%s, bank_name=%s, account_number=%s,
                        address=%s, description=%s, update_user=%s
                    WHERE id=%s AND tenant_id=%s
                    """,
                    (
                        name, partner_role, contacts, telephone, phone_num,
                        email, tax_num, bank_name, account_number,
                        address, desc, username[:64], pid, tenant_id,
                    ),
                )
            else:
                cur.execute(
                    """
                    SELECT id FROM jsh_supplier
                    WHERE tenant_id=%s AND type='供应商' AND supplier=%s AND IFNULL(delete_flag,'0')!='1'
                    LIMIT 1
                    """,
                    (tenant_id, name),
                )
                if cur.fetchone():
                    raise ValueError(f"合作伙伴「{name}」已存在")
                cur.execute(
                    """
                    INSERT INTO jsh_supplier (
                      supplier, type, partner_role, contacts, telephone, phone_num,
                      email, all_need_pay, tax_num, bank_name, account_number,
                      address, description,
                      enabled, tenant_id, delete_flag, is_valid, create_user, update_user
                    ) VALUES (
                      %s, '供应商', %s, %s, %s, %s,
                      %s, 0, %s, %s, %s,
                      %s, %s,
                      b'1', %s, '0', 0, %s, %s
                    )
                    """,
                    (
                        name, partner_role, contacts, telephone, phone_num,
                        email, tax_num, bank_name, account_number,
                        address, desc,
                        tenant_id, username[:64], username[:64],
                    ),
                )
                pid = int(cur.lastrowid)
            conn.commit()
    return {"success": True, "id": pid, "supplier": name, "partner_role": partner_role}


def batch_set_partner_enabled(tenant_id: int, username: str, ids: List[int], enabled: bool) -> Dict[str, Any]:
    clean_ids = [int(x) for x in (ids or []) if str(x).isdigit()]
    if not clean_ids:
        raise ValueError("请先选择合作伙伴")
    ph = ",".join(["%s"] * len(clean_ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE jsh_supplier SET enabled=%s, update_user=%s WHERE tenant_id=%s AND id IN ({ph})",
                [1 if enabled else 0, username[:64], tenant_id, *clean_ids],
            )
            conn.commit()
    return {"success": True, "updated": len(clean_ids)}


def invalidate_partners(tenant_id: int, username: str, ids: List[int]) -> Dict[str, Any]:
    clean_ids = [int(x) for x in (ids or []) if str(x).isdigit()]
    if not clean_ids:
        raise ValueError("请先选择合作伙伴")
    ph = ",".join(["%s"] * len(clean_ids))
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE jsh_supplier SET delete_flag='1', is_valid=1, enabled=0, update_user=%s WHERE tenant_id=%s AND id IN ({ph})",
                [username[:64], tenant_id, *clean_ids],
            )
            conn.commit()
    return {"success": True, "invalidated": len(clean_ids)}
