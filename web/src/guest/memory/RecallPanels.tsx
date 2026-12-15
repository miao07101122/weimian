/**
 * 游客版记忆页 ·「召回检查」组：召回（每轮带了什么 + 召回模拟）、没想起、回头想。
 * 召回模拟在本地按简化规则算（字面重合初筛 → 标签 / 收藏 / 新近 / 过时重排 → 冷却，闲聊跳过），不是真实的向量 + 重排；
 * 每次模拟会记进召回记录，命中的记忆「被想起」次数 +1。
 */
import React, { useState } from 'react';
import { useShell } from '../../shell/ShellContext';
import { nowSec } from '../seed';
import { mutateGuest } from '../store';
import { mutateExtra, unusedMemories, type RecallEntry, type Simulation } from '../memoryExtra';
import { recall, RECALL_GATE, RERANK_PASS } from '../memoryTools';
import { Btn, Card, Chip, DemoNote, Empty, fmtTime, Head, KIND_LABEL, SubHead, useAction, useExtra, useGuestMemories } from '../memoryUi';

const resultTone = (r: string) => (r === '带了' ? 'green' : r === '刚带过' ? 'amber' : r === '别主动想起' ? 'rose' : 'plain') as 'green' | 'amber' | 'rose' | 'plain';

const EntryCard: React.FC<{ e: RecallEntry; openAll?: boolean }> = ({ e, openAll }) => (
  <Card label={`召回：${e.query}`}>
    {e.at > 0 && e.id !== 'sim' && <p className="text-[10px] text-stone-400">{fmtTime(e.at)}</p>}
    <p className="text-sm">{e.query}</p>
    <p className="mt-1 text-xs text-stone-600" data-testid="recall-summary">{e.summary}</p>
    {!!e.selected.length && (
      <div className="mt-2 flex flex-wrap gap-1">{e.candidates.filter(c => c.result === '带了').map(c => <Chip key={c.memory_id} tone="green">{c.title}</Chip>)}</div>
    )}
    {!!e.candidates.length && (
      <details className="mt-2" open={openAll}>
        <summary className="cursor-pointer text-[11px] text-stone-500">看候选 · {e.candidates.length} 条</summary>
        <ol className="mt-1 space-y-1">
          {e.candidates.map(c => (
            <li key={c.memory_id} className="flex items-center gap-2 text-[11px]">
              <b className="w-9 shrink-0 tabular-nums">{c.score.toFixed(2)}</b>
              <span className="min-w-0 flex-1 truncate">{c.title}</span>
              <Chip tone={resultTone(c.result)}>{c.result}{c.why ? ` · ${c.why}` : ''}</Chip>
            </li>
          ))}
        </ol>
      </details>
    )}
  </Card>
);

export const RecallPanel: React.FC = () => {
  const { names } = useShell();
  const [memories] = useGuestMemories();
  const extra = useExtra();
  const [only, setOnly] = useState<'' | 'missed'>('');
  const [query, setQuery] = useState('');
  const [sim, setSim] = useState<Simulation | null>(null);
  const [error, setError] = useState('');
  const rows = [...extra.recall].filter(r => !only || !r.selected.length).sort((a, b) => b.at - a.at);

  // 和聊天里翻记忆用同一套召回（门槛 → 重排 → 冷却），结果记进召回记录
  const simulate = async () => {
    setError('');
    const q = query.trim();
    if (!q) { setSim(null); setError('先写一句话'); return; }
    try {
      const { hits: _hits, ...entry } = await mutateGuest(s => recall(s, q, { record: true }));
      setSim({ ...entry, carried: memories.filter(m => m.kind === 'carry').map(m => m.title) });
    } catch (e) { setSim(null); setError(e instanceof Error ? e.message : '没算出来'); }
  };

  return (
    <div>
      <Head title="召回" note={`每轮聊天自动带了哪些记忆、为什么没带：是没查、没过门槛，还是前几轮刚带过被冷却挡了。初筛门槛 ${RECALL_GATE.toFixed(2)}，重排后要到 ${RERANK_PASS.toFixed(2)}，一轮最多带 2 条，前 5 轮带过的先冷却。`} />
      <DemoNote>游客模式：召回在本机按简化规则算（字面重合初筛 → 标签 / 收藏 / 新近 / 过时重排 → 冷却，闲聊跳过），不是真实部署里的向量和重排模型。聊天里翻记忆和这里的模拟都会记进下面的记录。</DemoNote>
      <SubHead>召回模拟</SubHead>
      <Card label="召回模拟">
        <div className="flex gap-2">
          <input aria-label="召回模拟输入" value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') void simulate(); }}
            placeholder={`假装对${names.companion}说一句话`} className="min-w-0 flex-1 rounded-xl border border-stone-200 px-3 py-2 text-sm outline-none" />
          <Btn variant="main" onClick={() => void simulate()}>试一下</Btn>
        </div>
        {error && <p role="alert" className="mt-2 text-xs text-rose-600">{error}</p>}
        {sim && (
          <div className="mt-3 space-y-2" data-testid="recall-sim">
            <EntryCard e={sim} openAll />
            <p className="text-[11px] text-stone-500">随身条目每轮都带，不走召回：{sim.carried.length ? sim.carried.join('、') : '现在没有'}。</p>
            <p className="text-[10px] text-stone-400">这次已经记进下面的「每轮带了什么」，带上的记忆「被想起」次数 +1。</p>
          </div>
        )}
      </Card>
      <SubHead>每轮带了什么</SubHead>
      <div className="mb-2 flex gap-1 text-xs" role="group" aria-label="召回记录筛选">
        <Btn variant={only === '' ? 'main' : 'ghost'} aria-pressed={only === ''} onClick={() => setOnly('')}>全部 · {extra.recall.length}</Btn>
        <Btn variant={only === 'missed' ? 'main' : 'ghost'} aria-pressed={only === 'missed'} onClick={() => setOnly('missed')}>只看没带上的 · {extra.recall.filter(r => !r.selected.length).length}</Btn>
      </div>
      <div className="space-y-2">
        {rows.map(e => <EntryCard key={e.id} e={e} />)}
        {!rows.length && <Empty text="没有召回记录" />}
      </div>
    </div>
  );
};

export const UnusedPanel: React.FC = () => {
  const { names } = useShell();
  const [memories, reload] = useGuestMemories();
  useExtra();
  const { run, busy } = useAction();
  const rows = unusedMemories(memories);
  const quiet = (id: string, on: boolean) => run(async () => {
    await mutateGuest(s => { const m = s.memories.find(x => x.id === id); if (m) { m.quiet = on; m.updated_at = nowSec(); } });
    await reload();
  }, on ? '不会再主动想起' : '恢复了');
  return (
    <div>
      <Head title="从没被想起的" note={`这些记忆还没在任何一轮召回里被带上。可能是说法对不上，也可能已经不重要了——不想让${names.companion}主动想起就标一下。`} />
      <p className="mb-2 text-[11px] text-stone-400">一共 {rows.length} 条</p>
      <div className="space-y-2">
        {rows.map(m => (
          <Card key={m.id}>
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <div className="text-[10px] text-stone-400">{KIND_LABEL[m.kind]} · {m.date}</div>
                <div className="text-sm font-medium">{m.title}</div>
                <p className="line-clamp-1 text-xs text-stone-500">{m.body}</p>
              </div>
              <Btn variant={m.quiet ? 'main' : 'ghost'} aria-pressed={m.quiet} disabled={busy} onClick={() => void quiet(m.id, !m.quiet)}>{m.quiet ? '已不主动想起' : '别主动想起'}</Btn>
            </div>
          </Card>
        ))}
        {!rows.length && <Empty text="每条都被想起过" />}
      </div>
    </div>
  );
};

export const ReflectPanel: React.FC = () => {
  const extra = useExtra();
  const { run, busy } = useAction();
  const rows = [...extra.reflections].sort((a, b) => b.at - a.at);
  const undo = (id: string) => run(() => mutateExtra(d => { const r = d.reflections.find(x => x.id === id); if (r) r.undone = true; }), '撤销了');
  return (
    <div>
      <Head title="回头想一遍" note="每天挑几条很久没碰的旧记忆，看还成不成立；只改状态、留记录，不改正文。这一项默认停用，要在「模型」里给它选一个模型才会跑。" />
      <DemoNote>游客模式不会自动回头想，下面是示例记录。</DemoNote>
      <div className="space-y-2">
        {rows.map(r => (
          <Card key={r.id}>
            <div className="flex justify-between text-[10px] text-stone-400"><span>{fmtTime(r.at)}</span>{r.undone && <Chip>已撤销</Chip>}</div>
            <div className="mt-1 text-sm font-medium">{r.title}</div>
            <p className="text-xs text-stone-600">结论：{r.change}</p>
            <p className="text-[11px] text-stone-500">理由：{r.reason}</p>
            {!r.undone && <div className="mt-2 flex justify-end"><Btn disabled={busy} onClick={() => void undo(r.id)}>撤销</Btn></div>}
          </Card>
        ))}
        {!rows.length && <Empty text="还没改过什么" sub="开了以后每天早上看几条" />}
      </div>
    </div>
  );
};
