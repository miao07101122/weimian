import React, { useEffect, useRef, useState } from 'react';
import { useShell } from '../shell/ShellContext';
import { WeimianBackend, type WeimianSticker } from '../lib/weimianBackend';
import { FILTER_ALL, FILTER_NONE, categoryOf, countByCategory, filterStickers, mergeCategories } from '../lib/stickerCategories';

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
const EXT_OK = /\.(png|jpe?g|gif|webp)$/i;
const OK_TYPE_GUESSES = ['', 'application/octet-stream', 'image/jpg', 'image/pjpeg', 'image/x-png'];
export const localProblem = (f: File) => {
  if (!f.size) return '这张图读出来是空的（0 字节）：手机没有把照片真正交给网页，换一张，或用下面的「备用方式」。';
  if (/heic|heif/i.test(f.type) || /\.(heic|heif)$/i.test(f.name)) return 'HEIC/HEIF 格式不支持：请先转成 JPG 或 PNG（相机里选「最兼容」格式，或者截图后再传）。';
  const type = (f.type || '').toLowerCase();
  const typeOk = TYPES.includes(type) || (OK_TYPE_GUESSES.includes(type) && EXT_OK.test(f.name));
  if (!typeOk) return '格式不对：只支持 PNG、JPEG、GIF 或 WebP。';
  return f.size > MAX_BYTES ? `超过 2MB（这张 ${(f.size / 1048576).toFixed(1)}MB）。` : '';
};

type Pending = { key: number; file: File; name: string; desc: string; state: 'wait' | 'ok' | 'fail'; error?: string };
let seq = 0;

/** 设置里的表情包管理：批量上传、改名字/说明/分类、删除、分类筛选与批量归类。说明会给 AI 看，用来挑表情。 */
export const StickerManager: React.FC = () => {
  const { names } = useShell();
  const companion = names?.companion || 'AI';
  const [items, setItems] = useState<WeimianSticker[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [msg, setMsgText] = useState('');
  const [bad, setBad] = useState(false);
  const say = (text: string, isError = false) => { setMsgText(text); setBad(isError); };
  const msgRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (msg && bad) msgRef.current?.scrollIntoView?.({ block: 'nearest' }); }, [msg, bad]);
  const [queue, setQueue] = useState<Pending[]>([]);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [inputKey, setInputKey] = useState(0);
  const [categories, setCategories] = useState<string[]>([]);
  const [filter, setFilter] = useState(FILTER_ALL);
  const [query, setQuery] = useState('');
  const [newCat, setNewCat] = useState('');
  const [editCat, setEditCat] = useState('');
  const [uploadCat, setUploadCat] = useState('');
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [moveTo, setMoveTo] = useState('');
  const take = (r: { items: WeimianSticker[]; categories?: string[] }) => { setItems(r.items); setCategories(mergeCategories(r.categories, r.items)); };
  const [linkUrl, setLinkUrl] = useState('');
  /** 把关键步骤和异常写进后端日志（只写文字，不传图片）；上报失败不影响使用。 */
  const report = (event: string, detail = '') => { try { void WeimianBackend.clientLog?.(event, detail); } catch { /* 上报失败不管 */ } };
  const flow = useRef<{ clicked: boolean; left: boolean; got: boolean; timer?: ReturnType<typeof setTimeout>; back?: ReturnType<typeof setTimeout> }>({ clicked: false, left: false, got: false });
  useEffect(() => {
    const away = () => { if (flow.current.clicked) flow.current.left = true; };
    const back = () => {
      const f = flow.current;
      if (!f.clicked || !f.left || f.got) return;
      clearTimeout(f.back);
      f.back = setTimeout(() => {
        if (f.got) return;
        say('选择器关闭了，但页面没有收到图片：可能没选图，或手机没把照片交给网页。请再试一次，仍然不行就用下面的「备用方式」。', true);
        report('picker_no_result', 'closed_without_change');
      }, 1500);
    };
    const onVis = () => (document.visibilityState === 'hidden' ? away() : back());
    const onErr = (e: ErrorEvent) => { say(`页面出了点小错：${e.message || '未知错误'}。已记录下来，换个方式再试。`, true); report('js_error', `${e.message} @${e.filename}:${e.lineno}`); };
    const onRej = (e: PromiseRejectionEvent) => { const m = errText(e.reason); say(`页面出了点小错：${m}。已记录下来，换个方式再试。`, true); report('js_unhandled_rejection', m); };
    window.addEventListener('blur', away); window.addEventListener('focus', back);
    document.addEventListener('visibilitychange', onVis);
    window.addEventListener('error', onErr); window.addEventListener('unhandledrejection', onRej);
    return () => {
      window.removeEventListener('blur', away); window.removeEventListener('focus', back);
      document.removeEventListener('visibilitychange', onVis);
      window.removeEventListener('error', onErr); window.removeEventListener('unhandledrejection', onRej);
      clearTimeout(flow.current.timer); clearTimeout(flow.current.back);
    };
  }, []);
  /** 点了选择文件：马上说一声，3 秒内选择器没弹出来也要说。 */
  const opened = () => {
    const f = flow.current;
    f.clicked = true; f.left = false; f.got = false;
    clearTimeout(f.timer); clearTimeout(f.back);
    say('正在打开系统的图片选择器……选好图片后会回到这里。');
    report('picker_click');
    f.timer = setTimeout(() => {
      if (f.left || f.got) return;
      say('选择器好像没弹出来（等了 3 秒）。请再点一次；还是不行就用下面的「备用方式」。', true);
      report('picker_not_shown', 'no_blur_3s');
    }, 3000);
  };
  const fileInfo = (f: File) => `${(f.name.match(/\.([A-Za-z0-9]{1,5})$/)?.[1] || '无后缀').toLowerCase()}/${f.type || '无类型'}/${f.size}B`;

  useEffect(() => { WeimianBackend.stickers().then(r => take(r)).catch(e => say(errText(e), true)).finally(() => setLoaded(true)); }, []);

  const pick = (files: File[], via = '选图') => {
    try {
      const f = flow.current; f.got = true; clearTimeout(f.timer); clearTimeout(f.back);
      setInputKey(k => k + 1);
      if (!files.length) { say('选择器返回了 0 张图片：可能没有选中，或手机没把照片交给网页。请再选一次，仍然不行就用下面的「备用方式」。', true); report('picked_zero', via); return; }
      const room = MAX_BATCH - queue.filter(p => p.state !== 'ok').length;
      const over = files.length > room ? `一次最多 ${MAX_BATCH} 张，多出来的没加进来。` : '';
      const taken = new Set([...items.map(i => i.name), ...queue.filter(p => p.state !== 'ok').map(p => p.name)]);
      const added = files.slice(0, Math.max(room, 0)).map(file => {
        const name = uniqueName(nameFromFile(file.name), taken); taken.add(name);
        const problem = localProblem(file);
        return { key: ++seq, file, name, desc: '', state: problem ? 'fail' : 'wait', error: problem || undefined } as Pending;
      });
      setQueue(q => [...q.filter(p => p.state !== 'ok'), ...added]);
      const okN = added.filter(p => p.state === 'wait').length;
      const badN = added.length - okN;
      say(`${over}${okN ? `已收到 ${files.length} 张图片，${okN} 张可以上传${badN ? `，${badN} 张不合格（红字有原因）` : ''}。下一步：点下面的「上传 ${okN} 张」。` : `收到 ${files.length} 张图片，但都不能用，原因见下面的红字。`}`, !okN || Boolean(over));
      report('picked', `via=${via} n=${files.length} ok=${okN} ${files.slice(0, 8).map(fileInfo).join(' | ')}`);
    } catch (e) { say(`处理选中的图片时出错：${errText(e)}。已记录下来，请换个方式再试。`, true); report('js_error', `pick: ${errText(e)}`); }
  };
  /** 不依赖系统选择器：从链接读图（同站的聊天图片一定能读，别的网站要对方允许）。 */
  const addFromLink = async () => {
    const raw = linkUrl.trim();
    if (!raw) { say('先把图片链接粘贴到输入框里，再点「从链接添加」。', true); return; }
    let url: URL;
    try { url = new URL(raw, window.location.href); } catch { say('这不是有效的链接，请检查后再贴。', true); report('link_bad', 'invalid_url'); return; }
    if (url.protocol !== 'https:' && url.protocol !== 'http:') { say('只支持 http 或 https 开头的图片链接。', true); report('link_bad', url.protocol); return; }
    say('正在读取这个链接里的图片……');
    report('link_start', url.host);
    try {
      const r = await fetch(url.href, { credentials: url.origin === window.location.origin ? 'same-origin' : 'omit' });
      if (!r.ok) { say(`读取链接失败（${r.status}），链接可能已经失效。`, true); report('link_fail', `status=${r.status}`); return; }
      const blob = await r.blob();
      const type = blob.type.startsWith('image/') ? blob.type : '';
      const ext = ({ 'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp' } as Record<string, string>)[type] || '';
      let name = url.searchParams.get('name') || decodeURIComponent(url.pathname.split('/').pop() || '') || '链接图片';
      if (!/\.[A-Za-z0-9]{2,5}$/.test(name)) name += ext;
      setLinkUrl('');
      pick([new File([blob], name, { type })], '链接');
    } catch (e) {
      say('读取链接失败：这个网站可能不允许网页直接读取图片，或者网络不通。可以把图片保存到相册后用上面的选图，或换用聊天里的图片链接。', true);
      report('link_fail', errText(e));
    }
  };
  const patch = (key: number, change: Partial<Pending>) => setQueue(q => q.map(p => (p.key === key ? { ...p, ...change } : p)));
  const waiting = queue.filter(p => p.state === 'wait' || (p.state === 'fail' && !localProblem(p.file)));
  const runUpload = async () => {
    if (busy) return;
    if (!waiting.length) { report('upload_blocked', `queue=${queue.length}`); say(queue.length ? '没有能上传的图片：格式不对或太大的已标红，请「去掉」后重新选。' : '还没选图片：先点上面的「选择文件」选好图片，再点这里上传。', true); return; }
    setBusy(true); say('');
    let ok = 0; let fail = 0; let firstError = '';
    report('upload_start', `n=${waiting.length}`);
    const seen = new Set<string>();
    for (const p of waiting) {
      const name = p.name.trim();
      let error = !name ? '名字不能为空。' : /[[\]]/.test(name) ? '名字里不能有方括号。' : seen.has(name) ? '和这批里另一张重名了。' : '';
      seen.add(name);
      if (!error) {
        try { const r = uploadCat ? await WeimianBackend.uploadSticker(p.file, name, p.desc.trim(), uploadCat) : await WeimianBackend.uploadSticker(p.file, name, p.desc.trim()); take(r); patch(p.key, { state: 'ok', error: undefined }); ok += 1; continue; }
        catch (e) { error = errText(e); }
      }
      patch(p.key, { state: 'fail', error }); fail += 1; if (!firstError) firstError = error;
    }
    report('upload_done', `ok=${ok} fail=${fail}${firstError ? ` first_error=${firstError}` : ''}`);
    say(fail ? `成功 ${ok} 张，失败 ${fail} 张（原因见列表，改好可以再传）。` : `已添加 ${ok} 张。`, fail > 0);
    setBusy(false);
  };
  const uploadAll = async () => { try { await runUpload(); } catch (e) { say(`上传出错：${errText(e)}`, true); setBusy(false); } };
  const saveEdit = async (id: string) => {
    if (busy) return;
    if (!editName.trim()) { say('名字不能为空。', true); return; }
    setBusy(true);
    const old = items.find(i => i.id === id);
    const body: { name: string; description: string; category?: string } = { name: editName.trim(), description: editDesc.trim() };
    if (editCat !== (old ? categoryOf(old) : '')) body.category = editCat;
    try { const r = await WeimianBackend.updateSticker(id, body); take(r); setEditing(null); say('已保存。'); }
    catch (e) { say(errText(e), true); } finally { setBusy(false); }
  };
  const remove = async (item: WeimianSticker) => {
    if (busy || !window.confirm(`删除表情包「${item.name}」？删了以后${companion}就不能再发它了。`)) return;
    setBusy(true);
    try { const r = await WeimianBackend.deleteSticker(item.id); take(r); say('已删除。'); }
    catch (e) { say(errText(e), true); } finally { setBusy(false); }
  };

  const act = async <T extends { items: WeimianSticker[]; categories?: string[] }>(job: () => Promise<T>, done: (r: T) => string) => {
    if (busy) return;
    setBusy(true); say('');
    try { const r = await job(); take(r); say(done(r)); }
    catch (e) { say(errText(e), true); } finally { setBusy(false); }
  };
  const addCategory = () => { const name = newCat.trim(); if (!name) { say('先写分类名。', true); return; } void act(() => WeimianBackend.createStickerCategory(name), () => { setNewCat(''); return `已建分类「${name}」。`; }); };
  const renameCategory = (name: string) => {
    const next = window.prompt(`把分类「${name}」改成：（改成已有的分类名就是合并）`, name)?.trim();
    if (!next || next === name) return;
    void act(() => WeimianBackend.renameStickerCategory(name, next), () => { setFilter(next); return `已改名为「${next}」。`; });
  };
  const removeCategory = (name: string) => {
    if (!window.confirm(`删除分类「${name}」？里面的表情不会被删，会回到「未分类」。`)) return;
    void act(() => WeimianBackend.deleteStickerCategory(name), () => { setFilter(FILTER_ALL); return '已删除分类，里面的表情回到了未分类。'; });
  };
  const autoSort = () => void act(() => WeimianBackend.autoCategorizeStickers(), r => (r.changed ? `自动归了 ${r.changed} 张${r.unmatched ? `，还有 ${r.unmatched} 张没归上，可以手动选。` : '。'}` : '没有能自动归类的了（已经分过类的不会动）。'));
  const moveSelected = () => {
    if (!picked.size) { say('先勾选要移动的表情。', true); return; }
    if (!moveTo) { say('先选好要移到哪个分类。', true); return; }
    void act(() => WeimianBackend.assignStickers([...picked], moveTo === FILTER_NONE ? '' : moveTo), r => { setPicked(new Set()); return `已移动 ${r.changed} 张。`; });
  };
  const toggle = (id: string) => setPicked(prev => { const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const counts = countByCategory(items);
  const shown = filterStickers(items, filter, query);
  const activeCat = filter !== FILTER_ALL && filter !== FILTER_NONE ? filter : '';
  const chip = (value: string, label: string, n: number) => <button key={value} type="button" aria-pressed={filter === value} onClick={() => setFilter(value)} className={`rounded-full px-3 py-1 text-[11px] ${filter === value ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-600'}`}>{label} {n}</button>;

  return <section className="space-y-4 rounded-2xl bg-white p-4 shadow-sm" onPaste={e => { const fs = Array.from(e.clipboardData?.files || []); if (fs.length) { e.preventDefault(); pick(fs, '粘贴'); } }}>
    <div><b className="text-sm">添加表情包</b><p className="mt-1 text-[11px] leading-5 text-stone-400">可一次选多张（最多 30 张），每张最大 2MB，支持 PNG/JPEG/GIF/WebP。说明写这张图什么时候用，{companion}会按说明挑表情。选好图片后，要点下面的「上传」按钮才会真正添加。</p></div>
    <p data-testid="sticker-step" className="rounded-xl bg-stone-50 px-3 py-2 text-[11px] font-medium text-stone-600">{busy ? '第 3 步：正在上传，请稍等……' : waiting.length ? `第 2 步：检查名字和说明，然后点下面的「上传 ${waiting.length} 张」。` : queue.some(p => p.state === 'ok') && !queue.some(p => p.state === 'fail') ? '完成：已添加。可以继续选下一批。' : '第 1 步：点下面的「选择文件」，选图片（可多选）。'}</p>
    <input key={inputKey} type="file" multiple accept="image/*" aria-label="选择图片" onClick={opened} onChange={e => pick(Array.from(e.target.files || []))} className="block w-full text-xs" />
    <div className="space-y-2 rounded-xl bg-stone-50 p-2 text-[11px] text-stone-500">
      <b className="text-stone-600">选不了图？试试备用方式</b>
      <div>① 备用选择（单张，不限类型）：<input key={`b${inputKey}`} type="file" aria-label="备用选择图片" onClick={opened} onChange={e => pick(Array.from(e.target.files || []), '备用')} className="mt-1 block w-full text-xs" /></div>
      <div className="flex gap-2"><input className={box} value={linkUrl} onChange={e => setLinkUrl(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') void addFromLink(); }} placeholder="② 粘贴图片链接（聊天里的图片链接也行）" aria-label="图片链接" /><button type="button" disabled={busy} onClick={() => void addFromLink()} className="shrink-0 rounded-xl bg-stone-900 px-3 text-xs text-white disabled:opacity-40">从链接添加</button></div>
      <p>③ 如果复制了一张图片：点一下上面的链接框，长按选「粘贴」。</p>
    </div>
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
    <select className={box} value={uploadCat} onChange={e => setUploadCat(e.target.value)} aria-label="这批归到的分类"><option value="">自动分类（按名称和说明）</option>{categories.map(c => <option key={c} value={c}>{c}</option>)}</select>
    <button type="button" disabled={busy} onClick={() => void uploadAll()} className="w-full rounded-xl bg-stone-900 py-2.5 text-xs font-semibold text-white disabled:opacity-40">{busy ? '上传中…' : waiting.length ? `上传 ${waiting.length} 张` : '上传添加'}</button>
    {msg && <p ref={msgRef} role="status" className={`sticky top-2 z-10 rounded-xl border px-3 py-2 text-xs shadow-sm ${bad ? 'border-rose-200 bg-rose-50 text-rose-600' : 'border-accent-200 bg-accent-50 text-accent-700'}`}>{msg}</p>}
    <div className="space-y-2">
      <div className="text-xs text-stone-500">{loaded ? `共 ${items.length} 个${shown.length !== items.length ? `，当前显示 ${shown.length} 个` : ''}` : '正在读取…'}</div>
      <input className={box} value={query} onChange={e => setQuery(e.target.value)} placeholder="搜索名称、说明或分类" aria-label="搜索表情" />
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="分类筛选">{chip(FILTER_ALL, '全部', counts.all)}{chip(FILTER_NONE, '未分类', counts.none)}{categories.map(c => chip(c, c, counts.byCategory[c] || 0))}</div>
      <div className="flex gap-2"><input className={box} value={newCat} maxLength={20} onChange={e => setNewCat(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') addCategory(); }} placeholder="新建分类，例：我的最爱" aria-label="新分类名" /><button type="button" disabled={busy} onClick={addCategory} className="shrink-0 rounded-xl bg-stone-900 px-3 text-xs text-white disabled:opacity-40">添加分类</button></div>
      <div className="flex flex-wrap gap-3 text-[11px]">
        <button type="button" disabled={busy} onClick={autoSort} className="text-accent-700">自动分类未分类的表情</button>
        {activeCat && <><button type="button" disabled={busy} onClick={() => renameCategory(activeCat)} className="text-accent-700">改分类名</button><button type="button" disabled={busy} onClick={() => removeCategory(activeCat)} className="text-rose-500">删除分类</button></>}
        <button type="button" onClick={() => { setSelecting(v => !v); setPicked(new Set()); }} className="text-accent-700">{selecting ? '退出批量选择' : '批量选择'}</button>
      </div>
      {selecting && <div className="space-y-1.5 rounded-xl bg-stone-50 p-2 text-[11px]">
        <div className="flex items-center gap-3"><span>已选 {picked.size} 张</span><button type="button" onClick={() => setPicked(new Set(shown.map(i => i.id)))} className="text-accent-700">全选当前显示的</button><button type="button" onClick={() => setPicked(new Set())} className="text-stone-500">清空</button></div>
        <div className="flex gap-2"><select className={box} value={moveTo} onChange={e => setMoveTo(e.target.value)} aria-label="移到分类"><option value="">移到哪个分类…</option><option value={FILTER_NONE}>未分类</option>{categories.map(c => <option key={c} value={c}>{c}</option>)}</select><button type="button" disabled={busy} onClick={moveSelected} className="shrink-0 rounded-xl bg-stone-900 px-3 text-xs text-white disabled:opacity-40">移动</button></div>
      </div>}
      {loaded && items.length > 0 && shown.length === 0 && <p className="text-[11px] text-stone-400">这里没有符合的表情。</p>}
    </div>
    <ul className="space-y-2">{shown.map(item => <li key={item.id} className="flex gap-3 rounded-xl bg-stone-50 p-2">
      {selecting && <input type="checkbox" aria-label={`选择 ${item.name}`} checked={picked.has(item.id)} onChange={() => toggle(item.id)} className="mt-1 shrink-0" />}
      <img src={item.url} alt={item.name} loading="lazy" className="h-14 w-14 shrink-0 rounded-lg object-contain" />
      {editing === item.id ? <div className="min-w-0 flex-1 space-y-1.5">
        <input className={box} value={editName} maxLength={40} onChange={e => setEditName(e.target.value)} aria-label="新名字" />
        <textarea className={box} value={editDesc} maxLength={200} rows={2} onChange={e => setEditDesc(e.target.value)} aria-label="新说明" placeholder="含义说明" />
        <select className={box} value={editCat} onChange={e => setEditCat(e.target.value)} aria-label="分类"><option value="">未分类</option>{categories.map(c => <option key={c} value={c}>{c}</option>)}</select>
        {bad && msg && <p className="text-[11px] text-rose-500">{msg}</p>}
        <div className="flex gap-2 text-xs"><button type="button" disabled={busy} onClick={() => void saveEdit(item.id)} className="rounded-lg bg-stone-900 px-3 py-1 text-white">保存</button><button type="button" onClick={() => setEditing(null)} className="rounded-lg bg-stone-200 px-3 py-1">取消</button></div>
      </div> : <div className="min-w-0 flex-1">
        <div className="truncate text-sm">{item.name}{categoryOf(item) && <span className="ml-1.5 rounded bg-accent-50 px-1.5 text-[10px] text-accent-700">{categoryOf(item)}</span>}</div>
        <div className="line-clamp-2 text-[11px] text-stone-400">{item.description || '没写说明'}</div>
        <div className="mt-1 flex gap-3 text-[11px]"><button type="button" onClick={() => { setEditing(item.id); setEditName(item.name); setEditDesc(item.description || ''); setEditCat(categoryOf(item)); }} className="text-accent-700">编辑</button><button type="button" disabled={busy} onClick={() => void remove(item)} className="text-rose-500">删除</button></div>
      </div>}
    </li>)}</ul>
  </section>;
};
