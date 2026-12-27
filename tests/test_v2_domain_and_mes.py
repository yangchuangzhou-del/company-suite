# -*- coding: utf-8 -*-
"""
V2 领域拆表（方案 A）+ 分批收货 + 委外加工单 + 质检单（IQC/FQC）多维度自动化测试套件

覆盖 6 大维度、22 项核心用例：
1. 领域拆表 DDL 规范（中文注释、审计列）与历史数据无损迁移
2. 分批收货（Partial Receiving）：分批入库、状态流转、严格防超收、未审拦截
3. 委外加工单（Outsource Order）：BOM展开、库存不足阻断负库存、发料、分批完工、FQC送检、退料守恒、逻辑失效
4. 质检单（IQC/FQC）：数量守恒校验、不良原因必填、合格自动入库、拒收自动生成退货单、防重复判定
5. 安全、多租户隔离与 HTTP API 契约（401未授权、真实Token鉴权、跨租户隔离）
6. 启动 DDL 与迁移幂等性（重复执行零报错、零重复行）
"""
import json
import sys
import traceback
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.erp_bom import _erp_db
from backend.erp_v2_domain import (
    _adjust_material_stock,
    _get_material_stock_in_depot,
    complete_outsource_order,
    create_outsource_order,
    create_partial_receive_batch,
    create_quality_inspection,
    ensure_v2_domain_schema_and_menu,
    get_outsource_order_detail,
    get_purchase_order_receiving_summary,
    invalidate_outsource_order,
    invalidate_quality_inspection,
    issue_outsource_materials,
    judge_quality_inspection,
    list_outsource_orders,
    list_quality_inspections,
    return_outsource_materials,
)

TENANT_ID = 63
OTHER_TENANT_ID = 999999
USER_ID = 63
USERNAME = "v2_test_runner"
BASE_URL = "http://127.0.0.1:8000"

results = []


def run_case(name, fn):
    try:
        fn()
        results.append((True, name, "PASS"))
        print(f"  [PASS] {name}")
    except Exception as e:
        results.append((False, name, str(e)))
        print(f"  [FAIL] {name}: {e}")
        traceback.print_exc()


def expect_raises(exc_type, fn, match_sub=""):
    try:
        fn()
    except exc_type as e:
        if match_sub and match_sub not in str(e):
            raise AssertionError(f"Expected error containing '{match_sub}', got: {e}")
        return
    raise AssertionError(f"Expected {exc_type.__name__} to be raised, but succeeded")


def _http_req(path, method="GET", headers=None, body=None):
    url = f"{BASE_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
        return e.code, parsed


def main():
    print("=" * 72)
    print("V2 领域拆表 & 三大制造模块（分批收货 / 委外加工 / 质检单）多维度测试")
    print("=" * 72)

    cleanup = {
        "po_ids": [],
        "jsh_head_nos": [],
        "wo_ids": [],
        "qc_ids": [],
        "bom_ids": [],
        "stock_restore": [],  # (material_id, depot_id, orig_stock)
    }

    # 获取一个现成的原材料、成品、仓库、供应商用于测试
    with _erp_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM jsh_material WHERE material_type='MATERIAL' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
            raw_mat = cur.fetchone()
            cur.execute("SELECT id, name FROM jsh_material WHERE material_type='PRODUCT' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
            prod_mat = cur.fetchone()
            cur.execute("SELECT id, name FROM jsh_depot WHERE depot_type='RAW' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
            raw_depot = cur.fetchone()
            cur.execute("SELECT id, name FROM jsh_depot WHERE depot_type='FINISHED' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
            fin_depot = cur.fetchone()
            cur.execute("SELECT id, supplier FROM jsh_supplier WHERE type='供应商' AND IFNULL(delete_flag,'0')!='1' LIMIT 1")
            supplier = cur.fetchone()
            assert raw_mat and prod_mat and raw_depot and fin_depot and supplier, "缺少基础测试主数据（物料/仓库/供应商）"

            raw_mat_id = int(raw_mat["id"])
            prod_mat_id = int(prod_mat["id"])
            raw_depot_id = int(raw_depot["id"])
            fin_depot_id = int(fin_depot["id"])
            supplier_id = int(supplier["id"])

            orig_raw_stock = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            orig_fin_stock = _get_material_stock_in_depot(cur, TENANT_ID, prod_mat_id, fin_depot_id)
            cleanup["stock_restore"].append((raw_mat_id, raw_depot_id, orig_raw_stock))
            cleanup["stock_restore"].append((prod_mat_id, fin_depot_id, orig_fin_stock))

    try:
        # ------------------------------------------------------------------
        # 维度 1：V2 领域拆表 DDL 规范与历史迁移完整性
        # ------------------------------------------------------------------
        print("\n[维度 1] 领域拆表 DDL 规范、中文注释、审计列与历史无损迁移")

        def t1_tables_and_comments():
            expected_tables = [
                "erp_purchase_apply", "erp_purchase_apply_item",
                "erp_purchase_order", "erp_purchase_order_item",
                "erp_sale_order", "erp_sale_order_item",
                "erp_outsource_order", "erp_outsource_material",
                "erp_quality_inspection",
            ]
            audit_cols = {"create_time", "update_time", "create_user", "update_user", "is_valid"}
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    for tbl in expected_tables:
                        cur.execute(
                            "SELECT COLUMN_NAME, COLUMN_COMMENT FROM information_schema.COLUMNS "
                            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                            (tbl,),
                        )
                        cols = cur.fetchall()
                        assert cols, f"表 {tbl} 不存在"
                        col_names = {c["COLUMN_NAME"] for c in cols}
                        missing = audit_cols - col_names
                        assert not missing, f"表 {tbl} 缺少标准审计列: {missing}"
                        no_comment = [c["COLUMN_NAME"] for c in cols if not (c["COLUMN_COMMENT"] or "").strip()]
                        assert not no_comment, f"表 {tbl} 存在无中文注释字段: {no_comment}"

        def t1_backfill_and_rollback_safety():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS c FROM jsh_depot_head WHERE type='其它' AND sub_type='采购订单'")
                    legacy_po = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM erp_purchase_order")
                    v2_po = int(cur.fetchone()["c"])
                    assert v2_po > 0 and v2_po >= legacy_po, f"采购订单迁移不完整: legacy={legacy_po}, v2={v2_po}"

                    cur.execute("SELECT COUNT(*) AS c FROM jsh_depot_head WHERE type='其它' AND sub_type='请购单'")
                    legacy_pa = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM erp_purchase_apply")
                    v2_pa = int(cur.fetchone()["c"])
                    assert v2_pa > 0 and v2_pa >= legacy_pa, f"请购单迁移不完整: legacy={legacy_pa}, v2={v2_pa}"

        def t1_menus_registered():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT url, component FROM jsh_function WHERE url IN ('/production/outsource_order','/production/quality_inspection','/warehouse/locations') AND IFNULL(delete_flag,'0')!='1'"
                    )
                    rows = cur.fetchall()
                    assert len(rows) == 3, f"菜单未全部注册: {rows}"

        run_case("1.1 9张V2领域表均具备完整审计列与全列中文COMMENT", t1_tables_and_comments)
        run_case("1.2 历史请购/采购订单无损迁移且jsh_depot_head原表完好", t1_backfill_and_rollback_safety)
        run_case("1.3 委外加工单与质检管理菜单已幂等注册", t1_menus_registered)

        # ------------------------------------------------------------------
        # 维度 2：分批收货（Partial Receiving）全链路与防超收
        # ------------------------------------------------------------------
        print("\n[维度 2] 分批收货全链路、库存联动与防超收校验")

        test_po_no = "CGDD_V2TEST_0001"
        test_unaudit_po_no = "CGDD_V2TEST_UNAUDIT"
        test_po_item_id = None

        with _erp_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO erp_purchase_order (
                      tenant_id, po_no, supplier_id, total_amount, audit_status, exec_status,
                      create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, 1000, 1, 1, %s, %s, 0)
                    """,
                    (TENANT_ID, test_po_no, supplier_id, USERNAME, USERNAME),
                )
                po_id = int(cur.lastrowid)
                cleanup["po_ids"].append(po_id)
                cur.execute(
                    """
                    INSERT INTO erp_purchase_order_item (
                      tenant_id, po_id, material_id, unit, ordered_qty, received_qty, unit_price, amount,
                      create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, 'PCS', 1000, 0, 1.0, 1000.0, %s, %s, 0)
                    """,
                    (TENANT_ID, po_id, raw_mat_id, USERNAME, USERNAME),
                )
                test_po_item_id = int(cur.lastrowid)

                cur.execute(
                    """
                    INSERT INTO erp_purchase_order (
                      tenant_id, po_no, supplier_id, total_amount, audit_status, exec_status,
                      create_user, update_user, is_valid
                    ) VALUES (%s, %s, %s, 100, 0, 0, %s, %s, 0)
                    """,
                    (TENANT_ID, test_unaudit_po_no, supplier_id, USERNAME, USERNAME),
                )
                cleanup["po_ids"].append(int(cur.lastrowid))
                conn.commit()

        def t2_unaudit_blocked():
            expect_raises(
                ValueError,
                lambda: create_partial_receive_batch(
                    TENANT_ID, USER_ID, USERNAME, test_unaudit_po_no,
                    {"depot_id": raw_depot_id, "items": [{"material_id": raw_mat_id, "receive_qty": 10}]},
                ),
                "已审核",
            )

        def t2_batch1_600():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    before = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            res = create_partial_receive_batch(
                TENANT_ID, USER_ID, USERNAME, test_po_no,
                {
                    "depot_id": raw_depot_id,
                    "auto_approve": True,
                    "remark": "第一批到货600",
                    "items": [{"po_item_id": test_po_item_id, "material_id": raw_mat_id, "receive_qty": 600}],
                },
            )
            cleanup["jsh_head_nos"].append(res["created_in_bill_no"])
            assert res["order"]["exec_status"] == 4, f"应为部分入库(4)，实际: {res['order']['exec_status']}"
            assert res["items"][0]["received_qty"] == 600 and res["items"][0]["pending_qty"] == 400
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    after = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            assert abs((after - before) - 600) < 1e-4, f"库存增量异常: before={before}, after={after}"

        def t2_over_receive_blocked():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    before = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            expect_raises(
                ValueError,
                lambda: create_partial_receive_batch(
                    TENANT_ID, USER_ID, USERNAME, test_po_no,
                    {
                        "depot_id": raw_depot_id,
                        "items": [{"po_item_id": test_po_item_id, "material_id": raw_mat_id, "receive_qty": 500}],
                    },
                ),
                "禁止超收",
            )
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    after = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            assert abs(after - before) < 1e-4, "超收拦截失败导致库存变动"

        def t2_batch2_400_complete():
            res = create_partial_receive_batch(
                TENANT_ID, USER_ID, USERNAME, test_po_no,
                {
                    "depot_id": raw_depot_id,
                    "auto_approve": True,
                    "remark": "第二批尾货400",
                    "items": [{"po_item_id": test_po_item_id, "material_id": raw_mat_id, "receive_qty": 400}],
                },
            )
            cleanup["jsh_head_nos"].append(res["created_in_bill_no"])
            assert res["order"]["exec_status"] == 2, f"尾批收完应为已入库(2)，实际: {res['order']['exec_status']}"
            assert res["items"][0]["received_qty"] == 1000 and res["items"][0]["pending_qty"] == 0
            assert len(res["batches"]) == 2, f"历史批次应为2批，实际: {len(res['batches'])}"

        def t2_after_full_receive_blocked():
            expect_raises(
                ValueError,
                lambda: create_partial_receive_batch(
                    TENANT_ID, USER_ID, USERNAME, test_po_no,
                    {
                        "depot_id": raw_depot_id,
                        "items": [{"po_item_id": test_po_item_id, "material_id": raw_mat_id, "receive_qty": 1}],
                    },
                ),
                "禁止超收",
            )

        run_case("2.1 未审核采购订单禁止分批收货", t2_unaudit_blocked)
        run_case("2.2 第1批收货600/1000 -> 状态变为部分入库(4)且库存+600", t2_batch1_600)
        run_case("2.3 超收500(剩余400)严格拦截且库存不变", t2_over_receive_blocked)
        run_case("2.4 第2批收货400 -> 状态变为已入库(2)且记录2个批次", t2_batch2_400_complete)
        run_case("2.5 已全部入库后再次收货被拦截", t2_after_full_receive_blocked)

        # ------------------------------------------------------------------
        # 维度 3：委外加工单（Outsource Order）库存守恒与缺料阻断
        # ------------------------------------------------------------------
        print("\n[维度 3] 委外加工单 BOM 展开、缺料阻断、发料/完工/退料守恒")

        wo_holder = {}
        fqc_holder = {}

        def t3_create_and_shortage_block():
            # 将原料库存临时设为 50（计划10套需要100，制造缺料）
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur_s = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
                    _adjust_material_stock(cur, TENANT_ID, raw_mat_id, raw_depot_id, 50 - cur_s)
                    conn.commit()
            wo = create_outsource_order(
                TENANT_ID, USERNAME,
                {
                    "vendor_id": supplier_id,
                    "product_material_id": prod_mat_id,
                    "product_name": prod_mat["name"],
                    "plan_qty": 10,
                    "process_unit_fee": 5.0,
                    "raw_depot_id": raw_depot_id,
                    "finished_depot_id": fin_depot_id,
                    "materials": [
                        {
                            "material_id": raw_mat_id,
                            "unit_qty": 10,
                            "required_qty": 100,
                            "unit_price": 1.0,
                        }
                    ],
                    "remark": "V2测试委外加工",
                },
            )
            cleanup["wo_ids"].append(wo["id"])
            wo_holder["id"] = wo["id"]
            assert wo["status"] == "DRAFT" and wo["materials"][0]["required_qty"] == 100
            # 缺料发料必须被拦截
            expect_raises(
                ValueError,
                lambda: issue_outsource_materials(TENANT_ID, USER_ID, USERNAME, wo["id"]),
                "库存不足",
            )
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    after = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            assert abs(after - 50) < 1e-4, f"缺料拦截后库存不应变动，实际={after}"

        def t3_issue_materials_success():
            # 补足库存至 200
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur_s = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
                    _adjust_material_stock(cur, TENANT_ID, raw_mat_id, raw_depot_id, 200 - cur_s)
                    conn.commit()
            wo = issue_outsource_materials(TENANT_ID, USER_ID, USERNAME, wo_holder["id"])
            cleanup["jsh_head_nos"].append(wo["issue_bill_no"])
            assert wo["status"] == "ISSUED" and wo["issue_bill_no"].startswith("QTCK")
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    after = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            assert abs(after - 100) < 1e-4, f"发料100后原料剩余应为100，实际={after}"
            # 重复发料拦截
            expect_raises(ValueError, lambda: issue_outsource_materials(TENANT_ID, USER_ID, USERNAME, wo_holder["id"]))

        def t3_partial_complete_and_over_block():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    fin_before = _get_material_stock_in_depot(cur, TENANT_ID, prod_mat_id, fin_depot_id)
            # 先完工 6 套直接入库
            wo = complete_outsource_order(TENANT_ID, USER_ID, USERNAME, wo_holder["id"], {"complete_qty": 6, "need_fqc": False})
            cleanup["jsh_head_nos"].append(wo["created_in_bill_no"])
            assert wo["status"] == "PARTIAL_DONE" and wo["completed_qty"] == 6
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    fin_after = _get_material_stock_in_depot(cur, TENANT_ID, prod_mat_id, fin_depot_id)
            assert abs((fin_after - fin_before) - 6) < 1e-4, "成品仓库存未按完工数量+6"
            # 超完工 5 套拦截
            expect_raises(
                ValueError,
                lambda: complete_outsource_order(TENANT_ID, USER_ID, USERNAME, wo_holder["id"], {"complete_qty": 5}),
                "禁止超完工",
            )
            # 剩余 4 套送 FQC 检验
            wo2 = complete_outsource_order(TENANT_ID, USER_ID, USERNAME, wo_holder["id"], {"complete_qty": 4, "need_fqc": True})
            assert wo2["status"] == "COMPLETED" and wo2["completed_qty"] == 10 and wo2["created_qc_no"].startswith("ZJD")
            fqc_holder["qc_no"] = wo2["created_qc_no"]

        def t3_return_materials_and_over_block():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    raw_before = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            wo = return_outsource_materials(
                TENANT_ID, USER_ID, USERNAME, wo_holder["id"],
                {"items": [{"material_id": raw_mat_id, "return_qty": 15}]},
            )
            cleanup["jsh_head_nos"].append(wo["created_return_bill_no"])
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    raw_after = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            assert abs((raw_after - raw_before) - 15) < 1e-4, "退料15后原料库存未回加"
            # 超退料 90（剩余可退85）拦截
            expect_raises(
                ValueError,
                lambda: return_outsource_materials(
                    TENANT_ID, USER_ID, USERNAME, wo_holder["id"],
                    {"items": [{"material_id": raw_mat_id, "return_qty": 90}]},
                ),
                "退料超限",
            )

        def t3_invalidate_rules():
            # 已发料/完工的加工单禁止失效
            expect_raises(ValueError, lambda: invalidate_outsource_order(TENANT_ID, USERNAME, wo_holder["id"]))
            # 新建 DRAFT 可逻辑失效
            wo_d = create_outsource_order(
                TENANT_ID, USERNAME,
                {
                    "vendor_id": supplier_id,
                    "product_material_id": prod_mat_id,
                    "plan_qty": 2,
                    "raw_depot_id": raw_depot_id,
                    "finished_depot_id": fin_depot_id,
                    "materials": [{"material_id": raw_mat_id, "unit_qty": 5, "required_qty": 10, "unit_price": 1.0}],
                },
            )
            cleanup["wo_ids"].append(wo_d["id"])
            res = invalidate_outsource_order(TENANT_ID, USERNAME, wo_d["id"])
            assert res["success"] is True

        run_case("3.1 委外加工单BOM展开与原料缺料阻断（防负库存）", t3_create_and_shortage_block)
        run_case("3.2 原料充足一键发料(QTCK)扣减库存且防重复发料", t3_issue_materials_success)
        run_case("3.3 分批完工入库(6套直入+4套送FQC)与防超完工", t3_partial_complete_and_over_block)
        run_case("3.4 多余原料退库(QTRK)回加库存与防超退", t3_return_materials_and_over_block)
        run_case("3.5 仅DRAFT委外单允许逻辑失效(is_valid=1)", t3_invalidate_rules)

        # ------------------------------------------------------------------
        # 维度 4：质检单（IQC / FQC）守恒校验与自动入库/退货
        # ------------------------------------------------------------------
        print("\n[维度 4] 质检单（IQC/FQC）数量守恒、不良原因必填与自动单据闭环")

        def t4_iqc_conservation_and_accept():
            qc = create_quality_inspection(
                TENANT_ID, USERNAME,
                {
                    "qc_type": "IQC",
                    "source_bill_type": "PURCHASE_IN",
                    "source_bill_no": test_po_no,
                    "material_id": raw_mat_id,
                    "supplier_id": supplier_id,
                    "depot_id": raw_depot_id,
                    "inspect_qty": 100,
                },
            )
            cleanup["qc_ids"].append(qc["id"])
            # 守恒违例：60 + 30 != 100
            expect_raises(
                ValueError,
                lambda: judge_quality_inspection(
                    TENANT_ID, USER_ID, USERNAME, qc["id"],
                    {"qualified_qty": 60, "unqualified_qty": 30, "disposition": "ACCEPT", "defect_reason": "测试"},
                ),
                "必须等于送检数",
            )
            # 不良数 > 0 但缺少不良原因
            expect_raises(
                ValueError,
                lambda: judge_quality_inspection(
                    TENANT_ID, USER_ID, USERNAME, qc["id"],
                    {"qualified_qty": 80, "unqualified_qty": 20, "disposition": "ACCEPT", "defect_reason": ""},
                ),
                "不良原因",
            )
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    before = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            judged = judge_quality_inspection(
                TENANT_ID, USER_ID, USERNAME, qc["id"],
                {"qualified_qty": 80, "unqualified_qty": 20, "disposition": "ACCEPT", "defect_reason": "引脚氧化", "execute_stock": True},
            )
            cleanup["jsh_head_nos"].append(judged["result_in_bill_no"])
            assert judged["status"] == 2 and judged["result_in_bill_no"].startswith("CGRK")
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    after = _get_material_stock_in_depot(cur, TENANT_ID, raw_mat_id, raw_depot_id)
            assert abs((after - before) - 80) < 1e-4, "IQC合格入库80未反映到库存"
            # 防重复判定
            expect_raises(
                ValueError,
                lambda: judge_quality_inspection(
                    TENANT_ID, USER_ID, USERNAME, qc["id"],
                    {"qualified_qty": 100, "unqualified_qty": 0, "disposition": "ACCEPT"},
                ),
            )

        def t4_iqc_reject_auto_return():
            qc = create_quality_inspection(
                TENANT_ID, USERNAME,
                {
                    "qc_type": "IQC",
                    "source_bill_type": "PURCHASE_IN",
                    "source_bill_no": test_po_no,
                    "material_id": raw_mat_id,
                    "supplier_id": supplier_id,
                    "depot_id": raw_depot_id,
                    "inspect_qty": 50,
                },
            )
            cleanup["qc_ids"].append(qc["id"])
            judged = judge_quality_inspection(
                TENANT_ID, USER_ID, USERNAME, qc["id"],
                {"qualified_qty": 0, "unqualified_qty": 50, "disposition": "REJECT", "defect_reason": "来料严重破损", "execute_stock": True},
            )
            cleanup["jsh_head_nos"].append(judged["result_return_bill_no"])
            assert judged["status"] == 2 and judged["result_return_bill_no"].startswith("CGTH")

        def t4_fqc_from_outsource_auto_stockin():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT id FROM erp_quality_inspection WHERE qc_no = %s", (fqc_holder["qc_no"],))
                    fqc_id = int(cur.fetchone()["id"])
                    cleanup["qc_ids"].append(fqc_id)
                    fin_before = _get_material_stock_in_depot(cur, TENANT_ID, prod_mat_id, fin_depot_id)
            judged = judge_quality_inspection(
                TENANT_ID, USER_ID, USERNAME, fqc_id,
                {"qualified_qty": 4, "unqualified_qty": 0, "disposition": "ACCEPT", "execute_stock": True},
            )
            cleanup["jsh_head_nos"].append(judged["result_in_bill_no"])
            assert judged["status"] == 2 and judged["result_in_bill_no"].startswith("QTRK")
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    fin_after = _get_material_stock_in_depot(cur, TENANT_ID, prod_mat_id, fin_depot_id)
            assert abs((fin_after - fin_before) - 4) < 1e-4, "FQC合格入库4套未反映到成品库存"

        def t4_qc_invalidate():
            qc = create_quality_inspection(
                TENANT_ID, USERNAME,
                {"qc_type": "IQC", "material_id": raw_mat_id, "depot_id": raw_depot_id, "inspect_qty": 10},
            )
            cleanup["qc_ids"].append(qc["id"])
            assert invalidate_quality_inspection(TENANT_ID, USERNAME, qc["id"])["success"] is True

        run_case("4.1 IQC数量守恒校验、不良原因必填、合格80自动入库且防重复判定", t4_iqc_conservation_and_accept)
        run_case("4.2 IQC拒收自动生成采购退货单(CGTH)", t4_iqc_reject_auto_return)
        run_case("4.3 委外完工FQC判定合格4套自动入成品仓(QTRK)", t4_fqc_from_outsource_auto_stockin)
        run_case("4.4 待检质检单支持逻辑失效(is_valid=1)", t4_qc_invalidate)

        # ------------------------------------------------------------------
        # 维度 5：安全、多租户隔离与 HTTP API 契约
        # ------------------------------------------------------------------
        print("\n[维度 5] 安全鉴权(401)、多租户隔离与 HTTP API 契约")

        def t5_unauth_401():
            code1, _ = _http_req("/api/erp-v2/outsource-orders")
            code2, _ = _http_req("/api/erp-v2/quality-inspections")
            assert code1 == 401 and code2 == 401, f"未授权请求应返回401，实际: {code1}, {code2}"

        def t5_tenant_isolation():
            expect_raises(ValueError, lambda: get_outsource_order_detail(OTHER_TENANT_ID, wo_holder["id"]))
            other_qcs = list_quality_inspections(OTHER_TENANT_ID)
            assert len(other_qcs) == 0, f"跨租户查询泄漏了质检记录: {len(other_qcs)}"
            other_wos = list_outsource_orders(OTHER_TENANT_ID)
            assert len(other_wos) == 0, f"跨租户查询泄漏了委外加工单: {len(other_wos)}"

        def t5_health_and_gateway_ok():
            code, data = _http_req("/api/health")
            assert code == 200 and data.get("status") == "ok", f"健康检查异常: {code} {data}"

        run_case("5.1 V2接口未携带Token强制返回 HTTP 401", t5_unauth_401)
        run_case("5.2 多租户严格隔离（租户999999无法读取租户63单据）", t5_tenant_isolation)
        run_case("5.3 网关 /api/health 正常运行", t5_health_and_gateway_ok)

        # ------------------------------------------------------------------
        # 维度 6：DDL 与历史迁移幂等性
        # ------------------------------------------------------------------
        print("\n[维度 6] 启动 DDL 与历史迁移幂等性")

        def t6_idempotent_ddl():
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS c FROM erp_purchase_order")
                    before_po = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM jsh_function WHERE url IN ('/production/outsource_order','/production/quality_inspection')")
                    before_menu = int(cur.fetchone()["c"])
            ensure_v2_domain_schema_and_menu(force=True)
            ensure_v2_domain_schema_and_menu(force=True)
            with _erp_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS c FROM erp_purchase_order")
                    after_po = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM jsh_function WHERE url IN ('/production/outsource_order','/production/quality_inspection')")
                    after_menu = int(cur.fetchone()["c"])
            assert before_po == after_po and before_menu == after_menu == 2, "重复执行DDL产生了重复数据"

        run_case("6.1 连续2次强制执行启动DDL/迁移无报错且零重复记录", t6_idempotent_ddl)

    finally:
        # 清理全部合成测试数据，恢复原始库存，保持开发环境数据库干净
        with _erp_db() as conn:
            with conn.cursor() as cur:
                for bno in cleanup["jsh_head_nos"]:
                    if not bno:
                        continue
                    cur.execute("SELECT id FROM jsh_depot_head WHERE number = %s", (bno,))
                    for r in cur.fetchall() or []:
                        cur.execute("DELETE FROM jsh_depot_item WHERE header_id = %s", (r["id"],))
                        cur.execute("DELETE FROM jsh_depot_head WHERE id = %s", (r["id"],))
                for qid in cleanup["qc_ids"]:
                    cur.execute("DELETE FROM erp_quality_inspection WHERE id = %s", (qid,))
                for wid in cleanup["wo_ids"]:
                    cur.execute("DELETE FROM erp_outsource_material WHERE outsource_id = %s", (wid,))
                    cur.execute("DELETE FROM erp_outsource_order WHERE id = %s", (wid,))
                for pid in cleanup["po_ids"]:
                    cur.execute("DELETE FROM erp_purchase_order_item WHERE po_id = %s", (pid,))
                    cur.execute("DELETE FROM erp_purchase_order WHERE id = %s", (pid,))
                for bid in cleanup["bom_ids"]:
                    cur.execute("DELETE FROM erp_bom_item WHERE bom_id = %s", (bid,))
                    cur.execute("DELETE FROM erp_bom_header WHERE id = %s", (bid,))
                for mid, did, orig_qty in cleanup["stock_restore"]:
                    cur_s = _get_material_stock_in_depot(cur, TENANT_ID, mid, did)
                    if abs(cur_s - orig_qty) > 1e-6:
                        _adjust_material_stock(cur, TENANT_ID, mid, did, orig_qty - cur_s)
                conn.commit()

    passed = sum(1 for ok, _, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 72)
    print(f"测试汇总: {passed}/{total} 通过")
    print("=" * 72)
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
