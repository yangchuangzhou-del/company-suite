<template>
  <a-modal
    :title="modalTitle"
    :width="980"
    :visible="visible"
    :maskClosable="false"
    :confirmLoading="confirmLoading"
    @cancel="handleCancel"
    :bodyStyle="{ padding: '16px 20px' }"
  >
    <template slot="footer">
      <a-button @click="handleCancel">取消</a-button>
      <a-button :loading="confirmLoading" @click="handleSubmit('0')">保存草稿</a-button>
      <a-button type="primary" icon="check" :loading="confirmLoading" @click="handleSubmit('1')">保存并审核入库</a-button>
    </template>

    <a-spin :spinning="confirmLoading">
      <!-- 顶部核心入库信息（纯仓库域，无价格/供应商冗余） -->
      <a-row :gutter="14" style="margin-bottom: 14px;">
        <a-col :span="8">
          <div class="field-label">入库仓库 <span class="req">*</span></div>
          <a-select
            v-model="formState.depotId"
            placeholder="请选择入库仓库"
            showSearch
            optionFilterProp="children"
            @change="onDepotChange"
            style="width: 100%;"
          >
            <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">
              {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }}
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :span="7">
          <div class="field-label">入库原因 <span class="req">*</span></div>
          <a-select v-model="formState.reason" placeholder="请选择入库原因" style="width: 100%;">
            <a-select-option v-for="r in reasonOptions" :key="r" :value="r">{{ r }}</a-select-option>
          </a-select>
        </a-col>
        <a-col :span="9">
          <div class="field-label">备注说明（选填）</div>
          <a-input v-model="formState.remark" placeholder="如：盘点补录、样机入库、产线退料等" :maxLength="200" />
        </a-col>
      </a-row>

      <!-- 快速检索添加物料/商品 -->
      <div class="add-bar">
        <a-select
          v-model="searchSelectedId"
          showSearch
          :filterOption="false"
          :notFoundContent="searching ? '搜索中...' : '未找到匹配物料/商品'"
          placeholder="输入物料/商品名称、规格、条码或货架位搜索并添加..."
          style="flex: 1;"
          @search="onSearchMaterials"
          @focus="() => { if (!searchOptions.length) onSearchMaterials('') }"
          @select="onSelectAddMaterial"
        >
          <a-select-option v-for="m in searchOptions" :key="m.me_id || m.bar_code || m.id" :value="m.bar_code">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
              <span style="overflow:hidden; text-overflow:ellipsis;">
                <a-tag color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ m.id }}</a-tag>
                <strong>{{ m.name }}</strong>
                <a-tag v-if="m.sku" color="purple" style="margin-left:6px; font-size:11px;">{{ m.sku }}</a-tag>
                <span v-if="m.standard && m.standard !== m.name" style="color:#64748b; margin-left:6px;">{{ m.standard }}</span>
                <span style="color:#94a3b8; margin-left:6px; font-size:12px;">[{{ m.bar_code }}]</span>
              </span>
              <span style="flex-shrink:0; font-size:12px;">
                <a-tag v-if="m.position" color="blue" style="margin-right:4px;">{{ m.position }}</a-tag>
                <span style="color:#475569;">本仓库存: <b>{{ Math.round(Number(m.depot_stock || 0)) }}</b> {{ m.unit }}</span>
              </span>
            </div>
          </a-select-option>
        </a-select>
        <span class="add-tip">共 <b>{{ items.length }}</b> 项，合计入库 <b>{{ totalQty }}</b> 件</span>
      </div>

      <!-- 入库明细表 -->
      <a-table
        :columns="columns"
        :dataSource="items"
        rowKey="rowKey"
        size="small"
        bordered
        :pagination="false"
        :scroll="{ y: 340 }"
        :locale="{ emptyText: '请在上方搜索并添加需要入库的物料或商品' }"
      >
        <span slot="nameSlot" slot-scope="t, r">
          <div style="font-weight:500; color:#1e293b;">
            <a-tag v-if="r.materialId" color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ r.materialId }}</a-tag>
            <span>{{ r.name }}</span>
            <a-tag v-if="r.sku" color="purple" style="margin-left:4px; font-size:11px;">{{ r.sku }}</a-tag>
          </div>
          <div style="font-size:12px; color:#64748b;">
            <span v-if="r.standard && r.standard !== r.name">{{ r.standard }} · </span>{{ r.barCode }}
          </div>
        </span>
        <span slot="stockSlot" slot-scope="t">
          <span style="color:#475569;">{{ Math.round(Number(t || 0)) }}</span>
        </span>
        <span slot="qtySlot" slot-scope="t, r">
          <a-input-number v-model="r.operNumber" :min="1" :precision="0" size="small" style="width: 88px;" />
        </span>
        <span slot="shelfSlot" slot-scope="t, r">
          <a-select
            v-model="r.shelfPosition"
            size="small"
            showSearch
            allowClear
            optionFilterProp="children"
            :dropdownMatchSelectWidth="false"
            :dropdownStyle="{ minWidth: '240px' }"
            placeholder="选择上架货架位"
            style="width: 210px;"
          >
            <div slot="dropdownRender" slot-scope="menu">
              <v-nodes :vnodes="menu" />
              <a-divider style="margin: 4px 0;" />
              <div style="padding: 4px 8px; cursor: pointer; color: #1890ff;" @mousedown="e => e.preventDefault()" @click="goLocationManage">
                <a-icon type="appstore" /> 去货架管理维护
              </div>
            </div>
            <a-select-option v-for="loc in depotLocations" :key="loc.id" :value="loc.location_code">
              {{ loc.location_code }}{{ loc.zone ? (' (' + loc.zone + ')') : '' }}
            </a-select-option>
          </a-select>
        </span>
        <span slot="remarkSlot" slot-scope="t, r">
          <a-input v-model="r.remark" size="small" placeholder="选填" />
        </span>
        <span slot="actSlot" slot-scope="t, r, idx" style="white-space: nowrap;">
          <a-tooltip title="数量多需放多个货架时，点此拆分一行分别选货架">
            <a style="color:#1890ff;" @click="splitRowForShelf(idx)">拆行</a>
          </a-tooltip>
          <a-divider type="vertical" />
          <a style="color:#ff4d4f;" @click="items.splice(idx, 1)">移除</a>
        </span>
      </a-table>
    </a-spin>
  </a-modal>
</template>

<script>
  import moment from 'moment'
  import { getAction, httpAction } from '@/api/manage'
  import { bomHttp } from '@/utils/bomHttp'

  export default {
    name: 'OtherInModal',
    components: {
      VNodes: {
        functional: true,
        render: (h, ctx) => ctx.props.vnodes
      }
    },
    data () {
      return {
        title: '新增入库单',
        action: 'add',
        visible: false,
        confirmLoading: false,
        prefixNo: 'QTRK',
        model: {},
        depotList: [],
        depotLocations: [],
        reasonOptions: ['期初库存录入', '成品完工入库', '生产退料入库', '盘盈入库', '样品/研发入库', '其它入库'],
        formState: {
          number: '',
          depotId: undefined,
          reason: '期初库存录入',
          remark: ''
        },
        items: [],
        searchSelectedId: undefined,
        searchOptions: [],
        searching: false,
        searchTimer: null,
        columns: [
          { title: '物料 / 商品', key: 'name', width: 240, scopedSlots: { customRender: 'nameSlot' } },
          { title: '单位', dataIndex: 'unit', width: 60, align: 'center' },
          { title: '本仓库存', dataIndex: 'stock', width: 82, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
          { title: '入库数量', key: 'operNumber', width: 105, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
          { title: '上架货架位', key: 'shelfPosition', width: 228, align: 'center', scopedSlots: { customRender: 'shelfSlot' } },
          { title: '行备注', key: 'remark', width: 118, scopedSlots: { customRender: 'remarkSlot' } },
          { title: '操作', key: 'act', width: 96, align: 'center', scopedSlots: { customRender: 'actSlot' } }
        ]
      }
    },
    computed: {
      modalTitle () {
        if (this.action === 'edit' && this.formState.number) return `编辑入库单 — ${this.formState.number}`
        if (this.action === 'copyAdd') return '复制新增入库单'
        return '新增手工入库单'
      },
      totalQty () {
        return (this.items || []).reduce((s, it) => s + Math.max(0, Math.round(Number(it.operNumber || 0))), 0)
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
              depotId: this.defaultDepotIdFromList(),
              reason: '期初库存录入',
              remark: ''
            }
          } else {
            const rawRemark = String(this.model.remark || '')
            const m = rawRemark.match(/^\[([^\]]+)\]\s*(.*)$/)
            const parsedReason = (m && this.reasonOptions.includes(m[1])) ? m[1] : '其它入库'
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
              depotId: this.model.depotId ? Number(this.model.depotId) : this.defaultDepotIdFromList(),
              reason: parsedReason,
              remark: parsedRemark
            }
            const detRes = await getAction('/depotItem/getDetailList', {
              headerId: record.id,
              mpList: '',
              linkType: 'basic'
            })
            const rows = (detRes && detRes.code === 200 && detRes.data && detRes.data.rows) || []
            if (rows.length > 0 && rows[0].depotId) {
              this.formState.depotId = Number(rows[0].depotId)
            }
            this.items = rows.filter(r => r && r.barCode).map((r, idx) => ({
              rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
              materialId: r.materialId,
              barCode: r.barCode,
              name: r.name || r.barCode,
              standard: r.standard || '',
              unit: r.unit || 'PCS',
              stock: Number(r.stock || 0),
              operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
              unitPrice: Number(r.unitPrice || 0),
              shelfPosition: r.position || undefined,
              remark: r.remark || ''
            }))
          }
          await this.loadDepotLocations(this.formState.depotId)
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
      defaultDepotIdFromList () {
        if (!this.depotList.length) return undefined
        const def = this.depotList.find(d => d.is_default) || this.depotList.find(d => d.depot_type === 'FINISHED') || this.depotList[0]
        return def ? def.id : undefined
      },
      async loadDepotLocations (depotId) {
        if (!depotId) {
          this.depotLocations = []
          return
        }
        try {
          const r = await bomHttp.get('/api/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
          this.depotLocations = (r && r.data && r.data.items) || []
        } catch (e) {
          this.depotLocations = []
        }
      },
      async onDepotChange (depotId) {
        await this.loadDepotLocations(depotId)
        const validCodes = new Set(this.depotLocations.map(l => l.location_code))
        ;(this.items || []).forEach(it => {
          if (it.shelfPosition && !validCodes.has(it.shelfPosition)) {
            this.$set(it, 'shelfPosition', undefined)
          }
        })
        this.onSearchMaterials('')
      },
      onSearchMaterials (q) {
        if (this.searchTimer) clearTimeout(this.searchTimer)
        this.searchTimer = setTimeout(async () => {
          this.searching = true
          try {
            const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
              params: { depot_id: this.formState.depotId || undefined, q: q || '', material_type: 'ALL', limit: 80, expand_sku: true }
            })
            this.searchOptions = (r && r.data && r.data.items) || []
          } catch (e) {
            this.searchOptions = []
          } finally {
            this.searching = false
          }
        }, 150)
      },
      onSelectAddMaterial (barCode) {
        const m = this.searchOptions.find(x => x.bar_code === barCode)
        this.$nextTick(() => { this.searchSelectedId = undefined })
        if (!m) return
        const validCodes = new Set(this.depotLocations.map(l => l.location_code))
        const firstPos = (m.position || '').split(',').map(s => s.trim()).find(s => validCodes.has(s))
        this.items.push({
          rowKey: `${m.id}_${m.bar_code}_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          materialId: m.id,
          materialExtendId: m.me_id || 0,
          barCode: m.bar_code,
          sku: m.sku || '',
          name: m.name,
          standard: m.standard || '',
          unit: m.unit || 'PCS',
          stock: Number(m.depot_stock || 0),
          operNumber: 1,
          unitPrice: Number(m.purchase_price || 0),
          shelfPosition: firstPos || undefined,
          remark: ''
        })
      },
      splitRowForShelf (idx) {
        const src = this.items[idx]
        if (!src) return
        const origQty = Math.max(1, Math.round(Number(src.operNumber || 1)))
        let halfA = origQty
        let halfB = 1
        if (origQty >= 2) {
          halfA = Math.ceil(origQty / 2)
          halfB = origQty - halfA
          this.$set(src, 'operNumber', halfA)
        }
        const clone = {
          ...src,
          rowKey: `${src.materialId}_${src.barCode}_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          operNumber: halfB,
          shelfPosition: undefined
        }
        this.items.splice(idx + 1, 0, clone)
        this.$message.info('已拆出一行，请为新行选择另一货架位并核对数量')
      },
      goLocationManage () {
        this.visible = false
        this.$router.push({ path: '/warehouse/locations' })
      },
      async handleSubmit (status) {
        if (!this.formState.depotId) {
          this.$message.warning('请选择入库仓库！')
          return
        }
        if (!this.formState.reason) {
          this.$message.warning('请选择入库原因！')
          return
        }
        if (!this.items.length) {
          this.$message.warning('请至少添加一条入库物料或商品！')
          return
        }
        for (const it of this.items) {
          const q = Math.round(Number(it.operNumber || 0))
          if (!q || q <= 0) {
            this.$message.warning(`请填写「${it.name}」大于 0 的入库数量！`)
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
            depotId: String(this.formState.depotId),
            barCode: it.barCode,
            sku: it.sku || '',
            name: it.name,
            standard: it.standard || '',
            unit: it.unit || 'PCS',
            operNumber: qty,
            unitPrice: up,
            allPrice: allPrice,
            remark: it.shelfPosition ? `[货架:${it.shelfPosition}]${it.remark ? ' ' + it.remark : ''}` : (it.remark || '')
          }
        })
        const isEdit = this.action === 'edit' && Boolean(this.model.id)
        const billMain = {
          type: '入库',
          subType: '其它',
          defaultNumber: this.formState.number,
          number: this.formState.number,
          operTime: moment().format('YYYY-MM-DD HH:mm:ss'),
          totalPrice: Number((-totalPrice).toFixed(4)),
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
            const allocations = this.items
              .filter(it => it.materialId && (it.shelfPosition || '').trim())
              .map(it => ({
                material_id: it.materialId,
                material_extend_id: it.materialExtendId || 0,
                bar_code: it.barCode,
                location_code: it.shelfPosition.trim(),
                qty: Math.round(Number(it.operNumber || 0))
              }))
            if (allocations.length) {
              await bomHttp.post('/api/erp-v2/materials/shelf-putaway', {
                depot_id: this.formState.depotId,
                allocations
              }).catch(() => {})
            }
            this.$message.success(status === '1' ? '入库单已审核并同步库存与多货架位分布' : '入库单草稿保存成功')
            this.visible = false
            this.$emit('ok')
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '保存失败')
          }
        } catch (e) {
          this.$message.error('提交入库单异常')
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
