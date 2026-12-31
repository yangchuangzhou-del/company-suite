<template>
  <div class="rte-shell">
    <div class="rte-toolbar">
      <button type="button" class="rte-btn" title="加粗" @mousedown.prevent="exec('bold')"><b>B</b></button>
      <button type="button" class="rte-btn" title="斜体" @mousedown.prevent="exec('italic')"><i>I</i></button>
      <button type="button" class="rte-btn" title="下划线" @mousedown.prevent="exec('underline')"><u>U</u></button>
      <span class="rte-sep" />
      <button type="button" class="rte-btn" title="无序列表" @mousedown.prevent="exec('insertUnorderedList')">• 列表</button>
      <button type="button" class="rte-btn" title="有序列表" @mousedown.prevent="exec('insertOrderedList')">1. 列表</button>
      <span class="rte-sep" />
      <el-upload
        :action="uploadAction"
        :headers="uploadHeaders"
        :data="{ biz: 'parcel' }"
        :show-file-list="false"
        accept="image/*"
        :on-success="onImgUploaded"
        style="display: inline-flex;"
      >
        <button type="button" class="rte-btn" title="插入包裹拍照图片">插入图片</button>
      </el-upload>
      <button type="button" class="rte-btn" title="清除格式" @mousedown.prevent="exec('removeFormat')">清格式</button>
    </div>
    <div
      ref="editorRef"
      class="rte-body"
      contenteditable="true"
      :data-placeholder="placeholder"
      @input="onInput"
      @blur="onInput"
    />
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'

const props = defineProps({
  modelValue: { type: String, default: '' },
  placeholder: { type: String, default: '请输入详细描述，支持排版与插入包裹拍照图片...' }
})

const emit = defineEmits(['update:modelValue'])
const editorRef = ref(null)
const uploadAction = '/jshERP-boot/systemConfig/upload'
const uploadHeaders = computed(() => {
  const token = localStorage.getItem('cs_erp_token') || ''
  return token ? { 'X-Access-Token': token } : {}
})

function sanitizeHtml(html) {
  if (!html) return ''
  return String(html)
    .replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, '')
    .replace(/\son\w+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, '')
    .replace(/javascript:/gi, '')
}

function syncFromProp(val) {
  if (!editorRef.value) return
  const clean = sanitizeHtml(val || '')
  if (editorRef.value.innerHTML !== clean) {
    editorRef.value.innerHTML = clean
  }
}

function onInput() {
  if (!editorRef.value) return
  const raw = editorRef.value.innerHTML
  const textOnly = (editorRef.value.textContent || '').trim()
  const hasImg = /<img\b/i.test(raw)
  emit('update:modelValue', !textOnly && !hasImg ? '' : sanitizeHtml(raw))
}

function exec(cmd) {
  editorRef.value?.focus?.()
  document.execCommand(cmd, false, null)
  onInput()
}

function onImgUploaded(res) {
  if (res?.code === 200 && res?.data) {
    const path = String(res.data).trim()
    const url = path.startsWith('http') || path.startsWith('/') ? path : `/jshERP-boot/systemConfig/static/${path}`
    editorRef.value?.focus?.()
    document.execCommand('insertHTML', false, `<img src="${url}" style="max-width: 100%; max-height: 180px; border-radius: 4px; margin: 4px 0; border: 1px solid #e4e4e7;" />`)
    onInput()
    ElMessage.success('图片已插入描述')
  } else {
    ElMessage.warning(res?.data || '图片上传失败')
  }
}

watch(() => props.modelValue, (v) => syncFromProp(v))
onMounted(() => syncFromProp(props.modelValue))
</script>

<style scoped>
.rte-shell {
  width: 100%;
  border: 1px solid #d4d4d8;
  border-radius: 6px;
  overflow: hidden;
  background: #ffffff;
}
.rte-shell:focus-within {
  border-color: #18181b;
}
.rte-toolbar {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 5px 8px;
  background: #fafafa;
  border-bottom: 1px solid #e4e4e7;
  flex-wrap: wrap;
}
.rte-btn {
  border: 1px solid transparent;
  background: transparent;
  color: #18181b;
  font-size: 12px;
  padding: 2px 7px;
  border-radius: 4px;
  cursor: pointer;
  line-height: 20px;
}
.rte-btn:hover {
  background: #f4f4f5;
  border-color: #d4d4d8;
}
.rte-sep {
  width: 1px;
  height: 14px;
  background: #d4d4d8;
  margin: 0 2px;
}
.rte-body {
  min-height: 110px;
  max-height: 220px;
  overflow-y: auto;
  padding: 8px 10px;
  font-size: 13px;
  line-height: 1.55;
  color: #18181b;
  outline: none;
}
.rte-body:empty::before {
  content: attr(data-placeholder);
  color: #a1a1aa;
  pointer-events: none;
}
</style>
