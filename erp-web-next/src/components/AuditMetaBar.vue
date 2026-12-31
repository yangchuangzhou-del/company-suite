<template>
  <div v-if="record" class="audit-meta-bar">
    <div class="am-cell">
      <span class="am-label">创建时间</span>
      <span class="am-val mono-code">{{ createTime }}</span>
    </div>
    <div class="am-cell">
      <span class="am-label">更新时间</span>
      <span class="am-val mono-code">{{ updateTime }}</span>
    </div>
    <div class="am-cell">
      <span class="am-label">创建人</span>
      <span class="am-val">{{ createUser }}</span>
    </div>
    <div class="am-cell">
      <span class="am-label">更新人</span>
      <span class="am-val">{{ updateUser }}</span>
    </div>
    <div class="am-cell">
      <span class="am-label">有效状态</span>
      <span class="status-pill" style="padding: 1px 7px;">
        <span class="status-dot" :class="isInvalid ? 'danger' : 'ok'" />
        {{ isInvalid ? '已失效' : '有效' }}
      </span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  record: { type: Object, default: null }
})

const r = computed(() => props.record || {})

const createTime = computed(() => {
  return r.value.create_time || r.value.createTimeStr || r.value.createTime || r.value.operTimeStr || '-'
})

const updateTime = computed(() => {
  return r.value.update_time || r.value.updateTimeStr || r.value.updateTime || createTime.value || '-'
})

const createUser = computed(() => {
  return r.value.create_user || r.value.createUser || r.value.userName || r.value.creatorName || '-'
})

const updateUser = computed(() => {
  return r.value.update_user || r.value.updateUser || createUser.value || '-'
})

const isInvalid = computed(() => {
  const v = r.value.is_valid ?? r.value.isValid
  if (v !== undefined && v !== null && v !== '') return Number(v) === 1
  return String(r.value.deleteFlag ?? r.value.delete_flag ?? '0') === '1'
})
</script>

<style scoped>
.audit-meta-bar {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px 12px;
  padding: 10px 12px;
  margin-top: 14px;
  background: #fafafa;
  border: 1px solid #e4e4e7;
  border-radius: 6px;
}
.am-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.am-label {
  font-size: 11px;
  color: #71717a;
}
.am-val {
  font-size: 12px;
  color: #18181b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
