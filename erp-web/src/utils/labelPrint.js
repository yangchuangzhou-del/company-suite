// 40mm x 30mm 热敏不干胶物料货架标签打印工具（适用桌面热敏标签机与普通 A4 打印）
function escHtml (v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

export function printMaterialLabels (items) {
  const list = Array.isArray(items) ? items.filter(Boolean) : []
  if (!list.length) return false
  const today = new Date().toISOString().slice(0, 10)
  const cards = list.map(it => {
    const pos = (it.shelf_position || it.position || '').trim() || '未设货架'
    const code = (it.bar_code || it.barCode || it.material_code || '').trim() || '-'
    const name = (it.material_name || it.name || it.part_name || '').trim()
    const spec = (it.standard || it.spec || '').trim()
    const title = [name, spec].filter(Boolean).join(' ') || '-'
    const qtyText = it.qty != null && it.qty !== '' ? `${Math.round(Number(it.qty))} ${it.unit || 'PCS'}` : ''
    const depot = (it.depot_name || it.depotName || '').trim()
    return `
      <div class="lbl-card">
        <div class="lbl-top">
          <span class="lbl-pos">${escHtml(pos)}</span>
          <span class="lbl-date">${escHtml(it.date || today)}</span>
        </div>
        <div class="lbl-title">${escHtml(title)}</div>
        <div class="lbl-bot">
          <span class="lbl-code">${escHtml(code)}</span>
          <span class="lbl-qty">${escHtml(qtyText || depot)}</span>
        </div>
      </div>`
  }).join('')

  const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>物料货架标签 (40×30mm)</title>
    <style>
      @page { size: 40mm 30mm; margin: 1mm; }
      body { margin: 0; padding: 6px; font-family: "Microsoft YaHei", Arial, sans-serif; color: #000; }
      .toolbar { margin-bottom: 10px; display: flex; gap: 10px; align-items: center; font-size: 12px; }
      .lbl-wrap { display: flex; flex-wrap: wrap; gap: 6px; }
      .lbl-card {
        width: 38mm; height: 27.5mm; box-sizing: border-box;
        border: 1px solid #111; border-radius: 2px; padding: 1.8mm 2mm;
        display: flex; flex-direction: column; justify-content: space-between;
        page-break-after: always; overflow: hidden;
      }
      .lbl-top { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #000; padding-bottom: 1mm; }
      .lbl-pos { font-size: 11px; font-weight: 800; letter-spacing: 0.3px; }
      .lbl-date { font-size: 8px; color: #333; }
      .lbl-title { font-size: 9.5px; font-weight: 600; line-height: 1.25; max-height: 11.5mm; overflow: hidden; word-break: break-all; }
      .lbl-bot { display: flex; justify-content: space-between; align-items: center; font-size: 8.5px; border-top: 1px dashed #666; padding-top: 0.8mm; }
      .lbl-code { font-family: Consolas, monospace; font-weight: 700; }
      .lbl-qty { font-weight: 700; }
      @media print {
        body { padding: 0; }
        .toolbar { display: none; }
        .lbl-wrap { display: block; gap: 0; }
        .lbl-card { border: none; margin: 0; width: 38mm; height: 27.5mm; }
      }
    </style></head><body>
    <div class="toolbar">
      <button onclick="window.print()" style="padding: 5px 14px; cursor: pointer; font-weight: 600;">打印热敏标签 (40×30mm)</button>
      <span style="color:#666;">共 ${list.length} 张标签；使用热敏标签机请在打印设置中选择 40×30mm 纸张并关闭页眉页脚</span>
    </div>
    <div class="lbl-wrap">${cards}</div>
  </body></html>`

  const win = window.open('', '_blank')
  if (!win) return false
  win.document.open()
  win.document.write(html)
  win.document.close()
  return true
}

export function printLocationLabels (locations) {
  const list = Array.isArray(locations) ? locations.filter(Boolean) : []
  if (!list.length) return false
  const usageMap = { NORMAL: '常规储位', RECEIVING: '待检暂存', DEFECTIVE: '不良品位' }
  const cards = list.map(loc => {
    const code = (loc.location_code || '').trim() || '-'
    const depot = (loc.depot_name || '').trim() || '仓库'
    const zone = (loc.zone || '').trim()
    const usage = usageMap[loc.usage_type] || '常规储位'
    const sub = [zone, usage].filter(Boolean).join(' · ')
    return `
      <div class="loc-card">
        <div class="loc-top">${escHtml(depot)}</div>
        <div class="loc-code">${escHtml(code)}</div>
        <div class="loc-sub">${escHtml(sub)}</div>
      </div>`
  }).join('')

  const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>货架横梁标签 (40×30mm)</title>
    <style>
      @page { size: 40mm 30mm; margin: 1mm; }
      body { margin: 0; padding: 8px; font-family: "Microsoft YaHei", Arial, sans-serif; color: #000; }
      .toolbar { margin-bottom: 10px; display: flex; gap: 10px; align-items: center; font-size: 12px; }
      .wrap { display: flex; flex-wrap: wrap; gap: 6px; }
      .loc-card {
        width: 38mm; height: 27.5mm; box-sizing: border-box;
        border: 1.5px solid #000; border-radius: 2px; padding: 1.8mm 2mm;
        display: flex; flex-direction: column; justify-content: space-between; text-align: center;
        page-break-after: always; overflow: hidden;
      }
      .loc-top { font-size: 9px; font-weight: 600; border-bottom: 1px solid #000; padding-bottom: 0.8mm; }
      .loc-code { font-size: 14px; font-weight: 900; letter-spacing: 0.5px; font-family: Consolas, "Microsoft YaHei", monospace; word-break: break-all; }
      .loc-sub { font-size: 8.5px; color: #222; border-top: 1px dashed #666; padding-top: 0.8mm; }
      @media print {
        body { padding: 0; }
        .toolbar { display: none; }
        .wrap { display: block; gap: 0; }
        .loc-card { border: 1px solid #000; margin: 0; width: 38mm; height: 27.5mm; }
      }
    </style></head><body>
    <div class="toolbar">
      <button onclick="window.print()" style="padding: 5px 14px; cursor: pointer; font-weight: 600;">打印货架标签 (40×30mm)</button>
      <span style="color:#666;">共 ${list.length} 张货架贴纸，请贴于对应货架横梁显眼位置</span>
    </div>
    <div class="wrap">${cards}</div>
  </body></html>`

  const win = window.open('', '_blank')
  if (!win) return false
  win.document.open()
  win.document.write(html)
  win.document.close()
  return true
}
