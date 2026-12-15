// 学习 → 背单词 → 统计：词表里各状态多少、最近两周每天复习多少、连续几天、接下来要复习多少。
import React, { useEffect, useState } from 'react';
import { VocabApi, type VocabHistory, type VocabStatus } from '../lib/studyBackend';
import { STATUS_NAMES } from './studyLogic';
import { CARD, Note, PAPER, StudyHeader, errorText } from './studyUi';

const BAR: Record<VocabStatus, string> = { new: 'bg-stone-300', learning: 'bg-amber-300', familiar: 'bg-sky-300', mastered: 'bg-emerald-400' };
const STATUSES: VocabStatus[] = ['mastered', 'familiar', 'learning', 'new'];
const WEEK = '日一二三四五六';
const weekday = (day: string) => WEEK[new Date(`${day}T12:00:00`).getDay()];

const Big: React.FC<{ value: React.ReactNode; label: string }> = ({ value, label }) => (
  <span className="flex-1 text-center"><b className="block font-serif text-[30px] font-normal leading-none text-stone-800">{value}</b><small className="mt-1.5 block text-[11px] text-stone-400">{label}</small></span>
);

export const StatsPage: React.FC<{ onBack: () => void }> = ({ onBack }) => {
  const [data, setData] = useState<VocabHistory | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { VocabApi.stats(14).then(setData).catch(e => setError(errorText(e))); }, []);
  const s = data?.stats;
  const peak = Math.max(1, ...(data?.days || []).map(d => d.know + d.fuzzy + d.forgot));
  const today = data?.days.at(-1);
  const upcomingPeak = Math.max(1, ...(data?.upcoming || []).map(u => u.count));

  return (
    <div className={`min-h-full ${PAPER} pb-12`}>
      <StudyHeader title="统计" onBack={onBack} />
      <main className="space-y-4 px-4">
        {error && <Note tone="error">{error}</Note>}
        {!data && !error && <p className="py-14 text-center text-sm text-stone-400">读取中…</p>}
        {s && data && (
          <>
            <section className={`${CARD} px-4 py-5`}>
              <div className="flex"><Big value={s.total} label="词表里" /><Big value={s.mastered} label="掌握了" /><Big value={data.streak} label="连续天数" /></div>
              <div className="mt-5 flex h-2.5 overflow-hidden rounded-full bg-stone-100">
                {STATUSES.map(k => s[k] > 0 && <i key={k} className={BAR[k]} style={{ width: `${(s[k] / Math.max(1, s.total)) * 100}%` }} />)}
              </div>
              <div className="mt-3 grid grid-cols-4 gap-1 text-center text-[11px] text-stone-500">
                {STATUSES.map(k => <span key={k}><i className={`mr-1 inline-block h-2 w-2 rounded-full ${BAR[k]}`} />{STATUS_NAMES[k]} {s[k]}</span>)}
              </div>
            </section>

            <section className={`${CARD} px-4 py-4`}>
              <h2 className="text-xs text-stone-400">今天</h2>
              <div className="mt-3 grid grid-cols-4 gap-2 text-center">
                {[['评了', s.reviewed_today, 'text-stone-800'], ['认识', s.today.know || 0, 'text-[#3d6a38]'], ['模糊', s.today.fuzzy || 0, 'text-[#87621a]'], ['不认识', s.today.forgot || 0, 'text-[#9a3b2e]']].map(([label, n, color]) => (
                  <span key={label as string}><b className={`block font-serif text-2xl font-normal ${color}`}>{n}</b><small className="text-[11px] text-stone-400">{label}</small></span>
                ))}
              </div>
              <p className="mt-3 text-center text-[11px] text-stone-400">新学了 {today?.new || 0} 个词 · 还有 {s.due_today} 个今天要复习</p>
            </section>

            <section className={`${CARD} px-4 py-4`}>
              <h2 className="text-xs text-stone-400">最近两周每天复习</h2>
              <div className="mt-4 flex h-32 items-end gap-1.5" aria-label="最近两周每天复习次数">
                {data.days.map((d, i) => {
                  const sum = d.know + d.fuzzy + d.forgot;
                  return (
                    <span key={d.day} className="flex h-full flex-1 flex-col items-center justify-end" title={`${d.day}：认识${d.know} 模糊${d.fuzzy} 不认识${d.forgot} 新学${d.new}`}>
                      {sum > 0 && <small className="mb-1 text-[9px] text-stone-400">{sum}</small>}
                      <span className="flex w-full flex-col-reverse overflow-hidden rounded-md bg-stone-100" style={{ height: `${Math.max(4, (sum / peak) * 100)}%` }}>
                        {(['know', 'fuzzy', 'forgot'] as const).map(g => d[g] > 0 && <i key={g} className={g === 'know' ? 'bg-emerald-300' : g === 'fuzzy' ? 'bg-amber-200' : 'bg-rose-200'} style={{ height: `${(d[g] / sum) * 100}%` }} />)}
                      </span>
                      <small className={`mt-1.5 text-[10px] ${i === data.days.length - 1 ? 'font-semibold text-stone-700' : 'text-stone-400'}`}>{i === data.days.length - 1 ? '今' : weekday(d.day)}</small>
                    </span>
                  );
                })}
              </div>
              <div className="mt-3 flex justify-center gap-4 text-[11px] text-stone-400">
                <span><i className="mr-1 inline-block h-2 w-2 rounded-sm bg-emerald-300" />认识</span>
                <span><i className="mr-1 inline-block h-2 w-2 rounded-sm bg-amber-200" />模糊</span>
                <span><i className="mr-1 inline-block h-2 w-2 rounded-sm bg-rose-200" />不认识</span>
              </div>
            </section>

            <section className={`${CARD} px-4 py-4`}>
              <h2 className="text-xs text-stone-400">接下来要复习</h2>
              <div className="mt-3 grid grid-cols-8 gap-1 text-center">
                {data.upcoming.map((u, i) => (
                  <span key={u.day} className="flex flex-col items-center">
                    <span className="flex h-12 w-full items-end justify-center"><i className="block w-3 rounded-full bg-sky-200" style={{ height: `${u.count ? Math.max(12, (u.count / upcomingPeak) * 100) : 0}%` }} /></span>
                    <b className="mt-1 text-xs font-medium text-stone-700">{u.count}</b>
                    <small className="text-[10px] text-stone-400">{i === 0 ? '今天' : i === 1 ? '明天' : `周${weekday(u.day)}`}</small>
                  </span>
                ))}
              </div>
            </section>
          </>
        )}
      </main>
    </div>
  );
};
