import React, { useCallback, useEffect, useMemo, useState, useRef, useLayoutEffect } from 'react';
import { ArrowClockwise, Check, CheckSquare, MagnifyingGlass, PaperPlaneTilt, Paperclip, Quotes, Trash, UsersThree, X } from '@phosphor-icons/react';
import { ReplyIcon } from '../components/ReplyIcon';
import { WeimianBackend, type CollaborationMessage, type CollaborationRoom, type CollaborationTarget } from '../lib/weimianBackend';
import { AppID } from '../shell/apps';
import { useShell, type Names } from '../shell/ShellContext';

const targetsFor = (names: Names): { id: CollaborationTarget; label: string; detail: string }[] => [
  { id: 'companion', label: names.companion, detail: '主聊天 + 记忆' },
  { id: 'codex', label: '开发助手', detail: 'Codex / Claude Code / Gemini' },
  { id: 'both', label: '双方', detail: `${names.companion}自动 · 开发助手` },
];

// 内部 id 仍叫 codex（数据库约束），界面上统称开发助手；回复带了 metadata.agent 就显示具体是谁。
const authorNameFor = (names: Names) => (author: string | undefined, agent?: unknown) => author === 'user' ? '我' : author === 'companion' ? names.companion : author === 'codex' ? (typeof agent === 'string' && agent ? `开发助手 · ${agent}` : '开发助手') : '我';

const CollaborationApp: React.FC = () => {
  const { closeApp, openApp, activeApp, names } = useShell();
  const TARGETS = useMemo(() => targetsFor(names), [names]);
  const authorName = useMemo(() => authorNameFor(names), [names]);
  const listRef = useRef<HTMLElement>(null);
  const followLatest = useRef(true);
  const entered = useRef(false);
  const searchActive = useRef(false);
  const [room, setRoom] = useState<CollaborationRoom | null>(null);
  const [target, setTarget] = useState<CollaborationTarget>('codex');
  const [input, setInput] = useState('');
  // 协作群发文件（11-02 起只打在构建产物上，11-12 搬回源码）：上传后把 [附件:名字](地址) 接进输入框，写法和主聊天一样
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const attach = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    if (!files.length) return;
    setUploading(true); setError('');
    try {
      let text = '';
      for (const file of files) {
        const uploaded = await WeimianBackend.uploadAttachment(file);
        const name = String(uploaded.name || file.name).replace(/[[\]()]/g, '_');
        text += (text ? '\n' : '') + `[附件:${name}](/api/attachments/${uploaded.id}?name=${encodeURIComponent(name)})`;
      }
      setInput(previous => (previous && !/\n$/.test(previous) ? previous + '\n' : previous) + text);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setUploading(false); }
  };
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [quoted, setQuoted] = useState<CollaborationMessage | null>(null);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (searchActive.current) return;
    try { const next = await WeimianBackend.collaborationRoom(); if (!searchActive.current) setRoom(next); setError(''); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); const timer = window.setInterval(() => void load(), 5000); return () => window.clearInterval(timer); }, [load]);

  const messages = useMemo(() => room?.messages || [], [room]);
  useLayoutEffect(() => {
    if (activeApp !== AppID.Collaboration) { entered.current = false; return; }
    if (!entered.current) { followLatest.current = true; entered.current = true; if (searchActive.current) { searchActive.current = false; setQuery(''); void load(); } }
    const list = listRef.current;
    if (!loading && list && followLatest.current && !searchActive.current) list.scrollTop = list.scrollHeight;
  }, [activeApp, loading, messages]);
  const toggleSelected = (id: string) => setSelectedIds(previous => { const next = new Set(previous); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const deleteOne = async (message: CollaborationMessage) => {
    if (!window.confirm('删除这条消息？')) return;
    try { await WeimianBackend.deleteCollaborationMessage(message.id); setRoom(previous => previous ? { ...previous, messages: previous.messages.filter(item => item.id !== message.id) } : previous); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };
  const completeOne = async (message: CollaborationMessage) => {
    try {
      const completed = await WeimianBackend.completeCollaborationMessage(message.id);
      setRoom(previous => previous ? { ...previous, messages: previous.messages.map(item => item.id === completed.id ? completed : item) } : previous);
      setError('');
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };
  const deleteSelected = async () => {
    if (!selectedIds.size || !window.confirm(`删除选中的 ${selectedIds.size} 条消息？`)) return;
    try { const ids = [...selectedIds]; await WeimianBackend.deleteCollaborationMessages(ids); setRoom(previous => previous ? { ...previous, messages: previous.messages.filter(item => !selectedIds.has(item.id)) } : previous); setSelectedIds(new Set()); setSelectionMode(false); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };
  const search = async () => {
    const text = query.trim();
    searchActive.current = Boolean(text);
    if (!text) { followLatest.current = true; void load(); return; }
    setSearching(true);
    try { const result = await WeimianBackend.collaborationSearch(text); setRoom(previous => previous ? { ...previous, messages: result.items } : previous); setError(''); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setSearching(false); }
  };
  const send = async (event: React.FormEvent) => {
    event.preventDefault();
    const content = input.trim();
    if (!content || sending) return;
    setSending(true); setError('');
    try { const message = await WeimianBackend.sendCollaborationMessage(content, target, quoted?.id); followLatest.current = true; searchActive.current = false; setRoom(previous => previous ? { ...previous, messages: [...previous.messages, message] } : previous); setInput(''); setQuoted(null); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setSending(false); }
  };
  return <div className="flex h-full min-h-0 flex-col bg-gradient-to-b from-accent-50 via-white to-accent-50 text-stone-800">
    <header className="border-b border-accent-100 bg-white/90 px-4 py-3 backdrop-blur">
      <div className="flex items-center gap-2"><button type="button" onClick={closeApp} className="rounded-xl p-2 text-stone-500 hover:bg-stone-100" title="退出"><X size={20} /></button><div className="grid h-9 w-9 place-items-center rounded-2xl bg-accent-100 text-accent-600"><UsersThree size={20} weight="fill" /></div><div><h1 className="font-semibold">协作群</h1><button type="button" onClick={() => openApp(AppID.PlanBook)} className="text-xs text-accent-600">计划本</button><p className="text-[11px] text-stone-500">我 · {names.companion} · 开发助手</p></div><button type="button" onClick={() => { searchActive.current = false; setQuery(''); followLatest.current = true; void load(); }} className="ml-auto rounded-xl p-2 text-stone-400 hover:bg-stone-100" title="刷新"><ArrowClockwise size={18} /></button></div>
      <div className="mt-2 flex items-center gap-2"><div className="flex min-w-0 flex-1 items-center gap-2 rounded-xl bg-stone-100 px-3 py-2"><MagnifyingGlass size={15} className="shrink-0 text-stone-400" /><input value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') void search(); }} placeholder="查找协作记录" className="min-w-0 flex-1 bg-transparent text-xs outline-none" /></div><button type="button" onClick={() => void search()} className="rounded-xl bg-stone-100 px-3 py-2 text-xs text-stone-600">{searching ? '查找中' : '查找'}</button><span className="rounded-xl bg-amber-100 px-2.5 py-2 text-[10px] font-semibold text-amber-800">待处理 {messages.filter(message => message.status !== 'complete').length}</span><button type="button" onClick={() => { setSelectionMode(previous => !previous); setSelectedIds(new Set()); }} className={`rounded-xl p-2 ${selectionMode ? 'bg-accent-600 text-white' : 'bg-stone-100 text-stone-500'}`} title="多选"><CheckSquare size={17} /></button></div>
      <div className="mt-2 flex gap-2 overflow-x-auto">{room?.participants.map(participant => <span key={participant.id} className="shrink-0 rounded-full bg-stone-100 px-2.5 py-1 text-[10px] text-stone-600"><span className={`mr-1 inline-block h-1.5 w-1.5 rounded-full ${participant.online ? 'bg-emerald-400' : 'bg-stone-300'}`} />{participant.name}</span>)}</div>
    </header>
    <main ref={listRef} onScroll={() => { const list = listRef.current; if (list) followLatest.current = list.scrollHeight - list.scrollTop - list.clientHeight < 80; }} className="min-h-0 flex-1 overflow-y-auto p-4">{loading && <p className="py-10 text-center text-sm text-stone-400">正在打开协作群…</p>}{!loading && !messages.length && <div className="rounded-3xl border border-dashed border-accent-200 bg-white/70 p-6 text-center"><ReplyIcon size={28} className="mx-auto text-accent-500" /><p className="mt-2 text-sm font-medium">没有匹配的记录</p></div>}<div className="space-y-3">{messages.map(message => <article key={message.id} className={`rounded-2xl border p-3 shadow-sm ${selectedIds.has(message.id) ? 'border-accent-400 bg-accent-50' : 'border-white bg-white/85'}`} onClick={() => selectionMode && toggleSelected(message.id)}><div className="flex items-center gap-2 text-[11px] text-stone-400"><span className="font-semibold text-accent-600">{authorName(message.author, message.metadata.agent)}</span><span className="flex-1">回复：{TARGETS.find(item => item.id === message.target)?.label}</span>{selectionMode && <span className={`grid h-5 w-5 place-items-center rounded-full border ${selectedIds.has(message.id) ? 'border-accent-600 bg-accent-600 text-white' : 'border-stone-300'}`}>{selectedIds.has(message.id) && <Check size={12} />}</span>}{!selectionMode && <><button type="button" onClick={() => setQuoted(message)} className="rounded-lg p-1.5 text-stone-400 hover:bg-stone-100" title="引用"><Quotes size={15} /></button><button type="button" onClick={() => void deleteOne(message)} className="rounded-lg p-1.5 text-stone-400 hover:bg-rose-50 hover:text-rose-500" title="删除"><Trash size={15} /></button></>}</div>{typeof message.metadata.quoted_content === 'string' && <div className="mt-2 rounded-xl border-l-2 border-accent-300 bg-accent-50/70 px-3 py-2 text-xs text-stone-500">引用 {authorName(message.metadata.quoted_author as string | undefined, message.metadata.quoted_agent)}：{message.metadata.quoted_content}</div>}<p className="mt-2 whitespace-pre-wrap text-sm leading-6">{withAttachments(message.content)}</p><div className="mt-2 flex items-center justify-between"><span className={`text-[10px] ${message.status === 'complete' ? 'text-emerald-600' : 'text-amber-600'}`}>{message.status === 'complete' ? (message.metadata.manually_completed ? '已手动标记完成' : '已完成') : '待处理 · 验收后标记完成'}</span>{!selectionMode && message.status !== 'complete' && <button type="button" onClick={event => { event.stopPropagation(); void completeOne(message); }} className="flex items-center gap-1 rounded-lg bg-emerald-100 px-2.5 py-1.5 text-[10px] font-semibold text-emerald-800 shadow-sm hover:bg-emerald-200"><Check size={13}/>✅ 标记完成</button>}</div></article>)}</div>{error && <p className="mt-3 rounded-xl bg-rose-50 px-3 py-2 text-xs text-rose-600">{error}</p>}</main>
    <footer className="border-t border-accent-100 bg-white/90 p-3">{selectionMode ? <div className="flex items-center gap-2"><span className="flex-1 text-xs text-stone-500">已选 {selectedIds.size} 条</span><button type="button" onClick={() => { setSelectedIds(new Set(messages.map(message => message.id))); }} className="rounded-xl bg-stone-100 px-3 py-2 text-xs text-stone-600">全选</button><button type="button" disabled={!selectedIds.size} onClick={() => void deleteSelected()} className="flex items-center gap-1 rounded-xl bg-rose-500 px-3 py-2 text-xs text-white disabled:opacity-40"><Trash size={14} />删除</button></div> : <><div className="mb-2 flex gap-2 overflow-x-auto">{TARGETS.map(item => <button key={item.id} type="button" onClick={() => setTarget(item.id)} className={`shrink-0 rounded-xl px-3 py-2 text-left text-xs transition ${target === item.id ? 'bg-accent-600 text-white shadow-sm' : 'bg-stone-100 text-stone-600'}`}><span className="block font-semibold">{item.label}</span><span className={`mt-0.5 block text-[10px] ${target === item.id ? 'text-accent-100' : 'text-stone-400'}`}>{item.detail}</span></button>)}</div>{quoted && <div className="mb-2 flex items-start gap-2 rounded-xl bg-accent-50 px-3 py-2 text-xs text-stone-600"><Quotes size={14} className="mt-0.5 text-accent-500" /><span className="min-w-0 flex-1 truncate">引用 {authorName(quoted.author, quoted.metadata.agent)}：{quoted.content}</span><button type="button" onClick={() => setQuoted(null)} className="text-stone-400"><X size={14} /></button></div>}<form onSubmit={send} className="flex items-end gap-2"><input ref={fileRef} type="file" multiple className="hidden" accept="image/png,image/jpeg,image/webp,image/gif,text/plain,text/markdown,text/html,application/json,application/pdf" onChange={event => void attach(event)} /><button type="button" disabled={uploading} onClick={() => fileRef.current?.click()} className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-stone-100 text-stone-600 disabled:opacity-40" title="发文件">{uploading ? '…' : <Paperclip size={19} />}</button><textarea value={input} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} rows={2} placeholder={`给${TARGETS.find(item => item.id === target)?.label}发消息…`} className="min-h-12 flex-1 resize-none rounded-2xl bg-stone-100 px-3 py-3 text-sm outline-none focus:ring-2 focus:ring-accent-300" /><button disabled={sending || !input.trim()} className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-accent-600 text-white disabled:opacity-40"><PaperPlaneTilt size={19} weight="fill" /></button></form></>}</footer>
  </div>;
};

export default CollaborationApp;


/** 消息里的 [附件:名字](/api/attachments/…)：图片显示成小图，别的显示成可点的链接。 */
function withAttachments(content: string): React.ReactNode {
  const pattern = /\[附件:([^\]]+)\]\((\/api\/attachments\/[^)]+)\)/g;
  const out: React.ReactNode[] = [];
  let last = 0;
  for (const match of content.matchAll(pattern)) {
    const at = match.index ?? 0;
    if (at > last) out.push(content.slice(last, at));
    const [, name, href] = match;
    out.push(/\.(png|jpe?g|gif|webp)$/i.test(name)
      ? <a key={out.length} href={href} target="_blank" rel="noreferrer" className="my-1 block"><img src={href} alt={name} className="max-h-48 max-w-full rounded-xl border border-stone-200" /></a>
      : <a key={out.length} href={href} target="_blank" rel="noreferrer" className="my-1 inline-block rounded-lg bg-accent-50 px-2.5 py-1 text-xs text-accent-700 underline">📎 {name}</a>);
    last = at + match[0].length;
  }
  if (!out.length) return content;
  if (last < content.length) out.push(content.slice(last));
  return out;
}
