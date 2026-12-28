import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig(({ mode }) => {
  const isDemo = mode === 'demo' || process.env.VITE_DEMO_MODE === 'true';
  const apiTarget = process.env.DRAWING_API_URL || 'http://127.0.0.1:8790';
  return {
    base: process.env.VITE_BASE_PATH || (isDemo ? '/drawing-studio/' : '/'),
    publicDir: isDemo ? 'demo-assets' : 'public',
    define: {
      __DEMO_MODE__: JSON.stringify(isDemo),
    },
    plugins: [react(), tailwindcss()],
    server: {
      proxy: {
        '/mcp': { target: apiTarget, changeOrigin: false },
        '/api': { target: apiTarget, changeOrigin: true },
        '/v1': { target: apiTarget, changeOrigin: true },
        '/comfy': { target: apiTarget, changeOrigin: true, ws: true },
      },
    },
  };
});
