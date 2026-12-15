/**
 * 桌面上的游客模式提示：说明数据只存在本机浏览器，并提供「重置示例数据」。
 * 只在 isGuestMode() 为真时由 Launcher 渲染。
 */
import React, { useState } from 'react';
import { ArrowCounterClockwise, X } from '@phosphor-icons/react';
import { resetGuestData } from './store';

const HIDE_KEY = 'weimian-guest-banner-hidden';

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
    <div role="note" aria-label="游客模式说明" className="flex animate-fade-in items-center gap-2 rounded-2xl border border-black/5 bg-white/80 px-3 py-2 text-[11px] leading-4 text-stone-700 shadow-sm backdrop-blur-xl">
      <span className="h-2 w-2 shrink-0 rounded-full bg-amber-400" />
      <span className="min-w-0 flex-1"><b className="font-semibold">游客模式</b> · 不用注册，所有记录只存在这台设备的浏览器里</span>
      <button type="button" onClick={() => void reset()} disabled={busy} className="flex shrink-0 items-center gap-1 rounded-full bg-stone-800 px-2.5 py-1.5 text-[11px] text-white disabled:opacity-50">
        <ArrowCounterClockwise size={12} />重置示例数据
      </button>
      <button type="button" onClick={hide} aria-label="收起游客模式说明" className="shrink-0 rounded-full p-1 text-stone-500"><X size={14} /></button>
    </div>
  );
};

export default GuestBanner;
