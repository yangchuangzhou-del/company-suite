<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <div style="display: flex; align-items: center; gap: 8px;">
          <h2 class="page-title">采购订单</h2>
          <el-popover placement="bottom-start" width="520" trigger="hover">
            <template #reference>
              <span class="mono-tag" style="cursor: help;">流程说明 ?</span>
            </template>
            <div style="font-size: 12px; line-height: 1.7; color: #27272a;">
              <div style="font-weight: 600; margin-bottom: 6px;">采购订单 → 财务审核 → 到货入库 状态流转</div>
              <div><b>① 未审核</b> → 采购点击「核准提财」→ <b>待财务审核</b></div>
              <div><b>② 待财务审核</b> → 财务审核（先款后货自动付款 / 货到月结审批挂账）→ <b>财务已审 · 待采购</b></div>
              <div><b>③ 待采购 / 采购中</b> → 登记「采购/物流」（填运单号或送货上门）→ <b>已发货</b></div>
              <div><b>④ 已发货 / 部分入库</b> → 采购点击「确认到货」→ 推送待审入库单至仓储</div>
              <div><b>⑤ 仓库入库</b> → 仓库管理员清点实收并上架 → <b>部分入库 / 已入库结案</b></div>
            </div>
          </el-popover>
        </div>
        <p class="page-subtitle">核准提财、采购途径与物流跟踪、到货确认与分批入库流转</p>
      </div>
      <div class="filter-right">
        <el-button v-perm="['0101', '2']" :disabled="selectedAuditableIds.length === 0" @click="openBatchAudit">批量核准提财 ({{ selectedAuditableIds.length }})</el-button>
        <el-button v-perm="['0101', '1']" :disabled="selectedExecIds.length === 0" @click="openBatchExec">批量采购/物流 ({{ selectedExecIds.length }})</el-button>
        <el-button v-perm="['0101', '1']" :disabled="selectedArrivalRows.length === 0" @click="openBatchArrival">批量确认到货 ({{ selectedArrivalRows.length }})</el-button>
        <el-button @click="loadList">刷新</el-button>
        <el-button v-perm="['0101', '1']" type="primary" @click="openEditor('add')">+ 新增采购订单</el-button>
      </div>
    </div>

    <!-- 订单状态 Tab 筛选栏（默认进入「待采购审核」） -->
    <div style="margin-bottom: 10px; overflow-x: auto;">
      <el-radio-group v-model="activeStatusTab" size="small" @change="onStatusTabChange" style="flex-wrap: nowrap;">
        <el-radio-button v-for="t in STATUS_TABS" :key="t.key" :value="t.key">
          {{ t.label }} ({{ statusCounts[t.key] ?? 0 }})
        </el-radio-button>
      </el-radio-group>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.number" placeholder="采购单号" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.linkApply" placeholder="关联请购单号" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.organId" placeholder="供应商" filterable clearable style="width: 150px;" @change="onSearch">
          <el-option v-for="s in supplierList" :key="s.id" :label="s.supplier" :value="String(s.id)" />
        </el-select>
        <el-input v-model="filters.materialParam" placeholder="采购商品" clearable style="width: 155px;" @keyup.enter="onSearch" @clear="onSearch" />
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
      <el-table :data="rows" v-loading="loading" empty-text="暂无采购订单" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column label="采购单号" width="175">
          <template #default="{ row }">
            <div>
              <span class="mono-code">{{ row.number }}</span>
              <span v-if="row.linkNumber" class="mono-tag" style="margin-left: 4px;">转</span>
            </div>
            <div v-if="row.linkApply" style="font-size: 11px; color: #71717a;">请购: {{ row.linkApply }}</div>
          </template>
        </el-table-column>
        <el-table-column label="订单状态" width="142" align="center">
          <template #header>
            <el-tooltip placement="top" :show-after="120" effect="dark">
              <template #content>
                <div style="line-height: 1.7; max-width: 380px;">
                  <div style="font-weight: 600; margin-bottom: 4px;">采购订单单一状态机流转规则</div>
                  <div>① <b>待采购审核</b> → 采购「核准提财」→ <b>待财务审核</b>（驳回为「采购驳回」）</div>
                  <div>② <b>待财务审核</b> → 财务审批（先款后货自动付款 / 货到月结挂账）→ <b>待采购</b>（驳回为「财务驳回」）</div>
                  <div>③ <b>待采购 / 采购中</b> → 登记「采购/物流」→ <b>已发货</b></div>
                  <div>④ <b>已发货 / 部分入库</b> → 采购「确认到货」→ <b>已到货待入库</b></div>
                  <div>⑤ <b>仓库入库</b> → 仓管清点实收并上架 → <b>部分入库 / 已入库</b></div>
                </div>
              </template>
              <span style="cursor: help; border-bottom: 1px dashed #a1a1aa;">订单状态 ?</span>
            </el-tooltip>
          </template>
          <template #default="{ row }">
            <el-tooltip placement="top" :show-after="180" effect="dark">
              <template #content>
                <div style="line-height: 1.65; max-width: 340px;">
                  <div>当前状态：<b>{{ orderStatusLabel(row) }}</b></div>
                  <div v-if="row.orderStatus === 'AUDIT_REJECTED' && row.auditRemark">驳回原因：{{ row.auditRemark }}</div>
                  <div v-if="row.orderStatus === 'FINANCE_REJECTED' && row.financeRemark">财务驳回：{{ row.financeRemark }}</div>
                  <div v-if="row.pendingInBillNo">待审入库单：<span class="mono-code">{{ row.pendingInBillNo }}</span></div>
                  <div style="opacity: 0.88; margin-top: 3px; border-top: 1px solid rgba(255,255,255,0.16); padding-top: 3px;">
                    下一步：{{ nextStepHint(row) }}
                  </div>
                </div>
              </template>
              <span class="status-pill" style="cursor: help;">
                <span class="status-dot" :class="orderStatusDot(row)" />
                {{ orderStatusLabel(row) }}
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column prop="materialsList" label="采购商品" min-width="190" show-overflow-tooltip />
        <el-table-column label="数量 / 收货进度" width="135" align="right">
          <template #default="{ row }">
            <div class="tabular-nums"><b>{{ Math.round(Number(row.materialCount || 0)) }}</b></div>
            <div v-if="progressMap[row.number]" class="tabular-nums" style="font-size: 11px; color: #71717a;">
              已收 {{ Math.round(progressMap[row.number].received_qty || 0) }} / 剩 {{ Math.round(progressMap[row.number].remain_qty || 0) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="购买途径 / 供应商" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <div v-if="row.purchaseChannel === 'ECOMMERCE'">
              <span class="mono-tag">电商</span> {{ row.purchasePlatform || row.organName || '-' }}
            </div>
            <div v-else>{{ row.organName || '-' }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="externalOrderNo" label="外部订单号" width="135" show-overflow-tooltip>
          <template #default="{ row }"><span class="mono-code">{{ row.externalOrderNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="物流 / 配送" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <div v-if="row.deliveryMethod === 'SELF_DELIVERY'"><span class="mono-tag">供应商送货上门</span></div>
            <div v-else-if="row.trackingNo" class="mono-code">{{ row.expressCompany ? `[${row.expressCompany}] ` : '' }}{{ row.trackingNo }}</div>
            <div v-else style="color: #a1a1aa;">-</div>
            <div v-if="row.matchedParcelInfo" style="margin-top: 3px;">
              <span class="mono-tag">已到仓暂存 · {{ row.matchedParcelInfo }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="金额合计" width="128" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.totalPrice) }}</span></template>
        </el-table-column>
        <el-table-column label="结算 / 付款" width="148" align="center">
          <template #default="{ row }">
            <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
              <span class="mono-tag">{{ row.settlementType === 'CREDIT' ? '货到/月结' : '先款后货' }}</span>
              <span class="tabular-nums" style="font-size: 11px;" :style="{ color: Number(row.paidAmount || 0) + 1e-6 >= Number(row.totalPrice || 0) ? '#15803d' : '#b45309' }">
                已付 ¥{{ fmtMoney(row.paidAmount || 0) }}
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="userName" label="操作员" width="90" show-overflow-tooltip />
        <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip />
        <el-table-column prop="createTimeStr" label="创建时间" width="150" />
        <el-table-column prop="updateTimeStr" label="更新时间" width="150" />
        <el-table-column label="有效状态" width="84" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="isRowInvalid(row) ? 'danger' : 'ok'" />{{ isRowInvalid(row) ? '已失效' : '有效' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="295" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button v-if="isEditableStatus(row.orderStatus)" v-perm="['0101', '1']" link @click="openEditor('edit', row)">编辑</el-button>
              <el-button v-perm="['0101', '1']" link @click="openEditor('copy', row)">复制</el-button>
              <el-button v-if="isEditableStatus(row.orderStatus)" v-perm="['0101', '2']" link type="primary" @click="openSingleAudit(row)">核准提财</el-button>
              <el-button v-if="isLogisticsStatus(row.orderStatus)" v-perm="['0101', '1']" link @click="openSingleExec(row)">采购/物流</el-button>
              <el-button v-if="isArrivalStatus(row)" v-perm="['0101', '1']" link type="primary" @click="openReceiveModal(row)">确认到货</el-button>
              <el-popconfirm v-if="isEditableStatus(row.orderStatus)" title="确认将该采购订单置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference>
                  <el-button v-perm="['0101', '6']" link type="danger">失效</el-button>
                </template>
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

    <!-- 详情抽屉 -->
    <el-drawer v-model="detailVisible" :title="activeRow ? `采购订单明细 — ${activeRow.number}` : '采购订单明细'" size="74%">
      <el-descriptions v-if="activeRow" :column="3" border size="small" style="margin-bottom: 14px;">
        <el-descriptions-item label="采购单号"><span class="mono-code">{{ activeRow.number }}</span></el-descriptions-item>
        <el-descriptions-item label="关联请购单"><span class="mono-code">{{ activeRow.linkApply || '-' }}</span></el-descriptions-item>
        <el-descriptions-item label="供应商">{{ activeRow.organName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="购买途径 / 平台">
          {{ activeRow.purchaseChannel === 'ECOMMERCE' ? `电商平台${activeRow.purchasePlatform ? '（' + activeRow.purchasePlatform + '）' : ''}` : '供应商直采' }}
        </el-descriptions-item>
        <el-descriptions-item label="外部订单号"><span class="mono-code">{{ activeRow.externalOrderNo || '-' }}</span></el-descriptions-item>
        <el-descriptions-item label="物流信息">{{ activeRow.deliveryMethod === 'SELF_DELIVERY' ? '供应商送货上门' : `${activeRow.expressCompany || ''} ${activeRow.trackingNo || '-'}` }}</el-descriptions-item>
        <el-descriptions-item label="订单状态">
          {{ orderStatusLabel(activeRow) }}
        </el-descriptions-item>
        <el-descriptions-item label="收货进度">
          已收 {{ Math.round(Number(activeRow.receivedQty || 0)) }} / {{ Math.round(Number(activeRow.materialCount || 0)) }}
        </el-descriptions-item>
        <el-descriptions-item label="结算方式">{{ activeRow.settlementType === 'CREDIT' ? '货到/月结' : '先款后货' }}</el-descriptions-item>
        <el-descriptions-item label="金额合计"><span class="mono-code">¥{{ fmtMoney(activeRow.totalPrice) }}</span></el-descriptions-item>
        <el-descriptions-item label="累计已付"><span class="mono-code">¥{{ fmtMoney(activeRow.paidAmount || 0) }}</span></el-descriptions-item>
        <el-descriptions-item label="待付金额"><span class="mono-code" style="font-weight: 600;">¥{{ fmtMoney(Math.max(0, Number(activeRow.totalPrice || 0) - Number(activeRow.paidAmount || 0))) }}</span></el-descriptions-item>
        <el-descriptions-item v-if="activeRow.auditRemark" label="审核备注" :span="3">{{ activeRow.auditRemark }}</el-descriptions-item>
        <el-descriptions-item label="单据备注" :span="3">{{ activeRow.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-tabs v-model="detailTab">
        <el-tab-pane :label="`采购明细 (${detailItems.filter((x) => x.name !== '合计').length})`" name="items">
          <el-table :data="detailItems" v-loading="detailLoading" size="small" border>
            <el-table-column prop="barCode" label="条码" width="120" />
            <el-table-column prop="name" label="物料名称" min-width="140" />
            <el-table-column prop="standard" label="规格" min-width="150" show-overflow-tooltip />
            <el-table-column prop="unit" label="单位" width="70" align="center" />
            <el-table-column prop="operNumber" label="采购数量" width="90" align="right" />
            <el-table-column label="已入库" width="84" align="right">
              <template #default="{ row }"><span v-if="row.name !== '合计'" class="tabular-nums">{{ Math.round(Number(row.finishNumber || 0)) }}</span></template>
            </el-table-column>
            <el-table-column label="单价" width="118" align="right">
              <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.unitPrice || 0) }}</span></template>
            </el-table-column>
            <el-table-column label="金额" width="122" align="right">
              <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.allPrice || 0) }}</span></template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="110" show-overflow-tooltip />
          </el-table>
        </el-tab-pane>
        <el-tab-pane :label="`到货 / 入库记录 (${detailInbounds.length})`" name="inbounds">
          <div style="font-size: 12px; color: #71717a; margin-bottom: 10px;">
            此处只读展示该采购单推送至仓储的到货入库批次；清点实收数量、选择入库仓库与上架货架位由仓库管理员在「仓库管理 → 入库管理」统一执行。
          </div>
          <el-table :data="detailInbounds" v-loading="detailLoading" size="small" border empty-text="暂未产生到货入库记录">
            <el-table-column prop="number" label="入库单号" width="165">
              <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
            </el-table-column>
            <el-table-column label="实收快递单号" width="150" show-overflow-tooltip>
              <template #default="{ row }">
                <span class="mono-code">{{ row.trackingNo || '-' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="本批数量" width="96" align="right">
              <template #default="{ row }"><b class="tabular-nums">{{ Math.round(Number(row.totalQty || 0)) }}</b></template>
            </el-table-column>
            <el-table-column label="仓库上架状态" width="135" align="center">
              <template #default="{ row }">
                <span class="status-pill">
                  <span class="status-dot" :class="row.status === '1' ? 'ok' : row.status === '4' ? 'danger' : 'warn'" />
                  {{ row.statusLabel }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="operTimeStr" label="时间" width="155" />
            <el-table-column label="备注" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.auditRemark ? `[驳回] ${row.auditRemark}` : (row.remark || '-') }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
      <AuditMetaBar :record="activeRow" />
    </el-drawer>

    <!-- 采购 / 物流登记弹窗（单条 / 批量共用） -->
    <el-dialog v-model="execVisible" :title="execBatch ? `批量采购 / 物流登记（${selectedExecIds.length} 单）` : `采购 / 物流登记 — ${execTarget?.number || ''}`" width="520px">
      <el-form label-width="100px">
        <el-form-item label="购买途径">
          <el-radio-group v-model="execForm.purchaseChannel">
            <el-radio-button value="SUPPLIER">供应商直采</el-radio-button>
            <el-radio-button value="ECOMMERCE">电商平台</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="!execBatch && execForm.purchaseChannel === 'SUPPLIER'" label="合作伙伴">
          <PartnerSelect v-model="execForm.organId" placeholder="先选类型或直接搜索合作伙伴" />
        </el-form-item>
        <el-form-item v-if="execForm.purchaseChannel === 'ECOMMERCE'" label="采购平台">
          <div style="display: flex; gap: 6px; width: 100%;">
            <el-select
              v-model="execForm.purchasePlatform"
              filterable
              allow-create
              default-first-option
              clearable
              placeholder="请选择或输入采购平台"
              style="flex: 1;"
              @change="(v) => onDictSelectChange('purchase_platform_list', v)"
            >
              <el-option v-for="opt in purchasePlatformOptions" :key="opt" :label="opt" :value="opt" />
            </el-select>
          </div>
        </el-form-item>
        <el-form-item label="外部订单号">
          <el-input v-model="execForm.externalOrderNo" placeholder="选填平台或供应商订单号" />
        </el-form-item>
        <el-form-item label="配送方式">
          <el-radio-group v-model="execForm.deliveryMethod">
            <el-radio-button value="EXPRESS">快递物流</el-radio-button>
            <el-radio-button value="SELF_DELIVERY">供应商送货上门</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <template v-if="execForm.deliveryMethod === 'EXPRESS'">
          <el-form-item label="快递公司">
            <el-select
              v-model="execForm.expressCompany"
              filterable
              allow-create
              default-first-option
              clearable
              placeholder="请选择或输入快递公司（自动同步配置）"
              style="width: 100%;"
              @change="(v) => onDictSelectChange('express_company_list', v)"
            >
              <el-option v-for="opt in expressCompanyOptions" :key="opt" :label="opt" :value="opt" />
            </el-select>
          </el-form-item>
          <el-form-item label="快递单号">
            <el-input v-model="execForm.trackingNo" placeholder="填写运单号（保存后推进为已发货，到货后点「确认到货」）" />
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="execVisible = false">取消</el-button>
        <el-button type="primary" :loading="execSaving" @click="submitExec">保存并更新</el-button>
      </template>
    </el-dialog>

    <!-- 采购确认到货弹窗（纯采购域：采购仅确认已到货推送仓库，实际到货数量由仓库管理员在「采购入库」清点输入确认） -->
    <el-dialog v-model="receiveVisible" :title="`采购确认到货 — ${receiveTarget?.number || ''}`" width="760px">
      <div v-loading="receiveLoading">
        <div style="font-size: 12px; color: #52525b; background: #fafafa; border: 1px solid #ececee; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px;">
          确认到货后将自动生成待审核入库单推送给仓储。<b>实际到货数量、入库仓库与上架货架位由仓库管理员在「仓库管理 → 入库管理」现场清点确认上架</b>，此处仅展示订单待收参考数。
        </div>
        <div style="display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 12px;">
          <el-input v-model="receiveForm.tracking_no" placeholder="本批实到快递单号（选填）" style="width: 260px;" />
          <el-input v-model="receiveForm.remark" placeholder="到货备注（选填）" style="flex: 1;" />
        </div>

        <el-table :data="receiveItems" size="small" style="margin-bottom: 12px;">
          <el-table-column prop="material_name" label="物料名称" min-width="140" />
          <el-table-column prop="standard" label="规格" min-width="130" show-overflow-tooltip />
          <el-table-column prop="ordered_qty" label="下单数" width="85" align="right" />
          <el-table-column prop="received_qty" label="已入库" width="85" align="right" />
          <el-table-column label="待清点入库（仓管核对）" width="165" align="right">
            <template #default="{ row }">
              <b class="tabular-nums">{{ row.receive_qty }}</b>
            </template>
          </el-table-column>
        </el-table>
      </div>
      <template #footer>
        <el-button @click="receiveVisible = false">取消</el-button>
        <el-button type="primary" :loading="receiveSaving" @click="submitReceive">确认到货并推送仓库入库</el-button>
      </template>
    </el-dialog>

    <!-- 批量确认到货弹窗 -->
    <el-dialog v-model="batchArrivalVisible" :title="`批量确认到货（${selectedArrivalRows.length} 单）`" width="700px">
      <div style="font-size: 12px; color: #52525b; background: #fafafa; border: 1px solid #ececee; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px;">
        将为以下 <b>{{ selectedArrivalRows.length }}</b> 张「已发货 / 部分入库」采购订单各生成一张待审核采购入库单推送给仓储。<b>实际到货数量、入库仓库与上架货架位由仓库管理员在「仓库管理 → 入库管理」现场清点确认上架</b>。
      </div>
      <div style="display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 12px;">
        <el-input v-model="batchArrivalForm.tracking_no" placeholder="统一实到快递单号（留空则沿用各单原运单号）" style="width: 290px;" />
        <el-input v-model="batchArrivalForm.remark" placeholder="批量到货备注（选填）" style="flex: 1;" />
      </div>
      <el-table :data="selectedArrivalRows" size="small" max-height="280">
        <el-table-column prop="number" label="采购单号" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="materialsList" label="采购商品" min-width="180" show-overflow-tooltip />
        <el-table-column label="原运单号" width="135" show-overflow-tooltip>
          <template #default="{ row }"><span class="mono-code">{{ row.trackingNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="待收参考数" width="95" align="right">
          <template #default="{ row }">
            <b class="tabular-nums">{{ Math.round(Number(progressMap[row.number]?.remain_qty ?? row.materialCount ?? 0)) }}</b>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="batchArrivalVisible = false">取消</el-button>
        <el-button type="primary" :loading="batchArrivalSaving" @click="submitBatchArrival">确认批量到货并推送仓库</el-button>
      </template>
    </el-dialog>

    <AuditDecisionDialog
      v-model="auditVisible"
      :title="auditBatch ? `批量核准提财（${selectedAuditableIds.length} 单）` : '核准提财'"
      :subtitle="auditBatch ? '' : (auditTarget?.number || '')"
      :loading="auditSaving"
      @confirm="submitAudit"
    />

    <BillEditorDrawer
      v-model="editorVisible"
      bill-kind="PURCHASE_ORDER"
      :mode="editorMode"
      :record="editorRecord"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { apiHttp, erpHttp, fmtMoney } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'
import BillEditorDrawer from '@/components/BillEditorDrawer.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'
import PartnerSelect from '@/components/PartnerSelect.vue'

const route = useRoute()
const loading = ref(false)
const rows = ref([])
const supplierList = ref([])
const expressCompanyOptions = ref(['顺丰速运', '中通快递', '圆通速递', '申通快递', '韵达快递', '京东物流', '跨越速运', '德邦快递'])
const purchasePlatformOptions = ref(['立创商城', '1688', '淘宝', '京东', '华秋商城', '拼多多'])
const progressMap = ref({})
const selectedIds = ref([])
const selectedRows = ref([])
const selectedAuditableIds = computed(() =>
  selectedRows.value.filter((x) => isEditableStatus(x.orderStatus)).map((x) => x.id)
)
const selectedExecIds = computed(() =>
  selectedRows.value.filter((x) => isLogisticsStatus(x.orderStatus)).map((x) => x.id)
)
const selectedArrivalRows = computed(() =>
  selectedRows.value.filter((x) => !isRowInvalid(x) && isArrivalStatus(x))
)
const pagination = reactive({ page: 1, size: 20, total: 0 })

const STATUS_TABS = [
  { key: 'PENDING_AUDIT', label: '待采购审核' },
  { key: 'AUDIT_REJECTED', label: '采购驳回' },
  { key: 'PENDING_FINANCE', label: '待财务审核' },
  { key: 'FINANCE_REJECTED', label: '财务驳回' },
  { key: 'WAIT_PURCHASE', label: '待采购' },
  { key: 'PURCHASING', label: '采购中' },
  { key: 'SHIPPED', label: '已发货' },
  { key: 'ARRIVED_PENDING_IN', label: '已到货待入库' },
  { key: 'PARTIAL_IN', label: '部分入库' },
  { key: 'COMPLETED_IN', label: '已入库' },
  { key: 'ALL', label: '全部订单' }
]
const activeStatusTab = ref('PENDING_AUDIT')
const statusCounts = ref({})

const filters = reactive({
  number: '',
  linkApply: '',
  organId: '',
  materialParam: '',
  isValid: '0',
  dateRange: [],
  remark: ''
})

const detailVisible = ref(false)
const detailLoading = ref(false)
const detailTab = ref('items')
const activeRow = ref(null)
const detailItems = ref([])
const detailInbounds = ref([])

const auditVisible = ref(false)
const auditBatch = ref(false)
const auditSaving = ref(false)
const auditTarget = ref(null)

const execVisible = ref(false)
const execBatch = ref(false)
const execSaving = ref(false)
const execTarget = ref(null)
const execForm = reactive({
  organId: undefined,
  purchaseChannel: 'SUPPLIER',
  purchasePlatform: '',
  externalOrderNo: '',
  deliveryMethod: 'EXPRESS',
  expressCompany: '',
  trackingNo: ''
})

const receiveVisible = ref(false)
const receiveLoading = ref(false)
const receiveSaving = ref(false)
const receiveTarget = ref(null)
const receiveItems = ref([])
const receiveForm = reactive({ depot_id: undefined, auto_approve: true, tracking_no: '', remark: '' })

const editorVisible = ref(false)
const editorMode = ref('add')
const editorRecord = ref(null)

function isEditableStatus(os) {
  return ['PENDING_AUDIT', 'AUDIT_REJECTED', 'FINANCE_REJECTED'].includes(String(os || 'PENDING_AUDIT'))
}
function isLogisticsStatus(os) {
  return ['WAIT_PURCHASE', 'PURCHASING', 'SHIPPED', 'PARTIAL_IN'].includes(String(os || ''))
}
function isArrivalStatus(row) {
  return ['SHIPPED', 'PARTIAL_IN'].includes(String(row?.orderStatus || '')) && !row?.pendingInBillNo
}

function orderStatusLabel(row) {
  if (row?.pendingInBillNo && row?.orderStatus !== 'COMPLETED_IN') return '已到货待入库'
  return {
    PENDING_AUDIT: '待采购审核',
    AUDIT_REJECTED: '采购驳回',
    PENDING_FINANCE: '待财务审核',
    FINANCE_REJECTED: '财务驳回',
    WAIT_PURCHASE: '待采购',
    PURCHASING: '采购中',
    SHIPPED: '已发货',
    PARTIAL_IN: '部分入库',
    COMPLETED_IN: '已入库'
  }[String(row?.orderStatus || 'PENDING_AUDIT')] || String(row?.orderStatus || '待采购审核')
}

function orderStatusDot(row) {
  const os = String(row?.orderStatus || 'PENDING_AUDIT')
  if (os === 'COMPLETED_IN') return 'ok'
  if (os === 'AUDIT_REJECTED' || os === 'FINANCE_REJECTED') return 'danger'
  return 'warn'
}

function nextStepHint(row) {
  if (isRowInvalid(row)) return '单据已失效'
  const os = String(row?.orderStatus || 'PENDING_AUDIT')
  if (os === 'PENDING_AUDIT' || os === 'AUDIT_REJECTED') return '点击「核准提财」提交财务审核'
  if (os === 'PENDING_FINANCE') return '等待财务在「应付与供应商付款」审核'
  if (os === 'FINANCE_REJECTED') return '财务已驳回，请核对修改后重新「核准提财」'
  if (os === 'COMPLETED_IN') return '已全部入库结案'
  if (row.pendingInBillNo) return `等待仓库管理员在「仓库管理 → 入库管理」清点上架（${row.pendingInBillNo}）`
  if (os === 'WAIT_PURCHASE' || os === 'PURCHASING') return '点击「采购/物流」登记运单号或供应商送货上门'
  if (os === 'SHIPPED' || os === 'PARTIAL_IN') return '货物到达后点击「确认到货」推送仓库清点入库'
  return '按流程继续推进'
}

function onSelectionChange(sel) {
  const valid = (sel || []).filter((x) => !isRowInvalid(x))
  selectedRows.value = valid
  selectedIds.value = valid.map((x) => x.id)
}

function openEditor(mode, row = null) {
  editorMode.value = mode
  editorRecord.value = row
  editorVisible.value = true
}

function onStatusTabChange() {
  pagination.page = 1
  loadList()
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { number: '', linkApply: '', organId: '', materialParam: '', isValid: '0', dateRange: [], remark: '' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const search = {
      number: filters.number || '',
      linkApply: filters.linkApply || '',
      organId: filters.organId || '',
      materialParam: filters.materialParam || '',
      execStatus: activeStatusTab.value === 'ALL' ? '' : activeStatusTab.value,
      isValid: filters.isValid,
      remark: filters.remark || '',
      dateField: 'createTime',
      beginTime: filters.dateRange?.[0] || '',
      endTime: filters.dateRange?.[1] || ''
    }
    const res = await apiHttp.get('/erp-v2/orders/purchase-order/list', {
      params: { currentPage: pagination.page, pageSize: pagination.size, search: JSON.stringify(search) }
    })
    const data = res?.data || res || {}
    rows.value = data?.rows || []
    pagination.total = Number(data?.total || rows.value.length)
    if (data?.statusCounts) statusCounts.value = data.statusCounts
    const poNos = rows.value.map((r) => r.number).filter(Boolean)
    if (poNos.length) {
      apiHttp.post('/erp-v2/purchase-orders/progress-batch', { po_nos: poNos }).then((p) => {
        progressMap.value = p?.progress || {}
      }).catch(() => {})
    }
    window.dispatchEvent(new Event('cs-finance-updated'))
  } catch (e) {
    ElMessage.error(e.message || '加载采购订单失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeRow.value = row
  detailTab.value = 'items'
  detailVisible.value = true
  detailLoading.value = true
  detailInbounds.value = []
  try {
    const res = await apiHttp.get('/erp-v2/orders/purchase-order/items', { params: { headerId: row.id, isReadOnly: '1' } })
    const payload = res?.data || res || {}
    detailItems.value = payload.rows || []
    detailInbounds.value = payload.inbounds || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

function openSingleAudit(row) {
  auditBatch.value = false
  auditTarget.value = row
  auditVisible.value = true
}

function openBatchAudit() {
  auditBatch.value = true
  auditTarget.value = null
  auditVisible.value = true
}

async function submitAudit({ status, auditRemark }) {
  const ids = auditBatch.value ? selectedAuditableIds.value.join(',') : String(auditTarget.value?.id || '')
  if (!ids) return ElMessage.warning('没有可核准提财的未审核采购订单')
  auditSaving.value = true
  try {
    const res = await apiHttp.post('/erp-v2/orders/purchase-order/audit', { ids, status, auditRemark })
    if (res?.code && res.code !== 200) {
      throw new Error(res?.data?.message || res?.message || '审核失败')
    }
    ElMessage.success(status === '1' ? '已核准提财，推送至财务审核' : '采购订单已驳回')
    auditVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '审核失败')
  } finally {
    auditSaving.value = false
  }
}

function openSingleExec(row) {
  execBatch.value = false
  execTarget.value = row
  Object.assign(execForm, {
    organId: row.organId || undefined,
    purchaseChannel: row.purchaseChannel || 'SUPPLIER',
    purchasePlatform: row.purchasePlatform || '',
    externalOrderNo: row.externalOrderNo || '',
    deliveryMethod: row.deliveryMethod || 'EXPRESS',
    expressCompany: row.expressCompany || '',
    trackingNo: row.trackingNo || ''
  })
  execVisible.value = true
}

function openBatchExec() {
  execBatch.value = true
  execTarget.value = null
  Object.assign(execForm, {
    organId: undefined,
    purchaseChannel: 'SUPPLIER',
    purchasePlatform: '',
    externalOrderNo: '',
    deliveryMethod: 'EXPRESS',
    expressCompany: '',
    trackingNo: ''
  })
  execVisible.value = true
}

async function submitExec() {
  execSaving.value = true
  try {
    if (execBatch.value) {
      if (!selectedExecIds.value.length) return ElMessage.warning('没有可登记物流的财务已审订单')
      await apiHttp.post('/erp-v2/orders/purchase-order/batch-exec', {
        ids: selectedExecIds.value.join(','),
        ...execForm
      })
    } else {
      await apiHttp.post('/erp-v2/orders/purchase-order/exec', {
        id: execTarget.value.id,
        ...execForm
      })
    }
    ElMessage.success('采购与物流信息已更新')
    execVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '更新失败')
  } finally {
    execSaving.value = false
  }
}

async function openReceiveModal(row) {
  receiveTarget.value = row
  receiveVisible.value = true
  receiveLoading.value = true
  receiveForm.tracking_no = row.trackingNo || ''
  receiveForm.remark = ''
  try {
    const res = await apiHttp.get(`/erp-v2/purchase-orders/${encodeURIComponent(row.number)}/receiving`)
    receiveItems.value = (res?.items || []).map((it) => {
      const rem = Math.max(0, Math.round(Number(it.pending_qty ?? it.remain_qty ?? (Number(it.ordered_qty || 0) - Number(it.received_qty || 0)))))
      return {
        ...it,
        remain_qty: rem,
        receive_qty: rem
      }
    })
  } catch (e) {
    ElMessage.error(e.message || '加载到货进度失败')
  } finally {
    receiveLoading.value = false
  }
}

async function submitReceive() {
  const items = receiveItems.value
    .filter((x) => Number(x.receive_qty || 0) > 0)
    .map((x) => ({ material_id: x.material_id, receive_qty: Number(x.receive_qty) }))
  if (!items.length) return ElMessage.warning('请填写至少一项本次到货数量')
  receiveSaving.value = true
  try {
    const res = await apiHttp.post(`/erp-v2/purchase-orders/${encodeURIComponent(receiveTarget.value.number)}/partial-receive`, {
      depot_id: null,
      auto_approve: false,
      tracking_no: receiveForm.tracking_no,
      remark: receiveForm.remark || `采购确认到货（${receiveTarget.value.number}）`,
      items
    })
    ElMessage.success(`已确认到货，生成待审入库单 ${res?.created_in_bill_no || ''}，等待仓库管理员入库上架`)
    receiveVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '确认到货失败')
  } finally {
    receiveSaving.value = false
  }
}

const batchArrivalVisible = ref(false)
const batchArrivalSaving = ref(false)
const batchArrivalForm = reactive({ tracking_no: '', remark: '' })

function openBatchArrival() {
  if (!selectedArrivalRows.value.length) return ElMessage.warning('请先勾选「已发货 / 部分入库」且无待审入库单的采购订单')
  batchArrivalForm.tracking_no = ''
  batchArrivalForm.remark = ''
  batchArrivalVisible.value = true
}

async function submitBatchArrival() {
  const poNos = selectedArrivalRows.value.map((x) => x.number).filter(Boolean)
  if (!poNos.length) return ElMessage.warning('没有可批量确认到货的采购订单')
  batchArrivalSaving.value = true
  try {
    const res = await apiHttp.post('/erp-v2/purchase-orders/batch-confirm-arrival', {
      po_nos: poNos,
      tracking_no: batchArrivalForm.tracking_no,
      remark: batchArrivalForm.remark
    })
    const okCnt = Number(res?.succeeded_count || 0)
    const failCnt = Number(res?.failed_count || 0)
    if (failCnt > 0) {
      const firstErr = res?.failed?.[0]
      ElMessage.warning(`已确认到货 ${okCnt} 单，跳过 ${failCnt} 单（如 ${firstErr?.po_no}: ${firstErr?.reason}）`)
    } else {
      ElMessage.success(`已批量确认到货 ${okCnt} 单，待审入库单已推送至仓储`)
    }
    batchArrivalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '批量确认到货失败')
  } finally {
    batchArrivalSaving.value = false
  }
}

async function invalidateRow(row) {
  try {
    await apiHttp.delete('/erp-v2/orders/purchase-order/delete', { params: { id: row.id } })
    ElMessage.success('采购订单已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

async function loadPurchaseDicts() {
  erpHttp.get('/platformConfig/getInfoByKey', { params: { platformKey: 'express_company_list' } }).then((res) => {
    const val = res?.data?.platformValue
    if (val) expressCompanyOptions.value = String(val).split(',').map((s) => s.trim()).filter(Boolean)
  }).catch(() => {})
  erpHttp.get('/platformConfig/getInfoByKey', { params: { platformKey: 'purchase_platform_list' } }).then((res) => {
    const val = res?.data?.platformValue
    if (val) purchasePlatformOptions.value = String(val).split(',').map((s) => s.trim()).filter(Boolean)
  }).catch(() => {})
}

function onDictSelectChange(key, rawVal) {
  const val = String(rawVal || '').trim()
  if (!val) return
  const listRef = key === 'purchase_platform_list' ? purchasePlatformOptions : expressCompanyOptions
  if (listRef.value.includes(val)) return
  const nextList = [...listRef.value, val]
  listRef.value = nextList
  erpHttp.post('/platformConfig/updatePlatformConfigByKey', {
    platformKey: key,
    platformValue: nextList.join(',')
  }).catch(() => {})
}

onMounted(() => {
  if (route.query?.linkApply) filters.linkApply = String(route.query.linkApply)
  if (route.query?.number) filters.number = String(route.query.number)
  apiHttp.get('/erp-bom/suppliers').then((r) => { supplierList.value = r?.items || [] }).catch(() => {})
  loadPurchaseDicts()
  loadList()
})
</script>
