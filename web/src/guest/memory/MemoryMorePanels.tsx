/**
 * 游客版记忆页 ·「记忆」组的其余子标签：日期线、成长、导出导入、备份。
 * 全部只读写浏览器本地；游客模式没有服务器，所以也没有服务器定时备份。
 */
import React, { useMemo, useRef, useState } from 'react';
import { CaretLeft, CaretRight, DownloadSimple, UploadSimple } from '@phosphor-icons/react';
import { dayOf, nowSec } from '../seed';
import { buildExport, createBackup, deleteBackup, importJson, restoreBackup } from '../memoryExtra';
import { Btn, Card, Chip, DemoNote, downloadText, Empty, Field, fmtTime, Head, inputCls, KIND_LABEL, SubHead, useAction, useExtra, useGuestMemories } from '../memoryUi';

// ---------- 日期线 ----------

const monthOf = (day: string) => day.slice(0, 7);
export const shiftMonth = (month: string, delta: number) => {
  const [y, m] = month.split('-').map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
};
type TimelineKind = '' | 'scene' | 'fact' | 'carry' | 'event';
const TL_KINDS: Array<[TimelineKind, string]> = [['', '全部'], ['scene', '场景'], ['fact', '事实'], ['carry', '随身'], ['event', '事件']];

export const TimelinePanel: React.FC = () => {
  const [memories] = useGuestMemories();
  const extra = useExtra();
  const [month, setMonth] = useState(() => monthOf(dayOf(nowSec())));
  const [kind, setKind] = useState<TimelineKind>('');

  const rows = useMemo(() => {
    const mem = memories.map(m => ({ id: m.id, date: m.date, title: m.title, body: m.body, kind: m.kind as TimelineKind, label: KIND_LABEL[m.kind] }));
    const ev = extra.events.map(e => ({ id: e.id, date: e.date, title: e.title, body: e.body, kind: 'event' as TimelineKind, label: '事件' }));
    return [...mem, ...ev].filter(r => monthOf(r.date) === month && (!kind || r.kind === kind)).sort((a, b) => b.date.localeCompare(a.date));
  }, [memories, extra.events, month, kind]);
  const months = useMemo(() => new Set([...memories.map(m => monthOf(m.date)), ...extra.events.map(e => monthOf(e.date))]), [memories, extra.events]);
  const byDay = rows.reduce<Record<string, typeof rows>>((acc, r) => { (acc[r.date] ||= []).push(r); return acc; }, {});

  return (
    <div>
      <Head title="日期线" note="按月份翻看记忆和事件。日期是事情发生的那天，不是记下来的那天。" />
      <div className="flex items-center gap-2">
        <button type="button" aria-label="上个月" onClick={() => setMonth(m => shiftMonth(m, -1))} className="rounded-full bg-stone-100 p-2"><CaretLeft size={16} /></button>
        <div className="min-w-[7rem] text-center text-sm font-semibold" aria-live="polite">{month.replace('-', ' 年 ')} 月</div>
        <button type="button" aria-label="下个月" onClick={() => setMonth(m => shiftMonth(m, 1))} className="rounded-full bg-stone-100 p-2"><CaretRight size={16} /></button>
        <select aria-label="按类型看" value={kind} onChange={e => setKind(e.target.value as TimelineKind)} className="ml-auto rounded-xl bg-white px-2 py-1.5 text-xs shadow-sm">
          {TL_KINDS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        {[...months].sort().reverse().map(m => (
          <button key={m} type="button" onClick={() => setMonth(m)} aria-pressed={m === month}
            className={`rounded-full px-2 py-0.5 text-[10px] ${m === month ? 'bg-stone-800 text-white' : 'bg-stone-100 text-stone-600'}`}>{m}</button>
        ))}
      </div>
      <p className="mt-3 text-[11px] text-stone-400">这个月 {rows.length} 条</p>
      {rows.length ? (
        <ol className="mt-2 space-y-4 border-l border-stone-200 pl-4">
          {Object.entries(byDay).map(([day, list]) => (
            <li key={day}>
              <div className="-ml-[21px] mb-1 flex items-center gap-2 text-[11px] text-stone-500"><span className="h-2 w-2 rounded-full bg-stone-400" />{day}</div>
              <div className="space-y-2">
                {list.map(r => (
                  <Card key={r.id}>
                    <Chip tone={r.kind === 'event' ? 'amber' : 'violet'}>{r.label}</Chip>
                    <div className="mt-1 text-sm font-medium">{r.title}</div>
                    <p className="mt-1 text-xs text-stone-500">{r.body}</p>
                  </Card>
                ))}
              </div>
            </li>
          ))}
        </ol>
      ) : <Empty text="这个月没有记忆" sub="翻到别的月份看看，上面列出了有记录的月份。" />}
    </div>
  );
};

// ---------- 成长 ----------

export const GrowthPanel: React.FC = () => {
  const [memories] = useGuestMemories();
  const extra = useExtra();
  const stages = useMemo(() => {
    const order: string[] = [];
    const count: Record<string, number> = {};
    [...extra.growth].sort((a, b) => a.date.localeCompare(b.date)).forEach(g => { if (!(g.stage in count)) order.push(g.stage); count[g.stage] = (count[g.stage] || 0) + 1; });
    return order.map(s => ({ stage: s, count: count[s] }));
  }, [extra.growth]);
  const perMonth = useMemo(() => {
    const c: Record<string, number> = {};
    memories.forEach(m => { c[monthOf(m.date)] = (c[monthOf(m.date)] || 0) + 1; });
    return Object.entries(c).sort(([a], [b]) => a.localeCompare(b)).slice(-6);
  }, [memories]);
  const max = Math.max(1, ...perMonth.map(([, n]) => n));

  return (
    <div>
      <Head title="成长" note="我们一路走过的几个阶段，和每个月多记下的事。开头几条是虚构示例；聊天里新写进的记忆会自动加一条「最近」阶段的记录。" />
      <div className="grid grid-cols-3 gap-2">
        {stages.map((s, i) => (
          <Card key={s.stage} className="text-center"><div className="text-[10px] text-stone-400">阶段 {i + 1}</div><div className="text-sm font-semibold">{s.stage}</div><div className="text-[10px] text-stone-500">{s.count} 件事</div></Card>
        ))}
      </div>
      <SubHead>每月新增记忆</SubHead>
      <Card label="每月新增记忆">
        <ul className="space-y-1.5">
          {perMonth.map(([m, n]) => (
            <li key={m} className="flex items-center gap-2 text-[11px]">
              <span className="w-14 shrink-0 text-stone-500">{m}</span>
              <span className="h-2 rounded-full bg-violet-400" style={{ width: `${(n / max) * 70}%` }} />
              <span className="text-stone-600">{n}</span>
            </li>
          ))}
        </ul>
      </Card>
      <SubHead>成长记录</SubHead>
      {extra.growth.length ? (
        <ol className="space-y-2 border-l border-stone-200 pl-4">
          {[...extra.growth].sort((a, b) => b.date.localeCompare(a.date)).map(g => (
            <li key={g.id}><Card>
              <div className="flex justify-between text-[10px] text-stone-400"><Chip tone="green">{g.stage}</Chip><time>{g.date}</time></div>
              <div className="mt-1 text-sm font-medium">{g.title}</div><p className="mt-1 text-xs text-stone-500">{g.body}</p>
            </Card></li>
          ))}
        </ol>
      ) : <Empty text="还没有成长记录" />}
    </div>
  );
};

// ---------- 导出导入 ----------

const readFile = (file: File) => new Promise<string>((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result || ''));
  r.onerror = () => reject(new Error('读不了这个文件'));
  r.readAsText(file);
});

export const ExportImportPanel: React.FC = () => {
  const [memories, reload] = useGuestMemories();
  const { run, busy } = useAction();
  const [result, setResult] = useState('');
  const input = useRef<HTMLInputElement>(null);

  const doExport = () => run(async () => {
    downloadText(`weimian-memory-${dayOf(nowSec())}.json`, await buildExport());
  }, '已导出');
  const doImport = async (file: File | undefined) => {
    if (!file) return;
    setResult('');
    await run(async () => {
      try {
        const r = await importJson(await readFile(file));
        setResult(`导入完成：新增 ${r.added} 条${r.skipped ? `，跳过 ${r.skipped} 条（重复或格式不对）` : ''}。`);
        await reload();
      } catch (error) {
        setResult(`没导入：${error instanceof Error ? error.message : '文件读不了'}`);
        throw error;
      }
    });
    if (input.current) input.current.value = '';
  };

  return (
    <div>
      <Head title="导出导入" note="把记忆和记忆页的数据存成一个 JSON 文件，或者把之前导出的文件合并回来。" />
      <DemoNote>游客模式：导出的是这台设备浏览器里的示例数据；导出文件不含任何渠道 key。导入只合并进本地，已有的同一条会跳过。</DemoNote>
      <p className="mb-3 text-[11px] text-stone-400">现在一共 {memories.length} 条</p>
      <div className="space-y-3">
        <Card label="导出">
          <div className="text-sm font-medium">导出</div>
          <p className="mt-1 text-[11px] text-stone-500">包含记忆、修改历史、记忆稿、线索、认知、召回记录、重复、成长、模型清单（不含 key）和任务模型。</p>
          <Btn variant="main" className="mt-2 flex items-center gap-1" disabled={busy} onClick={() => void doExport()}><DownloadSimple size={14} />导出 JSON</Btn>
        </Card>
        <Card label="导入">
          <div className="text-sm font-medium">导入</div>
          <p className="mt-1 text-[11px] text-stone-500">只认这里导出的文件（带格式标记）。</p>
          <label className="mt-2 inline-flex cursor-pointer items-center gap-1 rounded-full bg-stone-100 px-3 py-1.5 text-xs">
            <UploadSimple size={14} />选择文件
            <input ref={input} type="file" accept="application/json,.json" aria-label="导入记忆文件" className="hidden" disabled={busy}
              onChange={e => void doImport(e.target.files?.[0])} />
          </label>
          {result && <p role="status" className="mt-2 text-xs text-stone-600">{result}</p>}
        </Card>
      </div>
    </div>
  );
};

// ---------- 备份 ----------

export const BackupsPanel: React.FC = () => {
  const extra = useExtra();
  const [, reload] = useGuestMemories();
  const { run, busy } = useAction();
  const [label, setLabel] = useState('');

  const make = () => run(async () => { await createBackup(label); setLabel(''); }, '备份好了');
  const restore = (id: string) => {
    if (!window.confirm('用这份备份覆盖现在的记忆和记忆页数据？现在的改动会丢掉，建议先再备份一份。')) return;
    void run(async () => { await restoreBackup(id); await reload(); }, '已恢复');
  };
  const remove = (id: string) => {
    if (!window.confirm('删掉这份备份？')) return;
    void run(() => deleteBackup(id), '已删除备份');
  };

  return (
    <div>
      <Head title="备份" note="给现在的记忆拍一份快照，改坏了可以恢复。最多留 10 份，旧的自动挤掉。" />
      <DemoNote>游客模式没有服务器，也就没有服务器上的定时备份；这里的快照只存在这台设备的浏览器里，清浏览器数据会一起清掉。想长期留着请用「导出导入」存文件。</DemoNote>
      <Card label="创建备份" className="space-y-2">
        <Field label="备注" hint="可不填"><input aria-label="备份备注" value={label} onChange={e => setLabel(e.target.value)} placeholder="比如：大改之前" className={inputCls} /></Field>
        <div className="flex justify-end"><Btn variant="main" disabled={busy} onClick={() => void make()}>现在备份</Btn></div>
      </Card>
      <p className="mt-3 text-[11px] text-stone-400">一共 {extra.backups.length} 份 · 存在这台设备的浏览器里</p>
      <div className="mt-2 space-y-2">
        {extra.backups.map(b => (
          <Card key={b.id}>
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1"><div className="text-sm font-medium">{b.label}</div><div className="text-[10px] text-stone-400">{fmtTime(b.at)} · {b.memories.length} 条记忆</div></div>
              <Btn disabled={busy} onClick={() => restore(b.id)}>恢复</Btn>
              <Btn variant="danger" disabled={busy} onClick={() => remove(b.id)}>删除</Btn>
            </div>
          </Card>
        ))}
        {!extra.backups.length && <Empty text="还没有备份" sub="点上面的「现在备份」拍一份。" />}
      </div>
    </div>
  );
};
