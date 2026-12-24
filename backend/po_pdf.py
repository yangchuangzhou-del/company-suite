# -*- coding: utf-8 -*-
"""
采购订单标准 PDF 矢量生成模块（基于 PyMuPDF fitz.Story，支持单份 PDF 与多供应商 ZIP 批量导出）。
"""
from __future__ import annotations

import base64
import html as html_lib
import io
import os
import re
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Tuple

import fitz


def _safe_filename(name: str, fallback: str = "未命名") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", str(name or "").strip())
    cleaned = cleaned.strip("._ ")
    return (cleaned or fallback)[:60]


def _esc(val: Any) -> str:
    return html_lib.escape("" if val is None else str(val))


def _trim_num(val: Any, digits: int = 6) -> str:
    try:
        num = float(val)
    except Exception:
        return "0"
    if abs(num) < 1e-12:
        return "0"
    text = f"{num:.{digits}f}".rstrip("0").rstrip(".")
    return text or "0"


def _find_cjk_font_dir_and_name() -> Tuple[str, str]:
    """查找 Windows/Linux 常见中文字体，确保 PDF 矢量中文清晰显示。"""
    candidates = [
        (r"C:\Windows\Fonts", "simsun.ttc", "SimSun"),
        (r"C:\Windows\Fonts", "msyh.ttc", "Microsoft YaHei"),
        (r"C:\Windows\Fonts", "simhei.ttf", "SimHei"),
        ("/usr/share/fonts/truetype/noto", "NotoSansCJK-Regular.ttc", "Noto Sans CJK SC"),
        ("/usr/share/fonts/opentype/noto", "NotoSansCJK-Regular.ttc", "Noto Sans CJK SC"),
    ]
    for folder, filename, family in candidates:
        full_path = os.path.join(folder, filename)
        if os.path.isfile(full_path):
            return folder, family
    return "", "sans-serif"


def _build_po_html(order: Dict[str, Any], font_family: str) -> str:
    header = order.get("header") or {}
    company = order.get("company") or {}
    items = order.get("items") or []

    order_date = str(header.get("orderDate") or datetime.now().strftime("%Y年%m月%d日"))
    bill_no = str(header.get("billNo") or "")
    supplier_name = str(order.get("supplierName") or header.get("supplierDisplay") or "-")
    depot_name = str(header.get("depotName") or "")
    maker = str(header.get("maker") or "")
    shipping_mark = str(header.get("shippingMark") or "")

    comp_name = str(company.get("name") or "")
    comp_contact = str(company.get("contact") or "")
    comp_phone = str(company.get("phone") or "")
    comp_address = str(company.get("address") or "")

    total_qty = 0
    total_amount = 0.0
    rows_html_parts: List[str] = []
    for it in items:
        qty = int(round(float(it.get("qty") or 0)))
        unit_price = float(it.get("unitPrice") or 0.0)
        amount = float(it.get("amount") if it.get("amount") is not None else (qty * unit_price))
        total_qty += qty
        total_amount += amount
        rows_html_parts.append(
            f"""
            <tr>
              <td>{_esc(it.get("name") or "")}</td>
              <td>{_esc(it.get("brand") or "")}</td>
              <td>{_esc(it.get("standard") or it.get("specModel") or "")}</td>
              <td>{_esc(it.get("model") or "")}</td>
              <td>{qty}</td>
              <td>{_esc(it.get("unit") or "")}</td>
              <td>{_esc(_trim_num(unit_price, 6))}</td>
              <td>{_esc(_trim_num(round(amount, 2), 2))}</td>
              <td>{_esc(it.get("remark") or "")}</td>
            </tr>
            """
        )

    if not rows_html_parts:
        rows_html_parts.append('<tr><td colspan="9" style="color:#666;padding:18px;">暂无明细</td></tr>')

    total_amount_text = f"￥{_trim_num(round(total_amount, 2), 2)}"

    css = f"""
    body {{
        font-family: "{font_family}", "SimSun", "Microsoft YaHei", sans-serif;
        color: #000000;
        font-size: 10pt;
        margin: 0;
        padding: 0;
    }}
    .po-title {{
        text-align: center;
        font-size: 18pt;
        font-weight: bold;
        margin-bottom: 12pt;
    }}
    table.meta {{
        width: 100%;
        border-collapse: collapse;
        margin-bottom: 10pt;
    }}
    table.meta td {{
        border: none;
        padding: 3pt 2pt;
        font-size: 9.5pt;
        text-align: left;
    }}
    .k {{
        font-weight: bold;
    }}
    table.items {{
        width: 100%;
        border-collapse: collapse;
    }}
    table.items th, table.items td {{
        border: 0.75pt solid #000000;
        padding: 5pt 4pt;
        text-align: center;
        vertical-align: middle;
        font-size: 9.5pt;
    }}
    table.items th {{
        font-weight: bold;
        background-color: #fafafa;
    }}
    .total-row td {{
        font-weight: bold;
    }}
    .sign-wrap {{
        margin-top: 36pt;
        text-align: right;
        font-size: 10.5pt;
        line-height: 1.9;
    }}
    """

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" /><style>{css}</style></head>
<body>
  <div class="po-title">采购订单</div>
  <table class="meta">
    <tr>
      <td style="width:34%;"><span class="k">录单时间：</span>{_esc(order_date)}</td>
      <td style="width:34%;"><span class="k">采购单号：</span>{_esc(bill_no)}</td>
      <td style="width:32%;"><span class="k">供货单位：</span>{_esc(supplier_name)}</td>
    </tr>
    <tr>
      <td><span class="k">收货仓库：</span>{_esc(depot_name)}</td>
      <td><span class="k">制单人：</span>{_esc(maker)}</td>
      <td><span class="k">预计本单应付：</span>{_esc(total_amount_text)}</td>
    </tr>
    <tr>
      <td><span class="k">公司联系人：</span>{_esc(comp_contact)}</td>
      <td><span class="k">公司手机：</span>{_esc(comp_phone)}</td>
      <td><span class="k">外箱唛头：</span>{_esc(shipping_mark)}</td>
    </tr>
    <tr>
      <td colspan="3"><span class="k">公司地址：</span>{_esc(comp_address)}</td>
    </tr>
  </table>
  <table class="items">
    <thead>
      <tr>
        <th style="width:16%;">商品名称</th>
        <th style="width:11%;">品牌</th>
        <th style="width:18%;">规格</th>
        <th style="width:11%;">型号</th>
        <th style="width:7%;">数量</th>
        <th style="width:6%;">单位</th>
        <th style="width:9%;">单价</th>
        <th style="width:10%;">金额</th>
        <th style="width:12%;">明细备注</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows_html_parts)}
      <tr class="total-row">
        <td>合计</td>
        <td></td>
        <td></td>
        <td></td>
        <td>{total_qty}</td>
        <td></td>
        <td></td>
        <td>{_esc(total_amount_text)}</td>
        <td></td>
      </tr>
    </tbody>
  </table>
  <div class="sign-wrap">
    <div><span class="k">公司名称：</span><b>{_esc(comp_name)}</b></div>
    <div><span class="k">日期：</span>{_esc(order_date)}</div>
  </div>
</body>
</html>"""


def render_purchase_order_pdf(order: Dict[str, Any]) -> bytes:
    """将单个供应商的采购订单渲染为标准 A4 矢量 PDF 字节流。"""
    font_dir, font_family = _find_cjk_font_dir_and_name()
    html_str = _build_po_html(order, font_family)

    archive = fitz.Archive(font_dir) if font_dir else None
    story = fitz.Story(html=html_str, archive=archive) if archive else fitz.Story(html=html_str)

    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()

    pdf_bytes = buf.getvalue()

    # 若上传了电子公章（data:image/...;base64,...），叠印到最后一页右下角公司名称上方
    stamp_data_url = str(((order.get("company") or {}).get("stampDataUrl")) or "").strip()
    if stamp_data_url.startswith("data:image/") and "," in stamp_data_url:
        try:
            b64 = stamp_data_url.split(",", 1)[1]
            stamp_bytes = base64.b64decode(b64)
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            if len(doc) > 0:
                page = doc[-1]
                # 定位“公司名称”文本位置以精准叠印红章
                hits = page.search_for("公司名称")
                if hits:
                    r = hits[-1]
                    cx = r.x1 + 55
                    cy = r.y0 + 8
                else:
                    cx = page.rect.width - 135
                    cy = page.rect.height - 140
                stamp_rect = fitz.Rect(cx - 52, cy - 52, cx + 52, cy + 52)
                page.insert_image(stamp_rect, stream=stamp_bytes, overlay=True)
            out = io.BytesIO()
            doc.save(out)
            doc.close()
            pdf_bytes = out.getvalue()
        except Exception:
            pass

    return pdf_bytes


def export_purchase_orders_bundle(orders: List[Dict[str, Any]]) -> Tuple[bytes, str, str]:
    """
    导出单份 PDF 或多供应商 ZIP 压缩包：
    - 1 家供应商 -> 直接返回独立 PDF 文件
    - 多家供应商 -> 返回 ZIP 包，内含按供应商和采购单号区分命名的多份 PDF 文件
    """
    valid_orders = [o for o in (orders or []) if o and (o.get("items") or [])]
    if not valid_orders:
        raise ValueError("没有可导出的采购订单明细")

    if len(valid_orders) == 1:
        o = valid_orders[0]
        sup = _safe_filename(o.get("supplierName") or (o.get("header") or {}).get("supplierDisplay") or "未指定供应商")
        bill_no = _safe_filename((o.get("header") or {}).get("billNo") or datetime.now().strftime("%Y%m%d%H%M"))
        pdf_bytes = render_purchase_order_pdf(o)
        filename = f"采购订单_{sup}_{bill_no}.pdf"
        return pdf_bytes, "application/pdf", filename

    zip_buf = io.BytesIO()
    used_names = set()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, o in enumerate(valid_orders, start=1):
            sup = _safe_filename(o.get("supplierName") or (o.get("header") or {}).get("supplierDisplay") or f"供应商{idx}")
            bill_no = _safe_filename((o.get("header") or {}).get("billNo") or f"{datetime.now().strftime('%Y%m%d')}_{idx:02d}")
            base_name = f"采购订单_{sup}_{bill_no}.pdf"
            final_name = base_name
            dup = 2
            while final_name in used_names:
                final_name = f"采购订单_{sup}_{bill_no}_{dup}.pdf"
                dup += 1
            used_names.add(final_name)
            zf.writestr(final_name, render_purchase_order_pdf(o))

    date_tag = datetime.now().strftime("%Y%m%d_%H%M")
    zip_name = f"采购订单汇总_{date_tag}_共{len(valid_orders)}家.zip"
    return zip_buf.getvalue(), "application/zip", zip_name
