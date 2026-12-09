import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The Python server (scripts/scraper_dashboard.py) listens on 8765.
const API_SERVER = 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react()],
  // served by the Python server under /app until it replaces the old pages
  base: '/app/',
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      // changeOrigin stays false: the server checks that a change comes from
      // the page's own origin (Origin = Host), which holds only if the Host
      // header is passed through unchanged.
      '/api': { target: API_SERVER, changeOrigin: false },
    },
  },
})
