/**
 * 游客版记忆页 ·「记忆 → 记忆」：列表、搜索、分类筛选、新建；详情里编辑、删除、收藏、
 * 别主动想起、不准确、设为随身，看原话证据和修改历史（可回退）。数据全在浏览器本地。
 */
import React, { useMemo, useState } from 'react';
import { ArrowLeft, ArrowCounterClockwise, MagnifyingGlass, Plus, Trash } from '@phosphor-icons/react';
import { useShell } from '../../shell/ShellContext';
import { dayOf, nowSec, type GuestMemory as Memory } from '../seed';
import { mutateGuest, nextGuestId } from '../store';
import { editMemory, historyOf, mutateExtra, revertHistory, type HistoryEntry } from '../memoryExtra';
import type { LiveMemory } from '../memoryTools';
import { Btn, Card, Chip, Empty, Field, Head, inputCls, KIND_LABEL, fmtTime, SubHead, useAction, useExtra, useGuestMemories } from '../memoryUi';

type Filter = 'all' | 'carry' | 'favorite' | 'quiet' | 'doubt';
const FILTERS: Array<[Filter, string]> = [['all', '全部'], ['carry', '随身'], ['favorite', '收藏'], ['quiet', '别主动想起'], ['doubt', '不准确']];
const inFilter = (f: Filter, m: Memory) => f === 'all' || (f === 'carry' ? m.kind === 'carry' : m[f]);
const KINDS: Array<['' | Memory['kind'], string]> = [['', '全部类型'], ['scene', '场景'], ['fact', '事实'], ['carry', '随身']];

export const MemoryListPanel: React.FC = () => {
  const { names } = useShell();
  const [items, reload] = useGuestMemories();
  const { run, busy } = useAction();
  const [filter, setFilter] = useState<Filter>('all');
  const [kind, setKind] = useState<'' | Memory['kind']>('');
  const [query, setQuery] = useState('');
  const [openId, setOpenId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [newKind, setNewKind] = useState<Memory['kind']>('fact');

  const shown = useMemo(() => {
    const q = query.trim();
    return items.filter(m => inFilter(filter, m) && (!kind || m.kind === kind)
      && (!q || m.title.includes(q) || m.body.includes(q) || m.tags.some(t => t.includes(q))));
  }, [items, filter, kind, query]);
  const open = items.find(m => m.id === openId) || null;
  if (open) return <MemoryDetail memory={open} onBack={() => setOpenId(null)} reload={reload} />;

  const create = () => run(async () => {
    const text = body.trim();
    if (!text) throw new Error('先写点内容');
    await mutateGuest(s => {
      const at = nowSec();
      s.memories.unshift({ id: nextGuestId(s, 'mem'), kind: newKind, title: title.trim() || text.slice(0, 16), body: text, date: dayOf(at),
        tags: ['手动添加'], evidence: [], favorite: filter === 'favorite', quiet: false, doubt: false, updated_at: at });
    });
    setTitle(''); setBody(''); setCreating(false);
    await reload();
  }, '记下了');

  return (
    <div>
      <Head title="记忆" note={`${names.companion}长期记着的事。点开一条能改、看原话和修改历史；标「别主动想起」的不会被自动召回，标「不准确」的召回时会跳过。`} />
      <div className="flex gap-1 overflow-x-auto rounded-xl bg-stone-200/60 p-1 text-xs" role="group" aria-label="筛选记忆">
        {FILTERS.map(([id, label]) => (
          <button key={id} type="button" onClick={() => setFilter(id)} aria-pressed={filter === id}
            className={`shrink-0 rounded-lg px-3 py-2 ${filter === id ? 'bg-white shadow-sm' : ''}`}>{label} · {items.filter(m => inFilter(id, m)).length}</button>
        ))}
      </div>
      <div className="mt-3 flex gap-2">
        <label className="flex flex-1 items-center gap-2 rounded-xl bg-white px-3 py-2 shadow-sm">
          <MagnifyingGlass size={16} className="text-stone-400" />
          <input aria-label="搜索记忆" value={query} onChange={e => setQuery(e.target.value)} placeholder="搜标题、正文、标签" className="min-w-0 flex-1 bg-transparent text-sm outline-none" />
        </label>
        <select aria-label="按类型筛选" value={kind} onChange={e => setKind(e.target.value as '' | Memory['kind'])} className="rounded-xl bg-white px-2 text-xs shadow-sm">
          {KINDS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button type="button" onClick={() => setCreating(v => !v)} aria-label="新建记忆" className="rounded-xl bg-stone-800 px-3 text-white"><Plus size={18} /></button>
      </div>
      {creating && (
        <Card className="mt-3 space-y-2" label="新建记忆">
          <Field label="标题" hint="可不填，默认取正文开头"><input aria-label="新记忆标题" value={title} onChange={e => setTitle(e.target.value)} className={inputCls} /></Field>
          <Field label="内容"><textarea aria-label="新记忆" value={body} onChange={e => setBody(e.target.value)} rows={3} placeholder={`想让${names.companion}记住什么？`} className={inputCls} /></Field>
          <Field label="类型">
            <select aria-label="新记忆类型" value={newKind} onChange={e => setNewKind(e.target.value as Memory['kind'])} className={inputCls}>
              <option value="fact">事实</option><option value="scene">场景</option><option value="carry">随身（每轮都带上）</option>
            </select>
          </Field>
          <div className="flex justify-end gap-2"><Btn onClick={() => setCreating(false)}>取消</Btn><Btn variant="main" disabled={busy} onClick={() => void create()}>记下</Btn></div>
        </Card>
      )}
      <p className="mt-3 text-[11px] text-stone-400">一共 {shown.length} 条</p>
      <div className="mt-2 space-y-3">
        {shown.map(m => (
          <button key={m.id} type="button" onClick={() => setOpenId(m.id)} className="block w-full rounded-2xl bg-white p-4 text-left shadow-sm">
            <div className="flex justify-between text-[10px] text-stone-400">
              <span>{KIND_LABEL[m.kind]}{m.favorite ? ' · ★' : ''}{m.quiet ? ' · 不主动想起' : ''}{m.doubt ? ' · 不准确' : ''}</span><time>{m.date}</time>
            </div>
            <div className="mt-1 text-sm font-medium">{m.title}</div>
            <p className="mt-1 line-clamp-2 text-xs text-stone-500">{m.body}</p>
          </button>
        ))}
        {!shown.length && <Empty text="这里还没有记忆" sub="在聊天里说「记住……」也会记到这里。" />}
      </div>
    </div>
  );
};

const MemoryDetail: React.FC<{ memory: Memory; onBack: () => void; reload: () => Promise<void> }> = ({ memory: m, onBack, reload }) => {
  const { names } = useShell();
  useExtra(); // 修改历史变化时重渲染
  const { run, busy } = useAction();
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(m.title);
  const [body, setBody] = useState(m.body);
  const history = historyOf(m.id);
  const actor = (a: HistoryEntry['actor']) => ({ page: '你（记忆页）', assistant: names.companion, organize: '自动整理', reflect: '回头想一遍' })[a] || a;

  const change = (fn: (x: Memory) => void, done?: string) => run(async () => {
    await mutateGuest(s => { const x = s.memories.find(y => y.id === m.id); if (x) { fn(x); x.updated_at = nowSec(); } });
    await reload();
  }, done);
  const save = () => run(async () => {
    await editMemory(m.id, { title, body });
    await reload();
    setEditing(false);
  }, '改好了');
  const remove = () => {
    if (!window.confirm('删掉这条记忆？（只影响这台设备上的游客数据）')) return;
    void run(async () => {
      await mutateGuest(s => { s.memories = s.memories.filter(x => x.id !== m.id); });
      mutateExtra(d => { d.history = d.history.filter(h => h.memory_id !== m.id); });
      onBack();
      await reload();
    }, '已删除');
  };
  const revert = (h: HistoryEntry) => {
    if (!window.confirm('回退到这次修改之前的样子？回退本身也会记一条历史。')) return;
    void run(async () => { await revertHistory(h.id); await reload(); }, '已回退');
  };
  const flag = (key: 'favorite' | 'quiet' | 'doubt', on: string, off: string) => (
    <Btn variant={m[key] ? 'main' : 'ghost'} aria-pressed={m[key]} disabled={busy} onClick={() => void change(x => { x[key] = !x[key]; })}>{m[key] ? on : off}</Btn>
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <button type="button" onClick={onBack} aria-label="返回记忆列表" className="rounded-full bg-stone-100 p-2"><ArrowLeft size={18} /></button>
        <div className="min-w-0 flex-1 truncate font-semibold">{m.title}</div>
        <button type="button" onClick={remove} aria-label="删除这条记忆" className="rounded-full bg-stone-100 p-2 text-rose-600"><Trash size={18} /></button>
      </div>
      <div className="flex flex-wrap gap-1">
        <Chip tone="violet">{KIND_LABEL[m.kind]}</Chip><Chip>{m.date}</Chip>
        {(m as LiveMemory).outdated && <Chip tone="amber">已过时</Chip>}
        {m.tags.map(t => <Chip key={t}>#{t}</Chip>)}
      </div>
      <Card label="记忆正文">
        {editing ? (
          <div className="space-y-2">
            <Field label="标题"><input aria-label="记忆标题" value={title} onChange={e => setTitle(e.target.value)} className={inputCls} /></Field>
            <Field label="正文"><textarea aria-label="记忆正文" value={body} onChange={e => setBody(e.target.value)} rows={5} className={inputCls} /></Field>
            <div className="flex justify-end gap-2">
              <Btn onClick={() => { setEditing(false); setTitle(m.title); setBody(m.body); }}>取消</Btn>
              <Btn variant="main" disabled={busy} onClick={() => void save()}>保存</Btn>
            </div>
          </div>
        ) : (
          <button type="button" onClick={() => { setTitle(m.title); setBody(m.body); setEditing(true); }} className="block w-full text-left text-sm leading-6">
            {m.body}<span className="ml-2 text-[10px] text-stone-400">点一下改</span>
          </button>
        )}
      </Card>
      <div className="flex flex-wrap gap-2">
        {flag('favorite', '已收藏', '收藏')}
        {flag('quiet', `${names.companion}不会主动想起`, '别主动想起')}
        {flag('doubt', '已标不准确', '标为不准确')}
        <Btn variant={(m as LiveMemory).outdated ? 'main' : 'ghost'} aria-pressed={!!(m as LiveMemory).outdated} disabled={busy}
          onClick={() => void change(x => { const y = x as LiveMemory; y.outdated = !y.outdated; if (!y.outdated) y.replaced_by = undefined; }, (m as LiveMemory).outdated ? '不再算过时' : '标成过时了，召回时会往后排')}>
          {(m as LiveMemory).outdated ? '已过时（点了恢复）' : '标记过时'}
        </Btn>
        <Btn variant={m.kind === 'carry' ? 'main' : 'ghost'} aria-pressed={m.kind === 'carry'} disabled={busy}
          onClick={() => void change(x => { x.kind = x.kind === 'carry' ? 'fact' : 'carry'; }, m.kind === 'carry' ? '不再随身' : '设为随身了')}>
          {m.kind === 'carry' ? '随身中（点了取消）' : '设为随身'}
        </Btn>
      </div>

      <SubHead>原话证据 · {m.evidence.length} 句</SubHead>
      <Card label="原话证据">
        {m.evidence.length ? (
          <>
            <p className="mb-2 text-[11px] text-stone-400">这条记忆是从下面这些聊天原话整理出来的（示例数据，均为虚构）。</p>
            <ol className="space-y-2">
              {m.evidence.map((line, i) => (
                <li key={i} className="rounded-xl bg-stone-50 px-3 py-2 text-sm">
                  <span className="mr-2 text-[10px] text-stone-400">第 {i + 1} 句</span>「{line}」
                </li>
              ))}
            </ol>
          </>
        ) : <p className="text-xs text-stone-400">这条记忆没有带原话（手动添加的、或者原话还没回填）。</p>}
      </Card>

      <SubHead>修改历史 · {history.length} 次</SubHead>
      {history.length ? (
        <ol className="space-y-3" aria-label="修改历史">
          {history.map(h => (
            <li key={h.id}><Card>
              <div className="flex items-center justify-between text-[10px] text-stone-400">
                <span>{fmtTime(h.at)} · {actor(h.actor)}{h.note ? ` · ${h.note}` : ''}</span>
                <button type="button" onClick={() => revert(h)} disabled={busy} aria-label={`回退到 ${fmtTime(h.at)} 之前`}
                  className="flex items-center gap-1 rounded-full bg-stone-100 px-2 py-1 text-stone-600"><ArrowCounterClockwise size={12} />回退</button>
              </div>
              <div className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
                <div className="rounded-xl bg-rose-50 p-2"><div className="text-[10px] text-rose-500">改之前</div><b>{h.before.title}</b><p>{h.before.body}</p></div>
                <div className="rounded-xl bg-emerald-50 p-2"><div className="text-[10px] text-emerald-600">改之后</div><b>{h.after.title}</b><p>{h.after.body}</p></div>
              </div>
            </Card></li>
          ))}
        </ol>
      ) : <Empty text="还没改过" sub="在上面改正文后，这里会留一条记录，可以回退。" />}
    </div>
  );
};

export default MemoryListPanel;
