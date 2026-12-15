import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import fs from 'fs'
import path from 'path'

const aePluginPath = path.resolve(__dirname, '../../aliExpress/frontend/src/plugin.js')
const aeStubPath = path.resolve(__dirname, './src/plugins/ae_disabled_stub.js')
const useAePlugin = process.env.VITE_ENABLE_AE !== '0' && fs.existsSync(aePluginPath)

export default defineConfig({
  plugins: [vue()],
  base: './',
  build: {
    sourcemap: false
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      '@ae-plugin': useAePlugin ? aePluginPath : aeStubPath,
      // 强制共享宿主依赖实例，确保 aliExpress 视图复用宿主 Axios 拦截器与 Vue/ElementPlus 实例
      vue: path.resolve(__dirname, './node_modules/vue'),
      axios: path.resolve(__dirname, './node_modules/axios'),
      'element-plus': path.resolve(__dirname, './node_modules/element-plus'),
      '@element-plus/icons-vue': path.resolve(__dirname, './node_modules/@element-plus/icons-vue'),
      echarts: path.resolve(__dirname, './node_modules/echarts'),
    },
    dedupe: ['vue', 'axios', 'element-plus', '@element-plus/icons-vue', 'echarts'],
  },
  server: {
    port: 5173,
    fs: {
      allow: [path.resolve(__dirname, '../..')],
    },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      },
      '/jshERP-boot': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    }
  }
})
