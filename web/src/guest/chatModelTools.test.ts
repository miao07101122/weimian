import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { __setGuestBackendForTests, guestState, memoryBackend } from './store';
import { handleGuestRequest } from './mockApi';
import './chatMock';
import { __resetModelJobsForTests, MAX_TOOL_ROUNDS, modelToolSpecs } from './chatModel';
import { __resetExtraCacheForTests } from './memoryExtra';
import { clearModelLink, saveModelLink } from './modelLink';

// 测试专用的假密钥，不对应任何真实账号
const KEY = 'test-key-abcdefghijklmnop-3333';
const realFetch = globalThis.fetch;
type R = Record<string, any>;

/** 按给定的 data 事件拼一条 SSE 响应。 */
const sseOf = (events: unknown[], done = true) => {
  const enc = new TextEncoder();
  return new Response(new ReadableStream<Uint8Array>({
    start(c) {
      events.forEach(e => c.enqueue(enc.encode(`data: ${JSON.stringify(e)}\n\n`)));
      if (done) c.enqueue(enc.encode('data: [DONE]\n\n'));
      c.close();
    },
  }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
};
const openaiText = (text: string) => sseOf([{ choices: [{ delta: { content: text } }] }]);
/** OpenAI：一次工具调用，参数拆成几段流过来。 */
const openaiTool = (id: string, name: string, argPieces: string[]) => sseOf([
  { choices: [{ delta: { tool_calls: [{ index: 0, id, type: 'function', function: { name, arguments: '' } }] } }] },
  ...argPieces.map(p => ({ choices: [{ delta: { tool_calls: [{ index: 0, function: { arguments: p } }] } }] })),
  { choices: [{ delta: {}, finish_reason: 'tool_calls' }] },
]);
const anthropicText = (text: string) => sseOf([
  { type: 'message_start', message: { id: 'msg_2' } },
  { type: 'content_block_start', index: 0, content_block: { type: 'text', text: '' } },
  { type: 'content_block_delta', index: 0, delta: { type: 'text_delta', text } },
  { type: 'content_block_stop', index: 0 },
  { type: 'message_stop' },
], false);

const call = (method: string, path: string, body?: unknown) =>
  handleGuestRequest(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }) as Promise<Response>;
const events = async (res: Response) => (await res.text()).split('\n').filter(Boolean).map(l => JSON.parse(l) as R);
const bodyOf = (mock: ReturnType<typeof vi.fn>, i: number) => JSON.parse(String((mock.mock.calls[i] as unknown as [string, RequestInit])[1].body)) as R;

async function newConversation(): Promise<string> {
  return (await (await call('POST', '/api/conversations', { title: '工具测试' })).json()).id;
}

beforeEach(() => {
  localStorage.clear();
  __setGuestBackendForTests(memoryBackend());
  __resetExtraCacheForTests();
  __resetModelJobsForTests();
});
afterEach(() => {
  globalThis.fetch = realFetch;
  clearModelLink();
  vi.restoreAllMocks();
});

describe('游客聊天：模型调用本地工具', () => {
  it('OpenAI：流式 tool_calls 拼成完整调用，本地执行后把结果交回模型再回复', async () => {
    saveModelLink({ kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    const replies = [openaiTool('call_a', 'keep_in_mind', ['{"text":"明天', '出门带伞"}']), openaiText('记好啦')];
    const fetchMock = vi.fn(async () => replies.shift()!);
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();

    const list = await events(await call('POST', `/api/conversations/${id}/messages`, { content: '帮我留意一下天气' }));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(list.some(e => e.type === 'tool' && e.name === 'keep_in_mind' && e.status === 'complete')).toBe(true);
    expect(list.at(-1)?.type).toBe('done');

    const first = bodyOf(fetchMock, 0);
    expect(first.tool_choice).toBe('auto');
    expect(first.tools.map((t: R) => t.function.name)).toEqual(expect.arrayContaining(['search_memory', 'write_memory', 'keep_in_mind', 'add_plan']));
    expect(first.tools[0].type).toBe('function');

    const second = bodyOf(fetchMock, 1);
    const assistant = second.messages.find((m: R) => m.role === 'assistant' && m.tool_calls);
    expect(assistant.tool_calls[0]).toMatchObject({ id: 'call_a', type: 'function', function: { name: 'keep_in_mind' } });
    expect(JSON.parse(assistant.tool_calls[0].function.arguments)).toEqual({ text: '明天出门带伞' });
    const toolMsg = second.messages.find((m: R) => m.role === 'tool');
    expect(toolMsg.tool_call_id).toBe('call_a');
    expect(JSON.parse(toolMsg.content)).toMatchObject({ ok: true, status: 'kept' });

    const s = await guestState();
    expect(s.memories.some(m => m.kind === 'carry' && m.body === '明天出门带伞')).toBe(true);
    const saved = s.messages[id].at(-1)!;
    expect(saved).toMatchObject({ role: 'assistant', content: '记好啦', status: 'complete' });
    expect(saved.tool_runs?.map(r => [r.tool_name, r.round_index])).toEqual([['keep_in_mind', 1]]);
  });

  it('Anthropic：tool_use 块 + input_json_delta 拼参数，结果用 tool_result 块交回', async () => {
    saveModelLink({ kind: 'anthropic', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    const replies = [
      sseOf([
        { type: 'message_start', message: { id: 'msg_1' } },
        { type: 'content_block_start', index: 0, content_block: { type: 'text', text: '' } },
        { type: 'content_block_delta', index: 0, delta: { type: 'text_delta', text: '我翻翻看。' } },
        { type: 'content_block_stop', index: 0 },
        { type: 'content_block_start', index: 1, content_block: { type: 'tool_use', id: 'tu_1', name: 'search_memory', input: {} } },
        { type: 'content_block_delta', index: 1, delta: { type: 'input_json_delta', partial_json: '{"query":' } },
        { type: 'content_block_delta', index: 1, delta: { type: 'input_json_delta', partial_json: '"向日葵"}' } },
        { type: 'content_block_stop', index: 1 },
        { type: 'message_delta', delta: { stop_reason: 'tool_use' } },
        { type: 'message_stop' },
      ], false),
      anthropicText('想起来了'),
    ];
    const fetchMock = vi.fn(async () => replies.shift()!);
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();

    await events(await call('POST', `/api/conversations/${id}/messages`, { content: '向日葵那件事你有印象吗' }));
    expect(fetchMock).toHaveBeenCalledTimes(2);

    const first = bodyOf(fetchMock, 0);
    const spec = first.tools.find((t: R) => t.name === 'search_memory');
    expect(spec.input_schema).toMatchObject({ type: 'object', required: ['query'] });

    const second = bodyOf(fetchMock, 1);
    const msgs = second.messages as R[];
    expect(msgs[0].role).toBe('user');
    const assistant = msgs.find(m => m.role === 'assistant' && Array.isArray(m.content))!;
    expect(assistant.content).toEqual(expect.arrayContaining([
      { type: 'text', text: '我翻翻看。' },
      { type: 'tool_use', id: 'tu_1', name: 'search_memory', input: { query: '向日葵' } },
    ]));
    const last = msgs.at(-1)!;
    expect(last.role).toBe('user');
    expect(last.content[0]).toMatchObject({ type: 'tool_result', tool_use_id: 'tu_1' });
    // 角色必须交替
    msgs.forEach((m, i) => { if (i) expect(m.role).not.toBe(msgs[i - 1].role); });

    const saved = (await guestState()).messages[id].at(-1)!;
    expect(saved.content).toBe('我翻翻看。\n想起来了');
    expect(saved.tool_runs?.[0]).toMatchObject({ tool_name: 'search_memory', arguments: { query: '向日葵' }, status: 'complete' });
  });

  it('在工具权限里禁止的工具不会发给模型', async () => {
    saveModelLink({ kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    expect((await call('PUT', '/api/tools/write_memory/permission', { permission: 'deny' })).status).toBe(200);
    const fetchMock = vi.fn(async () => openaiText('好的'));
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();
    await events(await call('POST', `/api/conversations/${id}/messages`, { content: '在吗' }));
    const names = bodyOf(fetchMock, 0).tools.map((t: R) => t.function.name);
    expect(names).not.toContain('write_memory');
    expect(names).toContain('search_memory');
    expect(modelToolSpecs(await guestState()).some(t => t.name === 'write_memory')).toBe(false);
  });

  it(`模型一直要调工具时最多来回 ${MAX_TOOL_ROUNDS} 轮，最后一轮不带工具，工具记录保留`, async () => {
    saveModelLink({ kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    let n = 0;
    const fetchMock = vi.fn(async () => { n += 1; return openaiTool(`call_${n}`, 'memory_stats', ['{"view":"overview"}']); });
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();

    const list = await events(await call('POST', `/api/conversations/${id}/messages`, { content: '看看你记了多少' }));
    expect(fetchMock).toHaveBeenCalledTimes(MAX_TOOL_ROUNDS + 1);
    expect(bodyOf(fetchMock, MAX_TOOL_ROUNDS).tools).toBeUndefined();
    expect(bodyOf(fetchMock, MAX_TOOL_ROUNDS - 1).tools.length).toBeGreaterThan(0);
    expect(list.filter(e => e.type === 'tool' && e.name === 'memory_stats')).toHaveLength(MAX_TOOL_ROUNDS);

    const saved = (await guestState()).messages[id].at(-1)!;
    expect(saved.status).toBe('complete');
    expect(saved.content).toContain('用了工具');
    expect(saved.tool_runs?.map(r => r.round_index)).toEqual([1, 2, 3]);
  });

  it('工具声明的 required 都在参数里', async () => {
    for (const spec of modelToolSpecs(await guestState())) {
      const p = spec.parameters as { type: string; properties: R; required: string[] };
      expect(p.type).toBe('object');
      p.required.forEach(k => expect(Object.keys(p.properties)).toContain(k));
    }
  });
});
