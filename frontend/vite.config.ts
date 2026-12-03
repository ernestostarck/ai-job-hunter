import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Development server: http://localhost:5173, forwarding /api to the API container on 127.0.0.1:8000.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
});
