/**
 * 游客模式：访客自带模型接入（可选）。
 *
 * - 配置（接口类型、Base URL、API Key、模型名）只存在访客自己浏览器的 localStorage，
 *   和游客数据分开存：不进导出数据、不随「重置示例数据」上传或打印，可一键清除。
 * - 填了配置后，浏览器直接请求访客配置的接口（流式），不经过任何中间服务器。
 * - 不填就走原来的本地示例回复。
 *
 * 安全约定：本文件任何地方都不 console 输出配置；报错文字里出现密钥会被替换成打码形式。
 */

export type ModelLinkKind = 'openai' | 'anthropic';
export type ModelLinkConfig = { kind: ModelLinkKind; baseUrl: string; apiKey: string; model: string };
/** 发给模型的工具声明（参数是 JSON Schema）。 */
export type ModelToolSpec = { name: string; description: string; parameters: Record<string, unknown> };
/** 模型要求调用的一次工具。 */
export type ModelToolCall = { id: string; name: string; arguments: Record<string, unknown> };
/** 本地执行完、交回模型的工具结果。 */
export type ModelToolResult = { id: string; name: string; content: string };
/**
 * 一轮对话。assistant 可以带 toolCalls（模型这一轮要调的工具），
 * user 可以带 toolResults（本地执行完交回模型的结果）。
 */
export type ChatTurn = { role: 'user' | 'assistant'; content: string; toolCalls?: ModelToolCall[]; toolResults?: ModelToolResult[] };
export type ChatPrompt = { system?: string; messages: ChatTurn[]; maxTokens?: number; tools?: ModelToolSpec[] };
/** 一次请求的结果：文字 + 模型要调的工具。 */
export type ChatReply = { text: string; toolCalls: ModelToolCall[] };

const STORAGE_KEY = 'weimian-guest-model-link';
const ANTHROPIC_VERSION = '2023-06-01';
const DEFAULT_MAX_TOKENS = 1024;
const listeners = new Set<() => void>();

export const MODEL_LINK_KINDS: Array<{ id: ModelLinkKind; label: string; hint: string }> = [
  { id: 'openai', label: 'OpenAI 兼容接口', hint: 'Base URL 一般填到版本号为止（例如以 /v1 结尾），会自动拼上 /chat/completions。' },
  { id: 'anthropic', label: 'Anthropic 接口', hint: 'Base URL 一般填到版本号为止（例如以 /v1 结尾），会自动拼上 /messages。' },
];

/** 模型接入出错：message 是给访客看的中文说明，已去掉密钥。 */
export class ModelLinkError extends Error {
  status: number | null;
  reason: 'config' | 'network' | 'auth' | 'not_found' | 'rate_limit' | 'server' | 'bad_request' | 'aborted' | 'protocol';
  constructor(reason: ModelLinkError['reason'], message: string, status: number | null = null) {
    super(message);
    this.name = 'ModelLinkError';
    this.reason = reason;
    this.status = status;
  }
}

// ---------- 存取 ----------

const isKind = (value: unknown): value is ModelLinkKind => value === 'openai' || value === 'anthropic';

/** 读本机保存的配置；没有、或者不完整时返回 null。 */
export function loadModelLink(): ModelLinkConfig | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as Partial<ModelLinkConfig>;
    if (!isKind(v.kind) || typeof v.baseUrl !== 'string' || typeof v.apiKey !== 'string' || typeof v.model !== 'string') return null;
    if (!v.baseUrl.trim() || !v.apiKey.trim() || !v.model.trim()) return null;
    return { kind: v.kind, baseUrl: v.baseUrl, apiKey: v.apiKey, model: v.model };
  } catch {
    return null;
  }
}

export const hasModelLink = (): boolean => loadModelLink() !== null;

/** 校验并保存到本机；返回规范化后的配置。校验不过抛 ModelLinkError('config')。 */
export function saveModelLink(input: ModelLinkConfig): ModelLinkConfig {
  const config = normalizeConfig(input);
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
  } catch {
    throw new ModelLinkError('config', '浏览器不允许保存到本地（可能是无痕模式或存储已满），配置没有保存。');
  }
  notify();
  return config;
}

/** 一键清除：从本机删掉配置，之后回到本地示例回复。 */
export function clearModelLink(): void {
  try { localStorage.removeItem(STORAGE_KEY); } catch { /* 无痕模式下本来就没存 */ }
  notify();
}

/** 配置变化（保存/清除）时通知页面；返回取消订阅函数。 */
export function onModelLinkChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
function notify(): void {
  listeners.forEach(listener => { try { listener(); } catch { /* 单个监听出错不影响别的 */ } });
}

/** 打码显示：只露前 3 位和后 4 位，太短就全打码。 */
export function maskKey(key: string): string {
  const k = key.trim();
  if (!k) return '';
  if (k.length <= 10) return '•'.repeat(8);
  return `${k.slice(0, 3)}${'•'.repeat(8)}${k.slice(-4)}`;
}

/** 把文字里出现的密钥替换成打码形式（用在报错信息上）。 */
export function redactKey(text: string, key: string | undefined | null): string {
  const k = (key || '').trim();
  if (!k || k.length < 4) return text;
  return text.split(k).join(maskKey(k));
}

// ---------- 校验与地址 ----------

const isLocalHost = (host: string) => host === 'localhost' || host === '127.0.0.1' || host === '[::1]';

export function normalizeConfig(input: ModelLinkConfig): ModelLinkConfig {
  if (!isKind(input.kind)) throw new ModelLinkError('config', '请选择接口类型。');
  const baseUrl = String(input.baseUrl || '').trim().replace(/\/+$/, '');
  const apiKey = String(input.apiKey || '').trim();
  const model = String(input.model || '').trim();
  if (!baseUrl) throw new ModelLinkError('config', '请填写 Base URL。');
  let url: URL;
  try { url = new URL(baseUrl); } catch { throw new ModelLinkError('config', 'Base URL 格式不对，应该以 https:// 开头。'); }
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && isLocalHost(url.hostname))) {
    throw new ModelLinkError('config', 'Base URL 必须是 https:// 地址（只有本机 localhost 可以用 http://），否则密钥会明文传输。');
  }
  if (url.search || url.hash) throw new ModelLinkError('config', 'Base URL 里不要带 ? 或 # 后面的参数，密钥请填在 API Key 栏。');
  if (!apiKey) throw new ModelLinkError('config', '请填写 API Key。');
  if (/\s/.test(apiKey)) throw new ModelLinkError('config', 'API Key 里有空格或换行，请检查是否复制完整。');
  if (!model) throw new ModelLinkError('config', '请填写模型名。');
  return { kind: input.kind, baseUrl, apiKey, model };
}

/** 拼出实际请求地址：已经写到具体接口就原样用，否则自动补上。 */
export function endpointOf(config: Pick<ModelLinkConfig, 'kind' | 'baseUrl'>): string {
  const base = config.baseUrl.trim().replace(/\/+$/, '');
  const tail = config.kind === 'openai' ? '/chat/completions' : '/messages';
  return base.endsWith(tail) ? base : `${base}${tail}`;
}

/** 构造请求（不发送）。导出给测试检查请求头和请求体。 */
export function buildRequest(config: ModelLinkConfig, prompt: ChatPrompt, stream: boolean): { url: string; init: RequestInit } {
  const maxTokens = prompt.maxTokens ?? DEFAULT_MAX_TOKENS;
  const turns = prompt.messages.filter(hasPayload);
  const tools = prompt.tools?.length ? prompt.tools : null;
  if (config.kind === 'openai') {
    const messages = [...(prompt.system ? [{ role: 'system', content: prompt.system }] : []), ...toOpenAiMessages(turns)];
    const toolPart = tools
      ? { tools: tools.map(t => ({ type: 'function', function: { name: t.name, description: t.description, parameters: t.parameters } })), tool_choice: 'auto' }
      : {};
    return {
      url: endpointOf(config),
      init: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${config.apiKey}` },
        body: JSON.stringify({ model: config.model, messages, stream, max_tokens: maxTokens, ...toolPart }),
      },
    };
  }
  const toolPart = tools ? { tools: tools.map(t => ({ name: t.name, description: t.description, input_schema: t.parameters })) } : {};
  return {
    url: endpointOf(config),
    init: {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': config.apiKey,
        'anthropic-version': ANTHROPIC_VERSION,
        // 不带这个头，Anthropic 接口会拒绝浏览器直接发来的跨域请求
        'anthropic-dangerous-direct-browser-access': 'true',
      },
      body: JSON.stringify({ model: config.model, max_tokens: maxTokens, stream, ...(prompt.system ? { system: prompt.system } : {}), messages: mergeTurns(turns), ...toolPart }),
    },
  };
}

const hasTools = (t: ChatTurn) => !!t.toolCalls?.length || !!t.toolResults?.length;
const hasPayload = (t: ChatTurn) => !!t.content.trim() || hasTools(t);

/** OpenAI：助手的工具调用放 tool_calls（arguments 是 JSON 字符串），每个结果是一条 role=tool 的消息。 */
function toOpenAiMessages(turns: ChatTurn[]): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = [];
  for (const t of turns) {
    if (t.role === 'assistant' && t.toolCalls?.length) {
      out.push({
        role: 'assistant',
        content: t.content.trim() ? t.content : null,
        tool_calls: t.toolCalls.map(c => ({ id: c.id, type: 'function', function: { name: c.name, arguments: JSON.stringify(c.arguments) } })),
      });
    } else if (t.role === 'user' && t.toolResults?.length) {
      t.toolResults.forEach(r => out.push({ role: 'tool', tool_call_id: r.id, content: r.content }));
      if (t.content.trim()) out.push({ role: 'user', content: t.content });
    } else {
      out.push({ role: t.role, content: t.content });
    }
  }
  return out;
}

type Block = Record<string, unknown>;
type AnthropicTurn = { role: ChatTurn['role']; content: string | Block[] };

/** Anthropic：工具结果是 user 里的 tool_result 块（必须排在最前），工具调用是 assistant 里的 tool_use 块。 */
function blocksOf(t: ChatTurn): Block[] {
  const blocks: Block[] = [];
  t.toolResults?.forEach(r => blocks.push({ type: 'tool_result', tool_use_id: r.id, content: r.content }));
  if (t.content.trim()) blocks.push({ type: 'text', text: t.content });
  t.toolCalls?.forEach(c => blocks.push({ type: 'tool_use', id: c.id, name: c.name, input: c.arguments }));
  return blocks;
}

const asBlocks = (content: string | Block[]): Block[] =>
  typeof content === 'string' ? (content.trim() ? [{ type: 'text', text: content }] : []) : content;
const resultsFirst = (blocks: Block[]) => [...blocks].sort((a, b) => Number(a.type !== 'tool_result') - Number(b.type !== 'tool_result'));

/** Anthropic 要求 user/assistant 交替且从 user 开始：合并连续同角色、去掉开头的助手消息。带工具的轮次改用内容块。 */
function mergeTurns(turns: ChatTurn[]): AnthropicTurn[] {
  const out: AnthropicTurn[] = [];
  for (const t of turns) {
    const last = out[out.length - 1];
    if (last && last.role === t.role) {
      if (!hasTools(t) && typeof last.content === 'string') last.content = `${last.content}\n${t.content}`;
      else last.content = resultsFirst([...asBlocks(last.content), ...blocksOf(t)]);
    } else {
      out.push({ role: t.role, content: hasTools(t) ? blocksOf(t) : t.content });
    }
  }
  while (out.length && out[0].role === 'assistant') out.shift();
  return out;
}

// ---------- 发送 ----------

/** 游客模式会接管 fetch；这里要拿到原生 fetch，避免访客的接口地址被本地模拟层截走。 */
function rawFetch(): typeof fetch {
  const current = globalThis.fetch as typeof fetch & { __weimianOriginal?: typeof fetch };
  return current.__weimianOriginal ?? current;
}

const isAbort = (error: unknown) => error instanceof DOMException && error.name === 'AbortError';

function httpError(status: number, detail: string, key: string): ModelLinkError {
  const tail = detail ? `（接口返回：${redactKey(detail, key).slice(0, 200)}）` : '';
  if (status === 401 || status === 403) return new ModelLinkError('auth', `密钥无效或没有权限（HTTP ${status}）。请检查 API Key 是否正确、是否过期，以及接口类型有没有选对。${tail}`, status);
  if (status === 404) return new ModelLinkError('not_found', `接口地址或模型名不对（HTTP 404）。请确认 Base URL 填到版本号为止（例如以 /v1 结尾），模型名拼写正确。${tail}`, status);
  if (status === 429) return new ModelLinkError('rate_limit', `请求太频繁或额度用完了（HTTP 429），稍后再试或检查账户余额。${tail}`, status);
  if (status >= 500) return new ModelLinkError('server', `模型服务那边出错了（HTTP ${status}），稍后再试。${tail}`, status);
  return new ModelLinkError('bad_request', `接口拒绝了这次请求（HTTP ${status}），可能是模型名不对或参数不被支持。${tail}`, status);
}

const NETWORK_HINT = '浏览器没能连上你填的接口。常见原因：① Base URL 写错或网络不通；② 这个接口不允许网页直接跨域访问（CORS）——有些服务只能从服务器端调用，浏览器会直接拦下请求；③ 用了 http:// 地址被浏览器拦截。可以换一个支持浏览器直连的接口地址再试。';

async function send(config: ModelLinkConfig, prompt: ChatPrompt, stream: boolean, signal?: AbortSignal | null): Promise<Response> {
  const checked = normalizeConfig(config);
  const { url, init } = buildRequest(checked, prompt, stream);
  let response: Response;
  try {
    response = await rawFetch()(url, { ...init, signal: signal ?? undefined, credentials: 'omit', referrerPolicy: 'no-referrer' });
  } catch (error) {
    if (isAbort(error)) throw new ModelLinkError('aborted', '已停止生成。');
    throw new ModelLinkError('network', NETWORK_HINT);
  }
  if (!response.ok) {
    let detail = '';
    try {
      const text = await response.text();
      try {
        const parsed = JSON.parse(text) as { error?: { message?: string } | string; message?: string };
        detail = typeof parsed.error === 'string' ? parsed.error : parsed.error?.message || parsed.message || text;
      } catch { detail = text; }
    } catch { /* 读不到错误内容就只报状态码 */ }
    throw httpError(response.status, detail.trim(), checked.apiKey);
  }
  return response;
}

/** 从一条 SSE data 里取出新增文字；遇到接口报错抛出。 */
export function deltaOf(kind: ModelLinkKind, data: string): string {
  if (!data || data === '[DONE]') return '';
  let event: any;
  try { event = JSON.parse(data); } catch { return ''; }
  if (event?.error) {
    const message = typeof event.error === 'string' ? event.error : event.error.message || '未知错误';
    throw new ModelLinkError('server', `模型在生成过程中报错：${String(message).slice(0, 200)}`);
  }
  if (kind === 'openai') return String(event?.choices?.[0]?.delta?.content ?? '');
  if (event?.type === 'content_block_delta' && event.delta?.type === 'text_delta') return String(event.delta.text ?? '');
  return '';
}

type PendingCall = { id: string; name: string; args: string };

/** 解析工具参数；不是 JSON 对象就当空参数（本地执行时会报缺参数，记在运行记录里）。 */
export function parseToolArgs(text: unknown): Record<string, unknown> {
  if (text && typeof text === 'object' && !Array.isArray(text)) return text as Record<string, unknown>;
  if (typeof text !== 'string' || !text.trim()) return {};
  try {
    const value = JSON.parse(text);
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

/** 从一条 SSE data 里收集工具调用片段：OpenAI 的 delta.tool_calls，Anthropic 的 tool_use 内容块和 input_json_delta。 */
export function collectToolDelta(kind: ModelLinkKind, data: string, acc: Map<number, PendingCall>): void {
  if (!data || data === '[DONE]') return;
  let event: any;
  try { event = JSON.parse(data); } catch { return; }
  if (kind === 'openai') {
    const list = event?.choices?.[0]?.delta?.tool_calls;
    if (!Array.isArray(list)) return;
    list.forEach((c: any, i: number) => {
      const index = typeof c?.index === 'number' ? c.index : i;
      const cur = acc.get(index) || { id: '', name: '', args: '' };
      if (c?.id) cur.id = String(c.id);
      if (c?.function?.name && !cur.name) cur.name = String(c.function.name);
      if (c?.function?.arguments) cur.args += String(c.function.arguments);
      acc.set(index, cur);
    });
    return;
  }
  const index = Number(event?.index) || 0;
  if (event?.type === 'content_block_start' && event.content_block?.type === 'tool_use') {
    const input = event.content_block.input;
    const args = input && typeof input === 'object' && Object.keys(input).length ? JSON.stringify(input) : '';
    acc.set(index, { id: String(event.content_block.id || ''), name: String(event.content_block.name || ''), args });
  } else if (event?.type === 'content_block_delta' && event.delta?.type === 'input_json_delta') {
    const cur = acc.get(index);
    if (cur) cur.args += String(event.delta.partial_json ?? '');
  }
}

function finishToolCalls(acc: Map<number, PendingCall>): ModelToolCall[] {
  return [...acc.entries()]
    .sort((a, b) => a[0] - b[0])
    .filter(([, c]) => c.name)
    .map(([i, c]) => ({ id: c.id || `call_${i}`, name: c.name, arguments: parseToolArgs(c.args) }));
}

function toolCallsOfJson(kind: ModelLinkKind, value: any): ModelToolCall[] {
  if (!value) return [];
  if (kind === 'openai') {
    const list = value?.choices?.[0]?.message?.tool_calls;
    if (!Array.isArray(list)) return [];
    return list
      .filter((c: any) => c?.function?.name)
      .map((c: any, i: number) => ({ id: String(c.id || `call_${i}`), name: String(c.function.name), arguments: parseToolArgs(c.function.arguments) }));
  }
  if (!Array.isArray(value?.content)) return [];
  return value.content
    .filter((b: any) => b?.type === 'tool_use' && b.name)
    .map((b: any, i: number) => ({ id: String(b.id || `call_${i}`), name: String(b.name), arguments: parseToolArgs(b.input) }));
}

/** 只要文字的流式对话（不带工具），返回完整回复。 */
export async function streamChat(
  config: ModelLinkConfig,
  prompt: ChatPrompt,
  onDelta: (text: string) => void,
  signal?: AbortSignal | null,
): Promise<string> {
  return (await streamChatTurn(config, prompt, onDelta, signal)).text;
}

/**
 * 流式对话的一轮：每收到一段文字就回调 onDelta，结束时返回完整文字和模型要调的工具。
 * 接口不支持流式、直接返回整段 JSON 时也能处理。
 */
export async function streamChatTurn(
  config: ModelLinkConfig,
  prompt: ChatPrompt,
  onDelta: (text: string) => void,
  signal?: AbortSignal | null,
): Promise<ChatReply> {
  const response = await send(config, prompt, true, signal);
  const type = response.headers.get('Content-Type') || '';
  if (!response.body || type.includes('application/json')) {
    const value = await response.json().catch(() => null);
    const text = textOfJson(config.kind, value);
    if (text) onDelta(text);
    return { text, toolCalls: toolCallsOfJson(config.kind, value) };
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const pending = new Map<number, PendingCall>();
  let buffer = '';
  let full = '';
  const handleLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed.startsWith('data:')) return;
    const data = trimmed.slice(5).trim();
    const piece = deltaOf(config.kind, data);
    if (piece) { full += piece; onDelta(piece); }
    collectToolDelta(config.kind, data, pending);
  };
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() || '';
      lines.forEach(handleLine);
      if (done) break;
    }
    if (buffer) handleLine(buffer);
  } catch (error) {
    if (error instanceof ModelLinkError) throw error;
    if (isAbort(error)) throw new ModelLinkError('aborted', '已停止生成。');
    throw new ModelLinkError('network', '回复传到一半连接断开了，已经收到的内容会保留。');
  }
  const toolCalls = finishToolCalls(pending);
  if (!full && !toolCalls.length) throw new ModelLinkError('protocol', '接口返回了空回复。请确认接口类型选对了（OpenAI 兼容 / Anthropic），以及模型名正确。');
  return { text: full, toolCalls };
}

function textOfJson(kind: ModelLinkKind, value: any): string {
  if (!value) return '';
  if (kind === 'openai') return String(value?.choices?.[0]?.message?.content ?? '');
  if (Array.isArray(value?.content)) return value.content.filter((b: any) => b?.type === 'text').map((b: any) => String(b.text ?? '')).join('');
  return '';
}

/** 一次性拿完整回复（记忆整理等不需要逐字显示的场景）。 */
export function completeChat(config: ModelLinkConfig, prompt: ChatPrompt, signal?: AbortSignal | null): Promise<string> {
  return streamChat(config, prompt, () => undefined, signal);
}

/** 「测试连接」：发一句很短的话，15 秒没回应算超时。 */
export async function testModelLink(config: ModelLinkConfig): Promise<{ ok: true; sample: string; ms: number }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  const started = Date.now();
  try {
    const sample = await completeChat(config, { messages: [{ role: 'user', content: '请只回复两个字：你好' }], maxTokens: 16 }, controller.signal);
    return { ok: true, sample: sample.trim().slice(0, 40), ms: Date.now() - started };
  } catch (error) {
    if (error instanceof ModelLinkError && error.reason === 'aborted') throw new ModelLinkError('network', `15 秒内没有收到回应。${NETWORK_HINT}`);
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

/** 把任意错误变成给访客看的中文说明（已去掉密钥），页面上统一用这个展示。 */
export function describeModelLinkError(error: unknown, config?: ModelLinkConfig | null): string {
  const text = error instanceof ModelLinkError ? error.message : `模型接入出错：${error instanceof Error ? error.message : String(error)}`;
  return redactKey(text, config?.apiKey);
}
