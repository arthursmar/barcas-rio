import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// dev: dados ao vivo do site no ar. "npm run mockup": retrato congelado, sem rede.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: { assetsInlineLimit: 24000, chunkSizeWarningLimit: 900 },
  server: { port: 5173, proxy: Object.fromEntries(['/estado', '/api/relatorio'].map(c => [c, { target: 'https://barcas-rio.vercel.app', changeOrigin: true }])) },
})
