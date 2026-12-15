<template>
  <el-dialog
    :model-value="visible"
    :title="license.valid ? '🔑 软件授权与版本管理' : '🔒 软件未激活 / 授权已失效'"
    width="540px"
    :close-on-click-modal="license.valid"
    :close-on-press-escape="license.valid"
    :show-close="license.valid"
    @update:model-value="$emit('update:visible', $event)"
  >
    <div class="lic-box">
      <!-- 状态提示条 -->
      <el-alert
        :type="alertType"
        :title="license.status_text || '正在读取授权状态...'"
        show-icon
        :closable="false"
        class="mb-4"
      />

      <!-- 本机机器码卡片 -->
      <div class="machine-card mb-4">
        <div class="mc-label">本机唯一硬件机器码（请复制发给客服/管理员生成授权码）：</div>
        <div class="mc-row">
          <code class="mc-code">{{ license.machine_id || '读取中...' }}</code>
          <el-button type="primary" size="small" plain icon="CopyDocument" @click="copyMachineId">
            复制机器码
          </el-button>
        </div>
      </div>

      <!-- 当前权益概览 -->
      <div class="info-grid mb-4">
        <div class="info-item">
          <span class="lbl">当前版本</span>
          <span class="val font-bold text-primary">{{ license.plan_name || '-' }}（{{ (license.max_users || 15) >= 15 ? `适用中小型企业，建议在线人数 ${license.max_users || 15} 人以下` : `限 ${license.max_users} 人` }}）</span>
        </div>
        <div class="info-item">
          <span class="lbl">可添加店铺数量</span>
          <span class="val font-bold" :class="(license.remaining_shops ?? 0) > 0 ? 'text-success' : 'text-warning'">
            <template v-if="license.max_shops >= 999">不限（已建 {{ license.used_shops ?? 0 }} 个）</template>
            <template v-else>还可加 {{ license.remaining_shops ?? 0 }} 个（已用 {{ license.used_shops ?? 0 }}/{{ license.max_shops || 0 }}）</template>
          </span>
        </div>
        <div class="info-item">
          <span class="lbl">有效期至</span>
          <span class="val font-mono">{{ license.expire_at_str || '-' }}</span>
        </div>
        <div class="info-item">
          <span class="lbl">剩余可用日期</span>
          <span class="val font-bold" :class="license.days_remaining > 7 ? 'text-success' : 'text-warning'">
            {{ license.days_remaining >= 9999 ? '永久有效' : `${license.days_remaining || 0} 天` }}
          </span>
        </div>
      </div>

      <!-- 输入激活码 -->
      <div class="activate-section">
        <div class="flex justify-between items-center mb-2">
          <span class="text-xs font-bold text-gray-700">输入正版授权激活码（AE1. 开头）：</span>
          <label class="lic-file-btn">
            📂 从 .lic 文件导入
            <input type="file" accept=".lic,.txt" style="display: none;" @change="handleFileImport" />
          </label>
        </div>
        <el-input
          v-model="tokenInput"
          type="textarea"
          :rows="3"
          placeholder="请粘贴完整授权激活码（AE1.xxxxxx.yyyyyy）..."
          class="font-mono text-xs"
        />
      </div>
    </div>

    <template #footer>
      <div class="flex justify-between items-center w-full">
        <span class="text-xs text-gray-400">一机一码 Ed25519 非对称加密 · 本地数据永不上传</span>
        <div>
          <el-button v-if="license.valid" @click="$emit('update:visible', false)">关闭</el-button>
          <el-button type="primary" :loading="submitting" @click="submitActivate">
            立即验证并激活
          </el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'

const props = defineProps({
  visible: { type: Boolean, default: false },
  license: { type: Object, default: () => ({}) }
})

const emit = defineEmits(['update:visible', 'activated'])

const tokenInput = ref('')
const submitting = ref(false)

const alertType = computed(() => {
  if (!props.license?.valid) return 'error'
  if (props.license?.is_trial) return 'warning'
  return 'success'
})

async function copyMachineId() {
  const text = props.license?.machine_id || ''
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('机器码已复制到剪贴板！')
  } catch {
    ElMessage.info(`机器码: ${text}`)
  }
}

function handleFileImport(e) {
  const file = e.target?.files?.[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = () => {
    tokenInput.value = String(reader.result || '').trim()
  }
  reader.readAsText(file)
  e.target.value = ''
}

async function submitActivate() {
  const token = tokenInput.value.trim()
  if (!token) {
    ElMessage.warning('请先粘贴授权激活码或选择 .lic 文件')
    return
  }
  submitting.value = true
  try {
    const res = await axios.post('/api/license/activate', { token })
    ElMessage.success('正版授权激活成功！感谢您的支持！')
    tokenInput.value = ''
    emit('activated', res.data)
    emit('update:visible', false)
  } catch (err) {
    const msg = err?.response?.data?.detail || '激活失败，请检查授权码是否完整'
    ElMessage.error(msg)
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.machine-card {
  background: #f8fafc;
  border: 1px dashed #94a3b8;
  border-radius: 8px;
  padding: 12px 14px;
}
.mc-label {
  font-size: 12px;
  color: #475569;
  margin-bottom: 8px;
}
.mc-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.mc-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 14px;
  font-weight: 700;
  color: #1d4ed8;
  background: #eff6ff;
  padding: 5px 10px;
  border-radius: 6px;
  letter-spacing: 0.5px;
}
.info-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
  background: #f1f5f9;
  border-radius: 8px;
  padding: 12px;
}
.info-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.info-item .lbl {
  font-size: 11px;
  color: #64748b;
}
.info-item .val {
  font-size: 13px;
  color: #0f172a;
}
.lic-file-btn {
  font-size: 12px;
  color: #2563eb;
  cursor: pointer;
  font-weight: 600;
}
.lic-file-btn:hover {
  text-decoration: underline;
}
</style>
