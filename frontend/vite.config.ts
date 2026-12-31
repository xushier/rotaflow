import { fileURLToPath, URL } from 'node:url'
import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发环境把 /a/{token} 重写到 h5.html、/board 重写到 board.html，保持 URL 不变
function historyFallback(): Plugin {
  return {
    name: 'entry-history-fallback',
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        if (!req.url) {
          next()
          return
        }
        if (/^\/a\/[^/?#]+/.test(req.url)) {
          req.url = '/h5.html'
        } else if (/^\/board(\?|#|$)/.test(req.url)) {
          req.url = req.url.replace(/^\/board/, '/board.html')
        }
        next()
      })
    },
  }
}

export default defineConfig({
  plugins: [vue(), historyFallback()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  build: {
    rollupOptions: {
      input: {
        main: fileURLToPath(new URL('./index.html', import.meta.url)),
        h5: fileURLToPath(new URL('./h5.html', import.meta.url)),
        board: fileURLToPath(new URL('./board.html', import.meta.url)),
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
