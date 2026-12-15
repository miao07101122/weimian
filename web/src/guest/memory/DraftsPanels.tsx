/**
 * 游客版记忆页 ·「待处理」组：记忆稿（通过升格为记忆 / 驳回 / 编辑）、整理（记录和状态）。
 * 整理：填了「模型接入」就用访客自己的模型（浏览器直连），没填只按规则挑句子写成记忆稿，不冒充模型。
 */
import React, { useEffect, useState } from 'react';
import { Sparkle } from '@phosphor-icons/react';
import { describeModelLinkError, loadModelLink, onModelLinkChange } from '../modelLink';
import { organizeWithModel } from '../memoryModel';
import { editDraft, mutateExtra, organizeByRule, rejectDraft, type Draft } from '../memoryExtra';
import { acceptDraftInto } from '../memoryTools';
import { mutateGuest } from '../store';
import { nowSec } from '../seed';
import { Btn, Card, Chip, DemoNote, Empty, Field, fmtTime, Head, inputCls, KIND_LABEL, SubHead, useAction, useExtra, useGuestMemories } from '../memoryUi';

const DRAFT_TABS: Array<[Draft['status'], string]> = [['pending', '待处理'], ['done', '已存成记忆'], ['rejected', '忽略了的']];

export const DraftsPanel: React.FC = () => {
  const extra = useExtra();
  const [, reload] = useGuestMemories();
  const { run, busy } = useAction();
  const [tab, setTab] = useState<Draft['status']>('pending');
  const [editId, setEditId] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const shown = extra.drafts.filter(d => d.status === tab).sort((a, b) => b.at - a.at);

  const startEdit = (d: Draft) => { setEditId(d.id); setTitle(d.title); setBody(d.body); };
  const save = (id: string) => run(() => { editDraft(id, { title, body }); setEditId(null); }, '稿子改好了');
  // 采纳走工具层：进记忆列表的同时查重、串线索、写成长和认知
  const acceptEdited = (id: string) => run(async () => {
    await mutateGuest(s => { acceptDraftInto(s, id, { title: title.trim(), body: body.trim() }); });
    setEditId(null);
    await reload();
  }, '改好并采纳了，已进记忆列表');
  const approve = (id: string) => run(async () => { await mutateGuest(s => { acceptDraftInto(s, id); }); await reload(); }, '采纳了，已进记忆列表');

  return (
    <div>
      <Head title="记忆稿" note="聊天里说到的日常、心情、事情，会先整理成稿子放在这里。采纳就进记忆列表（同时查重、串线索、记进成长），改一改可以先改再采纳，忽略就不记。" />
      <div className="flex gap-1 rounded-xl bg-stone-200/60 p-1 text-xs" role="group" aria-label="记忆稿分类">
        {DRAFT_TABS.map(([id, label]) => (
          <button key={id} type="button" onClick={() => setTab(id)} aria-pressed={tab === id}
            className={`flex-1 rounded-lg px-2 py-2 ${tab === id ? 'bg-white shadow-sm' : ''}`}>{label} · {extra.drafts.filter(d => d.status === id).length}</button>
        ))}
      </div>
      <div className="mt-3 space-y-3">
        {shown.map(d => (
          <Card key={d.id} label={`记忆稿：${d.title}`}>
            <div className="flex justify-between text-[10px] text-stone-400"><span><Chip tone="violet">{KIND_LABEL[d.kind]}</Chip> {d.source}</span><time>{fmtTime(d.at)}</time></div>
            {editId === d.id ? (
              <div className="mt-2 space-y-2">
                <Field label="标题"><input aria-label="记忆稿标题" value={title} onChange={e => setTitle(e.target.value)} className={inputCls} /></Field>
                <Field label="正文"><textarea aria-label="记忆稿正文" value={body} onChange={e => setBody(e.target.value)} rows={3} className={inputCls} /></Field>
                <div className="flex justify-end gap-2"><Btn onClick={() => setEditId(null)}>取消</Btn><Btn disabled={busy} onClick={() => void save(d.id)}>保存稿子</Btn>{d.status === 'pending' && <Btn variant="main" disabled={busy} onClick={() => void acceptEdited(d.id)}>改好并采纳</Btn>}</div>
              </div>
            ) : (
              <>
                <div className="mt-1 text-sm font-medium">{d.title}</div>
                <p className="mt-1 text-xs text-stone-600">{d.body}</p>
                {!!d.evidence.length && <ul className="mt-2 space-y-1">{d.evidence.map((l, i) => <li key={i} className="rounded-lg bg-stone-50 px-2 py-1 text-[11px]">「{l}」</li>)}</ul>}
                {d.status === 'pending' && (
                  <div className="mt-2 flex justify-end gap-2">
                    <Btn disabled={busy} onClick={() => startEdit(d)}>改一改</Btn>
                    <Btn variant="danger" disabled={busy} onClick={() => void run(() => rejectDraft(d.id), '忽略了，不记')}>忽略</Btn>
                    <Btn variant="main" disabled={busy} onClick={() => void approve(d.id)}>采纳</Btn>
                  </div>
                )}
              </>
            )}
          </Card>
        ))}
        {!shown.length && <Empty text={tab === 'pending' ? '没有待处理的稿子' : '这里是空的'} sub={tab === 'pending' ? '在聊天里说说今天发生的事，或者去「整理」跑一次。' : ''} />}
      </div>
    </div>
  );
};

export const OrganizePanel: React.FC = () => {
  const extra = useExtra();
  const [, reload] = useGuestMemories();
  const { run, busy } = useAction();
  const [linked, setLinked] = useState(() => loadModelLink() !== null);
  const [note, setNote] = useState('');
  useEffect(() => onModelLinkChange(() => setLinked(loadModelLink() !== null)), []);
  const pending = extra.drafts.filter(d => d.status === 'pending').length;
  const last = extra.organizeRuns[0];

  const byModel = async () => {
    const config = loadModelLink();
    if (!config) return;
    setNote('');
    await run(async () => {
      try {
        const r = await organizeWithModel(config);
        const text = r.added ? `整理好了：新增 ${r.added} 条${r.skipped ? `，跳过 ${r.skipped} 条重复的` : ''}。` : '模型看完最近的聊天，没有发现需要新记的事。';
        setNote(text);
        mutateExtra(d => { d.seq += 1; d.organizeRuns.unshift({ id: `org-${d.seq}`, at: nowSec(), mode: 'model', added: r.added, skipped: r.skipped, note: text }); });
        await reload();
      } catch (error) {
        setNote(describeModelLinkError(error, config));
      }
    });
  };
  const byRule = () => run(async () => { const r = await organizeByRule(); setNote(r.note); });

  return (
    <div>
      <Head title="整理" note="把最近的聊天整理成记忆。真实部署里每天凌晨由「后台整理」任务的模型自动跑。" />
      <DemoNote>游客模式没有后台定时整理。填了「服务器设置 → 模型接入」时可以用你自己的模型整理（浏览器直连你填的接口）；没填时只能按规则挑「记住…」「我喜欢…」这类句子写成记忆稿，不是模型整理。</DemoNote>
      <Card label="整理状态">
        <div className="text-xs text-stone-600">待处理的记忆稿 {pending} 份 · 上次整理 {last ? fmtTime(last.at) : '还没有'}</div>
        <div className="mt-3 flex flex-col gap-2">
          {linked ? (
            <button type="button" onClick={() => void byModel()} disabled={busy} className="flex items-center justify-center gap-1 rounded-xl bg-stone-800 py-2.5 text-sm text-white disabled:opacity-50">
              <Sparkle size={15} />{busy ? '模型正在读最近的聊天…' : '用模型整理最近的聊天'}
            </button>
          ) : <p className="rounded-xl bg-stone-100 p-2 text-[11px] text-stone-500">还没在「服务器设置 → 模型接入」填模型，用模型整理不可用。</p>}
          <Btn disabled={busy} onClick={() => void byRule()}>按规则整理（不用模型）</Btn>
        </div>
        {note && <p role="status" className="mt-2 break-words text-xs leading-5 text-stone-600">{note}</p>}
      </Card>
      <SubHead>整理记录 · {extra.organizeRuns.length} 次</SubHead>
      <ul className="space-y-2">
        {extra.organizeRuns.map(r => (
          <li key={r.id}><Card>
            <div className="flex justify-between text-[10px] text-stone-400"><Chip tone={r.mode === 'model' ? 'green' : 'plain'}>{r.mode === 'model' ? '模型整理' : '规则整理'}</Chip><time>{fmtTime(r.at)}</time></div>
            <p className="mt-1 text-xs text-stone-600">{r.note}</p>
            <p className="text-[10px] text-stone-400">新增 {r.added} · 跳过 {r.skipped}</p>
          </Card></li>
        ))}
        {!extra.organizeRuns.length && <Empty text="还没整理过" />}
      </ul>
    </div>
  );
};
