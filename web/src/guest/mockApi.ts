/**
 * 游客模式的本地模拟层：接管 fetch 里的 /api/* 请求，用浏览器本地的游客数据回答。
 * 请求不会发到网络上，所以纯静态部署（GitHub Pages）也能完整使用，base 路径也不影响。
 *
 * 聊天相关的接口（对话、消息、流式回复）在 chatMock.ts 里用 route() 注册。
 */
import { dayOf, nowSec, type GuestState } from './seed';
import { guestState, mutateGuest, nextGuestId } from './store';
import type { VocabWord } from '../lib/studyBackend';

export class GuestHttpError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

export type GuestCtx = {
  method: string;
  url: URL;
  query: URLSearchParams;
  body: any;
  form: FormData | null;
  params: string[];
  signal?: AbortSignal | null;
};
type Handler = (ctx: GuestCtx) => unknown | Promise<unknown>;
const routes: Array<{ method: string; pattern: RegExp; handler: Handler }> = [];

/** 注册一条接口，路径里的 :name 匹配一段，按注册顺序匹配。 */
export function route(method: string, path: string, handler: Handler): void {
  routes.push({ method, pattern: new RegExp(`^${path.replace(/:[a-z_]+/g, '([^/]+)')}$`), handler });
}

export const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
const fail = (status: number, message: string): never => { throw new GuestHttpError(status, message); };
const OFFLINE = '游客模式没有连接真实服务器，这个功能只在自己部署的后端上可用。';
const DAY = 86400;

export async function blobToDataUrl(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:${blob.type || 'application/octet-stream'};base64,${btoa(text)}`;
}
const textToBase64 = (value: string) => { const bytes = new TextEncoder().encode(value); let s = ''; bytes.forEach(b => { s += String.fromCharCode(b); }); return btoa(s); };

/** 往活动记录里加一条（访客自己的操作也会出现在「活动记录」里）。 */
export function logActivity(draft: GuestState, kind: string, summary: string, actor: 'user' | 'companion' | 'system' = 'user'): void {
  const id = draft.activities.reduce((max, item) => Math.max(max, item.id), 0) + 1;
  draft.activities.unshift({ id, kind, summary, status: 'ok', actor, created_at: nowSec() });
  draft.activities = draft.activities.slice(0, 200);
}

// ---------- 登录、人设、首页 ----------
const guestAuth = () => ({ authenticated: true, username: 'guest', csrf_token: 'guest', expires_at: nowSec() + 365 * DAY });
route('GET', '/api/auth/me', guestAuth);
route('POST', '/api/auth/login', guestAuth);
route('POST', '/api/auth/logout', () => ({ ok: true }));
route('POST', '/api/auth/password', () => fail(400, '游客模式没有账号密码。'));

route('GET', '/api/app/companion-profile', async () => (await guestState()).profile);
route('PUT', '/api/app/companion-profile', ({ body }) => mutateGuest(s => {
  s.profile = { ...s.profile, name: String(body?.name ?? s.profile.name), persona: String(body?.persona ?? s.profile.persona), user_name: String(body?.user_name ?? s.profile.user_name ?? '') };
  logActivity(s, 'settings', '改了人设');
  return { ok: true };
}));
route('POST', '/api/app/companion-avatar', async ({ form }) => {
  const file = form?.get('avatar');
  if (!(file instanceof Blob)) fail(400, '没有收到头像图片。');
  const url = await blobToDataUrl(file as Blob);
  return mutateGuest(s => { s.profile.avatar_url = url; return { ok: true, avatar_url: url }; });
});
// 便利贴（含历史、写入）在 coupleMock.ts 里注册。
route('GET', '/api/app/overview', async () => {
  const s = await guestState();
  const today = dayOf(nowSec());
  const pending = s.plans.filter(p => p.status === 'pending' && (p.scope !== 'daily' || p.period === today)).length;
  return { available: true, lines: [`游客模式 · 数据只存在这台设备的浏览器里`, `今天还有 ${pending} 条计划没做完`, `词库共 ${s.vocab.words.length} 个词`] };
});

// ---------- 表情包 ----------
route('GET', '/api/app/stickers', async () => ({ items: (await guestState()).stickers }));
route('PUT', '/api/app/stickers', ({ body }) => mutateGuest(s => {
  if (Array.isArray(body)) s.stickers = body.map((item: any) => ({ id: String(item.id), name: String(item.name || ''), url: String(item.url || ''), description: String(item.description || '') }));
  return { items: s.stickers };
}));
route('POST', '/api/app/stickers/upload', async ({ form }) => {
  const file = form?.get('file');
  if (!(file instanceof Blob)) fail(400, '没有收到图片。');
  if (!/^image\/(png|jpeg|gif|webp)$/.test((file as Blob).type)) fail(400, '只支持 PNG/JPEG/GIF/WebP。');
  if ((file as Blob).size > 2 * 1024 * 1024) fail(400, '图片不能超过 2MB。');
  const url = await blobToDataUrl(file as Blob);
  return mutateGuest(s => {
    let name = String(form!.get('name') || '表情').trim() || '表情';
    const base = name; let n = 2;
    while (s.stickers.some(item => item.name === name)) name = `${base}-${n++}`;
    const item = { id: nextGuestId(s, 'stk'), name, url, description: String(form!.get('description') || '') };
    s.stickers.push(item);
    return { item, items: s.stickers };
  });
});
route('PATCH', '/api/app/stickers/:id', ({ params: [id], body }) => mutateGuest(s => {
  const item = s.stickers.find(x => x.id === id) || fail(404, '表情包不存在。');
  if (typeof body?.name === 'string') item.name = body.name;
  if (typeof body?.description === 'string') item.description = body.description;
  return { item, items: s.stickers };
}));
route('DELETE', '/api/app/stickers/:id', ({ params: [id] }) => mutateGuest(s => { s.stickers = s.stickers.filter(x => x.id !== id); return { items: s.stickers }; }));

// ---------- 截图相册 ----------
const names = (s: GuestState) => ({ companion: s.profile.name, user: s.profile.user_name || '我' });
route('GET', '/api/quotes', async ({ query }) => {
  const s = await guestState();
  const q = (query.get('q') || '').trim();
  const items = s.quotes
    .filter(item => !q || item.title.includes(q) || (item.messages || []).some(m => (m.content || '').includes(q)))
    .sort((a, b) => b.created_at - a.created_at)
    .map(({ messages: _messages, ...rest }) => rest);
  return { items, names: names(s) };
});
route('GET', '/api/quotes/:id', async ({ params: [id] }) => {
  const s = await guestState();
  const quote = s.quotes.find(item => item.id === id) || fail(404, '这张截图不存在。');
  return { ...quote, names: names(s) };
});
route('DELETE', '/api/quotes/:id', ({ params: [id] }) => mutateGuest(s => { s.quotes = s.quotes.filter(item => item.id !== id); logActivity(s, 'chat', '删了一张截图'); }));

// ---------- 活动记录、计划本 ----------
route('GET', '/api/activities', async () => ({ items: [...(await guestState()).activities].sort((a, b) => b.created_at - a.created_at) }));
route('GET', '/api/activities/plan-book', async ({ query }) => {
  const s = await guestState();
  const day = query.get('day') || dayOf(nowSec());
  const items = s.plans.filter(p => p.scope === 'daily' ? p.period === day : p.scope === 'monthly' ? p.period === day.slice(0, 7) : p.scope === 'yearly' ? p.period === day.slice(0, 4) : true);
  // 页面文案是「已读完 N 条昨日聊天」，所以数前一天的消息。
  const messages = Object.values(s.messages).flat().filter(m => dayOf(m.created_at + 86400) === day).length;
  return { day, items, daily: { status: 'ready', message_count: messages, plan: { notes: '这是游客模式的示例复盘。在聊天里说「加个计划：……」就能往今天的计划本里加一条。' } } };
});

// ---------- 设置、状态 ----------
route('GET', '/api/settings', async () => (await guestState()).settings);
route('PUT', '/api/settings', ({ body }) => mutateGuest(s => {
  const next = { ...s.settings, ...(body || {}) };
  // 游客模式不保存任何密钥，只记一下「填过」。
  for (const key of Object.keys(next)) {
    if (/_api_key$/.test(key)) { if (next[key]) next[`${key}_configured`] = true; delete next[key]; }
  }
  next.tools = s.settings.tools;
  s.settings = next as GuestState['settings'];
  logActivity(s, 'settings', '改了服务器设置');
  return { ok: true };
}));
route('PUT', '/api/tools/:name/permission', ({ params: [name], body }) => mutateGuest(s => {
  const tool = s.settings.tools.find(t => t.name === name) || fail(404, '没有这个工具。');
  if (!['auto', 'confirm', 'deny'].includes(body?.permission)) fail(400, '权限只能是 auto / confirm / deny。');
  tool.permission = body.permission;
  return { ok: true };
}));
route('GET', '/api/models', async () => ({ items: [(await guestState()).settings.default_model] }));
route('POST', '/api/provider/models', () => ({ items: ['demo-local-model'], all_count: 1 }));
route('GET', '/api/status', () => ({
  service: { ok: true, version: 'guest', started_at: nowSec() },
  gateway: { ok: false },
  autonomy: { enabled: false, label: '游客模式不运行自由活动' },
  code_execution: { enabled: false, label: '游客模式不可用' },
  mcp: { connected: 0, label: '游客模式不连接 MCP' },
  jobs: {},
}));
// 设置页分别读 r.result（聊天、视觉）和 r.location（天气），字段要对上，否则会显示 undefined。
const DEMO_TEST = '游客模式演示，没有真的连外部服务';
route('POST', '/api/chat/test', () => ({ ok: true, demo: true, result: DEMO_TEST, message: DEMO_TEST }));
route('POST', '/api/vision/test', () => ({ ok: true, demo: true, result: DEMO_TEST, message: DEMO_TEST }));
route('POST', '/api/weather/test', ({ body }) => ({ ok: true, demo: true, location: `${String(body?.location || '示例城市')}（${DEMO_TEST}）`, message: DEMO_TEST }));
route('POST', '/api/backup/cloud/run', async () => {
  const size = JSON.stringify(await guestState()).length;
  return { ok: true, filename: 'guest-demo-backup.json', size, completed_at: nowSec() };
});
route('GET', '/api/mcp', () => ({ items: [] }));
for (const method of ['POST', 'PATCH', 'DELETE']) route(method, method === 'POST' ? '/api/mcp(?:/test)?' : '/api/mcp/:id', () => fail(400, OFFLINE));
route('POST', '/api/minimax/speech', () => fail(400, OFFLINE));
route('GET', '/api/code-tasks', () => ({ items: [], enabled: false, limits: { request_timeout: 120, task_timeout: 900, task_requests: 30 }, daily_budget: 0 }));
route('GET', '/api/code-tasks/reviews', () => ({ items: [] }));
route('PUT', '/api/code-tasks/limits', () => ({ ok: true }));
route('POST', '/api/code-tasks/:id/control', () => fail(400, OFFLINE));

// ---------- 工作区文件、附件 ----------
route('GET', '/api/workspace/files', async () => ({ items: (await guestState()).files.map(f => ({ path: f.path, size: new TextEncoder().encode(f.content).length })) }));
const findFile = (s: GuestState, path: string | null) => s.files.find(f => f.path === path) || fail(404, '文件不存在。');
route('GET', '/api/workspace/file', async ({ query }) => { const f = findFile(await guestState(), query.get('path')); return { path: f.path, content: f.content }; });
route('GET', '/api/workspace/file-binary', async ({ query }) => {
  const f = findFile(await guestState(), query.get('path'));
  return { content_base64: textToBase64(f.content), media_type: 'text/markdown', size: new TextEncoder().encode(f.content).length };
});
route('DELETE', '/api/workspace/file', ({ query }) => mutateGuest(s => { const path = query.get('path'); findFile(s, path); s.files = s.files.filter(f => f.path !== path); return { path, deleted: true }; }));
route('POST', '/api/attachments', async ({ form }) => {
  const file = form?.get('file');
  if (!(file instanceof Blob)) fail(400, '没有收到文件。');
  if ((file as Blob).size > 5 * 1024 * 1024) fail(400, '游客模式附件不能超过 5MB。');
  const url = await blobToDataUrl(file as Blob);
  return mutateGuest(s => ({ id: nextGuestId(s, 'att'), name: (file as File).name || '附件', media_type: (file as Blob).type, size: (file as Blob).size, sha256: '', url }));
});

// ---------- 学习：背单词 ----------
const INTERVAL_DAYS = [0, 1, 2, 4, 7, 15, 30];
const statusOf = (box: number): VocabWord['status'] => box <= 0 ? 'new' : box <= 2 ? 'learning' : box <= 4 ? 'familiar' : 'mastered';
const endOfToday = () => { const d = new Date(); d.setHours(24, 0, 0, 0); return Math.floor(d.getTime() / 1000); };
function vocabStats(s: GuestState) {
  const words = s.vocab.words;
  const today = dayOf(nowSec());
  const todayLog = s.vocab.log.filter(l => l.day === today);
  const count = (status: VocabWord['status']) => words.filter(w => w.status === status).length;
  return {
    total: words.length, new: count('new'), learning: count('learning'), familiar: count('familiar'), mastered: count('mastered'),
    due_today: words.filter(w => w.box > 0 && w.due_at <= endOfToday()).length,
    reviewed_today: todayLog.length,
    today: { know: todayLog.filter(l => l.grade === 'know').length, fuzzy: todayLog.filter(l => l.grade === 'fuzzy').length, forgot: todayLog.filter(l => l.grade === 'forgot').length },
  };
}
route('GET', '/api/vocab/today', async ({ query }) => {
  const s = await guestState();
  const now = nowSec(); const day = dayOf(now);
  const words = s.vocab.words;
  const introducedToday = words.filter(w => w.introduced_on === day).length;
  const room = Math.max(0, s.vocab.new_per_day - introducedToday) + Math.max(0, Number(query.get('extra_new') || 0));
  const exam = s.vocab.exam_date && s.vocab.exam_date >= day ? s.vocab.exam_date : '';
  return {
    day,
    due: words.filter(w => w.box > 0 && w.due_at <= now).sort((a, b) => a.due_at - b.due_at),
    new: words.filter(w => w.box === 0 && !w.introduced_on).slice(0, room),
    ahead: exam ? words.filter(w => w.box > 0 && w.due_at > now && dayOf(w.due_at) > exam).sort((a, b) => b.lapses - a.lapses) : [],
    exam_date: exam,
    introduced_today: introducedToday, new_per_day: s.vocab.new_per_day, stats: vocabStats(s),
  };
});
route('POST', '/api/vocab/review', ({ body }) => mutateGuest(s => {
  const word = s.vocab.words.find(w => w.id === body?.id) || fail(404, '这个词不在词库里。');
  const grade = body.grade as 'know' | 'fuzzy' | 'forgot';
  if (!['know', 'fuzzy', 'forgot'].includes(grade)) fail(400, '评分只能是 know / fuzzy / forgot。');
  const now = nowSec();
  s.vocab.log.push({ id: nextGuestId(s, 'vl'), word_id: word.id, grade, day: dayOf(now), at: now, before: { ...word } });
  word.box = grade === 'know' ? Math.min(6, word.box + 1) : grade === 'fuzzy' ? Math.max(1, word.box) : 1;
  if (grade === 'forgot') word.lapses += 1;
  word.reviews += 1;
  if (grade === 'know') word.correct += 1;
  word.introduced_on = word.introduced_on || dayOf(now);
  word.last_reviewed_at = now;
  word.due_at = grade === 'forgot' ? now + 600 : now + INTERVAL_DAYS[word.box] * DAY;
  word.status = statusOf(word.box);
  return { word, grade, next_due_at: word.due_at };
}));
route('POST', '/api/vocab/undo', () => mutateGuest(s => {
  const last = s.vocab.log[s.vocab.log.length - 1];
  if (!last || last.day !== dayOf(nowSec())) fail(400, '今天没有可以撤销的评分。');
  s.vocab.log.pop();
  const index = s.vocab.words.findIndex(w => w.id === last.word_id);
  if (index >= 0) s.vocab.words[index] = last.before;
  return { word: last.before };
}));
route('GET', '/api/vocab/words', async ({ query }) => {
  const s = await guestState();
  const q = (query.get('q') || '').trim().toLowerCase();
  const status = query.get('status') || ''; const kind = query.get('kind') || '';
  const all = s.vocab.words.filter(w => (!q || w.word.toLowerCase().includes(q) || w.meaning.includes(q)) && (!status || w.status === status) && (!kind || (w.kind || 'word') === kind));
  const offset = Number(query.get('offset') || 0); const limit = Number(query.get('limit') || 50);
  return { total: all.length, items: all.slice(offset, offset + limit) };
});
route('POST', '/api/vocab/words', ({ body }) => mutateGuest(s => {
  const inputs: Array<{ word: string; meaning: string; source?: string; example?: string }> = [];
  const invalid: string[] = [];
  if (Array.isArray(body?.items)) inputs.push(...body.items);
  if (typeof body?.text === 'string') {
    let source = '';
    for (const raw of body.text.split('\n')) {
      const line = raw.trim();
      if (!line) continue;
      if (line.startsWith('## ')) { source = line.slice(3).trim(); continue; }
      const m = line.match(/^(.+?)\s*[（(](.+)[)）]\s*$/);
      if (m) inputs.push({ word: m[1].trim(), meaning: m[2].trim(), source }); else invalid.push(line);
    }
  }
  const added: string[] = []; const existing: { word: string; meaning: string }[] = [];
  for (const item of inputs) {
    const word = String(item.word || '').trim(); const meaning = String(item.meaning || '').trim();
    if (!word || !meaning) { invalid.push(word || meaning); continue; }
    const found = s.vocab.words.find(w => w.word.toLowerCase() === word.toLowerCase());
    if (found) { existing.push({ word: found.word, meaning: found.meaning }); continue; }
    const kind = /[.!?]$/.test(word) || word.split(' ').length > 5 ? 'sentence' : word.includes(' ') ? 'phrase' : 'word';
    s.vocab.words.push({ id: nextGuestId(s, 'w'), word, meaning, kind, source: item.source || '', example: item.example || '', added_by: 'user', box: 0, due_at: 0, reviews: 0, correct: 0, lapses: 0, introduced_on: null, last_reviewed_at: null, status: 'new' });
    added.push(word);
  }
  if (added.length) logActivity(s, 'tool', `词库加了 ${added.length} 个词`);
  return { added, existing, invalid, total: s.vocab.words.length };
}));
route('PATCH', '/api/vocab/words/:id', ({ params: [id], body }) => mutateGuest(s => {
  const word = s.vocab.words.find(w => w.id === id) || fail(404, '这个词不在词库里。');
  for (const key of ['meaning', 'source', 'example'] as const) if (typeof body?.[key] === 'string') word[key] = body[key];
  return word;
}));
route('DELETE', '/api/vocab/words/:id', ({ params: [id] }) => mutateGuest(s => { s.vocab.words = s.vocab.words.filter(w => w.id !== id); return { ok: true }; }));
route('POST', '/api/vocab/settings', ({ body }) => mutateGuest(s => {
  if (body && 'new_per_day' in body) { s.vocab.new_per_day = Math.max(0, Math.min(200, Math.round(Number(body.new_per_day) || 0))); return { new_per_day: s.vocab.new_per_day }; }
  if (body && 'exam_date' in body) {
    const value = String(body.exam_date || '');
    if (value && !/^\d{4}-\d{2}-\d{2}$/.test(value)) fail(400, '考试日格式应为 YYYY-MM-DD。');
    s.vocab.exam_date = value; return { exam_date: value };
  }
  return fail(400, '没有要改的设置。');
}));
route('GET', '/api/vocab/stats', async ({ query }) => {
  const s = await guestState();
  const now = nowSec(); const n = Math.max(1, Math.min(90, Number(query.get('days') || 14)));
  const days = Array.from({ length: n }, (_, i) => {
    const day = dayOf(now - (n - 1 - i) * DAY); const logs = s.vocab.log.filter(l => l.day === day);
    return { day, know: logs.filter(l => l.grade === 'know').length, fuzzy: logs.filter(l => l.grade === 'fuzzy').length, forgot: logs.filter(l => l.grade === 'forgot').length, new: s.vocab.words.filter(w => w.introduced_on === day).length };
  });
  const active = new Set(s.vocab.log.map(l => l.day));
  let streak = 0; let back = active.has(dayOf(now)) ? 0 : 1;
  while (active.has(dayOf(now - back * DAY))) { streak += 1; back += 1; }
  const upcoming = Array.from({ length: 7 }, (_, i) => { const day = dayOf(now + (i + 1) * DAY); return { day, count: s.vocab.words.filter(w => w.box > 0 && dayOf(w.due_at) === day).length }; });
  return { days, streak, upcoming, stats: vocabStats(s) };
});

// ---------- 学习：课程表 / 暂停App（在 studyMock.ts 里注册） ----------

/** 处理一个请求；不是 /api/* 时返回 null，交给真正的 fetch。 */
export async function handleGuestRequest(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response | null> {
  const isRequest = typeof Request !== 'undefined' && input instanceof Request;
  const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : (input as Request).url;
  let url: URL;
  try { url = new URL(raw, typeof window !== 'undefined' ? window.location.href : 'http://guest.local/'); } catch { return null; }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
  // 只接管同源请求：访客自己配置的模型接口（可能也带 /api/）必须原样发出去。
  if (typeof window !== 'undefined' && url.origin !== window.location.origin) return null;
  const at = url.pathname.indexOf('/api/');
  if (at < 0) return null;
  const path = url.pathname.slice(at);
  const method = (init.method || (isRequest ? (input as Request).method : 'GET')).toUpperCase();
  let body: any = null; let form: FormData | null = null;
  if (typeof FormData !== 'undefined' && init.body instanceof FormData) form = init.body;
  else if (typeof init.body === 'string' && init.body) { try { body = JSON.parse(init.body); } catch { body = init.body; } }
  for (const r of routes) {
    if (r.method !== method) continue;
    const m = path.match(r.pattern);
    if (!m) continue;
    const ctx: GuestCtx = { method, url, query: url.searchParams, body, form, params: m.slice(1).map(decodeURIComponent), signal: init.signal };
    try {
      const out = await r.handler(ctx);
      if (out instanceof Response) return out;
      return out === undefined ? new Response(null, { status: 204 }) : json(out);
    } catch (error) {
      if (error instanceof GuestHttpError) return json({ detail: error.message }, error.status);
      console.error('游客模式接口出错', path, error);
      return json({ detail: '游客模式本地数据出错了，可以在设置里「重置示例数据」。' }, 500);
    }
  }
  return json({ detail: OFFLINE }, 404);
}

/** 把全局 fetch 换成先问本地模拟层；重复调用只装一次。 */
export function installGuestFetch(target: { fetch: typeof fetch } = globalThis): void {
  if ((target.fetch as unknown as { __weimianGuest?: boolean }).__weimianGuest) return;
  const original = target.fetch.bind(target);
  const wrapped = async (input: RequestInfo | URL, init?: RequestInit) => (await handleGuestRequest(input, init)) ?? original(input, init);
  (wrapped as unknown as { __weimianGuest: boolean }).__weimianGuest = true;
  // 留一份原生 fetch，模型直连（modelLink.ts）用它，彻底绕开本地模拟层。
  (wrapped as unknown as { __weimianOriginal: typeof fetch }).__weimianOriginal = original;
  target.fetch = wrapped as typeof fetch;
}
