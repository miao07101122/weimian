import React from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { act } from 'react-dom/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../shell/ShellContext', () => ({
  useShell: () => ({ closeApp: vi.fn(), addToast: vi.fn(), names: { companion: '阿澈', user: '小鱼' } }),
}));

import GuestMemory, { MEMORY_TABS } from './GuestMemory';
import { __setGuestBackendForTests, guestState, memoryBackend, mutateGuest } from './store';
import { nowSec } from './seed';
import { __resetExtraCacheForTests, addModels, maskSecret } from './memoryExtra';

// 测试专用的假 key，不对应任何真实账号
const KEY = 'sk-test-panel-abcdefgh-9876';
(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
let backend = memoryBackend();

const flush = async () => { for (let i = 0; i < 5; i++) await act(async () => { await new Promise(r => setTimeout(r, 0)); }); };
const buttons = (scope: ParentNode = container) => [...scope.querySelectorAll('button')] as HTMLButtonElement[];
const button = (text: string, scope: ParentNode = container) => buttons(scope).find(b => b.textContent?.trim().startsWith(text)) as HTMLButtonElement;
const nav = () => container.querySelector('nav[aria-label="记忆页"]') as HTMLElement;
const render = async () => { await act(async () => root.render(<GuestMemory />)); await flush(); };
const click = async (el: HTMLElement) => { await act(async () => el.click()); await flush(); };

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

describe('游客记忆页', () => {
  it('8 组标签，和服务端一致，没有梦和心绪', async () => {
    expect(MEMORY_TABS.map(t => t.label)).toEqual(['记忆', '随身', '线索', '认知', '待处理', '召回检查', '重复', '模型']);
    await render();
    const labels = buttons(nav()).map(b => b.textContent || '');
    expect(labels).toHaveLength(8);
    expect(container.textContent).not.toMatch(/梦|心绪/);
  });

  it('每个标签和子标签都能打开，看到对应页面', async () => {
    await render();
    const expected: Record<string, string> = {
      记忆: '记忆', 日期线: '日期线', 成长: '成长', 导出导入: '导出导入', 备份: '备份',
      随身: '随身', 线索: '线索', 认知: '认知', 记忆稿: '记忆稿', 整理: '整理',
      召回: '召回', 没想起: '从没被想起的', 回头想: '回头想一遍', 重复: '可能重复', 模型: '模型',
    };
    for (const tab of MEMORY_TABS) {
      await click(button(tab.label, nav()));
      const subs = tab.members.length ? tab.members.map(([, l]) => l) : [tab.label];
      for (const sub of subs) {
        if (tab.members.length) {
          const subNav = container.querySelector(`nav[aria-label="${tab.label}里切换"]`) as HTMLElement;
          await click(button(sub, subNav));
        }
        const h2 = container.querySelector('h2')?.textContent;
        expect(h2, `${tab.label} / ${sub}`).toBe(expected[sub]);
        expect(container.textContent).not.toMatch(/梦|心绪/);
      }
    }
  });

  it('记忆详情：收藏能点，刷新后还在', async () => {
    await mutateGuest(st => {
      const m = st.memories[0];
      m.title = '测试用的那条'; m.favorite = false; m.updated_at = nowSec() + 1000;
    });
    const id = (await guestState()).memories[0].id;
    await render();
    const card = buttons().find(b => b.textContent?.includes('测试用的那条') && !b.closest('nav')) as HTMLButtonElement;
    await click(card);
    expect(container.textContent).toContain('原话证据');
    expect(container.textContent).toContain('修改历史');
    const fav = buttons().find(b => b.textContent?.trim() === '收藏') as HTMLButtonElement;
    expect(fav, '详情里的收藏按钮').toBeTruthy();
    await click(fav);
    expect((await guestState()).memories.find(m => m.id === id)?.favorite).toBe(true);
    expect(buttons().some(b => b.textContent?.trim() === '已收藏')).toBe(true);
    __setGuestBackendForTests(backend);                               // 模拟刷新：本地存储还在
    expect((await guestState()).memories.find(m => m.id === id)?.favorite).toBe(true);
  });

  it('模型页：任务里没有做梦和心绪，key 只显示打码', async () => {
    addModels({ base_url: 'https://gw.example.com/v1', api_key: KEY, protocol: 'openai', names: ['demo-reasoner'] });
    await render();
    await click(button('模型', nav()));
    const text = container.textContent || '';
    expect(text).toContain('防撤退提醒');
    expect(text).not.toMatch(/做梦|心绪/);
    expect(text).toContain('demo-reasoner');
    expect(container.innerHTML).not.toContain(KEY);
    expect(text).toContain(maskSecret(KEY));
  });
});
