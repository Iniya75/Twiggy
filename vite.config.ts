
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const backend = process.env.BACKEND_PROXY_TARGET || 'http://127.0.0.1:8002';

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': backend,
      '/health': backend,
      '/ws': {
        target: backend,
        ws: true,
      },
    },
  },
});
