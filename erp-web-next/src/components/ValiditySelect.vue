<template>
  <el-select
    :model-value="modelValue"
    style="width: 112px;"
    @update:model-value="onUpdate"
  >
    <el-option label="有效数据" value="0" />
    <el-option label="已失效" value="1" />
    <el-option label="全部数据" value="all" />
  </el-select>
</template>

<script setup>
defineProps({
  modelValue: { type: String, default: '0' }
})
const emit = defineEmits(['update:modelValue', 'change'])
function onUpdate(val) {
  emit('update:modelValue', val)
  emit('change', val)
}
</script>
