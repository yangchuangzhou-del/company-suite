<template>
  <a-modal
    :visible="visible"
    :title="license.valid ? '🔑 软件授权与卡密激活' : '🔒 软件未激活 / 授权已失效'"
    :width="560"
    :maskClosable="Boolean(license.valid)"
    :keyboard="Boolean(license.valid)"
    :closable="Boolean(license.valid)"
    @cancel="$emit('update:visible', false)"
  >
    <a-spin :spinning="loading">
      <a-alert
        :type="alertType"
        :message="license.status_text || '正在读取授权状态...'"
        show-icon
        style="margin-bottom: 14px;"
      />

      <div class="erp-lic-machine">
        <div class="erp-lic-label">本机唯一硬件机器码（发卡时需绑定此机器码）：</div>
        <div class="erp-lic-machine-row">
          <code class="erp-lic-code">{{ license.machine_id || '读取中...' }}</code>
          <a-button type="primary" ghost size="small" icon="copy" @click="copyMachineId">
            复制机器码
          </a-button>
        </div>
      </div>

      <div class="erp-lic-grid">
        <div class="erp-lic-item">
          <span class="lbl">当前版本</span>
          <span class="val val-primary">{{ license.plan_name || '-' }}</span>
        </div>
        <div class="erp-lic-item">
          <span class="lbl">授权用户上限</span>
          <span class="val" v-if="(license.max_users || 0) >= 15">适用中小型企业，建议在线人数 {{ license.max_users }} 人以下</span>
          <span class="val" v-else>最多 {{ license.max_users || 2 }} 人</span>
        </div>
        <div class="erp-lic-item">
          <span class="lbl">有效期至</span>
          <span class="val val-mono">{{ license.expire_at_str || '-' }}</span>
        </div>
        <div class="erp-lic-item">
          <span class="lbl">剩余可用</span>
          <span class="val">{{ (license.days_remaining || 0) >= 9999 ? '永久有效' : `${license.days_remaining || 0} 天` }}</span>
        </div>
      </div>

      <div class="erp-lic-input-wrap">
        <div class="erp-lic-input-head">
          <span>输入正版授权激活码（<code>AE1.</code> 开头）：</span>
          <label class="erp-lic-file-btn">
            📂 从 .lic 文件导入
            <input type="file" accept=".lic,.txt" style="display: none;" @change="handleFileImport" />
          </label>
        </div>
        <a-textarea
          v-model="tokenInput"
          :rows="3"
          placeholder="请粘贴完整授权激活码（AE1.xxxxxx.yyyyyy）..."
          style="font-family: Consolas, monospace; font-size: 12px;"
        />
      </div>
    </a-spin>

    <template slot="footer">
      <div class="erp-lic-footer">
        <span class="erp-lic-foot-tip">一机一码 Ed25519 非对称加密 · 本地数据永不上传</span>
        <div>
          <a-button v-if="license.valid" @click="$emit('update:visible', false)">关闭</a-button>
          <a-button type="primary" :loading="submitting" @click="submitActivate">
            立即验证并激活
          </a-button>
        </div>
      </div>
    </template>
  </a-modal>
</template>

<script>
export default {
  name: 'ErpLicenseModal',
  props: {
    visible: {
      type: Boolean,
      default: false
    },
    license: {
      type: Object,
      default: () => ({})
    },
    loading: {
      type: Boolean,
      default: false
    }
  },
  data() {
    return {
      tokenInput: '',
      submitting: false
    }
  },
  computed: {
    alertType() {
      if (!this.license || !this.license.valid) return 'error'
      if (this.license.is_trial) return 'warning'
      return 'success'
    }
  },
  methods: {
    copyMachineId() {
      const text = (this.license && this.license.machine_id) || ''
      if (!text) return
      const onSuccess = () => this.$message.success('机器码已复制：' + text)
      const onFallback = () => {
        try {
          const ta = document.createElement('textarea')
          ta.value = text
          ta.setAttribute('readonly', '')
          ta.style.position = 'fixed'
          ta.style.top = '-9999px'
          document.body.appendChild(ta)
          ta.select()
          document.execCommand('copy')
          document.body.removeChild(ta)
          onSuccess()
        } catch (e) {
          this.$message.info('机器码: ' + text)
        }
      }
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(onSuccess).catch(onFallback)
      } else {
        onFallback()
      }
    },
    handleFileImport(e) {
      const files = e && e.target && e.target.files
      const file = files && files[0]
      if (!file) return
      const reader = new FileReader()
      reader.onload = () => {
        this.tokenInput = String(reader.result || '').trim()
      }
      reader.readAsText(file)
      e.target.value = ''
    },
    submitActivate() {
      const token = (this.tokenInput || '').trim()
      if (!token) {
        this.$message.warning('请先粘贴授权激活码或选择 .lic 文件')
        return
      }
      this.submitting = true
      window.fetch('/api/license/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token })
      })
        .then(async res => {
          const data = await res.json().catch(() => ({}))
          if (!res.ok) {
            throw new Error(data.detail || '激活失败，请检查授权码是否完整')
          }
          return data
        })
        .then(data => {
          this.$message.success('正版授权激活成功！')
          this.tokenInput = ''
          this.$emit('activated', data)
          this.$emit('update:visible', false)
        })
        .catch(err => {
          this.$message.error((err && err.message) || '激活失败，请检查授权码')
        })
        .finally(() => {
          this.submitting = false
        })
    }
  }
}
</script>

<style scoped>
.erp-lic-machine {
  background: #f8fafc;
  border: 1px dashed #94a3b8;
  border-radius: 6px;
  padding: 10px 12px;
  margin-bottom: 14px;
}
.erp-lic-label {
  font-size: 12px;
  color: #475569;
  margin-bottom: 6px;
}
.erp-lic-machine-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.erp-lic-code {
  font-family: Consolas, monospace;
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: 0.5px;
}
.erp-lic-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 14px;
}
.erp-lic-item {
  background: #f1f5f9;
  border-radius: 6px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.erp-lic-item .lbl {
  font-size: 12px;
  color: #64748b;
}
.erp-lic-item .val {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}
.erp-lic-item .val-primary {
  color: #1890ff;
}
.erp-lic-item .val-mono {
  font-family: Consolas, monospace;
}
.erp-lic-input-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: #334155;
}
.erp-lic-file-btn {
  color: #1890ff;
  cursor: pointer;
  font-weight: 500;
}
.erp-lic-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.erp-lic-foot-tip {
  font-size: 12px;
  color: #94a3b8;
}
</style>
