<template>
  <div class="partner-select-wrap">
    <el-select
      v-model="selectedRole"
      :size="size || undefined"
      :disabled="disabled"
      clearable
      placeholder="全部类型"
      class="ps-role-select"
      @change="onRoleChange"
    >
      <el-option label="全部类型" value="" />
      <el-option v-for="r in roleOptions" :key="r" :label="r" :value="r" />
    </el-select>
    <el-select
      :model-value="modelValue"
      :size="size || undefined"
      :disabled="disabled"
      :clearable="clearable"
      filterable
      :loading="loading"
      :placeholder="placeholder"
      class="ps-partner-select"
      @update:model-value="onSelect"
    >
      <el-option
        v-for="p in filteredPartners"
        :key="p.id"
        :label="`[${p.partnerRole || '供应商'}] ${p.supplier}`"
        :value="valueKey === 'name' ? p.supplier : p.id"
      />
    </el-select>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { apiHttp, erpHttp } from '@/api/http'

const DEFAULT_ROLES = ['供应商', '工厂', '分销商', '代理商', '代工厂']

const props = defineProps({
  modelValue: { type: [Number, String], default: undefined },
  valueKey: { type: String, default: 'id' }, // 'id' | 'name'
  defaultRole: { type: String, default: '' },
  placeholder: { type: String, default: '搜索并选择合作伙伴' },
  clearable: { type: Boolean, default: true },
  disabled: { type: Boolean, default: false },
  size: { type: String, default: '' }
})

const emit = defineEmits(['update:modelValue', 'change'])

const loading = ref(false)
const roleOptions = ref([...DEFAULT_ROLES])
const selectedRole = ref(props.defaultRole || '')
const allPartners = ref([])

const filteredPartners = computed(() => {
  if (!selectedRole.value) return allPartners.value
  return allPartners.value.filter((p) => (p.partnerRole || '供应商') === selectedRole.value)
})

async function loadData() {
  loading.value = true
  try {
    const [cfgRes, listRes] = await Promise.allSettled([
      erpHttp.get('/platformConfig/getInfoByKey', { params: { platformKey: 'partner_role_list' } }),
      apiHttp.get('/erp-v2/partners', { params: { page: 1, page_size: 200, only_enabled: true, is_valid: '0' } })
    ])
    if (cfgRes.status === 'fulfilled') {
      const val = cfgRes.value?.data?.platformValue
      if (val) {
        const parsed = String(val).split(',').map((s) => s.trim()).filter(Boolean)
        if (parsed.length) roleOptions.value = Array.from(new Set([...DEFAULT_ROLES, ...parsed]))
      }
    }
    if (listRes.status === 'fulfilled') {
      allPartners.value = listRes.value?.items || []
      const extraRoles = allPartners.value.map((p) => p.partnerRole).filter(Boolean)
      roleOptions.value = Array.from(new Set([...roleOptions.value, ...extraRoles]))
    }
  } finally {
    loading.value = false
  }
}

function onRoleChange() {
  // 若当前选中值不在新类型列表中，自动清空避免脏值
  if (props.modelValue !== undefined && props.modelValue !== null && props.modelValue !== '') {
    const exists = filteredPartners.value.some((p) =>
      props.valueKey === 'name' ? p.supplier === props.modelValue : Number(p.id) === Number(props.modelValue)
    )
    if (!exists) {
      emit('update:modelValue', undefined)
      emit('change', undefined, null)
    }
  }
}

function onSelect(val) {
  const found = allPartners.value.find((p) =>
    props.valueKey === 'name' ? p.supplier === val : Number(p.id) === Number(val)
  ) || null
  emit('update:modelValue', val)
  emit('change', val, found)
}

watch(() => props.defaultRole, (v) => {
  selectedRole.value = v || ''
})

onMounted(loadData)
</script>

<style scoped>
.partner-select-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
}
.ps-role-select {
  width: 112px;
  flex-shrink: 0;
}
.ps-partner-select {
  flex: 1;
  min-width: 0;
}
</style>
