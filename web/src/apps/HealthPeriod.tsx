// 健康 · 经期：每天一个"今天是经期"开关，能补标/改一段（开始和结束），日历上画经期、预测、排卵期、排卵日。
// 预测全在 lib/periodPredict.ts，只是估算（Home 后端 backend/period.py 有同一套算法给伴侣用）。
// 伴侣也能看到：manage_period 工具能看、能帮她标；近况里经期中或离下次不超过 3 天时多一行。
import React, { useEffect, useMemo, useState } from 'react';
import { CalendarBlank, Drop, Info, PencilSimple, Plus, ShieldCheck } from '@phosphor-icons/react';
import { WeimianBackend, type WeimianDayRange } from '../lib/weimianBackend';
import { addDays, dayLabel, diffDays, localToday, md } from '../lib/dates';
import { DEFAULT_CYCLE, DEFAULT_PERIOD, dayKind, forecast, statusText, type PeriodRun } from '../lib/periodPredict';
import { Card, MonthGrid, Notice, Sheet, Switch } from './HealthUi';

type Editing = { run: PeriodRun | null; start: string; end: string; ongoing: boolean };
const MAX_DAYS = 15;

const CELL: Record<string, string> = {
  period: 'bg-rose-400 text-white font-medium',
  predicted: 'border border-dashed border-rose-300 text-rose-400',
  ovulation: 'bg-accent-400 text-white font-medium',
  fertile: 'bg-accent-100 text-accent-600',
};

/** 把一句话里的数字放大（"距下次经期约 21 天"） */
const BigNumbers: React.FC<{ text: string }> = ({ text }) => (
  <>{text.split(/(\d+)/).map((part, i) => /^\d+$/.test(part)
    ? <b key={i} className="mx-1 font-serif text-5xl font-normal text-rose-500">{part}</b>
    : <span key={i}>{part}</span>)}</>
);

const HealthPeriod: React.FC<{ companion: string }> = ({ companion }) => {
  const [days, setDays] = useState<string[] | null>(null);
  const [today, setToday] = useState(localToday());
  const [failed, setFailed] = useState(false);
  const [month, setMonth] = useState(localToday().slice(0, 7));
  const [picked, setPicked] = useState<string | null>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    WeimianBackend.periodDays()
      .then(data => { setDays(data.days); if (data.today) setToday(data.today); })
      .catch(() => { setFailed(true); setDays([]); });
  }, []);

  const f = useMemo(() => forecast(days || [], today), [days, today]);
  const marked = useMemo(() => new Set(days || []), [days]);
  const status = statusText(f);
  const runOf = (day: string) => f.runs.find(r => day >= r.start && day <= r.end) || null;
  const upcoming = f.cycles.find(c => c.fertileEnd >= today) || null;

  const change = async (body: { mark?: WeimianDayRange[]; unmark?: WeimianDayRange[] }) => {
    if (busy) return false;
    setBusy(true); setError('');
    try { const data = await WeimianBackend.changePeriodDays(body); setDays(data.days); if (data.today) setToday(data.today); return true; }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); return false; }
    finally { setBusy(false); }
  };
  const toggleDay = (day: string, on: boolean) => change(on ? { mark: [{ start: day }] } : { unmark: [{ start: day }] });

  const startEdit = (run: PeriodRun | null) => {
    setPicked(null); setError('');
    setEditing(run
      ? { run, start: run.start, end: run.end, ongoing: run.ongoing }
      : { run: null, start: today, end: today, ongoing: true });
  };
  const saveEdit = async () => {
    if (!editing) return;
    const end = editing.ongoing ? today : editing.end;
    if (!editing.start || !end) { setError('开始和结束日期都要选。'); return; }
    if (editing.start > today || end > today) { setError('还没到的日子不能标。'); return; }
    if (end < editing.start) { setError('结束不能早于开始。'); return; }
    if (diffDays(end, editing.start) + 1 > MAX_DAYS) { setError(`一段最多 ${MAX_DAYS} 天，检查一下日期。`); return; }
    const ok = await change({ unmark: editing.run ? [{ start: editing.run.start, end: editing.run.end }] : [], mark: [{ start: editing.start, end }] });
    if (ok) { setEditing(null); setMonth(editing.start.slice(0, 7)); }
  };
  const removeRun = async (run: PeriodRun) => {
    if (!confirm(`删掉 ${md(run.start)} 开始的这一段？`)) return;
    if (await change({ unmark: [{ start: run.start, end: run.end }] })) { setEditing(null); setPicked(null); }
  };

  if (days === null) return <p className="py-20 text-center text-sm text-stone-400">读取中…</p>;
  const pickedRun = picked ? runOf(picked) : null;
  const pickedKind = picked ? dayKind(picked, f, marked) : null;
  const history = [...f.runs].reverse().slice(0, 8);

  return (
    <div>
      {failed && <Notice title="读取失败" detail="等会儿点右上角刷新再看看。" />}
      <section className="mx-4 mt-3 rounded-[28px] bg-gradient-to-b from-rose-100 via-rose-50 to-white px-5 pb-5 pt-6 text-center">
        <p className="text-xs tracking-[0.2em] text-rose-400">{f.runs.length ? '经期' : '经期记录'}</p>
        <p className="my-2 flex items-baseline justify-center text-base text-stone-600"><BigNumbers text={status.title} /></p>
        <p className="text-[11px] leading-5 text-stone-400">{status.detail}</p>
        {f.usedDefaults && f.runs.length > 0 && <p className="mx-auto mt-2 w-fit rounded-full bg-white/80 px-3 py-1 text-[11px] text-amber-700">数据少，先按常见值估（周期{DEFAULT_CYCLE}天、经期{DEFAULT_PERIOD}天）</p>}
        <div className="mt-4 flex items-center gap-3 rounded-2xl bg-white/85 px-4 py-3 text-left shadow-sm">
          <Drop size={20} weight={marked.has(today) ? 'fill' : 'regular'} className="shrink-0 text-rose-400" />
          <span className="min-w-0 flex-1"><b className="block text-sm font-medium text-stone-700">今天是经期</b><small className="text-[11px] text-stone-400">{marked.has(today) ? '已标上，结束那天不用再开' : '来了就打开，每天一次'}</small></span>
          <Switch label="今天是经期" on={marked.has(today)} disabled={busy} onChange={on => void toggleDay(today, on)} />
        </div>
        {error && !editing && !picked && <p className="mt-2 text-xs text-rose-600">{error}</p>}
      </section>

      {upcoming && (
        <p className="mx-6 mt-3 text-center text-xs leading-5 text-stone-500">
          {today >= upcoming.fertileStart
            ? <>现在是估计的排卵期，排卵日约 <b className="font-medium text-accent-500">{md(upcoming.ovulation)}</b>（到 {md(upcoming.fertileEnd)}）</>
            : <>下次排卵日约 <b className="font-medium text-accent-500">{md(upcoming.ovulation)}</b>，排卵期 {md(upcoming.fertileStart)}–{md(upcoming.fertileEnd)}</>}
        </p>
      )}

      <div className="mx-4 mt-3 flex gap-2">
        <button onClick={() => startEdit(null)} className="flex flex-1 items-center justify-center gap-1.5 rounded-2xl bg-white py-3 text-xs text-rose-500 shadow-card"><Plus size={14} />补标一段</button>
        {f.runs.length > 0 && <button onClick={() => startEdit(f.runs[f.runs.length - 1])} className="flex flex-1 items-center justify-center gap-1.5 rounded-2xl bg-white py-3 text-xs text-stone-500 shadow-card"><PencilSimple size={14} />改最近这段</button>}
      </div>

      <Card>
        <MonthGrid month={month} today={today} onMonth={setMonth} onDay={day => { setError(''); setPicked(day); }}
          dayClass={() => 'grid h-11 place-items-center'}
          renderDay={(day, n) => {
            const kind = dayKind(day, f, marked);
            return <span className={`grid h-9 w-9 place-items-center rounded-full text-[13px] ${kind ? CELL[kind] : 'text-stone-600'} ${day === today ? 'ring-2 ring-stone-700 ring-offset-1' : ''}`}>{n}</span>;
          }} />
        <div className="mt-3 flex flex-wrap justify-center gap-x-4 gap-y-1 text-[11px] text-stone-500">
          <span className="flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full bg-rose-400" />经期</span>
          <span className="flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full border border-dashed border-rose-300" />预测经期</span>
          <span className="flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full bg-accent-100" />排卵期</span>
          <span className="flex items-center gap-1"><i className="h-2.5 w-2.5 rounded-full bg-accent-400" />排卵日</span>
        </div>
      </Card>

      {f.runs.length > 0 && (
        <Card title="我的规律" icon={<CalendarBlank size={15} />}>
          <div className="grid grid-cols-3 text-center">
            <span><b className="block font-serif text-[28px] font-normal leading-none text-rose-500">{f.cycleLength}</b><small className="mt-1 block text-[11px] text-stone-400">平均周期(天)</small></span>
            <span><b className="block font-serif text-[28px] font-normal leading-none text-rose-500">{f.periodLength}</b><small className="mt-1 block text-[11px] text-stone-400">平均经期(天)</small></span>
            <span><b className="block font-serif text-[28px] font-normal leading-none text-rose-500">{f.runs.length}</b><small className="mt-1 block text-[11px] text-stone-400">记过几次</small></span>
          </div>
          <p className="mt-3 text-[11px] leading-5 text-stone-400">{f.usedDefaults ? '记满三次以上就按你自己的规律算。' : `按最近 ${f.cycleSamples} 个周期算，太短（<15天）或太长（>60天）的不算。`}</p>
          <ul className="mt-3 divide-y divide-stone-100 border-t border-stone-100">
            {history.map((run, i) => {
              const prev = f.runs[f.runs.length - 2 - i];
              return (
                <li key={run.start}>
                  <button onClick={() => startEdit(run)} className="flex w-full items-center gap-3 py-2.5 text-left">
                    <i className="h-2 w-2 shrink-0 rounded-full bg-rose-300" />
                    <span className="flex-1 text-sm text-stone-600">{md(run.start)}{run.end !== run.start ? ` – ${md(run.end)}` : ''}{run.start.slice(0, 4) !== today.slice(0, 4) ? <small className="ml-1 text-stone-400">{run.start.slice(0, 4)}</small> : null}</span>
                    <small className="text-[11px] text-stone-400">{run.ongoing ? '进行中' : `${run.length}天`}{prev ? ` · 隔${diffDays(run.start, prev.start)}天` : ''}</small>
                  </button>
                </li>
              );
            })}
          </ul>
        </Card>
      )}

      <section className="mx-4 mt-3 space-y-2 rounded-3xl bg-stone-50 px-4 py-4 text-[11px] leading-5 text-stone-500">
        <p className="flex gap-2"><Info size={15} className="mt-0.5 shrink-0 text-stone-400" /><span>预测、排卵日和排卵期都是按记录推算的<b className="font-medium text-stone-600">估算</b>：排卵日按下次经期前14天算，排卵期是排卵日前5天到后1天。每个人、每个月都会变，<b className="font-medium text-stone-600">不能当避孕依据</b>，身体不舒服或者一直不准请去看医生。</span></p>
        <p className="flex gap-2"><ShieldCheck size={15} className="mt-0.5 shrink-0 text-stone-400" /><span>{companion}也能看到这些记录，你跟TA说来了，TA也能帮你标。经期中或快到的那几天，TA看到的近况里会多一行提醒。</span></p>
      </section>

      {picked && (
        <Sheet title={dayLabel(picked, today) === '今天' ? '今天' : md(picked)} onClose={() => setPicked(null)}>
          {picked > today ? (
            <p className="text-sm leading-6 text-stone-500">{pickedKind === 'predicted' ? '估计这几天来经期。' : pickedKind === 'ovulation' ? '估计是排卵日。' : pickedKind === 'fertile' ? '估计在排卵期里。' : '这天没有预测。'}<br /><small className="text-stone-400">都是估算，到了那天再按实际的标。</small></p>
          ) : (
            <>
              <div className="flex items-center gap-3 rounded-2xl bg-stone-50 px-4 py-3">
                <span className="min-w-0 flex-1 text-sm text-stone-700">这天是经期</span>
                <Switch label="这天是经期" on={marked.has(picked)} disabled={busy} onChange={on => void toggleDay(picked, on)} />
              </div>
              {pickedRun ? (
                <div className="mt-3 rounded-2xl bg-rose-50/70 px-4 py-3 text-xs leading-5 text-stone-600">
                  <p>这一段：{md(pickedRun.start)}{pickedRun.end !== pickedRun.start ? ` – ${md(pickedRun.end)}` : ''}，{pickedRun.ongoing ? '可能还没结束' : `${pickedRun.length}天`}</p>
                  <div className="mt-2 flex gap-2">
                    <button onClick={() => startEdit(pickedRun)} className="rounded-full bg-white px-3 py-1.5 text-rose-500 shadow-sm">改开始/结束</button>
                    <button onClick={() => void removeRun(pickedRun)} disabled={busy} className="rounded-full bg-white px-3 py-1.5 text-stone-400 shadow-sm">删掉这段</button>
                  </div>
                </div>
              ) : (
                <button onClick={() => { setPicked(null); setError(''); setEditing({ run: null, start: picked, end: addDays(picked, Math.min(DEFAULT_PERIOD, diffDays(today, picked) + 1) - 1), ongoing: false }); }}
                  className="mt-3 w-full rounded-2xl bg-rose-50 py-3 text-xs text-rose-500">从这天开始标一段…</button>
              )}
              {pickedKind && pickedKind !== 'period' && <p className="mt-3 text-[11px] text-stone-400">{pickedKind === 'ovulation' ? '估计是排卵日' : pickedKind === 'fertile' ? '估计在排卵期里' : '估计是经期'}（估算）</p>}
              {error && <p className="mt-3 text-xs text-rose-600">{error}</p>}
            </>
          )}
        </Sheet>
      )}

      {editing && (
        <Sheet title={editing.run ? '改这一段' : '标一段经期'} onClose={() => { setEditing(null); setError(''); }}>
          <label className="mb-1 block text-xs text-stone-400">开始</label>
          <input type="date" value={editing.start} max={today} onChange={e => setEditing({ ...editing, start: e.target.value })} className="mb-3 w-full rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none" aria-label="开始日期" />
          <label className="mb-1 flex items-center text-xs text-stone-400">结束
            <span className="ml-auto flex items-center gap-1.5 text-stone-500">还没结束<Switch label="还没结束" on={editing.ongoing} onChange={on => setEditing({ ...editing, ongoing: on, end: on ? today : editing.end })} /></span>
          </label>
          {!editing.ongoing && <input type="date" value={editing.end} min={editing.start} max={today} onChange={e => setEditing({ ...editing, end: e.target.value })} className="mb-3 mt-1 w-full rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none" aria-label="结束日期" />}
          <p className="mb-4 mt-2 text-[11px] text-stone-400">
            {editing.start && (editing.ongoing ? today : editing.end) >= editing.start ? `一共 ${diffDays(editing.ongoing ? today : editing.end, editing.start) + 1} 天` : ''}
            {editing.ongoing ? '，到今天为止；之后每天用上面的开关标。' : '。'}
          </p>
          {error && <p className="mb-3 text-xs text-rose-600">{error}</p>}
          <div className="flex gap-2">
            {editing.run && <button onClick={() => void removeRun(editing.run!)} disabled={busy} className="rounded-xl bg-stone-100 px-4 text-xs text-stone-500 disabled:opacity-40">删掉</button>}
            <button onClick={() => void saveEdit()} disabled={busy} className="flex-1 rounded-xl bg-rose-400 py-3 text-sm font-semibold text-white disabled:opacity-40">{busy ? '保存中…' : '保存'}</button>
          </div>
        </Sheet>
      )}
    </div>
  );
};
export default HealthPeriod;
