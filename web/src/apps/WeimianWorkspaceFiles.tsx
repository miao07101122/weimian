import React, { useEffect, useState } from 'react';
import { ArrowClockwise, Check, Copy, DownloadSimple, Eye, File, Trash } from '@phosphor-icons/react';
import { WeimianBackend } from '../lib/weimianBackend';
import { useShell } from '../shell/ShellContext';
import { isGuestMode } from '../guest/store';

type WorkspaceFile = { path: string; size: number };

export const WeimianWorkspaceFiles: React.FC = () => {
  const { names } = useShell();
  const [items, setItems] = useState<WorkspaceFile[]>([]);
  const [preview, setPreview] = useState<{ path: string; content: string } | null>(null);
  const [message, setMessage] = useState('');
  const [copiedPath, setCopiedPath] = useState('');
  const [downloadingPath, setDownloadingPath] = useState('');
  const [loading, setLoading] = useState(false);
  const load = async () => {
    setLoading(true);
    try { setItems((await WeimianBackend.workspaceFiles()).items); setMessage(''); }
    catch (error) { setMessage(error instanceof Error ? error.message : String(error)); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); }, []);
  const download = async (item: WorkspaceFile) => {
    setDownloadingPath(item.path);
    try {
      if (isGuestMode()) {
        // 页面跳转不经过游客模拟层，静态部署会 404；这里先拿到 Blob 再本地触发下载。
        const blob = await WeimianBackend.workspaceDownloadBlob(item.path);
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = item.path.split('/').pop() || 'file';
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else {
        window.location.assign(WeimianBackend.workspaceDownloadUrl(item.path));
      }
      setMessage('');
    } catch (error) { setMessage(error instanceof Error ? error.message : String(error)); }
    finally { window.setTimeout(() => setDownloadingPath(path => path === item.path ? '' : path), 1200); }
  };
  const remove = async (item: WorkspaceFile) => {
    if (!window.confirm(`确定删除“${item.path}”吗？此操作不可撤销。`)) return;
    try {
      await WeimianBackend.deleteWorkspaceFile(item.path);
      setItems(current => current.filter(entry => entry.path !== item.path));
      if (preview?.path === item.path) setPreview(null);
      setMessage('');
    } catch (error) { setMessage(error instanceof Error ? error.message : String(error)); }
  };
  const copy = async (item: WorkspaceFile) => {
    try {
      const value = await WeimianBackend.workspaceFile(item.path);
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value.content);
      } else {
        const textarea = document.createElement('textarea');
        textarea.value = value.content;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        if (!document.execCommand('copy')) throw new Error('当前浏览器不支持复制到剪贴板。');
        textarea.remove();
      }
      setCopiedPath(item.path);
      setMessage('');
      window.setTimeout(() => setCopiedPath(path => path === item.path ? '' : path), 1600);
    } catch (error) { setMessage(error instanceof Error ? error.message : String(error)); }
  };
  return <section className="space-y-3">
    <div className="flex items-center justify-between"><div><h2 className="text-sm font-semibold">{names.companion}的工作区</h2><p className="text-[11px] text-stone-500">{items.length} 个文件</p></div><button type="button" onClick={() => void load()} disabled={loading} className="grid h-9 w-9 place-items-center rounded-xl bg-white text-stone-600 disabled:opacity-40" title="刷新"><ArrowClockwise size={17}/></button></div>
    {message && <p className="rounded-xl bg-rose-50 p-3 text-xs text-rose-700">{message}</p>}
    {!loading && items.length === 0 && <p className="rounded-xl bg-white p-8 text-center text-xs text-stone-400">工作区里还没有文件</p>}
    {items.map(item => <article key={item.path} className="flex items-center gap-3 rounded-xl bg-white p-3"><File size={20} className="shrink-0 text-accent-500"/><div className="min-w-0 flex-1"><b className="block truncate text-xs">{item.path}</b><span className="text-[10px] text-stone-400">{item.size < 1024 ? `${item.size} B` : `${(item.size / 1024).toFixed(1)} KB`}</span></div><button type="button" onClick={async () => { try { setPreview(await WeimianBackend.workspaceFile(item.path)); } catch (error) { setMessage(error instanceof Error ? error.message : String(error)); } }} className="grid h-9 w-9 place-items-center rounded-lg bg-stone-100" title="预览"><Eye size={16}/></button><button type="button" onClick={() => void copy(item)} className="grid h-9 w-9 place-items-center rounded-lg bg-stone-100 text-stone-700" title="复制内容">{copiedPath === item.path ? <Check size={16} className="text-emerald-600"/> : <Copy size={16}/>}</button><button type="button" onClick={() => download(item)} disabled={downloadingPath === item.path} className="grid h-9 w-9 place-items-center rounded-lg bg-accent-100 text-accent-700 disabled:opacity-40" title={downloadingPath === item.path ? '处理中…' : '下载'}><DownloadSimple size={16}/></button><button type="button" onClick={() => void remove(item)} className="grid h-9 w-9 place-items-center rounded-lg bg-rose-50 text-rose-600" title="删除"><Trash size={16}/></button></article>)}
    {preview && <div className="overflow-hidden rounded-xl bg-stone-900 p-3 text-stone-100"><div className="mb-2 flex items-center justify-between gap-2"><b className="truncate text-xs">{preview.path}</b><button type="button" onClick={() => setPreview(null)} className="text-xs text-stone-300">关闭</button></div>{/\.html?$/i.test(preview.path) ? <iframe title={preview.path} srcDoc={preview.content} sandbox="allow-scripts" className="h-[65vh] w-full rounded-lg bg-white"/> : <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words text-[11px] leading-5">{preview.content}</pre>}</div>}
  </section>;
};
