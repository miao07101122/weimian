import React from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { act } from 'react-dom/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../shell/ShellContext', () => ({
  useShell: () => ({ closeApp: vi.fn(), addToast: vi.fn(), names: { companion: '阿澈', user: '小鱼' } }),
}));

import GuestMemory from './GuestMemory';
import { __setGuestBackendForTests, guestState, memoryBackend, mutateGuest } from './store';
import { nowSec } from './seed';
import { __resetExtraCacheForTests, loadExtra } from './memoryExtra';
import { draftFromChat, runTool, type LiveMemory } from './memoryTools';

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
let backend = memoryBackend();

const flush = async () => { for (let i = 0; i < 5; i++) await act(async () => { await new Promise(r => setTimeout(r, 0)); }); };
const buttons = (scope: ParentNode = container) => [...scope.querySelectorAll('button')] as HTMLButtonElement[];
const button = (text: string, scope: ParentNode = container) => buttons(scope).find(b => b.textContent?.trim().startsWith(text)) as HTMLButtonElement;
const nav = () => container.querySelector('nav[aria-label="记忆页"]') as HTMLElement;
const subNav = (tab: string) => container.querySelector(`nav[aria-label="${tab}里切换"]`) as HTMLElement;
const render = async () => { await act(async () => root.render(<GuestMemory />)); await flush(); };
const click = async (el: HTMLElement) => { expect(el, '要点的按钮').toBeTruthy(); await act(async () => el.click()); await flush(); };
/** 给受控输入框填值（走原生 setter，React 才能收到 onChange）。 */
const type = async (el: HTMLInputElement | HTMLTextAreaElement, value: string) => {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')!.set!;
  await act(async () => { setter.call(el, value); el.dispatchEvent(new Event('input', { bubbles: true })); });
  await flush();
};
const draftCard = (title: string) => container.querySelector(`section[aria-label="记忆稿：${title}"]`) as HTMLElement;

async function openDrafts(): Promise<void> {
  await click(button('待处理', nav()));
  await click(button('记忆稿', subNav('待处理')));
}

beforeEach(() => {
  localStorage.clear();
  backend = memoryBackend();
  __setGuestBackendForTests(backend);
  __resetExtraCacheForTests();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

describe('游客记忆页：和聊天联动', () => {
  it('页面开着时，聊天里调工具写的随身马上出现在列表里', async () => {
    await render();
    expect(container.textContent).not.toContain('周六下午去看展');
    await act(async () => { await mutateGuest(s => { runTool(s, 'keep_in_mind', { text: '周六下午去看展' }); }); });
    await flush();
    expect(container.textContent).toContain('周六下午去看展');
  });

  it('待处理：采纳聊天整理出的记忆稿，进记忆列表并写进成长', async () => {
    const text = '今天和朋友去了海边，风很大但是很开心';
    const draft = (await mutateGuest(s => draftFromChat(s, text)))!;
    expect(draft).toBeTruthy();
    const growthBefore = loadExtra().growth.length;
    await render();
    await openDrafts();
    const card = draftCard(draft.title);
    expect(card, '记忆稿卡片').toBeTruthy();
    expect(button('改一改', card)).toBeTruthy();
    expect(button('忽略', card)).toBeTruthy();
    await click(button('采纳', card));

    expect(loadExtra().drafts.find(d => d.id === draft.id)?.status).toBe('done');
    expect((await guestState()).memories.some(m => m.body.includes('海边'))).toBe(true);
    expect(loadExtra().growth.length).toBe(growthBefore + 1);
    expect(draftCard(draft.title)).toBeNull();
  });

  it('待处理：改一改后「改好并采纳」用改过的标题；忽略后进「忽略了的」', async () => {
    const a = (await mutateGuest(s => draftFromChat(s, '昨天考试考完了，终于松了一口气')))!;
    const b = (await mutateGuest(s => draftFromChat(s, '下午去买了一杯奶茶，有点甜')))!;
    await render();
    await openDrafts();

    await click(button('改一改', draftCard(a.title)));
    await type(container.querySelector('input[aria-label="记忆稿标题"]') as HTMLInputElement, '期末考完了');
    await click(button('改好并采纳'));
    const accepted = (await guestState()).memories.find(m => m.title === '期末考完了');
    expect(accepted, '用改过的标题存成记忆').toBeTruthy();
    expect(loadExtra().drafts.find(d => d.id === a.id)?.status).toBe('done');

    await click(button('忽略', draftCard(b.title)));
    expect(loadExtra().drafts.find(d => d.id === b.id)?.status).toBe('rejected');
    await click(button('忽略了的'));
    expect(draftCard(b.title)).toBeTruthy();
  });

  it('召回模拟：搜到刚写入的记忆，记进召回记录，被想起次数 +1', async () => {
    const run = await mutateGuest(s => runTool(s, 'write_memory', { title: '喜欢的花', content: '她最喜欢的花是向日葵，看到就会开心', tags: ['喜好'] }));
    const id = (run.result as { id: string }).id;
    expect(id).toBeTruthy();
    const before = loadExtra().recall.length;
    await render();
    await click(button('召回检查', nav()));
    await click(button('召回', subNav('召回检查')));
    await type(container.querySelector('input[aria-label="召回模拟输入"]') as HTMLInputElement, '向日葵');
    await click(button('试一下'));

    const sim = container.querySelector('[data-testid="recall-sim"]') as HTMLElement;
    expect(sim, '召回模拟结果').toBeTruthy();
    expect(sim.textContent).toContain('喜欢的花');
    expect(sim.textContent).toContain('带了');
    const extra = loadExtra();
    expect(extra.recall.length).toBe(before + 1);
    expect(extra.recall[0].selected).toContain(id);
    expect(((await guestState()).memories.find(m => m.id === id) as LiveMemory).recalled).toBe(1);
  });

  it('记忆详情：标记过时显示「已过时」，刷新后还在，再点能恢复', async () => {
    await mutateGuest(st => { const m = st.memories[0]; m.title = '要过时的那条'; m.updated_at = nowSec() + 1000; });
    const id = (await guestState()).memories[0].id;
    await render();
    await click(buttons().find(b => b.textContent?.includes('要过时的那条') && !b.closest('nav')) as HTMLButtonElement);
    await click(button('标记过时'));
    expect(((await guestState()).memories.find(m => m.id === id) as LiveMemory).outdated).toBe(true);
    expect(container.textContent).toContain('已过时');

    __setGuestBackendForTests(backend); // 模拟刷新：本地存储还在
    expect(((await guestState()).memories.find(m => m.id === id) as LiveMemory).outdated).toBe(true);

    await click(button('已过时（点了恢复）'));
    expect(((await guestState()).memories.find(m => m.id === id) as LiveMemory).outdated).toBe(false);
  });
});
