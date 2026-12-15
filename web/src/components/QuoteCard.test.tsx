import React from 'react';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('../shell/ShellContext', () => ({
  useShell: () => ({ names: { companion: '阿澈', user: '我' }, userProfile: { name: '小满', avatar: '' } }),
}));
vi.mock('../lib/weimianBackend', () => ({
  WeimianBackend: {
    quote: vi.fn(async (id: string) => ({
      id, title: '外面的都是小三', created_at: 1, count: 3, date: '2026-11-20', conversation_id: 'c1',
      names: { companion: '阿澈', user: '小满' },
      messages: [
        { id: 'm1', conversation_id: 'c1', role: 'user', content: '外面的都是小三 😤', content_type: 'text', created_at: 1795000000 },
        { id: 'm2', conversation_id: 'c1', role: 'assistant', content: '[表情包:抱抱]', content_type: 'text', created_at: 1795000060 },
        { id: 'm3', deleted: true },
      ],
    })),
  },
}));

import { QuoteCard } from './QuoteCard';

describe('QuoteCard', () => {
  it('按 ID 取原话画成截图卡片，名字用设置里的，点击跳原位置', async () => {
    const host = document.createElement('div'); document.body.append(host);
    const onJump = vi.fn();
    await act(async () => { createRoot(host).render(<QuoteCard id="abcdefabcdef" stickers={[{ id: 's', name: '抱抱', url: '/s.png' }]} onJump={onJump} />); });
    await act(async () => { await new Promise(r => setTimeout(r, 0)); });
    expect(host.textContent).toContain('外面的都是小三 😤');
    expect(host.textContent).toContain('原话存档 · 2026-11-20');
    expect(host.textContent).toContain('这条原消息已删除');
    expect(host.textContent).not.toContain('阿远');
    expect(host.querySelector('img[alt="抱抱"]')).not.toBeNull();
    (host.querySelector('[role="button"]') as HTMLElement).click();
    expect(onJump).toHaveBeenCalledWith('c1', 'm1');
  });
});
