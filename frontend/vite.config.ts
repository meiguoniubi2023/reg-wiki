import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const frontendPort = Number(process.env.FRONTEND_PORT || 15173)
const backendPort = Number(process.env.BACKEND_PORT || 18801)
const backendProxyTarget = process.env.BACKEND_PROXY_TARGET || `http://127.0.0.1:${backendPort}`
const bindHost = process.env.BIND_HOST || '0.0.0.0'

export default defineConfig({
  base: './',
  plugins: [vue()],
  server: {
    host: bindHost,
    port: frontendPort,
    proxy: {
      '/api': {
        target: backendProxyTarget,
        changeOrigin: true,
        secure: false,
      },
    },
  },
})
