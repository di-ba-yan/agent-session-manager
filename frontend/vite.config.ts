import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const backendPort = loadEnv(mode, '.', '').BACKEND_PORT ?? '8055'

  return {
    plugins: [react()],
    server: {
      port: 5055,
      proxy: { '/api': `http://127.0.0.1:${backendPort}` },
    },
  }
})
