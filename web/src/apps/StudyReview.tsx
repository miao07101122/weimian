// 学习 → 背单词 → 复习：一张张卡片，点开看释义，评"不认识/模糊/认识"，可以撤销。
import React, { useEffect, useRef, useState } from 'react';
import { ArrowCounterClockwise, CheckCircle } from '@phosphor-icons/react';
import { VocabApi, type VocabGrade, type VocabStats } from '../lib/studyBackend';
import { diffAnswer, gradeFront, nextSeenText, restoreFront, resumeSession, sessionTotal, type ReviewSession } from './studyLogic';
import { CARD, Note, PAPER, StudyHeader, errorText } from './studyUi';

// 复习进度留在内存里：切到别的页面再回来接着背（同一天有效）。
let reviewCache: ReviewSession | null = null;
const MODE_KEY = 'weimian-study-review-mode';
const GRADES: { key: VocabGrade; label: string; className: string }[] = [
  { key: 'forgot', label: '不认识', className: 'bg-[#f7e0da] text-[#9a3b2e]' },
  { key: 'fuzzy', label: '模糊', className: 'bg-[#f5ebd2] text-[#87621a]' },
  { key: 'know', label: '认识', className: 'bg-[#dfecda] text-[#3d6a38]' },
];
const readMode = (): 'en' | 'zh' => { try { return localStorage.getItem(MODE_KEY) === 'zh' ? 'zh' : 'en'; } catch { return 'en'; } };
const Tag: React.FC<{ className: string; children: React.ReactNode }> = ({ className, children }) => <span className={`rounded-full px-2 py-0.5 text-[10px] ${className}`}>{children}</span>;

export const ReviewPage: React.FC<{ companion: string; onBack: () => void; onWords: () => void }> = ({ companion, onBack, onWords }) => {
  const [session, setSession] = useState<ReviewSession | null>(reviewCache);
  // 以 ref 为准：连点两下时第二下评的是真正在最前面的那张，不是上一次渲染里的。
  const current = useRef<ReviewSession | null>(reviewCache);
  const [stats, setStats] = useState<VocabStats | null>(null);
  const [shown, setShown] = useState(false);
  const [typed, setTyped] = useState('');
  const [checked, setChecked] = useState(false);
  const [mode, setMode] = useState(readMode);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const writes = useRef<Promise<void>>(Promise.resolve());
  // 评分先在页面上翻过去，再按顺序存；撤销排在没存完的评分后面，不会撤错词。
  const enqueue = (task: () => Promise<void>) => { writes.current = writes.current.then(task, task); };
  const replace = (next: ReviewSession) => { current.current = next; reviewCache = next; setSession(next); };
  const update = (fn: (s: ReviewSession) => ReviewSession) => { if (current.current) replace(fn(current.current)); };
  const bump = (by: number) => setStats(prev => (prev ? { ...prev, reviewed_today: Math.max(0, prev.reviewed_today + by) } : prev));

  const load = async (extra: number) => {
    setLoading(true);
    try {
      await writes.current;
      const data = await VocabApi.today(extra);
      const prev = current.current;
      // 换了一天，"再来10个"的数也从头算。
      replace({ ...resumeSession(prev, data.day, data.due, data.new, data.ahead ?? []), extra: prev && prev.day !== data.day ? 0 : extra });
      setStats(data.stats);
      setError('');
    } catch (e) { setError(errorText(e)); } finally { setLoading(false); }
  };
  useEffect(() => { void load(reviewCache?.extra ?? 0); }, []);

  const word = session?.queue[0];
  const grade = (g: VocabGrade) => {
    const word = current.current?.queue[0];
    if (!word) return;
    update(s => gradeFront(s, g));
    setShown(false);
    setTyped('');
    setChecked(false);
    bump(1);
    enqueue(async () => {
      try { await VocabApi.review(word.id, g); }
      catch (e) { setError(`「${word.word}」没存上，再评一次：${errorText(e)}`); update(s => restoreFront(s, word)); bump(-1); }
    });
  };
  const undo = () => {
    setBusy(true);
    enqueue(async () => {
      try { const { word: back } = await VocabApi.undo(); update(s => restoreFront(s, back)); setShown(false); bump(-1); setError(''); }
      catch (e) { setError(errorText(e)); }
      finally { setBusy(false); }
    });
  };

  // 电脑上：空格翻面，1/2/3 评分。
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
      if (e.key === ' ') { e.preventDefault(); setShown(v => !v); }
      else if (e.key === '1') grade('forgot');
      else if (e.key === '2') grade('fuzzy');
      else if (e.key === '3') grade('know');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const total = session ? sessionTotal(session) : 0;
  const done = session?.done ?? 0;
  const en = mode === 'en';
  const toggleMode = () => {
    const next = en ? 'zh' : 'en';
    setMode(next);
    setShown(false);
    setTyped('');
    setChecked(false);
    try { localStorage.setItem(MODE_KEY, next); } catch { /* 存不了就只这次 */ }
  };

  return (
    <div className={`min-h-full ${PAPER} pb-10`}>
      <StudyHeader title="复习" onBack={onBack} right={<button type="button" onClick={toggleMode} aria-label="出题方向" className="rounded-full bg-white px-3 py-2 text-xs shadow-sm">{en ? '看英文' : '看中文'}</button>} />
      <div className="px-5">
        <div className="flex items-baseline justify-between text-xs text-stone-500">
          <span>这一轮 <b className="font-semibold text-stone-700">{done}</b> / {total}</span>
          <span>{stats ? `今天一共评了 ${stats.reviewed_today} 次` : ''}</span>
        </div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-stone-200/70">
          <i className="block h-full rounded-full bg-emerald-400 transition-[width] duration-300" style={{ width: `${total ? Math.round((done / total) * 100) : 0}%` }} />
        </div>
      </div>
      <main className="px-5 pt-5">
        {error && <div className="mb-3"><Note tone="error">{error}</Note></div>}
        {word ? (
          <>
            <button type="button" onClick={() => setShown(v => !v)} aria-live="polite" className="flex min-h-[18rem] w-full flex-col items-center justify-center rounded-[28px] bg-white px-6 py-8 text-center shadow-[0_8px_28px_rgba(91,72,51,0.09)] transition-transform active:scale-[0.99]">
              <span className="flex h-5 gap-1.5">
                {word.box === 0 && <Tag className="bg-emerald-50 text-emerald-700">新词</Tag>}
                {word.added_by !== 'user' && word.added_by !== 'import' && <Tag className="bg-accent-50 text-accent-500">{companion}加的</Tag>}
              </span>
              <span lang={en ? 'en' : 'zh-CN'} className={`mt-5 max-w-full break-words font-serif leading-tight text-stone-800 ${en ? 'text-[2.5rem]' : 'text-[1.6rem]'}`}>{en ? word.word : word.meaning}</span>
              {shown ? (
                <span className="mt-6 block w-full border-t border-dashed border-stone-200 pt-5">
                  <span lang={en ? 'zh-CN' : 'en'} className={`block break-words text-stone-700 ${en ? 'text-[17px] leading-7' : 'font-serif text-[1.8rem] leading-tight'}`}>{en ? word.meaning : word.word}</span>
                  {word.example && <span lang="en" className="mt-3 block break-words text-[13px] italic leading-6 text-stone-500">{word.example}</span>}
                  {word.source && <small className="mt-3 block text-[11px] text-stone-400">{word.source}</small>}
                </span>
              ) : <small className="mt-8 text-xs text-stone-400">点一下看{en ? '释义' : '单词'}</small>}
            </button>
            {!en && (
              <div className="mt-3">
                <textarea lang="en" value={typed} onChange={e => { setTyped(e.target.value); setChecked(false); }} rows={word.word.length > 80 ? 5 : 2} placeholder="先默写英文，再点核对（可不写）" aria-label="默写" autoCapitalize="none" autoCorrect="off" className="w-full resize-none rounded-2xl bg-white px-4 py-3 text-sm outline-none shadow-sm focus:ring-2 focus:ring-emerald-200" />
                <button type="button" onClick={() => { setChecked(true); setShown(true); }} disabled={!typed.trim()} className="mt-2 w-full rounded-2xl bg-white py-2.5 text-xs text-stone-600 shadow-sm disabled:opacity-40">核对</button>
                {checked && (() => {
                  const d = diffAnswer(typed, word.word);
                  return (
                    <p lang="en" className="mt-2 rounded-2xl bg-white px-4 py-3 text-[15px] leading-7 shadow-sm">
                      {d.parts.map((p, i) => <span key={i} className={p.ok ? 'text-emerald-600' : 'text-rose-600 underline decoration-wavy'}>{p.text}{' '}</span>)}
                      {d.extra.length > 0 && <small className="block text-[11px] text-stone-400">多写了：{d.extra.join('、')}</small>}
                      <small className="block text-[11px] text-stone-400">{d.allRight ? '全对' : '红色是漏写或写错的词'}，再自己评一下分</small>
                    </p>
                  );
                })()}
              </div>
            )}
            <div className="mt-4 grid grid-cols-3 gap-2.5">
              {GRADES.map(g => (
                <button key={g.key} type="button" onClick={() => grade(g.key)} className={`rounded-2xl py-3 transition-transform active:scale-95 ${g.className}`}>
                  <b className="block text-[15px] font-semibold">{g.label}</b>
                  <small className="mt-0.5 block text-[10px] opacity-70">{nextSeenText(word, g.key)}</small>
                </button>
              ))}
            </div>
          </>
        ) : (
          <section className={`${CARD} px-6 py-12 text-center`}>
            {!session ? <p className="text-sm text-stone-400">{loading ? '读取中…' : '没读到今天的词'}</p> : (
              <>
                <CheckCircle size={44} weight="light" className="mx-auto text-emerald-400" />
                <p className="mt-3 font-serif text-2xl text-stone-800">{total ? '今天的背完了' : '现在没有要复习的词'}</p>
                <p className="mt-2 text-xs leading-5 text-stone-400">
                  {total ? `这一轮评了 ${done} 次。` : ''}
                  {stats && stats.new > 0 ? `还有 ${stats.new} 个没学过的词。` : stats && stats.total === 0 ? '词表还是空的。' : ''}
                </p>
                {stats && stats.new > 0 && <button type="button" onClick={() => void load((session.extra || 0) + 10)} disabled={loading} className="mt-5 rounded-full bg-emerald-500 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">再来 10 个新词</button>}
                {stats && stats.total === 0 && <button type="button" onClick={onWords} className="mt-5 rounded-full bg-emerald-500 px-5 py-2.5 text-sm font-semibold text-white">去加词</button>}
              </>
            )}
          </section>
        )}
        <div className="mt-5 flex justify-center">
          <button type="button" onClick={undo} disabled={busy} className="flex items-center gap-1.5 rounded-full bg-white px-4 py-2 text-xs text-stone-500 shadow-sm disabled:opacity-50"><ArrowCounterClockwise size={14} />撤销上一个</button>
        </div>
        <p className="mt-6 hidden text-center text-[11px] text-stone-300 md:block">空格翻面 · 1 不认识 · 2 模糊 · 3 认识</p>
      </main>
    </div>
  );
};
