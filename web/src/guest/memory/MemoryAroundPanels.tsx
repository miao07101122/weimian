/**
 * 游客版记忆页 · 单独成组的几个标签：随身、线索、认知、重复。
 * 示例数据全部虚构；所有操作只改这台设备浏览器里的数据。
 */
import React, { useMemo, useState } from 'react';
import { ArrowLeft } from '@phosphor-icons/react';
import { useShell } from '../../shell/ShellContext';
import { nowSec, type GuestMemory as Memory } from '../seed';
import { mutateGuest } from '../store';
import { ignoreDuplicate, mergeDuplicate } from '../memoryExtra';
import { Btn, Card, Chip, Empty, fmtTime, Head, KIND_LABEL, SubHead, useAction, useExtra, useGuestMemories } from '../memoryUi';

// ---------- 随身 ----------

export const CarryPanel: React.FC = () => {
  const { names } = useShell();
  const [memories, reload] = useGuestMemories();
  const { run, busy } = useAction();
  const [query, setQuery] = useState('');
  const carried = memories.filter(m => m.kind === 'carry');
  const others = memories.filter(m => m.kind !== 'carry' && (!query.trim() || m.title.includes(query.trim()) || m.body.includes(query.trim())));

  const toggle = (m: Memory) => run(async () => {
    await mutateGuest(s => {
      const x = s.memories.find(y => y.id === m.id);
      if (x) { x.kind = x.kind === 'carry' ? 'fact' : 'carry'; x.updated_at = nowSec(); }
    });
    await reload();
  }, m.kind === 'carry' ? '不再随身' : '设为随身了');

  return (
    <div>
      <Head title="随身" note={`${names.companion}每轮聊天都会带着这里的条目，一条一句话。长期成立、但不用每轮都提的事，写成普通记忆就好，相关的时候会被想起。`} />
      <SubHead>正在随身 · {carried.length} 条</SubHead>
      <div className="space-y-2" aria-label="随身记忆">
        {carried.map(m => (
          <Card key={m.id}>
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <div className="text-[10px] text-stone-400">{m.date}</div>
                <div className="text-sm font-medium">{m.title}</div>
                <p className="mt-1 text-xs text-stone-500">{m.body}</p>
              </div>
              <Btn disabled={busy} onClick={() => void toggle(m)} aria-label={`取消随身：${m.title}`}>取消随身</Btn>
            </div>
          </Card>
        ))}
        {!carried.length && <Empty text="现在没有随身的条目" sub="从下面挑一条设为随身。" />}
      </div>
      <SubHead>设为随身</SubHead>
      <input aria-label="找一条记忆设为随身" value={query} onChange={e => setQuery(e.target.value)} placeholder="搜标题或正文"
        className="mb-2 w-full rounded-xl bg-white px-3 py-2 text-sm shadow-sm outline-none" />
      <div className="space-y-2">
        {others.map(m => (
          <Card key={m.id}>
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1"><Chip tone="violet">{KIND_LABEL[m.kind]}</Chip><div className="mt-1 truncate text-sm">{m.title}</div></div>
              <Btn variant="main" disabled={busy} onClick={() => void toggle(m)} aria-label={`设为随身：${m.title}`}>设为随身</Btn>
            </div>
          </Card>
        ))}
        {!others.length && <Empty text="没有可以设为随身的记忆" />}
      </div>
    </div>
  );
};

// ---------- 线索 ----------

export const ThreadsPanel: React.FC = () => {
  const [memories] = useGuestMemories();
  const extra = useExtra();
  const [openId, setOpenId] = useState<string | null>(null);
  const byId = useMemo(() => new Map(memories.map(m => [m.id, m])), [memories]);
  const open = extra.threads.find(t => t.id === openId);

  if (open) {
    const rows = open.memory_ids.map(id => byId.get(id)).filter((m): m is Memory => !!m).sort((a, b) => a.date.localeCompare(b.date));
    return (
      <div>
        <button type="button" onClick={() => setOpenId(null)} aria-label="返回线索列表" className="mb-2 flex items-center gap-1 rounded-full bg-stone-100 px-3 py-1.5 text-xs"><ArrowLeft size={14} />线索</button>
        <Head eyebrow="线索" title={open.name} note={rows.length ? `${open.note} · 共 ${rows.length} 条，按日期排` : '这条线上还没有记忆'} />
        <ol className="space-y-2 border-l border-stone-200 pl-4">
          {rows.map(m => (
            <li key={m.id}><Card>
              <div className="flex justify-between text-[10px] text-stone-400"><Chip tone="violet">{KIND_LABEL[m.kind]}</Chip><time>{m.date}</time></div>
              <div className="mt-1 text-sm font-medium">{m.title}</div><p className="mt-1 text-xs text-stone-500">{m.body}</p>
            </Card></li>
          ))}
        </ol>
      </div>
    );
  }
  return (
    <div>
      <Head title="线索" note="把相关的记忆串成一条线。真实部署里由后台整理时慢慢串起来；这里是示例。" />
      <div className="space-y-2">
        {extra.threads.map(t => (
          <button key={t.id} type="button" onClick={() => setOpenId(t.id)} className="block w-full rounded-2xl bg-white p-4 text-left shadow-sm">
            <div className="text-sm font-medium">{t.name}</div>
            <p className="mt-1 text-xs text-stone-500">{t.note}</p>
            <p className="mt-1 text-[10px] text-stone-400">{t.memory_ids.filter(id => byId.has(id)).length} 条记忆</p>
          </button>
        ))}
        {!extra.threads.length && <Empty text="还没有线索" sub="整理新聊天时会慢慢出现" />}
      </div>
    </div>
  );
};

// ---------- 认知 ----------

export const PortraitsPanel: React.FC = () => {
  const extra = useExtra();
  const [open, setOpen] = useState<string>('self');
  return (
    <div>
      <Head title="认知" note="三份认知：对自己、对你、对我们的关系。每写进一条新记忆，「对你的认知」末尾会补一行「最近：…」，只留最新 3 行；真实部署里由模型每天按新记忆整体重写。" />
      <div className="space-y-2">
        {extra.portraits.map(p => (
          <Card key={p.scope} label={p.title}>
            <button type="button" onClick={() => setOpen(o => (o === p.scope ? '' : p.scope))} aria-expanded={open === p.scope} className="flex w-full items-center justify-between text-left">
              <span className="text-sm font-medium">{p.title}</span><span className="text-[10px] text-stone-400">更新于 {fmtTime(p.updated_at)}</span>
            </button>
            {open === p.scope && <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-stone-700">{p.body}</p>}
          </Card>
        ))}
      </div>
    </div>
  );
};

// ---------- 重复 ----------

export const DuplicatesPanel: React.FC = () => {
  const [memories, reload] = useGuestMemories();
  const extra = useExtra();
  const { run, busy } = useAction();
  const byId = new Map(memories.map(m => [m.id, m]));
  const openPairs = extra.duplicates.filter(p => p.status === 'open' && byId.has(p.a) && byId.has(p.b));
  const done = extra.duplicates.filter(p => p.status !== 'open');

  const merge = (id: string) => {
    if (!window.confirm('合并成一条？第二条的原话和标签会并进第一条，第二条删掉。')) return;
    void run(async () => { await mergeDuplicate(id); await reload(); }, '合并好了');
  };
  const side = (m: Memory, label: string) => (
    <div className="rounded-xl bg-stone-50 p-2 text-xs">
      <div className="text-[10px] text-stone-400">{label} · {KIND_LABEL[m.kind]} · {m.date}</div>
      <b>{m.title}</b><p className="text-stone-600">{m.body}</p>
    </div>
  );

  return (
    <div>
      <Head title="可能重复" note="看起来说的是同一件事的记忆。合并：留第一条、并进第二条的原话和标签；忽略：以后不再提示这一对。" />
      <div className="space-y-3">
        {openPairs.map(p => (
          <Card key={p.id} label="疑似重复">
            <div className="mb-2 text-[10px] text-stone-400">相似度 {p.similarity.toFixed(2)}</div>
            <div className="grid gap-2 sm:grid-cols-2">{side(byId.get(p.a)!, '留下')}{side(byId.get(p.b)!, '并进来')}</div>
            <div className="mt-2 flex justify-end gap-2">
              <Btn disabled={busy} onClick={() => void run(() => ignoreDuplicate(p.id), '不再提示这一对')}>忽略</Btn>
              <Btn variant="main" disabled={busy} onClick={() => merge(p.id)}>合并</Btn>
            </div>
          </Card>
        ))}
        {!openPairs.length && <Empty text="都处理完了" sub="没有还没处理的重复。" />}
      </div>
      {!!done.length && (
        <>
          <SubHead>处理过的 · {done.length} 对</SubHead>
          <ul className="space-y-1 text-[11px] text-stone-500">
            {done.map(p => <li key={p.id}>{p.status === 'merged' ? '已合并' : '已忽略'} · {byId.get(p.a)?.title || '（已不在）'}</li>)}
          </ul>
        </>
      )}
    </div>
  );
};
