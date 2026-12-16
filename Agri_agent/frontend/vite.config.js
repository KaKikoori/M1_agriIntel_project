import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,         // Force the dev server port to 5173
    strictPort: true,   // If 5173 is occupied, exit with error instead of auto-incrementing to 5174
  }
})
