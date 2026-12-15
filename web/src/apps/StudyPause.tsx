// 学习 → 暂停App：她自己让手机上的某个 App 歇一会儿；看正在暂停的（还剩多久、谁设的），可以提前恢复。
// 手机服务连不上、手机没开无障碍时只显示说明，不报错。
import React, { useEffect, useState } from 'react';
import { ArrowsClockwise, HandPalm, Moon, WarningCircle, WifiSlash } from '@phosphor-icons/react';
import { WeimianApiError } from '../lib/weimianBackend';
import { PauseApi, type PauseChoice, type PauseItem, type PauseOverview } from '../lib/studyBackend';
import { useNow } from '../shell/useNow';
import { ACCESSIBILITY_STEPS, RECENT_STATE_TEXT, clockText, durShort, leftText, phoneNotice, rangeText, setByText } from './studyLogic';
import { CARD, HeaderButton, INPUT, NIGHT, Note, PAPER, StudyHeader, errorText } from './studyUi';

const DURATIONS = [15, 30, 60, 120];
// 首页和这页共用一份，切回来先显示上次的，再静悄悄刷新。
let pauseCache: { data: PauseOverview; offset: number } | null = null;

export const loadPauseOverview = async () => {
  const data = await PauseApi.overview();
  // 服务器和手机时钟可能差一点，剩余时间按服务器的"现在"算。
  pauseCache = { data, offset: data.now - Date.now() / 1000 };
  return pauseCache;
};
export const cachedPauseOverview = () => pauseCache;

const PhoneNoticeCard: React.FC<{ notice: NonNullable<ReturnType<typeof phoneNotice>> }> = ({ notice }) => (
  <section className={`rounded-3xl px-4 py-4 ${notice.tone === 'warn' ? 'bg-amber-50 text-amber-900' : 'bg-stone-100 text-stone-600'}`}>
    <b className="flex items-center gap-2 text-sm">{notice.tone === 'warn' ? <WarningCircle size={18} /> : <WifiSlash size={18} />}{notice.title}</b>
    {notice.body && <p className="mt-1.5 text-xs leading-5 opacity-85">{notice.body}</p>}
    {'steps' in notice && notice.steps && (
      <>
        <ol className="mt-2.5 space-y-1.5 text-xs leading-5">
          {ACCESSIBILITY_STEPS.map((step, i) => <li key={step} className="flex gap-2"><span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-white/70 text-[10px] font-semibold">{i + 1}</span><span>{step}</span></li>)}
        </ol>
        <p className="mt-2.5 text-[11px] leading-5 opacity-70">「暂停App」只看现在前台是哪个 App，不读屏幕上的内容。打开以后回来刷新一下。</p>
      </>
    )}
  </section>
);

export const PausePage: React.FC<{ companion: string; onBack: () => void }> = ({ companion, onBack }) => {
  const [state, setState] = useState(pauseCache);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [app, setApp] = useState('');
  const [typing, setTyping] = useState(false);
  const [minutes, setMinutes] = useState(30);
  const [custom, setCustom] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const [choices, setChoices] = useState<PauseChoice[]>([]);
  const clock = useNow();

  const load = async () => {
    setLoading(true);
    try { setState(await loadPauseOverview()); setLoadError(''); }
    catch (e) { setLoadError(errorText(e)); }
    finally { setLoading(false); }
  };
  useEffect(() => {
    void load();
    const onVisible = () => { if (document.visibilityState === 'visible') void load(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, []);

  const data = state?.data;
  const nowSec = clock.getTime() / 1000 + (state?.offset || 0);
  // 有一个到点了就重新读一次，让它挪到"最近"里。
  const expired = data?.active.some(item => item.until && item.until <= nowSec);
  useEffect(() => { if (expired && !loading) { const t = window.setTimeout(() => void load(), 1500); return () => window.clearTimeout(t); } }, [expired]);

  const notice = data ? phoneNotice(data.phone) : null;
  const canPause = Boolean(data) && (!notice || notice.canPause);
  const limits = data?.limits;
  const full = Boolean(data && limits && data.active.length >= limits.max_active);
  const pausedLabels = new Set(data?.active.map(item => item.label));
  const chosenMinutes = custom ? Number(custom) : minutes;

  const submit = async (target = app.trim()) => {
    if (!target) { setError('先选一个 App。'); return; }
    if (!limits || !Number.isInteger(chosenMinutes) || chosenMinutes < limits.min_minutes || chosenMinutes > limits.max_minutes) {
      setError(`时长要在 ${limits?.min_minutes ?? 1} 到 ${limits?.max_minutes ?? 240} 分钟之间。`); return;
    }
    setBusy('pause'); setError(''); setDone(''); setChoices([]);
    try {
      const r = await PauseApi.pause(target, chosenMinutes, message.trim());
      setDone(`${r.label}歇 ${chosenMinutes} 分钟，到 ${clockText(r.until)}。手机一分钟内生效${r.stale ? '（手机好一会儿没上报了，要等它联网）' : ''}。`);
      setApp(''); setTyping(false); setMessage(''); setCustom('');
      await load();
    } catch (e) {
      const list = e instanceof WeimianApiError && Array.isArray(e.body.choices) ? (e.body.choices as PauseChoice[]) : [];
      setChoices(list);
      setError(errorText(e));
    } finally { setBusy(''); }
  };

  const resume = async (item: PauseItem) => {
    const who = item.set_by === 'companion' ? `（这是${companion}设的）` : '';
    if (!confirm(`现在就让「${item.label}」恢复？${who}`)) return;
    setBusy(item.id); setError(''); setDone('');
    try { await PauseApi.resume(item.id); setDone(`${item.label}恢复了，手机一分钟内撤掉盖页。`); await load(); }
    catch (e) { setError(errorText(e)); }
    finally { setBusy(''); }
  };

  return (
    <div className={`min-h-full ${PAPER} pb-12`}>
      <StudyHeader title="暂停App" onBack={onBack} right={<HeaderButton label="刷新" onClick={() => void load()} disabled={loading}><ArrowsClockwise size={18} className={loading ? 'animate-spin' : ''} /></HeaderButton>} />
      <main className="space-y-4 px-4">
        {loadError && <Note tone="error">{loadError}</Note>}
        {!data && !loadError && <p className="py-14 text-center text-sm text-stone-400">正在问手机…</p>}
        {notice && <PhoneNoticeCard notice={notice} />}
        {done && <p className="rounded-2xl bg-emerald-50 px-4 py-3 text-xs leading-5 text-emerald-800">{done}</p>}
        {data && data.active.length === 0 && canPause && (
          <section className={`${NIGHT} flex items-center gap-3.5 rounded-3xl px-5 py-5`}>
            <Moon size={28} weight="light" className="shrink-0 text-amber-100" />
            <span><b className="block font-serif text-lg font-normal">现在没有 App 在歇</b></span>
          </section>
        )}
        {data && data.active.length > 0 && (
          <section className="space-y-3">
            <h2 className="px-1 text-xs text-stone-400">正在歇着</h2>
            {data.active.map(item => (
              <article key={item.id} className={`${NIGHT} rounded-3xl px-5 py-5 shadow-[0_10px_28px_rgba(29,33,51,0.22)]`}>
                <div className="flex items-start gap-3">
                  <span className="min-w-0 flex-1">
                    <b className="block truncate font-serif text-[22px] font-normal">{item.label}</b>
                    <small className="mt-1 block text-[11px] text-white/55">{setByText(item, { companion })}{item.until ? ` · 到 ${clockText(item.until, clock)}` : ''}</small>
                  </span>
                  <span className="shrink-0 text-right">
                    {item.state === 'resuming' ? <b className="text-sm font-normal text-white/70">恢复中</b> : (
                      <>
                        <small className="block text-[10px] text-white/50">{item.state === 'pending' ? '等手机同步 · 还剩' : '还剩'}</small>
                        <b className="font-serif text-[24px] font-normal leading-tight">{item.until ? leftText(item.until, nowSec) : `${item.minutes_left ?? '?'} 分钟`}</b>
                      </>
                    )}
                  </span>
                </div>
                {item.message && <p className="mt-3 rounded-2xl bg-white/[0.08] px-3.5 py-2.5 font-serif text-[14px] leading-6 text-white/85">「{item.message}」</p>}
                <div className="mt-4 flex items-center gap-2">
                  <small className="flex-1 text-[11px] text-white/50">{[item.opened ? `打开过 ${item.opened} 次` : '', item.emergency_used ? '用过急用' : ''].filter(Boolean).join(' · ')}</small>
                  {item.state === 'resuming'
                    ? <small className="text-[11px] text-white/55">手机一分钟内撤掉</small>
                    : <button type="button" onClick={() => void resume(item)} disabled={Boolean(busy)} className="rounded-full bg-white/15 px-4 py-1.5 text-xs disabled:opacity-40">{busy === item.id ? '恢复中…' : '提前恢复'}</button>}
                </div>
              </article>
            ))}
          </section>
        )}
        {data && canPause && (
          <section className={`${CARD} px-4 py-4`}>
            <h2 className="text-sm font-semibold text-stone-700">让一个 App 歇一会儿</h2>
            <p className="mt-3 text-xs text-stone-400">选哪个</p>
            {data.apps.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-2">
                {data.apps.map(a => {
                  const paused = pausedLabels.has(a.label);
                  const on = !typing && app === a.label;
                  return (
                    <button key={a.label} type="button" disabled={paused} aria-pressed={on} onClick={() => { setApp(a.label); setTyping(false); setChoices([]); setError(''); }} className={`max-w-[48%] rounded-2xl px-3 py-2 text-left disabled:opacity-40 ${on ? 'bg-[#2f2846] text-white' : 'bg-stone-100 text-stone-700'}`}>
                      <b className="block truncate text-xs font-medium">{a.label}</b>
                      <small className={`block text-[10px] ${on ? 'text-white/60' : 'text-stone-400'}`}>{paused ? '正在歇' : a.minutes !== null ? `今天 ${durShort(a.minutes)}` : '以前停过'}</small>
                    </button>
                  );
                })}
                <button type="button" aria-pressed={typing} onClick={() => { setTyping(true); setApp(''); setChoices([]); }} className={`rounded-2xl px-3 py-2 text-xs ${typing ? 'bg-[#2f2846] text-white' : 'bg-stone-100 text-stone-500'}`}>别的…</button>
              </div>
            )}
            {(typing || data.apps.length === 0) && <input value={app} onChange={e => { setApp(e.target.value); setChoices([]); }} maxLength={200} placeholder="App 的名字，比如：抖音" aria-label="App 名字" className={`${INPUT} mt-2`} />}
            <p className="mt-4 text-xs text-stone-400">歇多久</p>
            <div className="mt-2 grid grid-cols-5 gap-1.5">
              {DURATIONS.map(m => {
                const on = !custom && minutes === m;
                return <button key={m} type="button" aria-pressed={on} onClick={() => { setMinutes(m); setCustom(''); }} className={`rounded-xl py-2 text-xs ${on ? 'bg-[#2f2846] text-white' : 'bg-stone-100 text-stone-600'}`}>{m < 60 ? `${m}分钟` : `${m / 60}小时`}</button>;
              })}
              <input value={custom} onChange={e => setCustom(e.target.value.replace(/\D/g, '').slice(0, 3))} inputMode="numeric" placeholder="自定" aria-label="自定分钟数" className={`min-w-0 rounded-xl py-2 text-center text-xs outline-none ${custom ? 'bg-[#2f2846] text-white' : 'bg-stone-100 text-stone-600 placeholder:text-stone-400'}`} />
            </div>
            {custom && <small className="mt-1.5 block px-1 text-[11px] text-stone-400">{custom} 分钟（{limits?.min_minutes}~{limits?.max_minutes}）</small>}
            <p className="mt-4 text-xs text-stone-400">打开它时看到的话（可不写）</p>
            <input value={message} onChange={e => setMessage(e.target.value)} maxLength={limits?.message_limit || 80} placeholder="比如：作业写完再刷" aria-label="打开时看到的话" className={`${INPUT} mt-2`} />
            {error && <p className="mt-3 text-xs text-rose-600">{error}</p>}
            {choices.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-2">
                {choices.map(c => <button key={c.app} type="button" onClick={() => { setApp(c.label); void submit(c.app); }} className="rounded-2xl border border-[#2f2846]/15 bg-white px-3 py-2 text-left"><b className="block text-xs font-medium">{c.label}</b><small className="block text-[10px] text-stone-400">{c.app}</small></button>)}
              </div>
            )}
            <button type="button" onClick={() => void submit()} disabled={full || !app.trim() || Boolean(busy)} className={`${NIGHT} mt-4 flex w-full items-center justify-center gap-2 rounded-xl py-3 text-sm font-semibold disabled:opacity-40`}>
              <HandPalm size={18} />
              <span className="truncate">{busy === 'pause' ? '正在发给手机…' : full ? `已经停了 ${limits?.max_active} 个` : app.trim() ? `让${app.trim()}歇 ${chosenMinutes || '?'} 分钟` : '先选一个 App'}</span>
            </button>
            
          </section>
        )}
        {data && data.recent.length > 0 && (
          <section>
            <h2 className="mb-2 px-1 text-xs text-stone-400">最近</h2>
            <ul className={`${CARD} divide-y divide-stone-100 px-4`}>
              {data.recent.map(item => (
                <li key={item.id} className="flex items-center gap-3 py-3">
                  <span className="min-w-0 flex-1">
                    <b className="block truncate text-sm font-medium text-stone-700">{item.label}</b>
                    <small className="block truncate text-[11px] text-stone-400">{[rangeText(item, clock), setByText(item, { companion })].filter(Boolean).join(' · ')}</small>
                  </span>
                  <small className="shrink-0 text-right text-[11px] leading-4 text-stone-400">{RECENT_STATE_TEXT[item.state] || item.status_text}{item.opened > 0 && <span className="block">打开过 {item.opened} 次</span>}</small>
                </li>
              ))}
            </ul>
          </section>
        )}
        {data?.phone.last_report && !data.phone.stale && <p className="pt-2 text-center text-[11px] text-stone-300">手机{data.phone.last_report}上报</p>}
      </main>
    </div>
  );
};
