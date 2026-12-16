/**
 * 桌面首屏的游客模式说明：清楚写明这是纯前端演示、数据只在本机浏览器、
 * 可自带 API Key 体验真模型，并给出「真记忆后端演示」和 README 的入口。
 * 只在 isGuestMode() 为真时由 Launcher 渲染；gh-pages 游客站和公网演示实例都会显示。
 */
import React, { useState } from 'react';
import { ArrowCounterClockwise, ArrowSquareOut, X } from '@phosphor-icons/react';
import { resetGuestData } from './store';

const HIDE_KEY = 'weimian-guest-banner-hidden';
// 真记忆后端演示页：演示实例构建时设成同源的 /demo/memory/；
// 其它部署（如 GitHub Pages 游客站）用公网演示地址，保证一眼能看到真后端。
const DEMO_MEMORY_URL = (import.meta.env.VITE_DEMO_MEMORY_URL as string | undefined)?.trim() || 'https://154.8.172.222/demo/memory/';
const README_URL = 'https://github.com/miao07101122/weimian#readme';

export const GuestBanner: React.FC = () => {
  const [hidden, setHidden] = useState(() => { try { return sessionStorage.getItem(HIDE_KEY) === '1'; } catch { return false; } });
  const [busy, setBusy] = useState(false);
  if (hidden) return null;

  const hide = () => { try { sessionStorage.setItem(HIDE_KEY, '1'); } catch { /* 无痕模式 */ } setHidden(true); };
  const reset = async () => {
    if (busy) return;
    if (!window.confirm('重置示例数据？你在游客模式里的所有聊天、记忆、计划、学习记录都会被清掉，换回一份新的示例数据。')) return;
    setBusy(true);
    try {
      await resetGuestData();
    } finally {
      // 整页刷新，让所有应用（包括名字、头像缓存）都重新读一遍本地数据。
      window.location.reload();
    }
  };

  return (
    <div role="note" aria-label="游客模式说明" className="animate-fade-in rounded-2xl border border-amber-300/70 bg-amber-50/90 px-3 py-2.5 text-[11px] leading-[1.6] text-amber-900 shadow-sm backdrop-blur-xl">
      <div className="flex items-start gap-2">
        <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-amber-500" />
        <div className="min-w-0 flex-1">
          <div className="font-semibold">纯前端演示（游客模式）</div>
          <div>数据只存在浏览器里，没有连真后端；填入自己的 API Key 可体验真模型对话；完整后端与一键部署见 <a href={README_URL} target="_blank" rel="noreferrer" className="font-medium underline underline-offset-2">README</a>。</div>
          <a href={DEMO_MEMORY_URL} target="_blank" rel="noreferrer" className="mt-1.5 inline-flex items-center gap-1 rounded-full bg-amber-900 px-2.5 py-1 font-semibold text-white">
            查看真记忆后端演示 <ArrowSquareOut size={12} />
          </a>
        </div>
        <button type="button" onClick={hide} aria-label="收起游客模式说明" className="shrink-0 rounded-full p-1 text-amber-700"><X size={14} /></button>
      </div>
      <div className="mt-2 flex justify-end">
        <button type="button" onClick={() => void reset()} disabled={busy} className="flex items-center gap-1 rounded-full bg-white/80 px-2.5 py-1 text-[11px] text-amber-900 ring-1 ring-amber-200 disabled:opacity-50">
          <ArrowCounterClockwise size={12} />重置示例数据
        </button>
      </div>
    </div>
  );
};

export default GuestBanner;
