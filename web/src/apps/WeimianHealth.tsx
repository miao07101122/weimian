// 健康：手环 / 心情 / 经期 三页。心情日历是从情侣空间搬来的（同一份数据）。
import React, { useState } from 'react';
import { ArrowLeft, ArrowsClockwise, Drop, Smiley, Watch } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';
import HealthBand from './HealthBand';
import HealthMood from './HealthMood';
import HealthPeriod from './HealthPeriod';

type Tab = 'band' | 'mood' | 'period';
const TABS: { id: Tab; label: string; icon: React.ReactNode }[] = [
  { id: 'band', label: '手环', icon: <Watch size={15} /> },
  { id: 'mood', label: '心情', icon: <Smiley size={15} /> },
  { id: 'period', label: '经期', icon: <Drop size={15} /> },
];
// 记住上次看的是哪一页（只在这次打开的浏览器里）。
const TAB_KEY = 'weimian_health_tab';
const savedTab = (): Tab => {
  try { const v = sessionStorage.getItem(TAB_KEY); return v === 'mood' || v === 'period' ? v : 'band'; } catch { return 'band'; }
};

const WeimianHealth: React.FC = () => {
  const { closeApp, names, userProfile } = useShell();
  const [tab, setTab] = useState<Tab>(savedTab);
  const [round, setRound] = useState(0);
  const pick = (next: Tab) => { setTab(next); try { sessionStorage.setItem(TAB_KEY, next); } catch { /* 存不了就算了 */ } };
  const people = { companion: names.companion, user: userProfile.name || names.user };
  return (
    <div className="h-full overflow-y-auto bg-page pb-16 text-stone-800">
      <header className="sticky top-0 z-20 bg-page/90 px-4 pb-2 pt-4 backdrop-blur">
        <div className="flex h-12 items-center">
          <button onClick={closeApp} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm" aria-label="返回"><ArrowLeft size={20} /></button>
          <h1 className="flex-1 text-center text-base font-semibold">健康</h1>
          <button onClick={() => setRound(r => r + 1)} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm" aria-label="刷新"><ArrowsClockwise size={18} /></button>
        </div>
        <div className="mt-1 grid grid-cols-3 gap-1 rounded-2xl bg-white p-1 shadow-card" role="tablist">
          {TABS.map(t => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => pick(t.id)}
              className={`flex items-center justify-center gap-1 rounded-xl py-2 text-[13px] transition-colors ${tab === t.id ? 'bg-rose-50 font-medium text-rose-500' : 'text-stone-500'}`}>
              {t.icon}{t.label}
            </button>
          ))}
        </div>
      </header>
      <div key={`${tab}-${round}`} className="animate-fade-in">
        {tab === 'band' ? <HealthBand /> : tab === 'mood' ? <HealthMood names={people} /> : <HealthPeriod companion={people.companion} />}
      </div>
    </div>
  );
};
export default WeimianHealth;
