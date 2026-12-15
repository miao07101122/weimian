import { beforeEach, describe, expect, it } from 'vitest';
import { __setGuestBackendForTests, guestState, memoryBackend } from './store';
import { __resetExtraCacheForTests, loadExtra } from './memoryExtra';
import { draftFromChat, routeIntents, runTool, TOOL_SPECS } from './memoryTools';

type R = Record<string, any>;
const res = (run: { result?: unknown }) => (run.result || {}) as R;

beforeEach(() => {
  localStorage.clear();
  __setGuestBackendForTests(memoryBackend());
  __resetExtraCacheForTests();
});

describe('游客本地记忆工具', () => {
  it('工具清单包含 8 个记忆工具和计划本', () => {
    const names = TOOL_SPECS.map(t => t.name);
    for (const n of ['search_memory', 'read_memory', 'write_memory', 'edit_memory', 'memory_stats', 'review_memory_drafts', 'memory_threads', 'keep_in_mind', 'add_plan']) {
      expect(names).toContain(n);
    }
  });

  it('keep_in_mind 写进随身，read_memory 能读到全文', async () => {
    const s = await guestState();
    const kept = runTool(s, 'keep_in_mind', { text: '周三下午要去取快递' });
    expect(kept.status).toBe('complete');
    expect(res(kept).status).toBe('kept');
    const id = res(kept).id as string;
    expect(s.memories.some(m => m.id === id && m.kind === 'carry')).toBe(true);

    const read = runTool(s, 'read_memory', { id });
    expect(read.status).toBe('complete');
    expect(res(read).body).toContain('取快递');
  });

  it('write_memory 写入后 search_memory 能搜到', async () => {
    const s = await guestState();
    const w = runTool(s, 'write_memory', { title: '喜欢的花', content: '她最喜欢的花是向日葵，看到就会开心', tags: ['喜好'] });
    expect(res(w).status).toBe('saved');
    const found = runTool(s, 'search_memory', { query: '向日葵' });
    expect(found.status).toBe('complete');
    expect((res(found).results as R[]).some(h => h.id === res(w).id)).toBe(true);
  });

  it('写相近内容时先要求决定，带 merge 后合并进旧记忆', async () => {
    const s = await guestState();
    const content = '她最喜欢的花是向日葵，看到就会开心';
    const first = res(runTool(s, 'write_memory', { content, tags: ['喜好'] }));
    const again = res(runTool(s, 'write_memory', { content, tags: ['喜好'] }));
    expect(again.status).toBe('needs_decision');
    expect((again.candidates as R[]).some(c => c.id === first.id)).toBe(true);
    const merged = res(runTool(s, 'write_memory', { content: '也喜欢小雏菊', tags: ['喜好'], decision: 'merge', target_id: first.id }));
    expect(merged.status).toBe('merged');
    expect(s.memories.find(m => m.id === first.id)?.body).toContain('小雏菊');
  });

  it('edit_memory 必须写理由；改完能标记过时', async () => {
    const s = await guestState();
    const id = res(runTool(s, 'write_memory', { content: '每周二晚上上游泳课', tags: ['日程'] })).id;
    const noReason = runTool(s, 'edit_memory', { id, body: '每周四晚上上游泳课' });
    expect(noReason.status).toBe('failed');
    expect(noReason.error).toContain('reason');

    const ok = runTool(s, 'edit_memory', { id, body: '每周四晚上上游泳课', reason: '课程调整了' });
    expect(ok.status).toBe('complete');
    expect(s.memories.find(m => m.id === id)?.body).toBe('每周四晚上上游泳课');
    expect(loadExtra().history.some(h => h.memory_id === id)).toBe(true);

    runTool(s, 'edit_memory', { id, status: 'outdated', reason: '不上了' });
    expect((s.memories.find(m => m.id === id) as R | undefined)?.outdated).toBe(true);
  });

  it('memory_stats 概况数字随写入增加', async () => {
    const s = await guestState();
    const before = res(runTool(s, 'memory_stats', {})).total as number;
    runTool(s, 'keep_in_mind', { text: '明天带伞' });
    const after = res(runTool(s, 'memory_stats', { view: 'overview' }));
    expect(after.total).toBe(before + 1);
    expect(after.carry).toBeGreaterThan(0);
  });

  it('add_plan 加进计划本，scope 不合法时退回 daily', async () => {
    const s = await guestState();
    const r = res(runTool(s, 'add_plan', { title: '背 20 个单词', scope: 'whatever' }));
    expect(r.status).toBe('added');
    expect(r.scope).toBe('daily');
    expect(s.plans.some(p => p.id === r.id && p.title === '背 20 个单词')).toBe(true);
  });

  it('未知工具和缺参数都记成失败而不抛错', async () => {
    const s = await guestState();
    expect(runTool(s, 'no_such_tool', {}).status).toBe('failed');
    expect(runTool(s, 'keep_in_mind', {}).status).toBe('failed');
    expect(runTool(s, 'read_memory', { id: 'not-exist' }).status).toBe('failed');
  });
});

describe('聊天自动出稿', () => {
  it('日常事件生成待处理记忆稿和日期线，重复的话不再出稿', async () => {
    const s = await guestState();
    const text = '今天和朋友去了海边，风很大但是很开心';
    const d = draftFromChat(s, text);
    expect(d).not.toBeNull();
    const extra = loadExtra();
    expect(extra.drafts.some(x => x.id === d!.id && x.status === 'pending')).toBe(true);
    expect(extra.events.some(e => e.body.includes('海边'))).toBe(true);
    expect(draftFromChat(s, text)).toBeNull();
  });

  it('太短、以「记住」开头或不像日常的话不出稿', async () => {
    const s = await guestState();
    expect(draftFromChat(s, '好')).toBeNull();
    expect(draftFromChat(s, '记住今天要早点睡觉')).toBeNull();
    expect(draftFromChat(s, '一加一等于几呀请告诉我')).toBeNull();
  });

  it('review_memory_drafts 能列出并采纳，采纳后进记忆列表', async () => {
    const s = await guestState();
    const d = draftFromChat(s, '昨天考试考完了，终于松了一口气')!;
    const list = res(runTool(s, 'review_memory_drafts', { action: 'list' }));
    expect((list.items as R[]).some(x => x.id === d.id)).toBe(true);
    const acc = res(runTool(s, 'review_memory_drafts', { action: 'accept', draft_id: d.id }));
    expect(acc.status).toBe('accepted');
    expect(s.memories.some(m => m.id === acc.id)).toBe(true);
    expect(loadExtra().drafts.find(x => x.id === d.id)?.status).not.toBe('pending');
  });

  it('忽略记忆稿必须写理由', async () => {
    const s = await guestState();
    const d = draftFromChat(s, '下午去买了一杯奶茶，有点甜')!;
    expect(runTool(s, 'review_memory_drafts', { action: 'reject', draft_id: d.id }).status).toBe('failed');
    expect(res(runTool(s, 'review_memory_drafts', { action: 'reject', draft_id: d.id, reason: '不重要' })).status).toBe('rejected');
  });
});

describe('本地意图路由', () => {
  it('按关键词路由到对应工具', () => {
    expect(routeIntents('记住：我对芒果过敏')[0]).toEqual({ name: 'keep_in_mind', args: { text: '我对芒果过敏' } });
    expect(routeIntents('加个计划：这个月读完一本书')[0]).toMatchObject({ name: 'add_plan', args: { scope: 'monthly' } });
    expect(routeIntents('你还记得向日葵吗？')[0]).toEqual({ name: 'search_memory', args: { query: '向日葵' } });
    expect(routeIntents('看看记忆统计').map(i => i.name)).toContain('memory_stats');
    expect(routeIntents('待处理里有啥').map(i => i.name)).toContain('review_memory_drafts');
    expect(routeIntents('有哪些线索').map(i => i.name)).toContain('memory_threads');
    expect(routeIntents('今天天气不错')).toEqual([]);
  });
});
