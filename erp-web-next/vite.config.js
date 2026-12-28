import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src')
    }
  },
  server: {
    host: '127.0.0.1',
    port: 5175,
    strictPort: true,
    proxy: {
      '/dev/jshERP-boot': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      },
      '/jshERP-boot': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (p) => '/dev' + p
      },
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    }
  },
  build: {
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      output: {
        manualChunks: {
          'vue-vendor': ['vue', 'vue-router', 'axios'],
          'ep-vendor': ['element-plus', '@element-plus/icons-vue'],
          'chart-vendor': ['echarts']
        }
      }
    }
  }
})
