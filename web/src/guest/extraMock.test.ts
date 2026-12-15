import { beforeEach, describe, expect, it } from 'vitest';
import { handleGuestRequest } from './index';
import { __setGuestBackendForTests, memoryBackend, resetGuestData, type GuestBackend } from './store';

let backend: GuestBackend;
const call = async (path: string, method = 'GET', body?: unknown) => {
  const res = await handleGuestRequest(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res) throw new Error('没有被游客模式接管');
  return res;
};
const data = async (path: string, method = 'GET', body?: unknown) => (await call(path, method, body)).json();
const reload = () => __setGuestBackendForTests(backend);

beforeEach(() => { backend = memoryBackend(); __setGuestBackendForTests(backend); });

describe('游客模式 · 协作室', () => {
  it('有示例消息、三位参与者、记忆条目', async () => {
    const room = await data('/api/collaboration/room');
    expect(room.messages.length).toBeGreaterThan(0);
    expect(room.participants.map((p: any) => p.id)).toEqual(['user', 'companion', 'codex']);
    expect(room.memory_entries.length).toBeGreaterThan(0);
    expect(room.messages.filter((m: any) => m.author === 'codex').every((m: any) => m.metadata.agent === 'Codex')).toBe(true);
  });

  it('发消息会收到示例回复，刷新保留；搜索、标完成、删除都生效', async () => {
    const sent = await data('/api/collaboration/room/messages', 'POST', { content: '游客的协作消息', target: 'both', quoted_message_id: null });
    expect(sent.author).toBe('user');
    reload();
    const room = await data('/api/collaboration/room');
    expect(room.messages.filter((m: any) => m.metadata.reply_to === sent.id)).toHaveLength(2);
    expect((await data('/api/collaboration/room/search?q=游客的协作')).items.map((m: any) => m.id)).toContain(sent.id);
    expect((await data('/api/collaboration/room/search?q=')).items).toEqual([]);
    expect((await data(`/api/collaboration/room/messages/${sent.id}/complete`, 'POST', {})).status).toBe('complete');
    const replies = room.messages.filter((m: any) => m.metadata.reply_to === sent.id).map((m: any) => m.id);
    expect((await data('/api/collaboration/room/messages/delete-batch', 'POST', { message_ids: replies })).deleted).toBe(2);
    expect((await data(`/api/collaboration/room/messages/${sent.id}`, 'DELETE')).deleted).toBe(sent.id);
    expect((await call('/api/collaboration/room/messages', 'POST', { content: '  ', target: 'both' })).status).toBe(400);
    await resetGuestData(); reload();
    expect((await data('/api/collaboration/room')).messages.some((m: any) => m.content === '游客的协作消息')).toBe(false);
  });

  it('记忆条目能加、能改状态', async () => {
    const added = await data('/api/collaboration/room/memory', 'POST', { content: '示例记忆', source: 'user' });
    expect(added.status).toBe('candidate');
    expect((await data(`/api/collaboration/room/memory/${added.id}`, 'PATCH', { status: 'confirmed' })).status).toBe('confirmed');
    expect((await call(`/api/collaboration/room/memory/${added.id}`, 'PATCH', { status: 'x' })).status).toBe(400);
  });
});

describe('游客模式 · Notion', () => {
  it('日记列表、笔记搜索、页面正文、新建日记', async () => {
    const { items } = await data('/api/notion/diaries');
    expect(items.length).toBeGreaterThan(0);
    expect(items[0].content).toBeUndefined();
    expect((await data(`/api/notion/pages/${items[0].id}`)).content).toBeTruthy();
    expect((await data('/api/notion/notes?query=快捷键')).items).toHaveLength(1);
    const created = await data('/api/notion/diaries', 'POST', { title: '游客日记', date: '2026-01-02', content: '正文' });
    reload();
    expect((await data('/api/notion/diaries')).items.some((i: any) => i.id === created.id)).toBe(true);
    expect((await call('/api/notion/pages/nope')).status).toBe(404);
  });
});

describe('游客模式 · 小金库 / 手机诊断 / 不支持的功能', () => {
  it('小金库的余额和进度由示例账目算出来', async () => {
    const t = await data('/api/treasury/status');
    expect(t.account.balance).toBeCloseTo(t.all_time.income - t.all_time.expense, 2);
    expect(t.account.remaining).toBeCloseTo(t.account.target - t.account.balance, 2);
    expect(t.entries.length).toBeGreaterThan(0);
  });

  it('手机诊断显示示例在线', async () => {
    const p = await data('/api/phone/health');
    expect(p.fresh).toBe(true);
    expect(p.health_ready).toBe(true);
  });

  it('群聊同步静默成功；导入和连接测试明确提示不支持', async () => {
    expect((await data('/api/group-chat/history/sync', 'POST', { messages: [{}, {}] })).synced).toBe(2);
    expect((await data('/api/group-chat/outbox?group_id=g')).items).toEqual([]);
    for (const path of ['/api/imports/arcade/preview', '/api/imports/backup/upload', '/api/notion/test', '/api/xhs/test']) {
      const res = await call(path, 'POST', {});
      expect(res.status).toBe(400);
      expect((await res.json()).detail).toContain('游客模式');
    }
  });
});
