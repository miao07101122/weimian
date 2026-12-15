/**
 * 游客模式 · 协作室 / Notion / 小金库 / 手机诊断 / 群聊同步 / 导入。
 *
 * 数据挂在 GuestState.extra 上：老的游客数据没有这一块时第一次用到才生成，
 * 和其他游客数据一起存 IndexedDB，刷新保留，「重置示例数据」后重新生成。
 * 所有内容都是虚构示例，不对应任何真实的人、日记或账目。
 */
import { DEMO_AI, dayOf, nowSec, type GuestState } from './seed';
import { GuestHttpError, logActivity, route } from './mockApi';
import { mutateGuest, nextGuestId } from './store';
import type {
  CollaborationMemoryEntry, CollaborationMessage, CollaborationRoom, CollaborationTarget,
  WeimianNotionPage, WeimianTreasuryStatus,
} from '../lib/weimianBackend';

type TreasuryEntry = NonNullable<WeimianTreasuryStatus['entries']>[number];
export type ExtraState = {
  room: { messages: CollaborationMessage[]; memory: CollaborationMemoryEntry[] };
  notion: { diaries: WeimianNotionPage[]; notes: WeimianNotionPage[] };
  treasury: { target: number; entries: TreasuryEntry[] };
};

const OFFLINE = '游客模式没有连接真实服务器，这个功能只在自己部署的后端上可用。';
const fail = (status: number, message: string): never => { throw new GuestHttpError(status, message); };
const HOUR = 3600;
const DAY = 86400;
const TARGETS: CollaborationTarget[] = ['companion', 'codex', 'both'];
const text = (v: unknown, max = 4000) => (typeof v === 'string' ? v.slice(0, max) : '');
const isDay = (v: unknown): v is string => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v);
const r2 = (n: number) => Math.round(n * 100) / 100;

// ---------- 示例数据 ----------
function seedExtra(): ExtraState {
  const now = nowSec();
  let n = 0;
  const msg = (author: CollaborationMessage['author'], target: CollaborationTarget, hoursAgo: number, content: string, status = 'open', metadata: Record<string, unknown> = {}): CollaborationMessage => {
    const at = now - Math.round(hoursAgo * HOUR);
    return { id: `cm-${++n}`, author, target, content, status, metadata, created_at: at, updated_at: at };
  };
  const messages = [
    msg('user', 'both', 50, '这周想把计划本的导出功能做完，你们俩分一下工？（示例）', 'complete'),
    msg('companion', 'both', 49.5, '我来整理需求和文案，顺便提醒你别熬夜（示例）'),
    msg('codex', 'both', 49, '导出接口我来写，先出 CSV，再做 PDF（示例）'),
    msg('user', 'codex', 5, '导出的文件名能带上日期吗？（示例）'),
    msg('codex', 'both', 4.5, '可以，格式定成 plan-YYYY-MM-DD.csv（示例）'),
  ].map(m => (m.author === 'codex' ? { ...m, metadata: { ...m.metadata, agent: 'Codex' } } : m));
  const mem = (hoursAgo: number, content: string, source: CollaborationMemoryEntry['source'], status: CollaborationMemoryEntry['status']): CollaborationMemoryEntry => {
    const at = now - hoursAgo * HOUR;
    return { id: `cmem-${++n}`, content, source, status, created_at: at, updated_at: at };
  };
  const day = (back: number) => dayOf(now - back * DAY);
  const page = (id: string, back: number, title: string, content: string): WeimianNotionPage => ({ id, title, date: day(back), content });
  const tday = (back: number) => day(back);
  return {
    room: {
      messages,
      memory: [
        mem(48, '导出功能：先做 CSV，再做 PDF（示例）', 'codex', 'confirmed'),
        mem(4, '文件名统一带日期（示例）', 'user', 'candidate'),
      ],
    },
    notion: {
      diaries: [
        page('nd-1', 0, '今天的小记（示例）', '上午把单词背完了，下午去图书馆写了两个小时论文。\n\n晚上和朋友吃了一碗面，很满足。'),
        page('nd-2', 2, '下雨天（示例）', '下了一整天雨，在家把房间收拾了一遍，心情也跟着清爽了。'),
        page('nd-3', 6, '周末计划（示例）', '- 洗衣服\n- 看完那部电影\n- 给植物换盆'),
      ],
      notes: [
        page('nn-1', 3, '读书笔记：示例书名', '第三章讲的是习惯的形成：提示、渴望、反应、奖励。'),
        page('nn-2', 9, '论文选题备忘（示例）', '方向 A：城市夜间出行；方向 B：校园共享空间。'),
        page('nn-3', 15, '常用快捷键（示例）', 'Ctrl+K 搜索，Ctrl+Shift+P 命令面板。'),
      ],
    },
    treasury: {
      target: 699,
      entries: [
        { id: 'te-1', kind: 'income', amount: 200, date: tday(40), note: '开个小金库（示例）', actor: 'user', category: '存入' },
        { id: 'te-2', kind: 'income', amount: 66.6, date: tday(20), note: `${DEMO_AI}的打卡奖励（示例）`, actor: 'companion', category: '打卡' },
        { id: 'te-3', kind: 'income', amount: 50, date: tday(8), note: '完成本周计划（示例）', actor: 'companion', category: '任务' },
        { id: 'te-4', kind: 'expense', amount: 32.5, date: tday(5), note: '买了一本书（示例）', actor: 'user', category: '支出' },
        { id: 'te-5', kind: 'income', amount: 20, date: tday(1), note: '早睡打卡（示例）', actor: 'companion', category: '打卡' },
      ],
    },
  };
}

export function extraOf(s: GuestState): ExtraState {
  const x = s as GuestState & { extra?: ExtraState };
  if (!x.extra) x.extra = seedExtra();
  return x.extra;
}
const write = <T>(change: (E: ExtraState, s: GuestState) => T, summary?: string) => mutateGuest(s => {
  const out = change(extraOf(s), s);
  if (summary) logActivity(s, 'guest', summary);
  return out;
});

// ---------- 协作室 ----------
const roomView = (E: ExtraState): CollaborationRoom => ({
  id: 'guest-room', title: '协作室（示例）',
  messages: [...E.room.messages].sort((a, b) => a.created_at - b.created_at),
  memory_entries: [...E.room.memory].sort((a, b) => b.created_at - a.created_at),
  participants: [
    { id: 'user', name: '你', online: true },
    { id: 'companion', name: DEMO_AI, online: true },
    { id: 'codex', name: 'Codex（示例）', online: true },
  ],
});
const findMsg = (E: ExtraState, id: string) => E.room.messages.find(m => m.id === id) || fail(404, '这条消息不存在。');
const cannedReply = (author: 'companion' | 'codex', content: string) => author === 'companion'
  ? `收到～这是游客模式的示例回复，自己部署后我会认真回你。你刚才说的是：「${content.slice(0, 30)}」`
  : '（示例）游客模式没有连接真实的代码助手，这里只演示协作室的消息流程。';

route('GET', '/api/collaboration/room', () => write(E => roomView(E)));
route('POST', '/api/collaboration/room/messages', ({ body }) => write((E, s) => {
  const content = text(body?.content).trim() || fail(400, '写点什么再发送吧。');
  const target: CollaborationTarget = TARGETS.includes(body?.target) ? body.target : 'both';
  const quoted = body?.quoted_message_id ? findMsg(E, String(body.quoted_message_id)).id : null;
  const at = nowSec();
  const sent: CollaborationMessage = { id: nextGuestId(s, 'cm'), author: 'user', target, content, status: 'open', metadata: quoted ? { quoted_message_id: quoted } : {}, created_at: at, updated_at: at };
  E.room.messages.push(sent);
  const replyers: Array<'companion' | 'codex'> = target === 'both' ? ['companion', 'codex'] : [target];
  replyers.forEach((author, i) => E.room.messages.push({
    id: nextGuestId(s, 'cm'), author, target: 'both', content: cannedReply(author, content), status: 'open',
    metadata: { reply_to: sent.id, guest_demo: true, ...(author === 'codex' ? { agent: 'Codex' } : {}) }, created_at: at + i + 1, updated_at: at + i + 1,
  }));
  return sent;
}, '在协作室发了一条消息'));
route('GET', '/api/collaboration/room/search', ({ query }) => write(E => {
  const q = (query.get('q') || '').trim().toLowerCase();
  return { items: q ? E.room.messages.filter(m => m.content.toLowerCase().includes(q)).sort((a, b) => b.created_at - a.created_at) : [] };
}));
route('POST', '/api/collaboration/room/messages/delete-batch', ({ body }) => write(E => {
  const ids = new Set<string>(Array.isArray(body?.message_ids) ? body.message_ids.map(String) : []);
  const before = E.room.messages.length;
  E.room.messages = E.room.messages.filter(m => !ids.has(m.id));
  return { deleted: before - E.room.messages.length };
}));
route('DELETE', '/api/collaboration/room/messages/:id', ({ params: [id] }) => write(E => {
  findMsg(E, id);
  E.room.messages = E.room.messages.filter(m => m.id !== id);
  return { deleted: id };
}));
route('POST', '/api/collaboration/room/messages/:id/complete', ({ params: [id] }) => write(E => {
  const m = findMsg(E, id); m.status = 'complete'; m.updated_at = nowSec();
  return m;
}));
route('POST', '/api/collaboration/room/messages/:id/reply', ({ params: [id], body }) => write((E, s) => {
  const parent = findMsg(E, id);
  const author: CollaborationMessage['author'] = ['companion', 'codex', 'user'].includes(body?.author) ? body.author : 'companion';
  const content = text(body?.content).trim() || fail(400, '回复不能是空的。');
  const at = nowSec();
  const reply: CollaborationMessage = { id: nextGuestId(s, 'cm'), author, target: 'both', content, status: 'open', metadata: { reply_to: parent.id }, created_at: at, updated_at: at };
  E.room.messages.push(reply);
  return reply;
}));
route('GET', '/api/collaboration/room/pending', ({ query }) => write(E => {
  const target = query.get('target');
  return { items: E.room.messages.filter(m => m.author === 'user' && m.status !== 'complete' && (m.target === target || m.target === 'both')) };
}));
route('POST', '/api/collaboration/room/memory', ({ body }) => write((E, s) => {
  const content = text(body?.content, 500).trim() || fail(400, '记忆内容不能是空的。');
  const source: CollaborationMemoryEntry['source'] = ['user', 'companion', 'codex'].includes(body?.source) ? body.source : 'user';
  const at = nowSec();
  const entry: CollaborationMemoryEntry = { id: nextGuestId(s, 'cmem'), content, source, status: 'candidate', created_at: at, updated_at: at };
  E.room.memory.push(entry);
  return entry;
}));
route('PATCH', '/api/collaboration/room/memory/:id', ({ params: [id], body }) => write(E => {
  const entry = E.room.memory.find(m => m.id === id) || fail(404, '这条记忆不存在。');
  if (!['candidate', 'confirmed', 'rejected'].includes(body?.status)) fail(400, '状态只能是待确认、已确认或已拒绝。');
  entry.status = body.status; entry.updated_at = nowSec();
  return entry;
}));

// ---------- Notion ----------
const brief = ({ content: _c, ...item }: WeimianNotionPage) => item;
route('GET', '/api/notion/diaries', () => write(E => ({ items: [...E.notion.diaries].sort((a, b) => b.date.localeCompare(a.date)).map(brief) })));
route('GET', '/api/notion/notes', ({ query }) => write(E => {
  const q = (query.get('query') || '').trim().toLowerCase();
  const hit = (p: WeimianNotionPage) => !q || p.title.toLowerCase().includes(q) || (p.content || '').toLowerCase().includes(q);
  return { items: E.notion.notes.filter(hit).sort((a, b) => b.date.localeCompare(a.date)).map(brief) };
}));
route('GET', '/api/notion/pages/:id', ({ params: [id] }) => write(E => [...E.notion.diaries, ...E.notion.notes].find(p => p.id === id) || fail(404, '这个页面不存在。')));
route('POST', '/api/notion/diaries', ({ body }) => write((E, s) => {
  const title = text(body?.title, 120).trim() || fail(400, '日记要有个标题。');
  const date = isDay(body?.date) ? body.date : dayOf(nowSec());
  const created: WeimianNotionPage = { id: nextGuestId(s, 'nd'), title, date, content: text(body?.content, 20000) };
  E.notion.diaries.push(created);
  return { id: created.id, title, date };
}, '在 Notion 里写了一篇日记（本地示例）'));
route('POST', '/api/notion/test', () => fail(400, OFFLINE));
route('POST', '/api/xhs/test', () => fail(400, OFFLINE));

// ---------- 小金库 ----------
function treasuryView(E: ExtraState): WeimianTreasuryStatus {
  const { entries, target } = E.treasury;
  const t0 = dayOf(nowSec()); const month = t0.slice(0, 7);
  const sum = (list: TreasuryEntry[], kind: TreasuryEntry['kind']) => r2(list.filter(e => e.kind === kind).reduce((a, e) => a + e.amount, 0));
  const income = sum(entries, 'income'); const expense = sum(entries, 'expense');
  const balance = r2(income - expense);
  const inMonth = entries.filter(e => e.date.startsWith(month));
  const onToday = entries.filter(e => e.date === t0 && e.kind === 'income');
  const byCat = (c: string) => r2(onToday.filter(e => e.category === c).reduce((a, e) => a + e.amount, 0));
  const checkin = byCat('打卡');
  return {
    account: { id: 'guest-treasury', name: '小金库（示例）', balance, target, remaining: r2(Math.max(0, target - balance)), progress: r2(Math.min(100, (balance / target) * 100)), hidden: 0, archived: 0 },
    today: { date: t0, checkin_amount: checkin || null, task_amount: byCat('任务'), xhs_amount: 0, penalty_amount: 0, total: r2(onToday.reduce((a, e) => a + e.amount, 0)) },
    recent_events: [...entries].sort((a, b) => b.date.localeCompare(a.date)).slice(0, 10).map(e => ({ event_type: e.category || e.kind, event_date: e.date, amount: e.kind === 'expense' ? -e.amount : e.amount })),
    month: { key: month, income: sum(inMonth, 'income'), expense: sum(inMonth, 'expense') },
    all_time: { income, expense },
    entries: [...entries].sort((a, b) => b.date.localeCompare(a.date)),
  };
}
route('GET', '/api/treasury/status', () => write(E => treasuryView(E)));

// ---------- 手机诊断 ----------
route('GET', '/api/phone/health', () => ({
  fresh: true, health_ready: true, guest_demo: true,
  last_report: `${new Date((nowSec() - 25 * 60) * 1000).toLocaleString('zh-CN', { hour12: false })}（示例）`,
}));

// ---------- 群聊同步：游客模式静默空操作，避免后台同步反复报错 ----------
route('POST', '/api/group-chat/history/sync', ({ body }) => ({ synced: Array.isArray(body?.messages) ? body.messages.length : 0 }));
route('POST', '/api/group-chat/groups/sync', ({ body }) => ({ synced: Array.isArray(body?.groups) ? body.groups.length : 0 }));
route('GET', '/api/group-chat/outbox', () => ({ items: [] }));
route('POST', '/api/group-chat/outbox/:id/ack', ({ params: [id] }) => ({ acknowledged: Number(id) || 0 }));

// ---------- 导入：要上传文件到服务器解析，游客模式明确不支持 ----------
route('POST', '/api/imports/arcade/preview', () => fail(400, OFFLINE));
route('POST', '/api/imports/arcade/:id/commit', () => fail(400, OFFLINE));
route('POST', '/api/imports/backup/upload', () => fail(400, OFFLINE));
