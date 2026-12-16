"""
景芯智ERP 原生产品 BOM 成本核算与报价解析引擎（宿主内置模块，不依赖速卖通插件亦可独立运行）：
1. 在 jsh_erp 库内维护 cs_erp_bom / cs_erp_bom_item / cs_erp_bom_version / cs_erp_bom_price_book；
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
LEGACY_TO_BUCKET = {
    "原材料": "electronics_cost",
    "电子料": "electronics_cost",
    "主料": "electronics_cost",
    "加工制费": "pcb_mfg_cost",
    "PCB制造": "pcb_mfg_cost",
    "包装辅料": "packaging_cost",
    "结构包材": "packaging_cost",
    "人工费用": "labor_other_cost",
    "人工制费": "labor_other_cost",
}
SUPPLY_STATUSES = ("NORMAL", "MANUAL_PRICE", "DNP", "MISSING_PRICE")
PRICING_MODES = ("MARKUP_PCT", "MARGIN_PCT", "FIXED_ADD", "MULTIPLIER", "MANUAL")
ROUNDING_MODES = ("NONE", "ROUND_2", "CEIL_1", "CEIL_INT")


def compute_factory_pricing(
    total_cost: float,
    pricing_mode: str = "MARKUP_PCT",
    pricing_value: Optional[float] = None,
    factory_markup_pct: Optional[float] = None,
    factory_cost: Optional[float] = None,
    rounding_mode: str = "NONE",
) -> Dict[str, Any]:
    """根据多种出厂价策略计算最终出厂价，并反算等价加成百分比。"""
    tot = max(0.0, float(total_cost or 0.0))
    pmode = str(pricing_mode or "MARKUP_PCT").upper()
    if pmode not in PRICING_MODES:
        pmode = "MARKUP_PCT"
    rmode = str(rounding_mode or "NONE").upper()
    if rmode not in ROUNDING_MODES:
        rmode = "NONE"

    if pmode == "MANUAL":
        raw_val = pricing_value if pricing_value is not None else (factory_cost if factory_cost is not None else tot)
        val = max(0.0, float(raw_val or 0.0))
        raw_fc = val
    elif pmode == "MARGIN_PCT":
        raw_val = pricing_value if pricing_value is not None else (factory_markup_pct or 0.0)
        val = min(99.0, max(-500.0, float(raw_val or 0.0)))
        denom = max(0.01, 1.0 - val / 100.0)
        raw_fc = tot / denom
    elif pmode == "FIXED_ADD":
        val = float(pricing_value if pricing_value is not None else 0.0)
        raw_fc = max(0.0, tot + val)
    elif pmode == "MULTIPLIER":
        raw_val = pricing_value if pricing_value is not None else 1.0
        val = max(0.0, float(raw_val if raw_val is not None else 1.0))
        raw_fc = max(0.0, tot * val)
    else:
        raw_val = pricing_value if pricing_value is not None else (factory_markup_pct or 0.0)
        val = max(-99.0, float(raw_val or 0.0))
        raw_fc = max(0.0, tot * (1.0 + val / 100.0))

    if rmode == "ROUND_2":
        fc = round(raw_fc, 2)
    elif rmode == "CEIL_1":
        fc = round(math.ceil(max(0.0, raw_fc * 10.0 - 1e-9)) / 10.0, 2)
    elif rmode == "CEIL_INT":
        fc = float(math.ceil(max(0.0, raw_fc - 1e-9)))
    else:
        fc = round(raw_fc, 6)

    if pmode == "MARKUP_PCT" and rmode == "NONE":
        eff_pct = round(val, 4)
    elif tot > 0:
        eff_pct = round(((fc / tot) - 1.0) * 100.0, 4)
    else:
        eff_pct = round(val, 4) if pmode == "MARKUP_PCT" else 0.0

    return {
        "pricing_mode": pmode,
        "pricing_value": round(val, 6),
        "rounding_mode": rmode,
        "factory_markup_pct": eff_pct,
        "factory_cost": round(fc, 6),
    }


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


def _bucket_for_category(cat: str) -> str:
    c = (cat or "").strip()
    if c in LEGACY_TO_BUCKET:
        return LEGACY_TO_BUCKET[c]
    if any(k in c for k in ("人工", "工时", "装配", "管理", "其他")):
        return "labor_other_cost"
    if any(k in c for k in ("包装", "包材", "辅料", "配件", "外壳", "结构")):
        return "packaging_cost"
    if any(k in c for k in ("加工", "外协", "制程", "PCB", "贴片", "工艺")):
        return "pcb_mfg_cost"
    return "electronics_cost"


def _classify_category(part_name: str, spec: str = "", explicit_cat: str = "") -> str:
    exp = (explicit_cat or "").strip()
    if exp:
        return exp[:32]

    text = f"{part_name} {spec}".lower()
    if any(k in text for k in ("人工", "工时", "组装费", "测试费", "焊工", "工资")):
        return "人工费用"
    # Electronic connectors / wires must precede general '贴片' check
    if any(k in text for k in ("端子", "连接器", "电子线", "排针", "usb", "电阻", "电容", "电感", "晶振", "二极管", "三极管", "稳压", "按键", "开关", "光感", "sensor", "面料", "钢材", "铝材", "原料", "芯片", "ic")):
        return "原材料"
    if any(k in text for k in ("pcb", "线路板", "电路板", "smt", "贴片", "钢网", "耗材", "锡膏", "加工", "注塑", "喷涂", "电镀", "印染", "印刷")):
        return "加工制费"
    if any(k in text for k in ("外壳", "机壳", "壳体", "包装", "彩盒", "纸箱", "袋", "说明书", "标签", "贴纸", "泡棉", "螺丝", "硅胶", "五金", "底座", "支架", "拉链", "纽扣", "辅料")):
        return "包装辅料"
    return "原材料"


def _bit_is_on(val: Any) -> bool:
    if isinstance(val, (bytes, bytearray)):
        return len(val) > 0 and any(b != 0 for b in val)
    if isinstance(val, bool):
        return val
    try:
        return int(val or 0) != 0
    except Exception:
        return bool(val)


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
                  `source_type` VARCHAR(32) NOT NULL DEFAULT 'STANDARD',
                  `source_file` VARCHAR(255) DEFAULT '',
                  `calc_mode` VARCHAR(16) NOT NULL DEFAULT 'unit',
                  `batch_qty` DECIMAL(12,2) NOT NULL DEFAULT 1.00,
                  `item_count` INT NOT NULL DEFAULT 0,
                  `electronics_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `pcb_mfg_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `packaging_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `labor_other_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `total_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `factory_markup_pct` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `factory_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `unresolved_count` INT NOT NULL DEFAULT 0,
                  `version_no` INT NOT NULL DEFAULT 1,
                  `notes` TEXT NULL,
                  `updated_by` VARCHAR(64) DEFAULT '',
                  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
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
                  `category_type` VARCHAR(32) NOT NULL DEFAULT '电子料',
                  `part_name` VARCHAR(120) DEFAULT '',
                  `spec` VARCHAR(255) DEFAULT '',
                  `mpn` VARCHAR(120) DEFAULT '',
                  `brand` VARCHAR(120) DEFAULT '',
                  `lcsc_code` VARCHAR(64) DEFAULT '',
                  `designator` TEXT NULL,
                  `unit` VARCHAR(32) DEFAULT 'PCS',
                  `unit_qty` DECIMAL(18,6) NOT NULL DEFAULT 1.000000,
                  `batch_req_qty` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `loss_rate` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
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
                  `factory_markup_pct` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `factory_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `electronics_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `pcb_mfg_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `packaging_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `labor_other_cost` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `item_count` INT NOT NULL DEFAULT 0,
                  `source_file` VARCHAR(255) DEFAULT '',
                  `snapshot_json` LONGTEXT NULL,
                  `created_by` VARCHAR(64) DEFAULT '',
                  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `idx_bom_ver_bom` (`bom_id`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_price_book` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `match_key` VARCHAR(255) NOT NULL,
                  `lcsc_code` VARCHAR(64) DEFAULT '',
                  `spec` VARCHAR(255) DEFAULT '',
                  `mpn` VARCHAR(120) DEFAULT '',
                  `part_name` VARCHAR(120) DEFAULT '',
                  `brand` VARCHAR(120) DEFAULT '',
                  `unit_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `source` VARCHAR(64) DEFAULT '',
                  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  UNIQUE KEY `uk_price_book_tenant_key` (`tenant_id`, `match_key`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_config` (
                  `tenant_id` BIGINT NOT NULL PRIMARY KEY,
                  `default_markup_pct` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `updated_by` VARCHAR(64) DEFAULT '',
                  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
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
                  `category_type` VARCHAR(32) NOT NULL DEFAULT '电子料',
                  `part_name` VARCHAR(120) DEFAULT '',
                  `spec` VARCHAR(255) DEFAULT '',
                  `mpn` VARCHAR(120) DEFAULT '',
                  `brand` VARCHAR(120) DEFAULT '',
                  `lcsc_code` VARCHAR(64) DEFAULT '',
                  `unit` VARCHAR(32) DEFAULT 'PCS',
                  `default_loss_rate` DECIMAL(10,4) NOT NULL DEFAULT 0.0000,
                  `std_price` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `preferred_quote_id` BIGINT NULL,
                  `notes` VARCHAR(255) DEFAULT '',
                  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  UNIQUE KEY `uk_bom_mat_tenant_key` (`tenant_id`, `match_key`),
                  KEY `idx_bom_mat_cat` (`tenant_id`, `category_type`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS `cs_erp_bom_material_alias` (
                  `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                  `tenant_id` BIGINT NOT NULL DEFAULT 63,
                  `alias_key` VARCHAR(255) NOT NULL,
                  `material_id` BIGINT NOT NULL,
                  `sample_text` VARCHAR(255) DEFAULT '',
                  UNIQUE KEY `uk_mat_alias` (`tenant_id`, `alias_key`),
                  KEY `idx_mat_alias_mat` (`material_id`)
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
                  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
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
                  `delta_amount` DECIMAL(18,6) NOT NULL DEFAULT 0.000000,
                  `delta_pct` DECIMAL(10,2) NOT NULL DEFAULT 0.00,
                  `source_bom_name` VARCHAR(200) DEFAULT '',
                  `recorded_by` VARCHAR(64) DEFAULT '',
                  `recorded_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `idx_qh_mat_quote` (`material_id`, `quote_id`),
                  KEY `idx_qh_tenant_time` (`tenant_id`, `recorded_at`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
                """
            )

            # Additive idempotent schema upgrade for existing cs_erp_bom / cs_erp_bom_version tables
            for tbl, col_defs in (
                (
                    "cs_erp_bom",
                    [
                        ("factory_markup_pct", "DECIMAL(10,4) NOT NULL DEFAULT 0.0000"),
                        ("factory_cost", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("pricing_mode", "VARCHAR(32) NOT NULL DEFAULT 'MARKUP_PCT'"),
                        ("pricing_value", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("rounding_mode", "VARCHAR(32) NOT NULL DEFAULT 'NONE'"),
                    ],
                ),
                (
                    "cs_erp_bom_version",
                    [
                        ("factory_markup_pct", "DECIMAL(10,4) NOT NULL DEFAULT 0.0000"),
                        ("factory_cost", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("pricing_mode", "VARCHAR(32) NOT NULL DEFAULT 'MARKUP_PCT'"),
                        ("pricing_value", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("rounding_mode", "VARCHAR(32) NOT NULL DEFAULT 'NONE'"),
                    ],
                ),
                (
                    "cs_erp_bom_config",
                    [
                        ("default_pricing_mode", "VARCHAR(32) NOT NULL DEFAULT 'MARKUP_PCT'"),
                        ("default_pricing_value", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("default_rounding_mode", "VARCHAR(32) NOT NULL DEFAULT 'NONE'"),
                    ],
                ),
                (
                    "cs_erp_bom_item",
                    [
                        ("master_material_id", "BIGINT NULL"),
                    ],
                ),
                (
                    "cs_erp_bom_supplier_quote",
                    [
                        ("prev_price", "DECIMAL(18,6) NOT NULL DEFAULT 0.000000"),
                        ("price_change_pct", "DECIMAL(10,2) NOT NULL DEFAULT 0.00"),
                        ("last_bom_name", "VARCHAR(200) DEFAULT ''"),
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

            cur.execute(
                """
                UPDATE cs_erp_bom
                SET factory_cost = ROUND(total_cost * (1 + COALESCE(factory_markup_pct, 0) / 100), 6)
                WHERE COALESCE(factory_cost, 0) = 0 AND total_cost > 0
                """
            )
            cur.execute(
                """
                UPDATE cs_erp_bom
                SET pricing_value = factory_markup_pct
                WHERE pricing_mode = 'MARKUP_PCT' AND COALESCE(pricing_value, 0) = 0 AND COALESCE(factory_markup_pct, 0) != 0
                """
            )
            cur.execute(
                """
                UPDATE cs_erp_bom_config
                SET default_pricing_value = default_markup_pct
                WHERE default_pricing_mode = 'MARKUP_PCT' AND COALESCE(default_pricing_value, 0) = 0 AND COALESCE(default_markup_pct, 0) != 0
                """
            )

            # 统一成体系的左侧一级菜单「BOM管理」(0105) 及其三个子菜单
            bom_menus = [
                (263, "0105", "BOM管理", "0", "/bom", "/layouts/TabLayout", "0660", None, "cluster"),
                (BOM_FUNCTION_ID, "010501", "产品BOM配方", "0105", "/bom/recipes", "/bom/BomRecipeList", "0661", "1", "profile"),
                (264, "010502", "公共物料与报价", "0105", "/bom/materials", "/bom/BomMaterialPool", "0662", "1", "profile"),
                (265, "010503", "最优成本核算", "0105", "/bom/optimal", "/bom/BomOptimalCenter", "0663", "1", "profile"),
            ]
            need_role_seed = False
            for fid, num, name, pnum, url, comp, sort_no, pbtn, icon in bom_menus:
                cur.execute("SELECT id, url, enabled FROM jsh_function WHERE id = %s LIMIT 1", (fid,))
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
                    # Migrate legacy id=262 (/material/bom_cost) into structured /bom/recipes once
                    if fid == BOM_FUNCTION_ID and (ex.get("url") == "/material/bom_cost" or not _bit_is_on(ex.get("enabled"))):
                        need_role_seed = True
                        cur.execute(
                            """
                            UPDATE `jsh_function`
                            SET `number`=%s, `name`=%s, `parent_number`=%s, `url`=%s, `component`=%s,
                                `sort`=%s, `enabled`=b'1', `push_btn`=%s, `icon`=%s
                            WHERE `id`=%s
                            """,
                            (num, name, pnum, url, comp, sort_no, pbtn, icon, fid),
                        )

            if need_role_seed:
                cur.execute(
                    "SELECT id, value, btn_str FROM jsh_user_business WHERE type = 'RoleFunctions' AND value LIKE %s",
                    ("%[23]%",),
                )
                role_rows = cur.fetchall() or []
            else:
                # 兜底修复：确保企业主管理员角色（key_id='10', 即 jsh 账号）及历史库始终具备 BOM 管理菜单权限
                cur.execute(
                    "SELECT id, value, btn_str FROM jsh_user_business WHERE type = 'RoleFunctions' AND key_id = '10' AND value LIKE %s",
                    ("%[23]%",),
                )
                role_rows = cur.fetchall() or []

            for rr in role_rows:
                val = str(rr.get("value") or "")
                btn_raw = rr.get("btn_str")
                changed = False
                for fid in (263, BOM_FUNCTION_ID, 264, 265):
                    tag = f"[{fid}]"
                    if tag not in val:
                        val += tag
                        changed = True
                if btn_raw:
                    try:
                        btns = json.loads(btn_raw)
                        if isinstance(btns, list):
                            for fid in (BOM_FUNCTION_ID, 264, 265):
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
            _backfill_master_materials(cur)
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

    has_name_or_spec = any(c in ("物料名称", "名称", "规格", "规格型号", "型号") for c in norm)
    has_price = any(c in ("单价", "含税单价", "总价", "小计", "成本单价") for c in norm)
    if not (has_name_or_spec and has_price):
        return None

    col_map: Dict[str, int] = {}
    aliases = {
        "seq_no": ("序号", "no", "item"),
        "category_type": ("费用分类", "费用大类", "大类", "成本分类"),
        "part_name": ("物料名称", "名称", "类别", "品名", "器件名称"),
        "spec": ("规格型号", "规格", "封装规格", "型号"),
        "lcsc_code": ("物料编码/料号", "物料编码/C编号", "物料编码", "C编号", "配单C编号", "料号", "编码"),
        "designator": ("备注/位置", "位号", "PCB位号", "器件位号", "工位"),
        "unit": ("单位",),
        "unit_qty": ("单套用量", "用量", "单机用量", "数量"),
        "loss_rate": ("损耗率%", "损耗率", "损耗"),
        "unit_price": ("含税单价", "单价", "成本单价"),
        "supply_flag": ("计价状态", "贴片/供料标记", "供料标记", "贴片标记", "状态"),
        "total_price": ("总价", "小计", "成本总价", "金额"),
        "brand": ("品牌", "厂牌", "厂家", "制造商", "品牌/厂家", "brand"),
        "mpn": ("原厂型号", "厂商型号", "替代型号", "mpn"),
        "source_channel": ("供应商", "渠道", "渠道来源", "供应商名称", "供货商"),
        "remark": ("说明", "备注"),
    }
    for idx, cell in enumerate(norm):
        for field, keys in aliases.items():
            if cell in keys and field not in col_map:
                col_map[field] = idx
                break

    if "unit_price" not in col_map and "total_price" not in col_map:
        return None
    fmt = "STANDARD" if ("category_type" in col_map or "supply_flag" in col_map or "loss_rate" in col_map) else "COMPREHENSIVE"
    return fmt, col_map


def _is_summary_row(raw_row: List[str], part_name: str, spec: str, seq_no: str, unit_price: float, qty: float, total_price: float) -> bool:
    joined = "".join(c.strip().lower() for c in raw_row if c)
    if not joined:
        return True
    label_text = (part_name + spec + seq_no).strip().lower()
    if label_text in ("合计", "总计", "总成本", "total", "sum", "小计"):
        return True
    if not label_text and unit_price == 0.0 and qty == 0.0 and total_price > 0:
        return True
    return False


def compute_item_and_summary(
    items: List[Dict[str, Any]],
    calc_mode: str = "unit",
    batch_qty: float = 1.0,
    factory_markup_pct: float = 0.0,
    pricing_mode: str = "MARKUP_PCT",
    pricing_value: Optional[float] = None,
    factory_cost: Optional[float] = None,
    rounding_mode: str = "NONE",
) -> Dict[str, Any]:
    """统一计算明细行成本、四维费用构成、未定价数目、BOM 成本及多种定价策略下的出厂价。"""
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
        batch_subtotal = float(row.get("batch_subtotal") or 0.0)

        if status == "DNP":
            line_cost = 0.0
        elif unit_price <= 0 and batch_subtotal <= 0:
            if status == "MISSING_PRICE":
                unresolved += 1
            line_cost = 0.0
        else:
            if status == "MISSING_PRICE":
                status = "MANUAL_PRICE"
            if mode == "batch" and batch_subtotal > 0:
                line_cost = round(batch_subtotal / safe_batch_qty, 6)
            else:
                if unit_price > 0:
                    eff_qty = unit_qty if unit_qty > 0 else 1.0
                    line_cost = round(eff_qty * (1.0 + loss_rate / 100.0) * unit_price, 6)
                else:
                    line_cost = round(batch_subtotal / safe_batch_qty, 6)

        cat = _clean_str(row.get("category_type")) or _classify_category(row.get("part_name", ""), row.get("spec", ""))
        cat = cat[:32]
        b_key = _bucket_for_category(cat)

        row["category_type"] = cat
        row["supply_status"] = status
        row["line_cost"] = line_cost
        bucket_sums[b_key] += line_cost
        dynamic_cats[cat] = dynamic_cats.get(cat, 0.0) + line_cost
        out_items.append(row)

    total_cost = round(sum(bucket_sums.values()), 6)
    pricing = compute_factory_pricing(
        total_cost=total_cost,
        pricing_mode=pricing_mode,
        pricing_value=pricing_value,
        factory_markup_pct=factory_markup_pct,
        factory_cost=factory_cost,
        rounding_mode=rounding_mode,
    )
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
        "total_cost": total_cost,
        "factory_markup_pct": pricing["factory_markup_pct"],
        "factory_cost": pricing["factory_cost"],
        "pricing_mode": pricing["pricing_mode"],
        "pricing_value": pricing["pricing_value"],
        "rounding_mode": pricing["rounding_mode"],
        "unresolved_count": unresolved,
        "calc_mode": mode,
        "batch_qty": safe_batch_qty,
    }


def get_bom_config(tenant_id: int) -> Dict[str, Any]:
    """读取租户级默认 BOM -> 出厂价定价策略配置。"""
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom_config WHERE tenant_id = %s", (tenant_id,))
            row = cur.fetchone()
    if not row:
        return {
            "tenant_id": tenant_id,
            "default_markup_pct": 0.0,
            "default_pricing_mode": "MARKUP_PCT",
            "default_pricing_value": 0.0,
            "default_rounding_mode": "NONE",
            "updated_by": "",
        }
    pmode = str(row.get("default_pricing_mode") or "MARKUP_PCT").upper()
    if pmode not in PRICING_MODES:
        pmode = "MARKUP_PCT"
    rmode = str(row.get("default_rounding_mode") or "NONE").upper()
    if rmode not in ROUNDING_MODES:
        rmode = "NONE"
    pct = round(float(row.get("default_markup_pct") or 0.0), 4)
    pval = row.get("default_pricing_value")
    val = round(float(pval if pval is not None else pct), 6)
    if pmode == "MARKUP_PCT" and float(val or 0) == 0 and pct != 0:
        val = pct
    return {
        "tenant_id": tenant_id,
        "default_markup_pct": pct,
        "default_pricing_mode": pmode,
        "default_pricing_value": val,
        "default_rounding_mode": rmode,
        "updated_by": str(row.get("updated_by") or ""),
        "updated_at": row.get("updated_at"),
    }


def update_bom_config(
    tenant_id: int,
    default_markup_pct: float = 0.0,
    apply_to_existing: bool = False,
    operator_name: str = "",
    default_pricing_mode: str = "MARKUP_PCT",
    default_pricing_value: Optional[float] = None,
    default_rounding_mode: str = "NONE",
) -> Dict[str, Any]:
    """更新默认 BOM -> 出厂价策略配置，可选一键重算所有已有 BOM 的出厂价。"""
    pmode = str(default_pricing_mode or "MARKUP_PCT").upper()
    if pmode not in PRICING_MODES or pmode == "MANUAL":
        pmode = "MARKUP_PCT"
    rmode = str(default_rounding_mode or "NONE").upper()
    if rmode not in ROUNDING_MODES:
        rmode = "NONE"
    val = float(default_pricing_value if default_pricing_value is not None else (default_markup_pct or 0.0))
    if pmode == "MULTIPLIER":
        val = max(0.0, round(val, 6))
    elif pmode == "MARGIN_PCT":
        val = min(99.0, max(-500.0, round(val, 4)))
    elif pmode == "FIXED_ADD":
        val = round(val, 4)
    else:
        val = max(-99.0, round(val, 4))
    pct = val if pmode == "MARKUP_PCT" else 0.0
    updated_boms = 0
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cs_erp_bom_config
                  (tenant_id, default_markup_pct, default_pricing_mode, default_pricing_value, default_rounding_mode, updated_by)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                  default_markup_pct = VALUES(default_markup_pct),
                  default_pricing_mode = VALUES(default_pricing_mode),
                  default_pricing_value = VALUES(default_pricing_value),
                  default_rounding_mode = VALUES(default_rounding_mode),
                  updated_by = VALUES(updated_by)
                """,
                (tenant_id, pct, pmode, val, rmode, (operator_name or "")[:64]),
            )
            if apply_to_existing:
                cur.execute("SELECT id, total_cost FROM cs_erp_bom WHERE tenant_id = %s", (tenant_id,))
                bom_rows = cur.fetchall()
                for br in bom_rows:
                    p = compute_factory_pricing(
                        total_cost=float(br.get("total_cost") or 0.0),
                        pricing_mode=pmode,
                        pricing_value=val,
                        factory_markup_pct=pct,
                        rounding_mode=rmode,
                    )
                    cur.execute(
                        """
                        UPDATE cs_erp_bom
                        SET pricing_mode = %s,
                            pricing_value = %s,
                            rounding_mode = %s,
                            factory_markup_pct = %s,
                            factory_cost = %s,
                            updated_by = COALESCE(NULLIF(%s, ''), updated_by)
                        WHERE id = %s AND tenant_id = %s
                        """,
                        (
                            p["pricing_mode"],
                            p["pricing_value"],
                            p["rounding_mode"],
                            p["factory_markup_pct"],
                            p["factory_cost"],
                            (operator_name or "")[:64],
                            br["id"],
                            tenant_id,
                        ),
                    )
                    updated_boms += 1
        conn.commit()
    return {
        "success": True,
        "default_markup_pct": pct,
        "default_pricing_mode": pmode,
        "default_pricing_value": val,
        "default_rounding_mode": rmode,
        "updated_boms": updated_boms,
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
          old_price, new_price, delta_amount, delta_pct, source_bom_name, recorded_by
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            tenant_id,
            material_id,
            quote_id,
            (brand or "")[:120],
            (supplier_name or "")[:120],
            round(old_price, 6),
            round(new_price, 6),
            delta_amt,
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

    brand_label = raw_brand or (raw_channel if raw_channel else (f"随表({bname[:28]})" if bname else "默认品牌"))
    sup_label = raw_channel or def_sup or raw_brand or bname or "BOM导入"
    alt_mpn = _clean_str(it.get("mpn"))[:120]
    vendor_sku = _clean_str(it.get("lcsc_code"))[:64]
    remark_txt = (f"自动沉淀自BOM：{bname}" if bname else "BOM导入自动沉淀")[:255]

    cur.execute(
        """
        SELECT id, supplier_name, brand, effective_unit_price, prev_price, price_change_pct, is_preferred
        FROM cs_erp_bom_supplier_quote
        WHERE tenant_id = %s AND material_id = %s
        ORDER BY is_preferred DESC, id ASC
        """,
        (tenant_id, mat_id),
    )
    existing_quotes = cur.fetchall() or []

    # Upgrade legacy single placeholder quote ('BOM导入默认' with empty brand) when brand/bom_name becomes known
    if len(existing_quotes) == 1:
        only_q = existing_quotes[0]
        if _clean_str(only_q.get("supplier_name")) == "BOM导入默认" and not _clean_str(only_q.get("brand")):
            if abs(float(only_q.get("effective_unit_price") or 0.0) - price) < 1e-6 or (raw_brand != ""):
                qid = int(only_q["id"])
                cur.execute(
                    """
                    UPDATE cs_erp_bom_supplier_quote
                    SET supplier_name=%s, brand=%s, alt_mpn=COALESCE(NULLIF(%s,''), alt_mpn),
                        vendor_sku=COALESCE(NULLIF(%s,''), vendor_sku),
                        raw_price=%s, effective_unit_price=%s, last_bom_name=%s, remark=%s
                    WHERE id=%s
                    """,
                    (sup_label[:120], brand_label[:120], alt_mpn, vendor_sku, price, price, bname[:200], remark_txt, qid),
                )
                if raw_brand:
                    cur.execute("UPDATE cs_erp_bom_material SET brand = COALESCE(NULLIF(brand,''), %s) WHERE id = %s", (raw_brand, mat_id))
                _record_quote_history(cur, tenant_id, mat_id, qid, brand_label, sup_label, 0.0, price, bname)
                return

    # If neither brand nor channel was provided and an identical-price quote already exists, just keep one quote
    if not raw_brand and not raw_channel:
        for eq in existing_quotes:
            if abs(float(eq.get("effective_unit_price") or 0.0) - price) < 1e-6:
                _record_quote_history(cur, tenant_id, mat_id, int(eq["id"]), _clean_str(eq.get("brand")) or brand_label, _clean_str(eq.get("supplier_name")) or sup_label, 0.0, price, bname)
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
    """按 显式ID -> 别名库 -> 标准指纹/同规格匹配 解析并关联统一公共物料 ID，并按品牌自动沉淀报价。"""
    explicit_id = it.get("master_material_id")
    if explicit_id:
        cur.execute("SELECT id FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (int(explicit_id), tenant_id))
        if cur.fetchone():
            mid = int(explicit_id)
            _upsert_bom_brand_quote(cur, tenant_id, mid, it, bom_name=bom_name, default_supplier=default_supplier)
            return mid

    key = _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", ""))
    if not key:
        return None
    spec_text = _clean_str(it.get("spec"))
    spec_key = _normalize_match_key(spec_text, it.get("mpn", ""), "", it.get("part_name", "")) if len(_normalize_spec_text(spec_text)) >= 3 else ""

    search_keys = [key] + ([spec_key] if spec_key and spec_key != key else [])
    ph_k = ",".join(["%s"] * len(search_keys))
    cur.execute(
        f"SELECT alias_key, material_id FROM cs_erp_bom_material_alias WHERE tenant_id = %s AND alias_key IN ({ph_k})",
        [tenant_id, *search_keys],
    )
    alias_rows = cur.fetchall() or []
    if alias_rows:
        exact_alias = next((r for r in alias_rows if r["alias_key"] == key), alias_rows[0])
        mid = int(exact_alias["material_id"])
        _upsert_bom_brand_quote(cur, tenant_id, mid, it, bom_name=bom_name, default_supplier=default_supplier)
        return mid

    cur.execute(
        f"SELECT id, match_key, std_price FROM cs_erp_bom_material WHERE tenant_id = %s AND match_key IN ({ph_k})",
        [tenant_id, *search_keys],
    )
    mat_rows = cur.fetchall() or []
    if mat_rows:
        mat_row = next((r for r in mat_rows if r["match_key"] == key), mat_rows[0])
        mat_id = int(mat_row["id"])
        if mat_row["match_key"] != key:
            cur.execute(
                """
                INSERT INTO cs_erp_bom_material_alias (tenant_id, alias_key, material_id, sample_text)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE material_id = VALUES(material_id)
                """,
                (tenant_id, key[:255], mat_id, (_clean_str(it.get("spec")) or _clean_str(it.get("part_name")))[:255]),
            )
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
    cat = _clean_str(it.get("category_type")) or _classify_category(it.get("part_name", ""), it.get("spec", ""))
    cat = cat[:32]

    cur.execute(
        """
        INSERT INTO cs_erp_bom_material (
          tenant_id, material_code, match_key, category_type, part_name, spec, mpn, brand, lcsc_code,
          unit, default_loss_rate, std_price
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            tenant_id,
            (_clean_str(it.get("lcsc_code")) or "")[:64],
            key[:255],
            cat,
            _clean_str(it.get("part_name"))[:120],
            _clean_str(it.get("spec"))[:255],
            _clean_str(it.get("mpn"))[:120],
            _clean_str(it.get("brand"))[:120],
            _clean_str(it.get("lcsc_code"))[:64],
            _clean_str(it.get("unit") or "PCS")[:32],
            float(it.get("loss_rate") or 0.0),
            std_p,
        ),
    )
    mat_id = int(cur.lastrowid)
    if not _clean_str(it.get("lcsc_code")):
        cur.execute("UPDATE cs_erp_bom_material SET material_code = %s WHERE id = %s AND material_code = ''", (f"MAT-{mat_id:05d}", mat_id))
    if spec_key and spec_key != key:
        cur.execute(
            """
            INSERT INTO cs_erp_bom_material_alias (tenant_id, alias_key, material_id, sample_text)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE material_id = VALUES(material_id)
            """,
            (tenant_id, spec_key[:255], mat_id, spec_text[:255]),
        )

    _upsert_bom_brand_quote(cur, tenant_id, mat_id, it, bom_name=bom_name, default_supplier=default_supplier)
    return mat_id


def _backfill_master_materials(cur) -> None:
    """将既有 cs_erp_bom_item 幂等归集到统一物料主库，并按导入BOM的品牌/来源补齐各品牌报价。"""
    cur.execute(
        """
        SELECT i.*, b.tenant_id, b.source_type, b.bom_name
        FROM cs_erp_bom_item i
        JOIN cs_erp_bom b ON i.bom_id = b.id
        WHERE i.master_material_id IS NULL
        ORDER BY i.id ASC
        """
    )
    unlinked = cur.fetchall() or []
    for row in unlinked:
        tid = int(row.get("tenant_id") or 63)
        src_type = str(row.get("source_type") or "")
        def_sup = "嘉立创" if src_type == "JLC" and _clean_str(row.get("lcsc_code")) else ""
        mid = _resolve_master_material_id(cur, tid, row, create_if_missing=True, default_supplier=def_sup, bom_name=str(row.get("bom_name") or ""))
        if mid:
            cur.execute("UPDATE cs_erp_bom_item SET master_material_id = %s WHERE id = %s", (mid, int(row["id"])))

    # Also ensure existing linked BOM items enrich/create brand quotes (and upgrade legacy 'BOM导入默认' placeholders)
    cur.execute(
        """
        SELECT i.*, b.tenant_id, b.source_type, b.bom_name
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
        src_type = str(row.get("source_type") or "")
        def_sup = "嘉立创" if src_type == "JLC" and _clean_str(row.get("lcsc_code")) else ""
        _upsert_bom_brand_quote(cur, tid, mid, row, bom_name=str(row.get("bom_name") or ""), default_supplier=def_sup, from_backfill=True)


def _apply_price_book(tenant_id: int, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """优先从统一公共物料主库（含别名匹配）及历史单价库匹配单价与 master_material_id。"""
    keys = []
    for it in items:
        k = _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", ""))
        if k:
            keys.append(k)
    if not keys:
        return items

    price_map: Dict[str, Dict[str, Any]] = {}
    master_map: Dict[str, Dict[str, Any]] = {}
    with _erp_db() as conn:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(keys))
            cur.execute(
                f"""
                SELECT a.alias_key, m.*
                FROM cs_erp_bom_material_alias a
                JOIN cs_erp_bom_material m ON a.material_id = m.id
                WHERE a.tenant_id = %s AND a.alias_key IN ({placeholders})
                """,
                [tenant_id, *keys],
            )
            for row in cur.fetchall():
                master_map[row["alias_key"]] = row

            cur.execute(
                f"SELECT * FROM cs_erp_bom_material WHERE tenant_id = %s AND match_key IN ({placeholders})",
                [tenant_id, *keys],
            )
            for row in cur.fetchall():
                master_map.setdefault(row["match_key"], row)

            cur.execute(
                f"SELECT * FROM cs_erp_bom_price_book WHERE tenant_id = %s AND match_key IN ({placeholders})",
                [tenant_id, *keys],
            )
            for row in cur.fetchall():
                price_map[row["match_key"]] = row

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
            matched_price = float((m_row or {}).get("std_price") or 0.0)
            if matched_price <= 0 and k in price_map:
                matched_price = float(price_map[k].get("unit_price") or 0.0)
            if matched_price > 0:
                row["unit_price"] = matched_price
                row["supply_status"] = "MANUAL_PRICE"
                old_rmk = row.get("remark") or ""
                tag = "公共物料库自动匹配"
                row["remark"] = f"{old_rmk}；{tag}".strip("；") if tag not in old_rmk else old_rmk
        enriched.append(row)
    return enriched


def _save_to_price_book(cur, tenant_id: int, items: List[Dict[str, Any]]) -> None:
    for it in items:
        price = float(it.get("unit_price") or 0.0)
        status = str(it.get("supply_status") or "NORMAL")
        if price <= 0 or status == "DNP":
            continue
        k = _normalize_match_key(it.get("spec", ""), it.get("mpn", ""), it.get("lcsc_code", ""), it.get("part_name", ""))
        if not k:
            continue
        cur.execute(
            """
            INSERT INTO cs_erp_bom_price_book
              (tenant_id, match_key, lcsc_code, spec, mpn, part_name, brand, unit_price, source)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              unit_price = VALUES(unit_price),
              mpn = COALESCE(NULLIF(VALUES(mpn), ''), mpn),
              brand = COALESCE(NULLIF(VALUES(brand), ''), brand),
              source = VALUES(source)
            """,
            (
                tenant_id,
                k,
                (it.get("lcsc_code") or "")[:64],
                (it.get("spec") or "")[:255],
                (it.get("mpn") or "")[:120],
                (it.get("part_name") or "")[:120],
                (it.get("brand") or "")[:120],
                price,
                "BOM导入沉淀",
            ),
        )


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
            "source_type": mode or "STANDARD",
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
            spec_text = " ".join(x for x in (raw_model, raw_pkg or rec_pkg) if x).strip()
            remark = match_result
            if source_channel:
                remark = f"{match_result}/{source_channel}".strip("/")
            if goods_name and goods_name not in spec_text:
                remark = f"{remark} | {goods_name}".strip(" |")

            items.append({
                "seq_no": seq_no,
                "category_type": _classify_category(part_name, spec_text),
                "part_name": part_name[:120],
                "spec": spec_text[:255],
                "mpn": mpn[:120],
                "brand": brand[:120],
                "lcsc_code": lcsc_code[:64],
                "designator": designator,
                "unit": "PCS",
                "unit_qty": unit_qty,
                "batch_req_qty": batch_req_qty,
                "loss_rate": 0.0,
                "unit_price": unit_price,
                "batch_subtotal": batch_subtotal,
                "supply_status": status,
                "source_channel": source_channel[:64],
                "remark": remark[:255],
            })
        else:
            seq_no = get_c(raw, "seq_no")
            part_name = get_c(raw, "part_name")
            spec = get_c(raw, "spec")
            designator = get_c(raw, "designator")
            unit_qty = _clean_float(get_c(raw, "unit_qty"), 0.0)
            loss_rate = _clean_float(get_c(raw, "loss_rate"), 0.0)
            unit_price = _clean_float(get_c(raw, "unit_price"), 0.0)
            raw_total = _clean_float(get_c(raw, "total_price"), 0.0)
            explicit_cat = get_c(raw, "category_type")
            supply_flag = get_c(raw, "supply_flag")
            lcsc_code = get_c(raw, "lcsc_code")
            unit = get_c(raw, "unit") or "PCS"
            brand = get_c(raw, "brand")
            mpn = get_c(raw, "mpn")
            source_channel = get_c(raw, "source_channel") or supply_flag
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

            flag_low = supply_flag.lower()
            if "dnp" in flag_low or "不贴" in supply_flag or "不计入" in supply_flag:
                status = "DNP"
            elif "客供" in supply_flag:
                status = "NORMAL"
            elif unit_price <= 0:
                status = "MISSING_PRICE"
            elif "补价" in supply_flag or "自采" in supply_flag:
                status = "MANUAL_PRICE"
            else:
                status = "NORMAL"

            items.append({
                "seq_no": seq_no,
                "category_type": _classify_category(part_name, spec, explicit_cat=explicit_cat),
                "part_name": part_name[:120],
                "spec": spec[:255],
                "mpn": mpn[:120],
                "brand": brand[:120],
                "lcsc_code": lcsc_code[:64],
                "designator": designator,
                "unit": unit[:32],
                "unit_qty": unit_qty if unit_qty > 0 else 1.0,
                "batch_req_qty": 0.0,
                "loss_rate": loss_rate,
                "unit_price": unit_price,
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
        raise ValueError("未能从文件中识别出有效的 BOM 表头（支持：标准BOM模板 / 嘉立创预报价表 / 序号-名称-规格-单价综合表）")

    cfg = get_bom_config(tenant_id)
    enriched_boms = []
    for b in boms:
        items = _apply_price_book(tenant_id, b["items"])
        calc = compute_item_and_summary(
            items,
            calc_mode=b["calc_mode"],
            batch_qty=b["batch_qty"],
            factory_markup_pct=float(cfg.get("default_markup_pct") or 0.0),
            pricing_mode=str(cfg.get("default_pricing_mode") or "MARKUP_PCT"),
            pricing_value=cfg.get("default_pricing_value"),
            rounding_mode=str(cfg.get("default_rounding_mode") or "NONE"),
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

    if payload.get("pricing_mode"):
        pmode = str(payload.get("pricing_mode") or "MARKUP_PCT").upper()
        pval = payload.get("pricing_value")
        rmode = str(payload.get("rounding_mode") or "NONE").upper()
        markup_pct = float(payload.get("factory_markup_pct") or 0.0)
        fc_override = payload.get("factory_cost")
    elif payload.get("factory_markup_pct") is not None:
        pmode = "MARKUP_PCT"
        markup_pct = float(payload.get("factory_markup_pct") or 0.0)
        pval = markup_pct
        rmode = str(payload.get("rounding_mode") or "NONE").upper()
        fc_override = None
    else:
        cfg = get_bom_config(tenant_id)
        pmode = str(cfg.get("default_pricing_mode") or "MARKUP_PCT")
        pval = cfg.get("default_pricing_value")
        rmode = str(cfg.get("default_rounding_mode") or "NONE")
        markup_pct = float(cfg.get("default_markup_pct") or 0.0)
        fc_override = None

    calc = compute_item_and_summary(
        raw_items,
        calc_mode=str(payload.get("calc_mode") or "unit"),
        batch_qty=float(payload.get("batch_qty") or 1.0),
        factory_markup_pct=markup_pct,
        pricing_mode=pmode,
        pricing_value=pval,
        factory_cost=fc_override,
        rounding_mode=rmode,
    )

    material_bar_code = _clean_str(payload.get("material_bar_code"))[:64]
    material_name = _clean_str(payload.get("material_name"))[:200]
    source_type = _clean_str(payload.get("source_type") or "STANDARD")[:32]
    source_file = _clean_str(payload.get("source_file"))[:255]
    notes = _clean_str(payload.get("notes"))

    with _erp_db() as conn:
        with conn.cursor() as cur:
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
                      source_type=%s, source_file=%s, calc_mode=%s, batch_qty=%s,
                      item_count=%s, electronics_cost=%s, pcb_mfg_cost=%s,
                      packaging_cost=%s, labor_other_cost=%s, total_cost=%s,
                      pricing_mode=%s, pricing_value=%s, rounding_mode=%s,
                      factory_markup_pct=%s, factory_cost=%s,
                      unresolved_count=%s, version_no=%s, notes=%s, updated_by=%s
                    WHERE id=%s AND tenant_id=%s
                    """,
                    (
                        bom_name, material_bar_code, material_name,
                        source_type, source_file, calc["calc_mode"], calc["batch_qty"],
                        calc["item_count"], calc["electronics_cost"], calc["pcb_mfg_cost"],
                        calc["packaging_cost"], calc["labor_other_cost"], calc["total_cost"],
                        calc["pricing_mode"], calc["pricing_value"], calc["rounding_mode"],
                        calc["factory_markup_pct"], calc["factory_cost"],
                        calc["unresolved_count"], new_ver, notes, operator_name[:64],
                        int(bom_id), tenant_id,
                    ),
                )
                cur.execute("DELETE FROM cs_erp_bom_item WHERE bom_id = %s", (int(bom_id),))
                saved_id = int(bom_id)
            else:
                new_ver = 1
                cur.execute(
                    """
                    INSERT INTO cs_erp_bom (
                      tenant_id, bom_name, material_bar_code, material_name,
                      source_type, source_file, calc_mode, batch_qty,
                      item_count, electronics_cost, pcb_mfg_cost,
                      packaging_cost, labor_other_cost, total_cost,
                      pricing_mode, pricing_value, rounding_mode,
                      factory_markup_pct, factory_cost,
                      unresolved_count, version_no, notes, updated_by
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        tenant_id, bom_name, material_bar_code, material_name,
                        source_type, source_file, calc["calc_mode"], calc["batch_qty"],
                        calc["item_count"], calc["electronics_cost"], calc["pcb_mfg_cost"],
                        calc["packaging_cost"], calc["labor_other_cost"], calc["total_cost"],
                        calc["pricing_mode"], calc["pricing_value"], calc["rounding_mode"],
                        calc["factory_markup_pct"], calc["factory_cost"],
                        calc["unresolved_count"], new_ver, notes, operator_name[:64],
                    ),
                )
                saved_id = int(cur.lastrowid)

            def_sup = "嘉立创" if source_type == "JLC" else ""
            item_rows = []
            for it in calc["items"]:
                mid = _resolve_master_material_id(cur, tenant_id, it, create_if_missing=True, default_supplier=def_sup, bom_name=bom_name)
                it["master_material_id"] = mid
                item_rows.append(
                    (
                        saved_id,
                        mid,
                        _clean_str(it.get("seq_no"))[:32],
                        it["category_type"],
                        _clean_str(it.get("part_name"))[:120],
                        _clean_str(it.get("spec"))[:255],
                        _clean_str(it.get("mpn"))[:120],
                        _clean_str(it.get("brand"))[:120],
                        _clean_str(it.get("lcsc_code"))[:64],
                        _clean_str(it.get("designator")),
                        _clean_str(it.get("unit") or "PCS")[:32],
                        float(it.get("unit_qty") or 1.0),
                        float(it.get("batch_req_qty") or 0.0),
                        float(it.get("loss_rate") or 0.0),
                        float(it.get("unit_price") or 0.0),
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
                  bom_id, master_material_id, seq_no, category_type, part_name, spec, mpn, brand, lcsc_code,
                  designator, unit, unit_qty, batch_req_qty, loss_rate, unit_price,
                  batch_subtotal, line_cost, supply_status, source_channel, remark
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                item_rows,
            )

            cur.execute(
                """
                INSERT INTO cs_erp_bom_version (
                  bom_id, version_no, total_cost, pricing_mode, pricing_value, rounding_mode,
                  factory_markup_pct, factory_cost,
                  electronics_cost, pcb_mfg_cost, packaging_cost, labor_other_cost,
                  item_count, source_file, snapshot_json, created_by
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    saved_id, new_ver, calc["total_cost"], calc["pricing_mode"], calc["pricing_value"], calc["rounding_mode"],
                    calc["factory_markup_pct"], calc["factory_cost"],
                    calc["electronics_cost"], calc["pcb_mfg_cost"], calc["packaging_cost"], calc["labor_other_cost"],
                    calc["item_count"], source_file,
                    json.dumps(calc["items"], ensure_ascii=False),
                    operator_name[:64],
                ),
            )
            _save_to_price_book(cur, tenant_id, calc["items"])
        conn.commit()
    return get_erp_bom_detail(saved_id, tenant_id=tenant_id) or {"id": saved_id}


def _normalize_bom_row(row: Dict[str, Any]) -> Dict[str, Any]:
    d = _row_dict(row) or {}
    tot = float(d.get("total_cost") or 0.0)
    pct = float(d.get("factory_markup_pct") or 0.0)
    pmode = str(d.get("pricing_mode") or "MARKUP_PCT").upper()
    if pmode not in PRICING_MODES:
        pmode = "MARKUP_PCT"
    rmode = str(d.get("rounding_mode") or "NONE").upper()
    if rmode not in ROUNDING_MODES:
        rmode = "NONE"
    pval = d.get("pricing_value")
    fc = d.get("factory_cost")
    if fc is None or (float(fc or 0.0) == 0.0 and tot > 0):
        calc = compute_factory_pricing(tot, pricing_mode=pmode, pricing_value=pval, factory_markup_pct=pct, factory_cost=fc, rounding_mode=rmode)
        d.update(calc)
    else:
        d["pricing_mode"] = pmode
        d["rounding_mode"] = rmode
        if pval is None or (pmode == "MARKUP_PCT" and float(pval or 0) == 0 and pct != 0):
            pval = pct
        elif pmode == "MANUAL" and float(pval or 0) == 0 and float(fc or 0) > 0:
            pval = float(fc or 0)
        d["pricing_value"] = round(float(pval or 0.0), 6)
        d["factory_markup_pct"] = round(pct, 4)
        d["factory_cost"] = round(float(fc or 0.0), 6)
    return d


def list_erp_boms(
    tenant_id: int,
    q: str = "",
    bar_code: str = "",
    unbound_only: bool = False,
) -> List[Dict[str, Any]]:
    keyword = (q or "").strip()
    bc = (bar_code or "").strip()
    where = ["tenant_id = %s"]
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
    sql = f"SELECT * FROM cs_erp_bom WHERE {' AND '.join(where)} ORDER BY updated_at DESC, id DESC"
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = [_normalize_bom_row(r) for r in cur.fetchall()]
            if rows:
                bids = [int(r["id"]) for r in rows]
                ph_b = ",".join(["%s"] * len(bids))
                cur.execute(
                    f"""
                    SELECT bom_id, category_type, COALESCE(SUM(line_cost), 0) AS cat_cost
                    FROM cs_erp_bom_item
                    WHERE bom_id IN ({ph_b})
                    GROUP BY bom_id, category_type
                    """,
                    bids,
                )
                bd_map: Dict[int, List[Dict[str, Any]]] = {}
                for crow in cur.fetchall():
                    bd_map.setdefault(int(crow["bom_id"]), []).append({
                        "category": crow["category_type"] or "原材料",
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
            cur.execute("SELECT * FROM cs_erp_bom WHERE id = %s AND tenant_id = %s", (bom_id, tenant_id))
            bom = cur.fetchone()
            if not bom:
                return None
            cur.execute("SELECT * FROM cs_erp_bom_item WHERE bom_id = %s ORDER BY id ASC", (bom_id,))
            items = [_row_dict(r) for r in cur.fetchall()]
            cur.execute(
                """
                SELECT id, version_no, total_cost, pricing_mode, pricing_value, rounding_mode,
                       factory_markup_pct, factory_cost,
                       electronics_cost, pcb_mfg_cost,
                       packaging_cost, labor_other_cost, item_count, source_file, created_by, created_at
                FROM cs_erp_bom_version WHERE bom_id = %s ORDER BY version_no DESC LIMIT 20
                """,
                (bom_id,),
            )
            versions = [_normalize_bom_row(r) for r in cur.fetchall()]
            dyn_cats: Dict[str, float] = {}
            for it in items:
                c = _clean_str(it.get("category_type")) or "原材料"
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


def delete_erp_bom(bom_id: int, tenant_id: int) -> bool:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM cs_erp_bom WHERE id = %s AND tenant_id = %s", (bom_id, tenant_id))
            if not cur.fetchone():
                return False
            cur.execute("DELETE FROM cs_erp_bom_item WHERE bom_id = %s", (bom_id,))
            cur.execute("DELETE FROM cs_erp_bom_version WHERE bom_id = %s", (bom_id,))
            cur.execute("DELETE FROM cs_erp_bom WHERE id = %s AND tenant_id = %s", (bom_id, tenant_id))
        conn.commit()
    return True


def list_price_book(tenant_id: int, q: str = "", limit: int = 100) -> List[Dict[str, Any]]:
    safe_limit = min(max(int(limit or 100), 1), 200)
    keyword = (q or "").strip()
    with _erp_db() as conn:
        with conn.cursor() as cur:
            if keyword:
                like = f"%{keyword}%"
                cur.execute(
                    """
                    SELECT * FROM cs_erp_bom_price_book
                    WHERE tenant_id = %s AND (spec LIKE %s OR lcsc_code LIKE %s OR mpn LIKE %s OR part_name LIKE %s)
                    ORDER BY updated_at DESC LIMIT %s
                    """,
                    (tenant_id, like, like, like, like, safe_limit),
                )
            else:
                cur.execute(
                    "SELECT * FROM cs_erp_bom_price_book WHERE tenant_id = %s ORDER BY updated_at DESC LIMIT %s",
                    (tenant_id, safe_limit),
                )
            return [_row_dict(r) for r in cur.fetchall()]


def push_bom_cost_to_erp_material(
    bom_id: int,
    tenant_id: int,
    bar_code: str,
    material_name: str = "",
    token: str = "",
    sync_to_ae: bool = False,
    factory_markup_pct: Optional[float] = None,
    pricing_mode: Optional[str] = None,
    pricing_value: Optional[float] = None,
    rounding_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """按 BOM 成本与自定义出厂价策略生成出厂价，写回 ERP 商品参考采购价（purchaseDecimal），并同步关联的速卖通 SKU 成本。"""
    detail = get_erp_bom_detail(bom_id, tenant_id=tenant_id)
    if not detail:
        raise ValueError("未找到对应的 BOM 成本方案")
    if int(detail.get("unresolved_count") or 0) > 0:
        raise ValueError("当前 BOM 仍有未定价物料，请先补填单价或设为不计入后再同步")

    code = (bar_code or detail.get("material_bar_code") or "").strip()
    if not code:
        raise ValueError("请选择或填写要关联的 ERP 商品条码")

    bom_cost = round(float(detail.get("total_cost") or 0.0), 4)
    pricing = compute_factory_pricing(
        total_cost=bom_cost,
        pricing_mode=pricing_mode or detail.get("pricing_mode") or "MARKUP_PCT",
        pricing_value=pricing_value if pricing_value is not None else detail.get("pricing_value"),
        factory_markup_pct=factory_markup_pct if factory_markup_pct is not None else detail.get("factory_markup_pct"),
        factory_cost=detail.get("factory_cost"),
        rounding_mode=rounding_mode or detail.get("rounding_mode") or "NONE",
    )
    pct = pricing["factory_markup_pct"]
    factory_cost = round(float(pricing["factory_cost"]), 4)
    if factory_cost <= 0:
        raise ValueError("生成后的出厂价必须大于 0 才能同步商品成本价")

    headers = {"X-Internal-Secret": ERP_INTERNAL_SECRET}
    if token:
        headers["X-Access-Token"] = token
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        resp = client.post(
            f"{ERP_BASE_URL}/bridge/materials/update-cost",
            headers=headers,
            json={"barCode": code, "purchaseDecimal": factory_cost},
        )
    if resp.status_code != 200 or resp.json().get("code") != 200:
        msg = resp.json().get("data") if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise RuntimeError(f"同步 ERP 商品成本价失败: {msg}")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE cs_erp_bom
                SET material_bar_code = %s,
                    material_name = COALESCE(NULLIF(%s, ''), material_name),
                    pricing_mode = %s,
                    pricing_value = %s,
                    rounding_mode = %s,
                    factory_markup_pct = %s,
                    factory_cost = %s
                WHERE id = %s AND tenant_id = %s
                """,
                (
                    code,
                    (material_name or "").strip()[:200],
                    pricing["pricing_mode"],
                    pricing["pricing_value"],
                    pricing["rounding_mode"],
                    round(pct, 4),
                    factory_cost,
                    bom_id,
                    tenant_id,
                ),
            )
        conn.commit()

    ae_synced = 0
    if sync_to_ae:
        try:
            from backend.plugin_manager import is_ae_plugin_active
            if is_ae_plugin_active():
                from backend.database import get_db_connection
                ae_conn = get_db_connection()
                try:
                    rows = ae_conn.execute(
                        "SELECT DISTINCT sku_id FROM sku_erp_mapping WHERE erp_bar_code = ? AND COALESCE(auto_sync_cost, 1) = 1",
                        (code,),
                    ).fetchall()
                    sku_ids = [r["sku_id"] for r in rows]
                    if sku_ids:
                        ph_s = ",".join("?" for _ in sku_ids)
                        all_bindings = [
                            dict(r)
                            for r in ae_conn.execute(
                                f"SELECT sku_id, erp_bar_code, deduct_qty FROM sku_erp_mapping WHERE sku_id IN ({ph_s})",
                                sku_ids,
                            ).fetchall()
                        ]
                        involved_codes = list({str(b["erp_bar_code"]) for b in all_bindings if b.get("erp_bar_code")})
                        price_map: Dict[str, float] = {code: factory_cost}
                        if involved_codes:
                            with _erp_db() as erp_c:
                                with erp_c.cursor() as erp_cur:
                                    ph_c = ",".join(["%s"] * len(involved_codes))
                                    erp_cur.execute(
                                        f"""
                                        SELECT me.bar_code, me.purchase_decimal
                                        FROM jsh_material_extend me
                                        WHERE me.tenant_id = %s
                                          AND COALESCE(me.delete_flag, '0') != '1'
                                          AND me.bar_code IN ({ph_c})
                                        """,
                                        [tenant_id, *involved_codes],
                                    )
                                    for pr in erp_cur.fetchall():
                                        bc = str(pr.get("bar_code") or "")
                                        if bc and bc != code:
                                            price_map[bc] = float(pr.get("purchase_decimal") or 0.0)

                        by_sku: Dict[str, List[Dict[str, Any]]] = {}
                        for b in all_bindings:
                            by_sku.setdefault(str(b["sku_id"]), []).append(b)
                        for sid, blist in by_sku.items():
                            combo_cost = sum(
                                float(price_map.get(str(b["erp_bar_code"]), 0.0)) * float(b.get("deduct_qty") or 1.0)
                                for b in blist
                            )
                            if combo_cost > 0:
                                cur_ae = ae_conn.execute(
                                    "UPDATE product_skus SET cost_price = ?, updated_at = CURRENT_TIMESTAMP WHERE sku_id = ?",
                                    (round(combo_cost, 4), sid),
                                )
                                ae_synced += cur_ae.rowcount
                        ae_conn.commit()
                finally:
                    ae_conn.close()
        except Exception:
            ae_synced = 0

    return {
        "success": True,
        "barCode": code,
        "bom_cost": bom_cost,
        "pricing_mode": pricing["pricing_mode"],
        "pricing_value": pricing["pricing_value"],
        "rounding_mode": pricing["rounding_mode"],
        "factory_markup_pct": round(pct, 4),
        "factory_cost": factory_cost,
        "cost": factory_cost,
        "ae_synced": ae_synced,
    }


def generate_bom_template_xlsx() -> bytes:
    """生成带公式、示例行及填写说明的景芯智ERP 标准 BOM 成本导入模板 (.xlsx)。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "标准BOM成本模板"

    headers = [
        "序号",
        "费用分类(必填)",
        "物料名称(必填)",
        "规格型号(必填)",
        "物料编码/料号",
        "品牌",
        "备注/位置",
        "单位",
        "单套用量(必填)",
        "损耗率%",
        "含税单价(CNY)(必填)",
        "计价状态",
        "小计(公式自动计算)",
        "说明",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1890FF", end_color="1890FF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    sample_rows = [
        [1, "原材料", "主材配件A", "标准规格型号-01", "MAT-001", "品牌A", "主位", "PCS", 2, 2, 1.5000, "正常使用", "=ROUND(I2*(1+J2/100)*K2,6)", "示例：相同规格不同品牌将自动分档比价"],
        [2, "原材料", "外购核心件", "核心组件-V2", "MAT-002", "品牌B", "", "PCS", 1, 0, 12.0000, "手工补价", "=ROUND(I3*(1+J3/100)*K3,6)", "示例：自动沉淀至公共物料品牌库"],
        [3, "原材料", "可选预留件", "预留配件-X", "", "", "", "PCS", 1, 0, 0.0000, "不计入", "=IF(L4=\"不计入\",0,ROUND(I4*(1+J4/100)*K4,6))", "示例：标记不计入则按0跳过"],
        [4, "加工制费", "外协加工费", "喷涂/贴片/工艺加工摊销", "", "", "", "套", 1, 0, 1.2000, "正常使用", "=ROUND(I5*(1+J5/100)*K5,6)", ""],
        [5, "包装辅料", "包装彩盒", "通用定制彩盒+说明书", "", "", "", "套", 1, 1, 2.6000, "正常使用", "=ROUND(I6*(1+J6/100)*K6,6)", ""],
        [6, "人工费用", "组装测试人工", "组装及质检人工费", "", "", "", "套", 1, 0, 1.5000, "正常使用", "=ROUND(I7*(1+J7/100)*K7,6)", ""],
    ]
    for r in sample_rows:
        ws.append(r)

    widths = [8, 16, 18, 26, 16, 14, 14, 8, 16, 10, 20, 16, 20, 30]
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
        ["5. 格式兼容：除本通用模板外，亦兼容『嘉立创配单预报价』及『序号/名称/规格/用量/单价/总价』等常用制造BOM格式。"],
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


def list_master_materials(tenant_id: int, q: str = "", category_type: str = "") -> List[Dict[str, Any]]:
    """获取公共物料主库列表，附带引用BOM数、报价家数、有效最低价及首选供应商。"""
    keyword = (q or "").strip()
    cat = (category_type or "").strip()
    today = _today_str()

    with _erp_db() as conn:
        with conn.cursor() as cur:
            clauses = ["m.tenant_id = %s"]
            params: List[Any] = [tenant_id]
            if keyword:
                like = f"%{keyword}%"
                clauses.append("(m.material_code LIKE %s OR m.part_name LIKE %s OR m.spec LIKE %s OR m.mpn LIKE %s OR m.lcsc_code LIKE %s)")
                params.extend([like, like, like, like, like])
            if cat:
                clauses.append("m.category_type = %s")
                params.append(cat)

            where_sql = " AND ".join(clauses)
            cur.execute(
                f"""
                SELECT
                  m.*,
                  COUNT(DISTINCT i.bom_id) AS bom_ref_count,
                  COALESCE(SUM(CASE WHEN i.supply_status != 'DNP' THEN i.unit_qty ELSE 0 END), 0) AS total_unit_qty
                FROM cs_erp_bom_material m
                LEFT JOIN cs_erp_bom_item i ON i.master_material_id = m.id
                WHERE {where_sql}
                GROUP BY m.id
                ORDER BY bom_ref_count DESC, m.updated_at DESC, m.id DESC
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
                WHERE tenant_id = %s AND material_id IN ({ph}) AND COALESCE(is_active, 1) = 1
                ORDER BY is_preferred DESC, effective_unit_price ASC, moq ASC
                """,
                [tenant_id, *mat_ids],
            )
            quotes_by_mat: Dict[int, List[Dict[str, Any]]] = {}
            for qrow in cur.fetchall():
                qd = _row_dict(qrow) or {}
                qd["is_expired"] = _is_quote_expired(str(qd.get("valid_until") or ""), today=today)
                quotes_by_mat.setdefault(int(qd["material_id"]), []).append(qd)

            cur.execute(
                f"""
                SELECT material_id, COUNT(*) AS alias_count
                FROM cs_erp_bom_material_alias
                WHERE tenant_id = %s AND material_id IN ({ph})
                GROUP BY material_id
                """,
                [tenant_id, *mat_ids],
            )
            alias_cnt_map = {int(r["material_id"]): int(r["alias_count"]) for r in cur.fetchall()}

            for m in mats:
                mid = int(m["id"])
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
                m["alias_count"] = alias_cnt_map.get(mid, 0)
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

            cur.execute(
                """
                SELECT * FROM cs_erp_bom_supplier_quote
                WHERE tenant_id = %s AND material_id = %s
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
                "SELECT * FROM cs_erp_bom_material_alias WHERE tenant_id = %s AND material_id = %s ORDER BY id DESC",
                (tenant_id, material_id),
            )
            aliases = [_row_dict(r) for r in cur.fetchall()]

            cur.execute(
                """
                SELECT
                  b.id AS bom_id, b.bom_name, b.material_bar_code, b.material_name,
                  b.total_cost AS bom_total_cost, b.factory_cost AS bom_factory_cost,
                  i.id AS item_id, i.part_name, i.spec, i.brand, i.mpn, i.lcsc_code, i.unit_qty, i.loss_rate,
                  i.unit_price, i.line_cost, i.supply_status, i.designator
                FROM cs_erp_bom_item i
                JOIN cs_erp_bom b ON i.bom_id = b.id
                WHERE i.master_material_id = %s AND b.tenant_id = %s
                ORDER BY b.updated_at DESC, i.id ASC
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
                "aliases": aliases,
                "used_in_boms": used_in_boms,
                "price_history": price_history,
            }


def update_master_material_meta(material_id: int, tenant_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (material_id, tenant_id))
            old = cur.fetchone()
            if not old:
                raise ValueError("未找到对应的公共物料")
            cat = (_clean_str(payload.get("category_type")) or _clean_str(old.get("category_type")) or "原材料")[:32]
            std_price = float(payload["std_price"]) if payload.get("std_price") is not None else float(old["std_price"] or 0.0)
            loss_rate = float(payload["default_loss_rate"]) if payload.get("default_loss_rate") is not None else float(old["default_loss_rate"] or 0.0)
            cur.execute(
                """
                UPDATE cs_erp_bom_material
                SET material_code = %s,
                    category_type = %s,
                    part_name = %s,
                    spec = %s,
                    mpn = %s,
                    brand = %s,
                    lcsc_code = %s,
                    unit = %s,
                    default_loss_rate = %s,
                    std_price = %s,
                    notes = %s
                WHERE id = %s AND tenant_id = %s
                """,
                (
                    _clean_str(payload.get("material_code", old.get("material_code")))[:64],
                    cat,
                    _clean_str(payload.get("part_name", old.get("part_name")))[:120],
                    _clean_str(payload.get("spec", old.get("spec")))[:255],
                    _clean_str(payload.get("mpn", old.get("mpn")))[:120],
                    _clean_str(payload.get("brand", old.get("brand")))[:120],
                    _clean_str(payload.get("lcsc_code", old.get("lcsc_code")))[:64],
                    _clean_str(payload.get("unit", old.get("unit") or "PCS"))[:32],
                    max(0.0, loss_rate),
                    max(0.0, std_price),
                    _clean_str(payload.get("notes", old.get("notes")))[:255],
                    material_id,
                    tenant_id,
                ),
            )
        conn.commit()
    return get_master_material_detail(material_id, tenant_id) or {}


def upsert_supplier_quote(tenant_id: int, material_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """新增或更新某物料的供应商/品牌/阶梯报价；若设为首选，同步更新物料核定标准价。"""
    supplier_name = _clean_str(payload.get("supplier_name"))
    if not supplier_name:
        raise ValueError("供应商名称不能为空")
    raw_price = float(payload.get("raw_price") or 0.0)
    if raw_price < 0:
        raise ValueError("报价单价不能为负数")
    tax_included = 1 if bool(payload.get("tax_included", True)) else 0
    tax_rate_pct = max(0.0, float(payload.get("tax_rate_pct") if payload.get("tax_rate_pct") is not None else 13.0))
    eff_price = _compute_effective_quote_price(raw_price, tax_included=bool(tax_included), tax_rate_pct=tax_rate_pct)
    moq = max(1.0, float(payload.get("moq") or 1.0))
    lead_time = max(0, int(payload.get("lead_time_days") if payload.get("lead_time_days") is not None else 1))
    valid_until = _clean_str(payload.get("valid_until"))[:16]
    is_preferred = 1 if bool(payload.get("is_preferred", False)) else 0
    is_active = 1 if bool(payload.get("is_active", True)) else 0
    quote_id = payload.get("id")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (material_id, tenant_id))
            if not cur.fetchone():
                raise ValueError("未找到对应的公共物料")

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
                        moq=%s, raw_price=%s, tax_included=%s, tax_rate_pct=%s, effective_unit_price=%s,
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
                      moq, raw_price, tax_included, tax_rate_pct, effective_unit_price,
                      lead_time_days, valid_until, is_preferred, is_active, remark
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        tenant_id,
                        material_id,
                        supplier_name[:120],
                        _clean_str(payload.get("brand"))[:120],
                        _clean_str(payload.get("alt_mpn"))[:120],
                        _clean_str(payload.get("vendor_sku"))[:64],
                        moq,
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

            if is_preferred and eff_price > 0:
                cur.execute(
                    "UPDATE cs_erp_bom_material SET std_price = %s, preferred_quote_id = %s WHERE id = %s AND tenant_id = %s",
                    (eff_price, saved_qid, material_id, tenant_id),
                )
        conn.commit()
    return get_master_material_detail(material_id, tenant_id) or {}


def delete_supplier_quote(tenant_id: int, quote_id: int) -> Dict[str, Any]:
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT material_id FROM cs_erp_bom_supplier_quote WHERE id = %s AND tenant_id = %s", (quote_id, tenant_id))
            row = cur.fetchone()
            if not row:
                raise ValueError("未找到该报价记录")
            mat_id = int(row["material_id"])
            cur.execute("DELETE FROM cs_erp_bom_supplier_quote WHERE id = %s AND tenant_id = %s", (quote_id, tenant_id))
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
    old_factory = float(bom.get("factory_cost") or 0.0)
    old_ver = int(bom.get("version_no") or 1)
    new_ver = old_ver + 1

    cur.execute("SELECT * FROM cs_erp_bom_item WHERE bom_id = %s ORDER BY id ASC", (bom_id,))
    items = [_row_dict(r) for r in cur.fetchall()]
    calc = compute_item_and_summary(
        items,
        calc_mode=str(bom.get("calc_mode") or "unit"),
        batch_qty=float(bom.get("batch_qty") or 1.0),
        factory_markup_pct=float(bom.get("factory_markup_pct") or 0.0),
        pricing_mode=str(bom.get("pricing_mode") or "MARKUP_PCT"),
        pricing_value=float(bom.get("pricing_value") or 0.0),
        factory_cost=float(bom.get("factory_cost") or 0.0),
        rounding_mode=str(bom.get("rounding_mode") or "NONE"),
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
          total_cost=%s, factory_markup_pct=%s, factory_cost=%s,
          unresolved_count=%s, version_no=%s, updated_by=%s
        WHERE id=%s AND tenant_id=%s
        """,
        (
            calc["electronics_cost"], calc["pcb_mfg_cost"], calc["packaging_cost"], calc["labor_other_cost"],
            calc["total_cost"], calc["factory_markup_pct"], calc["factory_cost"],
            calc["unresolved_count"], new_ver, operator_name[:64],
            bom_id, tenant_id,
        ),
    )

    cur.execute(
        """
        INSERT INTO cs_erp_bom_version (
          bom_id, version_no, total_cost, pricing_mode, pricing_value, rounding_mode,
          factory_markup_pct, factory_cost,
          electronics_cost, pcb_mfg_cost, packaging_cost, labor_other_cost,
          item_count, source_file, snapshot_json, created_by
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            bom_id, new_ver, calc["total_cost"], calc["pricing_mode"], calc["pricing_value"], calc["rounding_mode"],
            calc["factory_markup_pct"], calc["factory_cost"],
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
        "old_factory_cost": round(old_factory, 4),
        "new_factory_cost": round(calc["factory_cost"], 4),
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
                WHERE i.master_material_id = %s AND b.tenant_id = %s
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
                WHERE i.master_material_id = %s AND b.tenant_id = %s AND i.supply_status != 'DNP'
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


def merge_master_materials(
    tenant_id: int,
    target_material_id: int,
    source_material_ids: List[int],
    operator_name: str = "",
) -> Dict[str, Any]:
    """合并多个重复写法的物料为一个主档，保留原 match_key 作为别名映射。"""
    src_ids = [int(x) for x in source_material_ids if int(x) != int(target_material_id)]
    if not src_ids:
        raise ValueError("请选择至少 1 个需要合并进来的重复物料")

    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (target_material_id, tenant_id))
            target = cur.fetchone()
            if not target:
                raise ValueError("目标主物料不存在")

            ph = ",".join(["%s"] * len(src_ids))
            cur.execute(
                f"SELECT * FROM cs_erp_bom_material WHERE tenant_id = %s AND id IN ({ph})",
                [tenant_id, *src_ids],
            )
            sources = cur.fetchall()
            if not sources:
                raise ValueError("未找到待合并的源物料")

            for s in sources:
                sid = int(s["id"])
                cur.execute(
                    """
                    INSERT INTO cs_erp_bom_material_alias (tenant_id, alias_key, material_id, sample_text)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE material_id = VALUES(material_id)
                    """,
                    (tenant_id, s["match_key"], target_material_id, (s.get("spec") or s.get("part_name") or "")[:255]),
                )
                cur.execute(
                    "UPDATE cs_erp_bom_material_alias SET material_id = %s WHERE tenant_id = %s AND material_id = %s",
                    (target_material_id, tenant_id, sid),
                )
                cur.execute(
                    "UPDATE cs_erp_bom_supplier_quote SET material_id = %s, is_preferred = 0 WHERE tenant_id = %s AND material_id = %s",
                    (target_material_id, tenant_id, sid),
                )
                cur.execute(
                    "UPDATE cs_erp_bom_item SET master_material_id = %s WHERE master_material_id = %s",
                    (target_material_id, sid),
                )
                cur.execute("DELETE FROM cs_erp_bom_material WHERE id = %s AND tenant_id = %s", (sid, tenant_id))
        conn.commit()
    return get_master_material_detail(target_material_id, tenant_id) or {}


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
                f"SELECT * FROM cs_erp_bom_item WHERE bom_id IN ({ph}) ORDER BY bom_id ASC, id ASC",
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
        cur_pricing = compute_factory_pricing(
            cur_tot,
            pricing_mode=bom.get("pricing_mode") or "MARKUP_PCT",
            pricing_value=bom.get("pricing_value"),
            factory_markup_pct=bom.get("factory_markup_pct"),
            rounding_mode=bom.get("rounding_mode") or "NONE",
        )
        opt_pricing = compute_factory_pricing(
            opt_tot,
            pricing_mode=bom.get("pricing_mode") or "MARKUP_PCT",
            pricing_value=bom.get("pricing_value"),
            factory_markup_pct=bom.get("factory_markup_pct"),
            rounding_mode=bom.get("rounding_mode") or "NONE",
        )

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
            "current_factory_cost": round(cur_pricing["factory_cost"], 4),
            "optimal_factory_cost": round(opt_pricing["factory_cost"], 4),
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
        "current_factory_cost": single_bom["current_factory_cost"] if single_bom else 0.0,
        "optimal_factory_cost": single_bom["optimal_factory_cost"] if single_bom else 0.0,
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


def apply_optimal_cost_to_bom(
    tenant_id: int,
    bom_id: int,
    include_expired: bool = False,
    max_lead_time_days: Optional[int] = None,
    operator_name: str = "",
) -> Dict[str, Any]:
    """将统计得到的最优单价与推荐品牌方案一键采纳写入该 BOM，并生成新版本。"""
    analysis = analyze_bom_optimal_cost(
        tenant_id=tenant_id,
        bom_plans=[{"bom_id": bom_id}],
        include_expired=include_expired,
        max_lead_time_days=max_lead_time_days,
    )
    with _erp_db() as conn:
        with conn.cursor() as cur:
            for row in analysis["items"]:
                if row["supply_status"] == "DNP" or not row.get("item_id"):
                    continue
                opt_p = float(row.get("optimal_unit_price") or 0.0)
                if opt_p <= 0:
                    continue
                sup = _clean_str(row.get("optimal_supplier"))
                brand_v = _clean_str(row.get("optimal_brand"))
                cur.execute(
                    """
                    UPDATE cs_erp_bom_item
                    SET unit_price = %s,
                        brand = COALESCE(NULLIF(%s, ''), brand),
                        source_channel = %s,
                        supply_status = CASE WHEN supply_status = 'MISSING_PRICE' THEN 'MANUAL_PRICE' ELSE supply_status END
                    WHERE id = %s AND bom_id = %s
                    """,
                    (opt_p, brand_v[:120], sup[:64], int(row["item_id"]), bom_id),
                )
            diff_res = _recompute_single_bom_in_tx(
                cur,
                bom_id,
                tenant_id,
                operator_name=operator_name,
                source_tag="采纳最优品牌比价方案",
            )
        conn.commit()
    return {
        "updated": diff_res,
        "analysis": analysis,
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
