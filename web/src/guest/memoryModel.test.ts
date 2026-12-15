import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { __setGuestBackendForTests, guestState, memoryBackend, mutateGuest } from './store';
import { handleGuestRequest } from './mockApi';
import './chatMock';
import { organizeWithModel, ORGANIZED_TAG, parseDrafts } from './memoryModel';
import { clearModelLink, saveModelLink, type ModelLinkConfig } from './modelLink';

// 测试专用的假密钥，不对应任何真实账号
const KEY = 'test-key-abcdefghijklmnop-3333';
const config: ModelLinkConfig = { kind: 'openai', baseUrl: 'https://llm.example.test/v1', apiKey: KEY, model: 'demo-model' };
const realFetch = globalThis.fetch;
const reply = (text: string) => vi.fn(async () => new Response(JSON.stringify({ choices: [{ message: { content: text } }] }), { headers: { 'Content-Type': 'application/json' } }));

async function chatOnce(content: string): Promise<void> {
  const conv = await (await handleGuestRequest('/api/conversations', { method: 'POST', body: JSON.stringify({ title: 't' }) }) as Response).json();
  await (await handleGuestRequest(`/api/conversations/${conv.id}/messages`, { method: 'POST', body: JSON.stringify({ content }) }) as Response).text();
}

beforeEach(() => { localStorage.clear(); __setGuestBackendForTests(memoryBackend()); });
afterEach(() => { globalThis.fetch = realFetch; clearModelLink(); vi.restoreAllMocks(); });

describe('用模型整理记忆', () => {
  it('解析代码块包裹的 JSON，格式不对时给中文报错', () => {
    expect(parseDrafts('```json\n[{"title":"爱喝茶","body":"喜欢喝乌龙茶","evidence":"我爱乌龙"}]\n```')).toEqual([{ title: '爱喝茶', body: '喜欢喝乌龙茶', evidence: '我爱乌龙' }]);
    expect(() => parseDrafts('好的，我整理一下')).toThrow(/没有按要求/);
  });

  it('新增不重复的记忆、跳过已有的，并带上「模型整理」标签', async () => {
    await chatOnce('我最近每天晚上跑步');
    const existing = (await guestState()).memories[0];
    globalThis.fetch = reply(JSON.stringify([
      { title: '晚上跑步', body: '每天晚上跑步', evidence: '我最近每天晚上跑步' },
      { title: existing.title, body: existing.body, evidence: '' },
    ])) as unknown as typeof fetch;
    const r = await organizeWithModel(config);
    expect(r).toEqual({ added: 1, skipped: 1 });
    const top = (await guestState()).memories[0];
    expect(top).toMatchObject({ body: '每天晚上跑步', kind: 'fact', tags: [ORGANIZED_TAG] });
  });

  it('没有聊天内容时直接提示，不发请求', async () => {
    await mutateGuest(s => { s.conversations.forEach(c => { c.archived = true; }); });
    const fetchMock = vi.fn();
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    await expect(organizeWithModel(config)).rejects.toThrow(/还没有聊天内容/);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('密钥不进游客数据', () => {
  it('保存模型接入并聊天、改设置后，游客数据（导出/持久化的那份）里没有密钥', async () => {
    saveModelLink(config);
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ choices: [{ message: { content: '嗯' } }] }), { headers: { 'Content-Type': 'application/json' } })) as unknown as typeof fetch;
    await chatOnce('在吗');
    await handleGuestRequest('/api/settings', { method: 'PUT', body: JSON.stringify({ vision_api_key: KEY }) });
    expect(JSON.stringify(await guestState())).not.toContain(KEY);
    // 模型配置单独存在一个本地键里，不和游客数据混在一起
    expect(Object.keys(localStorage).filter(k => (localStorage.getItem(k) || '').includes(KEY))).toEqual(['weimian-guest-model-link']);
  });
});
