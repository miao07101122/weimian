/// <reference types="vitest" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Home 后端在同源 /next/ 下提供前端，所有 /api/* 走同一个登录态。
// 静态部署（GitHub Pages）时用 WEIMIAN_WEB_BASE 改成 /<仓库名>/，并配合 VITE_GUEST_MODE=1 开游客模式。
const base = process.env.WEIMIAN_WEB_BASE || '/next/';

export default defineConfig({
  base,
  plugins: [react()],
  build: { outDir: 'dist', emptyOutDir: true },
  server: {
    proxy: { '/api': process.env.WEIMIAN_HOME_URL || 'http://127.0.0.1:18120' },
  },
  test: { environment: 'jsdom' },
});
