import React from 'react';
import { createRoot } from 'react-dom/client';
import { Shell } from './shell/Shell';
import { ShellProvider } from './shell/ShellContext';
import './index.css';
import { applyTheme, getTheme } from './shell/theme';
import { isGuestMode } from './guest/store';

applyTheme(getTheme());

// 旧前端在 /next/ 注册过一个后台 Service Worker（推送保活），新前端用不到，打开时注销掉。
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations()
    .then(regs => regs.forEach(reg => { if (reg.active?.scriptURL.endsWith('/sw-keep-alive.js')) void reg.unregister(); }))
    .catch(() => {});
}

const render = () => createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ShellProvider>
      <Shell />
    </ShellProvider>
  </React.StrictMode>,
);

// 游客模式：所有 /api/* 由浏览器本地数据回答，不需要后端（GitHub Pages 用这个）。
if (isGuestMode()) {
  void import('./guest')
    .then(m => m.startGuestMode())
    .catch(error => console.error('游客模式启动失败', error))
    .finally(render);
} else {
  render();
}
