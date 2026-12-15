// 学习 → 课表：每周固定的课（不分单双周）。用户自己加、改、删，AI 伴侣也能通过工具改。
import React, { useEffect, useState } from 'react';
import { Plus, Trash } from '@phosphor-icons/react';
import { ScheduleApi, type Course, type ScheduleOverview } from '../lib/studyBackend';
import { CARD, INPUT, Note, PAPER, Sheet, StudyHeader, errorText } from './studyUi';

const DAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

/** 首页卡片上的一句话：正在上课 / 下一节 / 今天没课。 */
export const scheduleSummary = (o: ScheduleOverview | null): string => {
  if (!o) return '读取中…';
  if (!o.courses.length) return '还没加课，点进去加';
  if (o.next) return `${o.in_class ? '正在上' : '下一节'}：${o.next.start} ${o.next.name}${o.next.room ? ` · ${o.next.room}` : ''}`;
  return o.today.length ? '今天的课都上完了' : '今天没课';
};

const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="mb-3 block"><span className="mb-1 block text-xs text-stone-500">{label}</span>{children}</label>
);

export const SchedulePage: React.FC<{ companion: string; onBack: () => void }> = ({ companion, onBack }) => {
  const [data, setData] = useState<ScheduleOverview | null>(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<Course | 'new' | null>(null);
  const load = () => ScheduleApi.overview().then(d => { setData(d); setError(''); }).catch(e => setError(errorText(e)));
  useEffect(() => { void load(); }, []);
  const byDay = (n: number) => (data?.courses ?? []).filter(c => c.weekday === n);
  return (
    <div className={`min-h-full ${PAPER} pb-28`}>
      <StudyHeader title="课表" onBack={onBack} />
      <main className="space-y-4 px-4">
        {error && <Note tone="error">{error}</Note>}
        {data && <p className="px-1 text-xs text-stone-500">{data.weekday_name} {data.clock} · {scheduleSummary(data)}</p>}
        {data && data.courses.length === 0 && <p className="py-14 text-center text-sm text-stone-400">课表还是空的，点右下角加一节课。{companion}也能帮你加。</p>}
        {DAYS.map((name, i) => byDay(i + 1).length > 0 && (
          <section key={name} className={`${CARD} px-4 py-3`}>
            <b className={`text-sm ${data?.weekday === i + 1 ? 'text-emerald-700' : 'text-stone-700'}`}>{name}{data?.weekday === i + 1 ? ' · 今天' : ''}</b>
            <ul className="mt-2 divide-y divide-stone-100">
              {byDay(i + 1).map(c => (
                <li key={c.id}>
                  <button type="button" onClick={() => setEditing(c)} className="flex w-full items-start gap-3 py-2.5 text-left">
                    <span className="w-24 shrink-0 font-serif text-sm text-stone-600">{c.start}–{c.end}</span>
                    <span className="min-w-0 flex-1">
                      <b className="block truncate text-[15px] font-semibold text-stone-800">{c.name}</b>
                      <small className="block truncate text-[11px] text-stone-400">{[c.room, c.teacher, c.note].filter(Boolean).join(' · ') || ' '}{c.added_by !== 'user' ? ` · ${companion}加的` : ''}</small>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </main>
      <button type="button" onClick={() => setEditing('new')} aria-label="加课" className="fixed bottom-8 right-6 z-30 grid h-14 w-14 place-items-center rounded-full bg-emerald-500 text-white shadow-lg"><Plus size={24} /></button>
      {editing && <CourseSheet course={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); void load(); }} />}
    </div>
  );
};

const CourseSheet: React.FC<{ course: Course | null; onClose: () => void; onDone: () => void }> = ({ course, onClose, onDone }) => {
  const [name, setName] = useState(course?.name ?? '');
  const [weekday, setWeekday] = useState(course?.weekday ?? 1);
  const [start, setStart] = useState(course?.start ?? '08:00');
  const [end, setEnd] = useState(course?.end ?? '09:40');
  const [room, setRoom] = useState(course?.room ?? '');
  const [teacher, setTeacher] = useState(course?.teacher ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [warn, setWarn] = useState('');
  const save = async () => {
    if (!name.trim()) { setError('写一下课名。'); return; }
    setBusy(true); setError('');
    const fields = { name: name.trim(), weekday, start, end, room: room.trim(), teacher: teacher.trim() };
    try {
      const clash = course ? (await ScheduleApi.edit(course.id, fields)).overlaps : (await ScheduleApi.add(fields)).overlaps.flatMap(o => o.with);
      if (clash.length) { setWarn(`已保存，但和「${clash.join('、')}」时间重叠了。`); setBusy(false); return; }
      onDone();
    } catch (e) { setError(errorText(e)); setBusy(false); }
  };
  const remove = async () => {
    if (!course || !confirm(`删除「${course.name}」？`)) return;
    setBusy(true);
    try { await ScheduleApi.remove(course.id); onDone(); } catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return (
    <Sheet title={course ? '改课' : '加课'} onClose={warn ? onDone : onClose}>
      <Field label="课名"><input value={name} onChange={e => setName(e.target.value)} maxLength={60} className={INPUT} /></Field>
      <Field label="星期">
        <select value={weekday} onChange={e => setWeekday(Number(e.target.value))} className={INPUT}>{DAYS.map((d, i) => <option key={d} value={i + 1}>{d}</option>)}</select>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="上课"><input type="time" value={start} onChange={e => setStart(e.target.value)} className={INPUT} /></Field>
        <Field label="下课"><input type="time" value={end} onChange={e => setEnd(e.target.value)} className={INPUT} /></Field>
      </div>
      <Field label="教室（可不写）"><input value={room} onChange={e => setRoom(e.target.value)} maxLength={60} className={INPUT} /></Field>
      <Field label="老师（可不写）"><input value={teacher} onChange={e => setTeacher(e.target.value)} maxLength={60} className={INPUT} /></Field>
      {error && <p className="mb-3 text-xs text-rose-600">{error}</p>}
      {warn && <p className="mb-3 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-900">{warn}</p>}
      <div className="flex gap-2">
        {course && <button type="button" onClick={() => void remove()} disabled={busy} aria-label="删除" className="grid w-12 place-items-center rounded-xl bg-rose-50 text-rose-400 disabled:opacity-40"><Trash size={18} /></button>}
        <button type="button" onClick={warn ? onDone : () => void save()} disabled={busy} className="flex-1 rounded-xl bg-emerald-500 py-3 text-sm font-semibold text-white disabled:opacity-40">{warn ? '知道了' : busy ? '保存中…' : '保存'}</button>
      </div>
    </Sheet>
  );
};
