import { beforeEach, describe, expect, it } from 'vitest';
import { __setGuestBackendForTests, guestState, memoryBackend, mutateGuest, onGuestChange, type GuestBackend } from './store';
import { __resetExtraCacheForTests } from './memoryExtra';
import { runTool } from './memoryTools';
import type { GuestState } from './seed';

let backend: GuestBackend;

beforeEach(() => {
  localStorage.clear();
  backend = memoryBackend();
  __setGuestBackendForTests(backend);
  __resetExtraCacheForTests();
});

describe('游客数据变化通知', () => {
  it('写回本地之后才通知，监听里读到的已经是新数据', async () => {
    await guestState();
    const seen: Array<Promise<unknown>> = [];
    const off = onGuestChange(() => { seen.push(backend.read()); });
    await mutateGuest(s => { runTool(s, 'keep_in_mind', { text: '周五记得交作业' }); });
    off();
    expect(seen).toHaveLength(1);
    const saved = (await seen[0]) as GuestState;
    expect(saved.memories.some(m => m.kind === 'carry' && m.body === '周五记得交作业')).toBe(true);
  });

  it('取消订阅后不再收到通知', async () => {
    let count = 0;
    const off = onGuestChange(() => { count += 1; });
    await mutateGuest(s => { runTool(s, 'add_plan', { title: '散步半小时' }); });
    off();
    await mutateGuest(s => { runTool(s, 'add_plan', { title: '早点睡' }); });
    expect(count).toBe(1);
  });

  it('单个监听出错不影响别的监听和这次修改', async () => {
    let ok = 0;
    const offBad = onGuestChange(() => { throw new Error('坏监听'); });
    const offGood = onGuestChange(() => { ok += 1; });
    const result = await mutateGuest(() => 'done');
    offBad(); offGood();
    expect(result).toBe('done');
    expect(ok).toBe(1);
  });
});
