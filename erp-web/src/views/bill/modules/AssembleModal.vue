<template>
  <a-modal
    :title="modalTitle"
    :width="1040"
    :visible="visible"
    :maskClosable="false"
    :confirmLoading="confirmLoading"
    @cancel="handleCancel"
    :bodyStyle="{ padding: '16px 20px' }"
  >
    <template slot="footer">
      <a-button @click="handleCancel">取消</a-button>
      <a-button :loading="confirmLoading" @click="handleSubmit('0')">保存草稿</a-button>
      <a-button type="primary" icon="check" :loading="confirmLoading" @click="handleSubmit('1')">保存并审核组装</a-button>
    </template>

    <a-spin :spinning="confirmLoading">
      <!-- 组装模式选择 -->
      <div class="mode-bar">
        <span style="font-weight: 500; color: #334155;">组装方式：</span>
        <a-radio-group v-model="assembleMode" buttonStyle="solid" size="small">
          <a-radio-button value="BOM">按 BOM 自动展开（推荐）</a-radio-button>
          <a-radio-button value="MANUAL">自由组合 / 套装打包</a-radio-button>
        </a-radio-group>
        <template v-if="assembleMode === 'BOM'">
          <a-select
            v-model="selectedBomId"
            placeholder="请选择 BOM 清单"
            showSearch
            optionFilterProp="children"
            style="width: 280px; margin-left: 12px;"
            size="small"
            @change="onBomOrQtyChange"
          >
            <a-select-option v-for="b in bomList" :key="b.id" :value="b.id">
              {{ b.bom_name }}{{ b.item_count ? (' (' + b.item_count + '项料)') : '' }}
            </a-select-option>
          </a-select>
          <a-button size="small" type="link" icon="reload" @click="onBomOrQtyChange" :disabled="!selectedBomId">重新展开</a-button>
        </template>
      </div>

      <!-- 区块 1：产出目标成品 / 半成品（入库） -->
      <div class="section-box">
        <div class="section-title">
          <a-tag color="green" style="margin-right: 6px;">产出入库</a-tag>
          目标成品 / 半成品（组装完成后增加该商品库存）
        </div>
        <a-row :gutter="12">
          <a-col :span="9">
            <div class="field-label">目标商品 <span class="req">*</span></div>
            <a-select
              v-model="target.materialId"
              showSearch
              :filterOption="false"
              placeholder="搜索选择组装产出的成品/半成品"
              style="width: 100%;"
              @search="onSearchTarget"
              @focus="() => { if (!targetOptions.length) onSearchTarget('') }"
              @select="onSelectTarget"
            >
              <a-select-option v-for="m in targetOptions" :key="m.id" :value="m.id">
                {{ m.name }} <span v-if="m.standard && m.standard !== m.name" style="color:#64748b;">({{ m.standard }})</span> [{{ m.bar_code }}]
              </a-select-option>
            </a-select>
          </a-col>
          <a-col :span="4">
            <div class="field-label">产出套数 <span class="req">*</span></div>
            <a-input-number
              v-model="target.qty"
              :min="1"
              :precision="0"
              style="width: 100%;"
              @change="onTargetQtyChange"
            />
          </a-col>
          <a-col :span="5">
            <div class="field-label">成品入库仓 <span class="req">*</span></div>
            <a-select
              v-model="target.depotId"
              placeholder="选择入库仓"
              style="width: 100%;"
              @change="onTargetDepotChange"
            >
              <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">
                {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }}
              </a-select-option>
            </a-select>
          </a-col>
          <a-col :span="6">
            <div class="field-label">上架货架位（选填）</div>
            <a-select
              v-model="target.shelfPosition"
              showSearch
              allowClear
              optionFilterProp="children"
              :dropdownMatchSelectWidth="false"
              :dropdownStyle="{ minWidth: '240px' }"
              placeholder="选择成品上架货架"
              style="width: 100%;"
            >
              <a-select-option v-for="loc in targetDepotLocations" :key="loc.id" :value="loc.location_code">
                {{ loc.location_code }}{{ loc.zone ? (' (' + loc.zone + ')') : '' }}
              </a-select-option>
            </a-select>
          </a-col>
        </a-row>
      </div>

      <!-- 区块 2：消耗子件物料清单（出库扣料） -->
      <div class="section-box" style="margin-bottom: 12px;">
        <div class="section-title" style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px;">
          <div>
            <a-tag color="orange" style="margin-right: 6px;">消耗扣料</a-tag>
            子件物料清单（审核后自动扣减以下子件库存，共 <b>{{ components.length }}</b> 项）
          </div>
          <div style="display:flex; align-items:center; gap:8px;">
            <span style="font-size:12px; color:#475569;">扣料仓库 <span class="req">*</span>：</span>
            <a-select
              v-model="rawDepotId"
              size="small"
              style="width: 170px;"
              @change="onRawDepotChange"
            >
              <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">
                {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }}
              </a-select-option>
            </a-select>
            <a-select
              v-model="compSearchId"
              size="small"
              showSearch
              :filterOption="false"
              placeholder="+ 搜索添加子件物料"
              style="width: 240px;"
              @search="onSearchComp"
              @focus="() => { if (!compOptions.length) onSearchComp('') }"
              @select="onSelectAddComp"
            >
              <a-select-option v-for="m in compOptions" :key="m.id" :value="m.id">
                {{ m.name }} [库存:{{ Math.round(Number(m.depot_stock || 0)) }}]
              </a-select-option>
            </a-select>
          </div>
        </div>

        <a-table
          :columns="compColumns"
          :dataSource="components"
          rowKey="rowKey"
          size="small"
          bordered
          :pagination="false"
          :scroll="{ y: 240 }"
          :locale="{ emptyText: assembleMode === 'BOM' ? '请在上方选择 BOM 清单自动展开子件，或手动搜索添加' : '请在右上角搜索添加需要消耗的子件物料' }"
        >
          <span slot="nameSlot" slot-scope="t, r">
            <div style="font-weight:500; color:#1e293b;">{{ r.name }}</div>
            <div style="font-size:12px; color:#64748b;">
              <span v-if="r.standard && r.standard !== r.name">{{ r.standard }} · </span>{{ r.barCode }}
            </div>
          </span>
          <span slot="shelfSlot" slot-scope="t">
            <a-tag v-if="t" color="blue" style="font-family: Consolas, monospace; margin: 0;">{{ t }}</a-tag>
            <span v-else style="color:#94a3b8;">-</span>
          </span>
          <span slot="stockSlot" slot-scope="t, r">
            <span :style="{ color: Number(t || 0) < Number(r.operNumber || 0) ? '#ef4444' : '#16a34a', fontWeight: 600 }">
              {{ Math.round(Number(t || 0)) }}
            </span>
          </span>
          <span slot="qtySlot" slot-scope="t, r">
            <a-input-number v-model="r.operNumber" :min="1" :precision="0" size="small" style="width: 88px;" />
          </span>
          <span slot="statusSlot" slot-scope="t, r">
            <a-tag v-if="Number(r.stock || 0) >= Number(r.operNumber || 0)" color="green">充足</a-tag>
            <a-tag v-else color="red">缺 {{ Math.ceil(Number(r.operNumber || 0) - Number(r.stock || 0)) }}</a-tag>
          </span>
          <span slot="actSlot" slot-scope="t, r, idx">
            <a style="color:#ff4d4f;" @click="components.splice(idx, 1)">移除</a>
          </span>
        </a-table>
      </div>

      <a-alert
        v-if="shortageCount > 0"
        type="warning"
        show-icon
        style="margin-bottom: 10px;"
        :message="`当前有 ${shortageCount} 项子件在所选扣料仓中库存不足，可先保存草稿，补料齐套后再审核执行组装。`"
      />

      <div>
        <div class="field-label">组装备注（选填）</div>
        <a-input v-model="remark" placeholder="如：内部小批组装、套装合包批次号等" :maxLength="200" />
      </div>
    </a-spin>
  </a-modal>
</template>

<script>
  import moment from 'moment'
  import { getAction, httpAction } from '@/api/manage'
  import { bomHttp } from '@/utils/bomHttp'

  export default {
    name: 'AssembleModal',
    data () {
      return {
        title: '新增组装加工单',
        action: 'add',
        visible: false,
        confirmLoading: false,
        prefixNo: 'ZZD',
        model: {},
        number: '',
        assembleMode: 'BOM',
        bomList: [],
        selectedBomId: undefined,
        depotList: [],
        targetDepotLocations: [],
        target: {
          materialId: undefined,
          barCode: '',
          name: '',
          standard: '',
          unit: 'PCS',
          unitPrice: 0,
          qty: 1,
          depotId: undefined,
          shelfPosition: undefined
        },
        targetOptions: [],
        targetTimer: null,
        rawDepotId: undefined,
        components: [],
        compSearchId: undefined,
        compOptions: [],
        compTimer: null,
        remark: '',
        compColumns: [
          { title: '子件物料', key: 'name', width: 260, scopedSlots: { customRender: 'nameSlot' } },
          { title: '所在货架', dataIndex: 'position', width: 130, align: 'center', scopedSlots: { customRender: 'shelfSlot' } },
          { title: '单位', dataIndex: 'unit', width: 58, align: 'center' },
          { title: '单套用量', dataIndex: 'unitQty', width: 78, align: 'right', customRender: t => (t ? t : '-') },
          { title: '本仓可用', dataIndex: 'stock', width: 88, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
          { title: '应扣数量', key: 'operNumber', width: 104, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
          { title: '齐套状态', key: 'status', width: 92, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
          { title: '操作', key: 'act', width: 56, align: 'center', scopedSlots: { customRender: 'actSlot' } }
        ]
      }
    },
    computed: {
      modalTitle () {
        if (this.action === 'edit' && this.number) return `编辑组装加工单 — ${this.number}`
        if (this.action === 'copyAdd') return '复制新增组装加工单'
        return '新增组装加工单'
      },
      shortageCount () {
        return (this.components || []).filter(c => Number(c.stock || 0) < Number(c.operNumber || 0)).length
      }
    },
    methods: {
      add () {
        this.action = 'add'
        this.edit({})
      },
      async edit (record) {
        this.model = Object.assign({}, record || {})
        this.components = []
        this.selectedBomId = undefined
        this.remark = ''
        this.visible = true
        this.confirmLoading = true
        try {
          await Promise.all([this.loadDepots(), this.loadBoms()])
          const finDepot = this.depotList.find(d => d.depot_type === 'FINISHED') || this.depotList[0]
          const rawDepot = this.depotList.find(d => d.depot_type === 'RAW') || this.depotList[0]
          this.rawDepotId = rawDepot ? rawDepot.id : undefined

          if (this.action === 'add' || !this.model.id) {
            const numRes = await getAction('/sequence/buildNumber')
            const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
            this.number = this.prefixNo + seq
            this.assembleMode = this.bomList.length > 0 ? 'BOM' : 'MANUAL'
            this.target = {
              materialId: undefined,
              barCode: '',
              name: '',
              standard: '',
              unit: 'PCS',
              unitPrice: 0,
              qty: 1,
              depotId: finDepot ? finDepot.id : undefined,
              shelfPosition: undefined
            }
          } else {
            this.assembleMode = 'MANUAL'
            this.remark = this.model.remark || ''
            if (this.action === 'copyAdd') {
              const numRes = await getAction('/sequence/buildNumber')
              const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
              this.number = this.prefixNo + seq
              this.model.id = ''
            } else {
              this.number = this.model.number || ''
            }
            const detRes = await getAction('/depotItem/getDetailList', { headerId: record.id, mpList: '', linkType: 'basic' })
            const rows = ((detRes && detRes.code === 200 && detRes.data && detRes.data.rows) || []).filter(r => r && r.barCode)
            const headRow = rows.find(r => r.mType === '组合件') || rows[0]
            const childRows = rows.filter(r => r !== headRow)
            if (headRow) {
              this.target = {
                materialId: headRow.materialId,
                barCode: headRow.barCode,
                name: headRow.name || headRow.barCode,
                standard: headRow.standard || '',
                unit: headRow.unit || 'PCS',
                unitPrice: Number(headRow.unitPrice || 0),
                qty: Math.max(1, Math.round(Number(headRow.operNumber || 1))),
                depotId: headRow.depotId ? Number(headRow.depotId) : (finDepot ? finDepot.id : undefined),
                shelfPosition: headRow.position || undefined
              }
              this.targetOptions = [{
                id: headRow.materialId,
                bar_code: headRow.barCode,
                name: headRow.name,
                standard: headRow.standard || '',
                unit: headRow.unit || 'PCS',
                position: headRow.position || '',
                purchase_price: Number(headRow.unitPrice || 0)
              }]
            }
            if (childRows.length > 0 && childRows[0].depotId) {
              this.rawDepotId = Number(childRows[0].depotId)
            }
            this.components = childRows.map((r, idx) => ({
              rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
              materialId: r.materialId,
              barCode: r.barCode,
              name: r.name || r.barCode,
              standard: r.standard || '',
              unit: r.unit || 'PCS',
              position: r.position || '',
              unitQty: 0,
              stock: Number(r.stock || 0),
              operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
              unitPrice: Number(r.unitPrice || 0)
            }))
          }
          await this.loadTargetDepotLocations(this.target.depotId)
          this.onSearchTarget('')
          this.onSearchComp('')
        } finally {
          this.confirmLoading = false
        }
      },
      async loadDepots () {
        const res = await bomHttp.get('/api/erp-bom/depots')
        const list = (res && res.data && res.data.items) || []
        this.depotList = list.filter(d => String(d.depot_type || 'GENERAL').toUpperCase() !== 'PLATFORM')
      },
      async loadBoms () {
        try {
          const res = await bomHttp.get('/api/erp-bom')
          const data = res && res.data
          this.bomList = Array.isArray(data) ? data : ((data && data.items) || [])
        } catch (e) {
          this.bomList = []
        }
      },
      async loadTargetDepotLocations (depotId) {
        if (!depotId) {
          this.targetDepotLocations = []
          return
        }
        try {
          const r = await bomHttp.get('/api/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
          this.targetDepotLocations = (r && r.data && r.data.items) || []
        } catch (e) {
          this.targetDepotLocations = []
        }
      },
      async onTargetDepotChange (depotId) {
        await this.loadTargetDepotLocations(depotId)
        const valid = new Set(this.targetDepotLocations.map(l => l.location_code))
        if (this.target.shelfPosition && !valid.has(this.target.shelfPosition)) {
          this.target.shelfPosition = undefined
        }
      },
      async onBomOrQtyChange () {
        if (this.assembleMode !== 'BOM' || !this.selectedBomId) return
        this.confirmLoading = true
        try {
          const res = await bomHttp.get('/api/erp-v2/warehouse/bom-assemble-preview', {
            params: { bom_id: this.selectedBomId, qty: this.target.qty || 1, raw_depot_id: this.rawDepotId || undefined }
          })
          const d = (res && res.data) || {}
          if (d.target_product) {
            const tp = d.target_product
            this.target.materialId = tp.id
            this.target.barCode = tp.bar_code
            this.target.name = tp.name
            this.target.standard = tp.standard || ''
            this.target.unit = tp.unit || 'PCS'
            this.target.unitPrice = Number(d.bom_unit_cost || tp.purchase_price || 0)
            const valid = new Set(this.targetDepotLocations.map(l => l.location_code))
            if (tp.position && valid.has(tp.position)) {
              this.target.shelfPosition = tp.position
            }
            if (!this.targetOptions.some(x => x.id === tp.id)) {
              this.targetOptions = [tp, ...this.targetOptions]
            }
          }
          this.components = (d.components || []).map((c, idx) => ({
            rowKey: `${c.material_id}_${idx}_${Date.now()}`,
            materialId: c.material_id,
            barCode: c.bar_code,
            name: c.name,
            standard: c.standard || '',
            unit: c.unit || 'PCS',
            position: c.position || '',
            unitQty: Number(c.unit_qty || 0),
            stock: Number(c.depot_stock || 0),
            operNumber: Math.max(1, Math.round(Number(c.required_qty || 1))),
            unitPrice: Number(c.unit_price || 0)
          }))
          if (!this.remark && d.bom_name) {
            this.remark = `按 BOM「${d.bom_name}」组装 ${this.target.qty || 1} 套`
          }
        } catch (e) {
          this.$message.error((e && e.response && e.response.data && e.response.data.detail) || '展开 BOM 失败')
        } finally {
          this.confirmLoading = false
        }
      },
      onTargetQtyChange () {
        if (this.assembleMode === 'BOM' && this.selectedBomId) {
          this.onBomOrQtyChange()
        }
      },
      async onRawDepotChange () {
        if (this.assembleMode === 'BOM' && this.selectedBomId) {
          await this.onBomOrQtyChange()
          return
        }
        this.onSearchComp('')
        if (!this.rawDepotId || !this.components.length) return
        try {
          const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
            params: { depot_id: this.rawDepotId, q: '', material_type: 'ALL', limit: 120 }
          })
          const byCode = {}
          ;((r && r.data && r.data.items) || []).forEach(m => { byCode[m.bar_code] = m })
          this.components.forEach(c => {
            const m = byCode[c.barCode]
            if (m) {
              this.$set(c, 'stock', Number(m.depot_stock || 0))
              this.$set(c, 'position', m.position || '')
            }
          })
        } catch (e) {}
      },
      onSearchTarget (q) {
        if (this.targetTimer) clearTimeout(this.targetTimer)
        this.targetTimer = setTimeout(async () => {
          try {
            const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
              params: { depot_id: this.target.depotId || undefined, q: q || '', material_type: 'PRODUCT', limit: 60 }
            })
            this.targetOptions = (r && r.data && r.data.items) || []
          } catch (e) {}
        }, 150)
      },
      onSelectTarget (id) {
        const m = this.targetOptions.find(x => x.id === id)
        if (!m) return
        this.target.materialId = m.id
        this.target.barCode = m.bar_code
        this.target.name = m.name
        this.target.standard = m.standard || ''
        this.target.unit = m.unit || 'PCS'
        this.target.unitPrice = Number(m.purchase_price || 0)
        const valid = new Set(this.targetDepotLocations.map(l => l.location_code))
        if (m.position && valid.has(m.position)) {
          this.target.shelfPosition = m.position
        }
      },
      onSearchComp (q) {
        if (this.compTimer) clearTimeout(this.compTimer)
        this.compTimer = setTimeout(async () => {
          try {
            const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
              params: { depot_id: this.rawDepotId || undefined, q: q || '', material_type: 'ALL', limit: 60 }
            })
            this.compOptions = (r && r.data && r.data.items) || []
          } catch (e) {}
        }, 150)
      },
      onSelectAddComp (id) {
        const m = this.compOptions.find(x => x.id === id)
        this.$nextTick(() => { this.compSearchId = undefined })
        if (!m) return
        if (this.target.barCode && m.bar_code === this.target.barCode) {
          this.$message.warning('子件不能与目标产出成品相同！')
          return
        }
        const ex = this.components.find(c => c.barCode === m.bar_code)
        if (ex) {
          ex.operNumber = Math.round(Number(ex.operNumber || 0)) + 1
          return
        }
        this.components.push({
          rowKey: `${m.id}_${Date.now()}`,
          materialId: m.id,
          barCode: m.bar_code,
          name: m.name,
          standard: m.standard || '',
          unit: m.unit || 'PCS',
          position: m.position || '',
          unitQty: 0,
          stock: Number(m.depot_stock || 0),
          operNumber: 1,
          unitPrice: Number(m.purchase_price || 0)
        })
      },
      async handleSubmit (status) {
        if (!this.target.barCode || !this.target.materialId) {
          this.$message.warning('请选择组装产出的目标商品！')
          return
        }
        if (!this.target.depotId) {
          this.$message.warning('请选择成品入库仓！')
          return
        }
        if (!this.rawDepotId) {
          this.$message.warning('请选择扣料仓库！')
          return
        }
        if (!this.components.length) {
          this.$message.warning('请至少添加一条消耗子件物料！')
          return
        }
        const tQty = Math.round(Number(this.target.qty || 0))
        if (!tQty || tQty <= 0) {
          this.$message.warning('产出套数必须为大于 0 的整数！')
          return
        }
        for (const c of this.components) {
          const q = Math.round(Number(c.operNumber || 0))
          if (!q || q <= 0) {
            this.$message.warning(`请填写子件「${c.name}」大于 0 的应扣数量！`)
            return
          }
          if (status === '1' && q > Number(c.stock || 0)) {
            this.$message.error(`子件「${c.name}」可用库存不足（可用 ${Math.round(Number(c.stock || 0))}，需扣 ${q}），禁止审核扣料！`)
            return
          }
        }

        // 严格构造 Java 组装单标准行结构：首行为 组合件（入库增库存），其余为 普通子件（出库扣库存）
        let compTotal = 0
        const childRows = this.components.map(c => {
          const qty = Math.round(Number(c.operNumber))
          const up = Number(c.unitPrice || 0)
          const ap = Number((qty * up).toFixed(4))
          compTotal += ap
          return {
            mType: '普通子件',
            depotId: String(this.rawDepotId),
            barCode: c.barCode,
            name: c.name,
            standard: c.standard || '',
            unit: c.unit || 'PCS',
            operNumber: qty,
            unitPrice: up,
            allPrice: ap,
            remark: ''
          }
        })
        const targetUnitPrice = tQty > 0 && compTotal > 0 ? Number((compTotal / tQty).toFixed(4)) : Number(this.target.unitPrice || 0)
        const targetAllPrice = Number((tQty * targetUnitPrice).toFixed(4))
        const rows = [
          {
            mType: '组合件',
            depotId: String(this.target.depotId),
            barCode: this.target.barCode,
            name: this.target.name,
            standard: this.target.standard || '',
            unit: this.target.unit || 'PCS',
            operNumber: tQty,
            unitPrice: targetUnitPrice,
            allPrice: targetAllPrice,
            remark: ''
          },
          ...childRows
        ]

        const isEdit = this.action === 'edit' && Boolean(this.model.id)
        const billMain = {
          type: '其它',
          subType: '组装单',
          defaultNumber: this.number,
          number: this.number,
          operTime: moment().format('YYYY-MM-DD HH:mm:ss'),
          totalPrice: targetAllPrice,
          remark: (this.remark || '').trim(),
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
            if (this.target.materialId && (this.target.shelfPosition || '').trim()) {
              await bomHttp.put(`/api/erp-v2/materials/${this.target.materialId}/position`, {
                shelf_position: this.target.shelfPosition.trim(),
                depot_id: this.target.depotId
              }).catch(() => {})
            }
            this.$message.success(status === '1' ? '组装加工单已审核：子件已扣减、成品已入库' : '组装加工单草稿保存成功')
            this.visible = false
            this.$emit('ok')
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '保存失败')
          }
        } catch (e) {
          this.$message.error('提交组装加工单异常')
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
  .mode-bar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 12px;
    padding: 8px 12px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 4px;
  }
  .section-box {
    border: 1px solid #e2e8f0;
    border-radius: 4px;
    padding: 10px 12px;
    margin-bottom: 12px;
    background: #fff;
  }
  .section-title {
    font-size: 13px;
    font-weight: 600;
    color: #1e293b;
    margin-bottom: 8px;
  }
  .field-label {
    font-size: 12px;
    color: #475569;
    margin-bottom: 4px;
    font-weight: 500;
  }
  .req {
    color: #ff4d4f;
  }
</style>
