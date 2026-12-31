"""
景芯智ERP 原生产品 BOM 成本核算与报价解析引擎（宿主内置模块，不依赖速卖通插件亦可独立运行）：
1. 在 jsh_erp 库内维护 cs_erp_bom / cs_erp_bom_item / cs_erp_bom_version；
2. 首次启动自动向 jsh_function 幂等注册「商品管理 -> BOM成本核算」(010106)，并授权给拥有「商品信息」权限的角色；
3. 支持三种格式直接导入：
   - 标准多分类模板（电子料 / PCB制造 / 结构包材 / 人工制费，含损耗率与 DNP/自采标记）
   - 嘉立创（JLC/LCSC）双行表头配单预报价表（正确区分「单套用量」与「需求用量」，识别未匹配/不贴缺价风险）
   - 自研整机综合 BOM 表（自动向下继承合并空白类别、精准剔除表尾合计行、四维自动归类）
4. 支持单套理论成本 / 批次采购摊销双口径切换、历史物料单价库自动补价、以及一键写回 ERP 商品参考进价（可选同步至速卖通 SKU）。
"""

import csv
import datetime
import io
import json
import math
import re
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
import pandas as pd
import pymysql
import pymysql.cursors

from backend.host_config import DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER, ERP_BASE_URL, ERP_DB_NAME, ERP_INTERNAL_SECRET


BOM_FUNCTION_ID = 262
BOM_CATEGORIES = ("原材料", "加工制费", "包装辅料", "人工费用")
SUPPLY_STATUSES = ("NORMAL", "MANUAL_PRICE", "DNP", "MISSING_PRICE")


def compute_mpq_purchase_qty(
    shortage_qty: float,
    pack_qty: float = 1.0,
    moq: float = 1.0,
) -> Tuple[float, int, float]:
    """根据净缺口、最小采购包装(MPQ)及 MOQ 计算整包采购量 (purchase_qty, purchase_packs, surplus_qty)。"""
    need = max(0.0, float(shortage_qty or 0.0))
    if need <= 1e-9:
        return 0.0, 0, 0.0
    pq = max(1.0, float(pack_qty or 1.0))
    min_ord = max(0.0, float(moq or 0.0))
    if pq <= 1.0 + 1e-9:
        p_qty = float(math.ceil(max(need, min_ord) - 1e-9))
        packs = int(math.ceil(p_qty / pq - 1e-9))
    else:
        eff_need = max(need, min_ord)
        packs = int(math.ceil(eff_need / pq - 1e-9))
        p_qty = round(packs * pq, 4)
    surplus = round(max(0.0, p_qty - need), 4)
    return p_qty, packs, surplus


@contextmanager
def _erp_db(dict_cursor: bool = True):
    conn = pymysql.connect(
        host=DB_HOST,
        port=int(DB_PORT),
        user=DB_USER,
        password=DB_PASSWORD,
        database=ERP_DB_NAME,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor if dict_cursor else pymysql.cursors.Cursor,
        autocommit=False,
    )
    try:
        yield conn
    finally:
        conn.close()


def _to_json_val(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime.datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, datetime.date):
        return v.strftime("%Y-%m-%d")
    return v


def _row_dict(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {k: _to_json_val(v) for k, v in row.items()}


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except Exception:
        pass
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def _clean_float(val: Any, default: float = 0.0) -> float:
    s = _clean_str(val).replace(",", "").replace("¥", "").replace("￥", "").replace("%", "")
    if not s:
        return default
    try:
        return float(s)
    except Exception:
        return default


_EXCLUSIVE_CATEGORY_KEYWORDS = (
    "人工", "耗材", "贴片", "pcb", "包装", "彩盒", "说明书", "外壳", "塑胶",
    "加工制费", "结构包材", "包装辅料", "人工制费", "人工费用", "pcb制造", "辅料", "内托", "吸塑",
)
_EXCLUSIVE_FEE_ONLY_EXACT = {"人工", "人工费", "贴片", "贴片费", "加工费", "加工制费", "组装", "组装费", "测试", "测试费", "手工费", "制费"}


def _infer_item_scope(part_name: Any = "", spec: Any = "", explicit_scope: Any = "") -> str:
    ex = str(explicit_scope or "").strip().upper()
    if ex in ("SHARED", "EXCLUSIVE"):
        return ex
    txt = f"{_clean_str(part_name).lower()} {_clean_str(spec).lower()}"
    if any(k in txt for k in _EXCLUSIVE_CATEGORY_KEYWORDS):
        return "EXCLUSIVE"
    return "SHARED"


def _is_exclusive_fee_only(part_name: Any = "", spec: Any = "") -> bool:
    p = _clean_str(part_name).strip()
    s = _clean_str(spec).strip()
    return (p in _EXCLUSIVE_FEE_ONLY_EXACT and not s) or (s in _EXCLUSIVE_FEE_ONLY_EXACT and not p) or (f"{p}{s}" in _EXCLUSIVE_FEE_ONLY_EXACT)


def _normalize_spec_text(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip().upper()
    # Normalize common electronics shorthand: 10U -> 10UF, 100N -> 100NF, 22P -> 22PF
    s = re.sub(r"(\d+(?:\.\d+)?)U(?![A-Z])", r"\1UF", s)
    s = re.sub(r"(\d+(?:\.\d+)?)N(?![A-Z])", r"\1NF", s)
    s = re.sub(r"(\d+(?:\.\d+)?)P(?![A-Z])", r"\1PF", s)
    return s


def _normalize_match_key(spec: str = "", mpn: str = "", lcsc_code: str = "", part_name: str = "") -> str:
    code = re.sub(r"\s+", "", (lcsc_code or "")).upper()
    if code and code.startswith("C") and code[1:].isdigit():
        return f"LCSC:{code}"
    raw_primary = (spec or mpn or part_name or "").strip()
    primary = _normalize_spec_text(raw_primary)
    if not primary:
        return ""
    # Distinguish generic names without spec (e.g. 外壳 / PCB / 人工) by keeping part_name context
    if part_name and _normalize_spec_text(part_name) != primary and len(primary) <= 40:
        return f"SPEC:{_normalize_spec_text(part_name)[:60]}|{primary[:140]}"
    return f"SPEC:{primary[:200]}"


def _bit_is_on(val: Any) -> bool:
    if isinstance(val, (bytes, bytearray)):
        return len(val) > 0 and any(b != 0 for b in val)
    if isinstance(val, bool):
        return val
    try:
        return int(val or 0) != 0
    except Exception:
        return bool(val)


_CS_ERP_TABLE_COMMENTS: Dict[str, str] = {
    "cs_erp_bom": "产品BOM配方主表",
    "cs_erp_bom_item": "产品BOM配方明细表",
    "cs_erp_bom_material": "公共物料中心主表",
    "cs_erp_bom_quote_history": "物料供应商报价变动历史表",
    "cs_erp_bom_supplier_quote": "物料供应商报价表",
    "cs_erp_bom_version": "BOM历史版本快照表",
    "cs_erp_production_plan": "生产计划主表",
    "cs_erp_production_plan_item": "生产计划物料需求快照明细表",
}

_CS_ERP_COMMON_COL_COMMENTS: Dict[str, str] = {
    "id": "主键ID",
    "tenant_id": "租户ID",
    "bom_id": "关联BOM主表ID",
    "bom_name": "BOM配方名称",
    "material_id": "关联公共物料ID",
    "master_material_id": "关联公共物料中心ID",
    "erp_material_id": "关联jshERP原生商品ID(jsh_material.id)",
    "default_depot_id": "默认关联仓库ID(jsh_depot.id)",
    "material_code": "物料编码",
    "material_bar_code": "绑定ERP成品条码",
    "material_name": "绑定ERP成品名称",
    "match_key": "物料去重匹配键",
    "alias_key": "物料别名匹配键",
    "sample_text": "原始导入文本示例",
    "seq_no": "行序号",
    "part_name": "物料/费用项名称",
    "spec": "规格型号",
    "mpn": "原厂型号(MPN)",
    "alt_mpn": "替代料原厂型号",
    "brand": "品牌",
    "lcsc_code": "立创/物料编码",
    "vendor_sku": "供应商料号",
    "designator": "PCB位号",
    "footprint": "Footprint封装",
    "unit": "计量单位",
    "pack_unit": "包装单位(如盘/盒)",
    "pack_qty": "每包装数量(如1000个/盘)",
    "unit_qty": "单套用量",
    "batch_qty": "批量核算套数",
    "batch_req_qty": "批量需求数量",
    "req_qty": "本次生产需求总数量",
    "loss_rate": "损耗率(%)",
    "default_loss_rate": "默认损耗率(%)",
    "unit_price": "含税单价(元)",
    "tax_excl_unit_price": "不含税单价(元)",
    "std_price": "标准采购单价(元)",
    "raw_price": "报价原始单价(元)",
    "effective_unit_price": "折算有效单价(元)",
    "prev_price": "上次单价(元)",
    "old_price": "变动前单价(元)",
    "new_price": "变动后单价(元)",
    "delta_pct": "价格变动幅度(%)",
    "price_change_pct": "价格涨跌幅(%)",
    "tax_included": "是否含税：1含税 0不含税",
    "tax_rate_pct": "税率(%)",
    "batch_subtotal": "批量小计金额(元)",
    "line_cost": "单套行成本(元)",
    "subtotal_amount": "小计金额(元)",
    "electronics_cost": "电子料单套成本(元)",
    "pcb_mfg_cost": "PCB制造单套成本(元)",
    "packaging_cost": "结构包材单套成本(元)",
    "labor_other_cost": "人工制费单套成本(元)",
    "total_cost": "BOM纯成本合计(元)",
    "unit_bom_cost": "单套BOM成本快照(元)",
    "total_est_cost": "计划预估总成本(元)",
    "calc_mode": "核算模式：unit按单套/batch按批量",
    "item_count": "明细项总数",
    "unresolved_count": "缺单价项数量",
    "version_no": "版本号",
    "item_scope": "物料归属：SHARED通用物料/EXCLUSIVE本品专属成本",
    "supply_status": "供料状态：NORMAL正常/DNP不贴装",
    "source_channel": "供应商/采购渠道",
    "source": "价格来源",
    "source_file": "导入来源文件名",
    "source_bom_name": "来源BOM名称",
    "last_bom_name": "最近引用BOM名称",
    "supplier_name": "供应商名称",
    "default_supplier": "默认供应商名称",
    "preferred_quote_id": "首选供应商报价ID",
    "quote_id": "关联报价记录ID",
    "moq": "最小起订量(MOQ)",
    "lead_time_days": "交期(天)",
    "valid_until": "报价有效期截止日",
    "is_preferred": "是否首选：1是 0否",
    "is_active": "是否启用：1启用 0停用",
    "snapshot_json": "BOM历史版本完整JSON快照",
    "plan_id": "关联生产计划主表ID",
    "plan_no": "生产计划单号",
    "plan_name": "生产计划名称",
    "plan_qty": "计划生产套数",
    "apply_bill_no": "关联请购单号（对应erp_purchase_apply.apply_no / jsh_depot_head.number）",
    "status": "状态：PENDING待执行/IN_PROGRESS执行中/COMPLETED已完成/CANCELLED已取消",
    "notes": "备注说明",
    "remark": "行备注",
    "operator_name": "操作人",
    "create_time": "创建时间",
    "update_time": "更新时间",
    "create_user": "创建人",
    "update_user": "更新人",
    "is_valid": "是否有效：0有效 1无效",
}


def _apply_cs_erp_chinese_comments(cur) -> None:
    """账号级规范：幂等补齐所有 cs_erp_* 表与字段的中文 COMMENT，不改变既有列类型与默认值。"""
    for tbl_name, tbl_cmt in _CS_ERP_TABLE_COMMENTS.items():
        cur.execute(
            """
            SELECT TABLE_COMMENT FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
            """,
            (tbl_name,),
        )
        trow = cur.fetchone()
        if not trow:
            continue
        if not (trow.get("TABLE_COMMENT") or "").strip():
            safe_tcmt = tbl_cmt.replace("'", "''")
            cur.execute(f"ALTER TABLE `{tbl_name}` COMMENT = '{safe_tcmt}'")

        cur.execute(
            """
            SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, COLUMN_COMMENT
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
            """,
            (tbl_name,),
        )
        for crow in cur.fetchall() or []:
            if (crow.get("COLUMN_COMMENT") or "").strip():
                continue
            cname = crow["COLUMN_NAME"]
            cmt = _CS_ERP_COMMON_COL_COMMENTS.get(cname)
            if not cmt:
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
                    # MariaDB INFORMATION_SCHEMA.COLUMNS.COLUMN_DEFAULT 已自带单引号包裹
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
            extra_sql = " ".join(extra_parts)
            safe_cmt = cmt.replace("'", "''")
            parts = [f"ALTER TABLE `{tbl_name}` MODIFY COLUMN `{cname}` {ctype} {null_sql}"]
            if default_sql:
                parts.append(default_sql)
            if extra_sql:
                parts.append(extra_sql)
            parts.append(f"COMMENT '{safe_cmt}'")
            try:
                cur.execute(" ".join(parts))
            except Exception as _cmt_err:
                print(f"[erp_bom] 补齐字段注释跳过 {tbl_name}.{cname}: {_cmt_err}", flush=True)


def ensure_erp_bom_schema_and_menu() -> None:
    """幂等创建 jsh_erp 内的 BOM 成本核算表结构，并注册「商品管理 -> BOM成本核算」菜单。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `bom_name` VARCHAR(200) NOT NULL,
                  `material_bar_code` VARCHAR(64) DEFAULT '',
                  `material_name` VARCHAR(200) DEFAULT '',
                  `source_file` VARCHAR(255) DEFAULT '',
                  `calc_mode` VARCHAR(16) NOT NULL DEFAULT 'unit',
                  `batch_qty` DECIMAL(12,2) NOT NULL DEFAULT 1.00,
                  `item_count` INT NOT NULL DEFAULT 0,
                  `electronics_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `pcb_mfg_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `packaging_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `labor_other_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `total_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `unresolved_count` INT NOT NULL DEFAULT 0,
                  `version_no` INT NOT NULL DEFAULT 1,
                  `notes` TEXT NULL,
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  `create_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `update_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `is_valid` TINYINT(1) NOT NULL DEFAULT 0,
                  KEY `idx_bom_tenant` (`tenant_id`),
                  KEY `idx_bom_barcode` (`material_bar_code`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_item` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `bom_id` BIGINT NOT NULL,
                  `seq_no` VARCHAR(32) DEFAULT '',
                  `item_scope` VARCHAR(16) NOT NULL DEFAULT 'SHARED',
                  `part_name` VARCHAR(120) DEFAULT '',
                  `spec` VARCHAR(255) DEFAULT '',
                  `footprint` VARCHAR(120) DEFAULT '',
                  `mpn` VARCHAR(120) DEFAULT '',
                  `brand` VARCHAR(120) DEFAULT '',
                  `lcsc_code` VARCHAR(64) DEFAULT '',
                  `designator` TEXT NULL,
                  `unit` VARCHAR(32) DEFAULT 'PCS',
                  `unit_qty` DECIMAL(18,6) NOT NULL DEFAULT 1.000000,
                  `batch_req_qty` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `loss_rate` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `tax_excl_unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `batch_subtotal` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `line_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `supply_status` VARCHAR(32) NOT NULL DEFAULT 'NORMAL',
                  `source_channel` VARCHAR(64) DEFAULT '',
                  `remark` VARCHAR(255) DEFAULT '',
                  KEY `idx_bom_item_bom` (`bom_id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_version` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `bom_id` BIGINT NOT NULL,
                  `version_no` INT NOT NULL,
                  `total_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `electronics_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `pcb_mfg_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `packaging_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `labor_other_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `item_count` INT NOT NULL DEFAULT 0,
                  `source_file` VARCHAR(255) DEFAULT '',
                  `snapshot_json` LONGTEXT NULL,
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  `create_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `update_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `is_valid` TINYINT(1) NOT NULL DEFAULT 0,
                  KEY `idx_bom_ver_bom` (`bom_id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_material` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `material_code` VARCHAR(64) DEFAULT '',
                  `match_key` VARCHAR(255) NOT NULL,
                  `part_name` VARCHAR(120) DEFAULT '',
                  `spec` VARCHAR(255) DEFAULT '',
                  `footprint` VARCHAR(120) DEFAULT '',
                  `mpn` VARCHAR(120) DEFAULT '',
                  `brand` VARCHAR(120) DEFAULT '',
                  `lcsc_code` VARCHAR(64) DEFAULT '',
                  `unit` VARCHAR(32) DEFAULT 'PCS',
                  `default_loss_rate` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `std_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `preferred_quote_id` BIGINT NULL,
                  `notes` VARCHAR(255) DEFAULT '',
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  `create_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `update_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `is_valid` TINYINT(1) NOT NULL DEFAULT 0,
                  UNIQUE KEY `uk_bom_mat_tenant_key` (`tenant_id`, `match_key`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_supplier_quote` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `material_id` BIGINT NOT NULL,
                  `supplier_name` VARCHAR(120) NOT NULL,
                  `brand` VARCHAR(120) DEFAULT '',
                  `alt_mpn` VARCHAR(120) DEFAULT '',
                  `vendor_sku` VARCHAR(64) DEFAULT '',
                  `moq` DECIMAL(18,6) NOT NULL DEFAULT 1.000000,
                  `raw_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `tax_included` TINYINT(1) NOT NULL DEFAULT 1,
                  `tax_rate_pct` DECIMAL(6,2) NOT NULL DEFAULT 13.00,
                  `effective_unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `lead_time_days` INT NOT NULL DEFAULT 1,
                  `valid_until` VARCHAR(16) DEFAULT '',
                  `is_preferred` TINYINT(1) NOT NULL DEFAULT 0,
                  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
                  `remark` VARCHAR(255) DEFAULT '',
                  `prev_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `price_change_pct` DECIMAL(10,2) NOT NULL DEFAULT 0.00,
                  `last_bom_name` VARCHAR(200) DEFAULT '',
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  `create_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `update_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `is_valid` TINYINT(1) NOT NULL DEFAULT 0,
                  KEY `idx_quote_mat` (`material_id`),
                  KEY `idx_quote_tenant_sup` (`tenant_id`, `supplier_name`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_quote_history` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `material_id` BIGINT NOT NULL,
                  `quote_id` BIGINT NOT NULL,
                  `brand` VARCHAR(120) DEFAULT '',
                  `supplier_name` VARCHAR(120) DEFAULT '',
                  `old_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `new_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `delta_pct` DECIMAL(10,2) NOT NULL DEFAULT 0.00,
                  `source_bom_name` VARCHAR(200) DEFAULT '',
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  `create_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `update_user` VARCHAR(64) NOT NULL DEFAULT '',
                  `is_valid` TINYINT(1) NOT NULL DEFAULT 0,
                  KEY `idx_qh_mat_quote` (`material_id`, `quote_id`),
                  KEY `idx_qh_tenant_time` (`tenant_id`, `create_time`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )

            # Additive idempotent schema upgrade for existing cs_erp_bom / cs_erp_bom_version tables
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_production_plan` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `plan_no` VARCHAR(64) NOT NULL,
                  `plan_name` VARCHAR(200) DEFAULT '',
                  `bom_id` BIGINT NOT NULL,
                  `bom_name` VARCHAR(200) DEFAULT '',
                  `material_bar_code` VARCHAR(64) DEFAULT '',
                  `material_name` VARCHAR(200) DEFAULT '',
                  `plan_qty` INT NOT NULL DEFAULT 1,
                  `item_count` INT NOT NULL DEFAULT 0,
                  `unit_bom_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `total_est_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `status` VARCHAR(24) NOT NULL DEFAULT 'PENDING',
                  `notes` TEXT NULL,
                  `operator_name` VARCHAR(64) DEFAULT '',
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  UNIQUE KEY `uk_prod_plan_no` (`tenant_id`, `plan_no`),
                  KEY `idx_prod_plan_status` (`tenant_id`, `status`, `create_time`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_production_plan_item` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `plan_id` BIGINT NOT NULL,
                  `item_scope` VARCHAR(16) NOT NULL DEFAULT 'SHARED',
                  `material_id` BIGINT NULL,
                  `part_name` VARCHAR(120) DEFAULT '',
                  `spec` VARCHAR(255) DEFAULT '',
                  `designator` TEXT NULL,
                  `footprint` VARCHAR(120) DEFAULT '',
                  `brand` VARCHAR(120) DEFAULT '',
                  `supplier_name` VARCHAR(120) DEFAULT '',
                  `pack_qty` DECIMAL(18,4) NOT NULL DEFAULT 1.0000,
                  `unit_qty` DECIMAL(18,4) NOT NULL DEFAULT 1.0000,
                  `loss_rate` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `req_qty` DECIMAL(18,4) NOT NULL DEFAULT 0.0000,
                  `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `tax_excl_unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `subtotal_amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `remark` VARCHAR(255) DEFAULT '',
                  `create_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `update_time` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  KEY `idx_prod_plan_item_pid` (`plan_id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            for tbl, col_defs in (
                (
                    "cs_erp_bom",
                    [
                        ("tax_rate_pct", "DECIMAL(10,4) NOT NULL DEFAULT 0.0000"),
                    ],
                ),
                (
                    "cs_erp_bom_item",
                    [
                        ("master_material_id", "BIGINT NULL"),
                        ("item_scope", "VARCHAR(16) NOT NULL DEFAULT 'SHARED'"),
                        ("footprint", "VARCHAR(120) DEFAULT ''"),
                        ("pack_qty", "DECIMAL(18,4) NOT NULL DEFAULT 1.0000"),
                        ("tax_excl_unit_price", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                    ],
                ),
                (
                    "cs_erp_bom_material",
                    [
                        ("footprint", "VARCHAR(120) DEFAULT ''"),
                        ("pack_unit", "VARCHAR(32) DEFAULT '盘'"),
                        ("pack_qty", "DECIMAL(18,4) NOT NULL DEFAULT 1.0000"),
                        ("default_supplier", "VARCHAR(120) DEFAULT ''"),
                        ("erp_material_id", "BIGINT NULL"),
                        ("default_depot_id", "BIGINT NULL"),
                    ],
                ),
                (
                    "cs_erp_bom_supplier_quote",
                    [
                        ("prev_price", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("price_change_pct", "DECIMAL(10,2) NOT NULL DEFAULT 0.00"),
                        ("last_bom_name", "VARCHAR(200) DEFAULT ''"),
                        ("pack_qty", "DECIMAL(18,4) NOT NULL DEFAULT 1.0000"),
                        ("pack_unit", "VARCHAR(32) NOT NULL DEFAULT '盘'"),
                    ],
                ),
                (
                    "cs_erp_production_plan",
                    [
                        ("apply_bill_no", "VARCHAR(64) NOT NULL DEFAULT ''"),
                    ],
                ),
            ):
                for col_name, col_type in col_defs:
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt
                        FROM INFORMATION_SCHEMA.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
                        """,
                        (tbl, col_name),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                        cur.execute(f"ALTER TABLE `{tbl}` ADD COLUMN `{col_name}` {col_type}")

            # 幂等清理已废除字段 allow_split（统一由 pack_qty > 1 决定整包采购）
            for legacy_tbl in ("cs_erp_bom_material", "cs_erp_bom_supplier_quote"):
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = 'allow_split'
                    """,
                    (legacy_tbl,),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                    cur.execute(f"ALTER TABLE `{legacy_tbl}` DROP COLUMN `allow_split`")

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS cs_erp_bom_attachment (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT '主键ID',
                    tenant_id BIGINT NOT NULL DEFAULT 63 COMMENT '租户ID',
                    bom_id BIGINT NOT NULL COMMENT '关联BOM主表ID(cs_erp_bom.id)',
                    file_name VARCHAR(255) NOT NULL DEFAULT '' COMMENT '原始文件名',
                    file_ext VARCHAR(32) NOT NULL DEFAULT '' COMMENT '文件扩展名(pdf/xlsx/csv/zip/gerber/png等)',
                    file_size BIGINT NOT NULL DEFAULT 0 COMMENT '文件大小(字节)',
                    mime_type VARCHAR(120) NOT NULL DEFAULT '' COMMENT 'MIME类型',
                    storage_rel_path VARCHAR(500) NOT NULL DEFAULT '' COMMENT '相对存储路径(位于UPLOADS_DIR/bom_attachments下)',
                    remark VARCHAR(255) NOT NULL DEFAULT '' COMMENT '附件说明(如原理图/PCB/Gerber/规格书/工艺文件)',
                    create_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
                    update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
                    create_user VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
                    update_user VARCHAR(64) NOT NULL DEFAULT '' COMMENT '更新人',
                    is_valid TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效',
                    INDEX idx_bom_att_bom (tenant_id, bom_id, is_valid)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='BOM工程与文档多格式附件表'
                """
            )

            # 幂等统一 cs_erp_* 表字符集为 utf8mb4_general_ci，防止与 erp_* / jsh_* 跨表 JOIN 触发 1267 Collation 冲突
            cur.execute(
                """
                SELECT TABLE_NAME
                FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_SCHEMA = DATABASE()
                  AND (TABLE_NAME LIKE 'cs_erp_%' OR TABLE_NAME LIKE 'erp_%')
                  AND TABLE_COLLATION != 'utf8mb4_general_ci'
                """
            )
            for row_t in cur.fetchall() or []:
                t_name = str(row_t.get("TABLE_NAME") or "")
                if t_name:
                    cur.execute(f"ALTER TABLE `{t_name}` CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci")

            # 幂等清理已废除的「出厂价策略」字段与配置表（BOM 回归纯配方与成本核算领域）
            for legacy_bom_tbl in ("cs_erp_bom", "cs_erp_bom_version"):
                for legacy_col in ("factory_markup_pct", "factory_cost", "pricing_mode", "pricing_value", "rounding_mode"):
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt
                        FROM INFORMATION_SCHEMA.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
                        """,
                        (legacy_bom_tbl, legacy_col),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                        cur.execute(f"ALTER TABLE `{legacy_bom_tbl}` DROP COLUMN `{legacy_col}`")
            cur.execute("DROP TABLE IF EXISTS `cs_erp_bom_config`")

            # 统一合并为左侧一级菜单「生产管理」(0106)，子菜单：BOM表清单 -> 物料中心 -> 生产计划
            bom_menus = [
                (268, "0106", "生产管理", "0", "/production", "/layouts/TabLayout", "0100", None, "build"),
                (BOM_FUNCTION_ID, "010601", "BOM表清单", "0106", "/bom/recipes", "/bom/BomRecipeList", "0661", "1", "profile"),
                (264, "010602", "物料中心", "0106", "/bom/materials", "/bom/BomMaterialPool", "0662", "1", "database"),
                (269, "010603", "生产计划", "0106", "/production/plans", "/production/ProductionPlanList", "0663", "1", "schedule"),
            ]
            # 下线独立「BOM管理」(263)、旧版「最优成本核算」(265) 及已移除的「采购备料」(266)、「贴片送料」(267)
            cur.execute("UPDATE `jsh_function` SET `enabled` = b'0', `delete_flag` = '1' WHERE `id` IN (263, 265, 266, 267)")
            # 清理无业务单据的「贴片厂寄售仓」
            cur.execute("UPDATE `jsh_depot` SET `delete_flag` = '1', `enabled` = b'0' WHERE `name` = '贴片厂寄售仓'")
            # 全量菜单重规划（幂等）：按 生产->采购->仓库->销售->商品->财务->报表->系统 排序，拆分基础资料至对应业务模块，隐藏门店/SaaS冗余项
            menu_updates = [
                # 一级菜单排序与隐藏
                ("UPDATE `jsh_function` SET `sort` = '0200' WHERE `id` = 32 AND `number` = '0502'",),
                ("UPDATE `jsh_function` SET `sort` = '0300' WHERE `id` = 239 AND `number` = '0801'",),
                ("UPDATE `jsh_function` SET `sort` = '0400' WHERE `id` = 38 AND `number` = '0603'",),
                ("UPDATE `jsh_function` SET `sort` = '0500' WHERE `id` = 21 AND `number` = '0101'",),
                ("UPDATE `jsh_function` SET `sort` = '0600' WHERE `id` = 44 AND `number` = '0704'",),
                ("UPDATE `jsh_function` SET `sort` = '0700' WHERE `id` = 198 AND `number` = '0301'",),
                ("UPDATE `jsh_function` SET `sort` = '0800' WHERE `id` = 1 AND `number` = '0001'",),
                ("UPDATE `jsh_function` SET `enabled` = b'0' WHERE `id` IN (225, 24, 210, 211, 218, 212, 259, 233, 18, 245, 16, 236)",),
                # 采购管理：归入供应商管理
                ("UPDATE `jsh_function` SET `name` = '供应商管理', `parent_number` = '0502', `sort` = '0350' WHERE `id` = 25 AND `url` = '/system/vendor'",),
                # 仓库管理
                ("UPDATE `jsh_function` SET `name` = '仓库列表', `parent_number` = '0801', `sort` = '0801' WHERE `id` = 26 AND `url` = '/system/depot'",),
                ("UPDATE `jsh_function` SET `name` = '入库记录' WHERE `id` = 201 AND `url` = '/bill/other_in'",),
                ("UPDATE `jsh_function` SET `name` = '出库记录' WHERE `id` = 202 AND `url` = '/bill/other_out'",),
                ("UPDATE `jsh_function` SET `name` = '仓库调拨' WHERE `id` = 40 AND `url` = '/bill/allocation_out'",),
                ("UPDATE `jsh_function` SET `name` = '组装加工单' WHERE `id` = 232 AND `url` = '/bill/assemble'",),
                # 销售管理：归入客户管理
                ("UPDATE `jsh_function` SET `name` = '客户管理', `parent_number` = '0603', `sort` = '0398' WHERE `id` = 217 AND `url` = '/system/customer'",),
                # 商品管理：商品列表置顶，保留多属性
                ("UPDATE `jsh_function` SET `name` = '商品列表', `sort` = '0230' WHERE `id` = 23 AND `url` = '/material/material'",),
                ("UPDATE `jsh_function` SET `sort` = '0235' WHERE `id` = 22 AND `url` = '/material/material_category'",),
                ("UPDATE `jsh_function` SET `name` = '计量单位', `sort` = '0240' WHERE `id` = 220 AND `url` = '/system/unit'",),
                ("UPDATE `jsh_function` SET `name` = '商品规格属性', `sort` = '0245' WHERE `id` = 247 AND `url` = '/material/material_attribute'",),
                # 财务管理：精简为 4 个核心模块（资金账户与流水 / 应收与客户收款 / 应付与供应商付款 / 费用与其它收支），隐藏冗余二级菜单
                ("UPDATE `jsh_function` SET `name` = '资金账户与流水', `parent_number` = '0704', `sort` = '0455', `enabled` = b'1' WHERE `id` = 195 AND `url` = '/system/account'",),
                ("UPDATE `jsh_function` SET `name` = '应收与客户收款', `parent_number` = '0704', `sort` = '0460', `enabled` = b'1' WHERE `id` = 204 AND `url` = '/financial/money_in'",),
                ("UPDATE `jsh_function` SET `name` = '应付与供应商付款', `parent_number` = '0704', `sort` = '0465', `enabled` = b'1' WHERE `id` = 205 AND `url` = '/financial/money_out'",),
                ("UPDATE `jsh_function` SET `name` = '费用与其它收支', `parent_number` = '0704', `sort` = '0470', `enabled` = b'1' WHERE `id` = 203 AND `url` = '/financial/item_out'",),
                ("UPDATE `jsh_function` SET `enabled` = b'0' WHERE `id` IN (197, 206, 194)",),
                # 系统配置：开启强审核模式（未审核单据不动库存、不计入账户资金流水，审核通过后生效）
                ("UPDATE `jsh_system_config` SET `force_approval_flag` = '1' WHERE IFNULL(`delete_flag`, '0') != '1'",),
                # 报表查询：高频置顶
                ("UPDATE `jsh_function` SET `name` = '实时库存', `sort` = '0601' WHERE `id` = 246 AND `url` = '/report/material_stock'",),
                ("UPDATE `jsh_function` SET `sort` = '0605' WHERE `id` = 244 AND `url` = '/report/stock_warning_report'",),
                ("UPDATE `jsh_function` SET `sort` = '0610' WHERE `id` = 59 AND `url` = '/report/in_out_stock_report'",),
                ("UPDATE `jsh_function` SET `sort` = '0615' WHERE `id` = 208 AND `url` = '/report/buy_in_report'",),
                ("UPDATE `jsh_function` SET `sort` = '0620' WHERE `id` = 209 AND `url` = '/report/sale_out_report'",),
                ("UPDATE `jsh_function` SET `sort` = '0625' WHERE `id` = 237 AND `url` = '/report/vendor_account'",),
                ("UPDATE `jsh_function` SET `sort` = '0630' WHERE `id` = 235 AND `url` = '/report/customer_account'",),
                ("UPDATE `jsh_function` SET `sort` = '0635' WHERE `id` = 207 AND `url` = '/report/account_report'",),
                ("UPDATE `jsh_function` SET `sort` = '0640' WHERE `id` = 226 AND `url` = '/report/in_detail'",),
                ("UPDATE `jsh_function` SET `sort` = '0645' WHERE `id` = 227 AND `url` = '/report/out_detail'",),
                ("UPDATE `jsh_function` SET `sort` = '0650' WHERE `id` = 248 AND `url` = '/report/allocation_detail'",),
                ("UPDATE `jsh_function` SET `sort` = '0655' WHERE `id` = 228 AND `url` = '/report/in_material_count'",),
                ("UPDATE `jsh_function` SET `sort` = '0660' WHERE `id` = 229 AND `url` = '/report/out_material_count'",),
                # 系统管理：归入经手人管理，按日常使用排序
                ("UPDATE `jsh_function` SET `sort` = '0110' WHERE `id` = 14 AND `url` = '/system/user'",),
                ("UPDATE `jsh_function` SET `sort` = '0120' WHERE `id` = 13 AND `url` = '/system/role'",),
                ("UPDATE `jsh_function` SET `sort` = '0130' WHERE `id` = 243 AND `url` = '/system/organization'",),
                ("UPDATE `jsh_function` SET `parent_number` = '0001', `sort` = '0140' WHERE `id` = 31 AND `url` = '/system/person'",),
                ("UPDATE `jsh_function` SET `sort` = '0150' WHERE `id` = 234 AND `url` = '/system/system_config'",),
                ("UPDATE `jsh_function` SET `sort` = '0160' WHERE `id` = 258 AND `url` = '/system/platform_config'",),
                ("UPDATE `jsh_function` SET `sort` = '0170' WHERE `id` = 260 AND `url` = '/system/dict'",),
                ("UPDATE `jsh_function` SET `sort` = '0180' WHERE `id` = 15 AND `url` = '/system/log'",),
            ]
            for (sql_stmt,) in menu_updates:
                cur.execute(sql_stmt)

            need_role_seed = False
            for fid, num, name, pnum, url, comp, sort_no, pbtn, icon in bom_menus:
                cur.execute("SELECT id, number, parent_number, name, url, component, sort, push_btn, enabled, delete_flag FROM jsh_function WHERE id = %s LIMIT 1", (fid,))
                ex = cur.fetchone()
                if not ex:
                    need_role_seed = True
                    cur.execute(
                        """
                        INSERT INTO `jsh_function`
                          (`id`, `number`, `name`, `parent_number`, `url`, `component`, `state`, `sort`, `enabled`, `type`, `push_btn`, `icon`, `delete_flag`)
                        VALUES
                          (%s, %s, %s, %s, %s, %s, b'0', %s, b'1', '电脑版', %s, %s, '0')
                        """,
                        (fid, num, name, pnum, url, comp, sort_no, pbtn, icon),
                    )
                else:
                    if (
                        ex.get("number") != num
                        or ex.get("parent_number") != pnum
                        or ex.get("name") != name
                        or ex.get("url") != url
                        or ex.get("component") != comp
                        or ex.get("sort") != sort_no
                        or (ex.get("push_btn") or None) != (pbtn or None)
                        or not _bit_is_on(ex.get("enabled"))
                        or str(ex.get("delete_flag") or "0") != "0"
                    ):
                        need_role_seed = True
                        cur.execute(
                            """
                            UPDATE `jsh_function`
                            SET `number`=%s, `name`=%s, `parent_number`=%s, `url`=%s, `component`=%s,
                                `sort`=%s, `enabled`=b'1', `delete_flag`='0', `push_btn`=%s, `icon`=%s
                            WHERE `id`=%s
                            """,
                            (num, name, pnum, url, comp, sort_no, pbtn, icon, fid),
                        )

            if need_role_seed:
                cur.execute(
                    "SELECT id, key_id, value, btn_str FROM jsh_user_business WHERE type = 'RoleFunctions' AND key_id IN ('1', '10') AND value LIKE %s",
                    ("%[23]%",),
                )
                role_rows = cur.fetchall() or []
            else:
                # 兜底修复：确保企业主管理员角色（key_id='10', 即 jsh 账号）及历史库始终具备 BOM 管理菜单权限
                cur.execute(
                    "SELECT id, key_id, value, btn_str FROM jsh_user_business WHERE type = 'RoleFunctions' AND key_id = '10' AND value LIKE %s",
                    ("%[23]%",),
                )
                role_rows = cur.fetchall() or []

            for rr in role_rows:
                val = str(rr.get("value") or "")
                btn_raw = rr.get("btn_str")
                changed = False
                for old_fid in (263, 265, 266, 267):
                    old_tag = f"[{old_fid}]"
                    if old_tag in val:
                        val = val.replace(old_tag, "")
                        changed = True
                for fid in (268, BOM_FUNCTION_ID, 264, 269):
                    tag = f"[{fid}]"
                    if tag not in val:
                        val += tag
                        changed = True
                if btn_raw:
                    try:
                        btns = json.loads(btn_raw)
                        if isinstance(btns, list):
                            new_btns = [b for b in btns if int(b.get("funId", 0)) not in (263, 265, 266, 267)]
                            if len(new_btns) != len(btns):
                                btns = new_btns
                                changed = True
                            for fid in (BOM_FUNCTION_ID, 264, 269):
                                if not any(int(b.get("funId", 0)) == fid for b in btns):
                                    btns.append({"funId": fid, "btnStr": "1"})
                                    changed = True
                            btn_raw = json.dumps(btns, ensure_ascii=False)
                    except Exception:
                        pass
                if changed:
                    cur.execute(
                        "UPDATE jsh_user_business SET value = %s, btn_str = %s WHERE id = %s",
                        (val, btn_raw, rr["id"]),
                    )
            # 账号及本机级规范：所有数据表均确保具备 create_time / update_time / create_user / update_user / is_valid 字段
            all_bom_tables = (
                "cs_erp_bom", "cs_erp_bom_item", "cs_erp_bom_version",
                "cs_erp_bom_material",
                "cs_erp_bom_supplier_quote", "cs_erp_bom_quote_history",
                "cs_erp_production_plan", "cs_erp_production_plan_item",
            )
            for bt in all_bom_tables:
                for col_n, col_def in (
                    ("create_time", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"),
                    ("update_time", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
                    ("create_user", "VARCHAR(64) NOT NULL DEFAULT ''"),
                    ("update_user", "VARCHAR(64) NOT NULL DEFAULT ''"),
                    ("is_valid", "TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效'"),
                ):
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
                        """,
                        (bt, col_n),
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                        cur.execute(f"ALTER TABLE `{bt}` ADD COLUMN `{col_n}` {col_def}")

            # 账号级规范：为当前数据库（jsh_erp）所有业务表幂等补充 is_valid（0有效 1无效）并与 delete_flag 同步
            cur.execute(
                """
                SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE'
                """
            )
            all_db_tables = [r["TABLE_NAME"] for r in (cur.fetchall() or [])]
            for tbl_name in all_db_tables:
                cur.execute(
                    """
                    SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
                      AND COLUMN_NAME IN ('is_valid', 'delete_flag')
                    """,
                    (tbl_name,),
                )
                cols_found = {r["COLUMN_NAME"] for r in (cur.fetchall() or [])}
                if "is_valid" not in cols_found:
                    cur.execute(
                        f"ALTER TABLE `{tbl_name}` ADD COLUMN `is_valid` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否有效：0有效 1无效'"
                    )
                if "delete_flag" in cols_found:
                    cur.execute(
                        f"UPDATE `{tbl_name}` SET `is_valid` = 1 WHERE `delete_flag` = '1' AND `is_valid` = 0"
                    )

            # 单一职责重构：jsh_depot_head 拆分审核状态 status 与下游执行状态 exec_status，并补充采购途径/外部单号/物流字段（幂等）
            for dh_col, dh_ddl in (
                ("exec_status", "TINYINT(1) NOT NULL DEFAULT 0 COMMENT '下游执行状态：0待采购/未执行 1采购中/部分执行 2已入库/已完成 3已发货 4部分入库' AFTER `status`"),
                ("purchase_channel", "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '购买途径：SUPPLIER供应商直采 ECOMMERCE电商平台采购'"),
                ("purchase_platform", "VARCHAR(64) NOT NULL DEFAULT '' COMMENT '采购平台/渠道名称（如立创商城/1688/淘宝/京东等）'"),
                ("external_order_no", "VARCHAR(128) NOT NULL DEFAULT '' COMMENT '外部采购订单号（电商订单号/供应商合同号）'"),
                ("express_company", "VARCHAR(64) NOT NULL DEFAULT '' COMMENT '物流/快递公司'"),
                ("tracking_no", "VARCHAR(128) NOT NULL DEFAULT '' COMMENT '快递单号/运单号'"),
                ("delivery_method", "VARCHAR(32) NOT NULL DEFAULT 'EXPRESS' COMMENT '配送方式：EXPRESS快递物流 SELF_DELIVERY供应商送货上门'"),
                ("update_time", "TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间' AFTER `create_time`"),
            ):
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_depot_head' AND COLUMN_NAME = %s
                    """,
                    (dh_col,),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(f"ALTER TABLE `jsh_depot_head` ADD COLUMN `{dh_col}` {dh_ddl}")
            cur.execute("UPDATE `jsh_depot_head` SET `exec_status` = 2, `status` = '1' WHERE `status` = '2'")
            cur.execute("UPDATE `jsh_depot_head` SET `exec_status` = 1, `status` = '1' WHERE `status` = '3'")

            # 扩展 jsh_platform_config.platform_value 为 TEXT 并幂等预置「采购平台」「物流/快递公司」字典
            cur.execute("ALTER TABLE `jsh_platform_config` MODIFY COLUMN `platform_value` TEXT COMMENT '值'")
            for p_key, p_info, p_val in (
                ("purchase_platform_list", "采购平台", "立创商城,1688,淘宝,京东,拼多多,华秋商城,云汉芯城,得捷电子,贸泽电子"),
                ("express_company_list", "物流/快递公司", "顺丰速运,京东物流,中通快递,圆通速递,申通快递,韵达速递,极兔速递,德邦物流,跨越速运,EMS"),
            ):
                cur.execute("SELECT COUNT(*) AS cnt FROM `jsh_platform_config` WHERE `platform_key` = %s", (p_key,))
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        "INSERT INTO `jsh_platform_config` (`platform_key`, `platform_key_info`, `platform_value`, `is_valid`) VALUES (%s, %s, %s, 0)",
                        (p_key, p_info, p_val),
                    )

            # 账号级规范：为所有 cs_erp_* 自定义表与字段幂等补齐中文 COMMENT
            _apply_cs_erp_chinese_comments(cur)

            # 移除无用的 source_type 列（幂等）
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'cs_erp_bom' AND COLUMN_NAME = 'source_type'
                """
            )
            if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                cur.execute("ALTER TABLE `cs_erp_bom` DROP COLUMN `source_type`")

            # 彻底移除独立造轮子的旧采购/备料/库存流水表及冗余库存字段（统一接入 jshERP 原生请购单/采购单/入库/退货/调拨与 jsh_material_current_stock）
            cur.execute("DROP TABLE IF EXISTS `cs_erp_bom_prep_item`")
            cur.execute("DROP TABLE IF EXISTS `cs_erp_bom_prep_order`")
            cur.execute("DROP TABLE IF EXISTS `cs_erp_bom_stock_log`")
            cur.execute("DROP TABLE IF EXISTS `cs_erp_bom_price_book`")
            cur.execute("DROP TABLE IF EXISTS `cs_erp_bom_material_alias`")
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'cs_erp_bom_quote_history' AND COLUMN_NAME = 'delta_amount'
                """
            )
            if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                cur.execute("ALTER TABLE `cs_erp_bom_quote_history` DROP COLUMN `delta_amount`")
            for legacy_col in ("factory_stock", "smt_stock"):
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'cs_erp_bom_material' AND COLUMN_NAME = %s
                    """,
                    (legacy_col,),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                    cur.execute(f"ALTER TABLE `cs_erp_bom_material` DROP COLUMN `{legacy_col}`")

            # 幂等清理 7 张 cs_erp_* 表的 12 个旧版冗余审计字段（先零丢失回填至标准列，再安全删除旧列）
            legacy_audit_cleanup = (
                ("cs_erp_bom", "updated_by", "update_user", False),
                ("cs_erp_bom", "created_at", "create_time", True),
                ("cs_erp_bom", "updated_at", "update_time", True),
                ("cs_erp_bom_material", "updated_at", "update_time", True),
                ("cs_erp_bom_supplier_quote", "updated_at", "update_time", True),
                ("cs_erp_bom_version", "created_by", "create_user", False),
                ("cs_erp_bom_version", "created_at", "create_time", True),
                ("cs_erp_bom_quote_history", "recorded_by", "create_user", False),
                ("cs_erp_bom_quote_history", "recorded_at", "create_time", True),
            )
            for l_tbl, l_col, std_col, is_ts in legacy_audit_cleanup:
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
                    """,
                    (l_tbl, l_col),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    continue
                if is_ts:
                    cur.execute(f"UPDATE `{l_tbl}` SET `{std_col}` = `{l_col}` WHERE `{l_col}` IS NOT NULL")
                else:
                    cur.execute(
                        f"UPDATE `{l_tbl}` SET `{std_col}` = `{l_col}` "
                        f"WHERE (`{std_col}` = '' OR `{std_col}` IS NULL) AND `{l_col}` IS NOT NULL AND `{l_col}` != ''"
                    )
                if l_tbl == "cs_erp_bom_quote_history" and l_col == "recorded_at":
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.STATISTICS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'cs_erp_bom_quote_history'
                          AND INDEX_NAME = 'idx_qh_tenant_time' AND COLUMN_NAME = 'recorded_at'
                        """
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                        cur.execute("ALTER TABLE `cs_erp_bom_quote_history` DROP INDEX `idx_qh_tenant_time`")
                cur.execute(f"ALTER TABLE `{l_tbl}` DROP COLUMN `{l_col}`")
                if l_tbl == "cs_erp_bom_quote_history" and l_col == "recorded_at":
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.STATISTICS
                        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'cs_erp_bom_quote_history'
                          AND INDEX_NAME = 'idx_qh_tenant_time'
                        """
                    )
                    if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                        cur.execute("ALTER TABLE `cs_erp_bom_quote_history` ADD INDEX `idx_qh_tenant_time` (`tenant_id`, `create_time`)")

            # 关闭默认负库存开关（防止库存不足仍被出库/下单导致负库存）
            cur.execute("UPDATE `jsh_system_config` SET `minus_stock_flag` = '0' WHERE ifnull(`delete_flag`, '0') != '1'")

            # jsh_depot_head / jsh_account_head 新增审核意见/不通过原因字段（幂等）
            for audit_tbl in ("jsh_depot_head", "jsh_account_head"):
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = 'audit_remark'
                    """,
                    (audit_tbl,),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                    cur.execute(
                        f"""
                        ALTER TABLE `{audit_tbl}`
                        ADD COLUMN `audit_remark` VARCHAR(500) NOT NULL DEFAULT ''
                        COMMENT '审核意见/不通过原因'
                        """
                    )

            # jsh_depot 新增仓库类型字段（RAW原材料仓 / FINISHED成品仓 / PLATFORM第三方平台仓 / GENERAL通用仓）
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_depot' AND COLUMN_NAME = 'depot_type'
                """
            )
            if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                cur.execute(
                    """
                    ALTER TABLE `jsh_depot`
                    ADD COLUMN `depot_type` VARCHAR(16) NOT NULL DEFAULT 'GENERAL'
                    COMMENT '仓库类型：RAW原材料仓 SEMI半成品仓 FINISHED成品仓 PLATFORM第三方平台仓 GENERAL通用仓'
                    """
                )
            cur.execute(
                """
                UPDATE `jsh_depot`
                SET depot_type = 'PLATFORM'
                WHERE depot_type = 'GENERAL'
                  AND (name LIKE '%托管仓%' OR name LIKE '%速卖通%' OR name LIKE '%第三方%')
                """
            )
            cur.execute("UPDATE `jsh_depot` SET name = '原材料仓', depot_type = 'RAW' WHERE name = '仓库1'")
            cur.execute("UPDATE `jsh_depot` SET name = '成品仓', depot_type = 'FINISHED' WHERE name = '仓库2'")
            cur.execute("UPDATE `jsh_depot` SET name = '通用仓', depot_type = 'GENERAL' WHERE name = '仓库3'")

            # jsh_material 新增物料类型字段（PRODUCT成品 / MATERIAL原材料 / SEMI半成品），幂等迁移并回填
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_material' AND COLUMN_NAME = 'material_type'
                """
            )
            if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                cur.execute(
                    """
                    ALTER TABLE `jsh_material`
                    ADD COLUMN `material_type` VARCHAR(16) NOT NULL DEFAULT 'PRODUCT'
                    COMMENT '物料类型：PRODUCT成品 MATERIAL原材料 SEMI半成品'
                    """
                )
            cur.execute(
                """
                UPDATE `jsh_material` m
                SET m.material_type = 'MATERIAL'
                WHERE m.material_type = 'PRODUCT'
                  AND (
                    m.category_id IN (SELECT id FROM jsh_material_category WHERE serial_no = 'BOMMAT' OR name = 'BOM原材料')
                    OR m.id IN (SELECT erp_material_id FROM cs_erp_bom_material WHERE erp_material_id IS NOT NULL)
                  )
                """
            )

            # 为 jsh_material 幂等补充 default_supplier_id（默认供应商ID）并回填物料中心已有默认供应商
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jsh_material' AND COLUMN_NAME = 'default_supplier_id'
                """
            )
            if int((cur.fetchone() or {}).get("cnt") or 0) == 0:
                cur.execute(
                    """
                    ALTER TABLE `jsh_material`
                    ADD COLUMN `default_supplier_id` BIGINT(20) DEFAULT NULL
                    COMMENT '默认供应商ID（关联jsh_supplier.id）'
                    """
                )
            cur.execute(
                """
                UPDATE `jsh_material` m
                JOIN `cs_erp_bom_material` bm ON bm.erp_material_id = m.id
                JOIN `jsh_supplier` s ON s.supplier = bm.default_supplier
                  AND s.type = '供应商' AND IFNULL(s.delete_flag, '0') != '1'
                SET m.default_supplier_id = s.id
                WHERE m.default_supplier_id IS NULL
                  AND bm.default_supplier IS NOT NULL AND bm.default_supplier != ''
                """
            )
            # 幂等归并历史因重复导入BOM产生的 "随表(...)" 重复假报价（每个物料仅保留首选/最早1条，其余逻辑失效）
            cur.execute(
                """
                UPDATE `cs_erp_bom_supplier_quote` q
                JOIN (
                    SELECT material_id, tenant_id,
                           COALESCE(
                             MAX(CASE WHEN is_preferred = 1 THEN id END),
                             MIN(id)
                           ) AS keep_id
                    FROM `cs_erp_bom_supplier_quote`
                    WHERE is_valid = 0 AND brand LIKE '随表(%%'
                    GROUP BY material_id, tenant_id
                    HAVING COUNT(*) > 1
                ) dup ON dup.material_id = q.material_id AND dup.tenant_id = q.tenant_id
                SET q.is_valid = 1, q.is_active = 0
                WHERE q.is_valid = 0 AND q.brand LIKE '随表(%%' AND q.id != dup.keep_id
                """
            )

            # 安全移除无用的 category_type 列（先保底将专属项名称归位，再删列，幂等安全）
            for tbl_drop in ("cs_erp_bom_item", "cs_erp_bom_material"):
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = 'category_type'
                    """,
                    (tbl_drop,),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                    if tbl_drop == "cs_erp_bom_item":
                        cur.execute(
                            """
                            UPDATE cs_erp_bom_item
                            SET item_scope = 'EXCLUSIVE', master_material_id = NULL,
                                part_name = CASE WHEN COALESCE(part_name, '') = '' THEN COALESCE(NULLIF(spec, ''), category_type) ELSE part_name END
                            WHERE COALESCE(item_scope, 'SHARED') = 'EXCLUSIVE'
                               OR category_type IN ('加工制费', '包装辅料', '人工费用', '人工制费', '结构包材', 'PCB制造', 'PCB', '外壳', '包装', '说明书', '贴片', '人工', '耗材')
                            """
                        )
                    cur.execute(f"ALTER TABLE `{tbl_drop}` DROP COLUMN `category_type`")

            # 仅纯人工/耗材/贴片等加工费用不入物料库；实物类本品专属（PCB/外壳/包装/说明书等）按「BOM名称-物料名称」独立入库
            cur.execute(
                """
                UPDATE cs_erp_bom_item
                SET item_scope = 'EXCLUSIVE', master_material_id = NULL
                WHERE (part_name LIKE '%人工%' OR part_name LIKE '%耗材%' OR part_name LIKE '%贴片%')
                  AND is_valid = 0
                """
            )
            cur.execute(
                """
                UPDATE cs_erp_bom_material m
                LEFT JOIN cs_erp_bom_item i ON i.master_material_id = m.id AND i.is_valid = 0
                SET m.is_valid = 1
                WHERE m.is_valid = 0 AND i.id IS NULL
                  AND (m.part_name LIKE '%人工%' OR m.part_name LIKE '%耗材%' OR m.part_name LIKE '%贴片%')
                """
            )
            _backfill_master_materials(cur)
            _sync_all_bom_materials_to_erp(cur)
        conn.commit()


def _read_csv_rows(raw_bytes: bytes) -> List[List[str]]:
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        text = raw_bytes.decode("utf-8", errors="ignore")
    reader = csv.reader(io.StringIO(text))
    return [[_clean_str(cell) for cell in row] for row in reader]


def _read_excel_sheets(raw_bytes: bytes) -> List[Tuple[str, List[List[str]]]]:
    sheets: List[Tuple[str, List[List[str]]]] = []
    with pd.ExcelFile(io.BytesIO(raw_bytes)) as xl:
        for name in xl.sheet_names:
            df = pd.read_excel(xl, sheet_name=name, header=None, dtype=str)
            rows = [[_clean_str(v) for v in row] for row in df.values.tolist()]
            sheets.append((str(name), rows))
    return sheets


def _detect_jlc_header(row: List[str]) -> Optional[Dict[str, int]]:
    """识别嘉立创配单预报价表第二行表头（存在重复列名 型号/封装 与 配单C编号/单套用量）。"""
    norm = [re.sub(r"[\*＊\s]", "", c) for c in row]
    if not ("单套用量" in norm and ("配单c编号" in [x.lower() for x in norm] or "配单C编号" in norm or "预报价" in "".join(norm) or "需求用量" in norm)):
        return None
    col_map: Dict[str, int] = {}
    model_cols = [i for i, x in enumerate(norm) if x == "型号"]
    pkg_cols = [i for i, x in enumerate(norm) if x == "封装"]
    if model_cols:
        col_map["raw_model"] = model_cols[0]
        if len(model_cols) > 1:
            col_map["mpn"] = model_cols[1]
    if pkg_cols:
        col_map["raw_pkg"] = pkg_cols[0]
        if len(pkg_cols) > 1:
            col_map["rec_pkg"] = pkg_cols[1]

    single_aliases = {
        "seq_no": ("序号",),
        "unit_qty": ("单套用量", "单机用量", "用量"),
        "designator": ("位号", "PCB位号"),
        "match_result": ("匹配结果",),
        "goods_name": ("商品名称",),
        "brand": ("品牌",),
        "category_raw": ("类目",),
        "lcsc_code": ("配单C编号", "C编号", "立创编号"),
        "source_channel": ("渠道来源", "来源"),
        "batch_req_qty": ("需求用量",),
        "unit_price": ("单价",),
        "batch_subtotal": ("小计", "金额"),
    }
    for idx, cell in enumerate(norm):
        for field, keys in single_aliases.items():
            if cell in keys and field not in col_map:
                col_map[field] = idx
                break
    return col_map if ("unit_qty" in col_map and "unit_price" in col_map) else None


def _detect_standard_or_comprehensive_header(row: List[str]) -> Optional[Tuple[str, Dict[str, int]]]:
    """识别标准导入模板或自研整机综合 BOM 表头。"""
    norm = []
    for c in row:
        s = re.sub(r"[\*＊]", "", c).strip()
        s = re.sub(r"[\(（\[].*?[\)）\]]", "", s).strip()
        norm.append(s)

    norm_low = [c.lower() for c in norm]
    has_name_or_spec = any(
        c in ("物料名称", "名称", "规格", "规格型号", "型号", "comment型号", "comment", "part", "partname", "description")
        for c in norm_low
    )
    has_price = any(c in ("单价", "含税单价", "总价", "小计", "成本单价", "price", "unit price") for c in norm_low)
    has_bom_struct = any(
        c in (
            "位号", "designator位号", "designator", "pcb位号", "器件位号", "工位", "备注/位置",
            "footprint封装", "footprint", "pcb封装", "封装",
            "单套用量", "用量", "单机用量", "数量", "qty", "quantity",
            "物料编码", "料号", "元件编号", "c编号", "品牌", "供应商",
        )
        for c in norm_low
    )
    if not (has_name_or_spec and (has_price or has_bom_struct)):
        return None

    col_map: Dict[str, int] = {}
    aliases = {
        "seq_no": ("序号", "行号", "no", "item", "#"),
        "part_name": ("物料名称", "名称", "类别", "品名", "器件名称", "part", "partname"),
        "spec": ("规格型号", "规格", "封装规格", "型号", "comment型号", "comment", "description"),
        "footprint": ("footprint封装", "footprint", "pcb封装", "封装"),
        "lcsc_code": ("物料编码/料号", "物料编码/c编号", "物料编码", "c编号", "配单c编号", "元件编号", "嘉立创元件编号", "供应商编码", "料号", "编码"),
        "designator": ("位号", "designator位号", "designator", "pcb位号", "器件位号", "工位", "备注/位置"),
        "unit": ("单位",),
        "unit_qty": ("单套用量", "用量", "单机用量", "数量", "qty", "quantity"),
        "pack_qty": ("最小包装", "最小包装量", "每盘数量", "包装数量", "mpq"),
        "loss_rate": ("损耗率%", "损耗率", "损耗"),
        "unit_price": ("含税单价", "单价", "成本单价", "price", "unit price"),
        "tax_excl_unit_price": ("不含税单价", "未税单价", "税前单价", "不含税价", "未税价"),
        "supply_flag": ("计价状态", "贴片/供料标记", "供料标记", "贴片标记", "状态"),
        "total_price": ("总价", "小计", "成本总价", "金额"),
        "brand": ("品牌", "厂牌", "厂家", "制造商", "品牌/厂家", "brand"),
        "mpn": ("原厂型号", "厂商型号", "替代型号", "mpn"),
        "source_channel": ("供应商", "渠道", "渠道来源", "供应商名称", "供货商"),
        "remark": ("说明", "备注"),
    }
    for idx, cell in enumerate(norm_low):
        if not cell:
            continue
        for field, keys in aliases.items():
            if cell in keys and field not in col_map:
                col_map[field] = idx
                break

    fmt = "STANDARD" if ("supply_flag" in col_map or "loss_rate" in col_map or "footprint" in col_map or "pack_qty" in col_map) else "COMPREHENSIVE"
    return fmt, col_map


def _is_summary_row(raw_row: List[str], part_name: str, spec: str, seq_no: str, unit_price: float, qty: float, total_price: float) -> bool:
    joined = "".join(c.strip().lower() for c in raw_row if c)
    if not joined:
        return True
    p_clean = (part_name or "").strip().lower()
    s_clean = (spec or "").strip().lower()
    seq_clean = (seq_no or "").strip().lower()
    label_text = (p_clean + s_clean + seq_clean).strip()
    summary_words = ("合计", "总计", "总成本", "小计", "total", "sum", "subtotal")
    if label_text in summary_words:
        return True
    # 若任一列出现明显的合计/总计关键字，且名称或规格为空，判定为汇总行
    if (not p_clean or not s_clean) and any(
        (c or "").strip().lower() in summary_words or any((c or "").strip().lower().startswith(w) for w in ("合计", "总计", "总成本", "小计", "total"))
        for c in raw_row
    ):
        return True
    # 物料名称与规格同时为空时，不可能是合法的 BOM 物料明细行（常见于表尾无标签合计行，如：用量=135、单价=25.139538）
    if not p_clean and not s_clean:
        return True
    return False


def compute_item_and_summary(
    items: List[Dict[str, Any]],
    calc_mode: str = "unit",
    batch_qty: float = 1.0,
) -> Dict[str, Any]:
    """统一计算明细行成本、通用/本品专属费用构成、未定价数目及单套 BOM 成本。"""
    mode = "batch" if str(calc_mode).lower() == "batch" else "unit"
    safe_batch_qty = max(float(batch_qty or 1.0), 1.0)

    bucket_sums = {"electronics_cost": 0.0, "pcb_mfg_cost": 0.0, "packaging_cost": 0.0, "labor_other_cost": 0.0}
    dynamic_cats: Dict[str, float] = {}
    unresolved = 0
    out_items: List[Dict[str, Any]] = []

    for it in items:
        row = dict(it)
        status = str(row.get("supply_status") or "NORMAL").upper()
        if status not in SUPPLY_STATUSES:
            status = "NORMAL"

        unit_qty = float(row.get("unit_qty") or 0.0)
        loss_rate = float(row.get("loss_rate") or 0.0)
        unit_price = float(row.get("unit_price") or 0.0)
        tax_excl_unit_price = float(row.get("tax_excl_unit_price") or 0.0)
        eff_unit_price = unit_price if unit_price > 0 else tax_excl_unit_price
        batch_subtotal = float(row.get("batch_subtotal") or 0.0)

        if status == "DNP":
            line_cost = 0.0
        elif eff_unit_price <= 0 and batch_subtotal <= 0:
            if status == "MISSING_PRICE":
                unresolved += 1
            line_cost = 0.0
        else:
            if status == "MISSING_PRICE":
                status = "MANUAL_PRICE"
            if mode == "batch" and batch_subtotal > 0:
                line_cost = round(batch_subtotal / safe_batch_qty, 6)
            else:
                if eff_unit_price > 0:
                    eff_qty = unit_qty if unit_qty > 0 else 1.0
                    line_cost = round(eff_qty * (1.0 + loss_rate / 100.0) * eff_unit_price, 6)
                else:
                    line_cost = round(batch_subtotal / safe_batch_qty, 6)

        scope = _infer_item_scope(row.get("part_name", ""), row.get("spec", ""), explicit_scope=row.get("item_scope"))
        scope_label = "本品专属成本" if scope == "EXCLUSIVE" else "通用物料"
        b_key = "labor_other_cost" if scope == "EXCLUSIVE" else "electronics_cost"

        row["item_scope"] = scope
        row["supply_status"] = status
        row["tax_excl_unit_price"] = round(tax_excl_unit_price, 6)
        row["line_cost"] = line_cost
        bucket_sums[b_key] += line_cost
        dynamic_cats[scope_label] = dynamic_cats.get(scope_label, 0.0) + line_cost
        out_items.append(row)

    shared_cost = round(sum(float(x.get("line_cost") or 0.0) for x in out_items if x.get("item_scope") != "EXCLUSIVE"), 6)
    exclusive_cost = round(sum(float(x.get("line_cost") or 0.0) for x in out_items if x.get("item_scope") == "EXCLUSIVE"), 6)
    total_cost = round(sum(bucket_sums.values()), 6)
    breakdown = [
        {
            "category": k,
            "cost": round(v, 6),
            "pct": round((v / total_cost) * 100.0, 1) if total_cost > 0 else 0.0,
        }
        for k, v in dynamic_cats.items()
    ]
    return {
        "items": out_items,
        "item_count": len(out_items),
        "electronics_cost": round(bucket_sums["electronics_cost"], 6),
        "pcb_mfg_cost": round(bucket_sums["pcb_mfg_cost"], 6),
        "packaging_cost": round(bucket_sums["packaging_cost"], 6),
        "labor_other_cost": round(bucket_sums["labor_other_cost"], 6),
        "category_breakdown": breakdown,
        "shared_cost": shared_cost,
        "exclusive_cost": exclusive_cost,
        "total_cost": total_cost,
        "unresolved_count": unresolved,
        "calc_mode": mode,
        "batch_qty": safe_batch_qty,
    }


def _compute_effective_quote_price(raw_price: float, tax_included: bool = True, tax_rate_pct: float = 13.0) -> float:
    p = max(0.0, float(raw_price or 0.0))
    if tax_included:
        return round(p, 6)
    rate = max(0.0, float(tax_rate_pct or 0.0))
    return round(p * (1.0 + rate / 100.0), 6)


_STATUS_NOISE_TOKENS = {"现货", "正常贴装", "正常使用", "自采补价", "手工补价", "NORMAL", "MANUAL_PRICE", "DNP", "不计入", "不贴", "客供", "BOM导入默认"}


def _record_quote_history(
    cur,
    tenant_id: int,
    material_id: int,
    quote_id: int,
    brand: str,
    supplier_name: str,
    old_price: float,
    new_price: float,
    source_bom_name: str = "",
    operator_name: str = "",
) -> None:
    """幂等记录同品牌报价随时间推移的涨跌轨迹。"""
    if new_price <= 0:
        return
    cur.execute(
        "SELECT new_price FROM cs_erp_bom_quote_history WHERE quote_id = %s ORDER BY id DESC LIMIT 1",
        (quote_id,),
    )
    last_row = cur.fetchone()
    if last_row and abs(float(last_row.get("new_price") or 0.0) - new_price) <= 1e-6:
        return
    delta_amt = round(new_price - old_price, 6) if old_price > 0 else 0.0
    delta_pct = round((delta_amt / old_price) * 100.0, 2) if old_price > 0 else 0.0
    cur.execute(
        """
        INSERT INTO cs_erp_bom_quote_history (
          tenant_id, material_id, quote_id, brand, supplier_name,
          old_price, new_price, delta_pct, source_bom_name, create_user
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            tenant_id,
            material_id,
            quote_id,
            (brand or "")[:120],
            (supplier_name or "")[:120],
            round(old_price, 6),
            round(new_price, 6),
            delta_pct,
            (source_bom_name or "")[:200],
            (operator_name or "")[:64],
        ),
    )


def _upsert_bom_brand_quote(
    cur,
    tenant_id: int,
    mat_id: int,
    it: Dict[str, Any],
    bom_name: str = "",
    default_supplier: str = "",
    from_backfill: bool = False,
) -> None:
    """根据导入BOM的品牌/来源自动沉淀或更新对应品牌报价行（相同物料不同品牌自动分档，同品牌价格变化自动记录涨跌历史）。"""
    price = float(it.get("unit_price") or 0.0)
    status = str(it.get("supply_status") or "NORMAL").upper()
    if price <= 0 or status == "DNP":
        return

    raw_brand = _clean_str(it.get("brand"))[:120]
    raw_channel = _clean_str(it.get("source_channel"))[:120]
    if raw_channel in _STATUS_NOISE_TOKENS:
        raw_channel = ""
    bname = _clean_str(bom_name)[:60]
    def_sup = _clean_str(default_supplier)[:120]
    if def_sup in _STATUS_NOISE_TOKENS:
        def_sup = ""

    brand_label = raw_brand or raw_channel
    sup_label = raw_channel or def_sup or raw_brand or "BOM导入默认"
    alt_mpn = _clean_str(it.get("mpn"))[:120]
    vendor_sku = _clean_str(it.get("lcsc_code"))[:64]
    remark_txt = (f"自动沉淀自BOM：{bname}" if bname else "BOM导入自动沉淀")[:255]

    cur.execute(
        """
        SELECT id, supplier_name, brand, effective_unit_price, prev_price, price_change_pct, is_preferred
        FROM cs_erp_bom_supplier_quote
        WHERE tenant_id = %s AND material_id = %s AND is_valid = 0
        ORDER BY is_preferred DESC, id ASC
        """,
        (tenant_id, mat_id),
    )
    existing_quotes = cur.fetchall() or []

    # BOM 行既无真实品牌也无真实供应商时：不按 BOM 名称伪造新报价行，直接复用现有首选报价并记录价格走势
    if not raw_brand and not raw_channel and existing_quotes:
        pref_q = existing_quotes[0]
        qid = int(pref_q["id"])
        old_p = float(pref_q.get("effective_unit_price") or 0.0)
        q_brand = _clean_str(pref_q.get("brand"))
        q_sup = _clean_str(pref_q.get("supplier_name")) or sup_label
        if not from_backfill and abs(price - old_p) > 1e-6:
            _record_quote_history(cur, tenant_id, mat_id, qid, q_brand or q_sup, q_sup, old_p, price, bname)
        else:
            _record_quote_history(cur, tenant_id, mat_id, qid, q_brand or q_sup, q_sup, 0.0, price, bname)
        return

    matched_q = None
    for eq in existing_quotes:
        eb = _clean_str(eq.get("brand"))
        es = _clean_str(eq.get("supplier_name"))
        if eb == brand_label and es == sup_label:
            matched_q = eq
            break
        if raw_brand and eb == raw_brand:
            matched_q = eq
            break

    if matched_q:
        qid = int(matched_q["id"])
        old_p = float(matched_q.get("effective_unit_price") or 0.0)
        if from_backfill:
            _record_quote_history(cur, tenant_id, mat_id, qid, brand_label, sup_label, 0.0, old_p if old_p > 0 else price, bname)
            return
        if abs(price - old_p) > 1e-6:
            delta_pct = round(((price - old_p) / old_p) * 100.0, 2) if old_p > 0 else 0.0
            cur.execute(
                """
                UPDATE cs_erp_bom_supplier_quote
                SET prev_price=%s, price_change_pct=%s, raw_price=%s, effective_unit_price=%s,
                    alt_mpn=COALESCE(NULLIF(%s,''), alt_mpn),
                    vendor_sku=COALESCE(NULLIF(%s,''), vendor_sku),
                    last_bom_name=%s, remark=%s
                WHERE id=%s
                """,
                (old_p, delta_pct, price, price, alt_mpn, vendor_sku, bname[:200], remark_txt, qid),
            )
            _record_quote_history(cur, tenant_id, mat_id, qid, brand_label, sup_label, old_p, price, bname)
            if int(matched_q.get("is_preferred") or 0) == 1:
                cur.execute("UPDATE cs_erp_bom_material SET std_price = %s WHERE id = %s AND tenant_id = %s", (price, mat_id, tenant_id))
        else:
            cur.execute(
                """
                UPDATE cs_erp_bom_supplier_quote
                SET alt_mpn=COALESCE(NULLIF(%s,''), alt_mpn),
                    vendor_sku=COALESCE(NULLIF(%s,''), vendor_sku),
                    last_bom_name=COALESCE(NULLIF(%s,''), last_bom_name)
                WHERE id=%s
                """,
                (alt_mpn, vendor_sku, bname[:200], qid),
            )
            _record_quote_history(cur, tenant_id, mat_id, qid, brand_label, sup_label, 0.0, price, bname)
        return

    is_first = len(existing_quotes) == 0
    cur.execute(
        """
        INSERT INTO cs_erp_bom_supplier_quote (
          tenant_id, material_id, supplier_name, brand, alt_mpn, vendor_sku,
          moq, raw_price, tax_included, tax_rate_pct, effective_unit_price,
          prev_price, price_change_pct, last_bom_name,
          lead_time_days, valid_until, is_preferred, is_active, remark
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,13.00,%s,0,0,%s,1,'',%s,1,%s)
        """,
        (
            tenant_id,
            mat_id,
            sup_label[:120],
            brand_label[:120],
            alt_mpn,
            vendor_sku,
            1.0,
            price,
            price,
            bname[:200],
            1 if is_first else 0,
            remark_txt,
        ),
    )
    new_qid = int(cur.lastrowid)
    _record_quote_history(cur, tenant_id, mat_id, new_qid, brand_label, sup_label, 0.0, price, bname)
    if is_first:
        cur.execute(
            "UPDATE cs_erp_bom_material SET std_price = %s, preferred_quote_id = %s WHERE id = %s AND COALESCE(std_price, 0) <= 0",
            (price, new_qid, mat_id),
        )
        cur.execute("UPDATE cs_erp_bom_material SET preferred_quote_id = COALESCE(preferred_quote_id, %s) WHERE id = %s", (new_qid, mat_id))


def _resolve_master_material_id(
    cur,
    tenant_id: int,
    it: Dict[str, Any],
    create_if_missing: bool = True,
    default_supplier: str = "",
    bom_name: str = "",
) -> Optional[int]:
    """按 显式ID -> 标准指纹/同规格匹配 解析并关联物料主库 ID。
    - 通用物料(SHARED)：跨 BOM 合并共享同一物料主档；
    - 本品专属(EXCLUSIVE)：按 BOM 严格隔离，不跨 BOM 合并，物料名称自动命名为「BOM名称-物料名称」。
    """
    item_scope = str(it.get("item_scope") or "SHARED").upper()
    is_exclusive = item_scope == "EXCLUSIVE"
    bom_prefix = _clean_str(bom_name)
    excl_key_prefix = f"excl::{_normalize_spec_text(bom_prefix)}::" if (is_exclusive and bom_prefix) else ""

    explicit_id = it.get("master_material_id")
    if explicit_id:
        cur.execute(
            "SELECT id, match_key FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s AND is_valid = 0",
            (int(explicit_id), tenant_id),
        )
        ex_row = cur.fetchone()
        if ex_row:
            ex_mk = str(ex_row.get("match_key") or "")
            # 本品专属必须归属当前 BOM 的独立专属 key，防止复用旧的跨 BOM 合并主档
            if (not excl_key_prefix) or ex_mk.startswith(excl_key_prefix):
                mid = int(explicit_id)
                _upsert_bom_brand_quote(cur, tenant_id, mid, it, bom_name=bom_name, default_supplier=default_supplier)
                return mid

    raw_part = _clean_str(it.get("part_name"))
    raw_spec = _clean_str(it.get("spec"))
    base_key = _normalize_match_key(raw_spec, it.get("mpn", ""), it.get("lcsc_code", ""), raw_part)
    if not base_key:
        return None

    if excl_key_prefix:
        key = f"{excl_key_prefix}{base_key}"[:255]
        search_keys = [key]
    else:
        key = base_key[:255]
        spec_key = _normalize_match_key(raw_spec, it.get("mpn", ""), "", raw_part) if len(_normalize_spec_text(raw_spec)) >= 3 else ""
        search_keys = [key] + ([spec_key] if spec_key and spec_key != key else [])

    ph_k = ",".join(["%s"] * len(search_keys))
    cur.execute(
        f"SELECT id, match_key, std_price, is_valid FROM cs_erp_bom_material WHERE tenant_id = %s AND match_key IN ({ph_k})",
        [tenant_id, *search_keys],
    )
    mat_rows = cur.fetchall() or []
    if mat_rows:
        mat_row = next((r for r in mat_rows if r["match_key"] == key), mat_rows[0])
        mat_id = int(mat_row["id"])
        if int(mat_row.get("is_valid") or 0) != 0:
            cur.execute("UPDATE cs_erp_bom_material SET is_valid = 0 WHERE id = %s", (mat_id,))
        price = float(it.get("unit_price") or 0.0)
        if price > 0 and float(mat_row.get("std_price") or 0.0) <= 0:
            cur.execute("UPDATE cs_erp_bom_material SET std_price = %s WHERE id = %s", (price, mat_id))
        _upsert_bom_brand_quote(cur, tenant_id, mat_id, it, bom_name=bom_name, default_supplier=default_supplier)
        return mat_id

    if not create_if_missing:
        return None

    price = float(it.get("unit_price") or 0.0)
    status = str(it.get("supply_status") or "NORMAL").upper()
    std_p = price if (price > 0 and status != "DNP") else 0.0
    pack_qty = max(1.0, float(it.get("pack_qty") or 1.0))

    erp_bar_code = _clean_str(it.get("erp_bar_code"))
    mat_code_init = (_clean_str(it.get("lcsc_code")) or erp_bar_code or "")[:64]

    if is_exclusive and bom_prefix:
        base_name = raw_part or raw_spec or "专属物料"
        final_part_name = base_name if base_name.startswith(bom_prefix) else f"{bom_prefix}-{base_name}"
        final_spec = "" if (not raw_spec or raw_spec == raw_part) else (
            raw_spec if raw_spec.startswith(bom_prefix) else f"{bom_prefix}-{raw_spec}"
        )
    else:
        final_part_name = raw_part
        final_spec = raw_spec

    cur.execute(
        """
        INSERT INTO cs_erp_bom_material (
          tenant_id, material_code, match_key, part_name, spec, footprint, mpn, brand, lcsc_code,
          unit, pack_qty, default_supplier, default_loss_rate, std_price
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            tenant_id,
            mat_code_init,
            key[:255],
            final_part_name[:120],
            final_spec[:255],
            _clean_str(it.get("footprint"))[:120],
            _clean_str(it.get("mpn"))[:120],
            _clean_str(it.get("brand"))[:120],
            _clean_str(it.get("lcsc_code"))[:64],
            _clean_str(it.get("unit") or "PCS")[:32],
            pack_qty,
            _clean_str(it.get("source_channel") or default_supplier)[:120],
            float(it.get("loss_rate") or 0.0),
            std_p,
        ),
    )
    mat_id = int(cur.lastrowid)
    if not mat_code_init:
        cur.execute("UPDATE cs_erp_bom_material SET material_code = %s WHERE id = %s AND material_code = ''", (f"MAT-{mat_id:05d}", mat_id))
    # 若显式传入 erp_bar_code，立即绑定到已有 jsh_material
    if erp_bar_code:
        cur.execute(
            """
            SELECT me.material_id FROM jsh_material_extend me
            JOIN jsh_material m ON me.material_id = m.id
            WHERE me.tenant_id = %s AND me.bar_code = %s
              AND COALESCE(me.delete_Flag, '0') != '1' AND COALESCE(m.delete_flag, '0') != '1'
            LIMIT 1
            """,
            (tenant_id, erp_bar_code),
        )
        ex_m = cur.fetchone()
        if ex_m and ex_m.get("material_id"):
            cur.execute("UPDATE cs_erp_bom_material SET erp_material_id = %s WHERE id = %s", (int(ex_m["material_id"]), mat_id))

    _upsert_bom_brand_quote(cur, tenant_id, mat_id, it, bom_name=bom_name, default_supplier=default_supplier)
    return mat_id


def _backfill_master_materials(cur) -> None:
    """将既有 cs_erp_bom_item 幂等归集到统一物料主库，并确保本品专属物料按「BOM名称-物料名称」独立建档不跨 BOM 合并。"""
    cur.execute(
        """
        SELECT i.*, b.tenant_id, b.bom_name
        FROM cs_erp_bom_item i
        JOIN cs_erp_bom b ON i.bom_id = b.id
        WHERE i.is_valid = 0 AND b.is_valid = 0
          AND i.master_material_id IS NULL
          AND COALESCE(i.item_scope, 'SHARED') != 'EXCLUSIVE'
        ORDER BY i.id ASC
        """
    )
    unlinked = cur.fetchall() or []
    for row in unlinked:
        tid = int(row.get("tenant_id") or 63)
        mid = _resolve_master_material_id(cur, tid, row, create_if_missing=True, default_supplier="", bom_name=str(row.get("bom_name") or ""))
        if mid:
            cur.execute("UPDATE cs_erp_bom_item SET master_material_id = %s WHERE id = %s", (mid, int(row["id"])))

    # 将历史被跨 BOM 合并的「本品专属」实物物料自动拆分为各 BOM 独立的「BOM名称-物料名称」主档
    cur.execute(
        """
        SELECT i.*, b.tenant_id, b.bom_name, m.match_key AS cur_match_key
        FROM cs_erp_bom_item i
        JOIN cs_erp_bom b ON i.bom_id = b.id
        LEFT JOIN cs_erp_bom_material m ON m.id = i.master_material_id
        WHERE i.is_valid = 0 AND b.is_valid = 0
          AND COALESCE(i.item_scope, 'SHARED') = 'EXCLUSIVE'
          AND (i.master_material_id IS NULL OR IFNULL(m.match_key, '') NOT LIKE 'excl::%%')
        ORDER BY i.id ASC
        """
    )
    old_excl_mids = set()
    for row in cur.fetchall() or []:
        if _is_exclusive_fee_only(row.get("part_name"), row.get("spec")):
            continue
        tid = int(row.get("tenant_id") or 63)
        old_mid = row.get("master_material_id")
        if old_mid:
            old_excl_mids.add(int(old_mid))
        row_copy = dict(row)
        row_copy["master_material_id"] = None
        new_mid = _resolve_master_material_id(cur, tid, row_copy, create_if_missing=True, default_supplier="", bom_name=str(row.get("bom_name") or ""))
        if new_mid:
            cur.execute("UPDATE cs_erp_bom_item SET master_material_id = %s WHERE id = %s", (new_mid, int(row["id"])))

    # 软失效已被拆空且不再被任何有效 BOM 引用的历史合并专属物料
    if old_excl_mids:
        ph_old = ",".join(["%s"] * len(old_excl_mids))
        cur.execute(
            f"""
            UPDATE cs_erp_bom_material m
            LEFT JOIN cs_erp_bom_item i ON i.master_material_id = m.id AND i.is_valid = 0
            SET m.is_valid = 1
            WHERE m.id IN ({ph_old}) AND m.is_valid = 0 AND i.id IS NULL
            """,
            list(old_excl_mids),
        )

    # Also ensure existing linked BOM items enrich/create brand quotes (and upgrade legacy 'BOM导入默认' placeholders)
    cur.execute(
        """
        SELECT i.*, b.tenant_id, b.bom_name
        FROM cs_erp_bom_item i
        JOIN cs_erp_bom b ON i.bom_id = b.id
        WHERE i.master_material_id IS NOT NULL
          AND i.unit_price > 0
          AND i.supply_status != 'DNP'
        ORDER BY i.id ASC
        """
    )
    for row in cur.fetchall() or []:
        tid = int(row.get("tenant_id") or 63)
        mid = int(row["master_material_id"])
        _upsert_bom_brand_quote(cur, tid, mid, row, bom_name=str(row.get("bom_name") or ""), default_supplier="", from_backfill=True)


def _apply_price_book(tenant_id: int, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """从统一公共物料主库匹配 master_material_id 与默认损耗率。"""
    keys = []
    for it in items:
        k = _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", ""))
        if k:
            keys.append(k)
    if not keys:
        return items

    master_map: Dict[str, Dict[str, Any]] = {}
    with _erp_db() as conn:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(keys))
            cur.execute(
                f"SELECT * FROM cs_erp_bom_material WHERE tenant_id = %s AND match_key IN ({placeholders})",
                [tenant_id, *keys],
            )
            for row in cur.fetchall():
                master_map.setdefault(row["match_key"], row)

    enriched = []
    for it in items:
        row = dict(it)
        k = _normalize_match_key(row.get("spec", ""), row.get("mpn", ""), row.get("lcsc_code", ""), row.get("part_name", ""))
        m_row = master_map.get(k)
        if m_row:
            row["master_material_id"] = int(m_row["id"])
            if float(m_row.get("default_loss_rate") or 0) > 0 and float(row.get("loss_rate") or 0) <= 0:
                row["loss_rate"] = float(m_row["default_loss_rate"])
        if row.get("supply_status") == "MISSING_PRICE" and float(row.get("unit_price") or 0) <= 0:
            row["unit_price"] = 0.0
        enriched.append(row)
    return enriched


def _parse_rows_block(rows: List[List[str]], default_name: str, source_file: str) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    mode: Optional[str] = None
    col_map: Dict[str, int] = {}
    items: List[Dict[str, Any]] = []
    last_part_name = ""
    reported_total: Optional[float] = None
    inferred_batches: List[float] = []

    def get_c(raw: List[str], field: str) -> str:
        idx = col_map.get(field)
        return raw[idx].strip() if idx is not None and idx < len(raw) else ""

    def flush():
        nonlocal items, last_part_name, reported_total, inferred_batches
        if not items:
            last_part_name = ""
            reported_total = None
            inferred_batches = []
            return
        est_batch = 1.0
        if inferred_batches:
            s_b = sorted(inferred_batches)
            est_batch = max(1.0, round(s_b[len(s_b) // 2], 2))
        calc = compute_item_and_summary(items, calc_mode="unit", batch_qty=est_batch)
        idx = len(results) + 1
        name = default_name if idx == 1 else f"{default_name} (#{idx})"
        results.append({
            "bom_name": name,
            "source_file": source_file,
            "reported_total": reported_total,
            **calc,
        })
        items = []
        last_part_name = ""
        reported_total = None
        inferred_batches = []

    for raw in rows:
        if not any(c.strip() for c in raw):
            continue

        jlc_hdr = _detect_jlc_header(raw)
        if jlc_hdr is not None:
            flush()
            mode = "JLC"
            col_map = jlc_hdr
            continue

        std_res = _detect_standard_or_comprehensive_header(raw)
        if std_res is not None:
            flush()
            mode, col_map = std_res
            continue

        if mode is None:
            continue

        if mode == "JLC":
            seq_no = get_c(raw, "seq_no")
            raw_model = get_c(raw, "raw_model")
            raw_pkg = get_c(raw, "raw_pkg")
            unit_qty = _clean_float(get_c(raw, "unit_qty"), 1.0)
            designator = get_c(raw, "designator")
            match_result = get_c(raw, "match_result")
            goods_name = get_c(raw, "goods_name")
            mpn = get_c(raw, "mpn")
            brand = get_c(raw, "brand")
            rec_pkg = get_c(raw, "rec_pkg")
            cat_raw = get_c(raw, "category_raw")
            lcsc_code = get_c(raw, "lcsc_code")
            source_channel = get_c(raw, "source_channel")
            batch_req_qty = _clean_float(get_c(raw, "batch_req_qty"), 0.0)
            unit_price = _clean_float(get_c(raw, "unit_price"), 0.0)
            batch_subtotal = _clean_float(get_c(raw, "batch_subtotal"), 0.0)

            if _is_summary_row(raw, goods_name, raw_model, seq_no, unit_price, unit_qty, batch_subtotal):
                if batch_subtotal > 0:
                    reported_total = batch_subtotal
                continue

            if unit_qty > 0 and batch_req_qty > unit_qty:
                inferred_batches.append(batch_req_qty / unit_qty)

            is_unmatched = ("未匹配" in match_result) or ("不贴" in source_channel and unit_price <= 0)
            status = "MISSING_PRICE" if (is_unmatched or unit_price <= 0) else "NORMAL"
            part_name = cat_raw or goods_name or raw_model
            footprint = (raw_pkg or rec_pkg)[:120]
            spec_text = raw_model or goods_name
            remark = match_result
            if source_channel:
                remark = f"{match_result}/{source_channel}".strip("/")
            if goods_name and goods_name not in spec_text:
                remark = f"{remark} | {goods_name}".strip(" |")

            items.append({
                "seq_no": seq_no,
                "item_scope": _infer_item_scope(part_name, spec_text),
                "part_name": part_name[:120],
                "spec": spec_text[:255],
                "footprint": footprint,
                "mpn": mpn[:120],
                "brand": brand[:120],
                "lcsc_code": lcsc_code[:64],
                "designator": designator,
                "unit": "PCS",
                "unit_qty": unit_qty,
                "pack_qty": 1.0,
                "batch_req_qty": batch_req_qty,
                "loss_rate": 0.0,
                "unit_price": unit_price,
                "tax_excl_unit_price": unit_price,
                "batch_subtotal": batch_subtotal,
                "supply_status": status,
                "source_channel": source_channel[:64],
                "remark": remark[:255],
            })
        else:
            seq_no = get_c(raw, "seq_no")
            part_name = get_c(raw, "part_name")
            spec = get_c(raw, "spec")
            footprint = get_c(raw, "footprint")
            designator = get_c(raw, "designator")
            unit_qty = _clean_float(get_c(raw, "unit_qty"), 0.0)
            pack_qty = max(1.0, _clean_float(get_c(raw, "pack_qty"), 1.0))
            loss_rate = _clean_float(get_c(raw, "loss_rate"), 0.0)
            unit_price = _clean_float(get_c(raw, "unit_price"), 0.0)
            tax_excl_unit_price = _clean_float(get_c(raw, "tax_excl_unit_price"), 0.0)
            raw_total = _clean_float(get_c(raw, "total_price"), 0.0)
            supply_flag = get_c(raw, "supply_flag")
            lcsc_code = get_c(raw, "lcsc_code")
            unit = get_c(raw, "unit") or "PCS"
            brand = get_c(raw, "brand")
            mpn = get_c(raw, "mpn")
            source_channel = get_c(raw, "source_channel")
            if not source_channel and supply_flag and not any(w in supply_flag for w in ("正常", "不计", "补价", "不贴", "待补", "dnp", "DNP")):
                source_channel = supply_flag
            remark = get_c(raw, "remark")

            if _is_summary_row(raw, part_name, spec, seq_no, unit_price, unit_qty, raw_total):
                if raw_total > 0:
                    reported_total = raw_total
                continue

            # Forward-fill merged/blank category name when seq_no exists
            if part_name:
                last_part_name = part_name
            elif seq_no and last_part_name:
                part_name = last_part_name

            if not (part_name or spec or designator) and raw_total <= 0:
                continue

            if unit_qty <= 0 and raw_total > 0 and unit_price > 0:
                unit_qty = round(raw_total / unit_price, 6)
            if unit_price <= 0 and raw_total > 0 and unit_qty > 0:
                unit_price = round(raw_total / unit_qty, 6)
            if unit_price > 0 and tax_excl_unit_price <= 0:
                tax_excl_unit_price = unit_price
            elif tax_excl_unit_price > 0 and unit_price <= 0:
                unit_price = tax_excl_unit_price

            flag_low = supply_flag.lower()
            if "dnp" in flag_low or "不贴" in supply_flag or "不计入" in supply_flag:
                status = "DNP"
            elif "客供" in supply_flag:
                status = "NORMAL"
            elif unit_price <= 0 and tax_excl_unit_price <= 0:
                status = "MISSING_PRICE"
            elif "补价" in supply_flag or "自采" in supply_flag:
                status = "MANUAL_PRICE"
            else:
                status = "NORMAL"

            items.append({
                "seq_no": seq_no,
                "item_scope": _infer_item_scope(part_name, spec),
                "part_name": part_name[:120],
                "spec": spec[:255],
                "footprint": footprint[:120],
                "mpn": mpn[:120],
                "brand": brand[:120],
                "lcsc_code": lcsc_code[:64],
                "designator": designator,
                "unit": unit[:32],
                "unit_qty": unit_qty if unit_qty > 0 else 1.0,
                "pack_qty": pack_qty,
                "batch_req_qty": 0.0,
                "loss_rate": loss_rate,
                "unit_price": unit_price,
                "tax_excl_unit_price": tax_excl_unit_price,
                "batch_subtotal": raw_total,
                "supply_status": status,
                "source_channel": source_channel[:64],
                "remark": remark[:255],
            })

    flush()
    return results


def preview_bom_file(
    file_bytes: bytes,
    filename: str,
    tenant_id: int = 63,
    custom_name: Optional[str] = None,
) -> Dict[str, Any]:
    """解析上传的 CSV/Excel 文件并匹配历史单价库，返回可供前端弹窗预览与补价的结构。"""
    ext = Path(filename).suffix.lower()
    stem = (custom_name or "").strip() or Path(filename).stem
    boms: List[Dict[str, Any]] = []

    if ext == ".csv":
        boms.extend(_parse_rows_block(_read_csv_rows(file_bytes), stem, filename))
    else:
        sheets = _read_excel_sheets(file_bytes)
        multi = len(sheets) > 1
        for sheet_name, rows in sheets:
            if sheet_name.strip() in ("填写说明", "说明", "使用说明"):
                continue
            b_name = f"{stem} - {sheet_name}" if multi else stem
            boms.extend(_parse_rows_block(rows, b_name, f"{filename} [{sheet_name}]"))

    if not boms:
        raise ValueError("未能从文件中识别出有效的 BOM 表头（支持：标准BOM模板 / 供应商配单表 / 工程位号表 / 序号-名称-规格-单价综合表）")

    enriched_boms = []
    for b in boms:
        items = _apply_price_book(tenant_id, b["items"])
        calc = compute_item_and_summary(
            items,
            calc_mode=b["calc_mode"],
            batch_qty=b["batch_qty"],
        )
        enriched_boms.append({
            **b,
            **calc,
        })

    return {
        "count": len(enriched_boms),
        "boms": enriched_boms,
    }


def save_bom_record(
    tenant_id: int,
    payload: Dict[str, Any],
    operator_name: str = "",
) -> Dict[str, Any]:
    """保存或覆盖更新 BOM 方案，沉淀历史单价库并写入版本快照。"""
    bom_id = payload.get("id")
    bom_name = _clean_str(payload.get("bom_name"))
    if not bom_name:
        raise ValueError("BOM 方案名称不能为空")

    raw_items = payload.get("items") or []
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("BOM 明细行不能为空")

    calc = compute_item_and_summary(
        raw_items,
        calc_mode=str(payload.get("calc_mode") or "unit"),
        batch_qty=float(payload.get("batch_qty") or 1.0),
    )

    material_bar_code = _clean_str(payload.get("material_bar_code"))[:64]
    material_name = _clean_str(payload.get("material_name"))[:200]
    source_file = _clean_str(payload.get("source_file"))[:255]
    tax_rate_pct = max(0.0, float(payload.get("tax_rate_pct") or 0.0))
    notes = _clean_str(payload.get("notes"))

    with _erp_db() as conn:
        with conn.cursor() as cur:
            # 校验 BOM 名称唯一性（同租户有效 BOM 不允许重名）
            cur.execute(
                """
                SELECT id FROM cs_erp_bom
                WHERE tenant_id = %s AND is_valid = 0 AND LOWER(TRIM(bom_name)) = LOWER(%s)
                  AND (%s IS NULL OR id != %s)
                LIMIT 1
                """,
                (tenant_id, bom_name, int(bom_id) if bom_id else None, int(bom_id) if bom_id else 0),
            )
            if cur.fetchone():
                raise ValueError(f"BOM 名称「{bom_name}」已存在，请更换名称后再保存")

            if bom_id:
                cur.execute(
                    "SELECT id, version_no FROM cs_erp_bom WHERE id = %s AND tenant_id = %s",
                    (int(bom_id), tenant_id),
                )
                existing = cur.fetchone()
                if not existing:
                    raise ValueError("未找到对应的 BOM 成本方案")
                new_ver = int(existing.get("version_no") or 1) + 1
                cur.execute(
                    """
                    UPDATE cs_erp_bom SET
                      bom_name=%s, material_bar_code=%s, material_name=%s,
                      source_file=%s, calc_mode=%s, batch_qty=%s,
                      item_count=%s, electronics_cost=%s, pcb_mfg_cost=%s,
                      packaging_cost=%s, labor_other_cost=%s, total_cost=%s,
                      tax_rate_pct=%s,
                      unresolved_count=%s, version_no=%s, notes=%s, update_user=%s
                    WHERE id=%s AND tenant_id=%s
                    """,
                    (
                        bom_name, material_bar_code, material_name,
                        source_file, calc["calc_mode"], calc["batch_qty"],
                        calc["item_count"], calc["electronics_cost"], calc["pcb_mfg_cost"],
                        calc["packaging_cost"], calc["labor_other_cost"], calc["total_cost"],
                        tax_rate_pct,
                        calc["unresolved_count"], new_ver, notes, operator_name[:64],
                        int(bom_id), tenant_id,
                    ),
                )
                cur.execute("UPDATE cs_erp_bom_item SET is_valid = 1 WHERE bom_id = %s AND is_valid = 0", (int(bom_id),))
                saved_id = int(bom_id)
            else:
                new_ver = 1
                cur.execute(
                    """
                    INSERT INTO cs_erp_bom (
                      tenant_id, bom_name, material_bar_code, material_name,
                      source_file, calc_mode, batch_qty,
                      item_count, electronics_cost, pcb_mfg_cost,
                      packaging_cost, labor_other_cost, total_cost,
                      tax_rate_pct,
                      unresolved_count, version_no, notes, create_user, update_user
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        tenant_id, bom_name, material_bar_code, material_name,
                        source_file, calc["calc_mode"], calc["batch_qty"],
                        calc["item_count"], calc["electronics_cost"], calc["pcb_mfg_cost"],
                        calc["packaging_cost"], calc["labor_other_cost"], calc["total_cost"],
                        tax_rate_pct,
                        calc["unresolved_count"], new_ver, notes, operator_name[:64], operator_name[:64],
                    ),
                )
                saved_id = int(cur.lastrowid)

            def_sup = ""
            item_rows = []
            for it in calc["items"]:
                scope = _infer_item_scope(it.get("part_name"), it.get("spec"), explicit_scope=it.get("item_scope"))
                it["item_scope"] = scope
                if _is_exclusive_fee_only(it.get("part_name"), it.get("spec")):
                    mid = None
                else:
                    mid = _resolve_master_material_id(cur, tenant_id, it, create_if_missing=True, default_supplier=def_sup, bom_name=bom_name)
                it["master_material_id"] = mid
                item_rows.append(
                    (
                        saved_id,
                        mid,
                        scope,
                        _clean_str(it.get("seq_no"))[:32],
                        _clean_str(it.get("part_name"))[:120],
                        _clean_str(it.get("spec"))[:255],
                        _clean_str(it.get("footprint"))[:120],
                        _clean_str(it.get("mpn"))[:120],
                        _clean_str(it.get("brand"))[:120],
                        _clean_str(it.get("lcsc_code"))[:64],
                        _clean_str(it.get("designator")),
                        _clean_str(it.get("unit") or "PCS")[:32],
                        float(it.get("unit_qty") or 1.0),
                        max(1.0, float(it.get("pack_qty") or 1.0)),
                        float(it.get("batch_req_qty") or 0.0),
                        float(it.get("loss_rate") or 0.0),
                        float(it.get("unit_price") or 0.0),
                        float(it.get("tax_excl_unit_price") or 0.0),
                        float(it.get("batch_subtotal") or 0.0),
                        float(it.get("line_cost") or 0.0),
                        it["supply_status"],
                        _clean_str(it.get("source_channel"))[:64],
                        _clean_str(it.get("remark"))[:255],
                    )
                )
            cur.executemany(
                """
                INSERT INTO cs_erp_bom_item (
                  bom_id, master_material_id, item_scope, seq_no, part_name, spec, footprint, mpn, brand, lcsc_code,
                  designator, unit, unit_qty, pack_qty, batch_req_qty, loss_rate, unit_price, tax_excl_unit_price,
                  batch_subtotal, line_cost, supply_status, source_channel, remark
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                item_rows,
            )

            cur.execute(
                """
                INSERT INTO cs_erp_bom_version (
                  bom_id, version_no, total_cost,
                  electronics_cost, pcb_mfg_cost, packaging_cost, labor_other_cost,
                  item_count, source_file, snapshot_json, create_user
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    saved_id, new_ver, calc["total_cost"],
                    calc["electronics_cost"], calc["pcb_mfg_cost"], calc["packaging_cost"], calc["labor_other_cost"],
                    calc["item_count"], source_file,
                    json.dumps(calc["items"], ensure_ascii=False, default=str),
                    operator_name[:64],
                ),
            )
        conn.commit()
    return get_erp_bom_detail(saved_id, tenant_id=tenant_id) or {"id": saved_id}


def _normalize_bom_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return _row_dict(row) or {}


def list_erp_boms(
    tenant_id: int,
    q: str = "",
    bar_code: str = "",
    unbound_only: bool = False,
    is_valid: str = "0",
) -> List[Dict[str, Any]]:
    keyword = (q or "").strip()
    bc = (bar_code or "").strip()
    iv = str(is_valid or "0").strip().lower()
    where = ["tenant_id = %s"]
    if iv == "1":
        where.append("is_valid = 1")
    elif iv != "all":
        where.append("is_valid = 0")
    params: List[Any] = [tenant_id]
    if bc:
        where.append("material_bar_code = %s")
        params.append(bc)
    elif unbound_only:
        where.append("COALESCE(material_bar_code, '') = ''")
    if keyword:
        like = f"%{keyword}%"
        where.append("(bom_name LIKE %s OR material_bar_code LIKE %s OR material_name LIKE %s)")
        params.extend([like, like, like])
    sql = f"SELECT * FROM cs_erp_bom WHERE {' AND '.join(where)} ORDER BY update_time DESC, id DESC"
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = [_normalize_bom_row(r) for r in cur.fetchall()]
            if rows:
                bids = [int(r["id"]) for r in rows]
                ph_b = ",".join(["%s"] * len(bids))
                cur.execute(
                    f"""
                    SELECT bom_id, COALESCE(item_scope, 'SHARED') AS item_scope, COALESCE(SUM(line_cost), 0) AS cat_cost
                    FROM cs_erp_bom_item
                    WHERE bom_id IN ({ph_b}) AND is_valid = 0
                    GROUP BY bom_id, COALESCE(item_scope, 'SHARED')
                    """,
                    bids,
                )
                bd_map: Dict[int, List[Dict[str, Any]]] = {}
                for crow in cur.fetchall():
                    bd_map.setdefault(int(crow["bom_id"]), []).append({
                        "category": "本品专属成本" if crow["item_scope"] == "EXCLUSIVE" else "通用物料",
                        "cost": round(float(crow["cat_cost"] or 0.0), 4),
                    })
                for r in rows:
                    tot_c = float(r.get("total_cost") or 0.0)
                    cats = bd_map.get(int(r["id"]), [])
                    for c_item in cats:
                        c_item["pct"] = round((float(c_item["cost"]) / tot_c) * 100.0, 1) if tot_c > 0 else 0.0
                    r["category_breakdown"] = cats

    # Enrich linked AliExpress SKU counts when hosted plugin is active
    bar_codes = list({r.get("material_bar_code") for r in rows if r.get("material_bar_code")})
    ae_count_map: Dict[str, int] = {}
    if bar_codes:
        try:
            from backend.plugin_manager import is_ae_plugin_active
            if is_ae_plugin_active():
                from backend.database import get_db_connection
                ae_conn = get_db_connection()
                try:
                    ph = ",".join("?" for _ in bar_codes)
                    for ar in ae_conn.execute(
                        f"SELECT erp_bar_code, COUNT(DISTINCT sku_id) AS cnt FROM sku_erp_mapping WHERE erp_bar_code IN ({ph}) GROUP BY erp_bar_code",
                        bar_codes,
                    ).fetchall():
                        ae_count_map[str(ar["erp_bar_code"])] = int(ar["cnt"] or 0)
                finally:
                    ae_conn.close()
        except Exception:
            pass
    for r in rows:
        r["ae_linked_skus"] = ae_count_map.get(str(r.get("material_bar_code") or ""), 0)
    return rows


def get_erp_bom_detail(bom_id: int, tenant_id: int) -> Optional[Dict[str, Any]]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom WHERE id = %s AND tenant_id = %s AND is_valid = 0", (bom_id, tenant_id))
            bom = cur.fetchone()
            if not bom:
                return None
            cur.execute("SELECT * FROM cs_erp_bom_item WHERE bom_id = %s AND is_valid = 0 ORDER BY id ASC", (bom_id,))
            items = [_row_dict(r) for r in cur.fetchall()]
            # 实时关联 ERP 原生仓库剩余数量 (jsh_material_current_stock) 与最小采购包装 (MPQ/MOQ)
            mat_ids = list({int(it["master_material_id"]) for it in items if it.get("master_material_id")})
            mid_to_emid: Dict[int, int] = {}
            mid_to_meta: Dict[int, Dict[str, Any]] = {}
            mid_to_moq: Dict[int, float] = {}
            if mat_ids:
                ph_m = ",".join(["%s"] * len(mat_ids))
                cur.execute(
                    f"SELECT id, erp_material_id, pack_qty, pack_unit FROM cs_erp_bom_material WHERE tenant_id = %s AND id IN ({ph_m})",
                    [tenant_id, *mat_ids],
                )
                for r in cur.fetchall() or []:
                    rid = int(r["id"])
                    if r.get("erp_material_id"):
                        mid_to_emid[rid] = int(r["erp_material_id"])
                    mid_to_meta[rid] = {
                        "pack_qty": max(1.0, float(r.get("pack_qty") or 1.0)),
                        "pack_unit": _clean_str(r.get("pack_unit") or "盘") or "盘",
                    }
                cur.execute(
                    f"""
                    SELECT material_id, supplier_name, moq, pack_qty, pack_unit, is_preferred
                    FROM cs_erp_bom_supplier_quote
                    WHERE tenant_id = %s AND material_id IN ({ph_m}) AND is_active = 1 AND is_valid = 0
                    ORDER BY is_preferred DESC, effective_unit_price ASC, moq ASC
                    """,
                    [tenant_id, *mat_ids],
                )
                mid_sup_quote: Dict[Tuple[int, str], Dict[str, Any]] = {}
                mid_best_quote: Dict[int, Dict[str, Any]] = {}
                for qr in cur.fetchall() or []:
                    qmid = int(qr["material_id"])
                    qsup = _clean_str(qr.get("supplier_name"))
                    qdata = {
                        "moq": max(1.0, float(qr.get("moq") or 1.0)),
                        "pack_qty": max(1.0, float(qr.get("pack_qty") or 1.0)),
                        "pack_unit": _clean_str(qr.get("pack_unit") or "盘") or "盘",
                    }
                    if qmid not in mid_best_quote:
                        mid_best_quote[qmid] = qdata
                    if qsup and (qmid, qsup) not in mid_sup_quote:
                        mid_sup_quote[(qmid, qsup)] = qdata
            live_stk = _get_live_erp_stock_map(cur, tenant_id, list(mid_to_emid.values()))
            for it in items:
                mid = int(it["master_material_id"]) if it.get("master_material_id") else 0
                emid = mid_to_emid.get(mid, 0)
                it["live_stock"] = live_stk.get(emid, 0.0) if emid else 0.0
                mm = mid_to_meta.get(mid) or {}
                item_sup = _clean_str(it.get("source_channel"))
                sq = mid_sup_quote.get((mid, item_sup)) or mid_best_quote.get(mid)
                if sq:
                    it["pack_qty"] = sq["pack_qty"] if sq["pack_qty"] > 1.0 else mm.get("pack_qty", 1.0)
                    it["pack_unit"] = sq["pack_unit"] or mm.get("pack_unit", "盘")
                    it["moq"] = sq["moq"]
                else:
                    it["pack_qty"] = mm.get("pack_qty", max(1.0, float(it.get("pack_qty") or 1.0)))
                    it["pack_unit"] = mm.get("pack_unit", "盘")
                    it["moq"] = 1.0
            cur.execute(
                """
                SELECT id, version_no, total_cost,
                       electronics_cost, pcb_mfg_cost,
                       packaging_cost, labor_other_cost, item_count, source_file, create_user, create_time
                FROM cs_erp_bom_version WHERE bom_id = %s ORDER BY version_no DESC LIMIT 20
                """,
                (bom_id,),
            )
            versions = [_normalize_bom_row(r) for r in cur.fetchall()]
            dyn_cats: Dict[str, float] = {}
            for it in items:
                c = "本品专属成本" if str(it.get("item_scope") or "SHARED") == "EXCLUSIVE" else "通用物料"
                dyn_cats[c] = dyn_cats.get(c, 0.0) + float(it.get("line_cost") or 0.0)
            tot_c = float(bom.get("total_cost") or 0.0)
            breakdown = [
                {"category": k, "cost": round(v, 6), "pct": round((v / tot_c) * 100.0, 1) if tot_c > 0 else 0.0}
                for k, v in dyn_cats.items()
            ]
            return {
                **_normalize_bom_row(bom),
                "category_breakdown": breakdown,
                "items": items,
                "versions": versions,
            }


def clone_erp_bom(bom_id: int, tenant_id: int, operator_name: str = "") -> Dict[str, Any]:
    """快照复制一条新的 BOM 配方（含全部通用物料与专属成本明细，不继承原商品绑定）。"""
    detail = get_erp_bom_detail(bom_id, tenant_id=tenant_id)
    if not detail:
        raise ValueError("未找到要复制的 BOM 配方")
    new_payload = {
        "id": None,
        "bom_name": f"{detail.get('bom_name') or 'BOM'} - 副本"[:200],
        "material_bar_code": "",
        "material_name": "",
        "source_file": f"复制自 #{bom_id}",
        "calc_mode": detail.get("calc_mode") or "unit",
        "batch_qty": detail.get("batch_qty") or 1,
        "notes": detail.get("notes") or "",
        "items": detail.get("items") or [],
    }
    return save_bom_record(tenant_id=tenant_id, payload=new_payload, operator_name=operator_name)


def delete_erp_bom(bom_id: int, tenant_id: int) -> bool:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM cs_erp_bom WHERE id = %s AND tenant_id = %s AND is_valid = 0", (bom_id, tenant_id))
            if not cur.fetchone():
                return False
            cur.execute("UPDATE cs_erp_bom_item SET is_valid = 1 WHERE bom_id = %s AND is_valid = 0", (bom_id,))
            cur.execute("UPDATE cs_erp_bom_version SET is_valid = 1 WHERE bom_id = %s AND is_valid = 0", (bom_id,))
            cur.execute("UPDATE cs_erp_bom SET is_valid = 1 WHERE id = %s AND tenant_id = %s", (bom_id, tenant_id))
        conn.commit()
    return True


def generate_bom_template_xlsx() -> bytes:
    """生成带公式、示例行及填写说明的景芯智ERP 标准 BOM 成本导入模板 (.xlsx)。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "标准BOM成本模板"

    headers = [
        ("序号", False),
        ("名称", False),
        ("规格*", True),
        ("位号", False),
        ("封装", False),
        ("用量*", True),
        ("损耗%", False),
        ("含税单价", False),
        ("不含税单价", False),
        ("品牌", False),
        ("最小包装", False),
        ("供应商", False),
        ("备注", False),
    ]
    ws.append([h[0] for h in headers])

    header_fill = PatternFill(start_color="1890FF", end_color="1890FF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    req_font = Font(color="FF4D4F", bold=True)
    try:
        from openpyxl.cell.rich_text import CellRichText, TextBlock
        from openpyxl.cell.text import InlineFont
        use_rich = True
    except Exception:
        use_rich = False

    for col_idx, (h_text, is_req) in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        if is_req and use_rich and h_text.endswith("*"):
            cell.value = CellRichText(
                TextBlock(InlineFont(color="FFFFFF", b=True), h_text[:-1]),
                TextBlock(InlineFont(color="FF4D4F", b=True), "*"),
            )
        else:
            cell.font = req_font if is_req else header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    sample_rows = [
        [1, "LED", "LED0603 蓝灯高亮", "LED1", "0603", 1, 0, 0.003738, 0.003738, "国星", 4000, "华强电子供应商", ""],
        [2, "电阻", "10K 5% R0402", "R4,R1", "0402", 2, 0, 0.002800, 0.002800, "厚声", 10000, "深圳芯源科技", ""],
        [3, "电容", "100nF 50V X7R", "C1,C2", "0402", 2, 0, 0.004200, 0.004200, "三环", 10000, "深圳芯源科技", ""],
    ]
    for r in sample_rows:
        ws.append(r)

    widths = [8, 14, 26, 16, 14, 10, 10, 14, 14, 16, 12, 18, 24]
    for i, w in enumerate(widths, 1):
        col_letter = openpyxl.utils.get_column_letter(i)
        ws.column_dimensions[col_letter].width = w

    ws_help = wb.create_sheet("填写说明")
    help_lines = [
        ["景芯智ERP — 通用 BOM 成本导入说明"],
        ["1. 多产品批量导入：在同一个 Excel 内新建多个 Sheet，每个 Sheet 名将作为对应产品 BOM 配方名称（本说明页会自动跳过）。"],
        ["2. 费用分类可填：原材料 / 加工制费 / 包装辅料 / 人工费用，或按实际行业填写任意自定义分类（如：面料、五金、包材、电子料等）。"],
        ["3. 单价精度：支持 4~6 位小数（如 0.0037），避免低价小件因四舍五入产生误差。"],
        ["4. 计价状态说明："],
        ["   - 正常使用：按「单套用量 × (1 + 损耗率%) × 含税单价」计入产品成本；"],
        ["   - 手工补价：单价补填后会自动沉淀至公共物料库；"],
        ["   - 不计入：明确不参与本次成本核算，强制按 0 元跳过；"],
        ["5. 格式兼容：除本通用模板外，亦兼容『供应商配单预报价』、工程位号表（Comment型号/Designator位号/Footprint封装）及『序号/名称/规格/用量/单价/总价』等常用制造BOM格式。"],
    ]
    for hl in help_lines:
        ws_help.append(hl)
    ws_help.column_dimensions["A"].width = 110

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ==================== 统一公共物料库 + 多家供应商比价 + 最优BOM物料成本统计 ====================
def _today_str() -> str:
    return datetime.date.today().strftime("%Y-%m-%d")


def _is_quote_expired(valid_until: str, today: Optional[str] = None) -> bool:
    v = (valid_until or "").strip()
    if not v:
        return False
    return v < (today or _today_str())


def list_erp_suppliers(tenant_id: int) -> List[Dict[str, Any]]:
    """读取景芯智ERP 基础资料中的启用供应商列表，供比价报价选择。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, supplier, contacts, phone_num
                FROM jsh_supplier
                WHERE type = '供应商' AND COALESCE(delete_flag, '0') != '1'
                  AND COALESCE(enabled, 1) = 1
                  AND (tenant_id = %s OR tenant_id IS NULL)
                ORDER BY id DESC
                LIMIT 200
                """,
                (tenant_id,),
            )
            return [_row_dict(r) for r in cur.fetchall()]


def list_master_materials(tenant_id: int, q: str = "", is_valid: str = "0") -> List[Dict[str, Any]]:
    """获取物料中心主库列表，附带引用BOM数、报价家数、有效最低价及首选供应商。"""
    keyword = (q or "").strip()
    today = _today_str()
    iv = str(is_valid or "0").strip().lower()

    with _erp_db() as conn:
        with conn.cursor() as cur:
            clauses = ["m.tenant_id = %s"]
            if iv == "1":
                clauses.append("m.is_valid = 1")
            elif iv != "all":
                clauses.append("m.is_valid = 0")
            params: List[Any] = [tenant_id]
            if keyword:
                like = f"%{keyword}%"
                clauses.append("(m.material_code LIKE %s OR m.part_name LIKE %s OR m.spec LIKE %s OR m.footprint LIKE %s OR m.brand LIKE %s OR m.lcsc_code LIKE %s OR m.default_supplier LIKE %s OR IFNULL(jm.position, '') LIKE %s)")
                params.extend([like, like, like, like, like, like, like, like])

            where_sql = " AND ".join(clauses)
            cur.execute(
                f"""
                SELECT
                  m.*,
                  IFNULL(jm.position, '') AS shelf_position,
                  COUNT(DISTINCT i.bom_id) AS bom_ref_count,
                  COALESCE(SUM(CASE WHEN i.supply_status != 'DNP' THEN i.unit_qty ELSE 0 END), 0) AS total_unit_qty
                FROM cs_erp_bom_material m
                LEFT JOIN jsh_material jm ON jm.id = m.erp_material_id
                LEFT JOIN cs_erp_bom_item i ON i.master_material_id = m.id AND i.is_valid = 0
                WHERE {where_sql}
                GROUP BY m.id
                ORDER BY bom_ref_count DESC, m.update_time DESC, m.id DESC
                """,
                params,
            )
            mats = [_row_dict(r) for r in cur.fetchall()]
            if not mats:
                return []

            mat_ids = [int(m["id"]) for m in mats]
            ph = ",".join(["%s"] * len(mat_ids))
            cur.execute(
                f"""
                SELECT * FROM cs_erp_bom_supplier_quote
                WHERE tenant_id = %s AND material_id IN ({ph}) AND COALESCE(is_active, 1) = 1 AND is_valid = 0
                ORDER BY is_preferred DESC, effective_unit_price ASC, moq ASC
                """,
                [tenant_id, *mat_ids],
            )
            quotes_by_mat: Dict[int, List[Dict[str, Any]]] = {}
            for qrow in cur.fetchall():
                qd = _row_dict(qrow) or {}
                qd["is_expired"] = _is_quote_expired(str(qd.get("valid_until") or ""), today=today)
                quotes_by_mat.setdefault(int(qd["material_id"]), []).append(qd)

            erp_mids = [int(m["erp_material_id"]) for m in mats if m.get("erp_material_id")]
            live_stock_map = _get_live_erp_stock_map(cur, tenant_id, erp_mids)
            cur.execute(
                "SELECT id, name, is_default FROM jsh_depot WHERE tenant_id = %s AND COALESCE(delete_flag, '0') != '1'",
                (tenant_id,),
            )
            depot_rows = cur.fetchall() or []
            depot_name_map = {int(d["id"]): str(d.get("name") or "") for d in depot_rows}
            default_fac_id = _get_default_factory_depot_id(cur, tenant_id)

            for m in mats:
                mid = int(m["id"])
                emid = int(m["erp_material_id"]) if m.get("erp_material_id") else 0
                m["factory_stock"] = live_stock_map.get(emid, 0.0)
                did = int(m["default_depot_id"]) if m.get("default_depot_id") else default_fac_id
                m["default_depot_id"] = did or None
                m["default_depot_name"] = depot_name_map.get(did, "")
                qlist = quotes_by_mat.get(mid, [])
                valid_q = [x for x in qlist if not x["is_expired"] and float(x.get("effective_unit_price") or 0) > 0]
                pref_q = next((x for x in qlist if int(x.get("is_preferred") or 0) == 1), None)
                best_q = min(valid_q, key=lambda x: float(x["effective_unit_price"])) if valid_q else None
                std_p = float(m.get("std_price") or 0.0)
                best_p = float(best_q["effective_unit_price"]) if best_q else 0.0
                spread_pct = round(((std_p - best_p) / std_p) * 100.0, 2) if (std_p > 0 and best_p > 0 and best_p < std_p) else 0.0

                brand_labels = []
                for x in qlist:
                    bl = _clean_str(x.get("brand")) or _clean_str(x.get("supplier_name"))
                    if bl and bl not in brand_labels:
                        brand_labels.append(bl)
                m["quote_count"] = len(qlist)
                m["brand_count"] = len(brand_labels) or len(qlist)
                m["brand_labels"] = brand_labels[:6]
                m["valid_quote_count"] = len(valid_q)
                m["preferred_supplier"] = pref_q["supplier_name"] if pref_q else (best_q["supplier_name"] if best_q else "")
                m["preferred_brand"] = (_clean_str(pref_q.get("brand")) if pref_q else "") or (_clean_str(best_q.get("brand")) if best_q else "")
                m["best_price"] = best_p if best_p > 0 else std_p
                m["best_supplier"] = best_q["supplier_name"] if best_q else ""
                m["best_brand"] = _clean_str(best_q.get("brand")) if best_q else ""
                m["best_moq"] = float(best_q["moq"]) if best_q else 1.0
                m["potential_save_pct"] = spread_pct
                trend_q = pref_q or best_q or (qlist[0] if qlist else None)
                m["latest_trend_pct"] = float(trend_q.get("price_change_pct") or 0.0) if trend_q else 0.0
                m["latest_prev_price"] = float(trend_q.get("prev_price") or 0.0) if trend_q else 0.0
            return mats


def get_master_material_detail(material_id: int, tenant_id: int) -> Optional[Dict[str, Any]]:
    today = _today_str()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (material_id, tenant_id))
            mat = _row_dict(cur.fetchone())
            if not mat:
                return None
            emid = int(mat["erp_material_id"]) if mat.get("erp_material_id") else _ensure_erp_material_for_bom_material(cur, tenant_id, mat)
            if emid and not mat.get("erp_material_id"):
                mat["erp_material_id"] = emid
            if emid:
                cur.execute("SELECT IFNULL(position, '') AS pos FROM jsh_material WHERE id = %s LIMIT 1", (emid,))
                prow = cur.fetchone()
                mat["shelf_position"] = str((prow or {}).get("pos") or "")
            else:
                mat["shelf_position"] = ""
            stk_map = _get_live_erp_stock_map(cur, tenant_id, [emid] if emid else [])
            mat["factory_stock"] = stk_map.get(emid, 0.0)
            default_fac_id = _get_default_factory_depot_id(cur, tenant_id)
            did = int(mat["default_depot_id"]) if mat.get("default_depot_id") else default_fac_id
            mat["default_depot_id"] = did or None
            if did:
                cur.execute("SELECT name FROM jsh_depot WHERE id = %s LIMIT 1", (did,))
                drow = cur.fetchone()
                mat["default_depot_name"] = str((drow or {}).get("name") or "")
            else:
                mat["default_depot_name"] = ""

            cur.execute(
                """
                SELECT * FROM cs_erp_bom_supplier_quote
                WHERE tenant_id = %s AND material_id = %s AND is_valid = 0
                ORDER BY is_preferred DESC, is_active DESC, effective_unit_price ASC, moq ASC
                """,
                (tenant_id, material_id),
            )
            quotes = []
            for qrow in cur.fetchall():
                qd = _row_dict(qrow) or {}
                qd["is_expired"] = _is_quote_expired(str(qd.get("valid_until") or ""), today=today)
                quotes.append(qd)

            cur.execute(
                """
                SELECT
                  b.id AS bom_id, b.bom_name, b.material_bar_code, b.material_name,
                  b.total_cost AS bom_total_cost,
                  i.id AS item_id, i.part_name, i.spec, i.brand, i.mpn, i.lcsc_code, i.unit_qty, i.loss_rate,
                  i.unit_price, i.line_cost, i.supply_status, i.designator
                FROM cs_erp_bom_item i
                JOIN cs_erp_bom b ON i.bom_id = b.id
                WHERE i.master_material_id = %s AND b.tenant_id = %s AND i.is_valid = 0 AND b.is_valid = 0 AND i.is_valid = 0 AND b.is_valid = 0
                ORDER BY b.update_time DESC, i.id ASC
                """,
                (material_id, tenant_id),
            )
            used_in_boms = [_row_dict(r) for r in cur.fetchall()]

            cur.execute(
                """
                SELECT * FROM cs_erp_bom_quote_history
                WHERE tenant_id = %s AND material_id = %s
                ORDER BY id DESC LIMIT 60
                """,
                (tenant_id, material_id),
            )
            price_history = [_row_dict(r) for r in cur.fetchall()]

            return {
                "material": mat,
                "quotes": quotes,
                "used_in_boms": used_in_boms,
                "price_history": price_history,
            }


def create_master_material(tenant_id: int, payload: Dict[str, Any], operator_name: str = "") -> Dict[str, Any]:
    """手工新增公共物料主档，并自动同步创建/绑定 jsh_material 与 jsh_material_extend（严格 tenant_id 隔离）。"""
    ensure_erp_bom_schema_and_menu()
    part_name = _clean_str(payload.get("part_name"))[:120]
    spec = _clean_str(payload.get("spec"))[:255]
    if not part_name and not spec:
        raise ValueError("物料名称与规格不能同时为空")
    if not part_name:
        part_name = spec[:120]
    if not spec:
        spec = part_name
    footprint = _clean_str(payload.get("footprint"))[:120]
    brand = _clean_str(payload.get("brand"))[:120]
    mpn = _clean_str(payload.get("mpn"))[:120]
    lcsc_code = _clean_str(payload.get("lcsc_code"))[:64]
    unit = (_clean_str(payload.get("unit")) or "PCS")[:32]
    pack_unit = (_clean_str(payload.get("pack_unit")) or "盘")[:32]
    pack_qty = max(1.0, float(payload.get("pack_qty") or 1.0))
    std_price = max(0.0, float(payload.get("std_price") or 0.0))
    default_supplier = _clean_str(payload.get("default_supplier"))[:120]
    notes = _clean_str(payload.get("notes"))[:255]

    mat_key = _build_material_key(part_name, spec, lcsc_code, mpn, brand)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM cs_erp_bom_material WHERE tenant_id = %s AND material_key = %s AND is_valid = 0 LIMIT 1",
                (tenant_id, mat_key),
            )
            if cur.fetchone():
                raise ValueError(f"已存在相同规格/编码的物料：{spec}")

            cur.execute(
                """
                INSERT INTO cs_erp_bom_material (
                    tenant_id, material_key, material_code, part_name, spec, footprint,
                    mpn, brand, lcsc_code, unit, pack_unit, pack_qty, default_supplier,
                    std_price, notes, create_user, update_user, is_valid
                ) VALUES (%s,%s,'',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0)
                """,
                (
                    tenant_id, mat_key, part_name, spec, footprint,
                    mpn, brand, lcsc_code, unit, pack_unit, pack_qty, default_supplier,
                    std_price, notes, operator_name[:64], operator_name[:64],
                ),
            )
            mid = int(cur.lastrowid)
            mat_code = _clean_str(payload.get("material_code"))[:64] or f"MAT-{mid:05d}"
            cur.execute(
                "UPDATE cs_erp_bom_material SET material_code = %s WHERE id = %s AND tenant_id = %s",
                (mat_code, mid, tenant_id),
            )
            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (mid, tenant_id))
            mat_row = cur.fetchone()
            if mat_row:
                erp_mid = _ensure_erp_material_for_bom_material(cur, tenant_id, mat_row)
                if erp_mid:
                    cur.execute(
                        "UPDATE cs_erp_bom_material SET erp_material_id = %s WHERE id = %s AND tenant_id = %s",
                        (erp_mid, mid, tenant_id),
                    )
        conn.commit()
    return get_master_material_detail(mid, tenant_id) or {}


def update_master_material_meta(material_id: int, tenant_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (material_id, tenant_id))
            old = cur.fetchone()
            if not old:
                raise ValueError("未找到对应的公共物料")
            std_price = float(payload["std_price"]) if payload.get("std_price") is not None else float(old["std_price"] or 0.0)
            loss_rate = float(payload["default_loss_rate"]) if payload.get("default_loss_rate") is not None else float(old["default_loss_rate"] or 0.0)
            new_depot_id = int(payload["default_depot_id"]) if payload.get("default_depot_id") else (int(old["default_depot_id"]) if old.get("default_depot_id") else None)
            cur.execute(
                """
                UPDATE cs_erp_bom_material
                SET material_code = %s,
                    part_name = %s,
                    spec = %s,
                    footprint = %s,
                    mpn = %s,
                    brand = %s,
                    lcsc_code = %s,
                    unit = %s,
                    pack_unit = %s,
                    pack_qty = %s,
                    default_supplier = %s,
                    default_depot_id = %s,
                    default_loss_rate = %s,
                    std_price = %s,
                    notes = %s
                WHERE id = %s AND tenant_id = %s
                """,
                (
                    _clean_str(payload.get("material_code", old.get("material_code")))[:64],
                    _clean_str(payload.get("part_name", old.get("part_name")))[:120],
                    _clean_str(payload.get("spec", old.get("spec")))[:255],
                    _clean_str(payload.get("footprint", old.get("footprint")))[:120],
                    _clean_str(payload.get("mpn", old.get("mpn")))[:120],
                    _clean_str(payload.get("brand", old.get("brand")))[:120],
                    _clean_str(payload.get("lcsc_code", old.get("lcsc_code")))[:64],
                    _clean_str(payload.get("unit", old.get("unit") or "PCS"))[:32],
                    _clean_str(payload.get("pack_unit", old.get("pack_unit") or "盘"))[:32],
                    max(1.0, float(payload.get("pack_qty") if payload.get("pack_qty") is not None else (old.get("pack_qty") or 1.0))),
                    _clean_str(payload.get("default_supplier", old.get("default_supplier") or ""))[:120],
                    new_depot_id,
                    max(0.0, loss_rate),
                    max(0.0, std_price),
                    _clean_str(payload.get("notes", old.get("notes")))[:255],
                    material_id,
                    tenant_id,
                ),
            )
            new_sup = _clean_str(payload.get("default_supplier", old.get("default_supplier") or ""))[:120]
            erp_mid = old.get("erp_material_id")
            if erp_mid:
                if new_sup:
                    cur.execute(
                        "SELECT id FROM jsh_supplier WHERE tenant_id = %s AND supplier = %s AND type = '供应商' AND IFNULL(delete_flag,'0') != '1' LIMIT 1",
                        (tenant_id, new_sup),
                    )
                    s_row = cur.fetchone()
                    if s_row and s_row.get("id"):
                        cur.execute(
                            "UPDATE jsh_material SET default_supplier_id = %s WHERE id = %s AND tenant_id = %s",
                            (int(s_row["id"]), int(erp_mid), tenant_id),
                        )
                else:
                    cur.execute("UPDATE jsh_material SET default_supplier_id = NULL WHERE id = %s AND tenant_id = %s", (int(erp_mid), tenant_id))
        conn.commit()
    return get_master_material_detail(material_id, tenant_id) or {}


def delete_master_material(material_id: int, tenant_id: int, operator_name: str = "") -> Dict[str, Any]:
    """逻辑失效公共物料主档（is_valid = 1）。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s AND is_valid = 0",
                (int(material_id), tenant_id),
            )
            if not cur.fetchone():
                raise ValueError("未找到该有效物料主档")
            cur.execute(
                "UPDATE cs_erp_bom_material SET is_valid = 1, update_user = %s WHERE id = %s AND tenant_id = %s",
                ((operator_name or "")[:64], int(material_id), tenant_id),
            )
            cur.execute(
                "UPDATE cs_erp_bom_supplier_quote SET is_valid = 1, update_user = %s WHERE material_id = %s AND tenant_id = %s",
                ((operator_name or "")[:64], int(material_id), tenant_id),
            )
        conn.commit()
    return {"success": True, "id": int(material_id), "is_valid": 1}


def upsert_supplier_quote(tenant_id: int, material_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """新增或更新某物料的供应商/品牌/阶梯报价；若设为首选，同步更新物料核定标准价。"""
    supplier_name = _clean_str(payload.get("supplier_name"))
    if not supplier_name:
        raise ValueError("供应商名称不能为空")
    raw_price = float(payload.get("raw_price") or 0.0)
    if raw_price <= 0:
        raise ValueError("含税单价必须大于 0")
    tax_included = 1 if bool(payload.get("tax_included", True)) else 0
    tax_rate_pct = max(0.0, float(payload.get("tax_rate_pct") if payload.get("tax_rate_pct") is not None else 13.0))
    eff_price = _compute_effective_quote_price(raw_price, tax_included=bool(tax_included), tax_rate_pct=tax_rate_pct)
    moq = max(1.0, float(payload.get("moq") or 1.0))
    pack_qty = max(1.0, float(payload.get("pack_qty") or 1.0))
    pack_unit = (_clean_str(payload.get("pack_unit") or "盘") or "盘")[:32]
    lead_time = max(0, int(payload.get("lead_time_days") if payload.get("lead_time_days") is not None else 1))
    valid_until = _clean_str(payload.get("valid_until"))[:16]
    is_preferred = 1 if bool(payload.get("is_preferred", False)) else 0
    is_active = 1 if bool(payload.get("is_active", True)) else 0
    quote_id = payload.get("id")

    lower_price_suggestion: Optional[Dict[str, Any]] = None
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, erp_material_id, default_supplier, std_price, preferred_quote_id FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s",
                (material_id, tenant_id),
            )
            mat_info = cur.fetchone()
            if not mat_info:
                raise ValueError("未找到对应的公共物料")

            cur_pref_price = float(mat_info.get("std_price") or 0.0)
            cur_pref_supplier = _clean_str(mat_info.get("default_supplier"))
            if mat_info.get("preferred_quote_id"):
                cur.execute(
                    "SELECT supplier_name, effective_unit_price FROM cs_erp_bom_supplier_quote WHERE id = %s AND tenant_id = %s",
                    (int(mat_info["preferred_quote_id"]), tenant_id),
                )
                pq = cur.fetchone()
                if pq:
                    if float(pq.get("effective_unit_price") or 0.0) > 0:
                        cur_pref_price = float(pq["effective_unit_price"])
                    if _clean_str(pq.get("supplier_name")):
                        cur_pref_supplier = _clean_str(pq["supplier_name"])

            if is_preferred:
                cur.execute(
                    "UPDATE cs_erp_bom_supplier_quote SET is_preferred = 0 WHERE material_id = %s AND tenant_id = %s",
                    (material_id, tenant_id),
                )

            if quote_id:
                cur.execute("SELECT effective_unit_price FROM cs_erp_bom_supplier_quote WHERE id=%s AND material_id=%s AND tenant_id=%s", (int(quote_id), material_id, tenant_id))
                old_qr = cur.fetchone()
                old_eff = float((old_qr or {}).get("effective_unit_price") or 0.0)
                changed = old_eff > 0 and abs(eff_price - old_eff) > 1e-6
                delta_pct = round(((eff_price - old_eff) / old_eff) * 100.0, 2) if changed else 0.0
                cur.execute(
                    """
                    UPDATE cs_erp_bom_supplier_quote
                    SET supplier_name=%s, brand=%s, alt_mpn=%s, vendor_sku=%s,
                        moq=%s, pack_qty=%s, pack_unit=%s,
                        raw_price=%s, tax_included=%s, tax_rate_pct=%s, effective_unit_price=%s,
                        prev_price=CASE WHEN %s THEN %s ELSE prev_price END,
                        price_change_pct=CASE WHEN %s THEN %s ELSE price_change_pct END,
                        lead_time_days=%s, valid_until=%s, is_preferred=%s, is_active=%s, remark=%s
                    WHERE id=%s AND material_id=%s AND tenant_id=%s
                    """,
                    (
                        supplier_name[:120],
                        _clean_str(payload.get("brand"))[:120],
                        _clean_str(payload.get("alt_mpn"))[:120],
                        _clean_str(payload.get("vendor_sku"))[:64],
                        moq,
                        pack_qty,
                        pack_unit,
                        raw_price,
                        tax_included,
                        tax_rate_pct,
                        eff_price,
                        1 if changed else 0, old_eff,
                        1 if changed else 0, delta_pct,
                        lead_time,
                        valid_until,
                        is_preferred,
                        is_active,
                        _clean_str(payload.get("remark"))[:255],
                        int(quote_id),
                        material_id,
                        tenant_id,
                    ),
                )
                saved_qid = int(quote_id)
                if changed:
                    _record_quote_history(cur, tenant_id, material_id, saved_qid, _clean_str(payload.get("brand")) or supplier_name, supplier_name, old_eff, eff_price, "手工调整报价")
            else:
                cur.execute(
                    """
                    INSERT INTO cs_erp_bom_supplier_quote (
                      tenant_id, material_id, supplier_name, brand, alt_mpn, vendor_sku,
                      moq, pack_qty, pack_unit, raw_price, tax_included, tax_rate_pct, effective_unit_price,
                      lead_time_days, valid_until, is_preferred, is_active, remark
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        tenant_id,
                        material_id,
                        supplier_name[:120],
                        _clean_str(payload.get("brand"))[:120],
                        _clean_str(payload.get("alt_mpn"))[:120],
                        _clean_str(payload.get("vendor_sku"))[:64],
                        moq,
                        pack_qty,
                        pack_unit,
                        raw_price,
                        tax_included,
                        tax_rate_pct,
                        eff_price,
                        lead_time,
                        valid_until,
                        is_preferred,
                        is_active,
                        _clean_str(payload.get("remark"))[:255],
                    ),
                )
                saved_qid = int(cur.lastrowid)
                _record_quote_history(cur, tenant_id, material_id, saved_qid, _clean_str(payload.get("brand")) or supplier_name, supplier_name, 0.0, eff_price, "手工补录报价")

            if is_preferred:
                if eff_price > 0:
                    cur.execute(
                        "UPDATE cs_erp_bom_material SET std_price = %s, preferred_quote_id = %s, default_supplier = %s, pack_qty = %s, pack_unit = %s WHERE id = %s AND tenant_id = %s",
                        (eff_price, saved_qid, supplier_name[:120], pack_qty, pack_unit, material_id, tenant_id),
                    )
                else:
                    cur.execute(
                        "UPDATE cs_erp_bom_material SET preferred_quote_id = %s, default_supplier = %s, pack_qty = %s, pack_unit = %s WHERE id = %s AND tenant_id = %s",
                        (saved_qid, supplier_name[:120], pack_qty, pack_unit, material_id, tenant_id),
                    )
                erp_mid = mat_info.get("erp_material_id")
                if erp_mid:
                    cur.execute(
                        "SELECT id FROM jsh_supplier WHERE tenant_id = %s AND supplier = %s AND type = '供应商' AND IFNULL(delete_flag,'0') != '1' LIMIT 1",
                        (tenant_id, supplier_name[:120]),
                    )
                    s_row = cur.fetchone()
                    if s_row and s_row.get("id"):
                        cur.execute(
                            "UPDATE jsh_material SET default_supplier_id = %s WHERE id = %s AND tenant_id = %s",
                            (int(s_row["id"]), int(erp_mid), tenant_id),
                        )
                    if eff_price > 0:
                        cur.execute(
                            "UPDATE jsh_material_extend SET purchase_decimal = %s WHERE material_id = %s AND IFNULL(delete_flag,'0') != '1'",
                            (eff_price, int(erp_mid)),
                        )
            elif is_active and eff_price > 0 and cur_pref_price > 0 and eff_price + 1e-6 < cur_pref_price:
                drop_pct = round(((cur_pref_price - eff_price) / cur_pref_price) * 100.0, 2)
                lower_price_suggestion = {
                    "quote_id": saved_qid,
                    "supplier_name": supplier_name[:120],
                    "brand": _clean_str(payload.get("brand"))[:120],
                    "new_price": eff_price,
                    "current_supplier": cur_pref_supplier or "当前默认供应商",
                    "current_price": cur_pref_price,
                    "drop_pct": drop_pct,
                }
        conn.commit()
    detail = get_master_material_detail(material_id, tenant_id) or {}
    if lower_price_suggestion:
        detail["lower_price_suggestion"] = lower_price_suggestion
    return detail


def delete_supplier_quote(tenant_id: int, quote_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT material_id FROM cs_erp_bom_supplier_quote WHERE id = %s AND tenant_id = %s", (quote_id, tenant_id))
            row = cur.fetchone()
            if not row:
                raise ValueError("未找到该报价记录")
            mat_id = int(row["material_id"])
            cur.execute("UPDATE cs_erp_bom_supplier_quote SET is_valid = 1, is_active = 0 WHERE id = %s AND tenant_id = %s", (quote_id, tenant_id))
            cur.execute(
                "UPDATE cs_erp_bom_material SET preferred_quote_id = NULL WHERE id = %s AND preferred_quote_id = %s",
                (mat_id, quote_id),
            )
        conn.commit()
    return get_master_material_detail(mat_id, tenant_id) or {}


def _recompute_single_bom_in_tx(cur, bom_id: int, tenant_id: int, operator_name: str = "", source_tag: str = "公共物料联动重算") -> Dict[str, Any]:
    cur.execute("SELECT * FROM cs_erp_bom WHERE id = %s AND tenant_id = %s", (bom_id, tenant_id))
    bom = cur.fetchone()
    if not bom:
        raise ValueError(f"BOM {bom_id} 不存在")
    old_total = float(bom.get("total_cost") or 0.0)
    old_ver = int(bom.get("version_no") or 1)
    new_ver = old_ver + 1

    cur.execute("SELECT * FROM cs_erp_bom_item WHERE bom_id = %s AND is_valid = 0 ORDER BY id ASC", (bom_id,))
    items = [_row_dict(r) for r in cur.fetchall()]
    calc = compute_item_and_summary(
        items,
        calc_mode=str(bom.get("calc_mode") or "unit"),
        batch_qty=float(bom.get("batch_qty") or 1.0),
    )

    for it in calc["items"]:
        if it.get("id"):
            cur.execute(
                """
                UPDATE cs_erp_bom_item
                SET unit_price=%s, line_cost=%s, supply_status=%s, source_channel=%s, remark=%s
                WHERE id=%s AND bom_id=%s
                """,
                (
                    float(it.get("unit_price") or 0.0),
                    float(it.get("line_cost") or 0.0),
                    it["supply_status"],
                    _clean_str(it.get("source_channel"))[:64],
                    _clean_str(it.get("remark"))[:255],
                    int(it["id"]),
                    bom_id,
                ),
            )

    cur.execute(
        """
        UPDATE cs_erp_bom SET
          electronics_cost=%s, pcb_mfg_cost=%s, packaging_cost=%s, labor_other_cost=%s,
          total_cost=%s,
          unresolved_count=%s, version_no=%s, update_user=%s
        WHERE id=%s AND tenant_id=%s
        """,
        (
            calc["electronics_cost"], calc["pcb_mfg_cost"], calc["packaging_cost"], calc["labor_other_cost"],
            calc["total_cost"],
            calc["unresolved_count"], new_ver, operator_name[:64],
            bom_id, tenant_id,
        ),
    )

    cur.execute(
        """
        INSERT INTO cs_erp_bom_version (
          bom_id, version_no, total_cost,
          electronics_cost, pcb_mfg_cost, packaging_cost, labor_other_cost,
          item_count, source_file, snapshot_json, create_user
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            bom_id, new_ver, calc["total_cost"],
            calc["electronics_cost"], calc["pcb_mfg_cost"], calc["packaging_cost"], calc["labor_other_cost"],
            calc["item_count"], source_tag, json.dumps(calc["items"], ensure_ascii=False), operator_name[:64],
        ),
    )
    return {
        "bom_id": bom_id,
        "bom_name": bom["bom_name"],
        "material_bar_code": bom.get("material_bar_code") or "",
        "old_total_cost": round(old_total, 4),
        "new_total_cost": round(calc["total_cost"], 4),
        "diff_total": round(calc["total_cost"] - old_total, 4),
        "version_no": new_ver,
    }


def recalc_boms_using_material(
    tenant_id: int,
    material_id: int,
    new_price: Optional[float] = None,
    operator_name: str = "",
) -> Dict[str, Any]:
    """更新公共物料标准单价，并一键重算全部引用了该物料的产品 BOM 成本与版本号。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (material_id, tenant_id))
            mat = cur.fetchone()
            if not mat:
                raise ValueError("未找到对应的公共物料")
            target_price = float(new_price) if new_price is not None else float(mat.get("std_price") or 0.0)
            if target_price < 0:
                raise ValueError("单价不能小于 0")
            if new_price is not None:
                cur.execute(
                    "UPDATE cs_erp_bom_material SET std_price = %s WHERE id = %s AND tenant_id = %s",
                    (target_price, material_id, tenant_id),
                )

            cur.execute(
                """
                SELECT DISTINCT i.bom_id
                FROM cs_erp_bom_item i
                JOIN cs_erp_bom b ON i.bom_id = b.id
                WHERE i.master_material_id = %s AND b.tenant_id = %s AND i.is_valid = 0 AND b.is_valid = 0
                """,
                (material_id, tenant_id),
            )
            bom_ids = [int(r["bom_id"]) for r in cur.fetchall()]

            cur.execute(
                """
                UPDATE cs_erp_bom_item i
                JOIN cs_erp_bom b ON i.bom_id = b.id
                SET i.unit_price = %s,
                    i.supply_status = CASE WHEN i.supply_status = 'MISSING_PRICE' AND %s > 0 THEN 'MANUAL_PRICE' ELSE i.supply_status END
                WHERE i.master_material_id = %s AND b.tenant_id = %s AND i.is_valid = 0 AND b.is_valid = 0 AND i.supply_status != 'DNP'
                """,
                (target_price, target_price, material_id, tenant_id),
            )

            diffs = [
                _recompute_single_bom_in_tx(cur, bid, tenant_id, operator_name=operator_name, source_tag="公共物料改价联动")
                for bid in bom_ids
            ]
        conn.commit()
    return {
        "material_id": material_id,
        "std_price": target_price,
        "affected_count": len(diffs),
        "boms": diffs,
    }


def _evaluate_quote_for_qty(
    quotes: List[Dict[str, Any]],
    req_qty: float,
    fallback_price: float,
    fallback_supplier: str = "当前BOM基准价",
    include_expired: bool = False,
    max_lead_time_days: Optional[int] = None,
) -> Dict[str, Any]:
    """
    针对指定需求总用量 req_qty，综合多家供应商阶梯价(MOQ)、税率折算、有效期与交期筛选出最优采购方案。
    当 req_qty < MOQ 时，按实际最小起订采购金额分摊计算真实单颗成本，防止虚假低价误导。
    """
    today = _today_str()
    safe_req = max(float(req_qty or 0.0), 1e-6)
    candidates: List[Dict[str, Any]] = []

    for q in quotes:
        if int(q.get("is_active") if q.get("is_active") is not None else 1) != 1:
            continue
        eff_p = float(q.get("effective_unit_price") or 0.0)
        if eff_p <= 0:
            continue
        expired = _is_quote_expired(str(q.get("valid_until") or ""), today=today)
        if expired and not include_expired:
            continue
        lt = int(q.get("lead_time_days") if q.get("lead_time_days") is not None else 1)
        if max_lead_time_days is not None and lt > int(max_lead_time_days):
            continue

        moq = max(1.0, float(q.get("moq") or 1.0))
        moq_warning = safe_req < moq
        order_qty = max(safe_req, moq)
        actual_outlay = round(order_qty * eff_p, 6)
        amortized_unit_price = round(actual_outlay / safe_req, 6)

        candidates.append({
            "quote_id": q.get("id"),
            "supplier_name": q.get("supplier_name") or "未命名供应商",
            "brand": q.get("brand") or "",
            "alt_mpn": q.get("alt_mpn") or "",
            "vendor_sku": q.get("vendor_sku") or "",
            "moq": moq,
            "moq_warning": moq_warning,
            "raw_price": float(q.get("raw_price") or eff_p),
            "tax_included": bool(q.get("tax_included", 1)),
            "tax_rate_pct": float(q.get("tax_rate_pct") or 13.0),
            "effective_unit_price": eff_p,
            "amortized_unit_price": amortized_unit_price,
            "actual_outlay": actual_outlay,
            "lead_time_days": lt,
            "valid_until": q.get("valid_until") or "",
            "is_expired": expired,
            "is_preferred": int(q.get("is_preferred") or 0) == 1,
            "remark": q.get("remark") or "",
        })

    if fallback_price > 0:
        has_same_baseline = any(abs(c["effective_unit_price"] - fallback_price) < 1e-6 and not c["moq_warning"] for c in candidates)
        if not has_same_baseline:
            candidates.append({
                "quote_id": None,
                "supplier_name": fallback_supplier or "当前BOM基准价",
                "brand": "",
                "alt_mpn": "",
                "vendor_sku": "",
                "moq": 1.0,
                "moq_warning": False,
                "raw_price": fallback_price,
                "tax_included": True,
                "tax_rate_pct": 13.0,
                "effective_unit_price": fallback_price,
                "amortized_unit_price": fallback_price,
                "actual_outlay": round(safe_req * fallback_price, 6),
                "lead_time_days": 1,
                "valid_until": "",
                "is_expired": False,
                "is_preferred": False,
                "remark": "当前BOM单价基准",
            })

    if not candidates:
        return {
            "optimal": None,
            "preferred": None,
            "candidates": [],
        }

    # Prefer non-expired, shortest lead time on ties, preferred flag on equal price
    sorted_cands = sorted(
        candidates,
        key=lambda c: (
            c["amortized_unit_price"],
            1 if c["is_expired"] else 0,
            c["lead_time_days"],
            0 if c["is_preferred"] else 1,
        ),
    )
    pref_cands = [c for c in sorted_cands if c["is_preferred"]]
    return {
        "optimal": sorted_cands[0],
        "preferred": pref_cands[0] if pref_cands else sorted_cands[0],
        "candidates": sorted_cands,
    }


def analyze_bom_optimal_cost(
    tenant_id: int,
    bom_plans: List[Dict[str, Any]],
    include_expired: bool = False,
    max_lead_time_days: Optional[int] = None,
) -> Dict[str, Any]:
    """
    核心功能：根据单个或多个 BOM 统计单套最优物料品牌成本。
    - 按单套用量统计当前 BOM 方案成本 vs 首选品牌成本 vs 最优多品牌组合成本、逐行降本与来源/品牌汇总对比。
    """
    if not bom_plans:
        raise ValueError("请至少选择一个 BOM 成本方案进行最优统计")

    ordered_bom_ids: List[int] = []
    for p in bom_plans:
        bid = int(p.get("bom_id") or 0)
        if bid > 0 and bid not in ordered_bom_ids:
            ordered_bom_ids.append(bid)
    if not ordered_bom_ids:
        raise ValueError("无效的 BOM 方案 ID")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            ph = ",".join(["%s"] * len(ordered_bom_ids))
            cur.execute(
                f"SELECT * FROM cs_erp_bom WHERE tenant_id = %s AND id IN ({ph})",
                [tenant_id, *ordered_bom_ids],
            )
            bom_rows = {int(r["id"]): _normalize_bom_row(r) for r in cur.fetchall()}
            if not bom_rows:
                raise ValueError("未找到选择的 BOM 成本方案")

            cur.execute(
                f"SELECT * FROM cs_erp_bom_item WHERE bom_id IN ({ph}) AND is_valid = 0 ORDER BY bom_id ASC, id ASC",
                ordered_bom_ids,
            )
            items_by_bom: Dict[int, List[Dict[str, Any]]] = {bid: [] for bid in ordered_bom_ids}
            mat_ids = set()
            for row in cur.fetchall():
                d = _row_dict(row) or {}
                if d.get("master_material_id"):
                    mat_ids.add(int(d["master_material_id"]))
                items_by_bom.setdefault(int(d["bom_id"]), []).append(d)

            quotes_by_mat: Dict[int, List[Dict[str, Any]]] = {}
            if mat_ids:
                m_ph = ",".join(["%s"] * len(mat_ids))
                cur.execute(
                    f"""
                    SELECT * FROM cs_erp_bom_supplier_quote
                    WHERE tenant_id = %s AND material_id IN ({m_ph}) AND COALESCE(is_active, 1) = 1
                    """,
                    [tenant_id, *sorted(mat_ids)],
                )
                for qr in cur.fetchall():
                    qd = _row_dict(qr) or {}
                    quotes_by_mat.setdefault(int(qd["material_id"]), []).append(qd)

    bom_summaries: List[Dict[str, Any]] = []
    line_rows: List[Dict[str, Any]] = []
    supplier_groups: Dict[str, Dict[str, Any]] = {}
    all_supplier_names = set()

    total_unit_current = 0.0
    total_unit_optimal = 0.0
    total_unit_preferred = 0.0

    for bid in ordered_bom_ids:
        bom = bom_rows.get(bid)
        if not bom:
            continue
        cur_cat: Dict[str, float] = {}
        opt_cat: Dict[str, float] = {}
        pref_cat: Dict[str, float] = {}

        for it in items_by_bom.get(bid, []):
            status = str(it.get("supply_status") or "NORMAL").upper()
            cat = (_clean_str(it.get("category_type")) or "原材料")[:32]
            uq = float(it.get("unit_qty") or 0.0)
            lr = float(it.get("loss_rate") or 0.0)
            cur_up = float(it.get("unit_price") or 0.0)
            cur_line = float(it.get("line_cost") or 0.0)
            if cur_line <= 0 and cur_up > 0 and status != "DNP":
                cur_line = round((uq if uq > 0 else 1.0) * (1.0 + lr / 100.0) * cur_up, 6)

            if status == "DNP":
                line_rows.append({
                    "bom_id": bid,
                    "bom_name": bom["bom_name"],
                    "item_id": it.get("id"),
                    "master_material_id": it.get("master_material_id"),
                    "category_type": cat,
                    "part_name": it.get("part_name") or "",
                    "spec": it.get("spec") or "",
                    "lcsc_code": it.get("lcsc_code") or "",
                    "supply_status": "DNP",
                    "unit_qty": uq,
                    "loss_rate": lr,
                    "current_unit_price": 0.0,
                    "current_line_cost": 0.0,
                    "optimal_supplier": "不计入",
                    "optimal_brand": "",
                    "optimal_mpn": "",
                    "optimal_unit_price": 0.0,
                    "optimal_line_cost": 0.0,
                    "savings_per_unit": 0.0,
                    "candidates_count": 0,
                    "candidates": [],
                })
                continue

            mid = it.get("master_material_id")
            eval_res = _evaluate_quote_for_qty(
                quotes_by_mat.get(int(mid), []) if mid else [],
                req_qty=1e9,
                fallback_price=cur_up,
                fallback_supplier=_clean_str(it.get("source_channel")) or "当前BOM基准价",
                include_expired=include_expired,
                max_lead_time_days=max_lead_time_days,
            )

            opt_c = eval_res["optimal"]
            pref_c = eval_res["preferred"]
            for c in eval_res["candidates"]:
                all_supplier_names.add(c["supplier_name"])

            opt_up = float(opt_c["effective_unit_price"]) if opt_c else cur_up
            pref_up = float(pref_c["effective_unit_price"]) if pref_c else cur_up

            eff_uq = uq if uq > 0 else 1.0
            opt_line = round(eff_uq * (1.0 + lr / 100.0) * opt_up, 6)
            pref_line = round(eff_uq * (1.0 + lr / 100.0) * pref_up, 6)

            cur_cat[cat] = cur_cat.get(cat, 0.0) + cur_line
            opt_cat[cat] = opt_cat.get(cat, 0.0) + opt_line
            pref_cat[cat] = pref_cat.get(cat, 0.0) + pref_line

            sup_name = opt_c["supplier_name"] if opt_c else "当前BOM基准价"
            brand_name = _clean_str(opt_c.get("brand")) if opt_c else _clean_str(it.get("brand"))
            line_save_unit = round(cur_line - opt_line, 6)

            row_entry = {
                "bom_id": bid,
                "bom_name": bom["bom_name"],
                "item_id": it.get("id"),
                "master_material_id": mid,
                "category_type": cat,
                "part_name": it.get("part_name") or "",
                "spec": it.get("spec") or "",
                "lcsc_code": it.get("lcsc_code") or "",
                "supply_status": status,
                "unit_qty": uq,
                "loss_rate": lr,
                "current_unit_price": round(cur_up, 6),
                "current_line_cost": round(cur_line, 6),
                "optimal_supplier": sup_name,
                "optimal_brand": brand_name,
                "optimal_mpn": opt_c.get("alt_mpn") or it.get("mpn") or "" if opt_c else (it.get("mpn") or ""),
                "optimal_unit_price": round(opt_up, 6),
                "optimal_effective_price": round(opt_up, 6),
                "optimal_line_cost": opt_line,
                "optimal_lead_time_days": int(opt_c["lead_time_days"]) if opt_c else 1,
                "savings_per_unit": line_save_unit,
                "candidates_count": len(eval_res["candidates"]),
                "candidates": eval_res["candidates"][:10],
            }
            line_rows.append(row_entry)

            grp_key = brand_name or sup_name
            grp = supplier_groups.setdefault(grp_key, {
                "supplier_name": grp_key,
                "item_count": 0,
                "unit_amount": 0.0,
                "items": [],
            })
            grp["item_count"] += 1
            grp["unit_amount"] += opt_line
            grp["items"].append({
                "bom_name": bom["bom_name"],
                "part_name": row_entry["part_name"],
                "spec": row_entry["spec"],
                "req_qty": round(eff_uq * (1.0 + lr / 100.0), 4),
                "unit_price": row_entry["optimal_unit_price"],
                "amount": round(opt_line, 4),
            })

        cur_tot = round(sum(cur_cat.values()), 6)
        opt_tot = round(sum(opt_cat.values()), 6)
        pref_tot = round(sum(pref_cat.values()), 6)

        total_unit_current += cur_tot
        total_unit_optimal += opt_tot
        total_unit_preferred += pref_tot

        save_unit = round(cur_tot - opt_tot, 6)
        save_pct = round((save_unit / cur_tot) * 100.0, 2) if cur_tot > 0 else 0.0

        bom_summaries.append({
            "bom_id": bid,
            "bom_name": bom["bom_name"],
            "material_bar_code": bom.get("material_bar_code") or "",
            "current_total_cost": round(cur_tot, 4),
            "optimal_total_cost": round(opt_tot, 4),
            "preferred_total_cost": round(pref_tot, 4),
            "savings_per_unit": round(save_unit, 4),
            "savings_pct": save_pct,
            "category_comparison": [
                {
                    "category": c,
                    "current_cost": round(cur_cat.get(c, 0.0), 4),
                    "optimal_cost": round(opt_cat.get(c, 0.0), 4),
                    "savings": round(cur_cat.get(c, 0.0) - opt_cat.get(c, 0.0), 4),
                }
                for c in dict.fromkeys(list(cur_cat.keys()) + list(opt_cat.keys()))
            ],
        })

    # Single-source vs multi-brand split comparison (per unit BOM)
    bundle_rankings: List[Dict[str, Any]] = []
    for sname in sorted(all_supplier_names):
        if sname == "当前BOM基准价":
            continue
        matched_cnt = 0
        total_cnt = 0
        sup_unit_cost = 0.0
        for lr in line_rows:
            if lr["supply_status"] == "DNP":
                continue
            total_cnt += 1
            eff_q = max(lr["unit_qty"], 1.0) * (1.0 + lr["loss_rate"] / 100.0)
            hit = next((c for c in lr["candidates"] if c["supplier_name"] == sname), None)
            if hit:
                matched_cnt += 1
                sup_unit_cost += eff_q * hit["effective_unit_price"]
            else:
                sup_unit_cost += lr["optimal_line_cost"]
        if matched_cnt > 0:
            bundle_rankings.append({
                "supplier_name": sname,
                "covered_items": matched_cnt,
                "total_items": total_cnt,
                "coverage_pct": round((matched_cnt / max(total_cnt, 1)) * 100.0, 1),
                "estimated_unit_total": round(sup_unit_cost, 4),
                "vs_optimal_diff": round(sup_unit_cost - total_unit_optimal, 4),
            })
    bundle_rankings.sort(key=lambda x: (-x["covered_items"], x["estimated_unit_total"]))

    sup_summary = sorted(
        [
            {
                **g,
                "unit_amount": round(g["unit_amount"], 4),
                "share_pct": round((g["unit_amount"] / total_unit_optimal) * 100.0, 1) if total_unit_optimal > 0 else 0.0,
            }
            for g in supplier_groups.values()
        ],
        key=lambda x: -x["unit_amount"],
    )

    overall_save_unit = round(total_unit_current - total_unit_optimal, 4)
    overall_save_pct = round((overall_save_unit / total_unit_current) * 100.0, 2) if total_unit_current > 0 else 0.0

    multi_cat_agg: Dict[str, Dict[str, float]] = {}
    for b in bom_summaries:
        for cc in b.get("category_comparison", []):
            cname = cc["category"]
            entry = multi_cat_agg.setdefault(cname, {"current_cost": 0.0, "optimal_cost": 0.0, "savings": 0.0})
            entry["current_cost"] += cc["current_cost"]
            entry["optimal_cost"] += cc["optimal_cost"]
            entry["savings"] += cc["savings"]

    single_bom = bom_summaries[0] if len(bom_summaries) == 1 else None
    return {
        "mode": "single" if single_bom else "multi",
        "bom_count": len(bom_summaries),
        "current_total_cost": single_bom["current_total_cost"] if single_bom else round(total_unit_current, 4),
        "optimal_total_cost": single_bom["optimal_total_cost"] if single_bom else round(total_unit_optimal, 4),
        "preferred_total_cost": single_bom["preferred_total_cost"] if single_bom else round(total_unit_preferred, 4),
        "total_unit_savings": overall_save_unit,
        "savings_pct": overall_save_pct,
        "boms": bom_summaries,
        "category_comparison": single_bom["category_comparison"] if single_bom else [
            {
                "category": cname,
                "current_cost": round(v["current_cost"], 4),
                "optimal_cost": round(v["optimal_cost"], 4),
                "savings": round(v["savings"], 4),
            }
            for cname, v in multi_cat_agg.items()
        ],
        "supplier_procurement_summary": sup_summary,
        "supplier_bundle_rankings": bundle_rankings,
        "items": line_rows,
    }


def export_optimal_bom_xlsx(analysis: Dict[str, Any]) -> bytes:
    """导出最优BOM成本对比与分品牌备料表 (.xlsx)。"""
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "最优成本对比汇总"

    hdr_fill = PatternFill(start_color="1890FF", end_color="1890FF", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)

    ws1.append(["BOM 方案", "当前单套BOM成本", "最优单套BOM成本", "单套节省(¥)", "降本比例%"])
    for col_i in range(1, 6):
        c = ws1.cell(row=1, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
    for b in analysis.get("boms", []):
        ws1.append([
            b["bom_name"], b["current_total_cost"], b["optimal_total_cost"],
            b["savings_per_unit"], b["savings_pct"],
        ])

    ws2 = wb.create_sheet("逐物料最优品牌对比明细")
    ws2.append([
        "所属BOM", "费用分类", "物料名称", "规格型号", "物料编码", "状态",
        "单套用量", "当前单价", "最优推荐品牌", "来源/渠道", "替代MPN",
        "最优单价", "单套节省(¥)",
    ])
    for col_i in range(1, 14):
        c = ws2.cell(row=1, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
    for it in analysis.get("items", []):
        ws2.append([
            it["bom_name"], it["category_type"], it["part_name"], it["spec"], it["lcsc_code"], it["supply_status"],
            it["unit_qty"], it["current_unit_price"], it.get("optimal_brand") or "", it["optimal_supplier"], it["optimal_mpn"],
            it["optimal_unit_price"], it["savings_per_unit"],
        ])

    ws3 = wb.create_sheet("分品牌单套成本汇总")
    ws3.append(["品牌 / 来源", "分配物料项数", "单套金额(¥)", "占比%", "明细清单"])
    for col_i in range(1, 6):
        c = ws3.cell(row=1, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
    for s in analysis.get("supplier_procurement_summary", []):
        for idx, sit in enumerate(s.get("items", [])):
            ws3.append([
                s["supplier_name"] if idx == 0 else "",
                s["item_count"] if idx == 0 else "",
                s["unit_amount"] if idx == 0 else "",
                f"{s['share_pct']}%" if idx == 0 else "",
                f"[{sit['bom_name']}] {sit['part_name']} {sit['spec']} × {sit['req_qty']} @ ¥{sit['unit_price']} = ¥{sit['amount']}",
            ])

    for ws in (ws1, ws2, ws3):
        for col_cells in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
            ws.column_dimensions[openpyxl.utils.get_column_letter(col_cells[0].column)].width = min(max(max_len + 4, 12), 48)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()



# ==================== 原生 jshERP 物料/库存/请购单统一引擎 ====================
BOM_CATEGORY_NAME = "BOM原材料"


def _ensure_bom_erp_category(cur, tenant_id: int) -> int:
    cur.execute(
        "SELECT id FROM jsh_material_category WHERE tenant_id = %s AND name = %s AND COALESCE(delete_flag, '0') != '1' LIMIT 1",
        (tenant_id, BOM_CATEGORY_NAME),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])
    cur.execute(
        """
        INSERT INTO jsh_material_category
          (name, category_level, parent_id, sort, serial_no, remark, create_time, update_time, tenant_id, delete_flag)
        VALUES (%s, 1, NULL, '99', 'BOMMAT', 'BOM通用物料自动归集分类', NOW(), NOW(), %s, '0')
        """,
        (BOM_CATEGORY_NAME, tenant_id),
    )
    return int(cur.lastrowid)


def list_erp_depots(tenant_id: int) -> List[Dict[str, Any]]:
    """获取 ERP 原生仓库列表（排除已删除与速卖通托管仓）。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, IFNULL(depot_code, '') AS depot_code, address, is_default, remark, COALESCE(depot_type, 'GENERAL') AS depot_type
                FROM jsh_depot
                WHERE tenant_id = %s AND COALESCE(delete_flag, '0') != '1'
                  AND name != '贴片厂寄售仓' AND name NOT LIKE '%%速卖通%%'
                ORDER BY is_default DESC, id ASC
                """,
                (tenant_id,),
            )
            out = []
            for r in cur.fetchall() or []:
                out.append({
                    "id": int(r["id"]),
                    "name": str(r.get("name") or ""),
                    "depot_code": str(r.get("depot_code") or ""),
                    "address": str(r.get("address") or ""),
                    "is_default": _bit_is_on(r.get("is_default")),
                    "remark": str(r.get("remark") or ""),
                    "depot_type": str(r.get("depot_type") or "GENERAL"),
                })
            return out


def _get_default_factory_depot_id(cur, tenant_id: int) -> int:
    """获取本厂默认仓库 ID。"""
    cur.execute(
        "SELECT id, name, is_default FROM jsh_depot WHERE tenant_id = %s AND COALESCE(delete_flag, '0') != '1' ORDER BY id ASC",
        (tenant_id,),
    )
    depots = cur.fetchall() or []
    fac_id = 0
    for d in depots:
        nm = str(d.get("name") or "")
        if "速卖通" not in nm and nm != "贴片厂寄售仓":
            if _bit_is_on(d.get("is_default")):
                return int(d["id"])
            if fac_id == 0:
                fac_id = int(d["id"])
    if not fac_id and depots:
        fac_id = int(depots[0]["id"])
    return fac_id


def _ensure_erp_material_for_bom_material(cur, tenant_id: int, mat_row: Dict[str, Any]) -> int:
    """将 cs_erp_bom_material 幂等映射/创建为 ERP 原生 jsh_material + jsh_material_extend（优先匹配已有主档，避免生成重复物料）。"""
    existing_eid = mat_row.get("erp_material_id")
    if existing_eid:
        cur.execute(
            "SELECT id FROM jsh_material WHERE id = %s AND tenant_id = %s AND COALESCE(delete_flag, '0') != '1' LIMIT 1",
            (int(existing_eid), tenant_id),
        )
        if cur.fetchone():
            return int(existing_eid)

    mid = int(mat_row["id"])
    code = (_clean_str(mat_row.get("material_code")) or f"BOMM-{mid:05d}")[:50]
    lcsc = _clean_str(mat_row.get("lcsc_code"))[:50]
    mpn = _clean_str(mat_row.get("mpn"))[:50]
    part_name = (_clean_str(mat_row.get("part_name")) or _clean_str(mat_row.get("spec")) or code)[:100]
    spec = _clean_str(mat_row.get("spec"))[:100]
    footprint = _clean_str(mat_row.get("footprint"))[:50]

    # 1. 按条码精确匹配（material_code / lcsc_code / mpn）
    candidate_codes = [c for c in dict.fromkeys([code, lcsc, mpn]) if c]
    if candidate_codes:
        ph = ",".join(["%s"] * len(candidate_codes))
        cur.execute(
            f"""
            SELECT me.material_id FROM jsh_material_extend me
            JOIN jsh_material m ON me.material_id = m.id
            WHERE me.tenant_id = %s AND me.bar_code IN ({ph})
              AND COALESCE(me.delete_Flag, '0') != '1' AND COALESCE(m.delete_flag, '0') != '1'
            ORDER BY CASE WHEN IFNULL(m.remark,'') != 'BOM物料中心自动同步' THEN 0 ELSE 1 END, m.id ASC
            LIMIT 1
            """,
            [tenant_id, *candidate_codes],
        )
        found = cur.fetchone()
        if found:
            emid = int(found["material_id"])
            cur.execute("UPDATE cs_erp_bom_material SET erp_material_id = %s WHERE id = %s", (emid, mid))
            return emid

    # 2. 按名称 + 规格/封装优先匹配已有非自动同步的 ERP 物料主档（防止产生重复物料如 MAT-00001）
    if part_name:
        cur.execute(
            """
            SELECT m.id, m.standard, m.model
            FROM jsh_material m
            WHERE m.tenant_id = %s AND m.name = %s AND COALESCE(m.delete_flag, '0') != '1'
            ORDER BY
              CASE WHEN IFNULL(m.remark,'') != 'BOM物料中心自动同步' THEN 0 ELSE 1 END,
              CASE WHEN (%s != '' AND (m.standard = %s OR %s LIKE CONCAT(m.standard, '%%') OR m.standard LIKE CONCAT(%s, '%%'))) THEN 0 ELSE 1 END,
              CASE WHEN (%s != '' AND m.model = %s) THEN 0 ELSE 1 END,
              m.id ASC
            LIMIT 1
            """,
            (tenant_id, part_name, spec, spec, spec, spec, footprint, footprint),
        )
        found_by_name = cur.fetchone()
        if found_by_name and found_by_name.get("id"):
            emid = int(found_by_name["id"])
            cur.execute("UPDATE cs_erp_bom_material SET erp_material_id = %s WHERE id = %s", (emid, mid))
            return emid

    cat_id = _ensure_bom_erp_category(cur, tenant_id)
    brand = _clean_str(mat_row.get("brand"))[:50]
    unit = (_clean_str(mat_row.get("unit")) or "PCS")[:20]
    std_price = round(float(mat_row.get("std_price") or 0.0), 6)

    cur.execute(
        """
        INSERT INTO jsh_material
          (category_id, name, mfrs, model, standard, brand, mnemonic, unit, remark, enabled,
           enable_serial_number, enable_batch_number, material_type, tenant_id, delete_flag)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'BOM物料中心自动同步', b'1', '0', '0', 'MATERIAL', %s, '0')
        """,
        (cat_id, part_name, _clean_str(mat_row.get("default_supplier"))[:50], footprint, spec, brand, code, unit, tenant_id),
    )
    emid = int(cur.lastrowid)
    cur.execute(
        """
        INSERT INTO jsh_material_extend
          (material_id, bar_code, commodity_unit, purchase_decimal, commodity_decimal, wholesale_decimal, low_decimal,
           default_flag, create_time, update_time, tenant_id, delete_Flag)
        VALUES (%s, %s, %s, %s, 0, 0, 0, '1', NOW(), NOW(), %s, '0')
        """,
        (emid, code, unit, std_price, tenant_id),
    )
    cur.execute("UPDATE cs_erp_bom_material SET erp_material_id = %s WHERE id = %s", (emid, mid))
    return emid


def _sync_all_bom_materials_to_erp(cur) -> None:
    cur.execute("SELECT * FROM cs_erp_bom_material WHERE erp_material_id IS NULL ORDER BY id ASC")
    for row in cur.fetchall() or []:
        tid = int(row.get("tenant_id") or 63)
        _ensure_erp_material_for_bom_material(cur, tid, row)


def _next_depot_bill_no(cur, prefix: str) -> str:
    cur.execute("SELECT current_val, increment_val FROM jsh_sequence WHERE seq_name = 'depot_number_seq' FOR UPDATE")
    row = cur.fetchone()
    if not row:
        nxt = 1000
        cur.execute(
            "INSERT INTO jsh_sequence (seq_name, min_value, max_value, current_val, increment_val, remark) VALUES ('depot_number_seq', 1, 999999999999999999, %s, 1, '单据编号sequence')",
            (nxt,),
        )
    else:
        nxt = int(row.get("current_val") or 0) + int(row.get("increment_val") or 1)
        cur.execute("UPDATE jsh_sequence SET current_val = %s WHERE seq_name = 'depot_number_seq'", (nxt,))
    return f"{prefix}{nxt:011d}"


def _get_live_erp_stock_map(cur, tenant_id: int, erp_material_ids: List[int]) -> Dict[int, float]:
    """从 jsh_material_current_stock 实时汇总每个物料的本厂仓库实时库存。"""
    ids = list({int(x) for x in (erp_material_ids or []) if x})
    if not ids:
        return {}
    cur.execute(
        "SELECT id, name FROM jsh_depot WHERE tenant_id = %s AND COALESCE(delete_flag, '0') != '1'",
        (tenant_id,),
    )
    excluded_ids = {int(d["id"]) for d in (cur.fetchall() or []) if "速卖通" in str(d.get("name") or "") or str(d.get("name") or "") == "贴片厂寄售仓"}

    ph = ",".join(["%s"] * len(ids))
    cur.execute(
        f"""
        SELECT material_id, depot_id, COALESCE(current_number, 0) AS qty
        FROM jsh_material_current_stock
        WHERE tenant_id = %s AND material_id IN ({ph}) AND COALESCE(delete_flag, '0') != '1'
        """,
        [tenant_id, *ids],
    )
    fac_map: Dict[int, float] = {}
    for r in cur.fetchall() or []:
        emid = int(r["material_id"])
        did = int(r["depot_id"] or 0)
        q = float(r.get("qty") or 0.0)
        if did not in excluded_ids:
            fac_map[emid] = round(fac_map.get(emid, 0.0) + q, 4)
    return {emid: fac_map.get(emid, 0.0) for emid in ids}


def _get_material_extend_id(cur, tenant_id: int, erp_material_id: int) -> Tuple[int, str]:
    cur.execute(
        """
        SELECT id, commodity_unit FROM jsh_material_extend
        WHERE tenant_id = %s AND material_id = %s AND COALESCE(delete_Flag, '0') != '1'
        ORDER BY default_flag DESC, id ASC LIMIT 1
        """,
        (tenant_id, int(erp_material_id)),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"]), str(row.get("commodity_unit") or "PCS")
    return 0, "PCS"


def calculate_bom_prep_plan(
    tenant_id: int,
    bom_plans: List[Dict[str, Any]],
    order_type: str = "PURCHASE",
    include_loss: bool = True,
    include_exclusive_parts: bool = False,
) -> Dict[str, Any]:
    """按 BOM 配方与计划套数，实时读取 ERP 原生 jsh_material_current_stock 计算缺口。"""
    otype = str(order_type or "PURCHASE").upper()
    if otype not in ("PURCHASE", "SMT_ISSUE"):
        otype = "PURCHASE"

    clean_plans: List[Dict[str, Any]] = []
    for p in (bom_plans or []):
        bid = int(p.get("bom_id") or 0)
        qty = float(p.get("qty") or 0.0)
        if bid > 0 and qty > 0:
            clean_plans.append({"bom_id": bid, "qty": qty})
    if not clean_plans:
        raise ValueError("请至少选择一个成品 BOM 配方并填写大于 0 的套数")

    bom_ids = list({p["bom_id"] for p in clean_plans})
    qty_by_bom: Dict[int, float] = {}
    for p in clean_plans:
        qty_by_bom[p["bom_id"]] = qty_by_bom.get(p["bom_id"], 0.0) + p["qty"]

    with _erp_db() as conn:
        with conn.cursor() as cur:
            ph = ",".join(["%s"] * len(bom_ids))
            cur.execute(f"SELECT id, bom_name, material_bar_code, material_name FROM cs_erp_bom WHERE tenant_id = %s AND id IN ({ph})", [tenant_id, *bom_ids])
            boms_map = {int(r["id"]): _row_dict(r) for r in cur.fetchall()}
            if not boms_map:
                raise ValueError("未找到有效的 BOM 配方")

            cur.execute(f"SELECT * FROM cs_erp_bom_item WHERE bom_id IN ({ph}) AND is_valid = 0 ORDER BY bom_id ASC, id ASC", bom_ids)
            raw_items = [_row_dict(r) for r in cur.fetchall()]

            mat_ids = list({int(it["master_material_id"]) for it in raw_items if it.get("master_material_id")})
            mats_map: Dict[int, Dict[str, Any]] = {}
            mats_by_key: Dict[str, Dict[str, Any]] = {}
            if mat_ids:
                ph_m = ",".join(["%s"] * len(mat_ids))
                cur.execute(f"SELECT * FROM cs_erp_bom_material WHERE tenant_id = %s AND id IN ({ph_m})", [tenant_id, *mat_ids])
                for r in cur.fetchall():
                    d = _row_dict(r)
                    mats_map[int(d["id"])] = d
                    if d.get("match_key"):
                        mats_by_key[str(d["match_key"])] = d
            unlinked_keys = list({
                _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", ""))
                for it in raw_items if not it.get("master_material_id")
            })
            unlinked_keys = [k for k in unlinked_keys if k and k not in mats_by_key]
            if unlinked_keys:
                ph_k = ",".join(["%s"] * len(unlinked_keys))
                cur.execute(f"SELECT * FROM cs_erp_bom_material WHERE tenant_id = %s AND match_key IN ({ph_k})", [tenant_id, *unlinked_keys])
                for r in cur.fetchall():
                    d = _row_dict(r)
                    mats_map[int(d["id"])] = d
                    if d.get("match_key"):
                        mats_by_key[str(d["match_key"])] = d

            erp_mids = []
            for m in mats_map.values():
                emid = _ensure_erp_material_for_bom_material(cur, tenant_id, m)
                m["erp_material_id"] = emid
                erp_mids.append(emid)
            live_stk = _get_live_erp_stock_map(cur, tenant_id, erp_mids)
        conn.commit()

    agg: Dict[str, Dict[str, Any]] = {}
    for it in raw_items:
        if str(it.get("supply_status") or "NORMAL").upper() == "DNP":
            continue
        scope = _infer_item_scope(it.get("part_name"), it.get("spec"), explicit_scope=it.get("item_scope"))
        if scope == "EXCLUSIVE":
            if otype == "SMT_ISSUE":
                continue
            if _is_exclusive_fee_only(it.get("part_name"), it.get("spec")):
                continue
            if not include_exclusive_parts:
                continue
        bid = int(it["bom_id"])
        plan_sets = float(qty_by_bom.get(bid) or 0.0)
        if plan_sets <= 0:
            continue
        mid = int(it["master_material_id"]) if it.get("master_material_id") else None
        mat = mats_map.get(mid) if mid else None
        if not mat:
            mk = _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", ""))
            mat = mats_by_key.get(mk)
            if mat:
                mid = int(mat["id"])
        emid = int((mat or {}).get("erp_material_id") or 0) or None
        key = f"M:{mid}" if mid else ("K:" + _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", "")))

        unit_qty = float(it.get("unit_qty") or 0.0)
        loss_rate = float(it.get("loss_rate") or 0.0) if include_loss else 0.0
        need_qty = plan_sets * unit_qty * (1.0 + loss_rate / 100.0)
        unit_price = float(it.get("unit_price") or 0.0) or float(it.get("tax_excl_unit_price") or 0.0) or float((mat or {}).get("std_price") or 0.0)
        sup_name = _clean_str(it.get("source_channel")) or _clean_str((mat or {}).get("default_supplier")) or ""
        fac_q = live_stk.get(emid, 0.0) if emid else 0.0

        if key not in agg:
            agg[key] = {
                "material_id": mid,
                "erp_material_id": emid,
                "material_code": _clean_str((mat or {}).get("material_code")) or _clean_str(it.get("lcsc_code")),
                "part_name": _clean_str((mat or {}).get("part_name")) or _clean_str(it.get("part_name")),
                "spec": _clean_str((mat or {}).get("spec")) or _clean_str(it.get("spec")),
                "footprint": _clean_str((mat or {}).get("footprint")) or _clean_str(it.get("footprint")),
                "brand": _clean_str((mat or {}).get("brand")) or _clean_str(it.get("brand")),
                "supplier_name": sup_name,
                "unit": _clean_str((mat or {}).get("unit")) or _clean_str(it.get("unit")) or "PCS",
                "pack_qty": max(1.0, float((mat or {}).get("pack_qty") or it.get("pack_qty") or 1.0)),
                "pack_unit": _clean_str((mat or {}).get("pack_unit") or "盘") or "盘",
                "factory_stock": fac_q,
                "req_qty": 0.0,
                "unit_price": unit_price,
                "bom_sources": [],
            }
        rec = agg[key]
        rec["req_qty"] += need_qty
        if not rec["supplier_name"] and sup_name:
            rec["supplier_name"] = sup_name
        if rec["unit_price"] <= 0 and unit_price > 0:
            rec["unit_price"] = unit_price
        bname = (boms_map.get(bid) or {}).get("bom_name") or f"BOM#{bid}"
        rec["bom_sources"].append(f"{bname}({plan_sets:g}套×{unit_qty:g})")

    items_out: List[Dict[str, Any]] = []
    total_amount = 0.0
    for rec in agg.values():
        req_qty = int(math.ceil(rec["req_qty"]))
        fac_stk = float(rec["factory_stock"] or 0.0)
        shortage = max(0, int(math.ceil(max(0.0, req_qty - fac_stk))))
        pq = float(rec.get("pack_qty") or 1.0)
        pu = _clean_str(rec.get("pack_unit") or "盘") or "盘"
        p_qty, p_packs, surplus = compute_mpq_purchase_qty(shortage, pack_qty=pq)
        amt = round(p_qty * float(rec["unit_price"] or 0.0), 6)
        total_amount += amt
        mpq_remark = ""
        if shortage > 0 and pq > 1.0:
            mpq_remark = f"净缺口 {shortage:g} {rec['unit']} → 按最小包装 {pq:g} {rec['unit']}/{pu} 整包请购 {p_packs} {pu}（{p_qty:g} {rec['unit']}），预计结余 {surplus:g} {rec['unit']}"
        items_out.append({
            "material_id": rec["material_id"],
            "erp_material_id": rec["erp_material_id"],
            "material_code": rec["material_code"],
            "part_name": rec["part_name"],
            "spec": rec["spec"],
            "footprint": rec["footprint"],
            "brand": rec["brand"],
            "supplier_name": rec["supplier_name"],
            "unit": rec["unit"],
            "pack_qty": pq,
            "pack_unit": pu,
            "req_qty": req_qty,
            "factory_stock": fac_stk,
            "net_shortage_qty": shortage,
            "plan_qty": p_qty,
            "purchase_packs": p_packs,
            "surplus_qty": surplus,
            "remark": mpq_remark,
            "unit_price": round(float(rec["unit_price"] or 0.0), 6),
            "amount": amt,
            "bom_sources": "；".join(rec["bom_sources"][:6]),
        })

    plan_summary = [
        {"bom_id": p["bom_id"], "bom_name": (boms_map.get(p["bom_id"]) or {}).get("bom_name") or f"BOM#{p['bom_id']}", "qty": p["qty"]}
        for p in clean_plans
    ]
    return {
        "order_type": otype,
        "plans": plan_summary,
        "item_count": len(items_out),
        "total_amount": round(total_amount, 6),
        "items": items_out,
    }


def create_native_purchase_apply(
    tenant_id: int,
    items: List[Dict[str, Any]],
    remark: str = "",
    creator_id: Optional[int] = None,
    operator_name: str = "",
    plan_id: Optional[int] = None,
) -> Dict[str, Any]:
    """直接生成 jshERP 原生「请购单 (QGD...)」，默认状态为「未审核 (status=0)」，无缝衔接后续审核 -> 转采购订单 -> 转采购入库 -> 采购退货。"""
    valid_items = [x for x in (items or []) if float(x.get("qty") or x.get("plan_qty") or 0.0) > 0]
    if not valid_items:
        raise ValueError("没有需要请购的缺料明细（数量均 <= 0）")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            bill_no = _next_depot_bill_no(cur, "QGD")
            total_price = 0.0
            detail_rows = []
            for it in valid_items:
                qty = int(math.ceil(float(it.get("qty") or it.get("plan_qty") or 0.0)))
                uprice = round(float(it.get("unit_price") or 0.0), 6)
                emid = int(it.get("erp_material_id") or 0)
                if not emid and it.get("material_id"):
                    cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (int(it["material_id"]), tenant_id))
                    mrow = cur.fetchone()
                    if mrow:
                        emid = _ensure_erp_material_for_bom_material(cur, tenant_id, mrow)
                if not emid and (_clean_str(it.get("spec")) or _clean_str(it.get("part_name"))):
                    new_mid = _resolve_master_material_id(cur, tenant_id, it, create_if_missing=True)
                    if new_mid:
                        cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (int(new_mid), tenant_id))
                        mrow = cur.fetchone()
                        if mrow:
                            emid = _ensure_erp_material_for_bom_material(cur, tenant_id, mrow)
                if not emid:
                    continue
                me_id, unit_str = _get_material_extend_id(cur, tenant_id, emid)
                all_p = round(qty * uprice, 6)
                total_price += all_p
                pq = max(1.0, float(it.get("pack_qty") or 1.0))
                pu = _clean_str(it.get("pack_unit") or "个")[:32] or "个"
                pc = int(it.get("purchase_packs") or math.ceil(qty / pq))
                nsq = round(float(it.get("net_shortage_qty") if it.get("net_shortage_qty") is not None else qty), 4)
                detail_rows.append((emid, me_id or None, unit_str, qty, qty, uprice, all_p, _clean_str(it.get("remark"))[:200], pq, pu, pc, nsq))

            if not detail_rows:
                raise ValueError("未能匹配到有效的 ERP 物料，无法生成请购单")

            # 方案 B：生产计划生成的请购单直接写入 V2 领域表 erp_purchase_apply / erp_purchase_apply_item，不再写入 jsh_depot_head
            cur.execute("SELECT plan_no FROM cs_erp_production_plan WHERE id = %s LIMIT 1", (int(plan_id),)) if plan_id else None
            plan_no_val = str((cur.fetchone() or {}).get("plan_no") or "") if plan_id else ""
            cur.execute(
                """
                INSERT INTO erp_purchase_apply
                  (tenant_id, apply_no, plan_no, total_amount, audit_status, audit_remark, exec_status,
                   remark, creator_id, create_user, update_user, is_valid)
                VALUES (%s, %s, %s, %s, 0, '', 0, %s, %s, %s, %s, 0)
                """,
                (tenant_id, bill_no, plan_no_val, round(total_price, 6), _clean_str(remark)[:500], creator_id, operator_name[:64], operator_name[:64]),
            )
            hid = int(cur.lastrowid)
            from backend.erp_v2_orders import v2_get_material_center_supplier_quotes
            mc_quotes = v2_get_material_center_supplier_quotes(tenant_id, [int(r[0]) for r in detail_rows], cur=cur)
            item_inserts = []
            for emid, me_id, unit_str, qty, _bq, uprice, all_p, rem, pq, pu, pc, nsq in detail_rows:
                qs = mc_quotes.get(int(emid), [])
                ds = qs[0]["supplierId"] if qs else None
                if not ds:
                    cur.execute("SELECT default_supplier_id FROM jsh_material WHERE id = %s LIMIT 1", (emid,))
                    ds = (cur.fetchone() or {}).get("default_supplier_id")
                item_inserts.append((tenant_id, hid, emid, me_id, ds, unit_str, qty, uprice, all_p, rem[:255], pq, pu, pc, nsq, operator_name[:64], operator_name[:64]))
            cur.executemany(
                """
                INSERT INTO erp_purchase_apply_item
                  (tenant_id, apply_id, material_id, material_extend_id, default_supplier_id,
                   unit, qty, unit_price, amount, remark, pack_qty, pack_unit, pack_count, net_shortage_qty,
                   create_user, update_user, is_valid)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                """,
                item_inserts,
            )
            if plan_id:
                cur.execute(
                    "UPDATE cs_erp_production_plan SET apply_bill_no = %s, update_user = %s WHERE id = %s AND tenant_id = %s",
                    (bill_no, operator_name[:64], int(plan_id), tenant_id),
                )
        conn.commit()

    return {
        "id": hid,
        "bill_no": bill_no,
        "status": "0",
        "item_count": len(detail_rows),
        "total_amount": round(total_price, 6),
    }


def _trace_native_procurement_chain(cur, tenant_id: int, apply_nos: List[str]) -> Dict[str, Dict[str, Any]]:
    """根据原生请购单号 QGD... 实时追踪全链路：请购单 -> 采购订单 -> 采购入库 -> 采购退货。"""
    clean_nos = list({str(x).strip() for x in (apply_nos or []) if str(x or "").strip()})
    if not clean_nos:
        return {}
    ph = ",".join(["%s"] * len(clean_nos))
    # 方案 B：请购单与采购订单从 V2 领域表读取，采购入库与退货从仓储凭证表 jsh_depot_head 读取
    cur.execute(
        f"""
        SELECT id, apply_no AS number, CAST(audit_status AS CHAR) AS status, exec_status,
               total_amount AS total_price, create_time AS oper_time, remark
        FROM erp_purchase_apply
        WHERE tenant_id = %s AND apply_no IN ({ph}) AND is_valid = 0
        """,
        [tenant_id, *clean_nos],
    )
    apply_map = {str(r["number"]): _row_dict(r) for r in cur.fetchall() or []}

    cur.execute(
        f"""
        SELECT id, po_no AS number, order_status,
               CASE WHEN order_status IN ('PENDING_AUDIT') THEN '0'
                    WHEN order_status IN ('AUDIT_REJECTED', 'FINANCE_REJECTED') THEN '4'
                    ELSE '1' END AS status,
               CASE WHEN order_status = 'COMPLETED_IN' THEN 2
                    WHEN order_status = 'PARTIAL_IN' THEN 4
                    WHEN order_status = 'SHIPPED' THEN 3
                    WHEN order_status = 'PURCHASING' THEN 1
                    ELSE 0 END AS exec_status,
               total_amount AS total_price, apply_no AS link_apply, create_time AS oper_time
        FROM erp_purchase_order
        WHERE tenant_id = %s AND apply_no IN ({ph}) AND is_valid = 0
        """,
        [tenant_id, *clean_nos],
    )
    po_rows = [_row_dict(r) for r in cur.fetchall() or []]
    po_by_apply: Dict[str, List[Dict[str, Any]]] = {}
    po_nos = []
    for p in po_rows:
        la = str(p.get("link_apply") or "")
        po_by_apply.setdefault(la, []).append(p)
        if p.get("number"):
            po_nos.append(str(p["number"]))

    in_by_po: Dict[str, List[Dict[str, Any]]] = {}
    in_nos = []
    if po_nos:
        ph_p = ",".join(["%s"] * len(po_nos))
        cur.execute(
            f"""
            SELECT id, number, status, total_price, link_number, oper_time
            FROM jsh_depot_head
            WHERE tenant_id = %s AND type = '入库' AND sub_type = '采购' AND link_number IN ({ph_p}) AND COALESCE(delete_flag, '0') != '1'
            """,
            [tenant_id, *po_nos],
        )
        for r in cur.fetchall() or []:
            d = _row_dict(r)
            in_by_po.setdefault(str(d.get("link_number") or ""), []).append(d)
            if d.get("number"):
                in_nos.append(str(d["number"]))

    back_by_in: Dict[str, List[Dict[str, Any]]] = {}
    if in_nos:
        ph_i = ",".join(["%s"] * len(in_nos))
        cur.execute(
            f"""
            SELECT id, number, status, total_price, link_number, oper_time
            FROM jsh_depot_head
            WHERE tenant_id = %s AND type = '出库' AND sub_type = '采购退货' AND link_number IN ({ph_i}) AND COALESCE(delete_flag, '0') != '1'
            """,
            [tenant_id, *in_nos],
        )
        for r in cur.fetchall() or []:
            d = _row_dict(r)
            back_by_in.setdefault(str(d.get("link_number") or ""), []).append(d)

    out: Dict[str, Dict[str, Any]] = {}
    for ano in clean_nos:
        ah = apply_map.get(ano)
        pos = po_by_apply.get(ano, [])
        ins = []
        backs = []
        for p in pos:
            p_ins = in_by_po.get(str(p.get("number") or ""), [])
            ins.extend(p_ins)
            for ib in p_ins:
                backs.extend(back_by_in.get(str(ib.get("number") or ""), []))
        out[ano] = {
            "apply_bill_no": ano,
            "apply_status": str((ah or {}).get("status") or ""),
            "apply_exists": bool(ah),
            "po_bills": [{"number": x["number"], "status": str(x.get("status") or "")} for x in pos],
            "in_bills": [{"number": x["number"], "status": str(x.get("status") or "")} for x in ins],
            "back_bills": [{"number": x["number"], "status": str(x.get("status") or "")} for x in backs],
        }
    return out


# ==================== 生产管理（生产计划：BOM物料需求快照 + 自动生成未审核原生请购单 QGD） ====================
def _gen_production_plan_no(cur, tenant_id: int) -> str:
    day = datetime.date.today().strftime("%Y%m%d")
    like = f"PP-{day}-%"
    cur.execute("SELECT COUNT(*) AS cnt FROM cs_erp_production_plan WHERE tenant_id = %s AND plan_no LIKE %s", (tenant_id, like))
    cnt = int((cur.fetchone() or {}).get("cnt") or 0) + 1
    return f"PP-{day}-{cnt:03d}"


def list_production_plans(
    tenant_id: int,
    q: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
    page_size: int = 20,
    is_valid: str = "0",
    only_available_for_outsource: bool = False,
) -> Dict[str, Any]:
    safe_page = max(1, int(page or 1))
    safe_size = min(max(1, int(page_size or 20)), 200)
    offset = (safe_page - 1) * safe_size

    iv = str(is_valid or "0").strip().lower()
    clauses = ["tenant_id = %s"]
    if iv == "1":
        clauses.append("is_valid = 1")
    elif iv != "all":
        clauses.append("is_valid = 0")
    params: List[Any] = [tenant_id]
    if only_available_for_outsource:
        # 1 个生产计划允许拆出多条委外加工单（分厂并行 / 半成品->成品多工序），仅过滤已完工/已取消的计划
        clauses.append("UPPER(IFNULL(status, '')) NOT IN ('COMPLETED', 'CANCELLED')")
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        clauses.append("(plan_no LIKE %s OR plan_name LIKE %s OR bom_name LIKE %s OR material_bar_code LIKE %s OR material_name LIKE %s OR apply_bill_no LIKE %s)")
        params.extend([like, like, like, like, like, like])
    st = (status or "").strip().upper()
    if st:
        clauses.append("status = %s")
        params.append(st)
    if (date_from or "").strip():
        clauses.append("create_time >= %s")
        params.append(date_from.strip() + " 00:00:00")
    if (date_to or "").strip():
        clauses.append("create_time <= %s")
        params.append(date_to.strip() + " 23:59:59")

    where_sql = " AND ".join(clauses)
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS total FROM cs_erp_production_plan WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("total") or 0)
            cur.execute(
                f"""
                SELECT * FROM cs_erp_production_plan
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT %s OFFSET %s
                """,
                [*params, safe_size, offset],
            )
            items = [_row_dict(r) for r in cur.fetchall()]
            apply_nos = [str(x.get("apply_bill_no") or "") for x in items if x.get("apply_bill_no")]
            chain_map = _trace_native_procurement_chain(cur, tenant_id, apply_nos)
            plan_nos = [str(x.get("plan_no") or "") for x in items if x.get("plan_no")]
            wo_map: Dict[str, List[str]] = {}
            if plan_nos:
                ph_p = ",".join(["%s"] * len(plan_nos))
                cur.execute(
                    f"""
                    SELECT plan_no, wo_no FROM erp_outsource_order
                    WHERE tenant_id = %s AND plan_no IN ({ph_p}) AND is_valid = 0
                    ORDER BY id ASC
                    """,
                    [tenant_id, *plan_nos],
                )
                for wr in (cur.fetchall() or []):
                    pno = str(wr.get("plan_no") or "")
                    wno = str(wr.get("wo_no") or "")
                    if pno and wno:
                        wo_map.setdefault(pno, []).append(wno)
            for it in items:
                ano = str(it.get("apply_bill_no") or "")
                pno = str(it.get("plan_no") or "")
                wos = wo_map.get(pno, [])
                it["procurement_chain"] = chain_map.get(ano) if ano else None
                it["outsource_wo_no"] = wos[-1] if wos else ""
                it["outsource_wo_nos"] = wos
                it["outsource_count"] = len(wos)
    return {"items": items, "total": total, "page": safe_page, "page_size": safe_size}


def get_production_plan_detail(tenant_id: int, plan_id: int) -> Optional[Dict[str, Any]]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_production_plan WHERE id = %s AND tenant_id = %s AND is_valid = 0", (int(plan_id), tenant_id))
            head = cur.fetchone()
            if not head:
                return None
            d = _row_dict(head) or {}
            cur.execute(
                """
                SELECT pi.*, IFNULL(jm.position, '') AS shelf_position
                FROM cs_erp_production_plan_item pi
                LEFT JOIN cs_erp_bom_material bm ON bm.id = pi.material_id
                LEFT JOIN jsh_material jm ON jm.id = bm.erp_material_id
                WHERE pi.plan_id = %s AND pi.is_valid = 0
                ORDER BY CASE WHEN IFNULL(jm.position, '') = '' THEN 1 ELSE 0 END, jm.position ASC, pi.id ASC
                """,
                (int(plan_id),),
            )
            d["items"] = [_row_dict(r) for r in cur.fetchall()]
            ano = str(d.get("apply_bill_no") or "")
            if ano:
                d["procurement_chain"] = _trace_native_procurement_chain(cur, tenant_id, [ano]).get(ano)
            return d


def create_production_plan(
    tenant_id: int,
    payload: Dict[str, Any],
    operator_name: str = "",
    creator_id: Optional[int] = None,
) -> Dict[str, Any]:
    """根据选定的 BOM 清单与计划生产数量创建生产计划，实时对比 ERP 原生库存并自动生成未审核的原生「请购单 (QGD)」。"""
    bom_id = int(payload.get("bom_id") or 0)
    plan_qty = int(payload.get("plan_qty") or 0)
    if bom_id <= 0:
        raise ValueError("请选择对应的 BOM 清单")
    if plan_qty <= 0:
        raise ValueError("计划生产数量必须为正整数")

    bom_detail = get_erp_bom_detail(bom_id, tenant_id=tenant_id)
    if not bom_detail:
        raise ValueError("未找到对应的 BOM 清单")

    bom_name = _clean_str(bom_detail.get("bom_name"))
    plan_name = _clean_str(payload.get("plan_name"))[:200] or f"{bom_name} × {plan_qty}套"
    notes = _clean_str(payload.get("notes"))

    raw_items = bom_detail.get("items") or []
    snap_rows = []
    total_est = 0.0
    for it in raw_items:
        if str(it.get("supply_status") or "NORMAL").upper() == "DNP":
            continue
        u_qty = max(1, int(math.ceil(float(it.get("unit_qty") or 1.0))))
        loss = max(0.0, float(it.get("loss_rate") or 0.0))
        req_qty = int(math.ceil(plan_qty * u_qty * (1.0 + loss / 100.0)))
        u_price = float(it.get("unit_price") or 0.0)
        te_price = float(it.get("tax_excl_unit_price") or 0.0)
        eff_p = u_price if u_price > 0 else te_price
        sub_amt = round(req_qty * eff_p, 6)
        total_est += sub_amt
        snap_rows.append((
            str(it.get("item_scope") or "SHARED").upper(),
            int(it["master_material_id"]) if it.get("master_material_id") else None,
            _clean_str(it.get("part_name"))[:120],
            _clean_str(it.get("spec"))[:255],
            _clean_str(it.get("designator")),
            _clean_str(it.get("footprint"))[:120],
            _clean_str(it.get("brand"))[:120],
            _clean_str(it.get("source_channel"))[:120],
            max(1.0, float(it.get("pack_qty") or 1.0)),
            u_qty,
            loss,
            req_qty,
            u_price,
            te_price,
            sub_amt,
            _clean_str(it.get("remark"))[:255],
        ))

    unit_bom_cost = round(total_est / plan_qty, 6) if plan_qty > 0 else 0.0

    with _erp_db() as conn:
        with conn.cursor() as cur:
            plan_no = _gen_production_plan_no(cur, tenant_id)
            cur.execute(
                """
                INSERT INTO cs_erp_production_plan (
                  tenant_id, plan_no, plan_name, bom_id, bom_name,
                  material_bar_code, material_name, plan_qty, item_count,
                  unit_bom_cost, total_est_cost, status, notes, operator_name, create_user, update_user
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PENDING',%s,%s,%s,%s)
                """,
                (
                    tenant_id, plan_no, plan_name, bom_id, bom_name[:200],
                    _clean_str(bom_detail.get("material_bar_code"))[:64],
                    _clean_str(bom_detail.get("material_name"))[:200],
                    plan_qty, len(snap_rows), unit_bom_cost, round(total_est, 6),
                    notes, operator_name[:64], operator_name[:64], operator_name[:64],
                ),
            )
            pid = int(cur.lastrowid)
            if snap_rows:
                cur.executemany(
                    """
                    INSERT INTO cs_erp_production_plan_item (
                      plan_id, item_scope, material_id, part_name, spec, designator, footprint,
                      brand, supplier_name, pack_qty, unit_qty, loss_rate, req_qty,
                      unit_price, tax_excl_unit_price, subtotal_amount, remark
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    [(pid, *r) for r in snap_rows],
                )
        conn.commit()

    res = get_production_plan_detail(tenant_id, pid) or {"id": pid, "plan_no": plan_no}

    # 统一按最小购买数量生成未审核的原生「请购单 (QGD)」
    if bool(payload.get("auto_generate_purchase", True)):
        try:
            prep_calc = calculate_bom_prep_plan(
                tenant_id=tenant_id,
                bom_plans=[{"bom_id": bom_id, "qty": plan_qty}],
                order_type="PURCHASE",
                include_loss=True,
                include_exclusive_parts=True,
            )
            calc_items = prep_calc.get("items") or []
            need_items = [x for x in calc_items if float(x.get("plan_qty") or 0.0) > 0]

            if need_items:
                apply_res = create_native_purchase_apply(
                    tenant_id=tenant_id,
                    items=need_items,
                    remark=f"生产计划 {plan_no} ({bom_name} × {plan_qty}套) 按最小购买数量请购",
                    creator_id=creator_id,
                    operator_name=operator_name,
                    plan_id=pid,
                )
                res["apply_bill_no"] = apply_res["bill_no"]
                res["generated_purchase_apply"] = apply_res
            else:
                res["generated_purchase_apply"] = None
        except Exception:
            res["generated_purchase_apply"] = None

    return res


def update_production_plan_status(tenant_id: int, plan_id: int, status: str) -> Dict[str, Any]:
    st = str(status or "").strip().upper()
    if st not in ("PENDING", "IN_PROGRESS", "COMPLETED", "CANCELLED"):
        raise ValueError("不支持的生产计划状态")
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT plan_no FROM cs_erp_production_plan WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1", (int(plan_id), tenant_id))
            prow = cur.fetchone()
            if not prow:
                raise ValueError("未找到对应的生产计划")
            if st == "CANCELLED":
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM erp_outsource_order
                    WHERE tenant_id = %s AND plan_no = %s AND is_valid = 0
                      AND UPPER(IFNULL(status, '')) IN ('ISSUED', 'PARTIAL_DONE', 'COMPLETED')
                    """,
                    (tenant_id, str(prow.get("plan_no") or "")),
                )
                if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
                    raise ValueError("该生产计划下已有已发料或已完工的委外加工单，不允许取消")
            cur.execute(
                "UPDATE cs_erp_production_plan SET status = %s WHERE id = %s AND tenant_id = %s",
                (st, int(plan_id), tenant_id),
            )
        conn.commit()
    return get_production_plan_detail(tenant_id, int(plan_id)) or {}


def delete_production_plan(tenant_id: int, plan_id: int) -> bool:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE cs_erp_production_plan_item SET is_valid = 1 WHERE plan_id = %s AND is_valid = 0", (int(plan_id),))
            cur.execute("UPDATE cs_erp_production_plan SET is_valid = 1 WHERE id = %s AND tenant_id = %s AND is_valid = 0", (int(plan_id), tenant_id))
            ok = cur.rowcount > 0
        conn.commit()
    return ok


# ==============================================================================
# BOM 多格式附件管理（支持 PDF / Excel / CSV / Word / 图片 / Gerber / PCB / CAD / 压缩包）
# ==============================================================================

ALLOWED_BOM_ATTACHMENT_EXTS = {
    ".pdf", ".xls", ".xlsx", ".csv", ".doc", ".docx", ".txt", ".md",
    ".ts", ".js", ".json", ".py", ".c", ".h", ".cpp", ".yaml", ".yml", ".xml", ".bin", ".hex", ".log", ".ini",
    ".png", ".jpg", ".jpeg", ".webp", ".svg",
    ".zip", ".rar", ".7z",
    ".gbr", ".gerber", ".pcb", ".sch", ".dxf", ".dwg", ".step", ".stp", ".stl", ".bin", ".hex",
}
MAX_BOM_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50MB per file


def _bom_attachments_root() -> Path:
    from backend.host_config import UPLOADS_DIR
    root = (UPLOADS_DIR / "bom_attachments").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def list_bom_attachments(bom_id: int, tenant_id: int = 63) -> List[Dict[str, Any]]:
    ensure_erp_bom_schema_and_menu()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, bom_id, file_name, file_ext, file_size, mime_type, remark, create_user, create_time
                FROM cs_erp_bom_attachment
                WHERE tenant_id = %s AND bom_id = %s AND is_valid = 0
                ORDER BY id DESC
                """,
                (int(tenant_id), int(bom_id)),
            )
            return [_row_dict(r) for r in (cur.fetchall() or [])]


def save_bom_attachments(
    bom_id: int,
    files_payload: List[Tuple[str, bytes, str]],
    tenant_id: int = 63,
    operator_name: str = "",
    remark: str = "",
) -> List[Dict[str, Any]]:
    """批量保存多格式 BOM 附件（支持单次上传多个不同格式文件）。"""
    import uuid

    ensure_erp_bom_schema_and_menu()
    if not files_payload:
        raise ValueError("请至少选择一个附件文件")
    root = _bom_attachments_root()
    bom_dir = (root / f"tenant_{int(tenant_id)}" / f"bom_{int(bom_id)}").resolve()
    bom_dir.mkdir(parents=True, exist_ok=True)

    saved_records: List[Dict[str, Any]] = []
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM cs_erp_bom WHERE id = %s AND tenant_id = %s AND is_valid = 0 LIMIT 1",
                (int(bom_id), int(tenant_id)),
            )
            if not cur.fetchone():
                raise ValueError("关联的 BOM 方案不存在")

            for orig_name, content, mime_type in files_payload:
                clean_name = Path(str(orig_name or "attachment")).name.strip()
                if not clean_name:
                    clean_name = "attachment"
                ext = Path(clean_name).suffix.lower()
                if ext not in ALLOWED_BOM_ATTACHMENT_EXTS:
                    raise ValueError(f"不支持的文件格式「{ext or '无后缀'}」：{clean_name}（支持 PDF/Excel/CSV/Word/图片/Gerber/CAD/压缩包等）")
                size = len(content or b"")
                if size <= 0:
                    raise ValueError(f"附件「{clean_name}」内容为空")
                if size > MAX_BOM_ATTACHMENT_BYTES:
                    raise ValueError(f"附件「{clean_name}」超过单文件 50MB 大小限制")

                disk_name = f"{uuid.uuid4().hex[:12]}_{re.sub(r'[^A-Za-z0-9._-]+', '_', clean_name)}"
                target_path = (bom_dir / disk_name).resolve()
                if not str(target_path).startswith(str(bom_dir)):
                    raise ValueError("非法文件路径")
                target_path.write_bytes(content)
                rel_path = f"tenant_{int(tenant_id)}/bom_{int(bom_id)}/{disk_name}"

                cur.execute(
                    """
                    INSERT INTO cs_erp_bom_attachment (
                        tenant_id, bom_id, file_name, file_ext, file_size, mime_type,
                        storage_rel_path, remark, create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                    """,
                    (
                        int(tenant_id),
                        int(bom_id),
                        clean_name[:255],
                        ext.lstrip(".")[:32],
                        int(size),
                        str(mime_type or "")[:120],
                        rel_path[:500],
                        str(remark or "").strip()[:255],
                        str(operator_name or "")[:64],
                        str(operator_name or "")[:64],
                    ),
                )
                saved_records.append(
                    {
                        "id": int(cur.lastrowid),
                        "bom_id": int(bom_id),
                        "file_name": clean_name,
                        "file_ext": ext.lstrip("."),
                        "file_size": int(size),
                        "mime_type": str(mime_type or ""),
                        "remark": str(remark or "").strip(),
                        "create_user": str(operator_name or ""),
                    }
                )
        conn.commit()
    return saved_records


def get_bom_attachment_file(att_id: int, tenant_id: int = 63) -> Tuple[Path, str, str]:
    ensure_erp_bom_schema_and_menu()
    root = _bom_attachments_root()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT file_name, mime_type, storage_rel_path
                FROM cs_erp_bom_attachment
                WHERE id = %s AND tenant_id = %s AND is_valid = 0
                LIMIT 1
                """,
                (int(att_id), int(tenant_id)),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("附件不存在或已失效")
    full_path = (root / str(row["storage_rel_path"])).resolve()
    if not str(full_path).startswith(str(root)) or not full_path.exists():
        raise ValueError("附件物理文件不存在")
    return full_path, str(row["file_name"] or "attachment"), str(row["mime_type"] or "application/octet-stream")


def delete_bom_attachment(att_id: int, tenant_id: int = 63, operator_name: str = "") -> bool:
    ensure_erp_bom_schema_and_menu()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE cs_erp_bom_attachment
                SET is_valid = 1, update_user = %s
                WHERE id = %s AND tenant_id = %s AND is_valid = 0
                """,
                (str(operator_name or "")[:64], int(att_id), int(tenant_id)),
            )
            ok = cur.rowcount > 0
        conn.commit()
    return ok
