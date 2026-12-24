<template>
  <a-modal
    title="采购订单 — 预览 / 导出 PDF / 打印"
    :visible="visible"
    :width="1060"
    :maskClosable="false"
    @cancel="close"
    style="top: 16px;"
  >
    <template slot="footer">
      <a-button @click="close">关闭</a-button>
      <a-button icon="printer" @click="handlePrintCurrent" :disabled="filteredItems.length === 0">
        打印当前
      </a-button>
      <a-button
        v-if="supplierOptions.length > 1"
        icon="printer"
        @click="handlePrintAll"
      >
        批量打印全部 ({{ supplierOptions.length }}张)
      </a-button>
      <a-button
        type="primary"
        ghost
        icon="file-pdf"
        :loading="exportingPdf"
        :disabled="filteredItems.length === 0"
        @click="handleExportPdf(false)"
      >
        导出当前 PDF
      </a-button>
      <a-button
        v-if="supplierOptions.length > 1"
        type="primary"
        icon="file-zip"
        :loading="exportingPdf"
        @click="handleExportPdf(true)"
      >
        批量导出全部 PDF ({{ supplierOptions.length }}份)
      </a-button>
    </template>

    <!-- 顶部筛选与抬头配置栏（不参与打印） -->
    <div class="po-config-bar">
      <a-row :gutter="12">
        <a-col :span="5">
          <div class="cfg-label">按供应商分组筛选</div>
          <a-select
            v-model="selectedSupplier"
            placeholder="请选择分组"
            style="width: 100%;"
            showSearch
            optionFilterProp="children"
            @change="onSupplierChange"
          >
            <a-select-option v-for="sup in supplierOptions" :key="sup" :value="sup">
              {{ sup }} ({{ supplierCountMap[sup] || 0 }}项)
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :span="5">
          <div class="cfg-label">供货单位（可修改）</div>
          <a-auto-complete
            v-model="header.supplierDisplay"
            :dataSource="erpSupplierNames"
            placeholder="输入或选择供货单位"
            style="width: 100%;"
            :filterOption="filterSupplierOption"
          />
        </a-col>
        <a-col :span="5">
          <div class="cfg-label">采购单号</div>
          <a-input v-model="header.billNo" size="default" placeholder="自动生成或手填" />
        </a-col>
        <a-col :span="4">
          <div class="cfg-label">收货仓库</div>
          <a-input v-model="header.depotName" size="default" placeholder="选填，如原材料仓" />
        </a-col>
        <a-col :span="5">
          <div class="cfg-label">外箱唛头</div>
          <a-input v-model="header.shippingMark" size="default" placeholder="选填，如 1209076-CA" />
        </a-col>
      </a-row>
      <a-row :gutter="12" style="margin-top: 8px;">
        <a-col :span="6">
          <div class="cfg-label">公司名称（自动记忆）</div>
          <a-input v-model="company.name" @change="saveCompanyProfile" />
        </a-col>
        <a-col :span="4">
          <div class="cfg-label">公司联系人</div>
          <a-input v-model="company.contact" @change="saveCompanyProfile" />
        </a-col>
        <a-col :span="4">
          <div class="cfg-label">公司手机</div>
          <a-input v-model="company.phone" @change="saveCompanyProfile" />
        </a-col>
        <a-col :span="6">
          <div class="cfg-label">公司地址</div>
          <a-input v-model="company.address" @change="saveCompanyProfile" />
        </a-col>
        <a-col :span="4">
          <div class="cfg-label">电子公章（可选）</div>
          <div style="display: flex; align-items: center; gap: 6px;">
            <a-button size="small" icon="upload" @click="$refs.stampInput.click()">上传公章</a-button>
            <a-button v-if="company.stampDataUrl" size="small" type="link" style="padding: 0; color: #ff4d4f;" @click="clearStamp">清除</a-button>
            <input ref="stampInput" type="file" accept="image/*" style="display: none;" @change="onStampSelected" />
          </div>
        </a-col>
      </a-row>
    </div>

    <!-- A4 采购订单实时预览区 -->
    <a-spin :spinning="loading">
      <div class="po-preview-scroll">
        <div class="po-sheet" ref="printSheet">
          <div class="po-title">采购订单</div>

          <table class="po-meta-table">
            <tr>
              <td style="width: 34%;">
                <span class="meta-k">录单时间：</span>
                <span class="meta-v">{{ header.orderDate }}</span>
              </td>
              <td style="width: 34%;">
                <span class="meta-k">采购单号：</span>
                <span class="meta-v">{{ header.billNo }}</span>
              </td>
              <td style="width: 32%;">
                <span class="meta-k">供货单位：</span>
                <span class="meta-v">{{ header.supplierDisplay || selectedSupplier || '-' }}</span>
              </td>
            </tr>
            <tr>
              <td>
                <span class="meta-k">收货仓库：</span>
                <span class="meta-v">{{ header.depotName }}</span>
              </td>
              <td>
                <span class="meta-k">制单人：</span>
                <span class="meta-v">{{ header.maker }}</span>
              </td>
              <td>
                <span class="meta-k">预计本单应付：</span>
                <span class="meta-v">{{ totalAmountText }}</span>
              </td>
            </tr>
            <tr>
              <td>
                <span class="meta-k">公司联系人：</span>
                <span class="meta-v">{{ company.contact }}</span>
              </td>
              <td>
                <span class="meta-k">公司手机：</span>
                <span class="meta-v">{{ company.phone }}</span>
              </td>
              <td>
                <span class="meta-k">外箱唛头：</span>
                <span class="meta-v">{{ header.shippingMark }}</span>
              </td>
            </tr>
            <tr>
              <td colspan="3">
                <span class="meta-k">公司地址：</span>
                <span class="meta-v">{{ company.address }}</span>
              </td>
            </tr>
          </table>

          <table class="po-items-table">
            <thead>
              <tr>
                <th style="width: 76px;">图片</th>
                <th style="width: 120px;">商品名称</th>
                <th style="width: 85px;">品牌</th>
                <th style="width: 135px;">规格</th>
                <th style="width: 90px;">型号</th>
                <th style="width: 58px;">数量</th>
                <th style="width: 48px;">单位</th>
                <th style="width: 76px;">单价</th>
                <th style="width: 82px;">金额</th>
                <th>明细备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, idx) in filteredItems" :key="idx">
                <td class="img-cell">
                  <img v-if="row.imgUrl" :src="row.imgUrl" class="item-thumb" />
                </td>
                <td>{{ row.name }}</td>
                <td>{{ row.brand }}</td>
                <td>{{ row.standard }}</td>
                <td>{{ row.model }}</td>
                <td>{{ row.qty }}</td>
                <td>{{ row.unit }}</td>
                <td>{{ row.unitPriceStr }}</td>
                <td>{{ row.amountStr }}</td>
                <td>
                  <input v-model="row.remark" class="inline-remark-input" placeholder="可填明细备注" />
                </td>
              </tr>
              <tr v-if="filteredItems.length === 0">
                <td colspan="10" style="color: #8c8c8c; padding: 24px 0;">当前供应商下暂无采购明细</td>
              </tr>
              <tr class="total-row">
                <td><b>合计</b></td>
                <td></td>
                <td></td>
                <td></td>
                <td></td>
                <td><b>{{ totalQty }}</b></td>
                <td></td>
                <td></td>
                <td><b>{{ totalAmountText }}</b></td>
                <td></td>
              </tr>
            </tbody>
          </table>

          <div class="po-footer-sign">
            <div class="sign-block">
              <img v-if="company.stampDataUrl" :src="company.stampDataUrl" class="stamp-img" />
              <div class="sign-line">
                <span class="meta-k">公司名称：</span>
                <span class="meta-v">{{ company.name }}</span>
              </div>
              <div class="sign-line" style="margin-top: 22px;">
                <span class="meta-k">日期：</span>
                <span class="meta-v">{{ header.orderDate }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </a-spin>
  </a-modal>
</template>

<script>
  import Vue from 'vue'
  import { postAction, getFileAccessHttpUrl } from '@/api/manage'
  import { bomHttp } from '@/utils/bomHttp'

  const COMPANY_STORAGE_KEY = 'cs_erp_po_print_company_v1'

  function formatCnDate (date) {
    const d = date || new Date()
    const y = d.getFullYear()
    const m = d.getMonth() + 1
    const day = d.getDate()
    return `${y}年${m}月${day}日`
  }

  function formatBillNoDate (date) {
    const d = date || new Date()
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    const seq = String(d.getHours()).padStart(2, '0') + String(d.getMinutes()).padStart(2, '0')
    return `${y}${m}${day}${seq}`
  }

  function trimDecimal (val) {
    if (val === null || val === undefined || val === '') return '0'
    const num = Number(val)
    if (!Number.isFinite(num)) return '0'
    return String(Number(num.toFixed(6)))
  }

  export default {
    name: 'PurchaseOrderPrintModal',
    data () {
      return {
        visible: false,
        loading: false,
        exportingPdf: false,
        allItems: [],
        erpSupplierNames: [],
        selectedSupplier: undefined,
        header: {
          orderDate: formatCnDate(new Date()),
          billNo: '',
          supplierDisplay: '',
          depotName: '',
          maker: '',
          shippingMark: ''
        },
        company: {
          name: '广东明燊智能信息技术有限公司',
          contact: '',
          phone: '',
          address: '广东省深圳市龙岗区吉华街道水径社区吉华路333号上水径综合楼6E-2',
          stampDataUrl: ''
        }
      }
    },
    computed: {
      supplierCountMap () {
        const map = {}
        ;(this.allItems || []).forEach(it => {
          const s = it.supplierName || '未指定供应商'
          map[s] = (map[s] || 0) + 1
        })
        return map
      },
      supplierOptions () {
        return Object.keys(this.supplierCountMap)
      },
      filteredItems () {
        if (!this.selectedSupplier) return []
        return (this.allItems || []).filter(it => (it.supplierName || '未指定供应商') === this.selectedSupplier)
      },
      totalQty () {
        return this.filteredItems.reduce((sum, it) => sum + (Number(it.qty) || 0), 0)
      },
      totalAmount () {
        return this.filteredItems.reduce((sum, it) => sum + (Number(it.amount) || 0), 0)
      },
      totalAmountText () {
        const val = Number(this.totalAmount.toFixed(2))
        return `￥${val}`
      }
    },
    created () {
      this.loadCompanyProfile()
    },
    methods: {
      loadCompanyProfile () {
        try {
          const saved = Vue.ls.get(COMPANY_STORAGE_KEY)
          if (saved && typeof saved === 'object') {
            this.company = Object.assign({}, this.company, saved)
          }
        } catch (e) {}
      },
      saveCompanyProfile () {
        try {
          Vue.ls.set(COMPANY_STORAGE_KEY, this.company)
        } catch (e) {}
      },
      onStampSelected (e) {
        const file = e.target && e.target.files && e.target.files[0]
        if (!file) return
        if (file.size > 1024 * 1024) {
          this.$message.warning('公章图片请小于 1MB')
          return
        }
        const reader = new FileReader()
        reader.onload = () => {
          this.company.stampDataUrl = reader.result
          this.saveCompanyProfile()
        }
        reader.readAsDataURL(file)
        e.target.value = ''
      },
      clearStamp () {
        this.company.stampDataUrl = ''
        this.saveCompanyProfile()
      },
      open ({ items = [], defaultSupplier = '', billNo = '', depotName = '', maker = '' }) {
        this.loadCompanyProfile()
        this.loadErpSuppliers()
        const userInfo = Vue.ls.get('Login_Userinfo') || {}
        this.header = {
          orderDate: formatCnDate(new Date()),
          billNo: billNo || formatBillNoDate(new Date()),
          supplierDisplay: '',
          depotName: depotName || '',
          maker: maker || userInfo.username || userInfo.loginName || '',
          shippingMark: ''
        }
        this.allItems = (items || []).map(raw => {
          const qty = Math.max(0, Math.round(Number(raw.operNumber != null ? raw.operNumber : raw.qty) || 0))
          const unitPrice = Number(raw.unitPrice || 0)
          const amount = raw.allPrice != null && raw.allPrice !== '' ? Math.abs(Number(raw.allPrice)) : (qty * unitPrice)
          const specParts = [raw.standard, raw.model].filter(Boolean)
          let imgUrl = ''
          if (raw.imgName) {
            const firstImg = String(raw.imgName).split(',')[0]
            if (firstImg) {
              imgUrl = getFileAccessHttpUrl('systemConfig/static/' + firstImg)
            }
          }
          return {
            supplierName: (raw.supplierName || raw.defaultSupplierName || raw.organName || '').trim() || '未指定供应商',
            name: raw.name || raw.barCode || '',
            brand: raw.brand || '',
            standard: raw.standard || '',
            model: raw.model || '',
            specModel: specParts.join(' '),
            qty,
            unit: raw.unit || '',
            unitPrice,
            unitPriceStr: trimDecimal(unitPrice),
            amount,
            amountStr: trimDecimal(Number(amount.toFixed(2))),
            remark: raw.remark || '',
            imgUrl,
            billNumber: raw.billNumber || ''
          }
        })
        const opts = this.supplierOptions
        if (defaultSupplier && opts.includes(defaultSupplier)) {
          this.selectedSupplier = defaultSupplier
        } else {
          this.selectedSupplier = opts.length > 0 ? opts[0] : undefined
        }
        this.header.supplierDisplay = (this.selectedSupplier && this.selectedSupplier !== '未指定供应商') ? this.selectedSupplier : ''
        this.visible = true
      },
      loadErpSuppliers () {
        postAction('/supplier/findBySelect_sup', { limit: 500 }).then(res => {
          if (Array.isArray(res)) {
            this.erpSupplierNames = res.map(s => s.supplier).filter(Boolean)
          }
        }).catch(() => {})
      },
      filterSupplierOption (input, option) {
        return option.componentOptions.children[0].text.toLowerCase().indexOf((input || '').toLowerCase()) >= 0
      },
      onSupplierChange () {
        const list = this.filteredItems
        this.header.supplierDisplay = (this.selectedSupplier && this.selectedSupplier !== '未指定供应商') ? this.selectedSupplier : ''
        if (list.length === 1 && list[0].billNumber) {
          this.header.billNo = list[0].billNumber
        } else {
          this.header.billNo = formatBillNoDate(new Date())
        }
      },
      close () {
        this.visible = false
      },
      escapeHtml (str) {
        return String(str == null ? '' : str)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
      },
      buildSingleOrderPayload (supKey, idx = 0) {
        const items = (this.allItems || []).filter(it => (it.supplierName || '未指定供应商') === supKey)
        const isCurrent = supKey === this.selectedSupplier
        const displaySup = isCurrent
          ? (this.header.supplierDisplay || supKey)
          : (supKey === '未指定供应商' ? '未指定供应商' : supKey)
        let billNo = ''
        if (isCurrent && this.header.billNo) {
          billNo = this.header.billNo
        } else if (items.length === 1 && items[0].billNumber) {
          billNo = items[0].billNumber
        } else {
          billNo = formatBillNoDate(new Date()) + (idx > 0 ? '-' + String(idx + 1).padStart(2, '0') : '')
        }
        return {
          supplierName: displaySup,
          header: {
            ...this.header,
            billNo,
            supplierDisplay: displaySup
          },
          company: { ...this.company },
          items
        }
      },
      buildSheetBodyHtml (orderObj) {
        const items = orderObj.items || []
        const totalQty = items.reduce((sum, it) => sum + (Number(it.qty) || 0), 0)
        const totalAmount = items.reduce((sum, it) => sum + (Number(it.amount) || 0), 0)
        const totalAmountText = `￥${Number(totalAmount.toFixed(2))}`
        const rowsHtml = items.map(r => `
          <tr>
            <td class="img-cell">${r.imgUrl ? `<img src="${this.escapeHtml(r.imgUrl)}" class="item-thumb" />` : ''}</td>
            <td>${this.escapeHtml(r.name)}</td>
            <td>${this.escapeHtml(r.brand)}</td>
            <td>${this.escapeHtml(r.standard)}</td>
            <td>${this.escapeHtml(r.model)}</td>
            <td>${this.escapeHtml(r.qty)}</td>
            <td>${this.escapeHtml(r.unit)}</td>
            <td>${this.escapeHtml(r.unitPriceStr)}</td>
            <td>${this.escapeHtml(r.amountStr)}</td>
            <td>${this.escapeHtml(r.remark)}</td>
          </tr>
        `).join('')
        const stampHtml = orderObj.company && orderObj.company.stampDataUrl
          ? `<img src="${orderObj.company.stampDataUrl}" class="stamp-img" />`
          : ''
        return `
          <div class="po-sheet">
            <div class="po-title">采购订单</div>
            <table class="po-meta-table">
              <tr>
                <td style="width: 34%;"><span class="meta-k">录单时间：</span>${this.escapeHtml(orderObj.header.orderDate)}</td>
                <td style="width: 34%;"><span class="meta-k">采购单号：</span>${this.escapeHtml(orderObj.header.billNo)}</td>
                <td style="width: 32%;"><span class="meta-k">供货单位：</span>${this.escapeHtml(orderObj.supplierName || '')}</td>
              </tr>
              <tr>
                <td><span class="meta-k">收货仓库：</span>${this.escapeHtml(orderObj.header.depotName)}</td>
                <td><span class="meta-k">制单人：</span>${this.escapeHtml(orderObj.header.maker)}</td>
                <td><span class="meta-k">预计本单应付：</span>${this.escapeHtml(totalAmountText)}</td>
              </tr>
              <tr>
                <td><span class="meta-k">公司联系人：</span>${this.escapeHtml(orderObj.company.contact)}</td>
                <td><span class="meta-k">公司手机：</span>${this.escapeHtml(orderObj.company.phone)}</td>
                <td><span class="meta-k">外箱唛头：</span>${this.escapeHtml(orderObj.header.shippingMark)}</td>
              </tr>
              <tr>
                <td colspan="3"><span class="meta-k">公司地址：</span>${this.escapeHtml(orderObj.company.address)}</td>
              </tr>
            </table>
            <table class="po-items-table">
              <thead>
                <tr>
                  <th style="width: 72px;">图片</th>
                  <th style="width: 112px;">商品名称</th>
                  <th style="width: 78px;">品牌</th>
                  <th style="width: 120px;">规格</th>
                  <th style="width: 82px;">型号</th>
                  <th style="width: 50px;">数量</th>
                  <th style="width: 44px;">单位</th>
                  <th style="width: 68px;">单价</th>
                  <th style="width: 76px;">金额</th>
                  <th>明细备注</th>
                </tr>
              </thead>
              <tbody>
                ${rowsHtml}
                <tr class="total-row">
                  <td>合计</td>
                  <td></td>
                  <td></td>
                  <td></td>
                  <td></td>
                  <td>${this.escapeHtml(totalQty)}</td>
                  <td></td>
                  <td></td>
                  <td>${this.escapeHtml(totalAmountText)}</td>
                  <td></td>
                </tr>
              </tbody>
            </table>
            <div class="po-footer-sign">
              <div class="sign-block">
                ${stampHtml}
                <div class="sign-line"><span class="meta-k">公司名称：</span><b>${this.escapeHtml(orderObj.company.name)}</b></div>
                <div class="sign-line" style="margin-top: 20px;"><span class="meta-k">日期：</span>${this.escapeHtml(orderObj.header.orderDate)}</div>
              </div>
            </div>
          </div>
        `
      },
      openPrintWindow (orderList, docTitle) {
        const sheetsHtml = orderList.map(o => this.buildSheetBodyHtml(o)).join('\n')
        const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>${this.escapeHtml(docTitle)}</title>
<style>
  @page { size: A4 portrait; margin: 14mm 14mm; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 0; font-family: "SimSun", "Songti SC", "Microsoft YaHei", serif; color: #000; background: #fff; font-size: 13px; }
  .po-sheet { width: 100%; page-break-after: always; }
  .po-sheet:last-child { page-break-after: auto; }
  .po-title { text-align: center; font-size: 24px; font-weight: 700; letter-spacing: 3px; margin: 6px 0 18px; }
  .po-meta-table { width: 100%; border-collapse: collapse; margin-bottom: 12px; }
  .po-meta-table td { padding: 5px 4px; font-size: 13px; vertical-align: top; }
  .meta-k { font-weight: 700; }
  .po-items-table { width: 100%; border-collapse: collapse; table-layout: fixed; }
  .po-items-table th, .po-items-table td { border: 1px solid #000; padding: 6px 5px; text-align: center; vertical-align: middle; word-break: break-all; font-size: 13px; }
  .po-items-table th { font-weight: 700; }
  .img-cell { padding: 4px; height: 64px; }
  .item-thumb { max-width: 68px; max-height: 58px; object-fit: contain; display: block; margin: 0 auto; }
  .total-row td { font-weight: 700; height: 34px; }
  .po-footer-sign { margin-top: 56px; display: flex; justify-content: flex-end; padding-right: 12px; }
  .sign-block { position: relative; min-width: 280px; }
  .sign-line { font-size: 14px; line-height: 1.8; }
  .stamp-img { position: absolute; left: 95px; top: -32px; width: 120px; height: 120px; object-fit: contain; opacity: 0.88; pointer-events: none; }
</style>
</head>
<body>${sheetsHtml}</body>
</html>`
        const win = window.open('', '_blank', 'width=960,height=800')
        if (!win) {
          this.$message.warning('浏览器拦截了打印弹窗，请允许本站点弹出窗口后重试')
          return
        }
        win.document.open()
        win.document.write(html)
        win.document.close()
        win.focus()
        setTimeout(() => { win.print() }, 180)
      },
      handlePrintCurrent () {
        if (!this.filteredItems.length) {
          this.$message.warning('当前供应商下没有可打印的明细')
          return
        }
        const order = this.buildSingleOrderPayload(this.selectedSupplier, 0)
        this.openPrintWindow([order], `采购订单_${order.supplierName}_${order.header.billNo}`)
      },
      handlePrintAll () {
        const sups = this.supplierOptions
        if (!sups.length) {
          this.$message.warning('没有可打印的供应商分组')
          return
        }
        const orders = sups.map((s, idx) => this.buildSingleOrderPayload(s, idx)).filter(o => o.items.length > 0)
        this.openPrintWindow(orders, `采购订单批量打印_共${orders.length}家`)
      },
      handleExportPdf (exportAll) {
        const orders = exportAll
          ? this.supplierOptions.map((s, idx) => this.buildSingleOrderPayload(s, idx)).filter(o => o.items.length > 0)
          : (this.filteredItems.length ? [this.buildSingleOrderPayload(this.selectedSupplier, 0)] : [])
        if (!orders.length) {
          this.$message.warning('没有可导出的采购订单明细')
          return
        }
        this.exportingPdf = true
        bomHttp.post('/api/erp-bom/purchase-order/export-pdf', { orders }, { responseType: 'blob' })
          .then(res => {
            const blob = res.data
            const headerName = res.headers && (res.headers['x-export-filename'] || '')
            let filename = headerName ? decodeURIComponent(headerName) : ''
            if (!filename) {
              filename = orders.length > 1
                ? `采购订单汇总_共${orders.length}家.zip`
                : `采购订单_${orders[0].supplierName}_${orders[0].header.billNo}.pdf`
            }
            const url = window.URL.createObjectURL(blob)
            const a = document.createElement('a')
            a.href = url
            a.download = filename
            document.body.appendChild(a)
            a.click()
            document.body.removeChild(a)
            window.URL.revokeObjectURL(url)
            this.$message.success(orders.length > 1 ? `已打包导出 ${orders.length} 份 PDF：${filename}` : `已导出 PDF：${filename}`)
          })
          .catch(() => {
            this.$message.error('导出 PDF 失败，请稍后重试')
          })
          .finally(() => {
            this.exportingPdf = false
          })
      }
    }
  }
</script>

<style scoped>
  .po-config-bar {
    background: #fafafa;
    border: 1px solid #f0f0f0;
    border-radius: 4px;
    padding: 10px 12px;
    margin-bottom: 14px;
  }
  .cfg-label {
    font-size: 12px;
    color: #595959;
    margin-bottom: 4px;
  }
  .po-preview-scroll {
    max-height: 62vh;
    overflow-y: auto;
    background: #f0f2f5;
    padding: 16px;
    border-radius: 4px;
  }
  .po-sheet {
    background: #fff;
    padding: 28px 32px 44px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
    font-family: "SimSun", "Songti SC", "Microsoft YaHei", serif;
    color: #000;
  }
  .po-title {
    text-align: center;
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 3px;
    margin-bottom: 18px;
  }
  .po-meta-table {
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 12px;
  }
  .po-meta-table td {
    padding: 5px 4px;
    font-size: 13px;
  }
  .meta-k {
    font-weight: 700;
  }
  .po-items-table {
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
  }
  .po-items-table th,
  .po-items-table td {
    border: 1px solid #000;
    padding: 6px 5px;
    text-align: center;
    vertical-align: middle;
    font-size: 13px;
    word-break: break-all;
  }
  .img-cell {
    height: 64px;
    padding: 4px;
  }
  .item-thumb {
    max-width: 68px;
    max-height: 56px;
    object-fit: contain;
    display: block;
    margin: 0 auto;
  }
  .inline-remark-input {
    width: 100%;
    border: none;
    outline: none;
    text-align: center;
    background: transparent;
    font-size: 13px;
  }
  .inline-remark-input:focus {
    background: #fffbe6;
  }
  .total-row td {
    height: 34px;
  }
  .po-footer-sign {
    margin-top: 48px;
    display: flex;
    justify-content: flex-end;
    padding-right: 12px;
  }
  .sign-block {
    position: relative;
    min-width: 280px;
  }
  .sign-line {
    font-size: 14px;
  }
  .stamp-img {
    position: absolute;
    left: 95px;
    top: -32px;
    width: 120px;
    height: 120px;
    object-fit: contain;
    opacity: 0.88;
    pointer-events: none;
  }
</style>
