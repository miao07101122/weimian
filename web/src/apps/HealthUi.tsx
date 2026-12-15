// 健康应用里几页共用的小部件：卡片、底部弹层、开关、月历。样子和情侣空间那几页一致。
import React from 'react';
import { CaretLeft, CaretRight, X } from '@phosphor-icons/react';
import { daysInMonth, pad2, shiftMonth, weekdayOf } from '../lib/dates';

export const Card: React.FC<{ title?: string; icon?: React.ReactNode; right?: React.ReactNode; className?: string; children: React.ReactNode }> = ({ title, icon, right, className = '', children }) => (
  <section className={`mx-4 mt-3 rounded-3xl bg-white px-4 py-4 shadow-card ${className}`}>
    {(title || right) && (
      <div className="mb-3 flex items-center gap-1.5">
        {icon && <span className="text-stone-400">{icon}</span>}
        <b className="flex-1 text-[13px] font-medium text-stone-600">{title}</b>
        {right}
      </div>
    )}
    {children}
  </section>
);

export const Notice: React.FC<{ title: string; detail?: string; icon?: React.ReactNode; action?: React.ReactNode }> = ({ title, detail, icon, action }) => (
  <div className="mx-4 mt-3 flex gap-3 rounded-2xl bg-amber-50 px-4 py-3 text-amber-900">
    {icon && <span className="mt-0.5 shrink-0 text-amber-500">{icon}</span>}
    <div className="min-w-0 flex-1 text-xs leading-5">
      <b className="block text-[13px] font-medium">{title}</b>
      {detail && <p className="text-amber-800/80">{detail}</p>}
      {action}
    </div>
  </div>
);

export const Sheet: React.FC<{ title: string; onClose: () => void; children: React.ReactNode }> = ({ title, onClose, children }) => (
  <div className="fixed inset-0 z-40 flex items-end bg-black/30" onClick={onClose}>
    <section className="max-h-[85%] w-full animate-slide-up overflow-y-auto rounded-t-[28px] bg-white px-5 pb-8 pt-5" onClick={e => e.stopPropagation()}>
      <div className="mb-4 flex items-center">
        <b className="flex-1 text-base">{title}</b>
        <button onClick={onClose} className="grid h-8 w-8 place-items-center rounded-full bg-stone-100" aria-label="关闭"><X size={16} /></button>
      </div>
      {children}
    </section>
  </div>
);

export const Switch: React.FC<{ on: boolean; onChange: (on: boolean) => void; disabled?: boolean; label: string }> = ({ on, onChange, disabled, label }) => (
  <button
    type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
    className={`relative h-7 w-12 shrink-0 rounded-full transition-colors disabled:opacity-50 ${on ? 'bg-rose-400' : 'bg-stone-200'}`}
  >
    <span className={`absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition-all ${on ? 'left-[22px]' : 'left-0.5'}`} />
  </button>
);

const WEEK = '日一二三四五六';

/** 一个月的日历：顶上可以前后翻月；每天的样子由 renderDay 决定（拿到的是外层按钮里的内容）。 */
export const MonthGrid: React.FC<{
  month: string;
  today: string;
  onMonth: (month: string) => void;
  onDay: (day: string) => void;
  renderDay: (day: string, n: number) => React.ReactNode;
  dayClass?: (day: string) => string;
}> = ({ month, today, onMonth, onDay, renderDay, dayClass }) => {
  const first = weekdayOf(`${month}-01`);
  const count = daysInMonth(month);
  const [y, m] = month.split('-').map(Number);
  const thisMonth = today.slice(0, 7);
  return (
    <div>
      <div className="mb-3 flex items-center">
        <button onClick={() => onMonth(shiftMonth(month, -1))} className="grid h-8 w-8 place-items-center rounded-full bg-stone-50 text-stone-500" aria-label="上个月"><CaretLeft size={16} /></button>
        <b className="flex-1 text-center text-[15px] font-medium text-stone-700">{y !== Number(thisMonth.slice(0, 4)) ? `${y}年` : ''}{m}月</b>
        {month !== thisMonth && <button onClick={() => onMonth(thisMonth)} className="mr-2 rounded-full bg-rose-50 px-2.5 py-1 text-[11px] text-rose-500">回到本月</button>}
        <button onClick={() => onMonth(shiftMonth(month, 1))} className="grid h-8 w-8 place-items-center rounded-full bg-stone-50 text-stone-500" aria-label="下个月"><CaretRight size={16} /></button>
      </div>
      <div className="grid grid-cols-7 text-center text-[11px] text-stone-400">{WEEK.split('').map(x => <span key={x}>{x}</span>)}</div>
      <div className="mt-2 grid grid-cols-7 gap-1">
        {Array.from({ length: first }).map((_, i) => <i key={`x${i}`} />)}
        {Array.from({ length: count }, (_, i) => i + 1).map(n => {
          const day = `${month}-${pad2(n)}`;
          return (
            <button key={day} onClick={() => onDay(day)} aria-label={day} className={`relative min-w-0 rounded-xl ${dayClass ? dayClass(day) : ''}`}>
              {renderDay(day, n)}
            </button>
          );
        })}
      </div>
    </div>
  );
};
