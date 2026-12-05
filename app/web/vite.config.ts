import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// The built page is served by the Python app (python app/run.py). `npm run dev` proxies the API to it.
export default defineConfig({
  plugins: [react()],
  base: '/',
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8765' } },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
})
