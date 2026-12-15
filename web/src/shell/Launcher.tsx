import React, { useEffect, useMemo, useRef, useState } from 'react';
import { WeimianBackend, type WeimianCompanionProfile, type WeimianNoteCard } from '../lib/weimianBackend';
import { AppID, appById, type AppConfig } from './apps';
import {
  DOCK_MAX, isWidget, loadHomeLayout, paginate, placeItem, resetHomeLayout, saveHomeLayout,
  type HomeItem, type HomeLayout, type WidgetID, type Zone,
} from './homeLayout';
import { AppIcon } from './icons';
import { useShell } from './ShellContext';
import { pad2, useNow } from './useNow';
import { isGuestMode } from '../guest/store';
import { GuestBanner } from '../guest/GuestBanner';

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

const greetingFor = (hour: number) =>
  hour < 5 ? '夜深了' : hour < 11 ? '早上好' : hour < 13 ? '中午好' : hour < 18 ? '下午好' : '晚上好';

const DesktopClock: React.FC = () => {
  const now = useNow();
  return (
    <div className="shrink-0 animate-fade-in pt-1">
      <div className="text-[11px] font-medium leading-none tracking-[0.2em] opacity-55">
        {greetingFor(now.getHours())} · {WEEKDAYS[now.getDay()]} {now.getMonth() + 1}月{now.getDate()}日
      </div>
      {/* 时间字号跟屏宽走，行高 1，不压下面的内容 */}
      <div className="mt-2 font-serif text-[clamp(3.25rem,17vw,4.75rem)] font-normal leading-none tracking-[-0.03em] [font-feature-settings:'tnum']">
        {pad2(now.getHours())}<span className="mx-1 font-thin opacity-30">:</span>{pad2(now.getMinutes())}
      </div>
    </div>
  );
};

const CompanionCard: React.FC<{ onOpen: () => void }> = ({ onOpen }) => {
  const [companion, setCompanion] = useState<WeimianCompanionProfile | null>(null);
  const [lastMessage, setLastMessage] = useState('');
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const sync = async () => {
      try {
        const [profile, conversations] = await Promise.all([WeimianBackend.companionProfile(), WeimianBackend.listConversations()]);
        if (cancelled) return;
        setCompanion(profile);
        setLastMessage(conversations.items[0]?.preview || '等你来和我说话。');
      } catch {
        if (!cancelled) setCompanion(null);
      } finally {
        if (!cancelled) setLoaded(true);
      }
    };
    void sync();
    const onVisible = () => { if (document.visibilityState === 'visible') void sync(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => { cancelled = true; document.removeEventListener('visibilitychange', onVisible); };
  }, []);

  // 固定高度；长消息折叠成两行，文字不出气泡。
  const cardClass = 'h-[5.25rem] w-full shrink-0 rounded-[1.75rem] border border-line bg-[var(--card-glass)] shadow-float backdrop-blur-md';
  // 没登录或还没加载完时只留一块占位，避免布局跳动。
  if (!loaded || !companion) return <div aria-hidden="true" className={cardClass} />;
  return (
    <button type="button" onClick={onOpen} className={`${cardClass} flex animate-fade-in items-center gap-3.5 overflow-hidden px-3.5 text-left transition-transform active:scale-[0.98]`}>
      <span className="h-14 w-14 shrink-0 overflow-hidden rounded-[1.1rem] border border-line bg-accent-200">
        {companion.avatar_url
          ? <img src={companion.avatar_url} alt="" className="h-full w-full object-cover" loading="lazy" />
          : <span className="flex h-full w-full items-center justify-center text-2xl font-semibold opacity-60">{(companion.name || '未')[0]}</span>}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[15px] font-semibold leading-tight">{companion.name || '未眠'}</span>
        <span className="mt-1 line-clamp-2 break-words text-xs leading-snug opacity-65">{lastMessage}</span>
      </span>
    </button>
  );
};

const noteDate = (at: number) => {
  const d = new Date(at * 1000);
  return `${d.getMonth() + 1}月${d.getDate()}日 ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
};

// 留言签：时间和聊天卡片中间的一句话，太长折叠成三行。
const NoteCard: React.FC<{ editing: boolean }> = ({ editing }) => {
  const [note, setNote] = useState<WeimianNoteCard | null>(null);
  const [names, setNames] = useState({ companion: '', user: '' });
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const sync = async () => {
      const [card, profile] = await Promise.allSettled([WeimianBackend.noteCard(), WeimianBackend.companionProfile()]);
      if (cancelled) return;
      if (card.status === 'fulfilled') setNote(card.value.note);
      if (profile.status === 'fulfilled') setNames({ companion: profile.value.name || '', user: profile.value.user_name || '' });
      setLoaded(true);
    };
    void sync();
    const onVisible = () => { if (document.visibilityState === 'visible') void sync(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => { cancelled = true; document.removeEventListener('visibilitychange', onVisible); };
  }, []);

  const author = note?.author === 'user' ? (names.user || '我') : (names.companion || 'TA');
  // 不加框，像写在壁纸上的一句话；外层（Launcher）让它撑开中间的空白。没有留言时只在整理桌面时显示一个虚线框方便拖。
  if (loaded && note) {
    return (
      <figure className="animate-fade-in px-3 text-center [text-shadow:0_1px_10px_rgb(var(--c-page)/0.9)]">
        <blockquote className="line-clamp-3 break-words font-serif text-[15px] leading-[1.9] opacity-80">{note.text}</blockquote>
        <figcaption className="mt-3 text-[11px] tracking-[0.12em] opacity-45">— {author} · {noteDate(note.at)}</figcaption>
      </figure>
    );
  }
  return editing
    ? <div className="rounded-2xl border border-dashed border-line-strong py-4 text-center text-[11px] tracking-[0.12em] opacity-55">留言签</div>
    : <div className="h-2" />;
};

type Drag = { id: HomeItem; pointerId: number; ghost: HTMLElement; originX: number; originY: number; lastTarget: string | null; lastEdge: number; swapWith: AppID | null };
type Block = { kind: 'widget'; id: WidgetID } | { kind: 'apps'; ids: AppID[] };

const toBlocks = (items: HomeItem[]) => {
  const out: Block[] = [];
  for (const id of items) {
    if (isWidget(id)) { out.push({ kind: 'widget', id }); continue; }
    const last = out[out.length - 1];
    if (last?.kind === 'apps') last.ids.push(id);
    else out.push({ kind: 'apps', ids: [id] });
  }
  return out;
};

const LONG_PRESS_MS = 480;
const EDGE = 24;

export const Launcher: React.FC = () => {
  const { openApp } = useShell();
  const [layout, setLayout] = useState<HomeLayout | null>(null);
  const [editing, setEditing] = useState(false);
  const [dragId, setDragId] = useState<HomeItem | null>(null);
  const [page, setPage] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const layoutRef = useRef<HomeLayout | null>(null);
  const editingRef = useRef(false);
  const dragRef = useRef<Drag | null>(null);
  const pressRef = useRef<{ timer: number; x: number; y: number } | null>(null);
  // 长按/拖动松手后浏览器还会补一个 click，这里吞掉它，免得打开应用或退出整理。
  const suppressRef = useRef({ pending: false, until: 0 });
  layoutRef.current = layout;
  editingRef.current = editing;

  useEffect(() => {
    let cancelled = false;
    void loadHomeLayout().then(next => { if (!cancelled) setLayout(next); });
    return () => { cancelled = true; };
  }, []);

  const update = (next: HomeLayout) => { layoutRef.current = next; setLayout(next); };
  const clearPress = () => { if (pressRef.current) window.clearTimeout(pressRef.current.timer); pressRef.current = null; };
  const itemEl = (id: string) => rootRef.current?.querySelector<HTMLElement>(`[data-home-item="${id}"]`) || null;

  const startDrag = (id: HomeItem, pointerId: number, x: number, y: number) => {
    const root = rootRef.current;
    const el = itemEl(id);
    if (!root || !el) return;
    const rect = el.getBoundingClientRect();
    const rootRect = root.getBoundingClientRect();
    // 拖的时候手指下面是一个复制出来的"影子"，原位置留个半透明的占位。
    const ghost = el.cloneNode(true) as HTMLElement;
    ghost.removeAttribute('data-home-item');
    ghost.classList.remove('home-wiggle', 'home-wiggle-soft', 'opacity-30');
    Object.assign(ghost.style, {
      position: 'absolute', left: `${rect.left - rootRect.left}px`, top: `${rect.top - rootRect.top}px`,
      width: `${rect.width}px`, height: `${rect.height}px`, margin: '0', zIndex: '60', pointerEvents: 'none',
      transform: 'scale(1.06)', filter: 'drop-shadow(0 10px 18px rgba(91,72,51,0.18))',
    });
    root.appendChild(ghost);
    dragRef.current = { id, pointerId, ghost, originX: x, originY: y, lastTarget: null, lastEdge: 0, swapWith: null };
    setDragId(id);
  };

  const moveDrag = (x: number, y: number) => {
    const drag = dragRef.current;
    const current = layoutRef.current;
    if (!drag || !current) return;
    drag.ghost.style.transform = `translate(${x - drag.originX}px, ${y - drag.originY}px) scale(1.06)`;
    // 拖到屏幕左右边上就翻页。
    const scroller = scrollerRef.current;
    const now = Date.now();
    if (scroller && (x < EDGE || x > window.innerWidth - EDGE) && now - drag.lastEdge > 700) {
      drag.lastEdge = now;
      scroller.scrollBy({ left: x < EDGE ? -scroller.clientWidth : scroller.clientWidth, behavior: 'smooth' });
    }
    const under = document.elementFromPoint(x, y) as HTMLElement | null;
    const zone = under?.closest<HTMLElement>('[data-home-zone]');
    const zoneName = zone?.dataset.homeZone as Zone | undefined;
    if (!zone || !zoneName) { drag.lastTarget = null; setSwap(drag, null); return; }
    const target = under?.closest<HTMLElement>('[data-home-item]');
    const targetId = target?.dataset.homeItem as HomeItem | undefined;
    if (targetId === drag.id) return;
    const fullDockSwap = zoneName === 'dock' && !current.dock.includes(drag.id as AppID) && current.dock.length >= DOCK_MAX;
    if (drag.swapWith && drag.swapWith !== targetId) setSwap(drag, null);
    if (fullDockSwap) {
      if (targetId && !isWidget(drag.id)) setSwap(drag, targetId as AppID);
      drag.lastTarget = null;
      return;
    }

    let key: string;
    let next: HomeLayout | null = null;
    if (target && targetId) {
      const rect = target.getBoundingClientRect();
      // 组件占一整行，按上下半边判断；应用按左右半边。
      const after = isWidget(targetId) ? y > rect.top + rect.height / 2 : x > rect.left + rect.width / 2;
      key = `${targetId}:${after}`;
      if (key === drag.lastTarget) return;
      const list: HomeItem[] = zoneName === 'dock' ? current.dock : current.home;
      const without = list.filter(id => id !== drag.id);
      next = placeItem(current, drag.id, zoneName, without.indexOf(targetId) + (after ? 1 : 0));
    } else if (zoneName === 'dock') {
      key = 'dock:end';
      if (key === drag.lastTarget) return;
      next = placeItem(current, drag.id, 'dock', DOCK_MAX);
    } else {
      // 页面空白处：只有在这一页最后一个东西下面，才算"放到这一页最后"。
      const items = (zone.dataset.items || '').split(',').filter(Boolean) as HomeItem[];
      const last = [...items].reverse().find(id => id !== drag.id);
      const lastEl = last ? itemEl(last) : null;
      if (lastEl && y < lastEl.getBoundingClientRect().bottom) return;
      key = `page:${zone.dataset.page}:end`;
      if (key === drag.lastTarget) return;
      const without = current.home.filter(id => id !== drag.id);
      next = placeItem(current, drag.id, 'home', last ? without.indexOf(last) + 1 : without.length);
    }
    drag.lastTarget = key;
    if (next && next !== current) update(next);
  };

  const setSwap = (drag: Drag, id: AppID | null) => {
    if (drag.swapWith) itemEl(drag.swapWith)?.classList.remove('home-swap-target');
    drag.swapWith = id;
    if (id) itemEl(id)?.classList.add('home-swap-target');
  };

  const endDrag = () => {
    const drag = dragRef.current;
    if (!drag) return;
    dragRef.current = null;
    if (drag.swapWith && layoutRef.current) {
      // 底栏满了：和松手时高亮的那个对调。
      const target = drag.swapWith;
      setSwap(drag, null);
      update(placeItem(layoutRef.current, drag.id, 'dock', layoutRef.current.dock.indexOf(target)));
    }
    suppressRef.current.until = Date.now() + 400;
    const { ghost } = drag;
    const el = itemEl(drag.id);
    const root = rootRef.current;
    const finish = () => { ghost.remove(); setDragId(null); };
    if (el && root) {
      // 影子飞回新位置再消失。
      const rect = el.getBoundingClientRect();
      const rootRect = root.getBoundingClientRect();
      ghost.style.transition = 'transform 180ms ease-out';
      ghost.style.transform = `translate(${rect.left - rootRect.left - parseFloat(ghost.style.left)}px, ${rect.top - rootRect.top - parseFloat(ghost.style.top)}px)`;
      window.setTimeout(finish, 190);
    } else finish();
    if (layoutRef.current) void saveHomeLayout(layoutRef.current);
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const target = e.target as HTMLElement;
    if (target.closest('[data-edit-bar]') || dragRef.current) return;
    const id = (target.closest<HTMLElement>('[data-home-item]')?.dataset.homeItem as HomeItem | undefined) || null;
    if (editingRef.current) {
      if (id) startDrag(id, e.pointerId, e.clientX, e.clientY);
      return;
    }
    clearPress();
    const { pointerId, clientX, clientY } = e;
    const timer = window.setTimeout(() => {
      pressRef.current = null;
      suppressRef.current.pending = true;
      setEditing(true);
      navigator.vibrate?.(12);
      if (id) startDrag(id, pointerId, clientX, clientY);
    }, LONG_PRESS_MS);
    pressRef.current = { timer, x: clientX, y: clientY };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const press = pressRef.current;
    if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 8) clearPress();
    if (e.pointerType !== 'touch' && dragRef.current?.pointerId === e.pointerId) moveDrag(e.clientX, e.clientY);
  };

  const onPointerUp = (e: React.PointerEvent) => {
    clearPress();
    if (suppressRef.current.pending) { suppressRef.current = { pending: false, until: Date.now() + 400 }; }
    if (e.pointerType !== 'touch' && dragRef.current?.pointerId === e.pointerId) endDrag();
  };

  const onClickCapture = (e: React.MouseEvent) => {
    const target = e.target as HTMLElement;
    if (target.closest('[data-edit-bar]')) return;
    const suppressed = Date.now() < suppressRef.current.until;
    if (suppressed || editingRef.current) {
      e.preventDefault();
      e.stopPropagation();
      // 整理时点空白处 = 完成。
      if (!suppressed && !target.closest('[data-home-item]')) setEditing(false);
    }
  };

  // 长按进入拖动后，不让浏览器把同一次手势当成滚动。
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    // 触摸的拖动用原生 touch 事件跟手：长按后浏览器可能已经发了 pointercancel，但 touch 事件还会继续来。
    const onTouchMove = (ev: TouchEvent) => {
      if (!dragRef.current) return;
      ev.preventDefault();
      const t = ev.touches[0];
      if (t) moveDrag(t.clientX, t.clientY);
    };
    const onTouchEnd = (ev: TouchEvent) => { if (dragRef.current && ev.touches.length === 0) endDrag(); };
    root.addEventListener('touchmove', onTouchMove, { passive: false });
    root.addEventListener('touchend', onTouchEnd);
    root.addEventListener('touchcancel', onTouchEnd);
    return () => {
      root.removeEventListener('touchmove', onTouchMove);
      root.removeEventListener('touchend', onTouchEnd);
      root.removeEventListener('touchcancel', onTouchEnd);
      clearPress();
      dragRef.current?.ghost.remove();
    };
  }, [layout !== null]);

  const reset = async () => {
    if (!window.confirm('恢复成默认的桌面排列？')) return;
    update(await resetHomeLayout());
  };

  const onOpen = (app: AppConfig) => openApp(app.id);
  const pages = useMemo(() => (layout ? paginate(layout.home) : []), [layout]);
  const itemClass = (id: HomeItem) => {
    const wiggle = editing && dragId !== id ? (isWidget(id) ? 'home-wiggle-soft' : 'home-wiggle') : '';
    return `${editing ? 'touch-none' : ''} ${wiggle} ${dragId === id ? 'opacity-30' : ''} transition-opacity`;
  };
  const renderWidget = (id: WidgetID) =>
    id === 'w:clock' ? <DesktopClock /> : id === 'w:note' ? <NoteCard editing={editing} /> : <CompanionCard onOpen={() => openApp(AppID.Chat)} />;
  const icon = (id: AppID, showLabel = true) => {
    const app = appById(id);
    return app ? <AppIcon app={app} onOpen={onOpen} showLabel={showLabel} /> : null;
  };
  if (!layout) return <div className="h-full w-full" />;
  return (
    <div
      ref={rootRef}
      className={`relative flex h-full w-full flex-col overflow-hidden ${editing ? '[-webkit-touch-callout:none]' : ''}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onClickCapture={onClickCapture}
      onContextMenu={e => e.preventDefault()}
    >
      <div
        ref={scrollerRef}
        className="no-scrollbar flex flex-1 snap-x snap-mandatory overflow-x-auto"
        style={{ overscrollBehaviorX: 'contain' }}
        onScroll={e => setPage(Math.round(e.currentTarget.scrollLeft / Math.max(1, e.currentTarget.clientWidth)))}
      >
        {pages.map((items, index) => {
          const blocks = toBlocks(items);
          const hasNote = items.includes('w:note');
          return (
            <div
              key={index}
              data-home-zone="home"
              data-page={index}
              data-items={items.join(',')}
              className={`no-scrollbar flex h-full w-full shrink-0 snap-center snap-always flex-col overflow-y-auto px-6 ${hasNote ? '' : 'justify-center'}`}
              style={{ paddingTop: 'var(--chrome-top)', paddingBottom: pages.length > 1 ? '2.75rem' : '2rem' }}
            >
              {blocks.map((block, i) => {
                const prev = blocks[i - 1];
                const nearNote = (block.kind === 'widget' && block.id === 'w:note') || (prev?.kind === 'widget' && prev.id === 'w:note');
                const gap = !prev || nearNote ? '' : block.kind === 'apps' ? 'mt-9' : 'mt-6';
                if (block.kind === 'widget') {
                  const note = block.id === 'w:note';
                  return (
                    <div key={block.id} data-home-item={block.id} className={`${note ? 'flex min-h-6 flex-auto shrink-0 flex-col justify-center py-6' : 'shrink-0'} ${gap} ${itemClass(block.id)}`}>
                      {renderWidget(block.id)}
                    </div>
                  );
                }
                return (
                  <div key={`apps-${block.ids[0]}`} className={`grid shrink-0 grid-cols-4 gap-x-2 gap-y-7 ${gap}`}>
                    {block.ids.map(id => (
                      <div key={id} data-home-item={id} className={`flex justify-center ${itemClass(id)}`}>{icon(id)}</div>
                    ))}
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>

      {pages.length > 1 && (
        <div className="pointer-events-none absolute left-0 flex w-full justify-center gap-2" style={{ bottom: 'calc(var(--safe-bottom) + 6.75rem)' }}>
          {pages.map((_, i) => (
            <span key={i} className={`h-1.5 rounded-full bg-current transition-all duration-300 ${page === i ? 'w-4 opacity-100' : 'w-1.5 opacity-40'}`} />
          ))}
        </div>
      )}

      {/* 游客模式提示：放在 Dock 上方的普通一行，不挡页码点和编辑栏 */}
      {isGuestMode() && !editing && <div className="relative z-10 w-full px-4 pb-2"><GuestBanner /></div>}

      <div className="relative z-10 flex w-full justify-center px-4" style={{ paddingBottom: 'calc(var(--safe-bottom) + 1.25rem)' }}>
        <div data-home-zone="dock" className="flex min-h-[5rem] min-w-[10rem] items-center justify-center gap-5 rounded-[1.75rem] border border-line bg-[var(--tile)] px-4 py-3 shadow-float">
          {layout.dock.map(id => <div key={id} data-home-item={id} className={itemClass(id)}>{icon(id, false)}</div>)}
        </div>
      </div>

      {editing && (
        <div data-edit-bar className="absolute right-4 z-[70] flex animate-fade-in gap-2" style={{ top: 'calc(var(--safe-top) + 1.75rem)' }}>
          <button type="button" onClick={() => void reset()} className="rounded-full border border-line bg-white/85 px-3 py-1.5 text-xs font-medium opacity-75 shadow-sm backdrop-blur">恢复默认</button>
          <button type="button" onClick={() => setEditing(false)} className="rounded-full bg-ink px-4 py-1.5 text-xs font-semibold text-on-ink shadow-sm">完成</button>
        </div>
      )}
    </div>
  );
};
