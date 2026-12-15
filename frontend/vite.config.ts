import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// VITE_PROXY_TARGET lets the automated browser tests point the proxy at an
// isolated test backend; normal development uses the Flask server on 5001.
const proxyTarget = process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:5001';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: proxyTarget,
        changeOrigin: true,
      },
    },
  },
});
