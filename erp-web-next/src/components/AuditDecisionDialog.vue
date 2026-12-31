<template>
  <el-dialog :model-value="modelValue" :title="title" width="460px" @close="$emit('update:modelValue', false)">
    <el-form label-width="90px">
      <el-form-item v-if="subtitle" label="关联单据">
        <span class="mono-code">{{ subtitle }}</span>
      </el-form-item>
      <el-form-item label="审核结论" required>
        <el-radio-group v-model="decision">
          <el-radio-button value="1">审核通过</el-radio-button>
          <el-radio-button value="4">审核不通过</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="decision === '4' ? '驳回原因' : '审核备注'" :required="decision === '4'">
        <el-input
          v-model="remark"
          type="textarea"
          :rows="3"
          :placeholder="decision === '4' ? '请填写审核不通过的原因（必填）' : '选填审核备注'"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="$emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="loading" @click="handleConfirm">确认提交</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '单据审核' },
  subtitle: { type: String, default: '' },
  loading: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'confirm'])

const decision = ref('1')
const remark = ref('')

watch(
  () => props.modelValue,
  (v) => {
    if (v) {
      decision.value = '1'
      remark.value = ''
    }
  }
)

function handleConfirm() {
  if (decision.value === '4' && !remark.value.trim()) {
    return ElMessage.warning('审核不通过时请填写驳回原因')
  }
  emit('confirm', { status: decision.value, auditRemark: remark.value.trim() })
}
</script>
