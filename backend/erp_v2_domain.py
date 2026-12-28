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
    """原子增减 jsh_material_current_stock 并返回变动后库存（禁止负库存）。"""
    cur.execute(
        """
        SELECT id, current_number FROM jsh_material_current_stock
        WHERE tenant_id = %s AND material_id = %s AND depot_id = %s AND IFNULL(delete_flag, '0') != '1'
        LIMIT 1
        """,
        (tenant_id, material_id, depot_id),
    )
    row = cur.fetchone()
    cur_num = _to_float(row.get("current_number"), 0.0) if row else 0.0
    after_num = round(cur_num + delta_qty, 6)
    if delta_qty < 0 and after_num < -1e-6:
        raise ValueError(f"物料ID={material_id} 在仓库ID={depot_id} 库存不足：当前 {cur_num}，需要扣减 {abs(delta_qty)}")
    if row and row.get("id"):
        cur.execute(
            "UPDATE jsh_material_current_stock SET current_number = %s WHERE id = %s",
            (after_num, int(row["id"])),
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
                      `audit_status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '审核状态：0未审核 1已审核 4审核不通过',
                      `audit_remark` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '审核意见/不通过原因',
                      `exec_status` TINYINT(2) NOT NULL DEFAULT 0 COMMENT '执行状态：0待采购 1采购中 2已入库 3已发货 4部分入库',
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

                # 5.1.5 方案B扩展列：为 V2 请购/采购/销售订单表幂等补齐制单人、附件、账户与优惠/税率列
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
                        cur.execute(
                            """
                            INSERT IGNORE INTO erp_depot_location (tenant_id, depot_id, location_code, zone, usage_type, enabled, remark, create_user, update_user, is_valid)
                            VALUES (%s, %s, %s, '默认库区', 'NORMAL', 1, '历史物料货架自动迁移', 'system', 'system', 0)
                            """,
                            (int(mloc["tenant_id"] or 63), int(mloc["depot_id"]), str(mloc["pos"])[:64]),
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
                    ("erp_purchase_order", "creator_id", "BIGINT(20) DEFAULT NULL COMMENT '制单人ID'"),
                    ("erp_purchase_order", "file_name", "VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '附件文件路径'"),
                    ("erp_purchase_order", "account_id", "BIGINT(20) DEFAULT NULL COMMENT '结算账户ID'"),
                    ("erp_sale_order", "creator_id", "BIGINT(20) DEFAULT NULL COMMENT '制单人ID'"),
                    ("erp_sale_order", "account_id", "BIGINT(20) DEFAULT NULL COMMENT '结算账户ID'"),
                    ("jsh_material_extend", "sku_img", "VARCHAR(500) NOT NULL DEFAULT '' COMMENT 'SKU规格图片路径'"),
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
          audit_status, audit_remark, exec_status,
          remark, legacy_depot_head_id, create_time, create_user, is_valid
        )
        SELECT
          IFNULL(dh.tenant_id, 63), dh.number, IFNULL(dh.link_apply, ''), dh.organ_id, ABS(IFNULL(dh.total_price, 0)),
          IFNULL(dh.purchase_channel, ''), IFNULL(dh.purchase_platform, ''), IFNULL(dh.external_order_no, ''),
          IFNULL(dh.delivery_method, ''), IFNULL(dh.express_company, ''), IFNULL(dh.tracking_no, ''),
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

def list_pending_receive_purchase_orders(tenant_id: int, q: str = "") -> List[Dict[str, Any]]:
    """查询待收货（已审核且尚未全部入库）的采购订单列表，供「采购入库 -> 按采购订单收货」选择。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            _backfill_legacy_orders_in_tx(cur)
            clauses = [
                "po.tenant_id = %s",
                "po.is_valid = 0",
                "po.audit_status = 1",
                "IFNULL(po.exec_status, 0) != 2",
            ]
            params: List[Any] = [tenant_id]
            kw = _clean_str(q)
            if kw:
                like = f"%{kw}%"
                clauses.append(
                    "(po.po_no LIKE %s OR po.apply_no LIKE %s OR po.tracking_no LIKE %s OR po.external_order_no LIKE %s OR IFNULL(s.supplier,'') LIKE %s)"
                )
                params.extend([like, like, like, like, like])
            cur.execute(
                f"""
                SELECT po.id, po.po_no, po.apply_no, po.supplier_id,
                       IFNULL(s.supplier, '') AS supplier_name,
                       po.total_amount, po.exec_status, po.purchase_channel, po.purchase_platform,
                       po.delivery_method, po.express_company, po.tracking_no, po.create_time,
                       COALESCE(SUM(poi.ordered_qty), 0) AS ordered_total_qty,
                       COALESCE(SUM(poi.received_qty), 0) AS received_total_qty,
                       GROUP_CONCAT(DISTINCT m.name SEPARATOR '、') AS material_summary
                FROM erp_purchase_order po
                LEFT JOIN jsh_supplier s ON s.id = po.supplier_id
                LEFT JOIN erp_purchase_order_item poi ON poi.po_id = po.id AND poi.is_valid = 0
                LEFT JOIN jsh_material m ON m.id = poi.material_id
                WHERE {' AND '.join(clauses)}
                GROUP BY po.id
                HAVING COALESCE(SUM(poi.ordered_qty), 0) > COALESCE(SUM(poi.received_qty), 0) + 1e-6
                ORDER BY po.id DESC
                LIMIT 200
                """,
                params,
            )
            rows = []
            for r in cur.fetchall() or []:
                d = _serialize_row(r)
                d["pending_total_qty"] = max(0.0, round(_to_float(d.get("ordered_total_qty")) - _to_float(d.get("received_total_qty")), 4))
                rows.append(d)
            conn.commit()
            return rows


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
                "SELECT * FROM erp_purchase_order WHERE tenant_id = %s AND po_no = %s AND is_valid = 0 LIMIT 1",
                (tenant_id, po_no_clean),
            )
            po = cur.fetchone()
            if not po:
                raise ValueError(f"采购订单 {po_no_clean} 不存在")
            if int(po.get("audit_status") or 0) != 1:
                raise ValueError("仅已审核通过的采购订单支持发起分批收货")

            target_depot_id = int(depot_id) if depot_id else _get_default_depot_id(cur, tenant_id, "RAW")
            if not target_depot_id:
                raise ValueError("请先选择入库仓库")

            po_id = int(po["id"])
            cur.execute(
                "SELECT * FROM erp_purchase_order_item WHERE po_id = %s AND is_valid = 0",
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

                next_exec = 2 if (any_received and all_done) else (4 if any_received else int(po.get("exec_status") or 0))
                cur.execute(
                    "UPDATE erp_purchase_order SET exec_status = %s, update_user = %s WHERE id = %s",
                    (next_exec, username[:64], po_id),
                )
                if po.get("legacy_depot_head_id"):
                    cur.execute(
                        "UPDATE jsh_depot_head SET exec_status = %s WHERE id = %s",
                        (next_exec, int(po["legacy_depot_head_id"])),
                    )
            conn.commit()

    summary = get_purchase_order_receiving_summary(tenant_id, po_no_clean)
    summary["created_in_bill_no"] = in_bill_no
    summary["created_in_header_id"] = in_header_id
    return summary


# ==============================================================================
# 二、质检单（IQC 来料检验 / FQC 成品检验）领域服务
# ==============================================================================

def list_quality_inspections(
    tenant_id: int,
    qc_type: str = "",
    status: Optional[int] = None,
    q: str = "",
) -> List[Dict[str, Any]]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            clauses = ["tenant_id = %s", "is_valid = 0"]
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
                cur.execute("SELECT supplier FROM jsh_supplier WHERE id = %s LIMIT 1", (int(sup_id),))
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
    if disposition not in ("ACCEPT", "CONCESSION", "REJECT", "REWORK"):
        raise ValueError("处置结论无效")
    if disposition == "REJECT" and qualified_qty > 0:
        raise ValueError("整单拒收(REJECT)时合格数量必须为 0；若需接收合格品并退回不良品，请选择合格接收(ACCEPT)")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM erp_quality_inspection WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (qc_id, tenant_id),
            )
            qc = cur.fetchone()
            if not qc:
                raise ValueError("质检单不存在")
            if int(qc.get("status") or 0) == 2:
                raise ValueError("该质检单已完成处置入库，不可重复提交")

            inspect_qty = _to_float(qc.get("inspect_qty"), 0.0)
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
                        prefix = "CGRK" if qc.get("qc_type") == "IQC" else "QTRK"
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
                            auto_approve=True,
                        )
                        next_status = 2

                if unqualified_qty > 0 and qc.get("qc_type") == "IQC" and disposition in ("REJECT", "ACCEPT") and not result_ret_no:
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

def list_outsource_orders(tenant_id: int, status: str = "", q: str = "") -> List[Dict[str, Any]]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            clauses = ["tenant_id = %s", "is_valid = 0"]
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
    order_dict = _serialize_row(wo)
    return {**order_dict, "order": order_dict, "materials": mats}


def create_outsource_order(tenant_id: int, username: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """创建委外加工单（严守生产领域边界：仅管理生产计划/BOM、加工厂与加工套数，不耦合仓库配置）。"""
    bom_id = payload.get("bom_id")
    plan_qty = round(_to_float(payload.get("plan_qty"), 0.0), 4)
    if plan_qty <= 0:
        raise ValueError("计划委外加工数量必须大于 0")
    vendor_id = payload.get("vendor_id")
    vendor_name = _clean_str(payload.get("vendor_name"))
    plan_no = _clean_str(payload.get("plan_no"))
    remark = _clean_str(payload.get("remark"))

    with _erp_db() as conn:
        with conn.cursor() as cur:
            if vendor_id and not vendor_name:
                cur.execute("SELECT supplier FROM jsh_supplier WHERE id = %s LIMIT 1", (int(vendor_id),))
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
                        "SELECT material_id FROM jsh_material_extend WHERE bar_code = %s AND IFNULL(delete_flag,'0')!='1' LIMIT 1",
                        (bar_code,),
                    )
                    me_r = cur.fetchone()
                    if me_r and me_r.get("material_id"):
                        product_material_id = int(me_r["material_id"])
                if not product_name:
                    product_name = _clean_str(bom.get("material_name")) or bom_name
                bom_unit_cost = _to_float(bom.get("total_cost"), 0.0)

                cur.execute(
                    """
                    SELECT bi.unit_qty, bi.loss_rate, bi.unit_price, bi.part_name, bi.spec, bi.unit,
                           bi.lcsc_code, bi.mpn, bi.footprint,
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
                        cur.execute(
                            """
                            SELECT m.id FROM jsh_material m
                            WHERE m.tenant_id = %s AND m.name = %s AND IFNULL(m.delete_flag,'0') != '1'
                            ORDER BY
                              CASE WHEN IFNULL(m.remark,'') != 'BOM物料中心自动同步' THEN 0 ELSE 1 END,
                              CASE WHEN (%s != '' AND (m.standard = %s OR %s LIKE CONCAT(m.standard, '%%') OR m.standard LIKE CONCAT(%s, '%%'))) THEN 0 ELSE 1 END,
                              m.id ASC
                            LIMIT 1
                            """,
                            (tenant_id, part_name, spec, spec, spec, spec),
                        )
                        r_n = cur.fetchone()
                        if r_n and r_n.get("id"):
                            erp_mid = int(r_n["id"])
                    if not erp_mid:
                        # 纯人工/加工费项无需发实物原料；实物原料未关联则强提示阻断，绝不静默漏料
                        if _is_exclusive_fee_only(part_name, spec):
                            continue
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
                        }
                    )
                if unbound_parts:
                    raise ValueError("以下 BOM 原料尚未关联 ERP 物料主档，禁止创建委外单：" + "、".join(unbound_parts[:5]))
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
                      create_user, update_user, is_valid
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0,0,%s,%s,%s,0)
                    """,
                    (
                        tenant_id, wo_id, mr["material_id"], mr["material_name"], mr["material_spec"],
                        mr["unit"], mr["unit_qty"], mr["required_qty"], mr["unit_price"],
                        username[:64], username[:64],
                    ),
                )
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
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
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
                                "unit_price": _to_float(m.get("unit_price"), 0.0),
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
                                        "unit_price": _to_float(m.get("unit_price"), 0.0),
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
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (wo_id, tenant_id),
            )
            wo = cur.fetchone()
            if not wo:
                raise ValueError("委外加工单不存在")
            if wo.get("status") not in ("ISSUED", "PARTIAL_DONE"):
                raise ValueError("仅「加工中」或「部分完工」状态的委外加工单支持完工入库")
            if not wo.get("product_material_id"):
                raise ValueError("该委外加工单未绑定目标成品物料，请先在 BOM 绑定成品")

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
                    prefix="QTRK",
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
                    auto_approve=True,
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
                "SELECT * FROM erp_outsource_order WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (wo_id, tenant_id),
            )
            wo = cur.fetchone()
            if not wo:
                raise ValueError("委外加工单不存在")
            raw_depot_id = int(payload["raw_depot_id"]) if payload.get("raw_depot_id") else _get_default_depot_id(cur, tenant_id, "RAW")
            if not raw_depot_id:
                raise ValueError("未配置原材料仓")

            cur.execute("SELECT * FROM erp_outsource_material WHERE outsource_id = %s AND is_valid = 0", (wo_id,))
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
                prefix="QTRK",
                organ_id=wo.get("vendor_id"),
                link_number=wo["wo_no"],
                link_apply="",
                remark=f"委外加工单 {wo['wo_no']} 多余原料退库",
                items=voucher_items,
                auto_approve=True,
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
) -> List[Dict[str, Any]]:
    clauses = ["loc.tenant_id = %s", "loc.is_valid = 0"]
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
                       (SELECT COUNT(*) FROM jsh_material m
                        WHERE m.tenant_id = loc.tenant_id AND IFNULL(m.delete_flag,'0') != '1'
                          AND TRIM(IFNULL(m.position, '')) = loc.location_code) AS material_count,
                       (SELECT COALESCE(SUM(cs.current_number), 0)
                        FROM jsh_material m
                        JOIN jsh_material_current_stock cs ON cs.material_id = m.id AND cs.tenant_id = m.tenant_id
                         AND cs.depot_id = loc.depot_id AND IFNULL(cs.delete_flag,'0') != '1'
                        WHERE m.tenant_id = loc.tenant_id AND IFNULL(m.delete_flag,'0') != '1'
                          AND TRIM(IFNULL(m.position, '')) = loc.location_code) AS total_stock
                FROM erp_depot_location loc
                LEFT JOIN jsh_depot d ON d.id = loc.depot_id
                WHERE {' AND '.join(clauses)}
                ORDER BY loc.depot_id ASC, loc.zone ASC, loc.rack_no ASC, loc.level_no ASC, loc.slot_no ASC, loc.location_code ASC
                LIMIT 1000
                """,
                params,
            )
            return [_serialize_row(r) for r in (cur.fetchall() or [])]


def get_depot_location_materials(tenant_id: int, loc_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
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
            mats = [_serialize_row(r) for r in (cur.fetchall() or [])]
    return {"location": _serialize_row(loc), "materials": mats}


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
                "SELECT id, location_code FROM erp_depot_location WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (int(loc_id), tenant_id),
            )
            ex = cur.fetchone()
            if not ex:
                raise ValueError("货架记录不存在")
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM jsh_material WHERE tenant_id = %s AND IFNULL(delete_flag,'0')!='1' AND TRIM(IFNULL(position,'')) = %s",
                (tenant_id, ex["location_code"]),
            )
            bound_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
            if bound_cnt > 0:
                raise ValueError(f"货架「{ex['location_code']}」当前仍绑定了 {bound_cnt} 种物料，请先移至其他货架后再删除")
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

def search_warehouse_materials(
    tenant_id: int,
    depot_id: Optional[int] = None,
    q: str = "",
    material_type: str = "ALL",
    limit: int = 60,
    expand_sku: bool = False,
) -> List[Dict[str, Any]]:
    """检索商品/物料，支持按商品ID/名称/规格/条码/货架检索；expand_sku=True 时按多SKU展开。"""
    lim = max(1, min(int(limit or 60), 120))
    mt = _clean_str(material_type or "ALL").upper()
    kw = _clean_str(q)

    clauses = ["m.tenant_id = %s", "IFNULL(m.delete_flag, '0') != '1'", "IFNULL(m.enabled, 1) = 1"]
    params: List[Any] = [tenant_id]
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
    sql_params: List[Any] = []
    if depot_id:
        sql_params.append(int(depot_id))
    sql_params.extend(params)
    sql_params.append(lim)

    with _erp_db() as conn:
        with conn.cursor() as cur:
            if expand_sku:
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
                           IFNULL(me.sku_img, '') AS sku_img,
                           COALESCE(me.purchase_decimal, 0) AS purchase_price,
                           COALESCE(me.wholesale_decimal, me.commodity_decimal, me.purchase_decimal, 0) AS sale_price,
                           {depot_stock_sql} AS depot_stock,
                           (SELECT COALESCE(SUM(cs2.current_number), 0) FROM jsh_material_current_stock cs2
                            WHERE cs2.tenant_id = m.tenant_id AND cs2.material_id = m.id AND IFNULL(cs2.delete_flag,'0')!='1') AS total_stock
                    FROM jsh_material m
                    JOIN jsh_material_extend me ON me.material_id = m.id AND IFNULL(me.delete_flag,'0') != '1'
                    WHERE {' AND '.join(clauses)} AND IFNULL(me.bar_code, '') != ''
                    ORDER BY depot_stock DESC, total_stock DESC, m.id DESC, me.default_flag DESC, me.id ASC
                    LIMIT %s
                    """,
                    sql_params,
                )
                return [_serialize_row(r) for r in (cur.fetchall() or [])]

            cur.execute(
                f"""
                SELECT m.id,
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
                       (SELECT COALESCE(me.purchase_decimal, 0) FROM jsh_material_extend me
                        WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                        ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS purchase_price,
                       (SELECT COALESCE(me.wholesale_decimal, me.commodity_decimal, me.purchase_decimal, 0) FROM jsh_material_extend me
                        WHERE me.material_id = m.id AND IFNULL(me.delete_flag,'0')!='1'
                        ORDER BY me.default_flag DESC, me.id ASC LIMIT 1) AS sale_price,
                       {depot_stock_sql} AS depot_stock,
                       (SELECT COALESCE(SUM(cs2.current_number), 0) FROM jsh_material_current_stock cs2
                        WHERE cs2.tenant_id = m.tenant_id AND cs2.material_id = m.id AND IFNULL(cs2.delete_flag,'0')!='1') AS total_stock
                FROM jsh_material m
                WHERE {' AND '.join(clauses)}
                HAVING bar_code IS NOT NULL AND bar_code != ''
                ORDER BY depot_stock DESC, total_stock DESC, m.id DESC
                LIMIT %s
                """,
                sql_params,
            )
            return [_serialize_row(r) for r in (cur.fetchall() or [])]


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

            by_material: Dict[str, Any] = {}
            by_barcode: Dict[str, Any] = {}
            for mid in mids:
                meta = mat_meta.get(mid) or {}
                pos = meta.get("position", "")
                pos_depot = loc_depot_map.get(pos)
                d_info: Dict[str, Any] = {}
                best_depot_id = None
                best_score = (-1, -1.0, -1)
                for idx, d in enumerate(depots):
                    did = int(d["id"])
                    qty = stock_map.get((mid, did), 0.0)
                    show_pos = pos if (pos and (pos_depot == did or pos_depot is None)) else ""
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
                    "best_depot_id": best_depot_id,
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
