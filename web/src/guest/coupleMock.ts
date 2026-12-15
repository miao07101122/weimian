/**
 * 游客模式 · 情侣空间 / 倒数日 / 便利贴 / TA的动态 / 健康（手环、心情、经期）。
 *
 * 数据挂在 GuestState.couple 上：老的游客数据没有这一块时，第一次用到才生成示例，
 * 不改 seed 版本号、不清访客已有数据；和其他游客数据一起存 IndexedDB，刷新保留，
 * 「重置示例数据」后重新生成。所有内容（日期、心情、手环数字、经期记录）都是相对「今天」
 * 生成的虚构示例，不对应任何真实的人。
 */
import { DEMO_AI, dayOf, nowSec, type GuestState } from './seed';
import { GuestHttpError, logActivity, route } from './mockApi';
import { mutateGuest, nextGuestId } from './store';
import type {
  WeimianBand, WeimianBandDay, WeimianCompanionFeed, WeimianCoupleItem, WeimianCountdown, WeimianDayRange, WeimianPeriodDays,
} from '../lib/weimianBackend';

type Note = NonNullable<GuestState['note']>;
type Repeat = WeimianCountdown['repeat'];
type RawCountdown = { id: string; title: string; date: string; repeat: Repeat; note: string; added_by: 'user' | 'companion' };
export type CoupleState = { items: WeimianCoupleItem[]; countdowns: RawCountdown[]; notes: Note[]; period: string[] };

const fail = (status: number, message: string): never => { throw new GuestHttpError(status, message); };
const pad = (n: number) => String(n).padStart(2, '0');
const HOUR = 3600;
const DAY = 86400;
const KINDS: WeimianCoupleItem['kind'][] = ['moment', 'comment', 'anniversary', 'mood', 'letter', 'whisper', 'wish'];
const REPEATS: Repeat[] = ['none', 'yearly', 'monthly'];
const isDay = (v: unknown): v is string => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v);
const text = (v: unknown, max = 2000) => (typeof v === 'string' ? v.slice(0, max) : '');
const toDay = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (day: string, n: number) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n); return toDay(d); };
const between = (a: string, b: string) => Math.round((Date.parse(`${b}T12:00:00`) - Date.parse(`${a}T12:00:00`)) / (DAY * 1000));
/** 某年某月的第 d 天；月份可以越界（13 = 下一年 1 月），日子超过当月天数就取月底。 */
const clampDay = (y: number, m: number, d: number) => {
  const first = new Date(y, m - 1, 1, 12);
  const last = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  return toDay(new Date(first.getFullYear(), first.getMonth(), Math.min(d, last), 12));
};
const today = () => dayOf(nowSec());

// ---------- 示例数据 ----------
function seedCouple(s: GuestState): CoupleState {
  const now = nowSec(); const t0 = today();
  let n = 0;
  const item = (kind: WeimianCoupleItem['kind'], hoursAgo: number, fields: Partial<WeimianCoupleItem>): WeimianCoupleItem => {
    const at = now - Math.round(hoursAgo * HOUR);
    return { id: `cp-${++n}`, kind, title: '', content: '', actor: 'user', parent_id: null, event_date: dayOf(at), metadata: {}, created_at: at, updated_at: at, ...fields };
  };
  const moods = ['开心', '平静', '想念', '开心', '甜蜜', '难过', '平静', '开心', '生气', '甜蜜'];
  const items: WeimianCoupleItem[] = [
    item('anniversary', 24 * 200, { title: '相恋开始日', event_date: addDays(t0, -200), metadata: { relationship_start: true } }),
    item('moment', 20, { content: '今天的晚霞好看，拍下来给你看（示例）', metadata: { image_url: '' } }),
    item('moment', 70, { content: '终于把论文第一章写完了！（示例）', metadata: {} }),
    item('letter', 24 * 6, { title: '给未来的自己（示例）', content: '希望那时候的你，还记得现在每一个认真努力的晚上。', actor: 'companion' }),
    item('wish', 24 * 12, { content: '一起去看一次海（示例）', metadata: { done: false } }),
    item('wish', 24 * 30, { content: '学会做番茄炒蛋', metadata: { done: true, done_at: now - 24 * 9 * HOUR } }),
    item('whisper', 30, { content: '今天其实有点想你（示例）', actor: 'companion' }),
    ...moods.map((mood, i) => item('mood', 24 * i + 2, { event_date: addDays(t0, -i), content: i === 0 ? '今天效率很高' : '', metadata: { mood } })),
  ];
  const firstMoment = items.find(x => x.kind === 'moment')!;
  items.push(item('comment', 19, { content: '真好看，下次一起去看～', actor: 'companion', parent_id: firstMoment.id }));
  const countdowns: RawCountdown[] = [
    { id: 'cd-1', title: '期末考试（示例）', date: addDays(t0, 18), repeat: 'none', note: '加油复习', added_by: 'user' },
    { id: 'cd-2', title: '朋友的生日（示例）', date: clampDay(Number(t0.slice(0, 4)) - 20, Number(t0.slice(5, 7)) + 2, 8), repeat: 'yearly', note: '', added_by: 'user' },
    { id: 'cd-3', title: '每月存钱日', date: addDays(t0, -45), repeat: 'monthly', note: '', added_by: 'companion' },
  ];
  const notes: Note[] = [
    ...(s.note ? [s.note] : []),
    { text: '记得早点睡，明天还有早课（示例）', author: 'companion', at: now - 30 * HOUR },
    { text: '收到啦～', author: 'user', at: now - 29 * HOUR },
  ];
  const period: string[] = [];
  [-66, -38, -10].forEach(back => { for (let i = 0; i < 5; i += 1) period.push(addDays(t0, back + i)); });
  return { items, countdowns, notes, period };
}

/** 取（必要时生成）当前游客的情侣空间 / 健康数据。 */
export function coupleOf(s: GuestState): CoupleState {
  const x = s as GuestState & { couple?: CoupleState };
  if (!x.couple) x.couple = seedCouple(s);
  return x.couple;
}
const write = <T>(change: (C: CoupleState, s: GuestState) => T, summary?: string) => mutateGuest(s => {
  const out = change(coupleOf(s), s);
  if (summary) logActivity(s, 'couple', summary);
  return out;
});

// ---------- 情侣空间内容 ----------
route('GET', '/api/relationships/couple', ({ query }) => write(C => {
  const kind = query.get('kind') || ''; const month = query.get('month') || '';
  return { items: C.items.filter(i => (!kind || i.kind === kind) && (!month || (i.event_date || '').startsWith(month))).sort((a, b) => b.created_at - a.created_at) };
}));
route('POST', '/api/relationships/couple', ({ body }) => write((C, s) => {
  const kind = body?.kind as WeimianCoupleItem['kind'];
  if (!KINDS.includes(kind)) fail(400, '不认识的内容类型。');
  const parent = body?.parent_id ? C.items.find(i => i.id === body.parent_id) || fail(404, '要评论的内容不存在。') : null;
  const title = text(body?.title, 80); const content = text(body?.content);
  if (kind === 'anniversary' && !isDay(body?.event_date)) fail(400, '纪念日要选一个日期。');
  if (kind !== 'anniversary' && kind !== 'mood' && !content.trim() && !title.trim()) fail(400, '写点什么再保存吧。');
  const at = nowSec();
  const created: WeimianCoupleItem = {
    id: nextGuestId(s, 'cp'), kind, title, content, actor: 'user', parent_id: parent?.id ?? null,
    event_date: isDay(body?.event_date) ? body.event_date : dayOf(at),
    metadata: body?.metadata && typeof body.metadata === 'object' ? { ...body.metadata } : {}, created_at: at, updated_at: at,
  };
  if (kind === 'mood') C.items = C.items.filter(i => !(i.kind === 'mood' && i.actor === 'user' && i.event_date === created.event_date));
  C.items.push(created);
  return created;
}, '在情侣空间里写了点东西'));
route('PATCH', '/api/relationships/couple/:id', ({ params: [id], body }) => write(C => {
  const found = C.items.find(i => i.id === id) || fail(404, '这条内容不存在。');
  if (typeof body?.title === 'string') found.title = text(body.title, 80);
  if (typeof body?.content === 'string') found.content = text(body.content);
  if (body && 'event_date' in body) found.event_date = isDay(body.event_date) ? body.event_date : found.event_date;
  if (body?.metadata && typeof body.metadata === 'object') found.metadata = { ...body.metadata };
  found.updated_at = nowSec();
  return found;
}));
route('DELETE', '/api/relationships/couple/:id', ({ params: [id] }) => write(C => {
  C.items.find(i => i.id === id) || fail(404, '这条内容不存在。');
  C.items = C.items.filter(i => i.id !== id && i.parent_id !== id);
  return { ok: true };
}));

// ---------- 倒数日 ----------
function viewCountdown(c: RawCountdown, t0: string, relationship_start = false): WeimianCountdown {
  const [y, m, d] = c.date.split('-').map(Number);
  let next: string | null = null; let nth: number | null = null;
  if (c.date >= t0) { next = c.date; nth = c.repeat === 'none' ? null : 0; }
  else if (c.repeat === 'yearly') {
    const ty = Number(t0.slice(0, 4));
    for (const yy of [ty, ty + 1]) { const cand = clampDay(yy, m, d); if (cand >= t0) { next = cand; nth = yy - y; break; } }
  } else if (c.repeat === 'monthly') {
    const [ty, tm] = t0.split('-').map(Number);
    for (const i of [0, 1]) { const cand = clampDay(ty, tm + i, d); if (cand >= t0) { next = cand; nth = (ty - y) * 12 + (tm + i - m); break; } }
  }
  return {
    ...c, relationship_start, next_date: next, days_until: next ? between(t0, next) : null,
    days_since: c.date <= t0 ? between(c.date, t0) : null, nth,
  };
}
function listCountdowns(C: CoupleState) {
  const t0 = today();
  const starts = C.items.filter(i => i.kind === 'anniversary' && i.metadata?.relationship_start && isDay(i.event_date))
    .map(i => viewCountdown({ id: `couple:${i.id}`, title: i.title || '相恋开始日', date: i.event_date as string, repeat: 'yearly', note: '', added_by: i.actor }, t0, true));
  const mine = C.countdowns.map(c => viewCountdown(c, t0));
  const order = (a: WeimianCountdown, b: WeimianCountdown) => (a.days_until ?? 1e9) - (b.days_until ?? 1e9) || a.title.localeCompare(b.title);
  return { today: t0, items: [...starts, ...mine.sort(order)] };
}
function patchCountdown(c: RawCountdown, body: any): void {
  if (body && 'title' in body) { const title = text(body.title, 40).trim(); if (!title) fail(400, '倒数日要有个名字。'); c.title = title; }
  if (body && 'date' in body) { if (!isDay(body.date)) fail(400, '日期格式应为 YYYY-MM-DD。'); c.date = body.date; }
  if (body && 'repeat' in body) { if (!REPEATS.includes(body.repeat)) fail(400, '重复方式只能是不重复、每年或每月。'); c.repeat = body.repeat; }
  if (body && 'note' in body) c.note = text(body.note, 200);
}
route('GET', '/api/relationships/countdowns', () => write(C => listCountdowns(C)));
route('POST', '/api/relationships/countdowns', ({ body }) => write((C, s) => {
  const c: RawCountdown = { id: nextGuestId(s, 'cd'), title: '', date: '', repeat: 'none', note: '', added_by: 'user' };
  patchCountdown(c, { title: body?.title ?? '', date: body?.date ?? '', repeat: body?.repeat ?? 'none', note: body?.note ?? '' });
  C.countdowns.push(c);
  return viewCountdown(c, today());
}, '加了一个倒数日'));
route('PATCH', '/api/relationships/countdowns/:id', ({ params: [id], body }) => write(C => {
  if (id.startsWith('couple:')) {
    const start = C.items.find(i => i.id === id.slice(7)) || fail(404, '倒数日不存在。');
    if (body && 'date' in body) { if (!isDay(body.date)) fail(400, '日期格式应为 YYYY-MM-DD。'); start.event_date = body.date; }
    start.updated_at = nowSec();
    return listCountdowns(C).items.find(x => x.id === id)!;
  }
  const c = C.countdowns.find(x => x.id === id) || fail(404, '倒数日不存在。');
  patchCountdown(c, body);
  return viewCountdown(c, today());
}));
route('DELETE', '/api/relationships/countdowns/:id', ({ params: [id] }) => write(C => {
  if (id.startsWith('couple:')) C.items = C.items.filter(i => i.id !== id.slice(7));
  else { C.countdowns.find(x => x.id === id) || fail(404, '倒数日不存在。'); C.countdowns = C.countdowns.filter(x => x.id !== id); }
  return { ok: true };
}));

// ---------- 便利贴（带历史） ----------
route('GET', '/api/app/note-card', ({ query }) => write((C, s) => {
  if (!query.has('history')) return { note: s.note };
  const count = Math.max(1, Math.min(200, Number(query.get('history')) || 60));
  return { note: s.note, history: [...C.notes].sort((a, b) => b.at - a.at).slice(0, count) };
}));
route('POST', '/api/app/note-card', ({ body }) => write((C, s) => {
  const value = text(body?.text, 200).trim() || fail(400, '便利贴不能是空的。');
  const note: Note = { text: value, author: 'user', at: nowSec() };
  s.note = note; C.notes.unshift(note); C.notes = C.notes.slice(0, 200);
  return { note };
}, '写了一张便利贴'));

// ---------- TA的动态 ----------
route('GET', '/api/app/companion-feed', ({ query }) => write((C, s): WeimianCompanionFeed => {
  const now = nowSec(); const days = Math.max(1, Math.min(30, Number(query.get('days')) || 7)); const since = now - days * DAY;
  const items: WeimianCompanionFeed['items'] = [
    { kind: 'look' as const, at: now - 40 * 60, text: `${DEMO_AI}翻了翻你们最近的聊天`, detail: '', ref: '' },
    { kind: 'activity' as const, at: now - 3 * HOUR, text: '整理了一下计划本', detail: '把明天要做的三件事排了顺序（示例）', ref: '' },
    { kind: 'look' as const, at: now - 26 * HOUR, text: `${DEMO_AI}看了看你的心情日历`, detail: '', ref: '' },
    ...C.notes.filter(n => n.author === 'companion').map(n => ({ kind: 'wrote' as const, at: n.at, text: '在便利贴上留了一句话', detail: n.text, ref: '' })),
    ...C.items.filter(i => i.actor === 'companion' && i.kind !== 'comment').map(i => ({ kind: 'wrote' as const, at: i.created_at, text: i.kind === 'letter' ? '写了一封信' : '在情侣空间里留了言', detail: i.title || i.content, ref: i.id })),
    ...s.activities.filter(a => a.actor === 'companion').map(a => ({ kind: 'activity' as const, at: a.created_at, text: a.summary, detail: '', ref: String(a.id) })),
  ].filter(i => i.at >= since && i.at <= now).sort((a, b) => b.at - a.at).slice(0, 50);
  const t0 = today(); const onToday = (kind: string) => items.filter(i => i.kind === kind && dayOf(i.at) === t0).length;
  return {
    now,
    status: { state: 'waiting', running_since: null, running_thought: '', last_wake_at: now - 3 * HOUR, next_wake_at: now + HOUR, paused_until: null, next_intention: '看看今天的计划完成得怎么样（示例）' },
    today: { activity: onToday('activity'), look: onToday('look'), wrote: onToday('wrote') },
    items,
  };
}));

// ---------- 健康 · 手环（按日期算出来的固定虚构数字，不存库） ----------
function bandDay(day: string, now: number): WeimianBandDay {
  const base = Date.parse(`${day}T00:00:00`) / 1000;
  const seed = Number(day.replace(/-/g, ''));
  const r = (k: number) => { const x = Math.sin(seed * 0.0137 + k * 78.233) * 43758.5453; return x - Math.floor(x); };
  const minutes = 380 + Math.round(r(1) * 100);
  const end = base + 7 * HOUR + Math.round(r(2) * 50) * 60;
  const deep = Math.round(minutes * 0.2); const rem = Math.round(minutes * 0.22); const awake = Math.round(r(3) * 18);
  const at = Math.min(base + 21 * HOUR, now);
  const avg = 68 + Math.round(r(5) * 10);
  return {
    day, generated_at: at, received_at: at, has_data: true, steps: 3000 + Math.round(r(4) * 9000),
    heart_rate: { latest: avg + Math.round(r(6) * 8) - 4, latest_at: at, avg, min: avg - 16, max: avg + 45 },
    spo2: { latest: 96 + Math.round(r(7) * 3), latest_at: at },
    sleep: { start: end - (minutes + awake) * 60, end, minutes, stages: { '深睡': deep, '浅睡': minutes - deep - rem, REM: rem, '清醒': awake } },
    exercises: seed % 3 === 0 ? [{ name: '快走（示例）', start: base + 18 * HOUR, end: base + 18 * HOUR + 30 * 60, minutes: 30 }] : [],
  };
}
route('GET', '/api/health/band', ({ query }): WeimianBand => {
  const now = nowSec(); const t0 = today(); const count = Math.max(1, Math.min(35, Number(query.get('days')) || 35));
  const days = Array.from({ length: count }, (_, i) => bandDay(addDays(t0, i - count + 1), now));
  const { day: _day, ...latest } = days[days.length - 1];
  return {
    available: true,
    status: { reported: true, available: true, permission_ready: true, error: '', received_at: latest.received_at, missing_permissions: [] },
    today: t0, last_data_day: t0, stale_days: 0, never_synced: false, latest, days,
  };
});

// ---------- 健康 · 经期 ----------
const periodView = (C: CoupleState): WeimianPeriodDays => ({ today: today(), days: [...C.period].sort() });
function expand(range: WeimianDayRange): string[] {
  if (!isDay(range?.start) || (range.end !== undefined && !isDay(range.end))) fail(400, '日期格式应为 YYYY-MM-DD。');
  const end = range.end ?? range.start;
  if (end < range.start) fail(400, '结束日期不能早于开始日期。');
  if (between(range.start, end) > 14) fail(400, '一次最多标 15 天。');
  const out: string[] = [];
  for (let d = range.start; d <= end; d = addDays(d, 1)) out.push(d);
  return out;
}
route('GET', '/api/health/period', () => write(C => periodView(C)));
route('POST', '/api/health/period/days', ({ body }) => write(C => {
  const mark = Array.isArray(body?.mark) ? body.mark.flatMap(expand) : [];
  const unmark = new Set<string>(Array.isArray(body?.unmark) ? body.unmark.flatMap(expand) : []);
  if (mark.some((d: string) => d > today())) fail(400, '还没到的日子不能标记。');
  C.period = Array.from(new Set([...C.period.filter(d => !unmark.has(d)), ...mark])).sort();
  return periodView(C);
}, '改了经期记录'));
