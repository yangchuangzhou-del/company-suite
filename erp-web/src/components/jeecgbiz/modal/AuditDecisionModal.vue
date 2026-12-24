<template>
  <a-modal
    :title="title"
    :visible="visible"
    :confirmLoading="confirmLoading"
    :width="480"
    :maskClosable="false"
    @ok="handleOk"
    @cancel="handleCancel"
    okText="确认提交"
    cancelText="取消"
  >
    <a-form :labelCol="{ span: 6 }" :wrapperCol="{ span: 17 }">
      <a-form-item label="审核结果" required>
        <a-radio-group v-model="decision" buttonStyle="solid">
          <a-radio-button value="1">审核通过</a-radio-button>
          <a-radio-button value="4">审核不通过</a-radio-button>
        </a-radio-group>
      </a-form-item>
      <a-form-item v-if="decision === '4'" label="不通过原因" required>
        <a-textarea
          v-model="auditRemark"
          :rows="3"
          :maxLength="500"
          placeholder="请填写审核不通过原因（必填）"
        />
      </a-form-item>
      <a-alert
        v-if="decision === '1' && passHint"
        type="info"
        showIcon
        :message="passHint"
        style="margin-bottom: 4px;"
      />
    </a-form>
  </a-modal>
</template>

<script>
export default {
  name: 'AuditDecisionModal',
  data() {
    return {
      visible: false,
      confirmLoading: false,
      title: '单据审核',
      passHint: '',
      decision: '1',
      auditRemark: '',
      onConfirmFn: null,
      onSuccessFn: null
    }
  },
  methods: {
    open(options = {}) {
      this.title = options.title || '单据审核'
      this.passHint = options.passHint || ''
      this.decision = options.defaultStatus === '4' ? '4' : '1'
      this.auditRemark = ''
      this.confirmLoading = false
      this.onConfirmFn = typeof options.onConfirm === 'function' ? options.onConfirm : null
      this.onSuccessFn = typeof options.onSuccess === 'function' ? options.onSuccess : null
      this.visible = true
    },
    handleCancel() {
      if (this.confirmLoading) return
      this.visible = false
    },
    handleOk() {
      const status = this.decision
      const remark = (this.auditRemark || '').trim()
      if (status === '4' && !remark) {
        this.$message.warning('审核不通过时必须填写不通过原因！')
        return
      }
      if (!this.onConfirmFn) {
        this.visible = false
        return
      }
      this.confirmLoading = true
      Promise.resolve(this.onConfirmFn({ status, auditRemark: remark }))
        .then((res) => {
          this.confirmLoading = false
          if (res && res.code === 200) {
            this.visible = false
            if (this.onSuccessFn) {
              this.onSuccessFn({ status, auditRemark: remark, res })
            }
          } else if (res) {
            this.$message.warning((res.data && res.data.message) || res.data || '审核操作失败')
          }
        })
        .catch(() => {
          this.confirmLoading = false
          this.$message.error('审核操作异常')
        })
    }
  }
}
</script>
