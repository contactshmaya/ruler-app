import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// Local dev mode only: everything on 127.0.0.1; /api goes to the local engine server (server/app.py).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // RULER_API_PORT: a second, synthetic-only copy can run next to the owner's (tests, screenshots)
    proxy: { '/api': { target: `http://127.0.0.1:${process.env.RULER_API_PORT ?? '8765'}`, changeOrigin: false } },
  },
  preview: { host: '127.0.0.1' },
  test: { include: ['src/**/*.test.ts'] },
});
