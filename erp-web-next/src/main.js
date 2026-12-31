import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import './styles/monochrome.css'
import App from './App.vue'
import router from './router'
import { hasBtnPerm } from './stores/auth'

const app = createApp(App)

// 全局按钮级 RBAC 指令：v-perm="['0101', '2']" 或 v-perm="'0704'"
function applyPerm(el, binding) {
  const val = binding?.value
  let allowed = true
  if (Array.isArray(val)) {
    allowed = hasBtnPerm(val[0], val[1] || '')
  } else if (typeof val === 'string' && val) {
    allowed = hasBtnPerm(val, '')
  }
  if (!allowed) {
    el.style.display = 'none'
  } else if (el.style.display === 'none') {
    el.style.display = ''
  }
}
app.directive('perm', {
  mounted: applyPerm,
  updated: applyPerm
})

app.use(ElementPlus, { locale: zhCn, size: 'default' })
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}
app.use(router)

// Hot-upgrade chunk recovery
router.onError((error) => {
  if (/Failed to fetch dynamically imported module|ChunkLoadError/i.test(String(error?.message || error))) {
    window.location.reload()
  }
})

app.mount('#app')
