<template>
  <a-modal
    :title="modalTitle"
    :width="960"
    :visible="visible"
    :maskClosable="false"
    :confirmLoading="confirmLoading"
    @cancel="handleCancel"
    :bodyStyle="{ padding: '16px 20px' }"
  >
    <template slot="footer">
      <a-button @click="handleCancel">取消</a-button>
      <a-button :loading="confirmLoading" @click="handleSubmit('0')">保存草稿</a-button>
      <a-button type="primary" icon="check" :loading="confirmLoading" @click="handleSubmit('1')">保存并审核出库</a-button>
    </template>

    <a-spin :spinning="confirmLoading">
      <!-- 顶部核心出库信息（已移除整单出库仓库，支持商品逐行跨仓出库） -->
      <a-row :gutter="14" style="margin-bottom: 14px;">
        <a-col :span="9">
          <div class="field-label">出库原因 <span class="req">*</span></div>
          <a-select v-model="formState.reason" placeholder="请选择出库原因" style="width: 100%;">
            <a-select-option v-for="r in reasonOptions" :key="r" :value="r">{{ r }}</a-select-option>
          </a-select>
        </a-col>
        <a-col :span="15">
          <div class="field-label">备注说明（选填）</div>
          <a-input v-model="formState.remark" placeholder="如：研发领用、寄送客户样品、损耗报废等" :maxLength="200" />
        </a-col>
      </a-row>

      <!-- 快速检索添加出库物料/商品（优先显示有库存） -->
      <div class="add-bar">
        <a-select
          v-model="searchSelectedId"
          showSearch
          :filterOption="false"
          :notFoundContent="searching ? '搜索中...' : '未找到匹配物料/商品'"
          placeholder="输入物料/商品名称、规格、条码或货架位搜索并添加（有库存优先）..."
          style="flex: 1;"
          @search="onSearchMaterials"
          @focus="() => { if (!searchOptions.length) onSearchMaterials('') }"
          @select="onSelectAddMaterial"
        >
          <a-select-option v-for="m in searchOptions" :key="m.id" :value="m.id">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
              <span style="overflow:hidden; text-overflow:ellipsis;">
                <a-tag color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ m.id }}</a-tag>
                <strong>{{ m.name }}</strong>
                <span v-if="m.standard && m.standard !== m.name" style="color:#64748b; margin-left:6px;">{{ m.standard }}</span>
                <span style="color:#94a3b8; margin-left:6px; font-size:12px;">[{{ m.bar_code }}]</span>
              </span>
              <span style="flex-shrink:0; font-size:12px;">
                <a-tag v-if="m.position" color="blue" style="margin-right:4px;">{{ m.position }}</a-tag>
                <span :style="{ color: Number(m.total_stock || 0) > 0 ? '#16a34a' : '#ef4444', fontWeight: 600 }">
                  总可用: {{ Math.round(Number(m.total_stock || 0)) }} {{ m.unit }}
                </span>
              </span>
            </div>
          </a-select-option>
        </a-select>
        <span class="add-tip">共 <b>{{ items.length }}</b> 项，合计出库 <b>{{ totalQty }}</b> 件</span>
      </div>

      <!-- 出库明细表 -->
      <a-table
        :columns="columns"
        :dataSource="items"
        rowKey="rowKey"
        size="small"
        bordered
        :pagination="false"
        :scroll="{ y: 340 }"
        :locale="{ emptyText: '请在上方搜索并添加需要出库的物料或商品' }"
      >
        <span slot="nameSlot" slot-scope="t, r">
          <div style="font-weight:500; color:#1e293b;">
            <a-tag v-if="r.materialId" color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ r.materialId }}</a-tag>{{ r.name }}
          </div>
          <div style="font-size:12px; color:#64748b;">
            <span v-if="r.standard && r.standard !== r.name">{{ r.standard }} · </span>{{ r.barCode }}
          </div>
        </span>
        <span slot="depotSlot" slot-scope="t, r">
          <a-select
            v-model="r.depotId"
            size="small"
            placeholder="请选择仓库"
            showSearch
            optionFilterProp="children"
            :dropdownMatchSelectWidth="false"
            style="width: 100%;"
            @change="val => onItemDepotChange(r, val)"
          >
            <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">
              {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }} · 可用 {{ Math.round(getRowDepotStock(r, d.id)) }}
            </a-select-option>
          </a-select>
        </span>
        <span slot="shelfSlot" slot-scope="t">
          <a-tag v-if="t" color="blue" style="font-family: Consolas, monospace; margin: 0;">{{ t }}</a-tag>
          <span v-else style="color:#94a3b8;">未绑货架</span>
        </span>
        <span slot="stockSlot" slot-scope="t, r">
          <span :style="{ color: Number(t || 0) < Number(r.operNumber || 0) || Number(t || 0) <= 0 ? '#ef4444' : '#16a34a', fontWeight: 600 }">
            {{ Math.round(Number(t || 0)) }}
          </span>
        </span>
        <span slot="qtySlot" slot-scope="t, r">
          <a-input-number v-model="r.operNumber" :min="1" :precision="0" size="small" style="width: 90px;" />
          <div v-if="Number(r.operNumber || 0) > Number(r.stock || 0)" style="font-size:11px; color:#ef4444; margin-top:2px;">
            超出库存
          </div>
        </span>
        <span slot="remarkSlot" slot-scope="t, r">
          <a-input v-model="r.remark" size="small" placeholder="选填" />
        </span>
        <span slot="actSlot" slot-scope="t, r, idx">
          <a style="color:#ff4d4f;" @click="items.splice(idx, 1)">移除</a>
        </span>
      </a-table>

      <a-alert
        v-if="hasShortage"
        type="error"
        show-icon
        style="margin-top: 10px;"
        message="存在出库数量大于本仓可用库存的物料，严禁负库存出库，请调整出库数量或切换仓库。"
      />
    </a-spin>
  </a-modal>
</template>

<script>
  import moment from 'moment'
  import { getAction, httpAction } from '@/api/manage'
  import { bomHttp } from '@/utils/bomHttp'

  export default {
    name: 'OtherOutModal',
    data () {
      return {
        title: '新增出库单',
        action: 'add',
        visible: false,
        confirmLoading: false,
        prefixNo: 'QTCK',
        model: {},
        depotList: [],
        stockMatrix: { by_material: {}, by_barcode: {} },
        reasonOptions: ['生产/研发领料', '样品寄出', '损耗/报废出库', '盘亏出库', '其它出库'],
        formState: {
          number: '',
          reason: '生产/研发领料',
          remark: ''
        },
        items: [],
        searchSelectedId: undefined,
        searchOptions: [],
        searching: false,
        searchTimer: null,
        columns: [
          { title: '物料 / 商品', key: 'name', width: 210, scopedSlots: { customRender: 'nameSlot' } },
          { title: '出库仓库', dataIndex: 'depotId', width: 175, scopedSlots: { customRender: 'depotSlot' } },
          { title: '所在货架', dataIndex: 'position', width: 112, align: 'center', scopedSlots: { customRender: 'shelfSlot' } },
          { title: '单位', dataIndex: 'unit', width: 52, align: 'center' },
          { title: '本仓可用', dataIndex: 'stock', width: 78, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
          { title: '出库数量', key: 'operNumber', width: 98, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
          { title: '行备注', key: 'remark', width: 120, scopedSlots: { customRender: 'remarkSlot' } },
          { title: '操作', key: 'act', width: 52, align: 'center', scopedSlots: { customRender: 'actSlot' } }
        ]
      }
    },
    computed: {
      modalTitle () {
        if (this.action === 'edit' && this.formState.number) return `编辑出库单 — ${this.formState.number}`
        if (this.action === 'copyAdd') return '复制新增出库单'
        return '新增手工出库单'
      },
      totalQty () {
        return (this.items || []).reduce((s, it) => s + Math.max(0, Math.round(Number(it.operNumber || 0))), 0)
      },
      hasShortage () {
        return (this.items || []).some(it => Number(it.operNumber || 0) > Number(it.stock || 0))
      }
    },
    methods: {
      add () {
        this.action = 'add'
        this.edit({})
      },
      async edit (record) {
        this.model = Object.assign({}, record || {})
        this.items = []
        this.searchSelectedId = undefined
        this.searchOptions = []
        this.visible = true
        this.confirmLoading = true
        try {
          await this.loadDepots()
          if (this.action === 'add' || !this.model.id) {
            const numRes = await getAction('/sequence/buildNumber')
            const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
            this.formState = {
              number: this.prefixNo + seq,
              reason: '生产/研发领料',
              remark: ''
            }
          } else {
            const rawRemark = String(this.model.remark || '')
            const m = rawRemark.match(/^\[([^\]]+)\]\s*(.*)$/)
            const parsedReason = (m && this.reasonOptions.includes(m[1])) ? m[1] : '其它出库'
            const parsedRemark = (m && this.reasonOptions.includes(m[1])) ? m[2] : rawRemark
            let number = this.model.number || ''
            if (this.action === 'copyAdd') {
              const numRes = await getAction('/sequence/buildNumber')
              const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
              number = this.prefixNo + seq
              this.model.id = ''
            }
            this.formState = {
              number,
              reason: parsedReason,
              remark: parsedRemark
            }
            const detRes = await getAction('/depotItem/getDetailList', {
              headerId: record.id,
              mpList: '',
              linkType: 'basic'
            })
            const rows = (detRes && detRes.code === 200 && detRes.data && detRes.data.rows) || []
            this.items = rows.filter(r => r && r.barCode).map((r, idx) => ({
              rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
              materialId: r.materialId,
              barCode: r.barCode,
              name: r.name || r.barCode,
              standard: r.standard || '',
              unit: r.unit || 'PCS',
              depotId: r.depotId ? Number(r.depotId) : undefined,
              position: r.position || '',
              stock: Number(r.stock || 0),
              operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
              unitPrice: Number(r.unitPrice || 0),
              remark: r.remark || ''
            }))
            await this.refreshStockMatrix()
          }
          this.onSearchMaterials('')
        } finally {
          this.confirmLoading = false
        }
      },
      async loadDepots () {
        const res = await bomHttp.get('/api/erp-bom/depots')
        const list = (res && res.data && res.data.items) || []
        this.depotList = list.filter(d => String(d.depot_type || 'GENERAL').toUpperCase() !== 'PLATFORM')
      },
      async refreshStockMatrix () {
        if (!this.items.length) return
        try {
          const mids = this.items.map(it => it.materialId).filter(Boolean).join(',')
          const bcs = this.items.map(it => it.barCode).filter(Boolean).join(',')
          const r = await bomHttp.get('/api/erp-v2/warehouse/stock-matrix', {
            params: { material_ids: mids, bar_codes: bcs }
          })
          const matrix = (r && r.data) || { depots: [], by_material: {}, by_barcode: {} }
          if (matrix.depots && matrix.depots.length) {
            this.depotList = matrix.depots
          }
          this.stockMatrix = matrix
          this.items.forEach(it => {
            const entry = (it.materialId && matrix.by_material && matrix.by_material[String(it.materialId)])
              || (it.barCode && matrix.by_barcode && matrix.by_barcode[it.barCode])
              || null
            const picked = it.depotId || (entry && entry.best_depot_id) || (this.depotList[0] ? this.depotList[0].id : undefined)
            const dInfo = (entry && entry.depots && picked && entry.depots[String(picked)]) || { stock: 0, position: '' }
            this.$set(it, 'depotId', picked)
            this.$set(it, 'stock', Number(dInfo.stock || 0))
            this.$set(it, 'position', dInfo.position || '')
          })
        } catch (e) {}
      },
      getRowDepotStock (row, depotId) {
        const m = this.stockMatrix || {}
        const entry = (row.materialId && m.by_material && m.by_material[String(row.materialId)])
          || (row.barCode && m.by_barcode && m.by_barcode[row.barCode])
        const info = entry && entry.depots && entry.depots[String(depotId)]
        return info ? Number(info.stock || 0) : 0
      },
      onItemDepotChange (row, depotId) {
        const m = this.stockMatrix || {}
        const entry = (row.materialId && m.by_material && m.by_material[String(row.materialId)])
          || (row.barCode && m.by_barcode && m.by_barcode[row.barCode])
        const info = (entry && entry.depots && depotId && entry.depots[String(depotId)]) || { stock: 0, position: '' }
        this.$set(row, 'depotId', depotId)
        this.$set(row, 'stock', Number(info.stock || 0))
        this.$set(row, 'position', info.position || '')
      },
      onSearchMaterials (q) {
        if (this.searchTimer) clearTimeout(this.searchTimer)
        this.searchTimer = setTimeout(async () => {
          this.searching = true
          try {
            const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
              params: { q: q || '', material_type: 'ALL', limit: 60 }
            })
            this.searchOptions = (r && r.data && r.data.items) || []
          } catch (e) {
            this.searchOptions = []
          } finally {
            this.searching = false
          }
        }, 150)
      },
      async onSelectAddMaterial (id) {
        const m = this.searchOptions.find(x => x.id === id)
        this.$nextTick(() => { this.searchSelectedId = undefined })
        if (!m) return
        const exists = this.items.find(it => it.barCode === m.bar_code)
        if (exists) {
          exists.operNumber = Math.round(Number(exists.operNumber || 0)) + 1
          this.$message.info(`「${m.name}」已在明细中，出库数量已 +1`)
          return
        }
        this.items.push({
          rowKey: `${m.id}_${Date.now()}`,
          materialId: m.id,
          barCode: m.bar_code,
          name: m.name,
          standard: m.standard || '',
          unit: m.unit || 'PCS',
          depotId: undefined,
          position: m.position || '',
          stock: Number(m.total_stock || 0),
          operNumber: 1,
          unitPrice: Number(m.purchase_price || 0),
          remark: ''
        })
        await this.refreshStockMatrix()
      },
      async handleSubmit (status) {
        if (!this.formState.reason) {
          this.$message.warning('请选择出库原因！')
          return
        }
        if (!this.items.length) {
          this.$message.warning('请至少添加一条出库物料或商品！')
          return
        }
        for (const it of this.items) {
          const q = Math.round(Number(it.operNumber || 0))
          if (!q || q <= 0) {
            this.$message.warning(`请填写「${it.name}」大于 0 的出库数量！`)
            return
          }
          if (!it.depotId) {
            this.$message.warning(`请为「${it.name}」选择出库仓库！`)
            return
          }
          if (q > Number(it.stock || 0)) {
            this.$message.error(`「${it.name}」出库数量(${q})大于所选仓库可用库存(${Math.round(Number(it.stock || 0))})，禁止负库存出库！`)
            return
          }
        }
        const mergedRemark = `[${this.formState.reason}]${this.formState.remark ? ' ' + this.formState.remark.trim() : ''}`
        let totalPrice = 0
        const rows = this.items.map(it => {
          const qty = Math.round(Number(it.operNumber))
          const up = Number(it.unitPrice || 0)
          const allPrice = Number((qty * up).toFixed(4))
          totalPrice += allPrice
          return {
            depotId: String(it.depotId),
            barCode: it.barCode,
            name: it.name,
            standard: it.standard || '',
            unit: it.unit || 'PCS',
            operNumber: qty,
            unitPrice: up,
            allPrice: allPrice,
            remark: it.remark || ''
          }
        })
        const isEdit = this.action === 'edit' && Boolean(this.model.id)
        const billMain = {
          type: '出库',
          subType: '其它',
          defaultNumber: this.formState.number,
          number: this.formState.number,
          operTime: moment().format('YYYY-MM-DD HH:mm:ss'),
          totalPrice: Number(totalPrice.toFixed(4)),
          remark: mergedRemark,
          fileName: '',
          status: status
        }
        if (isEdit) {
          billMain.id = this.model.id
        }

        this.confirmLoading = true
        try {
          const url = isEdit ? '/depotHead/updateDepotHeadAndDetail' : '/depotHead/addDepotHeadAndDetail'
          const method = isEdit ? 'put' : 'post'
          const res = await httpAction(url, { info: JSON.stringify(billMain), rows: JSON.stringify(rows) }, method)
          if (res && res.code === 200) {
            this.$message.success(status === '1' ? '出库单已审核并扣减仓库库存' : '出库单草稿保存成功')
            this.visible = false
            this.$emit('ok')
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '保存失败')
          }
        } catch (e) {
          this.$message.error('提交出库单异常')
        } finally {
          this.confirmLoading = false
        }
      },
      handleCancel () {
        this.visible = false
        this.$emit('close')
      }
    }
  }
</script>

<style scoped>
  .field-label {
    font-size: 12px;
    color: #475569;
    margin-bottom: 4px;
    font-weight: 500;
  }
  .req {
    color: #ff4d4f;
  }
  .add-bar {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 10px;
    padding: 8px 10px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 4px;
  }
  .add-tip {
    font-size: 12px;
    color: #64748b;
    white-space: nowrap;
  }
</style>
