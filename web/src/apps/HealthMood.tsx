// 健康 · 心情日历：从情侣空间搬过来的，数据还是同一份（couple_items kind=mood），双方都能打。
// 每天自己一条：选心情 + 可选一句话，当天和以前的都能改；TA 的只看不改，颜色不同。
import React, { useEffect, useState } from 'react';
import { Smiley, Trash } from '@phosphor-icons/react';
import { WeimianBackend, type WeimianCoupleItem } from '../lib/weimianBackend';
import { dayLabel, localToday, md } from '../lib/dates';
import { Card, MonthGrid, Sheet } from './HealthUi';

export const MOODS = ['开心', '甜蜜', '平静', '想念', '难过', '生气'];
type Names = { companion: string; user: string };

/** 旧数据心情可能只在 title 里。 */
export const moodOf = (item: WeimianCoupleItem) => String(item.metadata?.mood || item.title || '').trim();
/** 某天某人最新的一条（同一天打过两次的旧数据只认最新的）。 */
export const pickDay = (items: WeimianCoupleItem[], day: string, actor: 'user' | 'companion') =>
  items.filter(x => x.event_date === day && x.actor === actor).sort((a, b) => b.updated_at - a.updated_at)[0] || null;

const Pill: React.FC<{ item: WeimianCoupleItem }> = ({ item }) => (
  <span className={`mt-0.5 block truncate rounded-md px-1 py-px text-[10px] leading-4 ${item.actor === 'companion' ? 'bg-sky-100 text-sky-700' : 'bg-rose-100 text-rose-600'}`}>{moodOf(item)}</span>
);

const HealthMood: React.FC<{ names: Names }> = ({ names }) => {
  const today = localToday();
  const thisMonth = today.slice(0, 7);
  const [month, setMonth] = useState(thisMonth);
  const [cache, setCache] = useState<Record<string, WeimianCoupleItem[]>>({});
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [mood, setMood] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = async (m: string) => {
    try {
      const data = await WeimianBackend.coupleMonth('mood', m);
      setCache(c => ({ ...c, [m]: data.items }));
      setFailed(false);
    } catch { setFailed(true); }
  };
  useEffect(() => { void load(thisMonth); }, []);
  useEffect(() => { if (!cache[month]) void load(month); }, [month]);

  const items = cache[month] || [];
  const todayItems = cache[thisMonth] || [];
  const mine = pickDay(todayItems, today, 'user');
  const theirs = pickDay(todayItems, today, 'companion');
  const openItems = open ? cache[open.slice(0, 7)] || [] : [];
  const openMine = open ? pickDay(openItems, open, 'user') : null;
  const openTheirs = open ? pickDay(openItems, open, 'companion') : null;

  const openDay = (day: string) => {
    if (day > today) return;
    const all = cache[day.slice(0, 7)] || [];
    const own = pickDay(all, day, 'user');
    setOpen(day); setMood(own ? moodOf(own) : ''); setNote(own?.content || ''); setError('');
  };
  const save = async () => {
    if (!open || !mood || busy) return;
    setBusy(true); setError('');
    try {
      const body = { title: mood, content: note.trim(), event_date: open, metadata: { ...(openMine?.metadata || {}), mood } };
      if (openMine) await WeimianBackend.updateCoupleItem(openMine.id, body);
      else await WeimianBackend.addCoupleItem({ kind: 'mood', ...body });
      await load(open.slice(0, 7));
      setOpen(null);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!open || !openMine || busy || !confirm('删掉这天的心情？')) return;
    setBusy(true);
    try { await WeimianBackend.deleteCoupleItem(openMine.id); await load(open.slice(0, 7)); setOpen(null); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };

  const counts = (actor: 'user' | 'companion') => {
    const tally = new Map<string, number>();
    const seen = new Set<string>();
    for (const item of items.filter(x => x.actor === actor)) {
      const key = String(item.event_date);
      if (seen.has(key)) continue;
      seen.add(key);
      tally.set(moodOf(item), (tally.get(moodOf(item)) || 0) + 1);
    }
    return [...tally.entries()].sort((a, b) => b[1] - a[1]);
  };
  const notes = items.filter(x => x.content.trim()).sort((a, b) => String(a.event_date).localeCompare(String(b.event_date)) || a.created_at - b.created_at);
  const choices = mood && !MOODS.includes(mood) ? [...MOODS, mood] : MOODS;

  return (
    <div>
      <section className="mx-4 mt-3 rounded-[28px] bg-gradient-to-b from-rose-100 via-rose-50 to-white px-5 pb-5 pt-5">
        <p className="text-center text-xs tracking-[0.2em] text-rose-400">今天的心情</p>
        <div className="mt-3 grid grid-cols-2 gap-3">
          <button onClick={() => openDay(today)} className="rounded-2xl bg-white/80 px-3 py-3 text-left shadow-sm active:bg-white">
            <small className="text-[11px] text-stone-400">{names.user}</small>
            {mine ? <><b className="mt-0.5 block text-lg font-medium text-rose-500">{moodOf(mine)}</b>{mine.content && <p className="mt-0.5 line-clamp-2 text-[11px] leading-4 text-stone-500">{mine.content}</p>}</>
              : <b className="mt-0.5 flex items-center gap-1 text-sm font-medium text-rose-400"><Smiley size={16} />打个卡</b>}
          </button>
          <div className="rounded-2xl bg-white/60 px-3 py-3">
            <small className="text-[11px] text-stone-400">{names.companion}</small>
            {theirs ? <><b className="mt-0.5 block text-lg font-medium text-sky-600">{moodOf(theirs)}</b>{theirs.content && <p className="mt-0.5 line-clamp-2 text-[11px] leading-4 text-stone-500">{theirs.content}</p>}</>
              : <p className="mt-1 text-sm text-stone-300">还没打</p>}
          </div>
        </div>
      </section>
      {failed && <p className="mx-4 mt-3 rounded-2xl bg-amber-50 px-4 py-3 text-xs text-amber-800">读取失败，等会儿再刷新看看。</p>}

      <Card>
        <MonthGrid month={month} today={today} onMonth={setMonth} onDay={openDay}
          dayClass={day => `min-h-[3.6rem] border p-1 text-left ${day === today ? 'border-rose-200 bg-rose-50/40' : 'border-stone-100'} ${day > today ? 'opacity-40' : ''}`}
          renderDay={(day, n) => {
            const u = pickDay(items, day, 'user');
            const c = pickDay(items, day, 'companion');
            return <><span className={`block text-[11px] ${day === today ? 'font-semibold text-rose-500' : 'text-stone-500'}`}>{n}</span>{u && <Pill item={u} />}{c && <Pill item={c} />}</>;
          }} />
        <div className="mt-3 flex justify-center gap-5 text-[11px] text-stone-400">
          <span className="flex items-center gap-1"><i className="h-2 w-2 rounded-full bg-rose-300" />{names.user}</span>
          <span className="flex items-center gap-1"><i className="h-2 w-2 rounded-full bg-sky-300" />{names.companion}</span>
        </div>
      </Card>

      {items.length > 0 && (
        <Card title="这个月">
          {(['user', 'companion'] as const).map(actor => {
            const list = counts(actor);
            return list.length ? (
              <p key={actor} className="mb-2 flex flex-wrap items-center gap-1.5 text-xs last:mb-0">
                <span className="w-12 shrink-0 truncate text-stone-400">{actor === 'user' ? names.user : names.companion}</span>
                {list.map(([m, n]) => <span key={m} className={`rounded-full px-2 py-0.5 ${actor === 'user' ? 'bg-rose-50 text-rose-500' : 'bg-sky-50 text-sky-600'}`}>{m} {n}</span>)}
              </p>
            ) : null;
          })}
          {notes.length > 0 && (
            <ol className="mt-3 space-y-2 border-t border-stone-100 pt-3">
              {notes.map(item => (
                <li key={item.id} className="text-[13px] leading-5 text-stone-600">
                  <small className={`mr-1.5 ${item.actor === 'companion' ? 'text-sky-500' : 'text-rose-400'}`}>{md(String(item.event_date))} {item.actor === 'companion' ? names.companion : names.user} · {moodOf(item)}</small>
                  {item.content}
                </li>
              ))}
            </ol>
          )}
        </Card>
      )}
      <p className="mx-6 mt-6 text-center text-[11px] text-stone-300">{names.companion}也能看到、也会来打卡</p>

      {open && (
        <Sheet title={open === today ? '今天的心情' : `${dayLabel(open, today)}的心情`} onClose={() => setOpen(null)}>
          {openTheirs && (
            <p className="mb-4 rounded-2xl bg-sky-50 px-4 py-3 text-[13px] leading-5 text-sky-800">
              <small className="mr-1 text-sky-500">{names.companion}：</small><b className="font-medium">{moodOf(openTheirs)}</b>{openTheirs.content && <span className="ml-1 text-sky-700">{openTheirs.content}</span>}
            </p>
          )}
          <div className="mb-3 grid grid-cols-3 gap-2">
            {choices.map(x => <button key={x} onClick={() => setMood(x)} className={`rounded-xl py-2.5 text-sm ${mood === x ? 'bg-rose-400 text-white' : 'bg-stone-100 text-stone-600'}`}>{x}</button>)}
          </div>
          <input value={note} onChange={e => setNote(e.target.value)} maxLength={60} placeholder="想说一句吗（可不写）" aria-label="一句话" className="mb-4 w-full rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none" />
          {error && <p className="mb-3 text-xs text-rose-600">{error}</p>}
          <div className="flex gap-2">
            {openMine && <button onClick={() => void remove()} disabled={busy} className="grid w-12 place-items-center rounded-xl bg-rose-50 text-rose-400 disabled:opacity-40" aria-label="删除"><Trash size={18} /></button>}
            <button onClick={() => void save()} disabled={busy || !mood} className="flex-1 rounded-xl bg-rose-400 py-3 text-sm font-semibold text-white disabled:opacity-40">{busy ? '保存中…' : openMine ? '改好了' : '打卡'}</button>
          </div>
        </Sheet>
      )}
    </div>
  );
};
export default HealthMood;
