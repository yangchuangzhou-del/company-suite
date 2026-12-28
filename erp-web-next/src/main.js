import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import './styles/monochrome.css'
import App from './App.vue'
import router from './router'

const app = createApp(App)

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
