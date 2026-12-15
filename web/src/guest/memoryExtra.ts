/**
 * 游客模式完整记忆页的本地数据层（对齐服务端 /memory/ 的 8 组标签）。
 *
 * - 记忆本身仍放在游客数据（store.ts 的 GuestState.memories）里，聊天会用到；
 * - 记忆页额外的数据（修改历史、待审稿、召回记录、重复、线索、认知、成长、回头想、
 *   模型清单与任务模型、本地备份）存在 localStorage 的单独键里，刷新保留；
 * - 全部是虚构示例，游客模式不连任何服务器，也不连真实模型渠道。
 *
 * 安全约定：渠道 key 只存这台设备，界面只显示打码形式；导出和备份都不带 key。
 */
import { dayOf, nowSec, DEMO_AI, DEMO_USER, type GuestMemory } from './seed';
import { guestState, mutateGuest, nextGuestId, resetGuestData } from './store';

export const EXTRA_VERSION = 1;
export const EXPORT_FORMAT = 'weimian-guest-memory';
const LS_KEY = 'weimian-guest-memory-extra';
const HOUR = 3600;
const DAY = 24 * HOUR;

export type Protocol = 'openai' | 'anthropic';
export type GatewayModel = {
  name: string; protocol: Protocol; base_url: string; model: string;
  api_key?: string; api_key_env?: string; prompt_cache: '' | 'explicit'; custom: boolean;
};
export type TaskKey = 'chat' | 'organize' | 'scene_evidence' | 'portrait' | 'anti_retreat' | 'reflect';
export type TaskSlot = TaskKey | 'fallback';
export const TASKS: Array<{ task: TaskKey; label: string; note: string; defaultOff?: boolean }> = [
  { task: 'chat', label: '聊天（默认）', note: '聊天回复和没单独选模型的后台项都用它' },
  { task: 'organize', label: '后台整理', note: '把最近的聊天切段整理成记忆稿，进「待处理」' },
  { task: 'scene_evidence', label: '原话回填', note: '给旧记忆补上来自哪句聊天的原话' },
  { task: 'portrait', label: '认知', note: '按新记忆更新三份认知' },
  { task: 'anti_retreat', label: '防撤退提醒', note: '每轮回复后判断要不要提醒他别往后缩' },
  { task: 'reflect', label: '回头想一遍', note: '每天看几条很久没碰的旧记忆还成不成立（默认停用）', defaultOff: true },
];
export const OFF = 'off';

export type Snapshot = { title: string; body: string };
export type HistoryEntry = { id: string; memory_id: string; at: number; actor: 'page' | 'assistant' | 'organize' | 'reflect'; before: Snapshot; after: Snapshot; note: string };
export type Draft = { id: string; title: string; body: string; kind: GuestMemory['kind']; evidence: string[]; status: 'pending' | 'done' | 'rejected'; source: string; at: number };
export type OrganizeRun = { id: string; at: number; mode: 'model' | 'rule'; added: number; skipped: number; note: string };
export type Candidate = { memory_id: string; title: string; score: number; why: string; result: '带了' | '刚带过' | '没过门槛' | '过了门槛但只带前两条' | '别主动想起' };
export type RecallEntry = { id: string; at: number; query: string; status: 'matched' | 'missed' | 'skipped'; summary: string; selected: string[]; candidates: Candidate[] };
export type Thread = { id: string; name: string; note: string; memory_ids: string[] };
export type Portrait = { scope: 'self' | 'user' | 'relation'; title: string; body: string; updated_at: number };
export type DuplicatePair = { id: string; a: string; b: string; similarity: number; status: 'open' | 'merged' | 'ignored' };
export type GrowthEntry = { id: string; date: string; stage: string; title: string; body: string };
export type Reflection = { id: string; at: number; memory_id: string; title: string; change: string; reason: string; undone: boolean };
export type TimelineEvent = { id: string; date: string; title: string; body: string };
export type Backup = { id: string; at: number; label: string; memories: GuestMemory[]; extra: ExtraCore };

export type MemoryExtra = {
  version: number; seq: number;
  history: HistoryEntry[]; drafts: Draft[]; organizeRuns: OrganizeRun[];
  recall: RecallEntry[]; delivered: string[];
  threads: Thread[]; portraits: Portrait[]; duplicates: DuplicatePair[];
  growth: GrowthEntry[]; reflections: Reflection[]; events: TimelineEvent[];
  models: GatewayModel[]; tasks: Partial<Record<TaskSlot, string>>;
  backups: Backup[];
};
/** 导出、备份带的部分：不含备份本身，模型不含 key。 */
export type ExtraCore = Omit<MemoryExtra, 'backups' | 'version' | 'seq'>;

// ---------- 示例数据 ----------

export function createExtraSeed(now = nowSec()): MemoryExtra {
  const t = (hoursAgo: number) => now - Math.round(hoursAgo * HOUR);
  return {
    version: EXTRA_VERSION, seq: 100,
    history: [
      { id: 'his-1', memory_id: 'mem-2', at: t(25), actor: 'assistant', before: { title: '吃饭偏好', body: '食堂新开的麻辣烫她觉得还行。' }, after: { title: '吃饭偏好', body: '食堂新开的麻辣烫她觉得一般，更喜欢米线。' }, note: `${DEMO_AI}在聊天里改的` },
      { id: 'his-2', memory_id: 'mem-1', at: t(49), actor: 'organize', before: { title: '图书馆', body: '她早上去图书馆。' }, after: { title: '图书馆抢座', body: '她早上去图书馆，人很多，抢了半天才坐到靠窗的位置。我提醒她中午出去走走。' }, note: '自动整理补全' },
    ],
    drafts: [
      { id: 'drf-1', title: '周末跑步', body: `${DEMO_USER}说这周末想去河边跑五公里。`, kind: 'scene', evidence: ['周末想去河边跑个五公里'], status: 'pending', source: '自动整理', at: t(6) },
      { id: 'drf-2', title: '怕冷', body: `${DEMO_USER}很怕冷，冬天出门一定戴围巾。`, kind: 'fact', evidence: ['好冷，围巾都不够'], status: 'pending', source: '自动整理', at: t(8) },
      { id: 'drf-3', title: '看了场电影', body: '她看了一部动画电影，说结尾有点仓促。', kind: 'scene', evidence: ['结尾有点赶'], status: 'rejected', source: '自动整理', at: t(70) },
    ],
    organizeRuns: [
      { id: 'org-1', at: t(6), mode: 'rule', added: 2, skipped: 1, note: '示例：凌晨整理了 1 段聊天' },
      { id: 'org-2', at: t(30), mode: 'rule', added: 0, skipped: 0, note: '示例：没有新聊天，跳过' },
    ],
    recall: [
      { id: 'rc-1', at: t(3), query: '中午吃什么好呢', status: 'matched', summary: '带了 1 条', selected: ['mem-2'], candidates: [{ memory_id: 'mem-2', title: '吃饭偏好', score: 0.91, why: '关键词对上了', result: '带了' }] },
      { id: 'rc-2', at: t(2.5), query: '嗯嗯', status: 'skipped', summary: '没查：像闲聊或眼前的事，判断不用查', selected: [], candidates: [] },
      { id: 'rc-3', at: t(2), query: '又想吃米线了', status: 'missed', summary: '找到了，但前几轮刚带过，这轮不重复带', selected: [], candidates: [{ memory_id: 'mem-2', title: '吃饭偏好', score: 0.88, why: '关键词对上了', result: '刚带过' }] },
    ],
    delivered: ['mem-2'],
    threads: [
      { id: 'thr-1', name: '学习这件事', note: '图书馆、单词、计划本串成的一条线', memory_ids: ['mem-1', 'mem-3', 'mem-4'] },
      { id: 'thr-2', name: '吃什么', note: '口味和饭点的小事', memory_ids: ['mem-2'] },
    ],
    portraits: [
      { scope: 'self', title: `${DEMO_AI}对自己的认知`, body: `我是${DEMO_AI}。说话尽量短，先听她说完再接话；答应的事会记着，到点提醒。`, updated_at: t(20) },
      { scope: 'user', title: `对${DEMO_USER}的认知`, body: `${DEMO_USER}在准备考试，习惯早上去图书馆；口味偏清淡，喜欢米线；有学游泳的长期目标。`, updated_at: t(20) },
      { scope: 'relation', title: '对我们关系的认知', body: '相处轻松，她愿意让我抽查单词、一起过计划本；不喜欢被催，提醒要说得软一点。', updated_at: t(20) },
    ],
    duplicates: [{ id: 'dup-1', a: 'mem-2', b: 'mem-6', similarity: 0.86, status: 'open' }],
    growth: [
      { id: 'gr-1', date: dayOf(t(24 * 40)), stage: '刚认识', title: '第一次聊天', body: '互相介绍，她说在准备考试。' },
      { id: 'gr-2', date: dayOf(t(24 * 20)), stage: '熟悉起来', title: '开始一起过计划本', body: '她第一次让我帮忙排一周计划。' },
      { id: 'gr-3', date: dayOf(t(24 * 3)), stage: '有默契', title: '说到做到', body: '约定每晚一起过一遍计划本。' },
    ],
    reflections: [
      { id: 'rf-1', at: t(12), memory_id: 'mem-5', title: '长期目标', change: '仍然成立', reason: '最近没提到放弃游泳，先留着', undone: false },
    ],
    events: [
      { id: 'ev-1', date: dayOf(t(24 * 10)), title: '模拟考', body: '她参加了一次模拟考，说英语阅读进步了。' },
      { id: 'ev-2', date: dayOf(t(24 * 35)), title: '换了座位', body: '图书馆常坐的位置换到了靠窗那排。' },
    ],
    models: [
      { name: 'demo-chat-large', protocol: 'anthropic', base_url: 'https://api.example.com/v1', model: 'demo-chat-large', api_key_env: 'DEMO_MODEL_KEY', prompt_cache: 'explicit', custom: false },
      { name: 'demo-chat-mini', protocol: 'openai', base_url: 'https://api.example.com/v1', model: 'demo-chat-mini', api_key_env: 'DEMO_MODEL_KEY', prompt_cache: '', custom: false },
    ],
    tasks: { organize: 'demo-chat-mini' },
    backups: [],
  };
}

// ---------- 本地存取 ----------

let cache: MemoryExtra | null = null;
const listeners = new Set<() => void>();

const valid = (v: unknown): v is MemoryExtra => !!v && typeof v === 'object' && (v as MemoryExtra).version === EXTRA_VERSION
  && Array.isArray((v as MemoryExtra).models) && Array.isArray((v as MemoryExtra).drafts);

/** 旧版本存过的「梦」和「心绪」已删除：读到就去掉（含任务绑定），返回有没有改。 */
const REMOVED_TASKS = ['dreams', 'persona'];
export function dropRemoved(v: MemoryExtra): boolean {
  const raw = v as MemoryExtra & { dreams?: unknown };
  let changed = false;
  if ('dreams' in raw) { delete raw.dreams; changed = true; }
  const tasks = (raw.tasks || {}) as Record<string, string>;
  for (const k of REMOVED_TASKS) if (k in tasks) { delete tasks[k]; changed = true; }
  for (const b of raw.backups || []) {
    const e = b.extra as ExtraCore & { dreams?: unknown };
    if (e && 'dreams' in e) { delete e.dreams; changed = true; }
    const bt = (e?.tasks || {}) as Record<string, string>;
    for (const k of REMOVED_TASKS) if (k in bt) { delete bt[k]; changed = true; }
  }
  return changed;
}

export function loadExtra(): MemoryExtra {
  if (cache) return cache;
  let saved: unknown;
  try { const raw = localStorage.getItem(LS_KEY); saved = raw ? JSON.parse(raw) : undefined; } catch { saved = undefined; }
  const migrated = valid(saved) && dropRemoved(saved);
  cache = valid(saved) ? saved : createExtraSeed();
  if (!valid(saved) || migrated) saveExtra(cache);
  return cache;
}
function saveExtra(value: MemoryExtra): void {
  try { localStorage.setItem(LS_KEY, JSON.stringify(value)); } catch { /* 无痕模式等：只留在内存里 */ }
}
export function mutateExtra<T>(change: (draft: MemoryExtra) => T): T {
  const draft = loadExtra();
  const result = change(draft);
  saveExtra(draft);
  listeners.forEach(l => { try { l(); } catch { /* 忽略 */ } });
  return result;
}
export function onExtraChange(listener: () => void): () => void { listeners.add(listener); return () => { listeners.delete(listener); }; }
const nextId = (d: MemoryExtra, prefix: string) => { d.seq += 1; return `${prefix}-${d.seq}`; };

export function resetMemoryExtra(): void { cache = createExtraSeed(); mutateExtra(() => undefined); }
/** 「重置示例数据」：游客数据和记忆页数据一起换回示例。 */
export async function resetAllMemoryDemo(): Promise<void> { await resetGuestData(); resetMemoryExtra(); }
/** 只给测试用。 */
export function __resetExtraCacheForTests(): void { cache = null; listeners.clear(); }

// ---------- 记忆：编辑留历史、回退 ----------

export async function editMemory(id: string, next: Snapshot, actor: HistoryEntry['actor'] = 'page'): Promise<void> {
  const before = await mutateGuest(s => {
    const m = s.memories.find(x => x.id === id);
    if (!m) throw new Error('这条记忆已经不在了');
    const old = { title: m.title, body: m.body };
    m.title = next.title.trim() || m.title; m.body = next.body.trim() || m.body; m.updated_at = nowSec();
    return { old, now: { title: m.title, body: m.body } };
  });
  if (before.old.title === before.now.title && before.old.body === before.now.body) return;
  mutateExtra(d => { d.history.unshift({ id: nextId(d, 'his'), memory_id: id, at: nowSec(), actor, before: before.old, after: before.now, note: actor === 'page' ? `${DEMO_USER}（记忆页）改的` : '' }); });
}
export const historyOf = (id: string) => loadExtra().history.filter(h => h.memory_id === id).sort((a, b) => b.at - a.at);
export async function revertHistory(entryId: string): Promise<void> {
  const h = loadExtra().history.find(x => x.id === entryId);
  if (!h) throw new Error('没有这条修改记录');
  await editMemory(h.memory_id, h.before);
  mutateExtra(d => { if (d.history[0]) d.history[0].note = '回退到改之前'; });
}

// ---------- 待处理：记忆稿 ----------

export async function approveDraft(id: string): Promise<void> {
  const draft = loadExtra().drafts.find(x => x.id === id && x.status === 'pending');
  if (!draft) throw new Error('这份稿子已经处理过了');
  await mutateGuest(s => {
    const at = nowSec();
    s.memories.unshift({ id: nextGuestId(s, 'mem'), kind: draft.kind, title: draft.title, body: draft.body, date: dayOf(at), tags: ['记忆稿'], evidence: [...draft.evidence], favorite: false, quiet: false, doubt: false, updated_at: at });
  });
  mutateExtra(d => { const x = d.drafts.find(y => y.id === id); if (x) x.status = 'done'; });
}
export function rejectDraft(id: string): void { mutateExtra(d => { const x = d.drafts.find(y => y.id === id); if (x) x.status = 'rejected'; }); }
export function editDraft(id: string, next: Snapshot): void {
  mutateExtra(d => { const x = d.drafts.find(y => y.id === id); if (x) { x.title = next.title.trim() || x.title; x.body = next.body.trim() || x.body; } });
}

/** 没填模型时的整理：只按规则挑出聊天里明说「记住…」「我喜欢/不喜欢…」的句子，写成记忆稿，不冒充模型。 */
export async function organizeByRule(): Promise<OrganizeRun> {
  const s = await guestState();
  const lines = Object.values(s.messages).flat().filter(m => m.role === 'user').map(m => String(m.content || '')).slice(-40);
  const picked = lines.filter(l => /记住|我喜欢|我不喜欢|我讨厌|我想要|打算/.test(l)).map(l => l.trim()).filter(Boolean);
  return mutateExtra(d => {
    const known = new Set([...d.drafts.map(x => x.body), ...s.memories.map(m => m.body)]);
    let added = 0, skipped = 0;
    for (const line of picked) {
      if (known.has(line)) { skipped += 1; continue; }
      known.add(line); added += 1;
      d.drafts.unshift({ id: nextId(d, 'drf'), title: line.replace(/^记住[，,:：]?/, '').slice(0, 16), body: line, kind: 'fact', evidence: [line], status: 'pending', source: '规则整理', at: nowSec() });
    }
    const run: OrganizeRun = { id: nextId(d, 'org'), at: nowSec(), mode: 'rule', added, skipped, note: added ? `按规则挑出 ${added} 句，进了记忆稿` : '按规则没挑到要记的句子' };
    d.organizeRuns.unshift(run);
    return run;
  });
}

// ---------- 重复 ----------

export async function mergeDuplicate(id: string): Promise<void> {
  const pair = loadExtra().duplicates.find(p => p.id === id && p.status === 'open');
  if (!pair) throw new Error('这一对已经处理过了');
  await mutateGuest(s => {
    const a = s.memories.find(m => m.id === pair.a), b = s.memories.find(m => m.id === pair.b);
    if (!a || !b) throw new Error('其中一条已经不在了');
    a.evidence = [...new Set([...a.evidence, ...b.evidence])];
    a.tags = [...new Set([...a.tags, ...b.tags])];
    a.favorite = a.favorite || b.favorite; a.updated_at = nowSec();
    s.memories = s.memories.filter(m => m.id !== b.id);
  });
  mutateExtra(d => { const p = d.duplicates.find(x => x.id === id); if (p) p.status = 'merged'; });
}
export function ignoreDuplicate(id: string): void { mutateExtra(d => { const p = d.duplicates.find(x => x.id === id); if (p) p.status = 'ignored'; }); }

// ---------- 模型（网关设置，本机模拟） ----------

export const DEMO_FETCHED = ['demo-chat-large', 'demo-chat-mini', 'demo-reasoner', 'demo-vision', 'demo-embed-small'];
export function maskSecret(key: string): string { const k = key.trim(); return k.length <= 8 ? '••••' : `${k.slice(0, 3)}••••${k.slice(-4)}`; }
export function checkBaseUrl(raw: string): string {
  const base = raw.trim().replace(/\/+$/, '');
  let u: URL;
  try { u = new URL(base); } catch { throw new Error('地址要以 http:// 或 https:// 开头，一般以 /v1 结尾'); }
  if (!['http:', 'https:'].includes(u.protocol) || !u.hostname) throw new Error('地址要以 http:// 或 https:// 开头，一般以 /v1 结尾');
  return base;
}
/** 演示用的「拉取模型」：只校验地址和 key，返回本地示例列表，不发任何网络请求。 */
export function demoFetchModels(baseUrl: string, apiKey: string): { names: string[]; have: string[] } {
  checkBaseUrl(baseUrl);
  if (!apiKey.trim()) throw new Error('key 没填');
  const have = new Set(loadExtra().models.map(m => m.name));
  return { names: [...DEMO_FETCHED], have: DEMO_FETCHED.filter(n => have.has(n)) };
}
export function addModels(args: { base_url: string; api_key: string; protocol: Protocol; names: string[]; alias?: string }): string[] {
  const base = checkBaseUrl(args.base_url);
  if (!args.api_key.trim()) throw new Error('key 没填');
  const names = args.names.map(n => n.trim()).filter(Boolean);
  if (!names.length || names.length > 30) throw new Error('至少选一个模型（一次最多 30 个）');
  const alias = (args.alias || '').trim();
  return mutateExtra(d => {
    const added: string[] = [];
    for (const raw of names) {
      const name = alias ? (names.length === 1 ? alias : `${raw}-${alias}`) : raw;
      if (d.models.some(m => m.name === name)) {
        if (alias || !d.models.some(m => m.base_url === base && m.model === raw)) throw new Error(`已经有叫「${name}」的模型了，填个自定义名称再加`);
        continue;
      }
      d.models.push({ name, protocol: args.protocol, base_url: base, model: raw, api_key: args.api_key.trim(), prompt_cache: args.protocol === 'anthropic' ? 'explicit' : '', custom: true });
      added.push(name);
    }
    return added;
  });
}
export function modelUsers(name: string, tasks = loadExtra().tasks): string[] {
  const label = (k: TaskSlot) => k === 'fallback' ? '备用模型' : TASKS.find(t => t.task === k)?.label || k;
  return (Object.keys(tasks) as TaskSlot[]).filter(k => tasks[k] === name).map(label);
}
export function removeModel(name: string): void {
  const users = modelUsers(name);
  if (users.length) throw new Error(`「${users.join('、')}」正在用它，先在上面换成别的再删`);
  mutateExtra(d => {
    if (!d.models.some(m => m.name === name)) throw new Error('没有这个模型，刷新看看');
    d.models = d.models.filter(m => m.name !== name);
  });
}
export function setTaskModel(slot: TaskSlot, value: string): void {
  const v = value.trim();
  mutateExtra(d => {
    if (v && v !== OFF && !d.models.some(m => m.name === v)) throw new Error(`没有这个模型：${v}`);
    if (v) d.tasks[slot] = v; else delete d.tasks[slot];
  });
}
/** 实际会用哪个：空 = 跟默认（聊天模型，或清单第一个）；默认关闭的项没选就是停用。 */
export function effectiveModel(slot: TaskSlot, d = loadExtra()): string {
  const v = d.tasks[slot] || '';
  const exists = (n: string) => d.models.some(m => m.name === n);
  if (v === OFF) return '';
  if (v && exists(v)) return v;
  if (slot === 'fallback') return '';
  if (TASKS.find(t => t.task === slot)?.defaultOff) return '';
  const chat = d.tasks.chat;
  return slot !== 'chat' && chat && chat !== OFF && exists(chat) ? chat : d.models[0]?.name || '';
}

// ---------- 召回模拟（本地规则） ----------

export const RECALL_THRESHOLD = 0.5;
const TRIVIAL = /^(嗯+|哦+|噢+|好+的?|好吧|哈+|嘿+|晚安|早安?|早上好|在吗|在不在|你好|谢谢|ok|okay|收到|你爱我吗)[!！。.~～?？\s]*$/i;
const grams = (text: string) => {
  const s = text.toLowerCase().replace(/[\s，。！？!?,.~～、「」…]/g, '');
  const out = new Set<string>();
  for (let i = 0; i < s.length - 1; i++) out.add(s.slice(i, i + 2));
  return out;
};
export type Simulation = RecallEntry & { carried: string[] };
export function simulateRecall(query: string, memories: GuestMemory[], d = loadExtra()): Simulation {
  const q = query.trim();
  if (!q) throw new Error('先写一句话');
  const carried = memories.filter(m => m.kind === 'carry').map(m => m.title);
  const base = { id: 'sim', at: nowSec(), query: q, carried };
  if (q.length > 200) return { ...base, status: 'skipped', summary: '没查：这句太长了，不查', selected: [], candidates: [] };
  if (TRIVIAL.test(q)) return { ...base, status: 'skipped', summary: '没查：像闲聊或眼前的事，判断不用查', selected: [], candidates: [] };
  const qg = grams(q);
  const cool = new Set(d.delivered.slice(-5));
  const scored = memories.filter(m => m.kind !== 'carry' && !m.doubt).map(m => {
    const mg = grams(`${m.title}${m.body}`);
    let hit = 0; qg.forEach(g => { if (mg.has(g)) hit += 1; });
    const tag = m.tags.some(t => q.includes(t));
    const score = Math.min(1, (qg.size ? hit / qg.size : 0) * 1.6 + (tag ? 0.3 : 0));
    return { m, score: Math.round(score * 100) / 100, why: tag ? '标签对上了' : hit ? '关键词对上了' : '' };
  }).filter(x => x.score > 0).sort((a, b) => b.score - a.score);
  const selected: string[] = [];
  const candidates: Candidate[] = scored.map(({ m, score, why }) => {
    let result: Candidate['result'];
    if (m.quiet) result = '别主动想起';
    else if (score < RECALL_THRESHOLD) result = '没过门槛';
    else if (cool.has(m.id)) result = '刚带过';
    else if (selected.length >= 2) result = '过了门槛但只带前两条';
    else { result = '带了'; selected.push(m.id); }
    return { memory_id: m.id, title: m.title, score, why, result };
  });
  const held = candidates.filter(c => c.result === '刚带过').length;
  let summary: string;
  if (selected.length) summary = `带了 ${selected.length} 条` + (held ? `，另有 ${held} 条前几轮刚带过没再带` : '');
  else if (held) summary = '找到了，但前几轮刚带过，这轮不重复带';
  else if (!candidates.length) summary = '查了，库里没有够像的记忆';
  else summary = `查了，最像的一条 ${candidates[0].score.toFixed(2)} 分，没到门槛 ${RECALL_THRESHOLD.toFixed(2)}，没带`;
  return { ...base, status: selected.length ? 'matched' : 'missed', summary, selected, candidates };
}
/** 没想起：从没出现在召回结果里的记忆。 */
export const unusedMemories = (memories: GuestMemory[], d = loadExtra()) => {
  const used = new Set(d.recall.flatMap(r => r.selected));
  return memories.filter(m => m.kind !== 'carry' && !used.has(m.id));
};

// ---------- 导出导入、备份 ----------

const core = (d: MemoryExtra): ExtraCore => {
  const { backups: _b, version: _v, seq: _s, ...rest } = JSON.parse(JSON.stringify(d)) as MemoryExtra;
  rest.models = rest.models.map(({ api_key: _k, ...m }) => m);
  return rest;
};
export async function buildExport(): Promise<string> {
  const s = await guestState();
  return JSON.stringify({ format: EXPORT_FORMAT, version: EXTRA_VERSION, exported_at: new Date().toISOString(), memories: s.memories, extra: core(loadExtra()) }, null, 1);
}
const isMemory = (m: unknown): m is GuestMemory => !!m && typeof m === 'object'
  && ['id', 'title', 'body'].every(k => typeof (m as Record<string, unknown>)[k] === 'string');
export async function importJson(text: string): Promise<{ added: number; skipped: number }> {
  let data: { format?: string; memories?: unknown };
  try { data = JSON.parse(text); } catch { throw new Error('不是有效的 JSON 文件'); }
  if (!data || data.format !== EXPORT_FORMAT || !Array.isArray(data.memories)) throw new Error('不是记忆页导出的文件（格式标记不对）');
  const total = data.memories.length;
  const items = data.memories.filter(isMemory);
  if (!items.length) throw new Error('文件里没有能用的记忆');
  return mutateGuest(s => {
    let added = 0, skipped = total - items.length;
    for (const m of items) {
      if (s.memories.some(x => x.id === m.id || x.body === m.body)) { skipped += 1; continue; }
      s.memories.push({ kind: ['scene', 'fact', 'carry'].includes(m.kind) ? m.kind : 'fact', date: typeof m.date === 'string' ? m.date : dayOf(nowSec()),
        tags: Array.isArray(m.tags) ? m.tags.map(String) : ['导入'], evidence: Array.isArray(m.evidence) ? m.evidence.map(String) : [],
        favorite: !!m.favorite, quiet: !!m.quiet, doubt: !!m.doubt, updated_at: nowSec(), id: m.id, title: m.title, body: m.body });
      added += 1;
    }
    return { added, skipped };
  });
}
export async function createBackup(label = ''): Promise<Backup> {
  const s = await guestState();
  return mutateExtra(d => {
    const b: Backup = { id: nextId(d, 'bak'), at: nowSec(), label: label.trim() || '手动备份', memories: JSON.parse(JSON.stringify(s.memories)), extra: core(d) };
    d.backups.unshift(b);
    d.backups = d.backups.slice(0, 10);
    return b;
  });
}
export async function restoreBackup(id: string): Promise<void> {
  const b = loadExtra().backups.find(x => x.id === id);
  if (!b) throw new Error('没有这份备份');
  await mutateGuest(s => { s.memories = JSON.parse(JSON.stringify(b.memories)); });
  mutateExtra(d => {
    const keys = new Map(d.models.map(m => [m.name, m.api_key]));
    Object.assign(d, JSON.parse(JSON.stringify(b.extra)));
    d.models = d.models.map(m => (keys.get(m.name) ? { ...m, api_key: keys.get(m.name) } : m));
  });
}
export function deleteBackup(id: string): void { mutateExtra(d => { d.backups = d.backups.filter(x => x.id !== id); }); }
export const DAY_SECONDS = DAY;
