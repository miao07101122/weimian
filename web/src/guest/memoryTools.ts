/**
 * 游客模式：记忆工具与计划本工具的本地实现（对齐 weimian_memory/tools.py 的 8 个记忆工具 + 计划本 add_plan）。
 *
 * - 全部基于浏览器本地数据（store.ts 的 GuestState + memoryExtra.ts 的记忆页数据），不连任何服务器；
 * - 本地示例回复用 routeIntents 按关键词触发；配了模型时用 toolSpecsFor 把声明发给模型，
 *   模型返回的调用交给 runTool 在本地执行；
 * - 「设置 → 工具权限」设为禁止的工具不会执行（和真实后端一致）。
 *
 * 所有函数都在 mutateGuest 的回调里同步调用（直接改 draft）；记忆页数据用 mutateExtra 同步写 localStorage。
 */
import { dayOf, nowSec, type GuestMemory, type GuestState, type PlanScope } from './seed';
import { nextGuestId } from './store';
import { logActivity } from './mockApi';
import { loadExtra, mutateExtra, unusedMemories, type Candidate, type Draft, type RecallEntry } from './memoryExtra';
import type { WeimianToolRun } from '../lib/weimianBackend';

/** 本地记忆：在 GuestMemory 上多了「已过时」和被想起次数（旧数据没有这些字段也能用）。 */
export type LiveMemory = GuestMemory & { outdated?: boolean; replaced_by?: string; recalled?: number };
type Args = Record<string, unknown>;
type Param = { type: 'string' | 'number' | 'boolean' | 'array'; description: string; enum?: string[]; items?: { type: string } };
export type ToolSpec = { name: string; label: string; group: 'memory' | 'plan'; description: string; params: Record<string, Param>; required: string[] };

const S = (description: string, extra: Partial<Param> = {}): Param => ({ type: 'string', description, ...extra });
const LIST = (description: string): Param => ({ type: 'array', description, items: { type: 'string' } });

/** 工具清单。说明里「你」指 AI 自己、「她」指用户，和后端约定一致。 */
export const TOOL_SPECS: ToolSpec[] = [
  { name: 'search_memory', label: '翻记忆', group: 'memory', description: '搜索长期记忆。她提到「上次」「之前」「还记得」而你不确定时先搜再答。只读。', params: { query: S('人物、事件或关键词'), max_results: { type: 'number', description: '1–10，默认 5' } }, required: ['query'] },
  { name: 'read_memory', label: '读记忆', group: 'memory', description: '读一条记忆全文、原话证据、修改记录和被想起次数。只读。', params: { id: S('记忆 id') }, required: ['id'] },
  { name: 'write_memory', label: '写记忆', group: 'memory', description: '写一条长期记忆。先查再存：返回 needs_decision 时比一比候选，再带 decision 重新调用。', params: { content: S('具体经过'), tags: LIST('1～5 个以后想起它的说法'), title: S('标题，可空'), decision: S('有候选时必填', { enum: ['new', 'merge', 'replace', 'both', 'skip'] }), target_id: S('merge / replace / both 的目标记忆 id') }, required: ['content', 'tags'] },
  { name: 'edit_memory', label: '改记忆', group: 'memory', description: '小幅改正一条记忆，必须写 reason。说错的旧记忆用 status=outdated 并填 replaced_by，不要删。', params: { id: S('记忆 id'), reason: S('为什么改'), title: S('新标题'), body: S('新正文'), tags: LIST('新标签'), favorite: { type: 'boolean', description: '收藏' }, status: S('状态', { enum: ['active', 'outdated'] }), replaced_by: S('新版记忆 id') }, required: ['id', 'reason'] },
  { name: 'memory_stats', label: '记忆概况', group: 'memory', description: '看记忆整体情况；view=duplicates 列出可能写重了的。', params: { view: S('视图', { enum: ['overview', 'never_used', 'favorites', 'duplicates'] }), limit: { type: 'number', description: '最多列几条，默认 10' } }, required: [] },
  { name: 'review_memory_drafts', label: '处理记忆稿', group: 'memory', description: '处理自动整理写出的记忆稿：list / read / accept / rewrite / reject。reject 要写 reason。', params: { action: S('操作', { enum: ['list', 'read', 'accept', 'rewrite', 'reject'] }), draft_id: S('稿子 id'), title: S('rewrite 时的新标题'), body: S('rewrite 时的新正文'), reason: S('reject 的原因') }, required: ['action'] },
  { name: 'memory_threads', label: '线索', group: 'memory', description: '看或整理线索（把相关记忆串成一条线）：list / read / add。', params: { action: S('操作', { enum: ['list', 'read', 'add'] }), thread_id: S('线索 id'), name: S('add 时的线索名'), memory_ids: LIST('add 时要串起来的记忆 id') }, required: ['action'] },
  { name: 'keep_in_mind', label: '随身记着', group: 'memory', description: '把要一直记着的事放进随身（每轮都会带上）。', params: { text: S('要记着的事') }, required: ['text'] },
  { name: 'add_plan', label: '加计划', group: 'plan', description: '往计划本里加一条计划。', params: { title: S('计划内容'), scope: S('范围', { enum: ['daily', 'monthly', 'yearly', 'long_term'] }), details: S('补充说明') }, required: ['title'] },
];
const ALIASES: Record<string, string> = { search: 'search_memory', search_memory_direct: 'search_memory', read: 'read_memory', read_memory_bucket: 'read_memory', write: 'write_memory' };
export const canonicalTool = (name: string) => ALIASES[name] || name;

// ---------- 权限 ----------

export function toolPermission(s: GuestState, name: string): 'auto' | 'confirm' | 'deny' {
  const entry = s.settings.tools.find(t => t.name === canonicalTool(name));
  return (entry?.permission as 'auto' | 'confirm' | 'deny') || 'auto';
}
export const toolAllowed = (s: GuestState, name: string) => toolPermission(s, name) !== 'deny';

/** 发给模型的工具声明（被禁止的不发）。 */
export function toolSpecsFor(s: GuestState, kind: 'openai' | 'anthropic'): unknown[] {
  return TOOL_SPECS.filter(t => toolAllowed(s, t.name)).map(t => {
    const schema = { type: 'object', properties: t.params, required: t.required };
    return kind === 'openai'
      ? { type: 'function', function: { name: t.name, description: t.description, parameters: schema } }
      : { name: t.name, description: t.description, input_schema: schema };
  });
}

// ---------- 小工具 ----------

const str = (v: unknown, max = 400) => (typeof v === 'string' ? v.trim().slice(0, max) : v == null ? '' : String(v).trim().slice(0, max));
const strList = (v: unknown) => (Array.isArray(v) ? v.map(x => str(x, 40)).filter(Boolean) : typeof v === 'string' && v.trim() ? v.split(/[,，、\s]+/).filter(Boolean) : []);
const bad = (message: string): never => { throw new Error(message); };
const live = (s: GuestState) => s.memories as LiveMemory[];
const memOf = (s: GuestState, id: string) => live(s).find(m => m.id === id) || bad(`没有这条记忆：${id}`);
const brief = (m: LiveMemory) => ({ id: m.id, kind: m.kind, title: m.title, body: m.body.slice(0, 120), date: m.date, tags: m.tags, ...(m.outdated ? { outdated: true } : {}) });

/** 中文相邻两字一组（和后端关键词切分规则一致）。 */
export function grams(text: string): Set<string> {
  const t = text.toLowerCase().replace(/[\s，。！？!?,.~～、「」…:：；;（）()"'“”]/g, '');
  const out = new Set<string>();
  for (let i = 0; i < t.length - 1; i += 1) out.add(t.slice(i, i + 2));
  return out;
}
/** 两段文字的相似度（Dice 系数，0–1）。 */
export function similarity(a: string, b: string): number {
  const x = grams(a), y = grams(b);
  if (!x.size || !y.size) return 0;
  let hit = 0; x.forEach(g => { if (y.has(g)) hit += 1; });
  return Math.round((2 * hit / (x.size + y.size)) * 100) / 100;
}

// ---------- 召回：门槛 → 重排 → 冷却（简化本地版） ----------

export const RECALL_GATE = 0.35;
export const RERANK_PASS = 0.5;
const COOLDOWN = 5;
const TRIVIAL = /^(嗯+|哦+|噢+|好+的?|好吧|哈+|晚安|早安?|在吗|你好|谢谢|ok|收到)[!！。.~～?？\s]*$/i;

export type RecallResult = RecallEntry & { hits: LiveMemory[] };

/** 召回：关键词初筛过门槛，再按标签、收藏、新近重排，前几轮刚带过的冷却不带。record=true 时记进召回检查。 */
export function recall(s: GuestState, query: string, opts: { record?: boolean; limit?: number; includeCooled?: boolean } = {}): RecallResult {
  const q = query.trim();
  const limit = opts.limit ?? 2;
  const d = loadExtra();
  const base = { id: '', at: nowSec(), query: q.slice(0, 120) };
  let entry: RecallResult;
  if (!q || TRIVIAL.test(q) || q.length > 300) {
    entry = { ...base, status: 'skipped', summary: '没查：像闲聊或眼前的事，判断不用查', selected: [], candidates: [], hits: [] };
  } else {
    const qg = grams(q);
    const cool = new Set(d.delivered.slice(-COOLDOWN));
    const now = nowSec();
    const gated = live(s).filter(m => m.kind !== 'carry').map(m => {
      const mg = grams(`${m.title}${m.body}${m.evidence.join('')}`);
      let hit = 0; qg.forEach(g => { if (mg.has(g)) hit += 1; });
      const first = qg.size ? Math.min(1, (hit / qg.size) * 1.5) : 0;
      return { m, first };
    }).filter(x => x.first >= RECALL_GATE);
    const reranked = gated.map(({ m, first }) => {
      const tag = m.tags.some(t => t && q.includes(t));
      const fresh = Math.max(0, 1 - (now - m.updated_at) / (30 * 86400));
      const score = Math.min(1, first * 0.7 + (tag ? 0.2 : 0) + (m.favorite ? 0.05 : 0) + fresh * 0.1 - (m.outdated ? 0.2 : 0));
      return { m, score: Math.round(score * 100) / 100, why: tag ? '标签对上了' : '关键词对上了' };
    }).sort((a, b) => b.score - a.score);
    const selected: string[] = [];
    const candidates: Candidate[] = reranked.map(({ m, score, why }) => {
      let result: Candidate['result'];
      if (m.quiet) result = '别主动想起';
      else if (score < RERANK_PASS) result = '没过门槛';
      else if (cool.has(m.id) && !opts.includeCooled) result = '刚带过';
      else if (selected.length >= limit) result = '过了门槛但只带前两条';
      else { result = '带了'; selected.push(m.id); }
      return { memory_id: m.id, title: m.title, score, why, result };
    });
    const held = candidates.filter(c => c.result === '刚带过').length;
    const summary = selected.length ? `带了 ${selected.length} 条${held ? `，另有 ${held} 条刚带过` : ''}`
      : held ? '找到了，但前几轮刚带过，这轮不重复带'
        : candidates.length ? `查了，最像的一条重排后 ${candidates[0].score.toFixed(2)} 分，没到 ${RERANK_PASS}` : '查了，库里没有够像的记忆';
    entry = { ...base, status: selected.length ? 'matched' : 'missed', summary, selected, candidates, hits: selected.map(id => memOf(s, id)) };
  }
  if (opts.record) {
    entry.id = nextGuestId(s, 'rc');
    entry.hits.forEach(m => { m.recalled = (m.recalled || 0) + 1; });
    const { hits: _h, ...saved } = entry;
    mutateExtra(x => { x.recall.unshift(saved); x.recall = x.recall.slice(0, 200); x.delivered = [...x.delivered, ...entry.selected].slice(-50); });
  }
  return entry;
}

// ---------- 新记忆的联动：重复、线索、成长、认知 ----------

export const DUP_THRESHOLD = 0.5;

export function afterMemoryAdded(s: GuestState, m: LiveMemory): void {
  const others = live(s).filter(o => o.id !== m.id && !o.outdated);
  mutateExtra(d => {
    for (const o of others) {
      const sim = similarity(`${m.title}${m.body}`, `${o.title}${o.body}`);
      const known = d.duplicates.some(p => (p.a === o.id && p.b === m.id) || (p.a === m.id && p.b === o.id));
      if (sim >= DUP_THRESHOLD && !known) d.duplicates.unshift({ id: nextGuestId(s, 'dup'), a: o.id, b: m.id, similarity: sim, status: 'open' });
    }
    const thread = d.threads.find(t => m.tags.some(tag => t.name.includes(tag) || t.note.includes(tag)))
      || d.threads.find(t => t.memory_ids.some(id => { const o = others.find(x => x.id === id); return !!o && o.tags.some(tag => m.tags.includes(tag)); }));
    if (thread && !thread.memory_ids.includes(m.id)) thread.memory_ids.push(m.id);
    else if (!thread) {
      const tag = m.tags.find(t => !['随身', '记忆稿', '聊天'].includes(t) && others.some(o => o.tags.includes(t)));
      if (tag) d.threads.push({ id: nextGuestId(s, 'thr'), name: tag, note: `按标签「${tag}」自动串起来的`, memory_ids: [...others.filter(o => o.tags.includes(tag)).map(o => o.id), m.id] });
    }
    d.growth.push({ id: nextGuestId(s, 'gr'), date: m.date, stage: '最近', title: m.title, body: m.body.slice(0, 80) });
    const user = d.portraits.find(p => p.scope === 'user');
    if (user) {
      const line = `最近：${m.title}`;
      const lines = user.body.split('\n').filter(l => !l.startsWith('最近：'));
      const recent = user.body.split('\n').filter(l => l.startsWith('最近：') && l !== line).slice(-2);
      user.body = [...lines, ...recent, line].join('\n');
      user.updated_at = nowSec();
    }
  });
}

function addMemory(s: GuestState, input: { kind: GuestMemory['kind']; title: string; body: string; tags: string[]; evidence: string[] }): LiveMemory {
  const at = nowSec();
  const m: LiveMemory = { id: nextGuestId(s, 'mem'), kind: input.kind, title: input.title.slice(0, 24) || input.body.slice(0, 16), body: input.body, date: dayOf(at), tags: input.tags.slice(0, 5), evidence: input.evidence.filter(Boolean).slice(0, 4), favorite: false, quiet: false, doubt: false, updated_at: at };
  s.memories.unshift(m);
  afterMemoryAdded(s, m);
  return m;
}

function pushHistory(s: GuestState, id: string, before: { title: string; body: string }, after: { title: string; body: string }, note: string): void {
  mutateExtra(d => { d.history.unshift({ id: nextGuestId(s, 'his'), memory_id: id, at: nowSec(), actor: 'assistant', before, after, note }); });
}

/** 采纳一份记忆稿（可带改动）。同步版本，供工具和记忆页共用。 */
export function acceptDraftInto(s: GuestState, draftId: string, override: { title?: string; body?: string } = {}): LiveMemory {
  const draft = loadExtra().drafts.find(x => x.id === draftId) || bad(`没有这份记忆稿：${draftId}`);
  if (draft.status !== 'pending') bad('这份稿子已经处理过了');
  const m = addMemory(s, { kind: draft.kind, title: override.title || draft.title, body: override.body || draft.body, tags: ['记忆稿'], evidence: draft.evidence });
  mutateExtra(d => { const x = d.drafts.find(y => y.id === draftId); if (x) x.status = 'done'; });
  logActivity(s, 'memory', `采纳记忆稿「${m.title}」`, 'companion');
  return m;
}

// ---------- 聊天自动出稿（无「记住」也会写进待处理） ----------

const DIARY = /(今天|昨天|刚刚|刚才|早上|中午|晚上|周末|上午|下午|去了|见到|吃了|买了|考试|开心|难过|累|烦|紧张|焦虑|高兴|哭|生病|发烧|吵架|一起)/;

/** 日常、情绪、事件类的话：生成一份记忆稿进「待处理」，并写当天的日期线。返回新稿（没写返回 null）。 */
export function draftFromChat(s: GuestState, text: string): Draft | null {
  const t = text.trim();
  if (t.length < 6 || t.length > 300 || /^(记住|加|添加)/.test(t) || !DIARY.test(t)) return null;
  const d = loadExtra();
  const known = [...d.drafts.filter(x => x.status === 'pending').map(x => x.body), ...s.memories.map(m => m.body)];
  if (known.some(b => similarity(b, t) >= 0.8)) return null;
  const user = s.profile.user_name || '她';
  const title = (t.split(/[，。！？,.!?\n]/)[0] || t).slice(0, 16);
  const draft: Draft = { id: nextGuestId(s, 'drf'), title, body: `${user}说：${t}`, kind: 'scene', evidence: [t], status: 'pending', source: '聊天自动整理（本地规则）', at: nowSec() };
  mutateExtra(x => {
    x.drafts.unshift(draft);
    x.events.unshift({ id: nextGuestId(s, 'ev'), date: dayOf(draft.at), title, body: t.slice(0, 120) });
  });
  logActivity(s, 'memory', `整理出一份记忆稿「${title}」，在待处理里等确认`, 'companion');
  return draft;
}

// ---------- 执行 ----------

const DECISIONS = ['new', 'merge', 'replace', 'both', 'skip'];

function execute(s: GuestState, name: string, a: Args): unknown {
  switch (name) {
    case 'search_memory': {
      const r = recall(s, str(a.query, 200), { record: true, limit: Math.max(1, Math.min(10, Number(a.max_results) || 5)), includeCooled: true });
      return { status: r.status, summary: r.summary, results: r.hits.map(brief), candidates: r.candidates.slice(0, 8) };
    }
    case 'read_memory': {
      const m = memOf(s, str(a.id, 60));
      const history = loadExtra().history.filter(h => h.memory_id === m.id).slice(0, 5);
      return { ...brief(m), body: m.body, evidence: m.evidence, favorite: m.favorite, recalled: m.recalled || 0, replaced_by: m.replaced_by || null, history: history.map(h => ({ at: h.at, note: h.note, before: h.before.body.slice(0, 80) })) };
    }
    case 'write_memory': {
      const content = str(a.content, 600) || bad('content 不能为空');
      const tags = strList(a.tags);
      if (!tags.length) bad('tags 至少给一个');
      const decision = str(a.decision, 10);
      if (decision && !DECISIONS.includes(decision)) bad(`decision 只能是 ${DECISIONS.join(' / ')}`);
      const similar = live(s).filter(m => !m.outdated && m.kind !== 'carry').map(m => ({ m, sim: similarity(`${m.title}${m.body}`, content) })).filter(x => x.sim >= DUP_THRESHOLD).sort((x, y) => y.sim - x.sim).slice(0, 3);
      if (similar.length && !decision) return { status: 'needs_decision', note: '找到了相近的旧记忆，比一比后带 decision 再调一次', candidates: similar.map(x => ({ ...brief(x.m), similarity: x.sim })) };
      if (decision === 'skip') return { status: 'skipped' };
      const target = decision && decision !== 'new' ? memOf(s, str(a.target_id, 60) || bad('这个 decision 需要 target_id')) : null;
      if (target && decision === 'merge') {
        const before = { title: target.title, body: target.body };
        target.body = `${target.body}\n## 补充（${dayOf(nowSec())}）\n${content}`;
        target.tags = [...new Set([...target.tags, ...tags])].slice(0, 8);
        target.updated_at = nowSec();
        pushHistory(s, target.id, before, { title: target.title, body: target.body }, '写入时合并');
        return { status: 'merged', id: target.id };
      }
      const m = addMemory(s, { kind: 'fact', title: str(a.title, 24), body: content, tags, evidence: [] });
      if (target && decision === 'replace') { target.outdated = true; target.replaced_by = m.id; }
      if (target && decision === 'both') { target.doubt = true; m.doubt = true; }
      logActivity(s, 'memory', `写了一条记忆「${m.title}」`, 'companion');
      return { status: 'saved', id: m.id, decision: decision || 'new' };
    }
    case 'edit_memory': {
      const m = memOf(s, str(a.id, 60));
      const reason = str(a.reason, 200) || bad('edit_memory 必须写 reason');
      const before = { title: m.title, body: m.body };
      if (str(a.title)) m.title = str(a.title, 24);
      if (str(a.body)) m.body = str(a.body, 600);
      if (a.tags !== undefined) m.tags = strList(a.tags).slice(0, 5);
      if (typeof a.favorite === 'boolean') m.favorite = a.favorite;
      if (a.status === 'outdated') { m.outdated = true; m.replaced_by = str(a.replaced_by, 60) || undefined; }
      if (a.status === 'active') { m.outdated = false; m.replaced_by = undefined; }
      m.updated_at = nowSec();
      pushHistory(s, m.id, before, { title: m.title, body: m.body }, reason);
      return { status: 'edited', memory: brief(m) };
    }
    case 'memory_stats': {
      const view = str(a.view, 20) || 'overview';
      const limit = Math.max(1, Math.min(30, Number(a.limit) || 10));
      const all = live(s);
      const d = loadExtra();
      if (view === 'never_used') return { view, items: unusedMemories(all, d).slice(0, limit).map(m => brief(m as LiveMemory)) };
      if (view === 'favorites') return { view, items: all.filter(m => m.favorite).slice(0, limit).map(brief) };
      if (view === 'duplicates') return { view, groups: d.duplicates.filter(p => p.status === 'open').slice(0, limit).map(p => ({ a: p.a, b: p.b, similarity: p.similarity })) };
      const count = (k: GuestMemory['kind']) => all.filter(m => m.kind === k).length;
      return { view: 'overview', total: all.length, scene: count('scene'), fact: count('fact'), carry: count('carry'), favorites: all.filter(m => m.favorite).length, outdated: all.filter(m => m.outdated).length, pending_drafts: d.drafts.filter(x => x.status === 'pending').length, open_duplicates: d.duplicates.filter(p => p.status === 'open').length, threads: d.threads.length };
    }
    case 'review_memory_drafts': {
      const action = str(a.action, 10);
      const id = str(a.draft_id, 60);
      const drafts = loadExtra().drafts;
      if (action === 'list') return { items: drafts.filter(x => x.status === 'pending').slice(0, 10).map(x => ({ id: x.id, title: x.title, body: x.body.slice(0, 100) })) };
      const draft = drafts.find(x => x.id === id) || bad(`没有这份记忆稿：${id || '（没给 draft_id）'}`);
      if (action === 'read') return draft;
      if (action === 'accept') return { status: 'accepted', id: acceptDraftInto(s, id).id };
      if (action === 'rewrite') return { status: 'accepted', id: acceptDraftInto(s, id, { title: str(a.title, 24), body: str(a.body, 600) }).id };
      if (action === 'reject') {
        const reason = str(a.reason, 200) || bad('reject 要写 reason');
        mutateExtra(d => { const x = d.drafts.find(y => y.id === id); if (x) x.status = 'rejected'; });
        return { status: 'rejected', reason };
      }
      return bad('action 只能是 list / read / accept / rewrite / reject');
    }
    case 'memory_threads': {
      const action = str(a.action, 10) || 'list';
      const threads = loadExtra().threads;
      if (action === 'list') return { items: threads.map(t => ({ id: t.id, name: t.name, note: t.note, count: t.memory_ids.length })) };
      if (action === 'read') {
        const t = threads.find(x => x.id === str(a.thread_id, 60)) || bad('没有这条线索');
        return { ...t, memories: t.memory_ids.map(id => live(s).find(m => m.id === id)).filter((m): m is LiveMemory => !!m).map(brief) };
      }
      if (action === 'add') {
        const name = str(a.name, 30) || bad('add 要给 name');
        const ids = strList(a.memory_ids).filter(id => live(s).some(m => m.id === id));
        const id = nextGuestId(s, 'thr');
        mutateExtra(d => { d.threads.push({ id, name, note: '聊天里串起来的', memory_ids: ids }); });
        return { status: 'added', id, count: ids.length };
      }
      return bad('action 只能是 list / read / add');
    }
    case 'keep_in_mind': {
      const text = str(a.text, 120) || bad('text 不能为空');
      const m = addMemory(s, { kind: 'carry', title: text.slice(0, 16), body: text, tags: ['随身'], evidence: [text] });
      logActivity(s, 'tool', `随身记着：${text}`, 'companion');
      return { status: 'kept', id: m.id };
    }
    case 'add_plan': {
      const title = str(a.title, 60) || bad('title 不能为空');
      const scope = (['daily', 'monthly', 'yearly', 'long_term'].includes(str(a.scope)) ? str(a.scope) : 'daily') as PlanScope;
      const today = dayOf(nowSec());
      const period = scope === 'daily' ? today : scope === 'monthly' ? today.slice(0, 7) : scope === 'yearly' ? today.slice(0, 4) : '';
      const id = nextGuestId(s, 'p');
      s.plans.push({ id, scope, period, title, details: str(a.details, 200) || '聊天里加的', status: 'pending' });
      logActivity(s, 'tool', `计划本加了「${title}」`, 'companion');
      return { status: 'added', id, scope, period };
    }
    default:
      return bad(`游客模式没有这个工具：${name}`);
  }
}

/** 执行一次工具调用并返回可挂在消息上的运行记录；被禁止或出错都不抛，记在记录里。 */
export function runTool(s: GuestState, rawName: string, args: Args, round = 0): WeimianToolRun {
  const name = canonicalTool(rawName);
  const run: WeimianToolRun = { id: nextGuestId(s, 'tr'), round_index: round, tool_name: name, arguments: args, status: 'complete' };
  if (!toolAllowed(s, name)) {
    run.status = 'denied';
    run.error = '这个工具在「设置 → 工具权限」里被禁止了，没有执行。';
    run.result = { ok: false, denied: true };
    return run;
  }
  try {
    run.result = { ok: true, local: true, ...(execute(s, name, args) as object) };
  } catch (error) {
    run.status = 'failed';
    run.error = error instanceof Error ? error.message : String(error);
    run.result = { ok: false };
  }
  return run;
}

// ---------- 本地示例回复的意图路由 ----------

export type ToolIntent = { name: string; args: Args };

/** 按关键词判断这句话该调哪些工具（没配模型时用）。 */
export function routeIntents(text: string): ToolIntent[] {
  const t = text.trim();
  const out: ToolIntent[] = [];
  const remember = t.match(/记住[：:，,\s]*(.+)/);
  const plan = t.match(/(?:加|添加|记)(?:个|一条)?计划[：:，,\s]*(.+)/);
  const search = t.match(/(?:还记得|记不记得|上次|之前|搜一下|查一下|翻翻)(?:记忆)?(?:里)?[：:，,\s]*(.+?)[吗嘛？?。！!]*$/);
  if (remember) out.push({ name: 'keep_in_mind', args: { text: remember[1].trim().slice(0, 120) } });
  else if (plan) out.push({ name: 'add_plan', args: { scope: /这个月|本月/.test(t) ? 'monthly' : /今年/.test(t) ? 'yearly' : 'daily', title: plan[1].trim().slice(0, 60) } });
  else if (search && search[1].trim().length >= 2) out.push({ name: 'search_memory', args: { query: search[1].trim().slice(0, 60) } });
  if (/记忆(统计|概况|情况)|记了多少/.test(t)) out.push({ name: 'memory_stats', args: { view: /重复/.test(t) ? 'duplicates' : 'overview' } });
  if (/待处理|记忆稿/.test(t)) out.push({ name: 'review_memory_drafts', args: { action: 'list' } });
  if (/线索/.test(t)) out.push({ name: 'memory_threads', args: { action: 'list' } });
  return out;
}
