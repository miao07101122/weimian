// 学习 App 几页共用的小零件：顶栏、底部弹层、提示条。配色：纸色底、白卡片、背单词用鼠尾草绿，暂停App用夜色。
import React from 'react';
import { ArrowLeft, X } from '@phosphor-icons/react';

export const PAPER = 'bg-page';
export const CARD = 'rounded-3xl bg-white shadow-card';
/** 暂停App 用的夜色，和手机上那张"在歇一会儿"的盖页一样。 */
export const NIGHT = 'bg-gradient-to-b from-[#1d2133] to-[#2f2846] text-white';
export const INPUT = 'w-full rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none placeholder:text-stone-400 focus:bg-stone-50 focus:ring-2 focus:ring-emerald-200';

export const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const StudyHeader: React.FC<{ title: string; onBack: () => void; right?: React.ReactNode; backLabel?: string }> = ({ title, onBack, right, backLabel = '返回' }) => (
  // 底色要写全：拼出来的类名 Tailwind 扫不到，顶栏会变透明。
  <header className="sticky top-0 z-20 flex h-16 items-center bg-page/90 px-4 pt-3 backdrop-blur">
    <button type="button" onClick={onBack} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm" aria-label={backLabel}><ArrowLeft size={20} /></button>
    <h1 className="flex-1 text-center text-base font-semibold">{title}</h1>
    <div className="flex min-w-9 justify-end">{right}</div>
  </header>
);

export const HeaderButton: React.FC<{ label: string; onClick: () => void; disabled?: boolean; children: React.ReactNode }> = ({ label, onClick, disabled, children }) => (
  <button type="button" onClick={onClick} disabled={disabled} aria-label={label} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm disabled:opacity-40">{children}</button>
);

/** 从底下升起来的弹层，点外面或右上角关掉。 */
export const Sheet: React.FC<{ title: string; onClose: () => void; children: React.ReactNode }> = ({ title, onClose, children }) => (
  <div className="fixed inset-0 z-40 flex items-end bg-black/30" onClick={onClose}>
    <section role="dialog" aria-label={title} className="max-h-[88%] w-full animate-slide-up overflow-y-auto rounded-t-[28px] bg-white px-5 pb-8 pt-5" onClick={e => e.stopPropagation()}>
      <div className="mb-4 flex items-center">
        <b className="flex-1 text-base">{title}</b>
        <button type="button" onClick={onClose} className="grid h-8 w-8 place-items-center rounded-full bg-stone-100" aria-label="关闭"><X size={16} /></button>
      </div>
      {children}
    </section>
  </div>
);

export const Note: React.FC<{ tone?: 'warn' | 'muted' | 'error'; children: React.ReactNode }> = ({ tone = 'muted', children }) => (
  <div role={tone === 'error' ? 'alert' : undefined} className={`rounded-2xl px-4 py-3 text-xs leading-5 ${tone === 'warn' ? 'bg-amber-50 text-amber-900' : tone === 'error' ? 'bg-rose-50 text-rose-700' : 'bg-stone-100 text-stone-600'}`}>
    {children}
  </div>
);
