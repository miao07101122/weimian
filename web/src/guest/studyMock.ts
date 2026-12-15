/**
 * 游客模式：学习 App 里的课程表和暂停App。
 * 暂停App 在游客模式下只是本地模拟（没有真的手机），状态会按时间自动结束。
 */
import { dayOf, nowSec, type GuestState } from './seed';
import { guestState, mutateGuest, nextGuestId } from './store';
import { GuestHttpError, logActivity, route } from './mockApi';
import type { Course, PauseItem } from '../lib/studyBackend';

const fail = (status: number, message: string): never => { throw new GuestHttpError(status, message); };
const WEEKDAY_NAMES = ['', '周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const pad = (n: number) => String(n).padStart(2, '0');
/** 1=周一 … 7=周日，和 StudySchedule.tsx 一致。 */
const weekdayOf = (d: Date) => ((d.getDay() + 6) % 7) + 1;
const clockOf = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

const byStart = (a: Course, b: Course) => a.start.localeCompare(b.start);
const overlapsWith = (s: GuestState, c: Pick<Course, 'id' | 'weekday' | 'start' | 'end'>) =>
  s.courses.filter(o => o.id !== c.id && o.weekday === c.weekday && o.start < c.end && c.start < o.end).map(o => o.name);

function validate(input: any, base?: Course): { ok: Omit<Course, 'id' | 'added_by'> } | { reason: string } {
  const name = String(input?.name ?? base?.name ?? '').trim();
  const weekday = Number(input?.weekday ?? base?.weekday);
  const start = String(input?.start ?? base?.start ?? '');
  const end = String(input?.end ?? base?.end ?? '');
  if (!name) return { reason: '课程名不能为空' };
  if (!(weekday >= 1 && weekday <= 7)) return { reason: '星期只能是 1~7' };
  if (!TIME.test(start) || !TIME.test(end)) return { reason: '时间格式应为 HH:MM' };
  if (start >= end) return { reason: '下课时间要晚于上课时间' };
  return { ok: {
    name, weekday, weekday_name: WEEKDAY_NAMES[weekday], start, end,
    room: String(input?.room ?? base?.room ?? '').trim(),
    teacher: String(input?.teacher ?? base?.teacher ?? '').trim(),
    note: String(input?.note ?? base?.note ?? '').trim(),
  } };
}

route('GET', '/api/study/schedule', async () => {
  const s = await guestState();
  const now = new Date();
  const weekday = weekdayOf(now);
  const clock = clockOf(now);
  const courses = [...s.courses].sort((a, b) => a.weekday - b.weekday || byStart(a, b));
  const today = courses.filter(c => c.weekday === weekday);
  const tomorrow = courses.filter(c => c.weekday === (weekday % 7) + 1);
  return {
    courses, day: dayOf(nowSec()), clock, weekday, weekday_name: WEEKDAY_NAMES[weekday],
    today, tomorrow,
    next: today.find(c => c.start > clock) || null,
    in_class: today.some(c => c.start <= clock && clock < c.end),
  };
});
route('POST', '/api/study/schedule', ({ body }) => mutateGuest(s => {
  const checked = validate(body);
  if ('reason' in checked) return { added: [], invalid: [{ name: String(body?.name || ''), reason: checked.reason }], overlaps: [] };
  const course: Course = { id: nextGuestId(s, 'course'), added_by: 'user', ...checked.ok };
  const clash = overlapsWith(s, course);
  s.courses.push(course);
  logActivity(s, 'tool', `课程表加了「${course.name}」`);
  return { added: [course], invalid: [], overlaps: clash.length ? [{ name: course.name, with: clash }] : [] };
}));
route('PATCH', '/api/study/schedule/:id', ({ params: [id], body }) => mutateGuest(s => {
  const index = s.courses.findIndex(c => c.id === id);
  if (index < 0) fail(404, '这门课不在课程表里。');
  const checked = validate(body, s.courses[index]);
  if ('reason' in checked) fail(400, checked.reason);
  const course: Course = { ...s.courses[index], ...(checked as { ok: Omit<Course, 'id' | 'added_by'> }).ok };
  s.courses[index] = course;
  return { ...course, overlaps: overlapsWith(s, course) };
}));
route('DELETE', '/api/study/schedule/:id', ({ params: [id] }) => mutateGuest(s => {
  if (!s.courses.some(c => c.id === id)) fail(404, '这门课不在课程表里。');
  s.courses = s.courses.filter(c => c.id !== id);
  return { ok: true };
}));

// ---------- 暂停App（本地模拟） ----------
const DEMO_APPS = ['短视频', '社交', '游戏', '购物'];
const MIN_MINUTES = 5, MAX_MINUTES = 240, MAX_ACTIVE = 3, MESSAGE_LIMIT = 60;

/** 到点的暂停自动结束，并刷新剩余分钟。 */
function settle(s: GuestState): void {
  const now = nowSec();
  for (const p of s.pauses) {
    if (p.state === 'active' && p.until && p.until <= now) { p.state = 'ended'; p.status_text = '已结束'; p.minutes_left = null; }
    else if (p.state === 'active' && p.until) p.minutes_left = Math.max(0, Math.ceil((p.until - now) / 60));
  }
}

route('GET', '/api/phone-pauses', () => mutateGuest(s => {
  settle(s);
  const active = s.pauses.filter(p => p.state === 'active');
  const recent = s.pauses.filter(p => p.state !== 'active').sort((a, b) => (b.started_at || 0) - (a.started_at || 0)).slice(0, 10);
  return {
    now: nowSec(),
    phone: { state: 'unknown', last_report: '游客模式没有连接手机，暂停只在页面上模拟', stale: true },
    active, recent,
    apps: DEMO_APPS.map(label => ({ label, minutes: active.find(p => p.label === label)?.minutes_left ?? null })),
    limits: { min_minutes: MIN_MINUTES, max_minutes: MAX_MINUTES, max_active: MAX_ACTIVE, message_limit: MESSAGE_LIMIT },
  };
}));
route('POST', '/api/phone-pauses', ({ body }) => mutateGuest(s => {
  settle(s);
  const app = String(body?.app || '').trim();
  const minutes = Math.round(Number(body?.minutes));
  const message = String(body?.message || '').trim();
  if (!app) fail(400, '要暂停哪个 App？');
  if (!(minutes >= MIN_MINUTES && minutes <= MAX_MINUTES)) fail(400, `时长要在 ${MIN_MINUTES}~${MAX_MINUTES} 分钟之间。`);
  if (message.length > MESSAGE_LIMIT) fail(400, `留言最多 ${MESSAGE_LIMIT} 个字。`);
  if (s.pauses.filter(p => p.state === 'active').length >= MAX_ACTIVE) fail(400, `最多同时暂停 ${MAX_ACTIVE} 个 App。`);
  if (s.pauses.some(p => p.state === 'active' && p.label === app)) fail(400, `「${app}」已经在暂停中。`);
  const now = nowSec();
  const item: PauseItem = {
    id: nextGuestId(s, 'pause'), label: app, state: 'active', status_text: '暂停中（游客模式模拟）',
    started_at: now, until: now + minutes * 60, minutes_left: minutes, opened: 0, emergency_used: false,
    set_by: 'user', message,
  };
  s.pauses.unshift(item);
  s.pauses = s.pauses.slice(0, 30);
  logActivity(s, 'tool', `暂停「${app}」${minutes} 分钟（模拟）`);
  return { id: item.id, label: app, minutes, until: item.until!, stale: true };
}));
route('POST', '/api/phone-pauses/:id/resume', ({ params: [id] }) => mutateGuest(s => {
  const item = s.pauses.find(p => p.id === id) || fail(404, '没有这条暂停。');
  if (item.state !== 'active') return { ok: false, message: '这条暂停已经结束了。' };
  item.state = 'resumed'; item.status_text = '已提前恢复'; item.minutes_left = null; item.until = nowSec();
  logActivity(s, 'tool', `提前恢复了「${item.label}」`);
  return { ok: true, message: `「${item.label}」已恢复（模拟）。` };
}));
