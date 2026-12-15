import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildRequest, clearModelLink, deltaOf, describeModelLinkError, endpointOf, hasModelLink, loadModelLink,
  maskKey, ModelLinkError, onModelLinkChange, redactKey, saveModelLink, streamChat, testModelLink,
  type ModelLinkConfig,
} from './modelLink';
import { handleGuestRequest, installGuestFetch } from './mockApi';

// 测试专用的假密钥，不对应任何真实账号
const KEY = 'test-key-abcdefghijklmnop-0000';
const openai: ModelLinkConfig = { kind: 'openai', baseUrl: 'https://llm.example.test/v1/', apiKey: KEY, model: 'demo-model' };
const anthropic: ModelLinkConfig = { kind: 'anthropic', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' };

const sse = (lines: string[], type = 'text/event-stream') => {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(c) { lines.forEach(l => c.enqueue(enc.encode(`${l}\n`))); c.close(); },
  });
  return new Response(body, { status: 200, headers: { 'Content-Type': type } });
};

const realFetch = globalThis.fetch;
beforeEach(() => { localStorage.clear(); });
afterEach(() => { globalThis.fetch = realFetch; vi.restoreAllMocks(); });

describe('模型接入：本机存取', () => {
  it('保存后能读回、清除后回到未配置，并通知订阅者', () => {
    const seen = vi.fn();
    const off = onModelLinkChange(seen);
    expect(hasModelLink()).toBe(false);
    const saved = saveModelLink(openai);
    expect(saved.baseUrl).toBe('https://llm.example.test/v1');
    expect(loadModelLink()).toEqual(saved);
    clearModelLink();
    expect(loadModelLink()).toBeNull();
    expect(seen).toHaveBeenCalledTimes(2);
    off();
  });

  it('拒绝非 https 地址（本机 localhost 除外）和缺项', () => {
    expect(() => saveModelLink({ ...openai, baseUrl: 'http://llm.example.test/v1' })).toThrow(ModelLinkError);
    expect(() => saveModelLink({ ...openai, baseUrl: 'http://localhost:8000/v1' })).not.toThrow();
    expect(() => saveModelLink({ ...openai, apiKey: '' })).toThrow(/API Key/);
    expect(() => saveModelLink({ ...openai, model: ' ' })).toThrow(/模型名/);
    expect(() => saveModelLink({ ...openai, baseUrl: 'https://llm.example.test/v1?key=x' })).toThrow(/参数/);
  });

  it('打码只露头尾，报错文字里的密钥会被替换', () => {
    expect(maskKey(KEY)).toBe(`tes${'•'.repeat(8)}0000`);
    expect(maskKey('short')).not.toContain('short');
    expect(redactKey(`bad key ${KEY}`, KEY)).not.toContain(KEY);
  });
});

describe('模型接入：请求构造', () => {
  it('自动补全接口路径', () => {
    expect(endpointOf(openai)).toBe('https://llm.example.test/v1/chat/completions');
    expect(endpointOf(anthropic)).toBe('https://llm.example.test/v1/messages');
    expect(endpointOf({ kind: 'openai', baseUrl: 'https://x.test/v1/chat/completions' })).toBe('https://x.test/v1/chat/completions');
  });

  it('OpenAI 兼容用 Bearer，system 放在消息开头', () => {
    const { init } = buildRequest(saveModelLink(openai), { system: '你是陪伴者', messages: [{ role: 'user', content: '你好' }] }, true);
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe(`Bearer ${KEY}`);
    const body = JSON.parse(String(init.body));
    expect(body.stream).toBe(true);
    expect(body.messages[0]).toEqual({ role: 'system', content: '你是陪伴者' });
  });

  it('Anthropic 带浏览器直连头，合并连续同角色并去掉开头的助手消息', () => {
    const { init } = buildRequest(anthropic, { system: 's', messages: [
      { role: 'assistant', content: '开场白' }, { role: 'user', content: 'a' }, { role: 'user', content: 'b' },
    ] }, true);
    const headers = init.headers as Record<string, string>;
    expect(headers['anthropic-dangerous-direct-browser-access']).toBe('true');
    expect(headers['x-api-key']).toBe(KEY);
    expect(headers.Authorization).toBeUndefined();
    const body = JSON.parse(String(init.body));
    expect(body.system).toBe('s');
    expect(body.messages).toEqual([{ role: 'user', content: 'a\nb' }]);
  });
});

describe('模型接入：流式解析与报错', () => {
  it('解析 OpenAI 兼容的 SSE 流', async () => {
    globalThis.fetch = vi.fn(async () => sse([
      'data: {"choices":[{"delta":{"content":"你"}}]}', '', 'data: {"choices":[{"delta":{"content":"好"}}]}', 'data: [DONE]',
    ])) as typeof fetch;
    const pieces: string[] = [];
    expect(await streamChat(openai, { messages: [{ role: 'user', content: 'hi' }] }, p => pieces.push(p))).toBe('你好');
    expect(pieces).toEqual(['你', '好']);
  });

  it('解析 Anthropic 的 SSE 流', async () => {
    globalThis.fetch = vi.fn(async () => sse([
      'event: message_start', 'data: {"type":"message_start"}',
      'event: content_block_delta', 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"早"}}',
      'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"呀"}}', 'data: {"type":"message_stop"}',
    ])) as typeof fetch;
    expect(await streamChat(anthropic, { messages: [{ role: 'user', content: 'hi' }] }, () => undefined)).toBe('早呀');
  });

  it('接口不流式、直接回 JSON 时也能拿到文字', async () => {
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ choices: [{ message: { content: '整段' } }] }), { headers: { 'Content-Type': 'application/json' } })) as typeof fetch;
    expect(await streamChat(openai, { messages: [{ role: 'user', content: 'hi' }] }, () => undefined)).toBe('整段');
  });

  it('401 给出中文说明，且不泄露密钥', async () => {
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ error: { message: `invalid key ${KEY}` } }), { status: 401 })) as typeof fetch;
    const error = await streamChat(openai, { messages: [{ role: 'user', content: 'hi' }] }, () => undefined).catch(e => e);
    expect(error).toBeInstanceOf(ModelLinkError);
    expect(error.reason).toBe('auth');
    expect(error.message).toMatch(/密钥无效/);
    expect(error.message).not.toContain(KEY);
  });

  it('跨域被拦（fetch 抛 TypeError）时说明 CORS 原因', async () => {
    globalThis.fetch = vi.fn(async () => { throw new TypeError('Failed to fetch'); }) as typeof fetch;
    const error = await testModelLink(openai).catch(e => e);
    expect(error.reason).toBe('network');
    expect(describeModelLinkError(error, openai)).toMatch(/CORS/);
  });

  it('流里的 error 事件会抛出', () => {
    expect(() => deltaOf('openai', '{"error":{"message":"overloaded"}}')).toThrow(/overloaded/);
    expect(deltaOf('openai', '[DONE]')).toBe('');
  });
});

describe('模型接入：绕开游客模拟层', () => {
  it('跨域地址即使带 /api/ 也不会被本地模拟层截走', async () => {
    expect(await handleGuestRequest('https://llm.example.test/api/v1/chat/completions', { method: 'POST' })).toBeNull();
  });

  it('装上游客 fetch 后，模型请求走原生 fetch', async () => {
    const original = vi.fn(async () => sse(['data: {"choices":[{"delta":{"content":"ok"}}]}']));
    const target = { fetch: original as unknown as typeof fetch };
    installGuestFetch(target);
    globalThis.fetch = target.fetch;
    expect(await streamChat(openai, { messages: [{ role: 'user', content: 'hi' }] }, () => undefined)).toBe('ok');
    expect(original).toHaveBeenCalledTimes(1);
    const [, init] = original.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.credentials).toBe('omit');
  });
});
