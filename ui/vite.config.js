import { defineConfig } from 'vite'

const apiUrl = new URL(process.env.CODEDEFENDER_API_URL || 'http://127.0.0.1:8000/api/v1')
const proxy = {
  '/api/v1/': {
    target: apiUrl.origin,
    changeOrigin: true,
    rewrite: (path) => `${apiUrl.pathname.replace(/\/$/, '')}${path.slice('/api/v1'.length)}`,
  },
}

export default defineConfig({
  esbuild: { jsx: 'automatic' },
  server: { port: 8501, strictPort: true, proxy },
  preview: { port: 8501, strictPort: true, proxy },
})
