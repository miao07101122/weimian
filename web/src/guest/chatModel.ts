/**
 * 游客模式：访客配置了模型接入（modelLink.ts）时，聊天回复改由浏览器直接请求访客的模型接口。
 *
 * 流程：
 * 1. beginModelReply（在 mutateGuest 里调用）：处理「记住…」「加个计划…」这类本地动作，
 *    用人设、记忆、计划拼系统提示词，截取历史，先存一条 status=streaming 的空助手消息；
 * 2. modelStreamResponse / startModelReplyJob：流式请求模型，按 NDJSON（start → tool → delta… → done）吐给聊天页，
 *    过程中定时把已生成的内容写回本地，中途停止或断线也保留已收到的部分；
 * 3. 出错时发 {type:'error'}，给中文说明（已去掉密钥），不让页面白屏。
 *
 * 安全约定：不在任何地方 console 输出配置或请求内容。
 */
import { dayOf, nowSec, type GuestMemory, type GuestState } from './seed';
import { mutateGuest, nextGuestId } from './store';
import { logActivity } from './mockApi';
import {
  describeModelLinkError, ModelLinkError, streamChatTurn,
  type ChatPrompt, type ChatTurn, type ModelLinkConfig, type ModelToolResult, type ModelToolSpec,
} from './modelLink';
import { draftFromChat, routeIntents, runTool, TOOL_SPECS, toolAllowed } from './memoryTools';
import type { WeimianMessage, WeimianToolRun } from '../lib/weimianBackend';

/** 用真实模型生成的消息标记；本地示例回复是 guest_local。 */
export const MODEL_DELIVERY = 'guest_model';
const DEMO_NOTICE = /（游客模式：这是浏览器本地生成的示例回复，没有调用真实模型。）/g;
const SAVE_EVERY_MS = 800;
const MAX_MEMORIES = 20;
/** 一次回复里最多来回调几轮工具；最后一轮不再给工具，逼模型给出文字。 */
export const MAX_TOOL_ROUNDS = 3;
const TOOL_RESULT_LIMIT = 4000;

export type ModelReplyPlan = {
  config: ModelLinkConfig;
  conversationId: string;
  messageId: string;
  prompt: ChatPrompt;
  tools: WeimianToolRun[];
};

// ---------- 本地动作（和示例回复共用同一套规则） ----------

export type LocalActions = { notes: string[]; tools: WeimianToolRun[] };

/**
 * 明确的指令（「记住…」「加个计划…」）先在本地用真实工具执行，再告诉模型已经做了；
 * 没有指令的日常、情绪、事件整理成记忆稿进「待处理」。直接改 draft。
 * 其余工具（翻记忆、写记忆等）交给模型自己决定调不调。
 */
export function applyLocalActions(s: GuestState, text: string): LocalActions {
  const notes: string[] = [];
  const tools: WeimianToolRun[] = [];
  const intents = routeIntents(text).filter(i => i.name === 'keep_in_mind' || i.name === 'add_plan');
  for (const intent of intents) {
    const run = runTool(s, intent.name, intent.args);
    tools.push(run);
    if (run.status !== 'complete') continue;
    if (intent.name === 'keep_in_mind') notes.push(`已经把「${String(intent.args.text)}」记进了随身记忆（不用再调 keep_in_mind）`);
    else notes.push(`已经把「${String(intent.args.title)}」加进了计划本（不用再调 add_plan）`);
  }
  if (!intents.length) {
    const draft = draftFromChat(s, text);
    if (draft) notes.push(`把这件事整理成了一份记忆稿「${draft.title}」，放在「记忆 → 待处理」里等对方确认`);
  }
  return { notes, tools };
}

/** 发给模型的工具声明：按「工具权限」去掉被禁止的。 */
export function modelToolSpecs(s: GuestState): ModelToolSpec[] {
  return TOOL_SPECS.filter(t => toolAllowed(s, t.name)).map(t => ({
    name: t.name,
    description: t.description,
    parameters: { type: 'object', properties: t.params, required: t.required },
  }));
}

const TOOL_HINT = '你可以调用工具：翻记忆、读记忆、写记忆、改记忆、看记忆概况、处理记忆稿、看线索、随身记着、加计划。对方提到以前的事而你不确定时，先翻记忆再回答；值得长期记住的事用写记忆。根据工具结果自然地回复，不要把工具名和参数念给对方听，也不要编造工具没返回的内容。';

function toolResultText(run: WeimianToolRun): string {
  const base = (run.result && typeof run.result === 'object' ? run.result : {}) as Record<string, unknown>;
  const value = run.error ? { ...base, error: run.error } : base;
  return JSON.stringify(value).slice(0, TOOL_RESULT_LIMIT);
}

// ---------- 提示词 ----------

function timeText(timezone?: string): string {
  try {
    return new Date().toLocaleString('zh-CN', { timeZone: timezone || undefined, dateStyle: 'full', timeStyle: 'short' });
  } catch {
    return new Date().toLocaleString('zh-CN');
  }
}

function pickMemories(memories: GuestMemory[]): GuestMemory[] {
  const usable = memories.filter(m => !m.quiet && !m.doubt);
  const rank = (m: GuestMemory) => (m.kind === 'carry' ? 0 : m.favorite ? 1 : 2);
  return [...usable].sort((a, b) => rank(a) - rank(b) || b.updated_at - a.updated_at).slice(0, MAX_MEMORIES);
}

/** 用人设、记忆、今天的计划、表情包拼系统提示词。 */
export function buildSystemPrompt(s: GuestState, notes: string[] = []): string {
  const p = s.profile;
  const user = p.user_name || '对方';
  const lines: string[] = [`你是「${p.name}」。`, p.persona?.trim() || '', `正在和你聊天的人是${user}。`];
  if (s.settings.time_awareness_enabled !== false) lines.push(`现在是 ${timeText(s.settings.timezone)}。`);

  const memories = pickMemories(s.memories);
  if (memories.length) {
    lines.push('', `你记得关于${user}的这些事：`);
    memories.forEach(m => lines.push(`- ${m.title}：${m.body.slice(0, 200)}`));
  }
  const today = dayOf(nowSec());
  const plans = s.plans.filter(x => x.scope === 'daily' && x.period === today && x.status === 'pending');
  if (plans.length) {
    lines.push('', `${user}今天计划本上还没做完的：`);
    plans.slice(0, 10).forEach(x => lines.push(`- ${x.title}`));
  }
  if (s.settings.response_sticker_mode !== 'none' && s.stickers.length) {
    lines.push('', `需要的话可以在回复里单独写 [表情包:名字] 发一个表情包，可用的名字：${s.stickers.slice(0, 30).map(x => x.name).join('、')}。不要编造列表外的名字。`);
  }
  if (notes.length) lines.push('', `你刚才已经替${user}做了：${notes.join('；')}。在回复里自然地告诉对方。`);
  lines.push('', '保持上面的角色设定，用中文口语回复，像发消息一样简短自然，不要用 Markdown 标题和列表。');
  return lines.filter((line, i, all) => line !== '' || (i > 0 && all[i - 1] !== '')).join('\n').trim();
}

/** 截取最近 context_rounds 轮的历史（一轮 = 一问一答），去掉演示提示和没完成的消息。 */
export function historyFor(list: WeimianMessage[], rounds: number): ChatTurn[] {
  const limit = Math.max(2, Math.min(80, Math.round(rounds || 10) * 2));
  const turns: ChatTurn[] = [];
  for (const m of list) {
    if (m.role !== 'user' && m.role !== 'assistant') continue;
    if (m.status === 'streaming' || m.status === 'failed' || m.status === 'cancelled') continue;
    if (m.content_type && m.content_type !== 'text') continue;
    let content = m.content.replace(DEMO_NOTICE, '').trim();
    if (!content) continue;
    if (m.quoted_text) content = `（引用：${String(m.quoted_text).slice(0, 120)}）\n${content}`;
    turns.push({ role: m.role, content });
  }
  return turns.slice(-limit);
}

// ---------- 本地写回 ----------

function touch(s: GuestState, convId: string): void {
  const conv = s.conversations.find(c => c.id === convId);
  if (!conv) return;
  const last = [...(s.messages[convId] || [])].reverse().find(m => (m.role === 'user' || m.role === 'assistant') && m.content);
  conv.preview = last ? last.content.slice(0, 60) : null;
  conv.updated_at = last ? last.updated_at : nowSec();
}

function pendingUserText(list: WeimianMessage[]): string[] {
  const out: string[] = [];
  for (let i = list.length - 1; i >= 0; i -= 1) {
    if (list[i].role === 'assistant') break;
    if (list[i].role === 'user') out.unshift(list[i].content);
  }
  return out;
}

/**
 * 在 mutateGuest 里调用：做本地动作、拼提示词、先存一条空的流式助手消息。
 * 没有等待回复的用户消息时返回 null。
 */
export function beginModelReply(s: GuestState, convId: string, config: ModelLinkConfig): ModelReplyPlan | null {
  const list = (s.messages[convId] ||= []);
  const pending = pendingUserText(list);
  if (!pending.length) return null;
  const { notes, tools } = applyLocalActions(s, pending.join('\n'));
  const specs = modelToolSpecs(s);
  const system = buildSystemPrompt(s, notes);
  const prompt: ChatPrompt = {
    system: specs.length ? `${system}\n\n${TOOL_HINT}` : system,
    messages: historyFor(list, Number(s.settings.context_rounds) || 10),
    ...(specs.length ? { tools: specs } : {}),
  };
  const at = nowSec();
  const message: WeimianMessage = {
    id: nextGuestId(s, 'msg'), role: 'assistant', content: '', content_type: 'text', status: 'streaming',
    created_at: at, updated_at: at, tool_runs: tools, delivery: MODEL_DELIVERY,
  };
  list.push(message);
  // 计划里另存一份副本，后续轮次往里追加工具记录时不直接碰本地状态里的数组
  return { config, conversationId: convId, messageId: message.id, prompt, tools: [...tools] };
}

const saveContent = (plan: ModelReplyPlan, content: string) => mutateGuest(s => {
  const m = (s.messages[plan.conversationId] || []).find(x => x.id === plan.messageId);
  if (m && m.status === 'streaming') { m.content = content; m.updated_at = nowSec(); }
});

/** 收尾：有内容（或工具已经跑过）就标成完成；什么都没有就删掉这条空消息。 */
const finish = (plan: ModelReplyPlan, content: string, failure: string | null) => mutateGuest(s => {
  const list = s.messages[plan.conversationId] || [];
  const m = list.find(x => x.id === plan.messageId);
  if (m) {
    if (content || plan.tools.length) {
      m.content = content || '（用了工具，但模型没有给出文字回复。）';
      m.tool_runs = [...plan.tools];
      m.status = 'complete';
      m.updated_at = nowSec();
    } else s.messages[plan.conversationId] = list.filter(x => x.id !== plan.messageId);
  }
  touch(s, plan.conversationId);
  if (failure) logActivity(s, 'chat', `模型回复没成功：${failure.slice(0, 60)}`, 'system');
});

export type ModelRunResult = { content: string; error: string | null; aborted: boolean };

/** 在本地执行模型要求的一次工具调用，并把运行记录挂到这条助手消息上。 */
async function runModelTool(plan: ModelReplyPlan, name: string, args: Record<string, unknown>, round: number): Promise<WeimianToolRun | null> {
  const box: { run?: WeimianToolRun } = {};
  await mutateGuest(s => {
    const run = runTool(s, name, args, round);
    box.run = run;
    plan.tools.push(run);
    const m = (s.messages[plan.conversationId] || []).find(x => x.id === plan.messageId);
    if (m) m.tool_runs = [...plan.tools];
  });
  return box.run ?? null;
}

/**
 * 请求模型并定时写回本地；不会抛错，结果里带中文报错。
 * 模型要调工具时：本地执行 → 把结果交回模型 → 模型接着回复，最多 MAX_TOOL_ROUNDS 轮。
 */
export async function runModelReply(
  plan: ModelReplyPlan,
  onDelta: (text: string) => void,
  signal?: AbortSignal | null,
  onTool?: (run: WeimianToolRun) => void,
): Promise<ModelRunResult> {
  let content = '';
  let lastSave = Date.now();
  let saving: Promise<void> = Promise.resolve();
  let error: string | null = null;
  let aborted = false;
  let needBreak = false;
  const messages: ChatTurn[] = [...plan.prompt.messages];
  const emit = (piece: string) => {
    if (needBreak && content) { content += '\n'; onDelta('\n'); }
    needBreak = false;
    content += piece;
    onDelta(piece);
    if (Date.now() - lastSave >= SAVE_EVERY_MS) {
      lastSave = Date.now();
      const snapshot = content;
      saving = saving.then(() => saveContent(plan, snapshot)).catch(() => undefined);
    }
  };
  try {
    for (let round = 0; round <= MAX_TOOL_ROUNDS; round += 1) {
      if (signal?.aborted) throw new ModelLinkError('aborted', '已停止生成。');
      const lastRound = round === MAX_TOOL_ROUNDS;
      let roundText = '';
      const reply = await streamChatTurn(
        plan.config,
        { ...plan.prompt, messages, tools: lastRound ? undefined : plan.prompt.tools },
        piece => { roundText += piece; emit(piece); },
        signal,
      );
      if (!reply.toolCalls.length || lastRound) break;
      const results: ModelToolResult[] = [];
      for (const call of reply.toolCalls) {
        const run = await runModelTool(plan, call.name, call.arguments, round + 1);
        if (run) onTool?.(run);
        results.push({ id: call.id, name: call.name, content: run ? toolResultText(run) : JSON.stringify({ ok: false, error: '本地没能执行这个工具' }) });
      }
      messages.push({ role: 'assistant', content: roundText, toolCalls: reply.toolCalls });
      messages.push({ role: 'user', content: '', toolResults: results });
      needBreak = true;
    }
  } catch (reason) {
    if (reason instanceof ModelLinkError && reason.reason === 'aborted') aborted = true;
    else error = describeModelLinkError(reason, plan.config);
  }
  await saving;
  await finish(plan, content, error).catch(() => undefined);
  return { content, error, aborted };
}

/** 把模型回复变成聊天页能读的 NDJSON 流。start 等收到第一个字再发，失败时页面上不会留一个空气泡。 */
export function modelStreamResponse(plan: ModelReplyPlan, signal?: AbortSignal | null): Response {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    async start(controller) {
      let open = true;
      const send = (event: Record<string, unknown>) => {
        if (!open) return;
        try { controller.enqueue(enc.encode(`${JSON.stringify(event)}\n`)); } catch { open = false; }
      };
      let started = false;
      const ensureStart = () => {
        if (started) return;
        started = true;
        send({ type: 'start', assistant_message_id: plan.messageId });
        plan.tools.forEach(run => send({ type: 'tool', name: run.tool_name, status: run.status }));
      };
      const result = await runModelReply(
        plan,
        piece => { ensureStart(); send({ type: 'delta', content: piece }); },
        signal,
        // 还没开始时 ensureStart 会把已有的工具记录（含这一条）一起发出去，不重复发
        run => { if (started) send({ type: 'tool', name: run.tool_name, status: run.status }); else ensureStart(); },
      );
      if (result.error) send({ type: 'error', message: result.content ? `${result.error}（已收到的部分已保留）` : result.error });
      if (started) send({ type: 'done', content_type: 'text' });
      if (open) { try { controller.close(); } catch { /* 页面已经断开 */ } }
    },
  });
  return new Response(body, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } });
}

// ---------- 后台回复任务（只在这个浏览器标签页里跑，状态放内存） ----------

type Job = { id: string; status: 'running' | 'succeeded' | 'failed' | 'cancelled'; conversation_id: string; error: string | null; controller: AbortController };
const jobs = new Map<string, Job>();
let jobSeq = 0;

const publicJob = (job: Job) => ({ id: job.id, status: job.status, conversation_id: job.conversation_id, error: job.error });

export function startModelReplyJob(plan: ModelReplyPlan): ReturnType<typeof publicJob> {
  jobSeq += 1;
  const job: Job = { id: `job-model-${jobSeq}`, status: 'running', conversation_id: plan.conversationId, error: null, controller: new AbortController() };
  jobs.set(job.id, job);
  void runModelReply(plan, () => undefined, job.controller.signal).then(result => {
    if (result.aborted) job.status = 'cancelled';
    else if (result.error) { job.status = result.content ? 'succeeded' : 'failed'; job.error = result.error; }
    else job.status = 'succeeded';
  });
  return publicJob(job);
}

export function modelReplyJob(id: string): ReturnType<typeof publicJob> | null {
  const job = jobs.get(id);
  return job ? publicJob(job) : null;
}

export function activeModelReplyJob(conversationId: string): ReturnType<typeof publicJob> | null {
  for (const job of jobs.values()) if (job.conversation_id === conversationId && job.status === 'running') return publicJob(job);
  return null;
}

export function cancelModelReplyJobs(conversationId: string): number {
  let cancelled = 0;
  for (const job of jobs.values()) {
    if (job.conversation_id === conversationId && job.status === 'running') { job.controller.abort(); cancelled += 1; }
  }
  return cancelled;
}

/** 只给测试用：清空内存里的后台任务。 */
export function __resetModelJobsForTests(): void {
  jobs.forEach(job => job.controller.abort());
  jobs.clear();
  jobSeq = 0;
}
