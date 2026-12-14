import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Backend API paths (mirrored in docker/nginx.conf).
// Keys starting with '^' are treated as RegExp by Vite's proxy.
const API_PATTERN =
  '^/(health|session|upload|report|chunk|api|tasks|ingest|query|classify|agent|evaluate|models|v1)(/|$)'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],
  server: {
    proxy: {
      // Dev: relative /xxx requests go to FastAPI on :8000.
      // Prod (Docker): nginx handles the same paths.
      [API_PATTERN]: {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
