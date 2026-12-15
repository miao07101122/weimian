/**
 * 游客版完整记忆页的共用小部件和数据钩子（各标签面板共用）。
 * 数据都在浏览器本地：记忆在游客数据里，记忆页其余数据在 memoryExtra。
 */
import React, { useCallback, useEffect, useState } from 'react';
import { useShell } from '../shell/ShellContext';
import { dayOf, type GuestMemory } from './seed';
import { guestState, onGuestChange, onGuestReset } from './store';
import { loadExtra, onExtraChange, type MemoryExtra } from './memoryExtra';

const pad = (n: number) => String(n).padStart(2, '0');
export const fmtTime = (sec: number) => { const d = new Date(sec * 1000); return `${dayOf(sec)} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
export const KIND_LABEL: Record<GuestMemory['kind'], string> = { scene: '场景', fact: '事实', carry: '随身' };

/** 本地记忆列表（新改的在前）；重置示例数据、记忆页数据变化时自动重读。 */
export function useGuestMemories(): [GuestMemory[], () => Promise<void>] {
  const [items, setItems] = useState<GuestMemory[]>([]);
  const reload = useCallback(async () => {
    const s = await guestState();
    setItems(s.memories.map(m => ({ ...m, tags: [...m.tags], evidence: [...m.evidence] })).sort((a, b) => b.updated_at - a.updated_at));
  }, []);
  useEffect(() => {
    void reload();
    const offReset = onGuestReset(() => { void reload(); });
    const offExtra = onExtraChange(() => { void reload(); });
    // 聊天里调工具写记忆走 mutateGuest，提交后才通知，避免读到旧数据
    const offChange = onGuestChange(() => { void reload(); });
    return () => { offReset(); offExtra(); offChange(); };
  }, [reload]);
  return [items, reload];
}

/** 记忆页其余数据（历史、记忆稿、召回、模型……）；变化时重渲染。 */
export function useExtra(): MemoryExtra {
  const [, setTick] = useState(0);
  useEffect(() => onExtraChange(() => setTick(t => t + 1)), []);
  return loadExtra();
}

/** 包一层操作：出错时把中文原因弹出来，成功时给个提示。 */
export function useAction() {
  const { addToast } = useShell();
  const [busy, setBusy] = useState(false);
  const run = useCallback(async (fn: () => unknown | Promise<unknown>, done?: string): Promise<boolean> => {
    setBusy(true);
    try {
      await fn();
      if (done) addToast(done, 'success');
      return true;
    } catch (error) {
      addToast(error instanceof Error ? error.message : '没成功，再试一次', 'error');
      return false;
    } finally {
      setBusy(false);
    }
  }, [addToast]);
  return { run, busy };
}

export const Head: React.FC<{ title: string; note?: string; eyebrow?: string }> = ({ title, note, eyebrow }) => (
  <header className="mb-3">
    {eyebrow && <p className="text-[10px] text-stone-400">{eyebrow}</p>}
    <h2 className="text-base font-semibold">{title}</h2>
    {note && <p className="mt-1 text-[11px] leading-5 text-stone-500">{note}</p>}
  </header>
);

export const SubHead: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <h3 className="mb-2 mt-5 text-xs font-semibold text-stone-500">{children}</h3>
);

export const Card: React.FC<{ children: React.ReactNode; className?: string; label?: string }> = ({ children, className = '', label }) => (
  <section aria-label={label} className={`rounded-2xl bg-white p-4 shadow-sm ${className}`}>{children}</section>
);

export const Empty: React.FC<{ text: string; sub?: string }> = ({ text, sub }) => (
  <div className="py-10 text-center"><p className="text-sm text-stone-400">{text}</p>{sub && <p className="mt-1 text-[11px] text-stone-400">{sub}</p>}</div>
);

export const Chip: React.FC<{ children: React.ReactNode; tone?: 'plain' | 'violet' | 'amber' | 'rose' | 'green' }> = ({ children, tone = 'plain' }) => {
  const cls = { plain: 'bg-stone-100 text-stone-600', violet: 'bg-violet-100 text-violet-700', amber: 'bg-amber-100 text-amber-700', rose: 'bg-rose-100 text-rose-700', green: 'bg-emerald-100 text-emerald-700' }[tone];
  return <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] ${cls}`}>{children}</span>;
};

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'main' | 'ghost' | 'danger' };
export const Btn: React.FC<BtnProps> = ({ variant = 'ghost', className = '', type = 'button', ...rest }) => {
  const cls = { main: 'bg-stone-800 text-white', ghost: 'bg-stone-100 text-stone-700', danger: 'bg-rose-50 text-rose-600' }[variant];
  return <button type={type} className={`rounded-full px-3 py-1.5 text-xs disabled:opacity-50 ${cls} ${className}`} {...rest} />;
};

export const Field: React.FC<{ label: string; hint?: string; children: React.ReactNode }> = ({ label, hint, children }) => (
  <label className="block text-xs text-stone-600">
    <span>{label}</span>{hint && <small className="ml-1 text-[10px] text-stone-400">{hint}</small>}
    <div className="mt-1">{children}</div>
  </label>
);
export const inputCls = 'w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm outline-none focus:border-stone-400';

/** 「游客模式本机模拟」的统一提示条。 */
export const DemoNote: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <p className="mb-3 rounded-xl bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-800">{children}</p>
);

/** 把文本存成文件下载（导出用）。 */
export function downloadText(filename: string, text: string): void {
  const blob = new Blob([text], { type: 'application/json;charset=utf-8' });
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 0);
}
