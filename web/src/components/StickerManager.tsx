import React, { useEffect, useState } from 'react';
import { useShell } from '../shell/ShellContext';
import { WeimianBackend, type WeimianSticker } from '../lib/weimianBackend';

const MAX_BYTES = 2 * 1024 * 1024;
const MAX_BATCH = 30;
const TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];
const box = 'w-full rounded-xl bg-stone-100 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-accent-300';
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** 文件名变默认名字：去扩展名、去方括号、合并空白，最长 40 字。 */
export const nameFromFile = (fileName: string) => fileName.replace(/\.[^.]+$/, '').replace(/[[\]]/g, '').replace(/\s+/g, ' ').trim().slice(0, 40) || '表情';
/** 和已有名字重了就加 -2、-3…… */
export const uniqueName = (base: string, taken: Set<string>) => {
  if (!taken.has(base)) return base;
  for (let i = 2; ; i += 1) { const tail = `-${i}`; const n = base.slice(0, 40 - tail.length) + tail; if (!taken.has(n)) return n; }
};
/** 上传前本地先挑出明显不行的（格式、大小），后端还会再查一遍。 */
export const localProblem = (f: File) => (!TYPES.includes(f.type) ? '格式不对：只支持 PNG、JPEG、GIF 或 WebP。' : f.size > MAX_BYTES ? '超过 2MB。' : '');

type Pending = { key: number; file: File; name: string; desc: string; state: 'wait' | 'ok' | 'fail'; error?: string };
let seq = 0;

/** 设置里的表情包管理：批量上传、改名字/说明、删除。说明会给 AI 看，用来挑表情。 */
export const StickerManager: React.FC = () => {
  const { names } = useShell();
  const companion = names?.companion || 'AI';
  const [items, setItems] = useState<WeimianSticker[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [msg, setMsg] = useState('');
  const [queue, setQueue] = useState<Pending[]>([]);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [inputKey, setInputKey] = useState(0);

  useEffect(() => { WeimianBackend.stickers().then(r => setItems(r.items)).catch(e => setMsg(errText(e))).finally(() => setLoaded(true)); }, []);

  const pick = (files: File[]) => {
    setMsg(''); setInputKey(k => k + 1);
    if (!files.length) return;
    const room = MAX_BATCH - queue.filter(p => p.state !== 'ok').length;
    if (files.length > room) setMsg(`一次最多 ${MAX_BATCH} 张，多出来的没加进来。`);
    const taken = new Set([...items.map(i => i.name), ...queue.filter(p => p.state !== 'ok').map(p => p.name)]);
    const added = files.slice(0, Math.max(room, 0)).map(file => {
      const name = uniqueName(nameFromFile(file.name), taken); taken.add(name);
      const problem = localProblem(file);
      return { key: ++seq, file, name, desc: '', state: problem ? 'fail' : 'wait', error: problem || undefined } as Pending;
    });
    setQueue(q => [...q.filter(p => p.state !== 'ok'), ...added]);
  };
  const patch = (key: number, change: Partial<Pending>) => setQueue(q => q.map(p => (p.key === key ? { ...p, ...change } : p)));
  const waiting = queue.filter(p => p.state === 'wait' || (p.state === 'fail' && !localProblem(p.file)));
  const uploadAll = async () => {
    if (busy || !waiting.length) return;
    setBusy(true); setMsg('');
    let ok = 0; let fail = 0;
    const seen = new Set<string>();
    for (const p of waiting) {
      const name = p.name.trim();
      let error = !name ? '名字不能为空。' : /[[\]]/.test(name) ? '名字里不能有方括号。' : seen.has(name) ? '和这批里另一张重名了。' : '';
      seen.add(name);
      if (!error) {
        try { const r = await WeimianBackend.uploadSticker(p.file, name, p.desc.trim()); setItems(r.items); patch(p.key, { state: 'ok', error: undefined }); ok += 1; continue; }
        catch (e) { error = errText(e); }
      }
      patch(p.key, { state: 'fail', error }); fail += 1;
    }
    setMsg(fail ? `成功 ${ok} 张，失败 ${fail} 张（原因见列表，改好可以再传）。` : `已添加 ${ok} 张。`);
    setBusy(false);
  };
  const saveEdit = async (id: string) => {
    if (!editName.trim() || busy) return;
    setBusy(true);
    try { const r = await WeimianBackend.updateSticker(id, { name: editName.trim(), description: editDesc.trim() }); setItems(r.items); setEditing(null); setMsg('已保存。'); }
    catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  };
  const remove = async (item: WeimianSticker) => {
    if (busy || !window.confirm(`删除表情包「${item.name}」？删了以后${companion}就不能再发它了。`)) return;
    setBusy(true);
    try { const r = await WeimianBackend.deleteSticker(item.id); setItems(r.items); setMsg('已删除。'); }
    catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  };

  return <section className="space-y-4 rounded-2xl bg-white p-4 shadow-sm">
    <div><b className="text-sm">添加表情包</b><p className="mt-1 text-[11px] leading-5 text-stone-400">可一次选多张（最多 30 张），每张最大 2MB，支持 PNG/JPEG/GIF/WebP。说明写这张图什么时候用，{companion}会按说明挑表情。</p></div>
    <input key={inputKey} type="file" multiple accept={TYPES.join(',')} aria-label="选择图片" onChange={e => pick(Array.from(e.target.files || []))} className="block w-full text-xs" />
    {queue.length > 0 && <ul className="space-y-2" aria-label="待上传">{queue.map(p => <li key={p.key} className={`rounded-xl border p-2 ${p.state === 'fail' ? 'border-rose-200 bg-rose-50' : p.state === 'ok' ? 'border-accent-200 bg-accent-50' : 'border-stone-200'}`}>
      <div className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-[11px] text-stone-400">{p.file.name}</span>
        <span className="shrink-0 text-[11px]">{p.state === 'ok' ? <span className="text-accent-700">成功</span> : p.state === 'fail' ? <span className="text-rose-500">失败</span> : <span className="text-stone-400">待上传</span>}</span>
        {p.state !== 'ok' && <button type="button" disabled={busy} onClick={() => setQueue(q => q.filter(x => x.key !== p.key))} className="shrink-0 text-[11px] text-stone-500">去掉</button>}
      </div>
      {p.error && <p className="mt-1 text-[11px] text-rose-500">{p.error}</p>}
      {p.state !== 'ok' && !localProblem(p.file) && <div className="mt-1.5 space-y-1.5">
        <input className={box} value={p.name} maxLength={40} disabled={busy} onChange={e => patch(p.key, { name: e.target.value, state: 'wait', error: undefined })} placeholder="名字（聊天里用它发送）" aria-label="名字" />
        <input className={box} value={p.desc} maxLength={200} disabled={busy} onChange={e => patch(p.key, { desc: e.target.value })} placeholder="含义说明（可不填），例：被夸时得意地转圈" aria-label="说明" />
      </div>}
    </li>)}</ul>}
    <button type="button" disabled={!waiting.length || busy} onClick={() => void uploadAll()} className="w-full rounded-xl bg-stone-900 py-2.5 text-xs font-semibold text-white disabled:opacity-40">{busy ? '上传中…' : waiting.length ? `上传 ${waiting.length} 张` : '上传添加'}</button>
    {msg && <p role="status" className="text-xs text-accent-700">{msg}</p>}
    <div className="text-xs text-stone-500">{loaded ? `共 ${items.length} 个` : '正在读取…'}</div>
    <ul className="space-y-2">{items.map(item => <li key={item.id} className="flex gap-3 rounded-xl bg-stone-50 p-2">
      <img src={item.url} alt={item.name} className="h-14 w-14 shrink-0 rounded-lg object-contain" />
      {editing === item.id ? <div className="min-w-0 flex-1 space-y-1.5">
        <input className={box} value={editName} maxLength={40} onChange={e => setEditName(e.target.value)} aria-label="新名字" />
        <textarea className={box} value={editDesc} maxLength={200} rows={2} onChange={e => setEditDesc(e.target.value)} aria-label="新说明" placeholder="含义说明" />
        <div className="flex gap-2 text-xs"><button type="button" disabled={busy} onClick={() => void saveEdit(item.id)} className="rounded-lg bg-stone-900 px-3 py-1 text-white">保存</button><button type="button" onClick={() => setEditing(null)} className="rounded-lg bg-stone-200 px-3 py-1">取消</button></div>
      </div> : <div className="min-w-0 flex-1">
        <div className="truncate text-sm">{item.name}</div>
        <div className="line-clamp-2 text-[11px] text-stone-400">{item.description || '没写说明'}</div>
        <div className="mt-1 flex gap-3 text-[11px]"><button type="button" onClick={() => { setEditing(item.id); setEditName(item.name); setEditDesc(item.description || ''); }} className="text-accent-700">编辑</button><button type="button" disabled={busy} onClick={() => void remove(item)} className="text-rose-500">删除</button></div>
      </div>}
    </li>)}</ul>
  </section>;
};
