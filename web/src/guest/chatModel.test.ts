import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { __setGuestBackendForTests, guestState, memoryBackend } from './store';
import { handleGuestRequest } from './mockApi';
import './chatMock';
import { __resetModelJobsForTests, historyFor, MODEL_DELIVERY } from './chatModel';
import { clearModelLink, saveModelLink } from './modelLink';
import type { WeimianMessage } from '../lib/weimianBackend';

// 测试专用的假密钥，不对应任何真实账号
const KEY = 'test-key-abcdefghijklmnop-2222';
const realFetch = globalThis.fetch;

const sse = (pieces: string[]) => {
  const enc = new TextEncoder();
  return new Response(new ReadableStream<Uint8Array>({
    start(c) {
      pieces.forEach(p => c.enqueue(enc.encode(`data: ${JSON.stringify({ choices: [{ delta: { content: p } }] })}\n\n`)));
      c.enqueue(enc.encode('data: [DONE]\n\n'));
      c.close();
    },
  }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
};

const call = (method: string, path: string, body?: unknown) =>
  handleGuestRequest(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }) as Promise<Response>;
const events = async (res: Response) => (await res.text()).split('\n').filter(Boolean).map(l => JSON.parse(l) as Record<string, unknown>);

async function newConversation(): Promise<string> {
  return (await (await call('POST', '/api/conversations', { title: '测试' })).json()).id;
}

beforeEach(() => {
  localStorage.clear();
  __setGuestBackendForTests(memoryBackend());
  __resetModelJobsForTests();
});
afterEach(() => {
  globalThis.fetch = realFetch;
  clearModelLink();
  vi.restoreAllMocks();
});

describe('游客聊天：接了模型', () => {
  it('浏览器直连访客接口流式回复，带人设提示词，存成真实模型消息', async () => {
    saveModelLink({ kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    const fetchMock = vi.fn(async () => sse(['你', '好呀']));
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();

    const list = await events(await call('POST', `/api/conversations/${id}/messages`, { content: '在吗' }));
    expect(list.map(e => e.type)).toEqual(['start', 'delta', 'delta', 'done']);
    expect(list.filter(e => e.type === 'delta').map(e => e.content).join('')).toBe('你好呀');

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('https://llm.example.test/v1/chat/completions');
    const body = JSON.parse(String(init.body));
    const s = await guestState();
    expect(body.messages[0].role).toBe('system');
    expect(body.messages[0].content).toContain(s.profile.name);
    expect(body.messages.at(-1)).toEqual({ role: 'user', content: '在吗' });

    const saved = s.messages[id].at(-1)!;
    expect(saved).toMatchObject({ role: 'assistant', content: '你好呀', status: 'complete', delivery: MODEL_DELIVERY });
  });

  it('「记住…」仍写进本地记忆，并告诉模型已经做了', async () => {
    saveModelLink({ kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    const fetchMock = vi.fn(async () => sse(['记好啦']));
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();
    const list = await events(await call('POST', `/api/conversations/${id}/messages`, { content: '记住我不吃香菜' }));
    expect(list.some(e => e.type === 'tool' && e.name === 'keep_in_mind')).toBe(true);
    expect((await guestState()).memories[0].body).toBe('我不吃香菜');
    const system = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body)).messages[0].content;
    expect(system).toContain('我不吃香菜');
  });

  it('接口报 401：发中文 error 事件、不留空气泡、不泄露密钥', async () => {
    saveModelLink({ kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ error: { message: `bad ${KEY}` } }), { status: 401 })) as unknown as typeof fetch;
    const id = await newConversation();
    const res = await call('POST', `/api/conversations/${id}/messages`, { content: '在吗' });
    const text = await res.clone().text();
    const list = await events(res);
    expect(list.map(e => e.type)).toEqual(['error']);
    expect(String(list[0].message)).toMatch(/密钥无效/);
    expect(text).not.toContain(KEY);
    const msgs = (await guestState()).messages[id];
    expect(msgs.filter(m => m.role === 'assistant')).toHaveLength(0);
    expect(msgs.at(-1)).toMatchObject({ role: 'user', content: '在吗' });
  });

  it('后台回复任务在浏览器里跑完，状态变成 succeeded', async () => {
    saveModelLink({ kind: 'anthropic', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' });
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ content: [{ type: 'text', text: '后台好了' }] }), { headers: { 'Content-Type': 'application/json' } })) as unknown as typeof fetch;
    const id = await newConversation();
    await call('POST', `/api/conversations/${id}/messages/queue`, { content: '慢慢回' });
    const job = await (await call('POST', `/api/conversations/${id}/reply-jobs`)).json();
    await vi.waitFor(async () => {
      expect((await (await call('GET', `/api/conversations/${id}/reply-jobs/${job.id}`)).json()).status).toBe('succeeded');
    });
    expect((await guestState()).messages[id].at(-1)).toMatchObject({ content: '后台好了', status: 'complete' });
  });
});

describe('游客聊天：没接模型', () => {
  it('走本地演示回复，并标注没有调用真实模型', async () => {
    const fetchMock = vi.fn();
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const id = await newConversation();
    const list = await events(await call('POST', `/api/conversations/${id}/messages`, { content: '在吗' }));
    expect(list.filter(e => e.type === 'delta').map(e => e.content).join('')).toContain('没有调用真实模型');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('历史里去掉演示提示和没完成的消息', () => {
    const m = (role: 'user' | 'assistant', content: string, status: WeimianMessage['status'] = 'complete') =>
      ({ id: content, role, content, status, created_at: 0, updated_at: 0 }) as WeimianMessage;
    const turns = historyFor([
      m('user', '你好'), m('assistant', '嗯嗯（游客模式：这是浏览器本地生成的示例回复，没有调用真实模型。）'), m('assistant', '半截', 'streaming'),
    ], 10);
    expect(turns).toEqual([{ role: 'user', content: '你好' }, { role: 'assistant', content: '嗯嗯' }]);
  });
});
