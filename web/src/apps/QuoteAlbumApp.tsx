import React, { useCallback, useEffect, useState } from 'react';
import { ArrowLeft, MagnifyingGlass, Trash } from '@phosphor-icons/react';
import { QuoteView } from '../components/QuoteCard';
import { useShell } from '../shell/ShellContext';
import { AppID } from '../shell/apps';
import { WeimianBackend, type WeimianQuote, type WeimianSticker } from '../lib/weimianBackend';

export const QUOTE_JUMP_KEY = 'weimian_quote_jump_v1';

/** 截图相册：按存的时间列出所有原话截图，可以看、删、跳回原位置。 */
const QuoteAlbumApp: React.FC = () => {
  const { closeApp, openApp, names } = useShell();
  const [items, setItems] = useState<WeimianQuote[]>([]);
  const [stickers, setStickers] = useState<WeimianSticker[]>([]);
  const [avatar, setAvatar] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const load = useCallback(async (q = '') => {
    setLoading(true); setError('');
    try { setItems((await WeimianBackend.quotes(q)).items); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    void load();
    WeimianBackend.stickers().then(r => setStickers(r.items)).catch(() => {});
    WeimianBackend.companionProfile().then(p => setAvatar(p.avatar_url || null)).catch(() => {});
  }, [load]);
  const remove = async (item: WeimianQuote) => {
    if (!window.confirm(`删掉「${item.title}」这张截图？聊天记录本身不会删。`)) return;
    try { await WeimianBackend.deleteQuote(item.id); setItems(list => list.filter(x => x.id !== item.id)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };
  const jump = (conversationId: string, messageId: string) => {
    sessionStorage.setItem(QUOTE_JUMP_KEY, JSON.stringify({ conversationId, messageId }));
    openApp(AppID.Chat);
  };
  return (
    <div className="flex h-full flex-col bg-stone-50 text-stone-800">
      <header className="flex shrink-0 items-center gap-2 border-b border-stone-200 bg-white px-3 pb-3 pt-9">
        <button onClick={closeApp} className="rounded-full p-2 hover:bg-stone-100" aria-label="返回"><ArrowLeft size={20} /></button>
        <b className="flex-1">截图相册</b>
      </header>
      <form className="flex gap-2 px-4 py-3" onSubmit={event => { event.preventDefault(); void load(query.trim()); }}>
        <input value={query} onChange={event => setQuery(event.target.value)} placeholder="搜备注或原话" className="min-w-0 flex-1 rounded-xl bg-white px-3 py-2 text-sm outline-none ring-1 ring-stone-200" />
        <button className="rounded-xl bg-stone-800 px-3 text-white" aria-label="搜索"><MagnifyingGlass size={16} /></button>
      </form>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 pb-8">
        {error && <p className="rounded-xl bg-rose-50 p-3 text-xs text-rose-700">{error}</p>}
        {loading ? <p className="text-center text-sm text-stone-400">读取中…</p> : items.length === 0 ? <p className="pt-10 text-center text-sm text-stone-400">还没有存过原话截图。{names.companion}在聊天里存了就会出现在这里。</p> : items.map(item => (
          <section key={item.id}>
            <div className="mb-1 flex items-center text-[11px] text-stone-400"><span className="flex-1">存于 {new Date(item.created_at * 1000).toLocaleString('zh-CN', { hour12: false })}</span><button onClick={() => void remove(item)} className="flex items-center gap-0.5 rounded px-1 hover:text-rose-600"><Trash size={12} />删除</button></div>
            <QuoteView quote={item} stickers={stickers} companionAvatar={avatar} onJump={jump} />
          </section>
        ))}
      </div>
    </div>
  );
};

export default QuoteAlbumApp;
