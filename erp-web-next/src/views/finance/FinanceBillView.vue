<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <div style="display: flex; align-items: center; gap: 8px;">
          <h2 class="page-title">{{ cfg.title }}</h2>
          <el-popover v-if="mode === 'MONEY_OUT'" placement="bottom-start" width="500" trigger="hover">
            <template #reference>
              <span class="mono-tag" style="cursor: help;">流程说明 ?</span>
            </template>
            <div style="font-size: 12px; line-height: 1.7; color: #27272a;">
              <div style="font-weight: 600; margin-bottom: 6px;">财务审核与应付核销状态流转</div>
              <div><b>① 接收采购提财</b>：仅承接采购已「核准提财」的订单进入待财务审核队列</div>
              <div><b>② 先款后货 (PREPAY)</b>：财务选账户点「财务审核」→ 自动生成 FK 付款单扣款并放行采购发货</div>
              <div><b>③ 货到/月结 (CREDIT)</b>：财务点「财务审核」审批挂账 → 放行发货入库，入库后再按入库应付月结核销</div>
              <div><b>④ 财务驳回</b>：必填驳回原因 → 自动退回采购订单修改重提</div>
            </div>
          </el-popover>
        </div>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <div class="filter-right">
        <ValiditySelect v-model="filters.isValid" @change="loadData" />
        <el-button v-if="isExpenseMode" @click="openCatModal">科目维护</el-button>
        <el-button v-if="isExpenseMode" type="primary" @click="openExpenseModal">+ 记一笔费用 / 收入</el-button>
        <el-button v-if="mode === 'MONEY_IN'" type="primary" :disabled="selectedPending.length === 0" @click="openSettleModal(selectedPending)">
          合并收款核销 ({{ selectedPending.length }})
        </el-button>
        <el-button v-if="mode === 'MONEY_OUT'" v-perm="['0704', '2']" :disabled="selectedFinanceAuditPos.length === 0" @click="openFinAuditModal(selectedFinanceAuditPos)">
          批量财务审核 ({{ selectedFinanceAuditPos.length }})
        </el-button>
        <el-button v-if="mode === 'MONEY_OUT'" v-perm="['0704', '1']" type="primary" :disabled="selectedPending.length === 0" @click="openSettleModal(selectedPending)">
          合并付款核销 ({{ selectedPending.length }})
        </el-button>
        <el-button @click="loadData">刷新</el-button>
      </div>
    </div>

    <!-- ===== 1. 客户收款 / 应收账款 (MONEY_IN) ===== -->
    <template v-if="mode === 'MONEY_IN'">
      <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
        <div class="filter-bar" style="justify-content: space-between; flex-wrap: wrap; gap: 10px;">
          <div style="display: flex; gap: 8px; flex-wrap: wrap;">
            <el-select v-model="filters.partnerId" placeholder="按客户筛选" filterable clearable style="width: 170px;" @change="loadData">
              <el-option v-for="c in arSummary.byCustomer" :key="c.customer_id" :label="`${c.customer_name} (待收 ¥${fmtMoney(c.remain_amount, 2)})`" :value="c.customer_id" />
            </el-select>
            <el-input v-model="filters.q" placeholder="搜单号 / 客户 / 备注" clearable style="width: 210px;" @keyup.enter="loadData" @clear="loadData" />
            <el-button type="primary" @click="loadData">查询</el-button>
          </div>
          <div style="font-size: 13px; color: #52525b;">
            待收应收总额 <b class="tabular-nums" style="color: #18181b;">¥{{ fmtMoney(arSummary.total_pending, 2) }}</b>（{{ arSummary.pending_count }} 笔）
            · 已累计实收 <b class="tabular-nums">¥{{ fmtMoney(arSummary.total_received, 2) }}</b>
          </div>
        </div>
      </div>

      <div class="surface-card">
        <el-tabs v-model="activeTab">
          <el-tab-pane :label="`待收款 / 应收账款 (${arPending.length})`" name="pending">
            <el-table :data="arPending" v-loading="loading" empty-text="暂无待收应收单据" @selection-change="(s) => (selectedPending = s || [])">
              <el-table-column type="selection" width="42" />
              <el-table-column prop="bill_no" label="销售出库单号" width="165">
                <template #default="{ row }"><span class="mono-code">{{ row.bill_no }}</span></template>
              </el-table-column>
              <el-table-column prop="customer_name" label="客户" width="130" show-overflow-tooltip />
              <el-table-column prop="link_number" label="关联销售订单" width="155">
                <template #default="{ row }"><span class="mono-code">{{ row.link_number || '-' }}</span></template>
              </el-table-column>
              <el-table-column prop="bill_time" label="出库时间" width="150" />
              <el-table-column label="应收总额" width="105" align="right"><template #default="{ row }">¥{{ fmtMoney(row.need_amount, 2) }}</template></el-table-column>
              <el-table-column label="已收金额" width="105" align="right"><template #default="{ row }">¥{{ fmtMoney(row.paid_amount, 2) }}</template></el-table-column>
              <el-table-column label="待收欠款" width="110" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.remain_amount, 2) }}</b></template></el-table-column>
              <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip />
              <el-table-column label="操作" width="105" align="center" fixed="right">
                <template #default="{ row }"><el-button link @click="openSettleModal([row])">收款核销</el-button></template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`收款流水记录 (${arRecords.length})`" name="records">
            <el-table :data="arRecords" v-loading="loading" empty-text="暂无收款流水">
              <el-table-column prop="bill_no" label="收款单号" width="165"><template #default="{ row }"><span class="mono-code">{{ row.bill_no }}</span></template></el-table-column>
              <el-table-column prop="customer_name" label="客户" width="130" />
              <el-table-column prop="account_name" label="收款账户" width="120" />
              <el-table-column prop="source" label="收款来源" width="110" />
              <el-table-column prop="linked_bills" label="核销单据" min-width="155" show-overflow-tooltip />
              <el-table-column label="实收金额" width="110" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.amount, 2) }}</b></template></el-table-column>
              <el-table-column label="状态" width="105" align="center">
                <template #default="{ row }">
                  <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
                  <span v-else class="status-pill"><span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />{{ statusLabel(row.status) }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="bill_time" label="收款时间" width="150" />
              <el-table-column label="操作" width="135" align="center" fixed="right">
                <template #default="{ row }">
                  <template v-if="!isRowInvalid(row)">
                    <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openAudit(row)">审核</el-button>
                    <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该收款单置为失效吗？" @confirm="invalidateAccountHead(row.id)">
                      <template #reference><el-button link type="danger">失效</el-button></template>
                    </el-popconfirm>
                  </template>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </div>
    </template>

    <!-- ===== 2. 供应商付款 / 应付账款 + 委外加工费 + 请购单查询 (MONEY_OUT) ===== -->
    <template v-else-if="mode === 'MONEY_OUT'">
      <div v-if="pendingFinAuditPos.length > 0" class="surface-card" style="margin-bottom: 12px; padding: 11px 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px; border-left: 3px solid #18181b; background: #fafafa;">
        <div style="font-size: 13px; color: #27272a;">
          <b>待财务审核提醒：</b>当前有 <b class="tabular-nums">{{ pendingFinAuditPos.length }}</b> 笔采购已审订单等待财务审核（合计 <b class="tabular-nums">¥{{ fmtMoney(pendingFinAuditAmount) }}</b>），财务审核通过后采购方可确认到货。
        </div>
        <div style="display: flex; gap: 8px;">
          <el-button size="small" :type="onlyPendingFinAudit ? 'primary' : 'default'" @click="onlyPendingFinAudit = !onlyPendingFinAudit">
            {{ onlyPendingFinAudit ? '已筛选：仅看待财务审核' : '仅看待财务审核' }}
          </el-button>
        </div>
      </div>

      <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
        <div class="filter-bar" style="justify-content: space-between; flex-wrap: wrap; gap: 10px;">
          <div style="display: flex; gap: 8px; flex-wrap: wrap;">
            <el-select v-model="filters.partnerId" placeholder="按供应商筛选" filterable clearable style="width: 170px;" @change="loadData">
              <el-option v-for="s in apSummary.bySupplier" :key="s.supplier_id" :label="`${s.supplier_name} (待付 ¥${fmtMoney(s.remain_amount)})`" :value="s.supplier_id" />
            </el-select>
            <el-select v-model="filters.settlementType" placeholder="全部结算方式" clearable style="width: 132px;" @change="loadData">
              <el-option label="全部结算方式" value="" />
              <el-option label="先款后货" value="PREPAY" />
              <el-option label="货到/月结" value="CREDIT" />
            </el-select>
            <el-input v-model="filters.applyNo" placeholder="请购单号 (QGD...)" clearable style="width: 165px;" @keyup.enter="loadData" @clear="loadData" />
            <el-input v-model="filters.q" placeholder="搜单号 / 供应商 / 物料" clearable style="width: 195px;" @keyup.enter="loadData" @clear="loadData" />
            <el-button type="primary" @click="loadData">查询</el-button>
          </div>
          <div style="font-size: 13px; color: #52525b;">
            采购待付总额 <b class="tabular-nums" style="color: #18181b;">¥{{ fmtMoney(apSummary.total_pending) }}</b>（{{ apSummary.pending_count }} 笔）
            · 已累计实付 <b class="tabular-nums">¥{{ fmtMoney(apSummary.total_paid) }}</b>
          </div>
        </div>
      </div>

      <div class="surface-card">
        <el-tabs v-model="activeTab">
          <el-tab-pane :label="`采购待付款 / 财务审核 (${displayedApPending.length})`" name="pending">
            <el-table :data="displayedApPending" v-loading="loading" empty-text="暂无待付或待财务审核单据" @selection-change="(s) => (selectedPending = s || [])">
              <el-table-column type="selection" width="42" />
              <el-table-column prop="bill_no" label="应付单据号" width="160"><template #default="{ row }"><span class="mono-code">{{ row.bill_no }}</span></template></el-table-column>
              <el-table-column label="请购单号" width="150"><template #default="{ row }"><span class="mono-code">{{ row.apply_no || '-' }}</span></template></el-table-column>
              <el-table-column label="应付 / 审核状态" width="168" align="center">
                <template #default="{ row }"><span class="mono-tag">{{ row.bill_type || (row.kind === 'PURCHASE_ORDER' ? '采购订单应付' : '采购入库应付') }}</span></template>
              </el-table-column>
              <el-table-column prop="supplier_name" label="供应商" width="125" show-overflow-tooltip />
              <el-table-column prop="materials_summary" label="采购物料" min-width="165" show-overflow-tooltip />
              <el-table-column prop="bill_time" label="单据时间" width="145" />
              <el-table-column label="应付总额" width="120" align="right"><template #default="{ row }">¥{{ fmtMoney(row.need_amount) }}</template></el-table-column>
              <el-table-column label="已付金额" width="120" align="right"><template #default="{ row }">¥{{ fmtMoney(row.paid_amount) }}</template></el-table-column>
              <el-table-column label="待付欠款" width="122" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.remain_amount) }}</b></template></el-table-column>
              <el-table-column label="操作" width="135" align="center" fixed="right">
                <template #default="{ row }">
                  <el-button v-if="row.kind === 'PURCHASE_ORDER' && Number(row.finance_status) === 0" v-perm="['0704', '2']" link type="primary" @click="openFinAuditModal([row])">财务审核</el-button>
                  <el-button v-else v-perm="['0704', '1']" link @click="openSettleModal([row])">付款核销</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`请购单查询 (${apApplies.length})`" name="applies">
            <el-table :data="apApplies" v-loading="loading" empty-text="暂无请购单记录">
              <el-table-column prop="apply_no" label="请购单号" width="165"><template #default="{ row }"><span class="mono-code">{{ row.apply_no }}</span></template></el-table-column>
              <el-table-column label="请购金额" width="125" align="right"><template #default="{ row }">¥{{ fmtMoney(row.apply_amount) }}</template></el-table-column>
              <el-table-column label="拆分采购单" width="105" align="center">
                <template #default="{ row }">
                  <el-button link @click="openApplyDetail(row.apply_no)">{{ row.po_count }} 单</el-button>
                </template>
              </el-table-column>
              <el-table-column label="采购已审 / 财务已审" width="145" align="center">
                <template #default="{ row }">{{ row.po_audited_count }} / <b>{{ row.po_fin_approved_count }}</b></template>
              </el-table-column>
              <el-table-column label="累计已付" width="125" align="right"><template #default="{ row }">¥{{ fmtMoney(row.po_paid_amount) }}</template></el-table-column>
              <el-table-column label="待付金额" width="125" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.po_remain_amount) }}</b></template></el-table-column>
              <el-table-column prop="create_user" label="请购人" width="95" />
              <el-table-column prop="create_time" label="创建时间" width="150" />
              <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
              <el-table-column label="操作" width="190" align="center" fixed="right">
                <template #default="{ row }">
                  <el-button link @click="openApplyDetail(row.apply_no)">采购明细</el-button>
                  <el-button v-if="Number(row.po_remain_amount || 0) > 0" link @click="filterByApplyNo(row.apply_no, 'pending')">查看待审/应付</el-button>
                  <el-button v-else link @click="filterByApplyNo(row.apply_no, 'records')">查看付款流水</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`委外贴片加工费结算 (${apOutsource.length})`" name="outsource">
            <el-table :data="apOutsource" v-loading="loading" empty-text="暂无委外加工单">
              <el-table-column prop="wo_no" label="委外加工单号" width="165"><template #default="{ row }"><span class="mono-code">{{ row.wo_no }}</span></template></el-table-column>
              <el-table-column prop="supplier_name" label="贴片加工厂" width="140" />
              <el-table-column prop="bom_name" label="关联 BOM" min-width="150" show-overflow-tooltip />
              <el-table-column label="完工 / 计划" width="115" align="right"><template #default="{ row }">{{ row.completed_qty || 0 }} / {{ row.plan_qty || 0 }} 套</template></el-table-column>
              <el-table-column label="应付加工费" width="122" align="right"><template #default="{ row }">¥{{ fmtMoney(row.payable_fee || 0) }}</template></el-table-column>
              <el-table-column label="累计已结" width="122" align="right"><template #default="{ row }">¥{{ fmtMoney(row.paid_fee || 0) }}</template></el-table-column>
              <el-table-column label="待付加工费" width="125" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.remain_fee || 0) }}</b></template></el-table-column>
              <el-table-column prop="create_time" label="创建时间" width="150" />
              <el-table-column label="操作" width="135" align="center" fixed="right">
                <template #default="{ row }"><el-button link @click="openWoFeeModal(row)">登记加工费付款</el-button></template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`付款流水记录 (${apRecords.length})`" name="records">
            <el-table :data="apRecords" v-loading="loading" empty-text="暂无付款流水">
              <el-table-column prop="bill_no" label="付款单号" width="165"><template #default="{ row }"><span class="mono-code">{{ row.bill_no }}</span></template></el-table-column>
              <el-table-column prop="supplier_name" label="供应商" width="130" />
              <el-table-column prop="account_name" label="付款账户" width="120" />
              <el-table-column prop="linked_bills" label="核销单据" min-width="155" show-overflow-tooltip />
              <el-table-column label="实付金额" width="125" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.amount) }}</b></template></el-table-column>
              <el-table-column label="状态" width="105" align="center">
                <template #default="{ row }">
                  <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
                  <span v-else class="status-pill"><span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />{{ statusLabel(row.status) }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="bill_time" label="付款时间" width="150" />
              <el-table-column label="操作" width="135" align="center" fixed="right">
                <template #default="{ row }">
                  <template v-if="!isRowInvalid(row)">
                    <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openAudit(row)">审核</el-button>
                    <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该付款单置为失效吗？" @confirm="invalidateAccountHead(row.id)">
                      <template #reference><el-button link type="danger">失效</el-button></template>
                    </el-popconfirm>
                  </template>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </div>
    </template>

    <!-- ===== 3. 费用支出 / 其它收入 / 其它财务单据 ===== -->
    <template v-else>
      <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
        <div class="filter-bar" style="justify-content: space-between; flex-wrap: wrap; gap: 10px;">
          <div style="display: flex; gap: 8px; flex-wrap: wrap;">
            <el-select v-if="isExpenseMode" v-model="filters.bizType" placeholder="全部类型" clearable style="width: 125px;" @change="loadData">
              <el-option label="全部类型" value="" />
              <el-option label="费用支出" value="支出" />
              <el-option label="其它收入" value="收入" />
            </el-select>
            <el-input v-model="filters.q" placeholder="搜单号 / 账户 / 备注" clearable style="width: 210px;" @keyup.enter="loadData" @clear="loadData" />
            <el-button type="primary" @click="loadData">查询</el-button>
          </div>
          <div v-if="isExpenseMode" style="font-size: 13px; color: #52525b;">
            已审支出 <b class="tabular-nums">-¥{{ fmtMoney(expSummary.total_expense, 2) }}</b>
            · 已审收入 <b class="tabular-nums">+¥{{ fmtMoney(expSummary.total_income, 2) }}</b>
          </div>
        </div>
      </div>

      <div class="surface-card">
        <el-table :data="expenseRows" v-loading="loading" empty-text="暂无财务单据">
          <el-table-column prop="bill_no" label="单据编号" width="165"><template #default="{ row }"><span class="mono-code">{{ row.bill_no || row.billNo }}</span></template></el-table-column>
          <el-table-column label="类型" width="95" align="center"><template #default="{ row }"><span class="mono-tag">{{ row.type }}</span></template></el-table-column>
          <el-table-column prop="category_name" label="收支科目" width="130" show-overflow-tooltip />
          <el-table-column prop="account_name" label="结算账户" width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.account_name || row.accountName || '-' }}</template>
          </el-table-column>
          <el-table-column label="金额" width="115" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(Math.abs(row.amount ?? row.totalPrice ?? 0), 2) }}</b></template></el-table-column>
          <el-table-column label="状态" width="108" align="center">
            <template #default="{ row }">
              <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
              <span v-else class="status-pill"><span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />{{ statusLabel(row.status) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="150" show-overflow-tooltip />
          <el-table-column label="单据时间" width="150"><template #default="{ row }">{{ row.bill_time || row.billTimeStr || '-' }}</template></el-table-column>
          <el-table-column label="操作" width="140" align="center" fixed="right">
            <template #default="{ row }">
              <template v-if="!isRowInvalid(row)">
                <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openAudit(row)">审核</el-button>
                <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该单据置为失效吗？" @confirm="invalidateAccountHead(row.id)">
                  <template #reference><el-button link type="danger">失效</el-button></template>
                </el-popconfirm>
              </template>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </template>

    <!-- 财务审核采购订单弹窗（DDD Stage 2） -->
    <el-dialog v-model="finAuditVisible" :title="`财务审核采购订单（共 ${finAuditItems.length} 笔）`" width="680px">
      <el-form label-width="95px">
        <el-form-item label="审核结论">
          <el-radio-group v-model="finAuditForm.action">
            <el-radio-button value="APPROVE">财务审核通过</el-radio-button>
            <el-radio-button value="REJECT">财务驳回</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="finAuditForm.action === 'APPROVE' && finAuditNeedAccount" label="付款账户" required>
          <el-select v-model="finAuditForm.account_id" style="width: 100%;">
            <el-option v-for="a in accountList" :key="a.id" :label="`${a.name} (余额 ¥${fmtMoney(a.current_balance)})`" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-table :data="finAuditItems" size="small" max-height="240" style="margin-bottom: 12px;">
          <el-table-column prop="bill_no" label="采购单号" width="155" />
          <el-table-column prop="apply_no" label="请购单号" width="145" />
          <el-table-column label="结算方式" width="100" align="center">
            <template #default="{ row }"><span class="mono-tag">{{ row.settlement_type === 'CREDIT' ? '货到/月结' : '先款后货' }}</span></template>
          </el-table-column>
          <el-table-column label="待付金额" width="125" align="right"><template #default="{ row }"><b>¥{{ fmtMoney(row.remain_amount) }}</b></template></el-table-column>
        </el-table>
        <el-form-item :label="finAuditForm.action === 'REJECT' ? '驳回原因 *' : '审核备注'">
          <el-input v-model="finAuditForm.remark" type="textarea" :rows="2" placeholder="选填（驳回时必填）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="finAuditVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitFinAudit">
          {{ finAuditForm.action === 'REJECT' ? '确认驳回' : (finAuditNeedAccount ? '确认审核并付款' : '确认审核挂账') }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 收款 / 付款核销弹窗 -->
    <el-dialog v-model="settleVisible" :title="mode === 'MONEY_IN' ? '客户收款核销' : '供应商付款核销'" width="680px">
      <el-form label-width="90px">
        <el-form-item :label="mode === 'MONEY_IN' ? '收款账户' : '付款账户'" required>
          <el-select v-model="settleForm.account_id" style="width: 100%;">
            <el-option v-for="a in accountList" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-table :data="settleForm.items" size="small" style="margin-bottom: 12px;">
          <el-table-column prop="bill_no" label="单据号" width="160" />
          <el-table-column label="待核销欠款" width="110" align="right"><template #default="{ row }">¥{{ fmtMoney(row.remain_amount, 2) }}</template></el-table-column>
          <el-table-column label="本次核销金额" width="140">
            <template #default="{ row }">
              <el-input-number v-model="row.settle_amount" :min="0.000001" :max="Number(row.remain_amount || 0)" :precision="6" :controls="false" size="small" style="width: 100%;" />
            </template>
          </el-table-column>
        </el-table>
        <el-form-item label="备注"><el-input v-model="settleForm.remark" placeholder="选填" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="settleVisible = false">取消</el-button>
        <el-button :loading="saving" @click="submitSettle(false)">保存（待审核）</el-button>
        <el-button type="primary" :loading="saving" @click="submitSettle(true)">保存并审核入账</el-button>
      </template>
    </el-dialog>

    <!-- 委外加工费付款弹窗 -->
    <el-dialog v-model="woFeeVisible" :title="`登记委外加工费付款 — ${woFeeTarget?.wo_no || ''}`" width="460px">
      <el-form label-width="95px">
        <el-form-item label="付款账户" required>
          <el-select v-model="woFeeForm.account_id" style="width: 100%;">
            <el-option v-for="a in accountList" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="本次加工费" required>
          <el-input-number v-model="woFeeForm.outsource_fee" :min="0.000001" :precision="6" :controls="false" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="woFeeForm.remark" placeholder="选填" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="woFeeVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitWoFee">保存并审核付款</el-button>
      </template>
    </el-dialog>

    <!-- 记一笔费用支出 / 其它收入 -->
    <el-dialog v-model="expModalVisible" title="记一笔费用支出 / 其它收入" width="480px">
      <el-form label-width="90px">
        <el-form-item label="收支类型" required>
          <el-radio-group v-model="expForm.type">
            <el-radio-button value="支出">费用支出</el-radio-button>
            <el-radio-button value="收入">其它收入</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="收支科目" required>
          <el-select v-model="expForm.in_out_item_id" style="width: 100%;">
            <el-option v-for="c in categoryList" :key="c.id" :label="`${c.name} (${c.type})`" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="资金账户" required>
          <el-select v-model="expForm.account_id" style="width: 100%;">
            <el-option v-for="a in accountList" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="金额" required>
          <el-input-number v-model="expForm.amount" :min="0.000001" :precision="6" :controls="false" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="expForm.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="expModalVisible = false">取消</el-button>
        <el-button :loading="saving" @click="submitExpense(false)">保存（待审核）</el-button>
        <el-button type="primary" :loading="saving" @click="submitExpense(true)">保存并审核入账</el-button>
      </template>
    </el-dialog>

    <!-- 收支科目维护 -->
    <el-dialog v-model="catVisible" title="收支科目维护" width="520px">
      <div style="display: flex; gap: 8px; margin-bottom: 12px;">
        <el-input v-model="newCat.name" placeholder="新增科目名称（如 运费 / 房租水电）" />
        <el-select v-model="newCat.type" style="width: 110px;">
          <el-option label="支出" value="支出" />
          <el-option label="收入" value="收入" />
        </el-select>
        <el-button type="primary" @click="addCategory">添加</el-button>
      </div>
      <el-table :data="categoryList" size="small" max-height="280">
        <el-table-column prop="name" label="科目名称" />
        <el-table-column prop="type" label="类型" width="85" align="center" />
        <el-table-column label="操作" width="75" align="center">
          <template #default="{ row }">
            <el-button link type="danger" @click="deleteCategory(row.id)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <AuditDecisionDialog
      v-model="auditVisible"
      title="审核财务单据"
      :subtitle="auditTarget?.bill_no || auditTarget?.billNo || ''"
      :loading="saving"
      @confirm="submitAudit"
    />

    <!-- 请购单采购明细与付款流水抽屉 -->
    <el-drawer
      v-model="applyDetailVisible"
      :title="applyDetailData?.apply ? `请购单采购明细与付款流水 — ${applyDetailData.apply.apply_no}` : '请购单采购明细与付款流水'"
      size="74%"
    >
      <div v-loading="applyDetailLoading">
        <template v-if="applyDetailData?.apply">
          <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 16px; padding: 12px 14px; border: 1px solid var(--cs-border); border-radius: 6px;">
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">拆分采购单数</div>
              <div class="mono-code" style="font-size: 18px; font-weight: 600; margin-top: 2px;">{{ applyDetailData.apply.po_count }} 单</div>
            </div>
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">采购总额</div>
              <div class="mono-code" style="font-size: 15px; font-weight: 600; margin-top: 4px;">¥{{ fmtMoney(applyDetailData.apply.po_total_amount) }}</div>
            </div>
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">累计已付</div>
              <div class="mono-code" style="font-size: 15px; font-weight: 600; margin-top: 4px;">¥{{ fmtMoney(applyDetailData.apply.po_paid_amount) }}</div>
            </div>
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">待付金额</div>
              <div class="mono-code" style="font-size: 15px; font-weight: 700; margin-top: 4px;">¥{{ fmtMoney(applyDetailData.apply.po_remain_amount) }}</div>
            </div>
          </div>

          <div style="font-size: 13px; font-weight: 600; margin: 10px 0 8px;">
            拆分采购订单明细（{{ (applyDetailData.purchase_orders || []).length }} 单）
          </div>
          <el-table :data="applyDetailData.purchase_orders || []" size="small" border max-height="340" empty-text="暂无拆分采购订单">
            <el-table-column prop="po_no" label="采购单号" width="155">
              <template #default="{ row }"><span class="mono-code">{{ row.po_no }}</span></template>
            </el-table-column>
            <el-table-column prop="supplier_name" label="供应商" width="120" show-overflow-tooltip />
            <el-table-column prop="materials_summary" label="采购物料 / 规格 / 数量" min-width="200" show-overflow-tooltip />
            <el-table-column label="结算方式" width="82" align="center">
              <template #default="{ row }"><span class="mono-tag">{{ row.settlement_type === 'CREDIT' ? '月结' : '先款' }}</span></template>
            </el-table-column>
            <el-table-column label="采购金额" width="118" align="right">
              <template #default="{ row }"><span class="mono-code">¥{{ fmtMoney(row.total_price) }}</span></template>
            </el-table-column>
            <el-table-column label="累计已付" width="118" align="right">
              <template #default="{ row }"><span class="mono-code">¥{{ fmtMoney(row.paid_amount) }}</span></template>
            </el-table-column>
            <el-table-column label="待付金额" width="118" align="right">
              <template #default="{ row }"><span class="mono-code" style="font-weight: 600;">¥{{ fmtMoney(row.remain_amount) }}</span></template>
            </el-table-column>
            <el-table-column label="关联付款单" width="155" show-overflow-tooltip>
              <template #default="{ row }"><span class="mono-code">{{ row.pay_bill_nos || '-' }}</span></template>
            </el-table-column>
          </el-table>

          <div style="font-size: 13px; font-weight: 600; margin: 18px 0 8px;">
            关联付款流水（{{ (applyDetailData.payment_records || []).length }} 笔）
          </div>
          <el-table :data="applyDetailData.payment_records || []" size="small" border max-height="240" empty-text="暂无关联付款流水">
            <el-table-column prop="bill_no" label="付款单号" width="160">
              <template #default="{ row }"><span class="mono-code">{{ row.bill_no }}</span></template>
            </el-table-column>
            <el-table-column prop="supplier_name" label="供应商" width="130" show-overflow-tooltip />
            <el-table-column prop="account_name" label="付款账户" width="120" />
            <el-table-column label="实付金额" width="128" align="right">
              <template #default="{ row }"><span class="mono-code" style="font-weight: 700;">¥{{ fmtMoney(row.amount) }}</span></template>
            </el-table-column>
            <el-table-column prop="bill_time" label="付款时间" width="150" />
            <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { erpHttp, apiHttp, fmtMoney } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'

const props = defineProps({ mode: { type: String, default: '' } })
const route = useRoute()
const mode = computed(() => props.mode || route.meta?.mode || 'ITEM_OUT')
const isExpenseMode = computed(() => mode.value === 'ITEM_OUT')

const CFG = {
  MONEY_IN: { title: '收款 / 应收账款核销', subtitle: '客户待收欠款明细、合并收款核销与收款流水审核', legacyType: '收款' },
  MONEY_OUT: { title: '付款 / 应付账款与加工费结算', subtitle: '供应商待付欠款核销、委外加工费结算与付款流水审核', legacyType: '付款' },
  ITEM_OUT: { title: '费用支出 / 其它收入', subtitle: '日常费用报销、其它收入入账与收支科目维护', legacyType: '支出' }
}
const cfg = computed(() => CFG[mode.value] || CFG.ITEM_OUT)

const loading = ref(false)
const saving = ref(false)
const activeTab = ref('pending')
const accountList = ref([])
const categoryList = ref([])
const selectedPending = ref([])

const filters = reactive({ partnerId: undefined, settlementType: '', applyNo: '', bizType: '', q: '', isValid: '0' })

const arSummary = reactive({ total_pending: 0, pending_count: 0, total_received: 0, byCustomer: [] })
const arPending = ref([])
const arRecords = ref([])

const apSummary = reactive({ total_pending: 0, pending_count: 0, total_paid: 0, bySupplier: [] })
const apPending = ref([])
const apApplies = ref([])
const apOutsource = ref([])
const apRecords = ref([])
const onlyPendingFinAudit = ref(false)

const pendingFinAuditPos = computed(() =>
  apPending.value.filter((x) => x.kind === 'PURCHASE_ORDER' && Number(x.finance_status) === 0)
)
const pendingFinAuditAmount = computed(() =>
  pendingFinAuditPos.value.reduce((acc, x) => acc + Number(x.remain_amount || 0), 0)
)
const selectedFinanceAuditPos = computed(() =>
  selectedPending.value.filter((x) => x.kind === 'PURCHASE_ORDER' && Number(x.finance_status) === 0)
)
const displayedApPending = computed(() =>
  onlyPendingFinAudit.value ? pendingFinAuditPos.value : apPending.value
)

const finAuditVisible = ref(false)
const finAuditItems = ref([])
const finAuditForm = reactive({ action: 'APPROVE', account_id: undefined, remark: '' })
const finAuditNeedAccount = computed(() =>
  finAuditItems.value.some((x) => x.settlement_type !== 'CREDIT' && Number(x.remain_amount || 0) > 0)
)

const expSummary = reactive({ total_expense: 0, total_income: 0 })
const expenseRows = ref([])

const settleVisible = ref(false)
const settleForm = reactive({ account_id: undefined, remark: '', items: [] })

const woFeeVisible = ref(false)
const woFeeTarget = ref(null)
const woFeeForm = reactive({ account_id: undefined, outsource_fee: 0, remark: '' })

const expModalVisible = ref(false)
const expForm = reactive({ type: '支出', in_out_item_id: undefined, account_id: undefined, amount: 0, remark: '' })

const catVisible = ref(false)
const newCat = reactive({ name: '', type: '支出' })

const auditVisible = ref(false)
const auditTarget = ref(null)
const applyDetailVisible = ref(false)
const applyDetailLoading = ref(false)
const applyDetailData = ref(null)

async function openApplyDetail(applyNo) {
  if (!applyNo) return
  applyDetailVisible.value = true
  applyDetailLoading.value = true
  applyDetailData.value = null
  try {
    applyDetailData.value = await apiHttp.get('/erp-v2/finance/apply-detail', { params: { apply_no: applyNo } })
  } catch (e) {
    ElMessage.error(e.message || '加载请购单采购明细失败')
  } finally {
    applyDetailLoading.value = false
  }
}

function statusLabel(st) {
  return { '0': '未审核', '1': '已审核', '4': '审核不通过' }[String(st)] || String(st)
}

async function loadRefs() {
  apiHttp.get('/erp-v2/finance/overview').then((r) => { accountList.value = r?.accounts || [] }).catch(() => {})
  apiHttp.get('/erp-v2/finance/in-out-items').then((r) => { categoryList.value = r?.items || [] }).catch(() => {})
}

async function loadData() {
  loading.value = true
  try {
    if (filters.isValid !== '0') {
      const res = await fetchLegacyList('accountHead', {
        currentPage: 1,
        pageSize: 100,
        search: JSON.stringify({ type: cfg.value.legacyType, billNo: filters.q || '' })
      }, filters.isValid)
      const list = (res?.rows || []).map((r) => ({ ...r, bill_no: r.billNo, account_name: r.accountName, amount: r.totalPrice, bill_time: r.billTimeStr }))
      if (mode.value === 'MONEY_IN') { activeTab.value = 'records'; arRecords.value = list }
      else if (mode.value === 'MONEY_OUT') { activeTab.value = 'records'; apRecords.value = list }
      else { expenseRows.value = list }
      return
    }

    if (mode.value === 'MONEY_IN') {
      const r = await apiHttp.get('/erp-v2/finance/receivables', { params: { customer_id: filters.partnerId || undefined, q: filters.q || '' } })
      const s = r?.summary || r || {}
      arPending.value = r?.pending || []
      arRecords.value = r?.records || []
      arSummary.total_pending = Number(s.total_pending ?? s.pending_total ?? 0)
      arSummary.pending_count = Number(s.pending_count ?? arPending.value.length)
      arSummary.total_received = Number(s.total_received ?? s.received_total ?? 0)
      arSummary.byCustomer = r?.by_customer || []
    } else if (mode.value === 'MONEY_OUT') {
      const [r, apRes] = await Promise.all([
        apiHttp.get('/erp-v2/finance/payables', { params: { supplier_id: filters.partnerId || undefined, settlement_type: filters.settlementType || '', q: filters.q || '', apply_no: filters.applyNo || '' } }),
        apiHttp.get('/erp-v2/finance/purchase-applies', { params: { settlement_type: filters.settlementType || '', q: filters.q || '', apply_no: filters.applyNo || '' } }).catch(() => ({ items: [] }))
      ])
      const s = r?.summary || r || {}
      apPending.value = r?.pending || []
      apApplies.value = apRes?.items || []
      apOutsource.value = r?.outsource_orders || r?.outsource || []
      apRecords.value = r?.records || []
      apSummary.total_pending = Number(s.total_pending ?? s.pending_total ?? 0)
      apSummary.pending_count = Number(s.pending_count ?? apPending.value.length)
      apSummary.total_paid = Number(s.total_paid ?? s.paid_total ?? 0)
      apSummary.bySupplier = r?.by_supplier || []
    } else if (isExpenseMode.value) {
      const r = await apiHttp.get('/erp-v2/finance/expenses', { params: { biz_type: filters.bizType || '', q: filters.q || '' } })
      const s = r?.summary || r || {}
      expenseRows.value = r?.items || []
      expSummary.total_expense = Number(s.total_expense || 0)
      expSummary.total_income = Number(s.total_income || 0)
    }
  } catch (e) {
    ElMessage.error(e.message || '加载财务数据失败')
  } finally {
    loading.value = false
  }
}

function filterByApplyNo(applyNo, targetTab = 'pending') {
  filters.applyNo = applyNo || ''
  activeTab.value = targetTab
  loadData()
}

function openFinAuditModal(items) {
  finAuditItems.value = items || []
  finAuditForm.action = 'APPROVE'
  finAuditForm.account_id = accountList.value[0]?.id
  finAuditForm.remark = ''
  finAuditVisible.value = true
}

async function submitFinAudit() {
  if (finAuditForm.action === 'REJECT' && !finAuditForm.remark.trim()) {
    return ElMessage.warning('财务驳回时请填写驳回原因')
  }
  if (finAuditForm.action === 'APPROVE' && finAuditNeedAccount.value && !finAuditForm.account_id) {
    return ElMessage.warning('请选择付款账户')
  }
  saving.value = true
  try {
    const res = await apiHttp.post('/erp-v2/finance/purchase-orders/audit', {
      action: finAuditForm.action,
      po_ids: finAuditItems.value.map((x) => x.po_id || x.bill_id),
      account_id: finAuditForm.account_id,
      remark: finAuditForm.remark.trim()
    })
    if (finAuditForm.action === 'REJECT') {
      ElMessage.success('已驳回并退回采购订单')
    } else if (res?.paid_bill_no) {
      ElMessage.success(`财务审核通过并已付款入账（付款单号：${res.paid_bill_no}）`)
    } else {
      ElMessage.success('财务审核挂账通过')
    }
    finAuditVisible.value = false
    window.dispatchEvent(new Event('cs-finance-updated'))
    await loadData()
  } catch (e) {
    ElMessage.error(e.message || '财务审核失败')
  } finally {
    saving.value = false
  }
}

function openSettleModal(items) {
  settleForm.account_id = accountList.value[0]?.id
  settleForm.remark = ''
  settleForm.items = (items || []).map((x) => ({ ...x, settle_amount: Number(x.remain_amount || 0) }))
  settleVisible.value = true
}

async function submitSettle(autoAudit) {
  if (!settleForm.account_id) return ElMessage.warning('请选择结算账户')
  saving.value = true
  try {
    const endpoint = mode.value === 'MONEY_IN' ? '/erp-v2/finance/receivables/settle' : '/erp-v2/finance/payables/settle'
    const first = settleForm.items[0] || {}
    await apiHttp.post(endpoint, {
      account_id: settleForm.account_id,
      customer_id: mode.value === 'MONEY_IN' ? (first.customer_id || 0) : undefined,
      supplier_id: mode.value === 'MONEY_OUT' ? (first.supplier_id || 0) : undefined,
      remark: settleForm.remark,
      status: autoAudit ? '1' : '0',
      items: settleForm.items.map((x) => ({
        kind: x.kind || 'PURCHASE_IN',
        po_id: x.po_id || undefined,
        bill_id: x.bill_id || x.id,
        amount: Number(x.settle_amount || 0)
      }))
    })
    ElMessage.success(autoAudit ? '核销成功并已审核入账' : '核销单已保存（待审核）')
    settleVisible.value = false
    window.dispatchEvent(new Event('cs-finance-updated'))
    await loadData()
  } catch (e) {
    ElMessage.error(e.message || '核销失败')
  } finally {
    saving.value = false
  }
}

function openWoFeeModal(row) {
  woFeeTarget.value = row
  Object.assign(woFeeForm, { account_id: accountList.value[0]?.id, outsource_fee: Number(row.remain_fee || 0), remark: `委外加工单 ${row.wo_no} 加工费` })
  woFeeVisible.value = true
}

async function submitWoFee() {
  if (!woFeeForm.account_id || Number(woFeeForm.outsource_fee || 0) <= 0) return ElMessage.warning('请选择账户并填写加工费金额')
  saving.value = true
  try {
    await apiHttp.post('/erp-v2/finance/payables/settle', {
      account_id: woFeeForm.account_id,
      supplier_id: woFeeTarget.value.supplier_id,
      outsource_id: woFeeTarget.value.id,
      outsource_fee: woFeeForm.outsource_fee,
      remark: woFeeForm.remark,
      status: '1'
    })
    ElMessage.success('委外加工费付款已登记并审核')
    woFeeVisible.value = false
    await loadData()
  } catch (e) {
    ElMessage.error(e.message || '登记失败')
  } finally {
    saving.value = false
  }
}

function openExpenseModal() {
  Object.assign(expForm, {
    type: mode.value === 'ITEM_IN' ? '收入' : '支出',
    in_out_item_id: categoryList.value[0]?.id,
    account_id: accountList.value[0]?.id,
    amount: 0,
    remark: ''
  })
  expModalVisible.value = true
}

async function submitExpense(autoAudit) {
  if (!expForm.in_out_item_id || !expForm.account_id || Number(expForm.amount || 0) <= 0) {
    return ElMessage.warning('请完整填写科目、账户与金额')
  }
  saving.value = true
  try {
    await apiHttp.post('/erp-v2/finance/expenses', { ...expForm, status: autoAudit ? '1' : '0' })
    ElMessage.success(autoAudit ? '已记账并审核入账' : '已保存（待审核）')
    expModalVisible.value = false
    await loadData()
  } catch (e) {
    ElMessage.error(e.message || '记账失败')
  } finally {
    saving.value = false
  }
}

function openCatModal() {
  catVisible.value = true
}

async function addCategory() {
  if (!newCat.name.trim()) return ElMessage.warning('请输入科目名称')
  try {
    await apiHttp.post('/erp-v2/finance/in-out-items', { ...newCat })
    newCat.name = ''
    ElMessage.success('科目已添加')
    await loadRefs()
  } catch (e) {
    ElMessage.error(e.message || '添加失败')
  }
}

async function deleteCategory(id) {
  try {
    await apiHttp.delete(`/erp-v2/finance/in-out-items/${id}`)
    ElMessage.success('科目已删除')
    await loadRefs()
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}

function openAudit(row) {
  auditTarget.value = row
  auditVisible.value = true
}

async function submitAudit({ status, auditRemark }) {
  saving.value = true
  try {
    await erpHttp.post('/accountHead/batchSetStatus', {
      ids: String(auditTarget.value.id),
      status,
      auditRemark
    })
    ElMessage.success(status === '1' ? '已审核通过' : '已驳回')
    auditVisible.value = false
    await loadData()
  } catch (e) {
    ElMessage.error(e.message || '审核失败')
  } finally {
    saving.value = false
  }
}

async function invalidateAccountHead(id) {
  try {
    await erpHttp.delete('/accountHead/delete', { params: { id } })
    ElMessage.success('单据已置为失效')
    await loadData()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

watch(() => route.fullPath, () => {
  activeTab.value = 'pending'
  onlyPendingFinAudit.value = false
  Object.assign(filters, { partnerId: undefined, applyNo: '', bizType: '', q: '', isValid: '0' })
  loadData()
})

onMounted(() => {
  loadRefs()
  loadData()
})
</script>
