import { beforeEach, describe, expect, it } from 'vitest';
import { handleGuestRequest } from './index';
import { __setGuestBackendForTests, guestState, memoryBackend, resetGuestData, type GuestBackend } from './store';
import { dayOf, nowSec } from './seed';

let backend: GuestBackend;
const call = async (path: string, method = 'GET', body?: unknown) => {
  const res = await handleGuestRequest(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res) throw new Error('没有被游客模式接管');
  return res;
};
const data = async (path: string, method = 'GET', body?: unknown) => (await call(path, method, body)).json();
/** 模拟刷新页面：内存状态清空，但本地存储还在。 */
const reload = () => __setGuestBackendForTests(backend);

beforeEach(() => { backend = memoryBackend(); __setGuestBackendForTests(backend); });

describe('游客模式本地数据', () => {
  it('第一次打开自动载入示例数据，8 个应用都有内容', async () => {
    expect((await data('/api/conversations')).items.length).toBeGreaterThan(0);
    expect((await data('/api/app/companion-profile')).name).toBe('阿澈');
    expect((await data('/api/activities')).items.length).toBeGreaterThan(0);
    expect((await data(`/api/activities/plan-book?day=${dayOf(nowSec())}`)).items.length).toBeGreaterThan(0);
    expect((await data('/api/vocab/today')).stats.total).toBeGreaterThan(0);
    expect((await data('/api/study/schedule')).courses.length).toBeGreaterThan(0);
    expect((await data('/api/quotes')).items.length).toBeGreaterThan(0);
    expect((await data('/api/settings')).tools.length).toBeGreaterThan(0);
    expect((await guestState()).memories.length).toBeGreaterThan(0);
  });

  it('访客的修改刷新后还在，重置后回到示例数据', async () => {
    await data('/api/app/companion-profile', 'PUT', { name: '小星', persona: 'p', user_name: '访客' });
    reload();
    expect((await data('/api/app/companion-profile')).name).toBe('小星');
    await resetGuestData();
    reload();
    expect((await data('/api/app/companion-profile')).name).toBe('阿澈');
  });

  it('发消息走 NDJSON 流式回复，回复存进本地', async () => {
    const res = await call('/api/conversations/demo-conv-daily/messages', 'POST', { content: '今天好累' });
    const events = (await res.text()).trim().split('\n').map(line => JSON.parse(line));
    expect(events[0].type).toBe('start');
    expect(events.some(e => e.type === 'delta')).toBe(true);
    expect(events[events.length - 1].type).toBe('done');
    reload();
    const detail = await data('/api/conversations/demo-conv-daily');
    const tail = detail.messages.slice(-3).map((m: { content: string }) => m.content).join('');
    expect(tail).toContain('游客模式');
    expect(detail.messages.some((m: { content: string }) => m.content === '今天好累')).toBe(true);
  });

  it('聊天里说「记住」写进记忆，说「加个计划」进计划本', async () => {
    const before = (await guestState()).memories.length;
    await (await call('/api/conversations/demo-conv-daily/messages', 'POST', { content: '记住 我周三晚上有社团活动' })).text();
    await (await call('/api/conversations/demo-conv-daily/messages', 'POST', { content: '加个计划：周末去游泳' })).text();
    expect((await guestState()).memories.length).toBe(before + 1);
    const plans = await data(`/api/activities/plan-book?day=${dayOf(nowSec())}`);
    expect(plans.items.some((p: { title: string }) => p.title === '周末去游泳')).toBe(true);
  });

  it('背单词评分可以撤销', async () => {
    const { word } = await data('/api/vocab/review', 'POST', { id: 'w1', grade: 'forgot' });
    expect(word.lapses).toBeGreaterThan(0);
    const undone = await data('/api/vocab/undo', 'POST', {});
    expect(undone.word.lapses).toBe(word.lapses - 1);
  });

  it('不是 /api 的请求不接管，没实现的接口给出 404 提示', async () => {
    expect(await handleGuestRequest('/assets/app.js')).toBeNull();
    const res = await call('/api/no-such-thing');
    expect(res.status).toBe(404);
    expect((await res.json()).detail).toContain('游客模式');
  });

  it('计划本复盘状态和页面认的一致，备注不再说能勾选', async () => {
    const { daily } = await data(`/api/activities/plan-book?day=${dayOf(nowSec())}`);
    expect(daily.status).toBe('ready');
    expect(daily.plan.notes).not.toContain('勾选');
  });

  it('设置页的测试按钮拿到页面要读的字段，不会显示 undefined', async () => {
    expect((await data('/api/chat/test', 'POST', { model: 'x' })).result).toContain('游客模式');
    expect((await data('/api/vision/test', 'POST', {})).result).toContain('游客模式');
    expect((await data('/api/weather/test', 'POST', { location: '杭州' })).location).toContain('杭州');
  });

  it('工作区文件能通过 fetch 拿到二进制内容（下载不再跳转 404）', async () => {
    const { items } = await data('/api/workspace/files');
    for (const item of items as Array<{ path: string }>) {
      const bin = await data(`/api/workspace/file-binary?path=${encodeURIComponent(item.path)}`);
      expect(typeof bin.content_base64).toBe('string');
      expect(bin.content_base64.length).toBeGreaterThan(0);
    }
  });

  it('MCP 这类天生不支持的操作明确报游客模式不可用，而不是 404', async () => {
    for (const [path, method] of [['/api/mcp', 'POST'], ['/api/mcp/test', 'POST'], ['/api/mcp/abc', 'PATCH'], ['/api/mcp/abc', 'DELETE']] as const) {
      const res = await call(path, method, {});
      expect(res.status).toBe(400);
    }
  });
});
