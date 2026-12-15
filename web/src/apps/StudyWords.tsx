// 学习 → 背单词 → 词表：搜索、按状态筛、加词（一个个加或整段粘贴）、改、删。
import React, { useEffect, useRef, useState } from 'react';
import { MagnifyingGlass, Plus, Trash } from '@phosphor-icons/react';
import { VocabApi, type VocabKind, type VocabStats, type VocabStatus, type VocabWord } from '../lib/studyBackend';
import { STATUS_NAMES, addResultText, dueText } from './studyLogic';
import { CARD, INPUT, Note, PAPER, Sheet, StudyHeader, errorText } from './studyUi';

const PAGE = 50;
const FILTERS: (VocabStatus | '')[] = ['', 'new', 'learning', 'familiar', 'mastered'];
const KIND_FILTERS: { key: VocabKind | ''; label: string }[] = [
  { key: '', label: '全部类型' }, { key: 'word', label: '单词' }, { key: 'phrase', label: '固定搭配' },
  { key: 'sentence', label: '模板句' }, { key: 'passage', label: '整段模板' },
];
const KIND_NAMES: Record<string, string> = { phrase: '搭配', sentence: '模板句', passage: '整段' };
export const STATUS_CHIP: Record<VocabStatus, string> = {
  new: 'bg-stone-100 text-stone-500', learning: 'bg-amber-50 text-amber-700', familiar: 'bg-sky-50 text-sky-700', mastered: 'bg-emerald-50 text-emerald-700',
};
const WORD_OK = /^[A-Za-z][A-Za-z' -]*$/;
const byCompanion = (w: VocabWord) => w.added_by !== 'user' && w.added_by !== 'import';
const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="mb-3 block"><span className="mb-1 block text-xs text-stone-500">{label}</span>{children}</label>
);

export const WordsPage: React.FC<{ companion: string; onBack: () => void }> = ({ companion, onBack }) => {
  const [q, setQ] = useState('');
  const [status, setStatus] = useState<VocabStatus | ''>('');
  const [kind, setKind] = useState<VocabKind | ''>('');
  const [items, setItems] = useState<VocabWord[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<VocabStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<VocabWord | null>(null);
  const [adding, setAdding] = useState(false);
  const seq = useRef(0);

  const load = async (reset = true) => {
    const ticket = ++seq.current;
    setLoading(true);
    try {
      const data = await VocabApi.words(q, status, reset ? 0 : items.length, PAGE, kind);
      if (ticket !== seq.current) return; // 搜索词又变了，旧结果不要
      setItems(prev => (reset ? data.items : [...prev, ...data.items]));
      setTotal(data.total);
      setError('');
    } catch (e) {
      if (ticket === seq.current) setError(errorText(e));
    } finally {
      if (ticket === seq.current) { setLoading(false); setLoaded(true); }
    }
  };
  const loadStats = () => { VocabApi.stats(1).then(d => setStats(d.stats)).catch(() => {}); };
  useEffect(() => { const t = window.setTimeout(() => void load(), q ? 250 : 0); return () => window.clearTimeout(t); }, [q, status, kind]);
  useEffect(loadStats, []);
  const count = (s: VocabStatus | '') => (stats ? (s ? stats[s] : stats.total) : null);

  return (
    <div className={`min-h-full ${PAPER} pb-28`}>
      <StudyHeader title="词表" onBack={onBack} />
      <div className="sticky top-16 z-10 bg-page/95 px-4 pb-3 backdrop-blur">
        <label className="flex items-center gap-2 rounded-2xl bg-white px-4 py-2.5 shadow-sm">
          <MagnifyingGlass size={16} className="text-stone-400" />
          <input value={q} onChange={e => setQ(e.target.value)} maxLength={60} placeholder="搜单词或释义" aria-label="搜索" className="min-w-0 flex-1 bg-transparent text-sm outline-none" />
        </label>
        <div className="mt-3 flex gap-1.5 overflow-x-auto pb-0.5" aria-label="按类型筛">
          {KIND_FILTERS.map(k => (
            <button key={k.key || 'all-kinds'} type="button" onClick={() => setKind(k.key)} aria-pressed={kind === k.key} className={`shrink-0 rounded-full px-3 py-1 text-xs ${kind === k.key ? 'bg-emerald-600 text-white' : 'bg-white text-stone-500 shadow-sm'}`}>{k.label}</button>
          ))}
        </div>
        <div className="mt-2 flex gap-1.5 overflow-x-auto pb-0.5">
          {FILTERS.map(s => (
            <button key={s || 'all'} type="button" onClick={() => setStatus(s)} aria-pressed={status === s} className={`shrink-0 rounded-full px-3 py-1 text-xs ${status === s ? 'bg-stone-800 text-white' : 'bg-white text-stone-500 shadow-sm'}`}>
              {s ? STATUS_NAMES[s] : '全部'}{count(s) !== null && <span className="ml-1 opacity-60">{count(s)}</span>}
            </button>
          ))}
        </div>
      </div>
      <main className="px-4">
        {error && <div className="mb-3"><Note tone="error">{error}</Note></div>}
        {loaded && <p className="mb-2 px-1 text-[11px] text-stone-400">{q || status || kind ? `找到 ${total} 个` : `一共 ${total} 个`}</p>}
        <ul className="space-y-2">
          {items.map(w => (
            <li key={w.id}>
              <button type="button" onClick={() => setEditing(w)} className={`${CARD} flex w-full items-start gap-3 px-4 py-3.5 text-left active:bg-stone-50`}>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <b lang="en" className="truncate text-[16px] font-semibold text-stone-800">{w.word}</b>
                    <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] ${STATUS_CHIP[w.status]}`}>{STATUS_NAMES[w.status]}</span>
                    {w.kind && KIND_NAMES[w.kind] && <span className="shrink-0 rounded-full bg-accent-50 px-2 py-0.5 text-[10px] text-accent-600">{KIND_NAMES[w.kind]}</span>}
                  </span>
                  <span className="mt-0.5 block truncate text-[13px] text-stone-600">{w.meaning || '（没写释义）'}</span>
                  <small className="mt-1 flex gap-2 overflow-hidden whitespace-nowrap text-[11px] text-stone-400">
                    <span className="shrink-0">{dueText(w)}</span>
                    {byCompanion(w) && <span className="shrink-0 text-accent-400">{companion}加的</span>}
                    {w.source && <span className="truncate">{w.source}</span>}
                  </small>
                </span>
              </button>
            </li>
          ))}
        </ul>
        {loaded && items.length === 0 && !error && <p className="py-14 text-center text-sm text-stone-400">{q || status ? '没有对上的词' : '词表还是空的，点右下角加几个。'}</p>}
        {items.length < total && <button type="button" onClick={() => void load(false)} disabled={loading} className="mx-auto mt-4 block rounded-full bg-white px-5 py-2 text-xs text-stone-500 shadow-sm disabled:opacity-50">{loading ? '读取中…' : `再看 ${Math.min(PAGE, total - items.length)} 个`}</button>}
      </main>
      <button type="button" onClick={() => setAdding(true)} aria-label="加词" className="fixed right-6 z-30 grid h-14 w-14 place-items-center rounded-full bg-emerald-500 text-white shadow-lg shadow-emerald-200" style={{ bottom: 'calc(1.5rem + var(--safe-bottom))' }}><Plus size={22} /></button>
      {editing && <EditSheet word={editing} onClose={() => setEditing(null)}
        onSaved={w => { setItems(list => list.map(x => (x.id === w.id ? w : x))); setEditing(null); }}
        onDeleted={id => { setItems(list => list.filter(x => x.id !== id)); setTotal(n => Math.max(0, n - 1)); setEditing(null); loadStats(); }} />}
      {adding && <AddSheet onClose={() => setAdding(false)} onAdded={() => { void load(); loadStats(); }} />}
    </div>
  );
};

const EditSheet: React.FC<{ word: VocabWord; onClose: () => void; onSaved: (w: VocabWord) => void; onDeleted: (id: string) => void }> = ({ word, onClose, onSaved, onDeleted }) => {
  const [meaning, setMeaning] = useState(word.meaning);
  const [example, setExample] = useState(word.example);
  const [source, setSource] = useState(word.source);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const save = async () => {
    if (!meaning.trim()) { setError('释义不能空着。'); return; }
    setBusy(true); setError('');
    try { onSaved(await VocabApi.editWord(word.id, { meaning: meaning.trim(), example: example.trim(), source: source.trim() })); }
    catch (e) { setError(errorText(e)); setBusy(false); }
  };
  const remove = async () => {
    if (!confirm(`删除「${word.word}」？它的复习记录也会一起删掉。`)) return;
    setBusy(true);
    try { await VocabApi.deleteWord(word.id); onDeleted(word.id); }
    catch (e) { setError(errorText(e)); setBusy(false); }
  };
  return (
    <Sheet title={word.word} onClose={onClose}>
      <p className="-mt-2 mb-4 text-[11px] text-stone-400">
        {STATUS_NAMES[word.status]} · 复习过 {word.reviews} 次{word.reviews ? `，认识 ${word.correct} 次` : ''}{word.lapses ? `，忘过 ${word.lapses} 次` : ''} · {dueText(word)}
      </p>
      <Field label="释义"><textarea value={meaning} onChange={e => setMeaning(e.target.value)} rows={2} maxLength={300} className={`${INPUT} resize-none`} /></Field>
      <Field label="例句（可不写）"><textarea lang="en" value={example} onChange={e => setExample(e.target.value)} rows={2} maxLength={500} className={`${INPUT} resize-none`} /></Field>
      <Field label="来源（可不写）"><input value={source} onChange={e => setSource(e.target.value)} maxLength={120} placeholder="比如：卷六 · 第一章" className={INPUT} /></Field>
      {error && <p className="mb-3 text-xs text-rose-600">{error}</p>}
      <div className="flex gap-2">
        <button type="button" onClick={() => void remove()} disabled={busy} aria-label="删除" className="grid w-12 place-items-center rounded-xl bg-rose-50 text-rose-400 disabled:opacity-40"><Trash size={18} /></button>
        <button type="button" onClick={() => void save()} disabled={busy} className="flex-1 rounded-xl bg-emerald-500 py-3 text-sm font-semibold text-white disabled:opacity-40">{busy ? '保存中…' : '保存'}</button>
      </div>
    </Sheet>
  );
};

const AddSheet: React.FC<{ onClose: () => void; onAdded: () => void }> = ({ onClose, onAdded }) => {
  const [tab, setTab] = useState<'one' | 'paste'>('one');
  const [word, setWord] = useState('');
  const [meaning, setMeaning] = useState('');
  const [example, setExample] = useState('');
  const [source, setSource] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState('');
  const run = async (task: () => Promise<void>) => {
    setBusy(true); setError(''); setResult('');
    try { await task(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const addOne = () => {
    if (!WORD_OK.test(word.trim())) { setError('单词只能用英文字母，可以带空格、连字符和撇号。'); return; }
    if (!meaning.trim()) { setError('写一下释义。'); return; }
    void run(async () => {
      const r = await VocabApi.addWords([{ word: word.trim(), meaning: meaning.trim(), example: example.trim(), source: source.trim() }]);
      setResult(r.added.length ? `加好了：${r.added[0]}` : addResultText(r));
      if (r.added.length) { setWord(''); setMeaning(''); setExample(''); onAdded(); }
    });
  };
  const addPaste = () => {
    if (!text.trim()) { setError('先粘贴要加的词。'); return; }
    void run(async () => {
      const r = await VocabApi.pasteWords(text, source);
      setResult(addResultText(r));
      if (r.added.length) { setText(''); onAdded(); }
    });
  };
  return (
    <Sheet title="加词" onClose={onClose}>
      <div className="mb-4 grid grid-cols-2 gap-1 rounded-xl bg-stone-100 p-1">
        {(['one', 'paste'] as const).map(t => (
          <button key={t} type="button" onClick={() => { setTab(t); setError(''); setResult(''); }} aria-pressed={tab === t} className={`rounded-lg py-2 text-xs ${tab === t ? 'bg-white font-medium text-emerald-700 shadow-sm' : 'text-stone-500'}`}>{t === 'one' ? '一个个加' : '整段粘贴'}</button>
        ))}
      </div>
      {tab === 'one' ? (
        <>
          <Field label="单词"><input lang="en" value={word} onChange={e => setWord(e.target.value)} maxLength={60} autoCapitalize="none" autoCorrect="off" placeholder="resilient" className={INPUT} /></Field>
          <Field label="释义"><input value={meaning} onChange={e => setMeaning(e.target.value)} maxLength={300} placeholder="adj. 有韧性的" className={INPUT} /></Field>
          <Field label="例句（可不写）"><input lang="en" value={example} onChange={e => setExample(e.target.value)} maxLength={500} className={INPUT} /></Field>
        </>
      ) : (
        <Field label='每个词写成"单词（释义）"，一次可以粘贴很多'>
          <textarea value={text} onChange={e => setText(e.target.value)} rows={6} placeholder={'resilient（adj.有韧性的）\nfigure out（弄明白）'} className={`${INPUT} resize-none font-mono text-[13px]`} />
        </Field>
      )}
      <Field label="来源（可不写）"><input value={source} onChange={e => setSource(e.target.value)} maxLength={120} placeholder="比如：卷六 · 第一章" className={INPUT} /></Field>
      <p className="mb-3 text-[11px] text-stone-400">已经有的词不会被覆盖。</p>
      {error && <p className="mb-3 text-xs text-rose-600">{error}</p>}
      {result && <p className="mb-3 rounded-xl bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-800">{result}</p>}
      <button type="button" onClick={tab === 'one' ? addOne : addPaste} disabled={busy} className="w-full rounded-xl bg-emerald-500 py-3 text-sm font-semibold text-white disabled:opacity-40">{busy ? '保存中…' : '加进词表'}</button>
    </Sheet>
  );
};
