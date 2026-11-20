import { defineConfig } from 'vite';

export default defineConfig({
  server: {
    host: '127.0.0.1',
    port: 4174,
    proxy: {
      '/v1': {
        target: 'http://127.0.0.1:8766',
        changeOrigin: false
      }
    }
  },
  preview: {
    host: '127.0.0.1',
    port: 4174
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false
  }
});
