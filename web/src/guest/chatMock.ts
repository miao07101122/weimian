/**
 * 游客模式：聊天（对话、消息、流式回复、后台回复任务）。
 *
 * 没配置模型接入时，回复是本地按关键词生成的示例回复（会标注是演示回复）；
 * 配置了模型接入（设置 → 模型接入）时，改由 chatModel.ts 从浏览器直连访客的模型接口。
 * 先把回复存进本地再流式吐字，所以中途停止也会保留已生成的内容（和真后端一致）。
 * 说「记住…」会写进记忆随身，说「加个计划…」会加进今天的计划本。
 */
import { nowSec, type GuestState } from './seed';
import { draftFromChat, routeIntents, runTool, TOOL_SPECS } from './memoryTools';
import { guestState, mutateGuest, nextGuestId } from './store';
import { GuestHttpError, logActivity, route } from './mockApi';
import type { WeimianMessage, WeimianToolRun } from '../lib/weimianBackend';
import { loadModelLink } from './modelLink';
import { activeModelReplyJob, beginModelReply, cancelModelReplyJobs, modelReplyJob, modelStreamResponse, startModelReplyJob, type ModelReplyPlan } from './chatModel';

const fail = (status: number, message: string): never => { throw new GuestHttpError(status, message); };
const LOCAL = 'guest_local';
const NOTICE = '（游客模式：这是浏览器本地生成的示例回复，没有调用真实模型。）';

const convOf = (s: GuestState, id: string) => s.conversations.find(c => c.id === id) || fail(404, '对话不存在。');
const listOf = (s: GuestState, id: string) => { convOf(s, id); return (s.messages[id] ||= []); };
const publicConv = ({ archived: _archived, ...rest }: GuestState['conversations'][number]) => rest;

function touch(s: GuestState, id: string): void {
  const conv = convOf(s, id);
  const last = [...(s.messages[id] || [])].reverse().find(m => m.role === 'user' || m.role === 'assistant');
  conv.preview = last ? last.content.slice(0, 60) : null;
  conv.updated_at = last ? last.updated_at : nowSec();
}

function newMessage(s: GuestState, role: 'user' | 'assistant', content: string, extra: Partial<WeimianMessage> = {}): WeimianMessage {
  const at = nowSec();
  return { id: nextGuestId(s, 'msg'), role, content, content_type: 'text', status: 'complete', created_at: at, updated_at: at, tool_runs: [], ...extra };
}

/** 这段对话最后一条助手消息之后的用户消息（等着被回复的）。 */
function pendingUserText(list: WeimianMessage[]): string[] {
  const out: string[] = [];
  for (let i = list.length - 1; i >= 0; i -= 1) {
    if (list[i].role === 'assistant') break;
    if (list[i].role === 'user') out.unshift(list[i].content);
  }
  return out;
}

const pick = <T>(items: T[], seed: number) => items[Math.abs(seed) % items.length];
const hash = (text: string) => [...text].reduce((h, ch) => (h * 31 + ch.charCodeAt(0)) | 0, 7);

type Composed = { parts: string[]; tools: WeimianToolRun[] };

/** 本地规则生成回复；可能顺带改记忆、计划本。variant 用于「重抽」换一种说法。 */
function compose(s: GuestState, texts: string[], variant = 0): Composed {
  const text = texts.join('\n');
  const seed = hash(text) + variant;
  const user = s.profile.user_name || '你';
  const parts: string[] = [];
  const tools: WeimianToolRun[] = [];
  const sticker = text.match(/\[表情包:([^\]]+)\]/);
  const intents = routeIntents(text);
  for (const intent of intents) tools.push(runTool(s, intent.name, intent.args));
  // 没触发工具的日常、情绪、事件：整理成记忆稿进「待处理」，等用户采纳
  const drafted = intents.length ? null : draftFromChat(s, text);

  if (tools.length) {
    parts.push(...describeRuns(tools));
  } else if (sticker) {
    const mine = s.stickers.length ? pick(s.stickers, seed).name : '';
    parts.push(pick(['收到你的表情包了！', '这个表情好可爱。', '哈哈，懂你意思。'], seed));
    if (mine) parts.push(`[表情包:${mine}]`);
  } else if (/晚安|睡了|困/.test(text)) {
    parts.push(pick([`晚安${user}，今天辛苦啦。`, '早点睡，明天见。', '睡前别刷手机了哦。'], seed), '我会在这里等你醒来。');
  } else if (/早|起床/.test(text)) {
    parts.push(pick(['早呀！', '早上好～', '起这么早，真厉害。'], seed), '今天的计划本我帮你看了，先从最小的那条开始吧。');
  } else if (/单词|背|考试|英语/.test(text)) {
    const word = s.vocab.words.length ? pick(s.vocab.words, seed) : null;
    parts.push('来抽查一个！');
    if (word) parts.push(`${word.word} 是什么意思？（答案：${word.meaning}）`);
  } else if (/累|烦|难过|不开心|压力/.test(text)) {
    parts.push(pick(['抱抱你。', '辛苦了，先歇一会儿。', '我在呢。'], seed), '想说说发生了什么吗？不想说也没关系。');
  } else if (/吃|饭|饿/.test(text)) {
    const food = s.memories.find(m => m.title === '吃饭偏好');
    parts.push(pick(['吃饭最重要！', '饿了就先去吃。', '记得好好吃饭。'], seed), food ? `我记得${food.body}` : '吃完告诉我吃了什么～');
  } else {
    parts.push(pick(['嗯嗯，我听着呢。', '原来是这样。', '好，我明白了。'], seed), pick(['然后呢？', '你现在感觉怎么样？', '要不要我帮你记下来？说「记住……」就行。'], seed + 1));
  }
  if (drafted) parts.push(`这件事我先整理成了一份记忆稿「${drafted.title}」，放在「记忆 → 待处理」里，你看看要不要采纳。`);
  return { parts, tools };
}

const labelOf = (name: string) => TOOL_SPECS.find(t => t.name === name)?.label || name;
type R = Record<string, any>;

/** 把本地工具的执行结果说成一两句话（示例回复用）。 */
function describeRuns(runs: WeimianToolRun[]): string[] {
  return runs.map(run => {
    const a = run.arguments as R;
    const r = (run.result || {}) as R;
    if (run.status === 'denied') return `「${labelOf(run.tool_name)}」在设置里被关掉了，这次我就没用它。`;
    if (run.status === 'failed') return `刚才「${labelOf(run.tool_name)}」没成功：${run.error}`;
    switch (run.tool_name) {
      case 'keep_in_mind': return `好，记下了：${a.text}。以后每轮我都会带着这条（在「记忆 → 随身」里能看到）。`;
      case 'add_plan': return `加到计划本里了：「${a.title}」。做完记得去勾掉～`;
      case 'search_memory': {
        const hits = (r.results || []) as R[];
        if (!hits.length) return `我翻了翻记忆，关于「${a.query}」没找到够像的。（${r.summary}）`;
        return `我翻了一下记忆，找到 ${hits.length} 条：${hits.map(h => `「${h.title}」`).join('、')}。${hits[0].body}`;
      }
      case 'memory_stats':
        if (r.view === 'duplicates') return `可能写重了的有 ${(r.groups || []).length} 组，去「记忆 → 重复」里可以合并或忽略。`;
        return `现在一共 ${r.total} 条记忆（场景 ${r.scene}、事实 ${r.fact}、随身 ${r.carry}），待处理的记忆稿 ${r.pending_drafts} 份，可能重复 ${r.open_duplicates} 组，线索 ${r.threads} 条。`;
      case 'review_memory_drafts': {
        const items = (r.items || []) as R[];
        return items.length ? `待处理里还有 ${items.length} 份记忆稿：${items.slice(0, 3).map(x => `「${x.title}」`).join('、')}。` : '待处理里没有记忆稿了。';
      }
      case 'memory_threads': {
        const items = (r.items || []) as R[];
        return items.length ? `现在有 ${items.length} 条线索：${items.map(x => `「${x.name}」${x.count} 条`).join('、')}。` : '还没有线索。';
      }
      default: return `用了「${labelOf(run.tool_name)}」。`;
    }
  });
}

/** 生成回复并存进本地；返回存好的助手消息。 */
function reply(s: GuestState, convId: string, variant = 0): WeimianMessage[] {
  const list = listOf(s, convId);
  const texts = pendingUserText(list);
  if (!texts.length) fail(409, '当前没有等待回复的用户消息。');
  const { parts, tools } = compose(s, texts, variant);
  if (!list.some(m => m.delivery === LOCAL)) parts.push(NOTICE);
  const chunks = s.settings.response_message_mode === 'sentences' ? parts : [parts.join('')];
  const saved = chunks.map((content, i) => newMessage(s, 'assistant', content, { delivery: LOCAL, tool_runs: i === 0 ? tools : [] }));
  list.push(...saved);
  touch(s, convId);
  return saved;
}

const sleep = (ms: number, signal?: AbortSignal | null) => new Promise<void>((resolve, reject) => {
  if (signal?.aborted) { reject(new DOMException('已停止', 'AbortError')); return; }
  const timer = setTimeout(resolve, ms);
  signal?.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('已停止', 'AbortError')); }, { once: true });
});

/** 按 NDJSON 把已存好的回复吐出来：start → delta… → tool → done。 */
function streamOf(saved: WeimianMessage[], signal?: AbortSignal | null): Response {
  const text = saved.map(m => m.content).join('');
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    async start(controller) {
      const send = (event: Record<string, unknown>) => controller.enqueue(enc.encode(`${JSON.stringify(event)}\n`));
      try {
        send({ type: 'start', assistant_message_id: saved[0]?.id });
        for (const run of saved.flatMap(m => m.tool_runs || [])) send({ type: 'tool', name: run.tool_name, status: run.status });
        for (let i = 0; i < text.length; i += 3) { await sleep(25, signal); send({ type: 'delta', content: text.slice(i, i + 3) }); }
        send({ type: 'done', content_type: 'text' });
        controller.close();
      } catch (error) { controller.error(error); }
    },
  });
  return new Response(body, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } });
}

/** 配置了模型接入就交给真实模型（chatModel.ts），否则用本地示例回复。 */
type Planned = { kind: 'model'; plan: ModelReplyPlan } | { kind: 'local'; saved: WeimianMessage[] };
function replyOrPlan(s: GuestState, convId: string, variant = 0): Planned {
  const config = loadModelLink();
  if (config) {
    listOf(s, convId);
    const plan = beginModelReply(s, convId, config) || fail(409, '当前没有等待回复的用户消息。');
    return { kind: 'model', plan };
  }
  return { kind: 'local', saved: reply(s, convId, variant) };
}
const respond = (p: Planned, signal?: AbortSignal | null) => (p.kind === 'model' ? modelStreamResponse(p.plan, signal) : streamOf(p.saved, signal));

// ---------- 对话 ----------
route('GET', '/api/conversations', async ({ query }) => {
  const s = await guestState();
  const all = query.get('include_archived') === 'true' || query.get('include_archived') === '1';
  return { items: s.conversations.filter(c => all || !c.archived).sort((a, b) => b.updated_at - a.updated_at).map(publicConv) };
});
route('POST', '/api/conversations', ({ body }) => mutateGuest(s => {
  const at = nowSec();
  const conv = { id: nextGuestId(s, 'conv'), title: String(body?.title || '新的对话'), preview: null, created_at: at, updated_at: at, archived: false };
  s.conversations.push(conv);
  s.messages[conv.id] = [];
  logActivity(s, 'conversation', `新建对话「${conv.title}」`);
  return publicConv(conv);
}));
route('GET', '/api/conversations/search/messages', async ({ query }) => {
  const s = await guestState();
  const q = (query.get('q') || '').trim(); const role = query.get('role') || '';
  if (!q) return { items: [] };
  const items = s.conversations.flatMap(c => (s.messages[c.id] || [])
    .filter(m => (m.role === 'user' || m.role === 'assistant') && (!role || m.role === role) && m.content.includes(q))
    .map(m => { const at = m.content.indexOf(q); return { id: m.id, conversation_id: c.id, conversation_title: c.title, role: m.role as 'user' | 'assistant', snippet: m.content.slice(Math.max(0, at - 20), at + q.length + 40), created_at: m.created_at }; }));
  return { items: items.sort((a, b) => b.created_at - a.created_at).slice(0, 50) };
});
route('GET', '/api/conversations/:id', async ({ params: [id] }) => {
  const s = await guestState();
  return { ...publicConv(convOf(s, id)), messages: s.messages[id] || [], has_more: false, next_before: null };
});
route('PATCH', '/api/conversations/:id', ({ params: [id], body }) => mutateGuest(s => {
  const conv = convOf(s, id); const title = String(body?.title || '').trim();
  if (!title) fail(400, '标题不能为空。');
  conv.title = title.slice(0, 60);
  return publicConv(conv);
}));
route('DELETE', '/api/conversations/:id', ({ params: [id] }) => mutateGuest(s => { convOf(s, id).archived = true; logActivity(s, 'conversation', '归档了一段对话'); }));
route('POST', '/api/conversations/:id/restore', ({ params: [id] }) => mutateGuest(s => { const conv = convOf(s, id); conv.archived = false; return publicConv(conv); }));

// ---------- 消息 ----------
route('POST', '/api/conversations/:id/messages', async ({ params: [id], body, signal }) => {
  const saved = await mutateGuest(s => {
    const content = String(body?.content || '').trim();
    if (!content) fail(400, '消息不能为空。');
    listOf(s, id).push(newMessage(s, 'user', content));
    return replyOrPlan(s, id);
  });
  return respond(saved, signal);
});
route('POST', '/api/conversations/:id/messages/queue', ({ params: [id], body }) => mutateGuest(s => {
  const content = String(body?.content || '').trim();
  if (!content) fail(400, '消息不能为空。');
  const quoted = body?.quoted_message_id ? (s.messages[id] || []).find(m => m.id === body.quoted_message_id) : null;
  const message = newMessage(s, 'user', content, quoted ? { quoted_text: quoted.content.slice(0, 120) } : {});
  listOf(s, id).push(message);
  touch(s, id);
  return message;
}));
route('POST', '/api/conversations/:id/messages/delete-batch', ({ params: [id], body }) => mutateGuest(s => {
  const ids = new Set<string>(Array.isArray(body?.message_ids) ? body.message_ids.map(String) : []);
  const list = listOf(s, id); const before = list.length;
  s.messages[id] = list.filter(m => !ids.has(m.id));
  touch(s, id);
  return { deleted: before - s.messages[id].length };
}));
route('PATCH', '/api/conversations/:id/messages/:mid', ({ params: [id, mid], body }) => mutateGuest(s => {
  const message = listOf(s, id).find(m => m.id === mid) || fail(404, '消息不存在。');
  const content = String(body?.content || '').trim();
  if (!content) fail(400, '消息不能为空。');
  message.content = content; message.updated_at = nowSec();
  touch(s, id);
  return { id: message.id, content, updated_at: message.updated_at };
}));
route('DELETE', '/api/conversations/:id/messages/:mid', ({ params: [id, mid] }) => mutateGuest(s => {
  s.messages[id] = listOf(s, id).filter(m => m.id !== mid);
  touch(s, id);
}));
route('POST', '/api/conversations/:id/messages/:mid/reroll', async ({ params: [id, mid], signal }) => {
  const saved = await mutateGuest(s => {
    const list = listOf(s, id);
    const index = list.findIndex(m => m.id === mid);
    if (index < 0 || list[index].role !== 'assistant') fail(404, '只能重抽助手的回复。');
    // 把这条以及紧跟着的同一轮助手消息都换掉
    let end = index; while (end + 1 < list.length && list[end + 1].role === 'assistant') end += 1;
    let start = index; while (start - 1 >= 0 && list[start - 1].role === 'assistant') start -= 1;
    const variant = (list[index].content.length % 5) + 1;
    list.splice(start, end - start + 1);
    return replyOrPlan(s, id, variant);
  });
  return respond(saved, signal);
});
route('POST', '/api/conversations/:id/reply', async ({ params: [id], signal }) => respond(await mutateGuest(s => replyOrPlan(s, id)), signal));

// ---------- 后台回复任务 ----------
// 游客模式下回复是即时生成的：开始任务时就写好消息，查询任务直接是 succeeded。
// 配了模型时任务在这个标签页里真的跑（状态放内存）；没配时回复即时生成，任务直接是 succeeded。
route('POST', '/api/conversations/:id/reply-jobs', async ({ params: [id] }) => {
  const { planned, jobId } = await mutateGuest(s => ({ planned: replyOrPlan(s, id), jobId: nextGuestId(s, 'job') }));
  if (planned.kind === 'model') return startModelReplyJob(planned.plan);
  return { id: jobId, status: 'succeeded', conversation_id: id, error: null };
});
route('GET', '/api/conversations/:id/reply-jobs/active', ({ params: [id] }) => activeModelReplyJob(id));
route('POST', '/api/conversations/:id/reply-jobs/cancel', ({ params: [id] }) => ({ cancelled: cancelModelReplyJobs(id) }));
route('GET', '/api/conversations/:id/reply-jobs/:job', ({ params: [id, job] }) => modelReplyJob(job) ?? { id: job, status: 'succeeded', conversation_id: id, error: null });
route('GET', '/api/conversations/:id/background-messages', async ({ params: [id], query }) => {
  const s = await guestState();
  const after = Number(query.get('after') || 0);
  const items = (s.messages[id] || []).filter(m => m.role === 'assistant' && m.updated_at > after);
  const newest = items.reduce((max, m) => Math.max(max, m.updated_at), after);
  return { items, has_more: false, next_after: newest + 1, next_rowid: 0 };
});

// ---------- 主动消息、语音 ----------
route('POST', '/api/send-prompt', ({ body }) => mutateGuest(s => {
  const id = String(body?.conversation_id || '');
  const user = s.profile.user_name || '你';
  const message = newMessage(s, 'assistant', pick([`${user}，在干嘛呢？`, '今天的计划做到哪一条啦？', '突然想起你，来打个招呼。'], nowSec()), { delivery: LOCAL });
  listOf(s, id).push(message);
  touch(s, id);
  logActivity(s, 'chat', '主动发了一条消息', 'companion');
  return message;
}));
route('POST', '/api/conversations/:id/messages/:mid/voice', () => fail(400, '游客模式没有连接语音服务，这个功能只在自己部署的后端上可用。'));
