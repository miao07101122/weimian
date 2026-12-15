import React, { useEffect, useRef, useState } from 'react';
import { DownloadSimple, Quotes } from '@phosphor-icons/react';
import { chatDay, chatTime } from '../lib/chatDay';
import { useShell } from '../shell/ShellContext';
import { WeimianBackend, type WeimianQuote, type WeimianSticker } from '../lib/weimianBackend';

/** 「原话截图」卡片：每次按消息 ID 读当时的原文，纯前端画成聊天截图的样子。 */
export const QUOTE_TOKEN = /\[截图:([0-9a-f]{12})\]/g;

const Avatar: React.FC<{ src?: string | null; label: string; tone: string }> = ({ src, label, tone }) => (
  <span className={`grid h-7 w-7 shrink-0 place-items-center overflow-hidden rounded-full text-[11px] font-semibold text-white ${tone}`}>
    {src ? <img src={src} alt="" crossOrigin="anonymous" className="h-full w-full object-cover" /> : (label.slice(0, 1) || '?')}
  </span>
);

const Body: React.FC<{ content: string; type?: string; stickers: WeimianSticker[] }> = ({ content, type, stickers }) => {
  const sticker = content.trim().match(/^\[表情包:([^\]]+)\]$/);
  const found = sticker ? stickers.find(item => item.name === sticker[1]) : undefined;
  if (found) return <img src={found.url} alt={found.name} className="h-20 w-20 object-contain" />;
  const image = content.trim().match(/^\[附件:([^\]]+\.(?:png|jpe?g|webp|gif))\]\((\/api\/attachments\/[^)]+)\)$/i);
  if (image) return <img src={image[2]} alt={image[1]} className="max-h-48 max-w-full rounded-xl object-contain" />;
  const text = content.replace(/\[附件:([^\]]+)\]\([^)]*\)/g, '[附件 $1]').replace(/<\/?voice>/g, '');
  return <div className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{type === 'voice' ? '🔊 ' : ''}{text}</div>;
};

export const QuoteView: React.FC<{ quote: WeimianQuote; stickers?: WeimianSticker[]; companionAvatar?: string | null; timezone?: string; onJump?: (conversationId: string, messageId: string) => void }> = ({ quote, stickers = [], companionAvatar, timezone = 'Asia/Shanghai', onJump }) => {
  const { names, userProfile } = useShell();
  const ref = useRef<HTMLDivElement>(null);
  const [saving, setSaving] = useState(false);
  const who = { companion: quote.names?.companion || names.companion, user: userProfile.name || quote.names?.user || names.user };
  const saveImage = async (event: React.MouseEvent) => {
    event.stopPropagation();
    if (!ref.current) return;
    setSaving(true);
    try {
      const { default: html2canvas } = await import('html2canvas');
      const canvas = await html2canvas(ref.current, { backgroundColor: '#f5f5f4', scale: 2, useCORS: true, ignoreElements: element => element.hasAttribute('data-quote-noshot') });
      const link = document.createElement('a');
      link.download = `原话-${quote.title.slice(0, 20)}.png`;
      link.href = canvas.toDataURL('image/png');
      link.click();
    } finally { setSaving(false); }
  };
  const messages = quote.messages || [];
  const first = messages.find(item => !item.deleted);
  const jump = first && onJump && first.conversation_id ? () => onJump(first.conversation_id!, first.id) : undefined;
  let lastDay = '';
  return (
    <div ref={ref} role={jump ? 'button' : undefined} onClick={jump} className={`my-1 w-full max-w-[300px] overflow-hidden rounded-2xl border border-stone-200 bg-stone-100 text-stone-800 shadow-sm ${jump ? 'cursor-pointer' : ''}`} title={jump ? '点一下跳到聊天里的原位置' : undefined}>
      <div className="flex items-center gap-1.5 border-b border-stone-200 bg-white/80 px-3 py-1.5 text-[11px] font-semibold text-stone-600"><Quotes size={12} weight="fill" className="text-accent-500" /><span className="min-w-0 flex-1 truncate">{quote.title}</span></div>
      <div className="space-y-2 px-2.5 py-2">
        {messages.map(item => {
          if (item.deleted) return <div key={item.id} className="text-center text-[10px] text-stone-400">（这条原消息已删除）</div>;
          const day = chatDay(item.created_at!, timezone);
          const showDay = day !== lastDay; lastDay = day;
          const mine = item.role === 'user';
          return <React.Fragment key={item.id}>
            {showDay && <div className="text-center text-[10px] text-stone-400">{day}</div>}
            <div className={`flex items-end gap-1.5 ${mine ? 'flex-row-reverse' : ''}`}>
              <Avatar src={mine ? userProfile.avatar : companionAvatar} label={mine ? who.user : who.companion} tone={mine ? 'bg-rose-300' : 'bg-accent-400'} />
              <div className={`flex min-w-0 max-w-[78%] flex-col ${mine ? 'items-end' : 'items-start'}`}>
                <div className={`rounded-2xl px-3 py-1.5 text-[13px] leading-5 ${mine ? 'rounded-br-sm bg-stone-800 text-white' : 'rounded-bl-sm bg-white'}`}><Body content={item.content || ''} type={item.content_type} stickers={stickers} /></div>
                <time className="mt-0.5 text-[9px] text-stone-400">{chatTime(item.created_at!, timezone)}</time>
              </div>
            </div>
          </React.Fragment>;
        })}
      </div>
      <div className="flex items-center justify-between border-t border-stone-200 bg-white/60 px-3 py-1 text-[10px] text-stone-400">
        <span>原话存档 · {quote.date || '日期未知'}</span>
        <button type="button" data-quote-noshot onClick={event => void saveImage(event)} disabled={saving} className="flex items-center gap-0.5 rounded px-1 hover:text-accent-600 disabled:opacity-40"><DownloadSimple size={11} />{saving ? '生成中' : '存图'}</button>
      </div>
    </div>
  );
};

const cache = new Map<string, Promise<WeimianQuote>>();

/** 聊天里的 [截图:id]：按 ID 现取。 */
export const QuoteCard: React.FC<{ id: string; stickers?: WeimianSticker[]; companionAvatar?: string | null; timezone?: string; onJump?: (conversationId: string, messageId: string) => void }> = ({ id, ...rest }) => {
  const [quote, setQuote] = useState<WeimianQuote | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    let active = true;
    if (!cache.has(id)) cache.set(id, WeimianBackend.quote(id));
    cache.get(id)!.then(value => { if (active) setQuote(value); }, () => { cache.delete(id); if (active) setMissing(true); });
    return () => { active = false; };
  }, [id]);
  if (missing) return <div className="my-1 rounded-xl bg-stone-100 px-3 py-2 text-[11px] text-stone-400">（这张原话截图找不到了，可能已经删了）</div>;
  if (!quote) return <div className="my-1 h-16 w-48 animate-pulse rounded-2xl bg-stone-100" />;
  return <QuoteView quote={quote} {...rest} />;
};
