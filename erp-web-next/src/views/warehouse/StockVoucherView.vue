<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ cfg.title }}</h2>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <div class="filter-right">
        <el-button @click="onRefreshAll">刷新</el-button>
        <el-button v-if="mode === 'OTHER_IN'" @click="openParcelModal()">+ 未知包裹上架</el-button>
        <el-button type="primary" @click="openEditor('add')">+ 新增{{ cfg.shortName }}</el-button>
      </div>
    </div>

    <div v-if="mode === 'OTHER_IN'" style="margin-bottom: 10px;">
      <el-radio-group v-model="inActiveTab" @change="onInTabChange">
        <el-radio-button value="pending">待上架入库 ({{ pendingInCount }})</el-radio-button>
        <el-radio-button value="vouchers">全部入库单</el-radio-button>
        <el-radio-button value="parcels">未知包裹暂存 ({{ unclaimedParcelCount }})</el-radio-button>
      </el-radio-group>
    </div>

    <template v-if="mode !== 'OTHER_IN' || inActiveTab !== 'parcels'">

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.number" :placeholder="cfg.billNoLabel" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-if="cfg.subTypeOptions" v-model="filters.subType" placeholder="全部类型" clearable style="width: 125px;" @change="onSearch">
          <el-option label="全部类型" value="" />
          <el-option v-for="opt in cfg.subTypeOptions" :key="opt" :label="opt" :value="opt" />
        </el-select>
        <el-input v-model="filters.materialParam" placeholder="商品信息" clearable style="width: 155px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.depotId" placeholder="仓库" clearable style="width: 130px;" @change="onSearch">
          <el-option v-for="d in depotList" :key="d.id" :label="d.name" :value="String(d.id)" />
        </el-select>
        <el-input v-if="cfg.hasLink" v-model="filters.linkNumber" :placeholder="cfg.linkPlaceholder || '关联单号'" clearable style="width: 195px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-if="!(mode === 'OTHER_IN' && inActiveTab === 'pending')" v-model="filters.status" :placeholder="mode === 'OTHER_IN' ? '上架状态' : '单据状态'" clearable style="width: 118px;" @change="onSearch">
          <el-option label="全部状态" value="" />
          <el-option :label="statusLabel('0')" value="0" />
          <el-option :label="statusLabel('1')" value="1" />
          <el-option :label="statusLabel('4')" value="4" />
        </el-select>
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-date-picker
          v-model="filters.dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="~"
          start-placeholder="创建开始"
          end-placeholder="创建结束"
          style="width: 225px;"
          @change="onSearch"
        />
        <el-input v-model="filters.remark" placeholder="备注" clearable style="width: 120px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无单据记录">
        <el-table-column prop="number" :label="cfg.billNoLabel" width="170">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column v-if="cfg.subTypeOptions" prop="subType" label="单据类型" width="96" align="center">
          <template #default="{ row }"><span class="mono-tag">{{ row.subType || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="仓库 / 货架" width="165">
          <template #default="{ row }">
            <template v-if="mode === 'OTHER_IN' && String(row.status) !== '1'">
              <span style="color: #a1a1aa; font-size: 12px;">待仓管上架</span>
            </template>
            <template v-else>
              <div>{{ row.depotName || '-' }}</div>
              <div v-if="depotScopedShelves(row).length" style="display: flex; flex-wrap: wrap; gap: 3px; margin-top: 3px;">
                <span v-for="sh in depotScopedShelves(row).slice(0, 2)" :key="sh" class="mono-tag">{{ sh }}</span>
                <el-tooltip v-if="depotScopedShelves(row).length > 2" :content="depotScopedShelves(row).join('、')" placement="top">
                  <span class="mono-tag" style="cursor: help;">+{{ depotScopedShelves(row).length - 2 }}</span>
                </el-tooltip>
              </div>
            </template>
          </template>
        </el-table-column>
        <el-table-column label="物料 / 商品信息" min-width="230">
          <template #default="{ row }">
            <el-tooltip v-if="parseMaterialSummary(row.materialsList).fullText" :content="parseMaterialSummary(row.materialsList).fullText" placement="top" :show-after="260">
              <div style="line-height: 1.4;">
                <div style="display: flex; align-items: center; gap: 6px;">
                  <span style="font-weight: 500; color: #18181b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
                    {{ parseMaterialSummary(row.materialsList).title }}
                  </span>
                  <span v-if="parseMaterialSummary(row.materialsList).extraCount > 0" class="mono-tag" style="flex-shrink: 0;">
                    等{{ parseMaterialSummary(row.materialsList).extraCount + 1 }}项
                  </span>
                </div>
                <div v-if="parseMaterialSummary(row.materialsList).spec" style="font-size: 12px; color: #71717a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
                  规格：{{ parseMaterialSummary(row.materialsList).spec }}
                </div>
              </div>
            </el-tooltip>
            <span v-else style="color: #a1a1aa;">-</span>
          </template>
        </el-table-column>
        <el-table-column label="数量" width="80" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.materialCount || 0)) }}</span></template>
        </el-table-column>
        <el-table-column v-if="cfg.hasLink" prop="linkNumber" label="关联单号" width="175">
          <template #default="{ row }"><span class="mono-code">{{ row.linkNumber || '-' }}</span></template>
        </el-table-column>
        <el-table-column :label="mode === 'OTHER_IN' ? '上架状态' : '状态'" width="108" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <el-tooltip v-else-if="String(row.status) === '4' && row.auditRemark" :content="`驳回原因：${row.auditRemark}`" placement="top">
              <span class="status-pill"><span class="status-dot danger" />{{ statusLabel('4') }}</span>
            </el-tooltip>
            <span v-else class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
              {{ statusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="userName" label="操作员" width="90" show-overflow-tooltip />
        <el-table-column prop="remark" label="备注" min-width="135" show-overflow-tooltip />
        <el-table-column prop="createTimeStr" label="创建时间" width="150" />
        <el-table-column label="操作" width="270" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <el-button v-if="mode === 'OTHER_OUT'" link @click="printVoucher(row)">打印</el-button>
            <template v-if="!isRowInvalid(row) && mode === 'OTHER_IN'">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openPutawayModal(row)">审核上架</el-button>
            </template>
            <template v-if="!isRowInvalid(row) && mode === 'OTHER_OUT'">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openPickModal(row)">审核出库</el-button>
            </template>
            <template v-if="!isRowInvalid(row) && canMutate(row)">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openEditor('edit', row)">编辑</el-button>
              <el-button v-if="mode !== 'OTHER_IN' && mode !== 'OTHER_OUT' && (String(row.status) === '0' || String(row.status) === '4')" link @click="openAudit(row)">审核</el-button>
              <el-button link @click="openEditor('copy', row)">复制</el-button>
              <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该单据置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: flex-end; margin-top: 14px;">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.size"
          :page-sizes="[10, 20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="onSearch"
        />
      </div>
    </div>
    </template>

    <!-- 未知包裹暂存上架台账（收到未知快递/包裹直接上架货架，后续认领） -->
    <template v-if="mode === 'OTHER_IN' && inActiveTab === 'parcels'">
      <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
        <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
          <el-input v-model="parcelFilters.q" placeholder="搜索包裹单号 / 快递单号 / 外观描述 / 货架位" clearable style="width: 260px;" @keyup.enter="loadParcels" @clear="loadParcels" />
          <el-select v-model="parcelFilters.status" placeholder="包裹状态" clearable style="width: 135px;" @change="loadParcels">
            <el-option label="全部状态" value="" />
            <el-option label="在架待认领" value="ON_SHELF" />
            <el-option label="已认领入库" value="CLAIMED" />
            <el-option label="已退回处理" value="RETURNED" />
          </el-select>
          <el-select v-model="parcelFilters.depot_id" placeholder="存放仓库" clearable style="width: 135px;" @change="loadParcels">
            <el-option v-for="d in depotList" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
          <ValiditySelect v-model="parcelFilters.is_valid" @change="loadParcels" />
          <el-button type="primary" @click="loadParcels">查询</el-button>
        </div>
      </div>

      <div class="surface-card">
        <el-table :data="parcelList" v-loading="parcelLoading" empty-text="暂无未知包裹暂存记录，可点击右上角「+ 未知包裹上架」直接登记上架">
          <el-table-column prop="parcel_no" label="包裹单号" width="150">
            <template #default="{ row }"><span class="mono-code">{{ row.parcel_no }}</span></template>
          </el-table-column>
          <el-table-column label="快递单号 / 公司" width="175" show-overflow-tooltip>
            <template #default="{ row }">
              <div class="mono-code">{{ row.tracking_no || '-' }}</div>
              <div v-if="row.express_company" style="font-size: 11px; color: #71717a;">{{ row.express_company }}</div>
            </template>
          </el-table-column>
          <el-table-column label="包裹外观 / 特征描述" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <span>{{ stripHtml(row.package_desc) || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="件数" width="70" align="right">
            <template #default="{ row }"><span class="mono-code">{{ Math.round(Number(row.package_qty || 1)) }}</span></template>
          </el-table-column>
          <el-table-column label="存放仓库 / 货架位" width="165">
            <template #default="{ row }">
              <div>{{ row.depot_name || '-' }}</div>
              <div style="margin-top: 2px;"><span class="mono-tag">{{ row.location_code || '-' }}</span></div>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="112" align="center">
            <template #default="{ row }">
              <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
              <span v-else class="status-pill">
                <span class="status-dot" :class="row.status === 'CLAIMED' ? 'ok' : row.status === 'RETURNED' ? 'danger' : 'warn'" />
                {{ parcelStatusLabel(row.status) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="claimed_material_name" label="关联单号 / 认领商品" min-width="185" show-overflow-tooltip>
            <template #default="{ row }">
              <div v-if="row.claimed_bill_no" style="margin-bottom: 2px;">
                <span class="mono-tag">{{ row.claimed_bill_no }}</span>
              </div>
              <div v-if="row.claimed_material_name" style="font-weight: 500;">{{ row.claimed_material_name }}</div>
              <div style="font-size: 12px; color: #71717a;">{{ row.remark || '-' }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="create_time" label="登记时间" width="150" />
          <el-table-column label="操作" width="200" align="center" fixed="right">
            <template #default="{ row }">
              <template v-if="!isRowInvalid(row)">
                <el-button link @click="openParcelModal(row)">移架/编辑</el-button>
                <el-button v-if="row.status === 'ON_SHELF'" link @click="markParcelClaimed(row)">标记认领</el-button>
                <el-popconfirm title="确认将该包裹记录置为失效吗？" @confirm="invalidateParcel(row.id)">
                  <template #reference><el-button link type="danger">失效</el-button></template>
                </el-popconfirm>
              </template>
              <span v-else style="color: #a1a1aa; font-size: 12px;">已失效</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </template>

    <!-- 入库上架 / 货架调整弹窗（方案 A · 极简卡片流） -->
    <el-dialog
      v-model="putawayVisible"
      :title="`入库上架 · ${putawayRow?.number || ''}`"
      width="680px"
      append-to-body
    >
      <div v-loading="putawayLoading" class="pa-shell">
        <!-- 顶部单行元信息 -->
        <div class="pa-meta-bar">
          <div class="pa-meta-left">
            <span v-if="putawayRow?.linkNumber">
              来源单号：<span class="mono-code" style="color: #18181b;">{{ putawayRow.linkNumber }}</span>
            </span>
            <span v-if="putawayRow?.subType === '采购'" class="pa-track-wrap">
              快递：
              <template v-if="editingTrackNo">
                <el-input
                  v-model="putawayTrackingNo"
                  size="small"
                  placeholder="输入实收运单号"
                  style="width: 165px;"
                  @keyup.enter="editingTrackNo = false"
                />
                <el-button link size="small" @click="editingTrackNo = false">完成</el-button>
              </template>
              <template v-else>
                <span class="mono-code" style="color: #18181b;">{{ putawayTrackingNo || '未登记' }}</span>
                <button type="button" class="pa-inline-link" @click="editingTrackNo = true">修改</button>
              </template>
            </span>
          </div>
          <span class="mono-tag">共 {{ putawayItems.length }} 项</span>
        </div>

        <!-- 一物一卡列表 -->
        <div class="pa-card-list">
          <div v-for="item in putawayItems" :key="item.id" class="pa-card">
            <div class="pa-card-top">
              <div style="min-width: 0;">
                <div class="pa-item-title">
                  <span>{{ item.name }}</span>
                  <span class="mono-code" style="font-size: 12px; color: #71717a;">{{ item.barCode }}</span>
                  <span v-if="item.standard && item.standard !== item.name" style="font-size: 12px; color: #71717a;">{{ item.standard }}</span>
                </div>
                <div class="pa-item-target">
                  已选上架位置：
                  <strong v-if="item.depotId && item.shelfPosition" class="mono-code" style="color: #18181b;">
                    {{ item.depotName || depotNameById(item.depotId) }} · {{ item.shelfPosition }}
                  </strong>
                  <strong v-else-if="item.depotId" style="color: #18181b;">
                    {{ item.depotName || depotNameById(item.depotId) }}（不指定货架）
                  </strong>
                  <span v-else style="color: #b45309;">待选择</span>
                </div>
              </div>
              <div class="pa-qty-box">
                <span style="font-size: 12px; color: #71717a;">实收</span>
                <el-input-number
                  v-model="item.operNumber"
                  :min="1"
                  :precision="0"
                  :controls="false"
                  size="small"
                  style="width: 82px;"
                />
              </div>
            </div>

            <!-- 已有货架胶囊 + 选新货架 -->
            <div class="pa-chip-row">
              <button
                v-for="sh in (item.shelves || [])"
                :key="`${sh.depot_id}_${sh.location_code}`"
                type="button"
                class="shelf-pick-chip"
                :class="{ active: Number(item.depotId) === Number(sh.depot_id) && item.shelfPosition === sh.location_code }"
                @click="pickCardExistingShelf(item, sh)"
              >
                <span>{{ sh.depot_name ? `${sh.depot_name} · ` : '' }}{{ sh.location_code }}</span>
                <span class="chip-meta">存{{ Math.round(sh.qty || 0) }}</span>
              </button>
              <span v-if="!(item.shelves || []).length" style="font-size: 12px; color: #a1a1aa; margin-right: 4px;">暂无在架记录</span>
              <button type="button" class="pa-new-btn" @click="toggleCardNewPicker(item)">
                {{ item.showNewPicker ? '收起' : '+ 选新货架' }}
              </button>
            </div>

            <!-- 按需展开的新货架选择器 -->
            <div v-if="item.showNewPicker" class="pa-new-picker">
              <el-select
                v-model="item.newDepotId"
                size="small"
                filterable
                placeholder="选择仓库"
                style="width: 145px;"
                @change="(v) => onCardNewDepotChange(item, v)"
              >
                <el-option v-for="d in depotList" :key="d.id" :label="d.name" :value="d.id" />
              </el-select>
              <el-select
                v-model="item.newShelfCode"
                size="small"
                filterable
                clearable
                placeholder="选择货架位（可留空）"
                style="flex: 1; min-width: 210px;"
              >
                <el-option
                  v-for="loc in (depotLocationsCache[String(item.newDepotId)] || [])"
                  :key="loc.id"
                  :label="formatShelfOpt(loc)"
                  :value="loc.location_code"
                />
              </el-select>
              <el-button size="small" type="primary" @click="confirmCardNewShelf(item)">确定</el-button>
            </div>
          </div>
        </div>

        <!-- 异常驳回面板（默认折叠，点击左下角才展开） -->
        <div v-if="showRejectPanel" class="pa-reject-box">
          <div style="font-size: 12px; font-weight: 600; color: #be123c; margin-bottom: 6px;">填写驳回 / 拒收原因</div>
          <el-input
            v-model="putawayAuditRemark"
            size="small"
            placeholder="如：来料破损、数量严重不符..."
          />
          <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px;">
            <el-button size="small" @click="showRejectPanel = false">取消</el-button>
            <el-button size="small" type="danger" :loading="putawaySaving" @click="submitPutawayReject">确认驳回</el-button>
          </div>
        </div>
      </div>

      <template #footer>
        <div style="display: flex; align-items: center; justify-content: space-between; width: 100%;">
          <div>
            <button
              v-if="!showRejectPanel"
              type="button"
              class="pa-reject-trigger"
              @click="showRejectPanel = true"
            >异常驳回...</button>
          </div>
          <div style="display: flex; gap: 8px;">
            <el-button @click="putawayVisible = false">取消</el-button>
            <el-button type="primary" :loading="putawaySaving" @click="submitPutaway">确认上架</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 出库拣货选架与批量扣减库存弹窗（方案 A · 极简卡片流） -->
    <el-dialog
      v-model="pickVisible"
      :title="`出库拣货 · ${pickRow?.number || ''}`"
      width="720px"
      append-to-body
    >
      <div v-loading="pickLoading" class="pa-shell">
        <div class="pa-meta-bar">
          <div class="pa-meta-left">
            <span v-if="pickRow?.subType">类型：<strong style="color: #18181b;">{{ pickRow.subType }}</strong></span>
            <span v-if="pickRow?.linkNumber">
              来源单号：<span class="mono-code" style="color: #18181b;">{{ pickRow.linkNumber }}</span>
            </span>
          </div>
          <div style="display: flex; align-items: center; gap: 8px;">
            <el-button size="small" @click="autoPickAllShelves" :disabled="!pickItems.length">一键批量选架</el-button>
            <span class="mono-tag">共 {{ pickItems.length }} 项</span>
          </div>
        </div>

        <div class="pa-card-list">
          <div v-for="item in pickItems" :key="item.id" class="pa-card">
            <div class="pa-card-top">
              <div style="min-width: 0;">
                <div class="pa-item-title">
                  <span>{{ item.name }}</span>
                  <span class="mono-code" style="font-size: 12px; color: #71717a;">{{ item.barCode }}</span>
                  <span v-if="item.standard && item.standard !== item.name" style="font-size: 12px; color: #71717a;">{{ item.standard }}</span>
                </div>
                <div class="pa-item-target">
                  <template v-if="(item.shelves || []).length > 0">
                    已选出库货架：
                    <template v-if="item.allocations.length">
                      <strong class="mono-code" style="color: #18181b;">
                        {{ item.allocations.map((a) => `${a.depot_name} · ${a.location_code} (${a.qty})`).join(' + ') }}
                      </strong>
                      <span
                        v-if="allocSum(item) !== Number(item.operNumber || 0)"
                        style="margin-left: 6px; color: #be123c; font-weight: 600;"
                      >已分配 {{ allocSum(item) }} / 实出 {{ item.operNumber }}</span>
                    </template>
                    <span v-else style="color: #b45309;">待选择（可点选 1 个或多个货架拆分扣减）</span>
                  </template>
                  <template v-else>
                    出库仓库：<strong style="color: #18181b;">{{ item.depotName || depotNameById(item.depotId) || '待选择' }}</strong>
                  </template>
                </div>
              </div>
              <div class="pa-qty-box">
                <span style="font-size: 12px; color: #71717a;">实出</span>
                <el-input-number
                  v-model="item.operNumber"
                  :min="1"
                  :precision="0"
                  :controls="false"
                  size="small"
                  style="width: 82px;"
                  @change="onPickQtyChange(item)"
                />
              </div>
            </div>

            <div class="pa-chip-row">
              <button
                v-for="sh in (item.shelves || [])"
                :key="`${sh.depot_id}_${sh.location_code}`"
                type="button"
                class="shelf-pick-chip"
                :class="{ active: isShelfSelected(item, sh) }"
                @click="togglePickShelf(item, sh)"
              >
                <span>{{ sh.depot_name ? `${sh.depot_name} · ` : '' }}{{ sh.location_code }}</span>
                <span class="chip-meta">存{{ Math.round(sh.qty || 0) }}</span>
              </button>
              <span v-if="!(item.shelves || []).length" style="font-size: 12px; color: #a1a1aa;">
                暂无在架记录（将按原仓库直接扣减库存）
              </span>
            </div>

            <!-- 多货架场景：精确分配每个货架的出库扣减数 -->
            <div v-if="(item.shelves || []).length > 1 && item.allocations.length > 0" class="pa-alloc-list">
              <div
                v-for="(al, idx) in item.allocations"
                :key="`${al.depot_id}_${al.location_code}`"
                class="pa-alloc-row"
              >
                <span class="mono-code" style="font-size: 12px; color: #18181b;">
                  {{ al.depot_name }} · {{ al.location_code }}
                </span>
                <div style="display: flex; align-items: center; gap: 6px;">
                  <span style="font-size: 11px; color: #71717a;">扣减</span>
                  <el-input-number
                    v-model="al.qty"
                    :min="1"
                    :max="Math.max(1, Math.round(al.max_qty))"
                    :precision="0"
                    :controls="false"
                    size="small"
                    style="width: 76px;"
                  />
                  <span style="font-size: 11px; color: #71717a; min-width: 54px;">/ 存{{ Math.round(al.max_qty) }}</span>
                  <button type="button" class="pa-alloc-rm" title="移除该货架" @click="removePickAlloc(item, idx)">×</button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div v-if="showPickRejectPanel" class="pa-reject-box">
          <div style="font-size: 12px; font-weight: 600; color: #be123c; margin-bottom: 6px;">填写驳回原因</div>
          <el-input
            v-model="pickAuditRemark"
            size="small"
            placeholder="如：库存核对不符、取消发料..."
          />
          <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px;">
            <el-button size="small" @click="showPickRejectPanel = false">取消</el-button>
            <el-button size="small" type="danger" :loading="pickSaving" @click="submitPickReject">确认驳回</el-button>
          </div>
        </div>
      </div>

      <template #footer>
        <div style="display: flex; align-items: center; justify-content: space-between; width: 100%;">
          <div>
            <button
              v-if="!showPickRejectPanel"
              type="button"
              class="pa-reject-trigger"
              @click="showPickRejectPanel = true"
            >异常驳回...</button>
          </div>
          <div style="display: flex; gap: 8px;">
            <el-button @click="pickVisible = false">取消</el-button>
            <el-button type="primary" :loading="pickSaving" @click="submitPickAudit">确认出库并更新库存</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 未知包裹直接上架弹窗 -->
    <el-dialog
      v-model="parcelModalVisible"
      :title="parcelForm.id ? `编辑 / 移架 — ${parcelForm.parcel_no}` : '未知快递 / 包裹直接上架'"
      width="640px"
      append-to-body
    >
      <el-form label-width="102px">
        <el-form-item label="存放仓库" required>
          <el-select v-model="parcelForm.depot_id" filterable placeholder="请选择存放仓库" style="width: 100%;" @change="loadParcelLocations">
            <el-option v-for="d in depotList" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="上架货架位" required>
          <el-select v-model="parcelForm.location_code" filterable placeholder="请选择要放置的货架位" style="width: 100%;">
            <el-option v-for="loc in parcelLocations" :key="loc.id" :label="formatShelfOpt(loc)" :value="loc.location_code" />
          </el-select>
        </el-form-item>
        <el-form-item label="快递单号">
          <el-input v-model="parcelForm.tracking_no" placeholder="扫码或输入快递单号（选填）" />
        </el-form-item>
        <el-form-item label="快递公司">
          <el-select
            v-model="parcelForm.express_company"
            filterable
            allow-create
            default-first-option
            clearable
            placeholder="请选择或输入快递公司（与系统配置同步）"
            style="width: 100%;"
            @change="onExpressCompanyChange"
          >
            <el-option v-for="opt in expressCompanyOptions" :key="opt" :label="opt" :value="opt" />
          </el-select>
        </el-form-item>
        <el-form-item label="包裹描述" required>
          <RichTextEditor
            v-model="parcelForm.package_desc"
            placeholder="请输入包裹外观特征、寄件人、重量等信息，支持排版与直接上传插入包裹拍照图片..."
          />
        </el-form-item>
        <el-form-item label="包裹件数">
          <el-input-number v-model="parcelForm.package_qty" :min="1" :precision="0" style="width: 100%;" />
        </el-form-item>
        <el-form-item v-if="parcelForm.id" label="包裹状态">
          <el-radio-group v-model="parcelForm.status">
            <el-radio-button value="ON_SHELF">在架待认领</el-radio-button>
            <el-radio-button value="CLAIMED">已认领入库</el-radio-button>
            <el-radio-button value="RETURNED">已退回处理</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="parcelForm.id && parcelForm.status === 'CLAIMED'" label="认领商品说明">
          <el-input v-model="parcelForm.claimed_material_name" placeholder="填写拆箱确认后的商品/物料名称" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="parcelForm.remark" type="textarea" :rows="2" placeholder="选填备注" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="parcelModalVisible = false">取消</el-button>
        <el-button type="primary" :loading="parcelSaving" @click="submitParcel">
          {{ parcelForm.id ? '保存修改' : '确认上架暂存' }}
        </el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" :title="activeRow ? `${cfg.shortName}明细 — ${activeRow.number}` : '单据明细'" size="72%">
      <div v-if="mode === 'OTHER_OUT' && activeRow" style="display: flex; justify-content: flex-end; margin-bottom: 10px;">
        <el-button size="small" type="primary" @click="printVoucher(activeRow, detailItems)">打印出库单</el-button>
      </div>
      <el-descriptions v-if="activeRow" :column="3" border size="small" style="margin-bottom: 14px;">
        <el-descriptions-item :label="cfg.billNoLabel"><span class="mono-code">{{ activeRow.number }}</span></el-descriptions-item>
        <el-descriptions-item label="单据类型">{{ activeRow.subType || cfg.shortName }}</el-descriptions-item>
        <el-descriptions-item label="审核状态">{{ statusLabel(activeRow.status) }}</el-descriptions-item>
        <el-descriptions-item label="仓库 / 货架">{{ activeRow.depotName || '-' }}{{ activeRow.shelfPositions ? `（${activeRow.shelfPositions}）` : '' }}</el-descriptions-item>
        <el-descriptions-item label="关联单号"><span class="mono-code">{{ activeRow.linkNumber || '-' }}</span></el-descriptions-item>
        <el-descriptions-item label="数量合计">{{ Math.round(Number(activeRow.materialCount || 0)) }}</el-descriptions-item>
        <el-descriptions-item label="备注" :span="3">{{ activeRow.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-table :data="detailItems" v-loading="detailLoading" size="small" border>
        <el-table-column prop="depotName" label="仓库" width="115" />
        <el-table-column prop="barCode" label="条码" width="125" />
        <el-table-column prop="name" label="物料 / 商品" min-width="160" />
        <el-table-column prop="standard" label="规格" min-width="160" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="70" align="center" />
        <el-table-column prop="operNumber" label="数量" width="90" align="right" />
        <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip />
      </el-table>
      <AuditMetaBar :record="activeRow" />
    </el-drawer>

    <AuditDecisionDialog
      v-model="auditVisible"
      :title="`审核${cfg.shortName}`"
      :subtitle="auditTarget?.number || ''"
      :loading="auditSaving"
      @confirm="submitAudit"
    />

    <OtherInDrawer
      v-if="mode === 'OTHER_IN'"
      v-model="editorVisible"
      :mode="editorMode"
      :record="editorRecord"
      @saved="loadList"
    />
    <BillEditorDrawer
      v-else
      v-model="editorVisible"
      :bill-kind="mode"
      :mode="editorMode"
      :record="editorRecord"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { erpHttp, apiHttp } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'
import BillEditorDrawer from '@/components/BillEditorDrawer.vue'
import OtherInDrawer from '@/components/OtherInDrawer.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const props = defineProps({ mode: { type: String, default: '' } })
const route = useRoute()
const mode = computed(() => props.mode || route.meta?.mode || 'OTHER_IN')

const MODE_MAP = {
  OTHER_IN: {
    title: '入库管理',
    shortName: '其它入库单',
    billNoLabel: '入库单号',
    linkPlaceholder: '关联采购/委外/退货单号',
    subtitle: '统一处理采购到货、委外完工、退货与手工入库的清点上架及未知包裹暂存',
    type: '入库',
    fixedSubType: '',
    subTypeOptions: ['其它', '采购', '销售退货'],
    hasLink: true
  },
  OTHER_OUT: {
    title: '出库管理',
    shortName: '其它出库单',
    billNoLabel: '出库单号',
    linkPlaceholder: '关联销售/委外/退货单号',
    subtitle: '统一处理销售出库、采购退货、委外发料与手工出库单据审核及拣货打印',
    type: '出库',
    fixedSubType: '',
    subTypeOptions: ['其它', '销售', '采购退货'],
    hasLink: true
  },
  ALLOCATION: {
    title: '调拨出库',
    shortName: '调拨单',
    billNoLabel: '调拨单号',
    subtitle: '跨仓库调拨移库与平台托管仓调拨记录',
    type: '其它',
    fixedSubType: '调拨',
    subTypeOptions: null,
    hasLink: false
  },
  ASSEMBLE: {
    title: '组装单',
    shortName: '组装单',
    billNoLabel: '组装单号',
    subtitle: 'BOM 原料组装成品、子件扣减与成品入库记录',
    type: '其它',
    fixedSubType: '组装单',
    subTypeOptions: null,
    hasLink: false
  },
  DISASSEMBLE: {
    title: '拆卸单',
    shortName: '拆卸单',
    billNoLabel: '拆卸单号',
    subtitle: '成品拆解为子件原料的库存逆向变动记录',
    type: '其它',
    fixedSubType: '拆卸单',
    subTypeOptions: null,
    hasLink: false
  }
}

const cfg = computed(() => MODE_MAP[mode.value] || MODE_MAP.OTHER_IN)

const loading = ref(false)
const rows = ref([])
const depotList = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({
  number: '',
  subType: '',
  materialParam: '',
  depotId: '',
  linkNumber: '',
  status: '',
  isValid: '0',
  dateRange: [],
  remark: ''
})

const detailVisible = ref(false)
const detailLoading = ref(false)
const activeRow = ref(null)
const detailItems = ref([])

const auditVisible = ref(false)
const auditSaving = ref(false)
const auditTarget = ref(null)

const editorVisible = ref(false)
const editorMode = ref('add')
const editorRecord = ref(null)

// 入库管理子 Tab & 审核上架弹窗
const inActiveTab = ref('pending')
const pendingInCount = ref(0)
const putawayVisible = ref(false)
const putawayLoading = ref(false)
const putawaySaving = ref(false)
const putawayRow = ref(null)
const putawayTrackingNo = ref('')
const putawayAuditRemark = ref('')
const putawayItems = ref([])

// 出库管理拣货选架弹窗
const pickVisible = ref(false)
const pickLoading = ref(false)
const pickSaving = ref(false)
const pickRow = ref(null)
const pickAuditRemark = ref('')
const showPickRejectPanel = ref(false)
const pickItems = ref([])

// 未知包裹暂存上架
const expressCompanyOptions = ref(['顺丰速运', '中通快递', '圆通速递', '申通快递', '韵达快递', '京东物流', '跨越速运', '德邦快递'])
const parcelLoading = ref(false)
const parcelSaving = ref(false)
const parcelList = ref([])
const unclaimedParcelCount = ref(0)
const parcelFilters = reactive({ q: '', status: '', depot_id: undefined, is_valid: '0' })
const parcelModalVisible = ref(false)
const parcelLocations = ref([])
const parcelForm = reactive({
  id: null,
  parcel_no: '',
  depot_id: undefined,
  location_code: '',
  tracking_no: '',
  express_company: '',
  package_desc: '',
  package_qty: 1,
  status: 'ON_SHELF',
  claimed_material_name: '',
  remark: ''
})

function stripHtml(html) {
  if (!html) return ''
  return String(html).replace(/<img[^>]*>/gi, '[图片]').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
}

function loadExpressCompanies() {
  erpHttp.get('/platformConfig/getInfoByKey', { params: { platformKey: 'express_company_list' } }).then((res) => {
    const val = res?.data?.platformValue
    if (val) expressCompanyOptions.value = String(val).split(',').map((s) => s.trim()).filter(Boolean)
  }).catch(() => {})
}

function onExpressCompanyChange(val) {
  const v = String(val || '').trim()
  if (!v || expressCompanyOptions.value.includes(v)) return
  expressCompanyOptions.value = [...expressCompanyOptions.value, v]
  erpHttp.post('/platformConfig/updatePlatformConfigByKey', {
    platformKey: 'express_company_list',
    platformValue: expressCompanyOptions.value.join(',')
  }).catch(() => {})
}

function formatShelfOpt(loc) {
  const zone = loc.zone ? ` (${loc.zone})` : ''
  const cnt = Number(loc.material_count || 0)
  return `${loc.location_code}${zone} · ${cnt > 0 ? `在库 ${cnt} 种` : '空闲'}`
}

function parcelStatusLabel(s) {
  return { ON_SHELF: '在架待认领', CLAIMED: '已认领入库', RETURNED: '已退回处理' }[s] || s
}

function onRefreshAll() {
  if (mode.value === 'OTHER_IN' && inActiveTab.value === 'parcels') loadParcels()
  else loadList()
}

function onInTabChange(tab) {
  if (tab === 'parcels') {
    loadParcels()
  } else {
    pagination.page = 1
    loadList()
  }
}

function depotScopedShelves(row) {
  const raw = String(row?.shelfPositions || '').split(',').map((s) => s.trim()).filter(Boolean)
  if (!raw.length) return []
  const dep = depotList.value.find((d) => d.name === row?.depotName || Number(d.id) === Number(row?.depotId))
  const code = String(dep?.depot_code || '').trim().toUpperCase()
  if (code) {
    const matched = raw.filter((s) => s.toUpperCase().startsWith(code + '-') || s.toUpperCase().startsWith(code))
    if (matched.length) return matched
  }
  return raw
}

function parseMaterialSummary(raw) {
  const txt = String(raw || '').trim()
  if (!txt) return { title: '', spec: '', extraCount: 0, fullText: '' }
  const cleanedParts = txt
    .split(/[，,]/)
    .map((p) => p.replace(/\[#\d+\]\s*/g, '').trim())
    .filter(Boolean)
  if (!cleanedParts.length) return { title: txt, spec: '', extraCount: 0, fullText: txt }
  const first = cleanedParts[0]
  const tokens = first.split(/\s+/)
  const title = tokens[0] || first
  const spec = tokens.length > 1 ? tokens.slice(1).join(' ') : ''
  return {
    title,
    spec: spec && spec !== title ? spec : '',
    extraCount: Math.max(0, cleanedParts.length - 1),
    fullText: cleanedParts.join('；')
  }
}

const editingTrackNo = ref(false)
const showRejectPanel = ref(false)
const depotLocationsCache = reactive({})

function depotNameById(did) {
  const d = depotList.value.find((x) => Number(x.id) === Number(did))
  return d?.name || ''
}

async function ensureDepotLocations(depotId) {
  const key = String(depotId || '')
  if (!key) return []
  if (Array.isArray(depotLocationsCache[key])) return depotLocationsCache[key]
  try {
    const r = await apiHttp.get('/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
    depotLocationsCache[key] = r?.items || []
  } catch {
    depotLocationsCache[key] = []
  }
  return depotLocationsCache[key]
}

async function openPutawayModal(row) {
  Object.keys(depotLocationsCache).forEach((k) => { delete depotLocationsCache[k] })
  putawayRow.value = row
  putawayTrackingNo.value = row?.trackingNo || ''
  putawayAuditRemark.value = ''
  editingTrackNo.value = false
  showRejectPanel.value = false
  putawayVisible.value = true
  putawayLoading.value = true
  putawayItems.value = []
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '制造商,自定义1,自定义2' } })
    const list = (res?.data || res)?.rows || []
    const matIds = [...new Set(list.map((x) => x.materialId).filter(Boolean))].join(',')
    const matRes = matIds ? await apiHttp.get('/erp-v2/warehouse/stock-matrix', { params: { material_ids: matIds } }).catch(() => ({})) : {}
    const matrix = matRes?.by_material || matRes?.materials || matRes?.matrix || {}
    const fallbackDepotId = Number(depotList.value.find((d) => d.depot_type === 'RAW')?.id || depotList.value[0]?.id || 0) || undefined
    putawayItems.value = list.map((it) => {
      const mEntry = matrix[String(it.materialId)] || {}
      const shelves = Array.isArray(mEntry.shelves) ? mEntry.shelves : []
      return {
        id: it.id,
        materialId: it.materialId,
        barCode: it.barCode,
        name: it.name,
        standard: it.standard,
        shelves,
        operNumber: Math.max(1, Math.round(Number(it.operNumber || 1))),
        depotId: undefined,
        depotName: '',
        shelfPosition: '',
        showNewPicker: false,
        newDepotId: Number(shelves[0]?.depot_id || it.depotId || fallbackDepotId || 0) || undefined,
        newShelfCode: ''
      }
    })
  } catch (e) {
    ElMessage.error(e.message || '加载入库单明细失败')
  } finally {
    putawayLoading.value = false
  }
}

function pickCardExistingShelf(item, sh) {
  if (!sh?.location_code) return
  item.depotId = Number(sh.depot_id)
  item.depotName = sh.depot_name || depotNameById(sh.depot_id)
  item.shelfPosition = sh.location_code
  item.showNewPicker = false
}

async function toggleCardNewPicker(item) {
  item.showNewPicker = !item.showNewPicker
  if (item.showNewPicker) {
    if (!item.newDepotId) {
      item.newDepotId = Number(item.depotId || depotList.value[0]?.id || 0) || undefined
    }
    if (item.newDepotId) await ensureDepotLocations(item.newDepotId)
  }
}

async function onCardNewDepotChange(item, depId) {
  item.newShelfCode = ''
  if (depId) await ensureDepotLocations(depId)
}

function confirmCardNewShelf(item) {
  if (!item.newDepotId) return ElMessage.warning('请先选择入库仓库')
  item.depotId = Number(item.newDepotId)
  item.depotName = depotNameById(item.newDepotId)
  item.shelfPosition = item.newShelfCode || ''
  item.showNewPicker = false
}

async function submitPutawayReject() {
  if (!putawayRow.value?.id) return
  if (!putawayAuditRemark.value.trim()) return ElMessage.warning('请填写驳回 / 拒收原因')
  putawaySaving.value = true
  try {
    await apiHttp.post(`/erp-v2/warehouse/vouchers/${putawayRow.value.id}/putaway-audit`, {
      audit: true,
      decision: 'REJECT',
      audit_remark: putawayAuditRemark.value.trim(),
      items: []
    })
    ElMessage.success('已驳回该入库单')
    putawayVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '驳回失败')
  } finally {
    putawaySaving.value = false
  }
}

async function submitPutaway() {
  if (!putawayRow.value?.id) return
  const missing = putawayItems.value.find((it) => !it.depotId)
  if (missing) return ElMessage.warning(`请先为「${missing.name}」选择上架货架或仓库`)
  putawaySaving.value = true
  try {
    await apiHttp.post(`/erp-v2/warehouse/vouchers/${putawayRow.value.id}/putaway-audit`, {
      depot_id: Number(putawayItems.value[0]?.depotId || 0),
      audit: true,
      decision: 'APPROVE',
      tracking_no: putawayTrackingNo.value,
      audit_remark: '',
      items: putawayItems.value.map((it) => ({
        item_id: it.id,
        material_id: it.materialId,
        depot_id: Number(it.depotId),
        oper_number: it.operNumber,
        shelf_position: it.shelfPosition || ''
      }))
    })
    ElMessage.success('审核上架成功，库存、货架与采购进度已同步更新')
    putawayVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '上架操作失败')
  } finally {
    putawaySaving.value = false
  }
}

async function openPickModal(row) {
  pickRow.value = row
  pickAuditRemark.value = ''
  showPickRejectPanel.value = false
  pickVisible.value = true
  pickLoading.value = true
  pickItems.value = []
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '制造商,自定义1,自定义2' } })
    const list = (res?.data || res)?.rows || []
    const matIds = [...new Set(list.map((x) => x.materialId).filter(Boolean))].join(',')
    const matRes = matIds ? await apiHttp.get('/erp-v2/warehouse/stock-matrix', { params: { material_ids: matIds } }).catch(() => ({})) : {}
    const matrix = matRes?.by_material || matRes?.materials || matRes?.matrix || {}
    pickItems.value = list.map((it) => {
      const mEntry = matrix[String(it.materialId)] || {}
      const shelves = Array.isArray(mEntry.shelves) ? mEntry.shelves.filter((s) => Number(s.qty || 0) > 0) : []
      const operNum = Math.max(1, Math.round(Number(it.operNumber || 1)))
      const defDep = Number(it.depotId || shelves[0]?.depot_id || 0) || undefined
      // 只有 1 个在架货架时默认自动选中，无需仓管重复点选
      const defaultAllocs = shelves.length === 1
        ? [{
            depot_id: Number(shelves[0].depot_id),
            depot_name: shelves[0].depot_name || depotNameById(shelves[0].depot_id),
            location_code: shelves[0].location_code,
            max_qty: Number(shelves[0].qty || 0),
            qty: operNum
          }]
        : []
      return {
        id: it.id,
        materialId: it.materialId,
        barCode: it.barCode,
        name: it.name,
        standard: it.standard,
        shelves,
        operNumber: operNum,
        depotId: defaultAllocs[0]?.depot_id || defDep,
        depotName: defaultAllocs[0]?.depot_name || it.depotName || depotNameById(defDep),
        allocations: defaultAllocs
      }
    })
  } catch (e) {
    ElMessage.error(e.message || '加载出库单明细失败')
  } finally {
    pickLoading.value = false
  }
}

function allocSum(item) {
  return (item.allocations || []).reduce((s, a) => s + Math.round(Number(a.qty || 0)), 0)
}

function isShelfSelected(item, sh) {
  return (item.allocations || []).some(
    (a) => Number(a.depot_id) === Number(sh.depot_id) && a.location_code === sh.location_code
  )
}

function onPickQtyChange(item) {
  if ((item.allocations || []).length === 1) {
    item.allocations[0].qty = Math.max(1, Math.round(Number(item.operNumber || 1)))
  }
}

function togglePickShelf(item, sh) {
  if (!sh?.location_code) return
  const idx = (item.allocations || []).findIndex(
    (a) => Number(a.depot_id) === Number(sh.depot_id) && a.location_code === sh.location_code
  )
  if (idx >= 0) {
    // 只有 1 个货架时保持选中；多货架时点击可取消该货架
    if ((item.shelves || []).length <= 1) return
    removePickAlloc(item, idx)
    return
  }
  const need = Math.max(1, Math.round(Number(item.operNumber || 1)))
  const currentAssigned = allocSum(item)
  const rem = Math.max(0, need - currentAssigned)
  const maxQ = Math.max(1, Math.round(Number(sh.qty || 0)))
  const initialQty = rem > 0 ? Math.min(rem, maxQ) : Math.min(need, maxQ)
  item.allocations.push({
    depot_id: Number(sh.depot_id),
    depot_name: sh.depot_name || depotNameById(sh.depot_id),
    location_code: sh.location_code,
    max_qty: maxQ,
    qty: Math.max(1, initialQty)
  })
  item.depotId = item.allocations[0].depot_id
  item.depotName = item.allocations[0].depot_name
}

function removePickAlloc(item, idx) {
  item.allocations.splice(idx, 1)
  if (item.allocations.length === 1) {
    const need = Math.max(1, Math.round(Number(item.operNumber || 1)))
    item.allocations[0].qty = Math.min(need, Math.max(1, Math.round(item.allocations[0].max_qty)))
  }
}

function autoPickAllShelves() {
  let picked = 0
  let multiSplit = 0
  let skipped = 0
  pickItems.value.forEach((item) => {
    const shelves = item.shelves || []
    if (!shelves.length) {
      skipped += 1
      return
    }
    const need = Math.max(1, Math.round(Number(item.operNumber || 1)))
    const sorted = [...shelves].sort((a, b) => Number(b.qty || 0) - Number(a.qty || 0))
    const singleEnough = sorted.find((s) => Number(s.qty || 0) >= need)
    if (singleEnough) {
      item.allocations = [{
        depot_id: Number(singleEnough.depot_id),
        depot_name: singleEnough.depot_name || depotNameById(singleEnough.depot_id),
        location_code: singleEnough.location_code,
        max_qty: Number(singleEnough.qty || 0),
        qty: need
      }]
      item.depotId = Number(singleEnough.depot_id)
      item.depotName = item.allocations[0].depot_name
      picked += 1
      return
    }
    // 单货架库存不足时，自动按库存从大到小跨多货架拆分凑足实出数量
    let remain = need
    const allocs = []
    for (const sh of sorted) {
      if (remain <= 0) break
      const avail = Math.floor(Number(sh.qty || 0))
      if (avail <= 0) continue
      const take = Math.min(remain, avail)
      allocs.push({
        depot_id: Number(sh.depot_id),
        depot_name: sh.depot_name || depotNameById(sh.depot_id),
        location_code: sh.location_code,
        max_qty: avail,
        qty: take
      })
      remain -= take
    }
    item.allocations = allocs
    if (allocs.length) {
      item.depotId = allocs[0].depot_id
      item.depotName = allocs[0].depot_name
      picked += 1
      if (allocs.length > 1) multiSplit += 1
    }
  })
  const parts = [`已为 ${picked} 项自动匹配出库货架`]
  if (multiSplit > 0) parts.push(`其中 ${multiSplit} 项已自动多货架拆分`)
  if (skipped > 0) parts.push(`另有 ${skipped} 项无在架记录将按仓库直扣`)
  ElMessage.success(parts.join('，'))
}

async function submitPickReject() {
  if (!pickRow.value?.id) return
  if (!pickAuditRemark.value.trim()) return ElMessage.warning('请填写驳回原因')
  pickSaving.value = true
  try {
    await apiHttp.post(`/erp-v2/warehouse/vouchers/${pickRow.value.id}/pick-audit`, {
      decision: 'REJECT',
      audit_remark: pickAuditRemark.value.trim(),
      items: []
    })
    ElMessage.success('已驳回该出库单')
    pickVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '驳回失败')
  } finally {
    pickSaving.value = false
  }
}

async function submitPickAudit() {
  if (!pickRow.value?.id) return
  for (const it of pickItems.value) {
    const hasShelves = (it.shelves || []).length > 0
    if (hasShelves) {
      if (!(it.allocations || []).length) {
        return ElMessage.warning(`「${it.name}」有在架库存，请选择至少 1 个出库货架或点击「一键批量选架」`)
      }
      const sumQ = allocSum(it)
      const targetQ = Math.round(Number(it.operNumber || 0))
      if (sumQ !== targetQ) {
        return ElMessage.warning(`「${it.name}」各货架扣减合计(${sumQ})与实出数量(${targetQ})不一致，请调整`)
      }
      const over = it.allocations.find((a) => Number(a.qty || 0) > Number(a.max_qty || 0))
      if (over) {
        return ElMessage.warning(`「${it.name}」货架 ${over.location_code} 扣减数(${over.qty})超出在架库存(${over.max_qty})`)
      }
    } else if (!it.depotId) {
      return ElMessage.warning(`「${it.name}」缺少出库仓库`)
    }
  }
  pickSaving.value = true
  try {
    const res = await apiHttp.post(`/erp-v2/warehouse/vouchers/${pickRow.value.id}/pick-audit`, {
      depot_id: Number(pickItems.value[0]?.depotId || 0),
      decision: 'APPROVE',
      audit_remark: '',
      items: pickItems.value.map((it) => ({
        item_id: it.id,
        material_id: it.materialId,
        depot_id: Number(it.allocations?.[0]?.depot_id || it.depotId || 0),
        oper_number: it.operNumber,
        allocations: (it.allocations || []).map((a) => ({
          depot_id: Number(a.depot_id),
          shelf_position: a.location_code,
          qty: Number(a.qty)
        }))
      }))
    })
    ElMessage.success(`审核出库成功，已批量扣减 ${res?.item_count || pickItems.value.length} 项仓库与货架库存`)
    pickVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '出库审核失败')
  } finally {
    pickSaving.value = false
  }
}

async function loadParcels() {
  parcelLoading.value = true
  try {
    const r = await apiHttp.get('/erp-v2/warehouse/unknown-parcels', {
      params: {
        q: parcelFilters.q || '',
        status: parcelFilters.status || '',
        depot_id: parcelFilters.depot_id || undefined,
        is_valid: parcelFilters.is_valid
      }
    })
    parcelList.value = r?.items || []
    unclaimedParcelCount.value = r?.unclaimed_count !== undefined
      ? Number(r.unclaimed_count || 0)
      : parcelList.value.filter((p) => p.status === 'ON_SHELF' && !isRowInvalid(p)).length
  } catch (e) {
    ElMessage.error(e.message || '加载未知包裹列表失败')
  } finally {
    parcelLoading.value = false
  }
}

async function loadParcelLocations(depotId) {
  if (!depotId) { parcelLocations.value = []; return }
  try {
    const r = await apiHttp.get('/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
    parcelLocations.value = r?.items || []
  } catch {
    parcelLocations.value = []
  }
}

async function openParcelModal(row = null) {
  const defaultDep = row?.depot_id || depotList.value[0]?.id
  Object.assign(parcelForm, {
    id: row?.id || null,
    parcel_no: row?.parcel_no || '',
    depot_id: defaultDep,
    location_code: row?.location_code || '',
    tracking_no: row?.tracking_no || '',
    express_company: row?.express_company || '',
    package_desc: row?.package_desc || '',
    package_qty: Math.max(1, Math.round(Number(row?.package_qty || 1))),
    status: row?.status || 'ON_SHELF',
    claimed_material_name: row?.claimed_material_name || '',
    remark: row?.remark || ''
  })
  parcelModalVisible.value = true
  if (defaultDep) await loadParcelLocations(defaultDep)
}

async function submitParcel() {
  if (!parcelForm.depot_id) return ElMessage.warning('请选择存放仓库')
  if (!parcelForm.location_code) return ElMessage.warning('请选择上架货架位')
  if (!stripHtml(parcelForm.package_desc) && !parcelForm.tracking_no.trim()) {
    return ElMessage.warning('请至少填写包裹描述或快递单号')
  }
  parcelSaving.value = true
  try {
    if (parcelForm.id) {
      await apiHttp.put(`/erp-v2/warehouse/unknown-parcels/${parcelForm.id}`, { ...parcelForm })
      ElMessage.success('包裹信息 / 货架位已更新')
    } else {
      const r = await apiHttp.post('/erp-v2/warehouse/unknown-parcels', { ...parcelForm })
      ElMessage.success(
        r?.claimed_bill_no
          ? `未知包裹 ${r?.parcel_no || ''} 已上架至 ${parcelForm.location_code}，并按快递单号自动关联采购单 ${r.claimed_bill_no}`
          : `未知包裹 ${r?.parcel_no || ''} 已上架至 ${parcelForm.location_code}`
      )
      inActiveTab.value = 'parcels'
    }
    parcelModalVisible.value = false
    await loadParcels()
  } catch (e) {
    ElMessage.error(e.message || '保存未知包裹失败')
  } finally {
    parcelSaving.value = false
  }
}

async function markParcelClaimed(row) {
  await openParcelModal({ ...row, status: 'CLAIMED' })
}

async function invalidateParcel(id) {
  try {
    await apiHttp.delete(`/erp-v2/warehouse/unknown-parcels/${id}`)
    ElMessage.success('已置为失效')
    await loadParcels()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

function statusLabel(st) {
  const s = String(st)
  if (mode.value === 'OTHER_IN') {
    return { '0': '待上架', '1': '已上架', '4': '已驳回' }[s] || s
  }
  if (mode.value === 'OTHER_OUT') {
    return { '0': '待出库', '1': '已出库', '4': '已驳回' }[s] || s
  }
  return { '0': '待审核', '1': '已审核', '4': '已驳回' }[s] || s
}

function canMutate(row) {
  if (cfg.value.subTypeOptions) {
    return row.subType === '其它'
  }
  return true
}

function openEditor(m, row = null) {
  editorMode.value = m
  editorRecord.value = row
  editorVisible.value = true
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { number: '', subType: '', materialParam: '', depotId: '', linkNumber: '', status: '', isValid: '0', dateRange: [], remark: '' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const effectiveStatus = (mode.value === 'OTHER_IN' && inActiveTab.value === 'pending') ? '0' : (filters.status || '')
    const search = {
      type: cfg.value.type,
      subType: cfg.value.fixedSubType || filters.subType || '',
      number: filters.number || '',
      materialParam: filters.materialParam || '',
      depotId: filters.depotId || '',
      linkNumber: filters.linkNumber || '',
      status: effectiveStatus,
      remark: filters.remark || '',
      hidePrice: true,
      dateField: 'createTime',
      beginTime: filters.dateRange?.[0] || '',
      endTime: filters.dateRange?.[1] || ''
    }
    const res = await fetchLegacyList('depotHead', {
      currentPage: pagination.page,
      pageSize: pagination.size,
      search: JSON.stringify(search)
    }, filters.isValid)
    rows.value = res?.rows || []
    pagination.total = Number(res?.total || rows.value.length)
    if (mode.value === 'OTHER_IN') {
      if (inActiveTab.value === 'pending' && !filters.number && !filters.subType && !filters.materialParam && !filters.depotId && !filters.linkNumber && !filters.remark && filters.isValid === '0') {
        pendingInCount.value = pagination.total
      } else {
        fetchLegacyList('depotHead', {
          currentPage: 1,
          pageSize: 1,
          search: JSON.stringify({ type: '入库', status: '0', hidePrice: true })
        }, '0').then((pr) => { pendingInCount.value = Number(pr?.total || 0) }).catch(() => {})
      }
    }
  } catch (e) {
    ElMessage.error(e.message || '加载单据失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeRow.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '制造商,自定义1,自定义2' } })
    detailItems.value = (res?.data || res)?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function printVoucher(row, preloadedItems = null) {
  if (!row) return
  let list = Array.isArray(preloadedItems) && preloadedItems.length ? preloadedItems : null
  if (!list) {
    try {
      const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '制造商,自定义1,自定义2' } })
      list = (res?.data || res)?.rows || []
    } catch (e) {
      return ElMessage.error(e.message || '加载打印明细失败')
    }
  }
  const esc = (v) => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const totalQty = list.reduce((s, r) => s + Number(r.operNumber || 0), 0)
  const trs = list.map((it, idx) => `
    <tr>
      <td style="text-align:center;">${idx + 1}</td>
      <td>${esc(it.depotName || row.depotName || '-')}</td>
      <td>${esc(it.barCode || '-')}</td>
      <td>${esc(it.name || '-')}</td>
      <td>${esc(it.standard || '-')}</td>
      <td style="text-align:center;">${esc(it.unit || 'PCS')}</td>
      <td style="text-align:right;">${Math.round(Number(it.operNumber || 0))}</td>
      <td>${esc(it.remark || '')}</td>
    </tr>`).join('')
  const html = `<!DOCTYPE html><html><head><meta charset="utf-8"/><title>出库单 - ${esc(row.number)}</title>
    <style>
      body{font-family:"Microsoft YaHei",sans-serif;color:#18181b;padding:20px;font-size:12px;}
      h2{text-align:center;margin:0 0 12px;font-size:18px;letter-spacing:2px;}
      .meta{display:grid;grid-template-columns:repeat(3,1fr);gap:6px 16px;margin-bottom:12px;border:1px solid #d4d4d8;padding:10px 12px;border-radius:4px;}
      table{width:100%;border-collapse:collapse;margin-bottom:16px;}
      th,td{border:1px solid #d4d4d8;padding:6px 8px;}
      th{background:#f4f4f5;text-align:left;font-weight:600;}
      .sign{display:flex;justify-content:space-between;margin-top:28px;padding:0 12px;}
      @media print{@page{size:A4;margin:12mm;}}
    </style></head><body>
    <h2>景芯智 ERP · 出库单</h2>
    <div class="meta">
      <div><b>出库单号：</b>${esc(row.number)}</div>
      <div><b>出库类型：</b>${esc(row.subType || '出库')}</div>
      <div><b>关联单号：</b>${esc(row.linkNumber || '-')}</div>
      <div><b>出库仓库：</b>${esc(row.depotName || '-')}</div>
      <div><b>操作员：</b>${esc(row.userName || '-')}</div>
      <div><b>创建时间：</b>${esc(row.createTimeStr || '-')}</div>
      <div style="grid-column:span 3;"><b>备注：</b>${esc(row.remark || '-')}</div>
    </div>
    <table>
      <thead><tr><th style="width:36px;text-align:center;">#</th><th>仓库</th><th>条码</th><th>物料/商品</th><th>规格</th><th style="text-align:center;">单位</th><th style="text-align:right;">数量</th><th>备注</th></tr></thead>
      <tbody>${trs}</tbody>
      <tfoot><tr><td colspan="6" style="text-align:right;font-weight:600;">合计</td><td style="text-align:right;font-weight:600;">${Math.round(totalQty)}</td><td></td></tr></tfoot>
    </table>
    <div class="sign"><span>制单人：____________</span><span>领料 / 提货人：____________</span><span>仓库管理员：____________</span></div>
    <script>window.onload=function(){setTimeout(function(){window.print();},200);};<\/script>
    </body></html>`
  const w = window.open('', '_blank', 'width=980,height=720')
  if (!w) return ElMessage.warning('浏览器拦截了打印弹窗，请允许弹出窗口')
  w.document.open()
  w.document.write(html)
  w.document.close()
}

function openAudit(row) {
  auditTarget.value = row
  auditVisible.value = true
}

async function submitAudit({ status, auditRemark }) {
  auditSaving.value = true
  try {
    await erpHttp.post('/depotHead/batchSetStatus', {
      ids: String(auditTarget.value.id),
      status,
      auditRemark
    })
    ElMessage.success(status === '1' ? '审核通过' : '已驳回')
    auditVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '审核失败')
  } finally {
    auditSaving.value = false
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete('/depotHead/delete', { params: { id: row.id } })
    ElMessage.success('单据已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

watch(() => route.fullPath, () => {
  onReset()
})

onMounted(() => {
  apiHttp.get('/erp-bom/depots').then((r) => {
    depotList.value = (r?.items || []).filter((d) => d.depot_type !== 'PLATFORM')
  }).catch(() => {})
  loadList()
  if (mode.value === 'OTHER_IN') {
    loadParcels()
    loadExpressCompanies()
  }
})
</script>

<style scoped>
.shelf-pick-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border: 1px solid #d4d4d8;
  border-radius: 4px;
  background: #fafafa;
  color: #18181b;
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  cursor: pointer;
  transition: all 0.15s ease;
}
.shelf-pick-chip:hover {
  border-color: #18181b;
  background: #f4f4f5;
}
.shelf-pick-chip.active {
  border-color: #18181b;
  background: #18181b;
  color: #ffffff;
}
.shelf-pick-chip .chip-meta {
  font-size: 11px;
  opacity: 0.72;
}
.pa-shell {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.pa-meta-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid #ececee;
  font-size: 12px;
  color: #71717a;
}
.pa-meta-left {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}
.pa-track-wrap {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.pa-inline-link {
  border: none;
  background: none;
  padding: 0;
  font-size: 12px;
  color: #71717a;
  text-decoration: underline;
  cursor: pointer;
}
.pa-inline-link:hover {
  color: #18181b;
}
.pa-card-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 430px;
  overflow-y: auto;
}
.pa-card {
  padding: 13px 15px;
  border: 1px solid #e4e4e7;
  border-radius: 8px;
  background: #fafafa;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pa-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.pa-item-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 14px;
  font-weight: 600;
  color: #18181b;
}
.pa-item-target {
  margin-top: 3px;
  font-size: 12px;
  color: #71717a;
}
.pa-qty-box {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.pa-chip-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.pa-new-btn {
  padding: 2px 9px;
  border: 1px dashed #d4d4d8;
  border-radius: 4px;
  background: transparent;
  color: #71717a;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.pa-new-btn:hover {
  border-color: #18181b;
  color: #18181b;
}
.pa-new-picker {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 9px;
  border-top: 1px dashed #e4e4e7;
}
.pa-reject-box {
  padding: 12px 14px;
  border: 1px solid #fecdd3;
  border-radius: 8px;
  background: #fff1f2;
}
.pa-reject-trigger {
  border: none;
  background: none;
  padding: 0;
  font-size: 12px;
  color: #71717a;
  cursor: pointer;
}
.pa-reject-trigger:hover {
  color: #be123c;
}
.pa-alloc-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px dashed #e4e4e7;
}
.pa-alloc-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 5px 10px;
  background: #ffffff;
  border: 1px solid #e4e4e7;
  border-radius: 6px;
}
.pa-alloc-rm {
  border: none;
  background: none;
  color: #a1a1aa;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
  padding: 0 2px;
}
.pa-alloc-rm:hover {
  color: #be123c;
}
</style>
