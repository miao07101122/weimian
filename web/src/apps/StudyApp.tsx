// 「学习」：背单词 + 暂停App。首页两块卡片，点进去各是一页。
import React, { useEffect, useRef, useState } from 'react';
import { CalendarBlank, CaretRight, ChartBar, HandPalm, ListBullets, Minus, Plus } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';
import { ScheduleApi, VocabApi, type ScheduleOverview, type VocabToday } from '../lib/studyBackend';
import { phoneNotice } from './studyLogic';
import { CARD, NIGHT, Note, PAPER, StudyHeader, errorText } from './studyUi';
import { ReviewPage } from './StudyReview';
import { WordsPage } from './StudyWords';
import { StatsPage } from './StudyStats';
import { PausePage, cachedPauseOverview, loadPauseOverview } from './StudyPause';
import { SchedulePage, scheduleSummary } from './StudySchedule';

type Page = 'home' | 'review' | 'words' | 'stats' | 'pause' | 'schedule';

const pauseSummary = (overview: ReturnType<typeof cachedPauseOverview>) => {
  if (!overview) return '看看手机上哪些 App 在歇';
  const { data } = overview;
  if (data.phone.state === 'offline') return '暂时连不上手机';
  if (data.active.length) {
    const names = data.active.slice(0, 2).map(item => item.label).join('、');
    return `${names}${data.active.length > 2 ? ` 等 ${data.active.length} 个` : ''}正在歇`;
  }
  const notice = phoneNotice(data.phone);
  return notice && !notice.canPause ? notice.title : '想专心一会儿，就让它先歇着';
};

const StudyHome: React.FC<{ go: (page: Page) => void; onExit: () => void }> = ({ go, onExit }) => {
  const [today, setToday] = useState<VocabToday | null>(null);
  const [error, setError] = useState('');
  const [perDay, setPerDay] = useState<number | null>(null);
  const [exam, setExam] = useState('');
  const [pause, setPause] = useState(cachedPauseOverview);
  const [schedule, setSchedule] = useState<ScheduleOverview | null>(null);
  const saveTimer = useRef(0);

  const loadToday = () => VocabApi.today().then(d => { setToday(d); setPerDay(d.new_per_day); setExam(d.exam_date ?? ''); setError(''); }).catch(e => setError(errorText(e)));
  useEffect(() => {
    void loadToday();
    loadPauseOverview().then(setPause).catch(() => {});
    ScheduleApi.overview().then(setSchedule).catch(() => {});
    return () => window.clearTimeout(saveTimer.current);
  }, []);

  // 每天新词数：点加减先改数字，停手半秒再存。
  const changePerDay = (delta: number) => {
    const next = Math.max(0, Math.min(100, (perDay ?? 15) + delta));
    setPerDay(next);
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      VocabApi.setNewPerDay(next).then(r => { setPerDay(r.new_per_day); void loadToday(); }).catch(e => setError(errorText(e)));
    }, 500);
  };

  // 考试日：选了日期或清空就马上存，存完重新拿今天的复习。
  const changeExam = (value: string) => {
    setExam(value);
    VocabApi.setExamDate(value).then(r => { setExam(r.exam_date); void loadToday(); }).catch(e => setError(errorText(e)));
  };

  const s = today?.stats;
  const due = today?.due.length ?? 0;
  const fresh = today?.new.length ?? 0;
  const ahead = today?.ahead?.length ?? 0;
  const left = due + fresh + ahead;
  return (
    <div className={`min-h-full ${PAPER} pb-12`}>
      <StudyHeader title="学习" onBack={onExit} backLabel="退出学习" />
      <main className="space-y-4 px-4">
        {error && <Note tone="error">{error}</Note>}
        <section className="overflow-hidden rounded-[28px] bg-gradient-to-br from-[#dfeadb] via-[#eef3e8] to-white px-5 pb-5 pt-5 shadow-[0_2px_12px_rgba(61,106,56,0.08)]">
          <p className="text-[11px] tracking-[0.2em] text-emerald-700/70">背单词 · 今天</p>
          <div className="mt-2 flex items-end gap-2">
            <b className="font-serif text-[64px] font-normal leading-none text-[#2f5a2b]">{today ? left : '–'}</b>
            <span className="pb-2 text-sm text-stone-500">{left ? '个要背' : today ? '都背完了' : ''}</span>
          </div>
          <p className="mt-2 text-xs text-stone-500">
            {today ? `复习 ${due} · 新词 ${fresh}${ahead ? ` · 考前提前 ${ahead}` : ''}${s ? ` · 今天评了 ${s.reviewed_today} 次` : ''}` : '读取中…'}
          </p>
          <button type="button" onClick={() => go('review')} className="mt-5 flex w-full items-center justify-center rounded-2xl bg-[#3d6a38] py-3.5 text-sm font-semibold text-white shadow-sm active:scale-[0.99]">
            {left ? '开始复习' : '去看看'}
          </button>
        </section>
        <div className="grid grid-cols-2 gap-3">
          <button type="button" onClick={() => go('words')} className={`${CARD} px-4 py-4 text-left active:bg-stone-50`}>
            <ListBullets size={20} className="text-emerald-600" />
            <b className="mt-2 block text-sm font-semibold">词表</b>
            <small className="text-[11px] text-stone-400">{s ? `${s.total} 个 · 搜索、加词` : '搜索、加词'}</small>
          </button>
          <button type="button" onClick={() => go('stats')} className={`${CARD} px-4 py-4 text-left active:bg-stone-50`}>
            <ChartBar size={20} className="text-sky-600" />
            <b className="mt-2 block text-sm font-semibold">统计</b>
            <small className="text-[11px] text-stone-400">{s ? `掌握 ${s.mastered} · 学习中 ${s.learning + s.familiar}` : '每天复习多少'}</small>
          </button>
        </div>
        <section className={`${CARD} flex items-center gap-3 px-4 py-3`}>
          <span className="min-w-0 flex-1"><b className="block text-sm font-medium">每天新词</b><small className="text-[11px] text-stone-400">每天最多学几个没学过的词</small></span>
          <button type="button" onClick={() => changePerDay(-5)} disabled={perDay === null || perDay <= 0} aria-label="少5个" className="grid h-8 w-8 place-items-center rounded-full bg-stone-100 disabled:opacity-40"><Minus size={14} /></button>
          <b className="w-8 text-center font-serif text-xl font-normal" aria-live="polite">{perDay ?? '–'}</b>
          <button type="button" onClick={() => changePerDay(5)} disabled={perDay === null || perDay >= 100} aria-label="多5个" className="grid h-8 w-8 place-items-center rounded-full bg-stone-100 disabled:opacity-40"><Plus size={14} /></button>
        </section>
        <section className={`${CARD} flex items-center gap-3 px-4 py-3`}>
          <span className="min-w-0 flex-1"><b className="block text-sm font-medium">考试日</b><small className="text-[11px] text-stone-400">{exam ? '考前每天多出一批提前词，学过的词考前都能过一遍；清空就关' : '填了以后考前每天多出一批提前词，过了这天自动关'}</small></span>
          <input type="date" value={exam} onChange={e => changeExam(e.target.value)} aria-label="考试日" className="rounded-xl bg-stone-100 px-2 py-1.5 text-sm text-stone-700" />
        </section>
        <button type="button" onClick={() => go('schedule')} className={`${CARD} flex w-full items-center gap-3 px-4 py-4 text-left active:bg-stone-50`}>
          <CalendarBlank size={22} className="text-emerald-600" />
          <span className="min-w-0 flex-1"><b className="block text-sm font-semibold">课表</b><small className="block truncate text-[11px] text-stone-400">{scheduleSummary(schedule)}</small></span>
          <CaretRight size={16} className="text-stone-300" />
        </button>
        <button type="button" onClick={() => go('pause')} className={`${NIGHT} flex w-full items-center gap-4 rounded-[28px] px-5 py-5 text-left shadow-[0_8px_24px_rgba(29,33,51,0.18)] active:scale-[0.99]`}>
          <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-white/10"><HandPalm size={24} weight="light" /></span>
          <span className="min-w-0 flex-1">
            <b className="block font-serif text-lg font-normal">暂停App</b>
            <small className="block truncate text-[12px] text-white/60">{pauseSummary(pause)}</small>
          </span>
          <CaretRight size={18} className="shrink-0 text-white/50" />
        </button>
      </main>
    </div>
  );
};

export default function StudyApp() {
  const { closeApp, names } = useShell();
  const [page, setPage] = useState<Page>('home');
  const home = () => setPage('home');
  return (
    <div key={page} className="h-full overflow-y-auto text-stone-800">
      {page === 'home' && <StudyHome go={setPage} onExit={closeApp} />}
      {page === 'review' && <ReviewPage companion={names.companion} onBack={home} onWords={() => setPage('words')} />}
      {page === 'words' && <WordsPage companion={names.companion} onBack={home} />}
      {page === 'stats' && <StatsPage onBack={home} />}
      {page === 'pause' && <PausePage companion={names.companion} onBack={home} />}
      {page === 'schedule' && <SchedulePage companion={names.companion} onBack={home} />}
    </div>
  );
}
