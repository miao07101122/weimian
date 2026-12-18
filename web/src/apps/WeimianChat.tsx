import { chatDay, chatTime } from '../lib/chatDay';
import { isGuestMode } from '../guest/store';
import { hasModelLink } from '../guest/modelLink';
import { isTurnEnd } from '../lib/chatTurns';
import { useChatTimezone } from '../lib/useChatTimezone';
import {useCodeTaskReports} from '../components/useCodeTaskReports';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowClockwise, Lightbulb, ArrowLeft, Chats, Check, Copy, Heart, PaperPlaneTilt, Paperclip, PencilSimple, Plus, Quotes, SignIn, Smiley, SpeakerHigh, SpinnerGap, Stop, Trash, Wrench, X } from '@phosphor-icons/react';
import { ReplyIcon } from '../components/ReplyIcon';
import { ActivityRecord } from '../components/WeimianActivityRecord';
import { QuoteCard, QUOTE_TOKEN } from '../components/QuoteCard';
import { useShell } from '../shell/ShellContext';
import { backgroundStyle } from '../shell/localStore';
import {
  WeimianBackend,
  type WeimianAuth,
  type WeimianConversation,
  type WeimianCompanionProfile,
  type WeimianMessage,
  type WeimianMessageSearchResult,
  type WeimianStreamEvent,
  type WeimianSticker,
  type WeimianAttachment,
  type WeimianReplyJob,
} from '../lib/weimianBackend';
import { FILTER_ALL, FILTER_NONE, filterStickers, mergeCategories, stickerLinkProblem } from '../lib/stickerCategories';

type ToolState = { name: string; status: string };

const REPLY_POLL_MS = 1200;
/** 轮询里一次请求最多等这么久：手机换网时连接可能悬着不回，不能让轮询卡死在这一次上。 */
const POLL_REQUEST_TIMEOUT_MS = 20_000;
const withTimeout = <T,>(promise: Promise<T>, ms: number): Promise<T> => new Promise<T>((resolve, reject) => {
  const timer = window.setTimeout(() => reject(new Error('连接服务器超时')), ms);
  promise.then(value => { window.clearTimeout(timer); resolve(value); }, reason => { window.clearTimeout(timer); reject(reason); });
});

const CHAT_EMOJIS = ['😀','😄','😂','🥹','😊','🙂','😉','🥰','😍','😘','😋','😜','🤔','😴','😮‍💨','😢','😭','😤','😡','😱','🤗','🤭','🫡','🙃','❤️','🧡','💛','💚','💙','💜','🖤','🤍','✨','⭐','🌙','☀️','🌈','🔥','🎉','🎁','🍀','☕','🍵','🍰','🐱','🐶','🐰','🦊','🐻','🌸','🌷','🫶','👍','👎','👏','🙏','💪','🤝','👀','💡'];

const toolLabel = (name: string): string => ({
  run_sandboxed_code: '运行隔离代码',
  list_workspace_files: '查看工作区文件',
  read_workspace_file: '读取工作区文件',
  write_workspace_file: '写入工作区文件',
  search_memory: '翻记忆',
  read_memory: '读记忆',
  write_memory: '写记忆',
  edit_memory: '改记忆',
  memory_stats: '记忆概况',
  review_memory_drafts: '处理记忆稿',
  memory_threads: '线索',
  keep_in_mind: '随身记着',
  add_plan: '加计划',
}[name] || name);

/** 工具运行状态的显示：服务端用 succeeded，游客本地工具用 complete / denied。 */
const TOOL_STATUS: Record<string, { text: string; cls: string }> = {
  succeeded: { text: '完成', cls: 'text-emerald-600' },
  complete: { text: '完成', cls: 'text-emerald-600' },
  failed: { text: '失败', cls: 'text-rose-600' },
  denied: { text: '已禁止', cls: 'text-stone-500' },
};

const formatToolValue = (value: unknown): string => {
  if (typeof value === 'string') return value;
  try { return JSON.stringify(value, null, 2); } catch { return String(value ?? ''); }
};

type QuoteProps = { companionAvatar?: string | null; timezone?: string; onJump?: (conversationId: string, messageId: string) => void };

const ChatMessageContent: React.FC<{ content: string; streaming?: boolean; stickers?: WeimianSticker[]; quote?: QuoteProps }> = ({ content, streaming, stickers = [], quote }) => {
  const { names } = useShell();
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);
  if (!streaming && new RegExp(QUOTE_TOKEN.source).test(content)) {
    // [截图:id]：原话截图卡片，其余文字照常显示。
    const pieces = content.split(new RegExp(QUOTE_TOKEN.source, 'g'));
    return <div>{pieces.map((piece, index) => index % 2 ? <QuoteCard key={`q-${index}`} id={piece} stickers={stickers} {...quote} /> : piece.trim() ? <ChatMessageContent key={`t-${index}`} content={piece.trim()} stickers={stickers} /> : null)}</div>;
  }
  
  const stickerMatch = content.trim().match(/^\[表情包:([^\]]+)\]$/);
  const sticker = stickerMatch ? stickers.find(item => item.name === stickerMatch[1]) : undefined;
  if (sticker) return <figure className="h-24 w-24 overflow-hidden rounded-xl"><img src={sticker.url} alt={sticker.name} onError={event => { event.currentTarget.hidden = true; }} className="block h-24 w-24 object-contain" style={{ width: 96, height: 96, maxWidth: 96, maxHeight: 96 }}/></figure>;
  const attachmentMatch = content.trim().match(/^\[附件:([^\]]+)\]\((\/api\/attachments\/[^)]+)\)$/);
  if (attachmentMatch) {
    const [, name, url] = attachmentMatch;
    const isImage = /\.(png|jpe?g|webp|gif)$/i.test(name);
    return isImage ? <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={name} className="max-h-72 max-w-full rounded-2xl object-contain"/></a> : <a href={url} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-xl bg-stone-100 px-3 py-2 text-xs"><Paperclip size={16}/><span className="min-w-0 flex-1 truncate">{name}</span><span className="text-accent-600">打开</span></a>;
  }
  const parts = content.split(/```([\w.+-]*)\n?([\s\S]*?)```/g);
  if (parts.length === 1) {
    const attachmentPattern = /\[附件:([^\]]+)\]\((\/api\/attachments\/[^)]+)\)/g;
    const rendered: React.ReactNode[] = [];
    let cursor = 0; let match: RegExpExecArray | null;
    while ((match = attachmentPattern.exec(content))) {
      if (match.index > cursor) rendered.push(<div key={`t-${cursor}`} className="whitespace-pre-wrap break-words">{content.slice(cursor, match.index).trim()}</div>);
      const name = match[1], url = match[2], isImage = /\.(png|jpe?g|webp|gif)$/i.test(name);
      rendered.push(isImage ? <a key={url} href={url} target="_blank" rel="noreferrer" className="my-2 block"><img src={url} alt={name} className="max-h-72 max-w-full rounded-2xl object-contain"/></a> : <a key={url} href={url} target="_blank" rel="noreferrer" className="my-2 flex items-center gap-2 rounded-xl bg-stone-100 px-3 py-2 text-xs"><Paperclip size={16}/><span className="min-w-0 flex-1 truncate">{name}</span><span className="text-accent-600">打开</span></a>);
      cursor = match.index + match[0].length;
    }
    if (cursor < content.length) rendered.push(<div key={`t-${cursor}`} className="whitespace-pre-wrap break-words">{content.slice(cursor).trim()}</div>);
    const links=content.match(/https?:\/\/(?:www\.)?(?:xiaohongshu\.com|xhslink\.(?:com|cn)|rednote\.com)\/[^\s<>]+/gi)||[];
    return <div>{rendered.length ? rendered : <div className="whitespace-pre-wrap break-words">{content || (streaming ? '…' : '')}</div>}{links.slice(0,3).map(url=><a key={url} href={url} target="_blank" rel="noreferrer" className="mt-2 block rounded-xl border border-rose-100 bg-gradient-to-br from-rose-50 to-white p-3 text-left"><span className="text-[10px] font-semibold tracking-wider text-rose-500">小红书分享</span><span className="mt-1 block truncate text-xs text-stone-600">{url}</span><span className="mt-2 block text-[11px] text-rose-600">打开原帖 · {names.companion}也会读取链接内容</span></a>)}</div>;
  }
  const blocks: React.ReactNode[] = [];
  for (let index = 0; index < parts.length; index += 3) {
    const prose = parts[index];
    const language = parts[index + 1] || '';
    const code = parts[index + 2];
    if (prose) blocks.push(<div key={`text-${index}`} className="whitespace-pre-wrap break-words">{prose}</div>);
    if (code !== undefined) {
      const blockIndex = index / 3;
      blocks.push(<section key={`code-${index}`} className="my-2 overflow-hidden rounded-xl bg-slate-950 text-slate-100 ring-1 ring-black/10">
        <header className="flex items-center justify-between border-b border-white/10 px-3 py-1.5 text-[10px] text-slate-400"><span>{language || 'code'}</span><button type="button" onClick={() => { void navigator.clipboard.writeText(code).then(() => { setCopiedIndex(blockIndex); window.setTimeout(() => setCopiedIndex(value => value === blockIndex ? null : value), 1500); }); }} className="flex items-center gap-1 rounded-md px-2 py-1 hover:bg-white/10">{copiedIndex === blockIndex ? <Check size={12} /> : <Copy size={12} />}{copiedIndex === blockIndex ? '已复制' : '复制'}</button></header>
        <pre className="max-h-80 overflow-auto p-3 text-[12px] leading-5"><code>{code.replace(/\n$/, '')}</code></pre>
      </section>);
    }
  }
  return <div>{blocks}{streaming && !content && '…'}</div>;
};

const WeimianChat: React.FC = () => {
  const { closeApp, addToast, names, backgrounds } = useShell();
  const [serverCompanion, setServerCompanion] = useState<WeimianCompanionProfile | null>(null);
  const companionName = serverCompanion?.name || '未眠';
  const companionAvatar = serverCompanion?.avatar_url || null;
  const [auth, setAuth] = useState<WeimianAuth | null>(null);
  const chatTimezone = useChatTimezone(auth);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [conversations, setConversations] = useState<WeimianConversation[]>([]);
  const [conversationId, setConversationId] = useState('');
  const [messages, setMessages] = useState<WeimianMessage[]>([]);
  const [hasOlderMessages, setHasOlderMessages] = useState(false);
  const [olderCursor, setOlderCursor] = useState<string | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [input, setInput] = useState('');
  const [replyingTo, setReplyingTo] = useState<WeimianMessage | null>(null);
  const [showSendPromptConfirm, setShowSendPromptConfirm] = useState(false);
  const [sending, setSending] = useState(false);
  const queueingRef = useRef(false); // 网卡时连点：上一条还没存好就不再发（11-17 表情包连发 8 条）
  const [replyJobId, setReplyJobId] = useState('');
  // 正在停止后台回复：按钮变灰、不再重复发取消请求（以前用户连点会并发 5~6 个取消，在后端抢同一把写锁）。
  const [cancelling, setCancelling] = useState(false);
  const [queuedCount, setQueuedCount] = useState(0);
  const [selectingMessages, setSelectingMessages] = useState(false);
  const [selectedMessageIds, setSelectedMessageIds] = useState<Set<string>>(new Set());
  const [loggingIn, setLoggingIn] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [archivingId, setArchivingId] = useState('');
  const [archived, setArchived] = useState<WeimianConversation[]>([]);
  const [search, setSearch] = useState('');
  const [searchRole, setSearchRole] = useState('');
  const [searchResults, setSearchResults] = useState<WeimianMessageSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [tools, setTools] = useState<ToolState[]>([]);
  const [showEmoji, setShowEmoji] = useState(false);
  const [stickers, setStickers] = useState<WeimianSticker[]>([]);
  const [storedStickerCategories, setStoredStickerCategories] = useState<string[]>([]);
  const [stickerFilter, setStickerFilter] = useState(FILTER_ALL);
  const [stickerQuery, setStickerQuery] = useState('');
  const [showStickerManager, setShowStickerManager] = useState(false);
  const [stickerMsg, setStickerMsg] = useState('');
  const [stickerName, setStickerName] = useState('');
  const [stickerUrl, setStickerUrl] = useState('');
  const [attachments, setAttachments] = useState<WeimianAttachment[]>([]);
  const [messageActionId, setMessageActionId] = useState('');
  const [voiceLoadingId, setVoiceLoadingId] = useState('');
  const [voicePlayingId, setVoicePlayingId] = useState('');
  const [voiceTextIds, setVoiceTextIds] = useState<Set<string>>(new Set());
  // 心声：伴侣这一轮自己写了「没说出口的」，那一轮第一条回复下面有爱心，点开看（和回复同一次生成）
  const [innerVoiceId, setInnerVoiceId] = useState('');
  const voiceAudioRef = useRef<HTMLAudioElement | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState('');
  const [focusedMessageId, setFocusedMessageId] = useState('');
  const scrollRef = useRef<HTMLDivElement>(null);
  const loadSequenceRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const cancellingRef = useRef(false);
  // 末尾连续几条是用户消息，就是几条在等回复。载入、取消、后台回复结束后都要重算，
  // 以前只在载入时算一次，取消/失败后回复键一直灰着或报「没有待回复用户消息」，只能退出重进。
  const countWaitingReplies = (list: WeimianMessage[]) => {
    let waiting = 0;
    for (let index = list.length - 1; index >= 0 && list[index].role === 'user'; index -= 1) waiting += 1;
    return waiting;
  };
  const lastSentRef = useRef('');

  const scrollBottom = useCallback(() => {
    requestAnimationFrame(() => scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }));
  }, []);

  const loadConversation = useCallback(async (id: string, focusId?: string) => {
    const sequence = ++loadSequenceRef.current;
    setLoadingConversation(true);
    try {
      // 先问有没有正在跑的后台回复，再读聊天记录。两个同时问的话，回复可能恰好在两次读之间写完：
      // 记录是旧的（还在"生成中"），任务又已经不在了，页面就没人再去刷新，只能退出重进。
      const activeJob = await WeimianBackend.activeReplyJob(id);
      const detail = await WeimianBackend.conversation(id, undefined, focusId);
      if (sequence !== loadSequenceRef.current) return;
      setConversationId(id);
      const visibleMessages = detail.messages.filter(item => item.role === 'user' || item.role === 'assistant');
      setMessages(visibleMessages);
      setFocusedMessageId(focusId && visibleMessages.some(item => item.id === focusId) ? focusId : '');
      setHasOlderMessages(Boolean(detail.has_more));
      setOlderCursor(detail.next_before || null);
      setSelectingMessages(false);
      setSelectedMessageIds(new Set());
      setQueuedCount(countWaitingReplies(visibleMessages));
      setReplyJobId(activeJob?.id || '');
      setSending(Boolean(activeJob));
      localStorage.setItem('weimian_last_conversation_id_v1', id);
      scrollBottom();
    } finally {
      if (sequence === loadSequenceRef.current) setLoadingConversation(false);
    }
  }, [scrollBottom]);

  const loadOlderMessages = async () => {
    if (!conversationId || !olderCursor || loadingOlder) return;
    const viewport = scrollRef.current;
    const previousHeight = viewport?.scrollHeight || 0;
    setLoadingOlder(true);
    try {
      const detail = await WeimianBackend.conversation(conversationId, olderCursor);
      const older = detail.messages.filter(item => item.role === 'user' || item.role === 'assistant');
      setMessages(current => [...older, ...current]);
      setHasOlderMessages(Boolean(detail.has_more));
      setOlderCursor(detail.next_before || null);
      requestAnimationFrame(() => { if (viewport) viewport.scrollTop += viewport.scrollHeight - previousHeight; });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setLoadingOlder(false);
    }
  };

  const loadHome = useCallback(async () => {
    const [result, profile, stickerResult] = await Promise.all([
      WeimianBackend.listConversations(),
      WeimianBackend.companionProfile(),
      WeimianBackend.stickers(),
    ]);
    setServerCompanion(profile);
    setStickers(stickerResult.items); setStoredStickerCategories(stickerResult.categories || []);
    setConversations(result.items);
    const rememberedId = localStorage.getItem('weimian_last_conversation_id_v1');
    // 截图相册里点了卡片：打开那段对话并定位到原话。
    let quoteJump: { conversationId?: string; messageId?: string } = {};
    try { quoteJump = JSON.parse(sessionStorage.getItem('weimian_quote_jump_v1') || '{}'); } catch { quoteJump = {}; }
    sessionStorage.removeItem('weimian_quote_jump_v1');
    if (quoteJump.conversationId && quoteJump.messageId) { await loadConversation(quoteJump.conversationId, quoteJump.messageId); return; }
    const first = result.items.find(item => item.id === rememberedId) || result.items[0];
    if (first) await loadConversation(first.id);
    else {
      const created = await WeimianBackend.createConversation();
      setConversations([created]);
      await loadConversation(created.id);
    }
  }, [loadConversation]);

  useEffect(() => {
    void (async () => {
      const current = await WeimianBackend.auth();
      setAuth(current);
      setCheckingAuth(false);
      if (current) {
        try { await loadHome(); } catch (reason) { setError(String(reason)); }
      }
    })();
  }, [loadHome]);

  const keepReportScroll = useRef(false);
  const beforeCodeReport = useCallback(() => {
    const view=scrollRef.current;
    keepReportScroll.current=Boolean(view && view.scrollHeight-view.scrollTop-view.clientHeight>80);
  },[]);
  useCodeTaskReports(conversationId,Boolean(auth)&&!sending&&!replyJobId&&!loadingConversation&&!focusedMessageId&&!showHistory,messages,setMessages,beforeCodeReport);
  useEffect(() => {
    if(keepReportScroll.current){keepReportScroll.current=false;return;}
    scrollBottom();
  }, [messages, tools, scrollBottom]);
  useEffect(() => {
    if (!focusedMessageId) return;
    const timer = window.setTimeout(() => {
      const selector = `[data-message-id="${CSS.escape(focusedMessageId)}"]`;
      const element = scrollRef.current?.querySelector(selector);
      element?.scrollIntoView({ block: 'center', behavior: 'smooth' });
      window.setTimeout(() => setFocusedMessageId(current => current === focusedMessageId ? '' : current), 2200);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [focusedMessageId, messages]);

  // 后台回复的轮询：一轮问完再排下一轮，每轮先问任务状态、再读聊天记录。
  // 以前每 1.2 秒把这两个请求同时发出去，也不等上一轮回来。服务器一忙，请求堆起来乱序回来，
  // "任务已完成"可能配上一份回复存好之前读的旧记录，轮询就此停下，页面停在旧样子，只能退出重进。
  // 现在看到"已完成"之后才读的那份记录，一定已经有回复。
  useEffect(() => {
    if (!replyJobId || !conversationId) return;
    let alive = true, timer = 0, failures = 0, shownError = '';
    const tick = async () => {
      try {
        const job = await withTimeout(WeimianBackend.replyJob(conversationId, replyJobId), POLL_REQUEST_TIMEOUT_MS);
        if (!alive) return;
        const detail = await withTimeout(WeimianBackend.conversation(conversationId), POLL_REQUEST_TIMEOUT_MS);
        if (!alive) return;
        failures = 0;
        if (shownError) { const stale = shownError; shownError = ''; setError(current => current === stale ? '' : current); }
        const visible = detail.messages.filter(item => item.role === 'user' || item.role === 'assistant');
        setMessages(visible);
        if (job.status === 'succeeded' || job.status === 'failed' || job.status === 'cancelled') {
          setReplyJobId('');
          setSending(false);
          // 失败/取消后用户消息还在等回复，按最新记录重算，回复键才能再点。
          setQueuedCount(countWaitingReplies(visible));
          if (job.status !== 'succeeded') setError(job.error || '后台回复失败。');
          WeimianBackend.listConversations().then(list => setConversations(list.items)).catch(() => {});
          return;
        }
      } catch (reason) {
        if (!alive) return;
        // 偶尔一次失败（服务器忙、网络抖）下一轮会补上，不打扰；连着失败才显示出来。
        failures += 1;
        if (failures >= 3) { shownError = reason instanceof Error ? reason.message : String(reason); setError(shownError); }
      }
      if (alive) timer = window.setTimeout(() => void tick(), REPLY_POLL_MS);
    };
    void tick();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [conversationId, replyJobId]);

  const login = async (event: React.FormEvent) => {
    event.preventDefault();
    if (loggingIn) return;
    setError('');
    setLoggingIn(true);
    try {
      const current = await WeimianBackend.login(username.trim(), password);
      setAuth(current);
      if (current) await loadHome();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setLoggingIn(false);
    }
  };

  const newConversation = async () => {
    if (sending || loadingConversation) return;
    setError('');
    setLoadingConversation(true);
    try {
      const created = await WeimianBackend.createConversation();
      setConversations(previous => [created, ...previous]);
      setConversationId(created.id);
      localStorage.setItem('weimian_last_conversation_id_v1', created.id);
      setMessages([]);
      setHasOlderMessages(false);
      setOlderCursor(null);
      setTools([]);
      setShowHistory(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setLoadingConversation(false);
    }
  };

  const switchConversation = async (id: string) => {
    if (sending || loadingConversation || id === conversationId) { setShowHistory(false); return; }
    setError('');
    setTools([]);
    try { await loadConversation(id); setShowHistory(false); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };

  const archiveConversation = async (item: WeimianConversation) => {
    if (sending || loadingConversation || archivingId) return;
    if (!window.confirm(`移除“${item.title || '新的对话'}”？\n\n它会从历史列表隐藏，服务器记忆不会因此清空。`)) return;
    setArchivingId(item.id);
    setError('');
    try {
      await WeimianBackend.archiveConversation(item.id);
      const remaining = conversations.filter(conversation => conversation.id !== item.id);
      setConversations(remaining);
      if (item.id === conversationId) {
        const next = remaining[0];
        if (next) await loadConversation(next.id);
        else {
          const created = await WeimianBackend.createConversation();
          setConversations([created]);
          setConversationId(created.id);
          setMessages([]);
          setTools([]);
          localStorage.setItem('weimian_last_conversation_id_v1', created.id);
        }
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setArchivingId('');
    }
  };

  const runSearch = async (event: React.FormEvent) => {
    event.preventDefault(); const query = search.trim(); if (!query || searching) return;
    setSearching(true); setError('');
    try { setSearchResults((await WeimianBackend.searchMessages(query, searchRole)).items); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setSearching(false); }
  };

  const jumpToQuote = (targetConversation: string, messageId: string) => {
    void loadConversation(targetConversation, messageId).catch(reason => setError(reason instanceof Error ? reason.message : String(reason)));
  };

  const openSearchResult = async (result: WeimianMessageSearchResult) => {
    try { await loadConversation(result.conversation_id, result.id); setShowHistory(false); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };

  const applyStreamEvent = (event: WeimianStreamEvent) => {
    const type = event.type;
    if (type === 'start') {
      const id = String(event.assistant_message_id || crypto.randomUUID());
      setMessages(previous => [...previous, {
        id, role: 'assistant', content: '', status: 'streaming', created_at: Date.now() / 1000, updated_at: Date.now() / 1000,
      }]);
    } else if (type === 'delta') {
      const content = String(event.content || '');
      setMessages(previous => previous.map((item, index) => index === previous.length - 1 && item.role === 'assistant'
        ? { ...item, content: item.content + content }
        : item));
    } else if (type === 'tool') {
      setTools(previous => [...previous, { name: String(event.name || '工具'), status: String(event.status || '') }]);
    } else if (type === 'done') {
      setMessages(previous => previous.map((item, index) => index === previous.length - 1 && item.role === 'assistant'
        ? { ...item, status: 'complete', content_type: String(event.content_type || 'text') }
        : item));
    } else if (type === 'error') {
      setError(String(event.message || '回复失败'));
    }
  };

  const sendContent = async (content: string) => {
    if (!content || sending || !conversationId) return;
    lastSentRef.current = content;
    setInput('');
    setError('');
    setTools([]);
    setSending(true);
    setMessages(previous => [...previous, {
      id: crypto.randomUUID(), role: 'user', content, status: 'complete', created_at: Date.now() / 1000, updated_at: Date.now() / 1000,
    }]);
    const controller = new AbortController(); abortRef.current = controller;
    try {
      await WeimianBackend.sendMessage(conversationId, content, applyStreamEvent, null, controller.signal);
      const [latest, list] = await Promise.all([
        WeimianBackend.conversation(conversationId),
        WeimianBackend.listConversations(),
      ]);
      setMessages(latest.messages.filter(item => item.role === 'user' || item.role === 'assistant'));
      setConversations(list.items);
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === 'AbortError') setError('已停止接收这次回复。服务器中已经生成的内容仍会保留。');
      else setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      abortRef.current = null;
      setSending(false);
    }
  };

  const send = async (event: React.FormEvent) => { event.preventDefault(); await queueCurrent(); };
  const queueCurrent = async () => {
    const content = input.trim(); if (!content || sending || !conversationId || queueingRef.current) return;
    queueingRef.current = true;
    setError('');
    try { const saved = await WeimianBackend.queueMessage(conversationId, content, replyingTo?.id); setMessages(value => [...value, saved]); setInput(''); setReplyingTo(null); setQueuedCount(value => value + 1); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { queueingRef.current = false; }
  };
  const sendSticker = async (name: string) => {
    if (sending || !conversationId || queueingRef.current) return;
    queueingRef.current = true;
    const content = `[表情包:${name}]`;
    setError('');
    try {
      const saved = await WeimianBackend.queueMessage(conversationId, content);
      setMessages(value => [...value, saved]);
      setQueuedCount(value => value + 1);
      setShowEmoji(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { queueingRef.current = false; }
  };
  const openSendPrompt = () => {
    if (!conversationId || sending || loadingConversation) return;
    setShowSendPromptConfirm(true);
    setError('');
  };
  const confirmSendPrompt = async () => {
    if (!conversationId || sending) return;
    try {
      const saved = await WeimianBackend.sendPrompt(conversationId);
      setMessages(value => [...value, saved]);
      setQueuedCount(value => value + 1);
      setShowSendPromptConfirm(false);
      setError('');
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  };
  const replyToQueued = async () => {
    if (!queuedCount || sending || !conversationId) return;
    setSending(true); setError(''); setTools([]);
    try {
      const job: WeimianReplyJob = await WeimianBackend.startReplyJob(conversationId);
      setReplyJobId(job.id);
    } catch (reason) {
      setSending(false);
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  };
  const stopGenerating = () => abortRef.current?.abort();
  // 后台回复或卡住的"生成中"占位：让服务器停掉并清掉占位，再重新读一次。
  // 只发一次取消；不管取消成功还是报错（500/503），都按服务器现在的真实状态复位，不用退出重进。
  const stopReplies = async () => {
    if (!conversationId || cancellingRef.current) return;
    cancellingRef.current = true; setCancelling(true);
    abortRef.current?.abort();
    let cancelError = '';
    try { await WeimianBackend.cancelReplyJobs(conversationId); }
    catch (reason) { cancelError = reason instanceof Error ? reason.message : String(reason); }
    try {
      const activeJob = await WeimianBackend.activeReplyJob(conversationId);
      const latest = await WeimianBackend.conversation(conversationId);
      const visible = latest.messages.filter(item => item.role === 'user' || item.role === 'assistant');
      setMessages(visible);
      setQueuedCount(countWaitingReplies(visible));
      setReplyJobId(activeJob?.id || '');
      setSending(Boolean(activeJob));
      setError(cancelError && activeJob ? `停止没成功（${cancelError}），回复还在进行，可以稍后再点停止。` : '');
    } catch (reason) {
      // 连状态都读不到：保持原样，轮询会在任务结束时复位。
      setError(cancelError || (reason instanceof Error ? reason.message : String(reason)));
    } finally {
      cancellingRef.current = false; setCancelling(false);
    }
  };
  const retryLast = async () => { const content=lastSentRef.current || [...messages].reverse().find(item=>item.role==='user')?.content || ''; if(content) await sendContent(content); };
  const deleteMessage = async (message: WeimianMessage) => {
    if (!conversationId || sending || messageActionId || !window.confirm('删除这条消息？删除后不会再进入聊天上下文。')) return;
    setMessageActionId(message.id); setError('');
    try { await WeimianBackend.deleteMessage(conversationId, message.id); setMessages(value => value.filter(item => item.id !== message.id)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setMessageActionId(''); }
  };
  const copyMessage = async (message: WeimianMessage) => {
    try { await navigator.clipboard.writeText(message.content); }
    catch { setError('复制失败，请长按消息文字复制。'); }
  };
  const editMessage = async (message: WeimianMessage) => {
    if (!conversationId || sending || messageActionId) return;
    const content = window.prompt('修改消息', message.content);
    if (content === null || !content.trim() || content.trim() === message.content) return;
    setMessageActionId(message.id); setError('');
    try { const saved = await WeimianBackend.editMessage(conversationId, message.id, content.trim()); setMessages(value => value.map(item => item.id === message.id ? {...item, content:saved.content, updated_at:saved.updated_at} : item)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setMessageActionId(''); }
  };
  const toggleSelectedMessage = (id: string) => setSelectedMessageIds(current => { const next=new Set(current); if(next.has(id))next.delete(id);else next.add(id); return next; });
  const deleteSelectedMessages = async () => {
    const streamingIds=new Set(messages.filter(item=>item.status==='streaming'&&selectedMessageIds.has(item.id)).map(item=>item.id));
    const ids=[...selectedMessageIds].filter(id=>!streamingIds.has(id));
    if (!conversationId || !selectedMessageIds.size || messageActionId) return;
    if (streamingIds.size) {
      if (!window.confirm('选中的消息里有正在生成的回复，先停止生成再删除？')) return;
      await stopReplies();
    } else if (sending) return;
    if (ids.length && !window.confirm(`删除选中的 ${ids.length} 条消息？删除后不会再进入聊天上下文。`)) return;
    setMessageActionId('batch'); setError('');
    try { if (ids.length) await WeimianBackend.deleteMessages(conversationId, ids); setMessages(value=>value.filter(item=>!selectedMessageIds.has(item.id))); setSelectedMessageIds(new Set()); setSelectingMessages(false); }
    catch(reason){setError(reason instanceof Error?reason.message:String(reason));}
    finally{setMessageActionId('');}
  };
  const rerollMessage = async (message: WeimianMessage) => {
    if (!conversationId || sending || messageActionId) return;
    setMessageActionId(message.id); setSending(true); setError(''); setTools([]);
    // A single model turn may be persisted as several sentence/sticker bubbles.
    // Remove the whole assistant group immediately, not only the tapped tail bubble.
    setMessages(value => {
      let lastUserIndex = -1;
      for (let index = value.length - 1; index >= 0; index -= 1) {
        if (value[index].role === 'user') { lastUserIndex = index; break; }
      }
      return lastUserIndex >= 0 ? value.slice(0, lastUserIndex + 1) : value.filter(item => item.id !== message.id);
    });
    const controller = new AbortController(); abortRef.current = controller;
    try { await WeimianBackend.rerollMessage(conversationId, message.id, applyStreamEvent, controller.signal); const latest = await WeimianBackend.conversation(conversationId); setMessages(latest.messages.filter(item => item.role === 'user' || item.role === 'assistant')); }
    catch (reason) {
      if (!(reason instanceof DOMException && reason.name === 'AbortError')) setError(reason instanceof Error ? reason.message : String(reason));
      try { const latest = await WeimianBackend.conversation(conversationId); setMessages(latest.messages.filter(item => item.role === 'user' || item.role === 'assistant')); }
      catch { setMessages(value => value.some(item => item.id === message.id) ? value : [...value, message]); }
    }
    finally { abortRef.current = null; setSending(false); setMessageActionId(''); }
  };
  const playVoice = async (message: WeimianMessage) => {
    if (voiceLoadingId) return;
    if (voicePlayingId === message.id && voiceAudioRef.current) { voiceAudioRef.current.pause(); setVoicePlayingId(''); return; }
    setVoiceLoadingId(message.id);
    try {
      voiceAudioRef.current?.pause();
      const voice = await WeimianBackend.messageVoice(conversationId, message.id);
      const audio = new Audio(voice.audio_url); voiceAudioRef.current = audio; setVoicePlayingId(message.id);
      audio.onended = () => setVoicePlayingId(''); audio.onerror = () => { setVoicePlayingId(''); addToast('语音文件无法播放，请重试。', 'error'); };
      await audio.play();
    } catch (reason) { addToast(reason instanceof Error ? reason.message : '语音生成失败', 'error'); }
    finally { setVoiceLoadingId(''); }
  };

  const title = useMemo(() => conversations.find(item => item.id === conversationId)?.title || companionName, [companionName, conversationId, conversations]);

  if (checkingAuth) return <div className="h-full grid place-items-center bg-page text-sm text-stone-500">正在连接未眠…</div>;

  if (!auth) return (
    <div className="h-full bg-[radial-gradient(circle_at_top,#3b3048_0,#15131a_48%,#0b0a0e_100%)] text-white flex flex-col">
      <header className="px-4 pt-10"><button onClick={closeApp} className="p-2 rounded-full bg-white/10"><ArrowLeft size={20} /></button></header>
      <form onSubmit={login} className="m-auto w-[min(86%,360px)] rounded-[30px] border border-white/10 bg-white/10 p-7 backdrop-blur-2xl shadow-2xl">
        <div className="h-16 w-16 rounded-3xl bg-gradient-to-br from-accent-300/80 via-rose-200/50 to-amber-200/70 blur-[1px] shadow-[0_0_40px_rgba(181,161,139,.4)]" />
        <h1 className="mt-6 text-3xl font-semibold tracking-[.18em]">未眠</h1>
        <p className="mt-2 text-sm text-white/55">登录现有未眠服务器，聊天和记忆不会只留在浏览器。</p>
        <input value={username} onChange={e => setUsername(e.target.value)} placeholder="用户名" className="mt-7 w-full rounded-2xl bg-black/20 px-4 py-3 outline-none ring-1 ring-white/10 focus:ring-accent-300/60" />
        <input value={password} onChange={e => setPassword(e.target.value)} type="password" placeholder="密码" className="mt-3 w-full rounded-2xl bg-black/20 px-4 py-3 outline-none ring-1 ring-white/10 focus:ring-accent-300/60" />
        {error && <p className="mt-3 text-xs text-rose-300">{error}</p>}
        <button disabled={loggingIn || !username.trim() || !password} className="mt-5 w-full rounded-2xl bg-white py-3 font-semibold text-stone-900 flex items-center justify-center gap-2 disabled:opacity-40"><SignIn size={18} />{loggingIn ? '正在登录…' : '登录'}</button>
      </form>
    </div>
  );

  return (
    <div className="relative h-full flex flex-col overflow-x-hidden bg-page text-stone-800" style={backgroundStyle(backgrounds.chat)}>
      <header className="shrink-0 border-b border-stone-200/80 bg-white/85 px-3 pb-3 pt-9 backdrop-blur-xl flex items-center gap-3">
        <button onClick={closeApp} className="p-2 rounded-full hover:bg-stone-100"><ArrowLeft size={21} /></button>
        <div className="h-10 w-10 overflow-hidden rounded-2xl bg-gradient-to-br from-accent-400 via-rose-200 to-amber-200 shadow-sm">
          {companionAvatar && <img src={companionAvatar} className="h-full w-full object-cover" />}
        </div>
        <div className="min-w-0 flex-1"><div className="truncate font-semibold">{title}</div><div className="text-[10px] text-emerald-600">服务器记录已连接</div></div>
        <button onClick={() => {setShowHistory(true);void WeimianBackend.listConversations(true).then(r=>setArchived(r.items.filter(x=>!conversations.some(c=>c.id===x.id))));}} disabled={sending} className="p-2 rounded-full bg-stone-100 disabled:opacity-35" title="历史对话"><Chats size={20} /></button>
        <button onClick={() => {setSelectingMessages(value=>!value);setSelectedMessageIds(new Set());}} disabled={sending||loadingConversation} className={`rounded-full px-3 py-2 text-xs ${selectingMessages?'bg-accent-600 text-white':'bg-stone-100'}`}>{selectingMessages?'取消':'多选'}</button>
        <button onClick={newConversation} disabled={sending || loadingConversation} className="p-2 rounded-full bg-stone-100 disabled:opacity-35" title="新对话"><Plus size={20} /></button>
      </header>

      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden overscroll-x-none touch-pan-y px-4 py-5 space-y-4">
        {loadingConversation && <div className="grid h-full place-items-center text-sm text-stone-400">正在读取对话…</div>}
        {!loadingConversation && hasOlderMessages && <button type="button" disabled={loadingOlder} onClick={()=>void loadOlderMessages()} className="mx-auto block rounded-full bg-white px-4 py-2 text-xs text-accent-700 shadow-sm disabled:opacity-50">{loadingOlder?'正在加载…':'加载更早记录'}</button>}
        {!loadingConversation && messages.map((message, messageIndex) => (
          <React.Fragment key={message.id}>
          {(messageIndex === 0 || chatDay(message.created_at, chatTimezone) !== chatDay(messages[messageIndex - 1].created_at, chatTimezone)) && <div role="separator" aria-label={`聊天日期 ${chatDay(message.created_at, chatTimezone)}`} className="flex items-center gap-3 py-2 text-[11px] text-stone-400"><span className="h-px flex-1 bg-stone-200"/><time>{chatDay(message.created_at, chatTimezone)}</time><span className="h-px flex-1 bg-stone-200"/></div>}
          <div data-message-id={message.id} className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'} ${focusedMessageId === message.id ? 'rounded-2xl bg-amber-100/80 ring-2 ring-amber-300 transition' : ''}`}>
            {selectingMessages && <button type="button" onClick={()=>toggleSelectedMessage(message.id)} className={`mr-2 mt-3 grid h-6 w-6 shrink-0 place-items-center rounded-full border ${selectedMessageIds.has(message.id)?'border-accent-600 bg-accent-600 text-white':'border-stone-300 bg-white text-transparent'}`}><Check size={13}/></button>}
            <div className="group min-w-0 max-w-[82%]">
            <div className={`min-w-0 overflow-hidden break-words [overflow-wrap:anywhere] rounded-3xl text-[14px] leading-6 shadow-sm ${/^\[表情包:[^\]]+\]$/.test(message.content.trim())?'p-1.5':'px-4 py-3'} ${message.role === 'user' ? 'bg-stone-800 text-white rounded-br-md' : 'bg-white rounded-bl-md'}`}>
              {message.role === 'assistant' && message.delivery === 'silence_greeting' && <div className="mb-1.5 inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] text-amber-700" title={`自由活动用不了、很久没收到消息时，系统叫醒${companionName}留的一句，不是${companionName}主动想起来发的`}>保底问候</div>}
              {message.quoted_text && <div className={`mb-2 border-l-2 px-2 py-1 text-[11px] leading-4 ${message.role==='user'?'border-white/40 bg-white/10 text-white/70':'border-accent-300 bg-accent-50 text-stone-500'}`}>{message.quoted_text}</div>}
              {message.role === 'assistant' && message.status === 'complete' && Boolean(message.reasoning_content?.trim()) && <details className="mb-3 rounded-xl bg-accent-50 px-3 py-2 text-accent-900"><summary className="cursor-pointer text-xs flex items-center gap-1"><Lightbulb size={14} />模型原生思考</summary><div className="mt-2 whitespace-pre-wrap text-xs leading-5 opacity-75">{message.reasoning_content}</div></details>}
              {message.status === 'failed' && <div className="rounded-xl bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-700">回复失败：{message.error || '聊天 API 暂时不可用。'}<div className="mt-1 text-[10px] text-rose-500">可以在气泡下方重 roll、删除，或引用这条错误继续说明。</div></div>}
              {message.tool_runs && message.tool_runs.length > 0 && <details className="mb-3 rounded-xl bg-sky-50 px-3 py-2 text-sky-950">
                <summary className="cursor-pointer text-xs flex items-center gap-1"><Wrench size={14} />工具过程 · {message.tool_runs.length} 次</summary>
                <div className="mt-2 space-y-2">{message.tool_runs.map(run => <section key={run.id} className="rounded-lg bg-white/70 p-2 text-[11px] leading-5">
                  <div className="flex items-center justify-between gap-2"><b>{toolLabel(run.tool_name)}</b><span className={TOOL_STATUS[run.status]?.cls || 'text-amber-600'}>{TOOL_STATUS[run.status]?.text || '执行中'}</span></div>
                  <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-all text-[10px] text-sky-900/65">{formatToolValue({ 参数: run.arguments, 结果: run.result, 错误: run.error || undefined })}</pre>
                </section>)}</div>
              </details>}
              {message.content_type === 'activity' ? <ActivityRecord content={message.content}/> : message.content_type === 'voice' ? <div>
                <div role="button" tabIndex={0} onClick={() => void playVoice(message)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') void playVoice(message); }} className="flex min-w-44 cursor-pointer items-center gap-3 py-1" aria-label="播放语音消息">
                  <SpeakerHigh size={20} weight={voicePlayingId===message.id?'fill':'regular'} className={voicePlayingId===message.id?'animate-pulse text-accent-600':'text-stone-600'}/>
                  <div className="flex h-6 flex-1 items-center gap-0.5">{[2,4,3,6,5,8,4,7,3,5,2,4].map((height,index)=><i key={index} className="w-0.5 rounded-full bg-current opacity-55" style={{height:`${height*2}px`}}/>)}</div>
                  {voiceLoadingId===message.id?<SpinnerGap size={15} className="animate-spin"/>:<span className="text-[11px] opacity-55">{Math.max(1,Math.ceil(message.content.length/5))}″</span>}
                </div>
                <div className="mt-1 border-t border-stone-100 pt-1 text-[11px]"><span onClick={() => setVoiceTextIds(value => { const next=new Set(value); next.has(message.id)?next.delete(message.id):next.add(message.id); return next; })} className="cursor-pointer text-accent-500">{voiceTextIds.has(message.id)?'收起文字':'转文字'}</span>{voiceTextIds.has(message.id)&&<p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-stone-500">{message.content}</p>}</div>
              </div> : <ChatMessageContent content={message.content} streaming={message.status === 'streaming'} stickers={stickers} quote={{ companionAvatar, timezone: chatTimezone, onJump: jumpToQuote }} />}
            </div>
            {message.status === 'streaming' && message.role === 'assistant' && <button type="button" onClick={() => void stopReplies()} className="mt-1 flex items-center gap-1 rounded-full bg-white/80 px-3 py-1 text-[11px] text-rose-600 shadow-sm" title="停止生成并清掉这条"><Stop weight="fill" size={11}/>停止生成</button>}
            {message.status !== 'streaming' && <div className={`mt-1 flex items-center gap-1 ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              {message.role === 'user' && isTurnEnd(messages, messageIndex) && <time data-testid="turn-time" className="mr-auto pr-2 shrink-0 text-[10px] tabular-nums text-stone-400">{chatTime(message.created_at, chatTimezone)}</time>}
              {message.role === 'assistant' && message.status === 'complete' && Boolean(message.inner_voice?.trim()) && <button type="button" onClick={() => setInnerVoiceId(innerVoiceId === message.id ? '' : message.id)} className={`grid h-7 w-7 place-items-center rounded-full hover:bg-white ${innerVoiceId === message.id ? 'text-rose-500' : 'text-rose-400 hover:text-rose-500'}`} title="心声"><Heart size={14} weight={innerVoiceId === message.id ? 'fill' : 'regular'}/></button>}
              {message.role === 'assistant' && messageIndex === messages.length - 1 && <button type="button" disabled={sending || Boolean(messageActionId)} onClick={() => void rerollMessage(message)} className="grid h-7 w-7 place-items-center rounded-full text-stone-400 hover:bg-white hover:text-accent-600 disabled:opacity-30" title="重 roll"><ArrowClockwise size={14}/></button>}
              <button type="button" disabled={sending || Boolean(messageActionId)} onClick={() => void copyMessage(message)} className="grid h-7 w-7 place-items-center rounded-full text-stone-400 hover:bg-white hover:text-accent-600 disabled:opacity-30" title="复制消息"><Copy size={14}/></button>
              <button type="button" disabled={sending || Boolean(messageActionId)} onClick={() => setReplyingTo(message)} className="grid h-7 w-7 place-items-center rounded-full text-stone-400 hover:bg-white hover:text-accent-600 disabled:opacity-30" title="引用回复"><Quotes size={14}/></button>
              <button type="button" disabled={sending || Boolean(messageActionId)} onClick={() => void editMessage(message)} className="grid h-7 w-7 place-items-center rounded-full text-stone-400 hover:bg-white hover:text-accent-600 disabled:opacity-30" title="修改消息"><PencilSimple size={14}/></button>
              <button type="button" disabled={sending || Boolean(messageActionId)} onClick={() => void deleteMessage(message)} className="grid h-7 w-7 place-items-center rounded-full text-stone-400 hover:bg-white hover:text-rose-600 disabled:opacity-30" title="删除消息"><Trash size={14}/></button>
              {message.role === 'assistant' && isTurnEnd(messages, messageIndex) && <time data-testid="turn-time" className="ml-auto pl-2 shrink-0 text-[10px] tabular-nums text-stone-400">{chatTime(message.created_at, chatTimezone)}</time>}
            </div>}
            {message.role === 'assistant' && innerVoiceId === message.id && Boolean(message.inner_voice) && <div className="mt-1 max-w-[85%] rounded-2xl rounded-tl-sm border border-rose-100 bg-rose-50/80 px-3 py-2 text-xs leading-5 text-rose-900/80 shadow-sm">
              <div className="mb-0.5 flex items-center gap-1 text-[10px] text-rose-400"><Heart size={10} weight="fill"/>没说出口的</div>
              <p className="whitespace-pre-wrap">{message.inner_voice}</p>
            </div>}
            </div>
          </div>
          </React.Fragment>
        ))}
        {tools.length > 0 && <div className="mx-auto w-fit rounded-full bg-accent-100 px-3 py-1.5 text-[11px] text-accent-700 flex items-center gap-2"><Wrench size={13} />{tools.at(-1)?.name} · {tools.at(-1)?.status}</div>}
      </div>

      {selectingMessages && <div className="mx-3 mb-2 flex items-center gap-2 rounded-2xl bg-white p-2 shadow-sm"><span className="min-w-0 flex-1 px-2 text-xs text-stone-500">已选择 {selectedMessageIds.size} 条</span><button type="button" onClick={()=>setSelectedMessageIds(new Set(messages.filter(item=>item.status!=='streaming').map(item=>item.id)))} className="rounded-xl bg-stone-100 px-3 py-2 text-xs">全选本页</button><button type="button" disabled={!selectedMessageIds.size||Boolean(messageActionId)} onClick={()=>void deleteSelectedMessages()} className="rounded-xl bg-rose-600 px-3 py-2 text-xs font-semibold text-white disabled:opacity-35">批量删除</button></div>}
      {error && <div className="mx-4 mb-2 flex items-center gap-2 rounded-xl bg-rose-50 px-3 py-2 text-xs text-rose-700"><span className="min-w-0 flex-1">{error}</span>{!sending&&lastSentRef.current&&<button type="button" onClick={()=>void retryLast()} className="flex shrink-0 items-center gap-1 rounded-lg bg-white px-2 py-1 font-semibold"><ArrowClockwise size={12}/>重试</button>}</div>}
      {queuedCount > 0 && <p className="shrink-0 bg-white/90 px-4 pt-2 text-[10px] text-accent-600">已有 {queuedCount} 条消息等待回复；你可以继续发，想让{names.companion}回答时再点回复键。</p>}
      {isGuestMode() && !hasModelLink() && <p role="note" className="shrink-0 bg-amber-50 px-4 py-2 text-center text-[11px] leading-4 text-amber-800">纯前端演示：现在是浏览器本地模拟回复。想体验真模型，请到「服务器设置 → 模型接入」填入你自己的 API Key（不会上传，只存在你这台设备）。</p>}
      {replyingTo&&<div className="mx-3 flex items-center gap-2 border-l-2 border-accent-400 bg-accent-50 px-3 py-2 text-[11px] text-stone-500"><span className="min-w-0 flex-1 truncate">回复：{replyingTo.content}</span><button type="button" onClick={()=>setReplyingTo(null)}><X size={14}/></button></div>}
      <form onSubmit={send} className="shrink-0 border-t border-stone-200 bg-white/90 px-3 pb-[max(14px,env(safe-area-inset-bottom))] pt-3 backdrop-blur-xl flex gap-2">
        <div className="relative flex min-w-0 flex-1 items-end gap-2">
          {showEmoji && <div className="absolute bottom-14 left-0 z-20 grid max-h-56 w-[min(92vw,340px)] grid-cols-8 gap-1 overflow-y-auto rounded-2xl border border-stone-200 bg-white p-3 shadow-xl">
            {CHAT_EMOJIS.map(emoji => <button key={emoji} type="button" onClick={() => { setInput(value => value + emoji); setShowEmoji(false); }} className="grid h-9 w-9 place-items-center rounded-xl text-xl hover:bg-accent-50 active:scale-95" aria-label={`插入${emoji}`}>{emoji}</button>)}
          </div>}
          <button type="button" onClick={() => setShowEmoji(value => !value)} disabled={loadingConversation || sending} className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-stone-100 text-stone-500 hover:bg-accent-50 hover:text-accent-700 disabled:opacity-35" title="表情包"><Smiley size={21} /></button>
          <input ref={fileRef} type="file" multiple className="hidden" accept="image/png,image/jpeg,image/webp,image/gif,text/plain,text/markdown,text/html,application/json,application/pdf" onChange={async event=>{const files=Array.from(event.target.files||[]);for(const file of files){try{const uploaded=await WeimianBackend.uploadAttachment(file);setAttachments(value=>[...value,uploaded]);const url=uploaded.media_type==='text/html'&&!isGuestMode()?`/api/attachments/preview/${uploaded.id}?name=${encodeURIComponent(uploaded.name)}`:uploaded.url;setInput(value=>`${value}${value?'\n':''}[附件:${uploaded.name}](${url})`);}catch(reason){setError(reason instanceof Error?reason.message:String(reason));}}event.currentTarget.value='';}}/>
          <button type="button" onClick={()=>fileRef.current?.click()} disabled={loadingConversation||sending} className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-stone-100 text-stone-500 hover:bg-accent-50 hover:text-accent-700 disabled:opacity-35" title="添加图片或附件"><Paperclip size={20}/></button>
          <textarea disabled={loadingConversation} value={input} onChange={e => setInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} rows={1} placeholder={`给${companionName}发消息…`} className="max-h-28 min-h-11 flex-1 resize-none rounded-2xl bg-stone-100 px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-accent-300 disabled:opacity-50" />
        </div>
        {sending?(replyJobId?<button type="button" disabled={cancelling} onClick={() => { if (cancellingRef.current) return; if (window.confirm('停止这次后台回复？')) void stopReplies(); }} className="flex h-11 items-center gap-2 rounded-2xl bg-accent-100 px-4 text-xs font-semibold text-accent-700 disabled:opacity-60" title="退出页面后服务器仍会继续回复；点一下可停止"><SpinnerGap size={15} className="animate-spin"/>{cancelling ? '正在停止…' : '后台回复中 · 停止'}</button>:<button type="button" onClick={stopGenerating} className="flex h-11 items-center gap-1 rounded-2xl bg-rose-600 px-4 text-sm font-semibold text-white"><Stop weight="fill" size={14}/>停止</button>):<><button type="button" disabled={!queuedCount || loadingConversation} onClick={()=>void replyToQueued()} className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-accent-100 text-accent-700 hover:bg-accent-200 disabled:opacity-30" title={`让${names.companion}在服务器后台回复`}><ReplyIcon size={22} filled/></button><button disabled={!input.trim() || loadingConversation} className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-stone-900 text-white disabled:opacity-35" title="只发送，不触发回复"><PaperPlaneTilt size={19} weight="fill"/></button></>}
        <button type="button" onClick={() => { setStickerMsg(''); setShowStickerManager(true); }} className="hidden sm:block self-center text-[11px] text-stone-400 hover:text-accent-600">管理表情包</button>
      </form>

      {showEmoji && stickers.length > 0 && <div className="absolute bottom-20 left-3 z-20 flex max-h-80 w-[min(92vw,360px)] flex-col gap-2 rounded-2xl border border-stone-200 bg-white p-3 shadow-xl"><input value={stickerQuery} onChange={event => setStickerQuery(event.target.value)} placeholder="搜索表情" aria-label="搜索表情" className="w-full rounded-xl bg-stone-100 px-3 py-1.5 text-xs outline-none"/><div className="flex shrink-0 gap-1.5 overflow-x-auto pb-1" role="group" aria-label="表情分类">{[[FILTER_ALL, '全部'], [FILTER_NONE, '未分类'], ...mergeCategories(storedStickerCategories, stickers).map(name => [name, name])].map(([value, label]) => <button key={value} type="button" aria-pressed={stickerFilter === value} onClick={() => setStickerFilter(value)} className={`shrink-0 rounded-full px-3 py-1 text-[11px] ${stickerFilter === value ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-600'}`}>{label}</button>)}</div>{filterStickers(stickers, stickerFilter, stickerQuery).length === 0 && <p className="py-4 text-center text-[11px] text-stone-400">这里没有符合的表情。</p>}<div className="grid min-h-0 grid-cols-4 gap-2 overflow-y-auto">{filterStickers(stickers, stickerFilter, stickerQuery).map(sticker => <button key={sticker.id} type="button" onClick={() => void sendSticker(sticker.name)} className="rounded-xl p-1 text-left hover:bg-accent-50"><img src={sticker.url} alt={sticker.name} className="h-16 w-full rounded-lg object-contain"/><span className="mt-1 block truncate text-[10px]">{sticker.name}</span></button>)}</div></div>}

      {showSendPromptConfirm && <div className="absolute inset-0 z-40 grid place-items-center bg-black/35 p-4" onClick={() => setShowSendPromptConfirm(false)}><section className="w-full max-w-md rounded-3xl bg-white p-5 shadow-2xl" onClick={event => event.stopPropagation()}><div className="flex items-center"><h2 className="flex-1 font-semibold">发送{names.companion}的预设消息？</h2><button type="button" onClick={() => setShowSendPromptConfirm(false)} className="rounded-full p-2 text-stone-500"><X size={18}/></button></div><p className="mt-3 rounded-2xl bg-amber-50 p-3 text-sm leading-6 text-amber-900">发送前不会显示内容，只有{names.companion}知道这段预设。点击确认后，它会以你的名义发到当前聊天；发送成功后你才能在对话里看到正文。</p><div className="mt-4 flex gap-2"><button type="button" onClick={() => setShowSendPromptConfirm(false)} className="flex-1 rounded-xl bg-stone-100 py-3 text-sm text-stone-600">取消</button><button type="button" onClick={() => void confirmSendPrompt()} className="flex-1 rounded-xl bg-amber-500 py-3 text-sm font-semibold text-white">确认发送</button></div></section></div>}

      {showStickerManager && <div className="absolute inset-0 z-40 bg-black/25 p-4" onClick={() => setShowStickerManager(false)}><section className="m-auto mt-16 max-w-md rounded-3xl bg-white p-5 shadow-2xl" onClick={event => event.stopPropagation()}><div className="flex items-center"><h2 className="flex-1 font-semibold">我的表情包</h2><button onClick={() => setShowStickerManager(false)}><X size={18}/></button></div><p className="mt-1 text-xs text-stone-400">这里只能加图片链接；上传图片、写说明请到「设置 → 表情包」。</p><div className="mt-4 flex gap-2"><input value={stickerName} onChange={event=>setStickerName(event.target.value)} placeholder="名称" className="w-28 rounded-xl bg-stone-100 px-3 py-2 text-xs"/><input value={stickerUrl} onChange={event=>setStickerUrl(event.target.value)} placeholder="图片链接 https://…" className="min-w-0 flex-1 rounded-xl bg-stone-100 px-3 py-2 text-xs"/><button onClick={async()=>{const problem=stickerLinkProblem(stickerName,stickerUrl,stickers);if(problem){setStickerMsg(problem);return;}const next=[...stickers,{id:crypto.randomUUID(),name:stickerName.trim(),url:stickerUrl.trim()}];try{const saved=await WeimianBackend.saveStickers(next);setStickers(saved.items);setStickerName('');setStickerUrl('');setStickerMsg('已添加。');}catch(reason){setStickerMsg(reason instanceof Error?reason.message:String(reason));}}} className="rounded-xl bg-stone-900 px-3 text-xs text-white">添加</button></div>{stickerMsg&&<p role="status" className={`mt-2 text-xs ${stickerMsg==='已添加。'?'text-accent-700':'text-rose-500'}`}>{stickerMsg}</p>}<div className="mt-4 grid grid-cols-3 gap-2">{stickers.map(sticker=><div key={sticker.id} className="rounded-xl bg-stone-50 p-2"><img src={sticker.url} alt={sticker.name} className="h-16 w-full object-contain"/><div className="mt-1 truncate text-[10px]">{sticker.name}</div><button onClick={async()=>{try{const saved=await WeimianBackend.saveStickers(stickers.filter(item=>item.id!==sticker.id));setStickers(saved.items);setStickerMsg('');}catch(reason){setStickerMsg(reason instanceof Error?reason.message:String(reason));}}} className="mt-1 text-[10px] text-rose-500">删除</button></div>)}</div></section></div>}

      {showHistory && <div className="absolute inset-0 z-30 bg-black/25 backdrop-blur-sm" onClick={() => setShowHistory(false)}>
        <section className="absolute inset-x-0 bottom-0 max-h-[72%] overflow-hidden rounded-t-[28px] bg-white shadow-2xl" onClick={event => event.stopPropagation()}>
          <header className="flex items-center border-b border-stone-100 px-5 py-4"><div className="flex-1 font-semibold">历史对话</div><button onClick={() => setShowHistory(false)} className="p-2 rounded-full bg-stone-100"><X size={18} /></button></header>
          <div className="max-h-[calc(72vh-72px)] overflow-y-auto p-3">
            <form onSubmit={runSearch} className="mb-3 flex gap-2"><input value={search} onChange={event=>setSearch(event.target.value)} placeholder="搜索所有聊天原文" className="min-w-0 flex-1 rounded-xl bg-stone-100 px-3 py-2 text-sm outline-none"/><select value={searchRole} onChange={event=>setSearchRole(event.target.value)} className="rounded-xl bg-stone-100 px-2 text-xs"><option value="">全部</option><option value="user">我</option><option value="assistant">{companionName}</option></select><button disabled={!search.trim()||searching} className="rounded-xl bg-stone-900 px-3 text-xs text-white disabled:opacity-35">{searching?'…':'搜索'}</button></form>
            {searchResults.length>0&&<section className="mb-4 rounded-2xl border border-accent-100 p-2"><div className="px-2 pb-2 text-[10px] font-semibold text-accent-500">搜索结果</div>{searchResults.map(result=><button key={result.id} onClick={()=>void openSearchResult(result)} className="mb-1 block w-full rounded-xl bg-accent-50 px-3 py-2 text-left"><div className="truncate text-xs font-semibold">{result.role==='user'?'我':companionName} · {result.conversation_title}</div><p className="mt-1 line-clamp-2 text-[11px] text-stone-500">{result.snippet}</p></button>)}</section>}
            {conversations.length === 0 && <p className="py-10 text-center text-sm text-stone-400">还没有历史对话</p>}
            {conversations.map(item => <div key={item.id} className={`mb-2 flex items-center gap-2 rounded-2xl p-1 ${item.id === conversationId ? 'bg-accent-50 ring-1 ring-accent-200' : 'bg-stone-50'}`}>
              <button disabled={sending || loadingConversation || Boolean(archivingId)} onClick={() => void switchConversation(item.id)} className="min-w-0 flex-1 rounded-xl px-3 py-2 text-left disabled:opacity-40">
                <div className="truncate text-sm font-semibold">{item.title || '新的对话'}</div><div className="mt-1 truncate text-xs text-stone-500">{item.preview || '没有消息'}</div>
              </button>
              <button disabled={sending||loadingConversation} onClick={async()=>{const value=window.prompt('对话名称',item.title);if(!value?.trim())return;try{await WeimianBackend.renameConversation(item.id,value.trim());setConversations(v=>v.map(x=>x.id===item.id?{...x,title:value.trim()}:x));}catch(e){setError(e instanceof Error?e.message:String(e));}}} className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-stone-400 hover:bg-accent-50 hover:text-accent-600" title="重命名"><PencilSimple size={16}/></button>
              <button disabled={sending || loadingConversation || Boolean(archivingId)} onClick={() => void archiveConversation(item)} className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-stone-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30" title="移除对话"><Trash size={17} />{archivingId === item.id && <span className="sr-only">正在移除</span>}</button>
            </div>)}
            {archived.length>0&&<details className="mt-4 rounded-2xl bg-stone-50 p-3"><summary className="cursor-pointer text-xs font-semibold text-stone-500">归档箱 · {archived.length}</summary><div className="mt-2 space-y-2">{archived.map(item=><div key={item.id} className="flex items-center gap-2 rounded-xl bg-white p-2"><span className="min-w-0 flex-1 truncate text-xs">{item.title}</span><button onClick={async()=>{try{await WeimianBackend.restoreConversation(item.id);setArchived(v=>v.filter(x=>x.id!==item.id));const r=await WeimianBackend.listConversations();setConversations(r.items);}catch(e){setError(e instanceof Error?e.message:String(e));}}} className="rounded-lg bg-accent-50 px-2 py-1 text-[11px] text-accent-700">恢复</button></div>)}</div></details>}
          </div>
        </section>
      </div>}
    </div>
  );
};

export default WeimianChat;
