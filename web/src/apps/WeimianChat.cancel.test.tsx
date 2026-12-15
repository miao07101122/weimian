// 12-14 用户：点「取消回复」特别卡、要点很多下；取消完接口报 500；之后必须退出重进，否则一直报「没有待回复用户消息」。
// 用假服务器复现取消链路：连点、取消 500（其实已停 / 真没停）、取消成功后状态复位。
import React from 'react';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WeimianMessage, WeimianReplyJob } from '../lib/weimianBackend';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const server = vi.hoisted(() => ({
  messages: [] as WeimianMessage[],
  job: null as null | { id: string; status: WeimianReplyJob['status'] },
  delay: { conversation: 10, replyJob: 10, active: 10, cancel: 300 },
  cancelCalls: 0,
  /** 接下来几次取消请求返回 500（database is locked）。 */
  failCancel: 0,
  /** 取消报 500 时，后端是否其实已经把任务停掉了（锁超时发生在提交之后）。 */
  cancelTookEffect: true,
}));

const later = <T,>(ms: number, value: () => T): Promise<T> =>
  new Promise<T>((resolve, reject) => setTimeout(() => {
    try { resolve(value()); } catch (reason) { reject(reason); }
  }, ms));
const snapshot = () => server.messages.map(item => ({ ...item }));
const stopJob = () => {
  if (server.job) server.job.status = 'cancelled';
  server.messages = server.messages.filter(item => item.id !== 'placeholder');
};

vi.mock('../lib/weimianBackend', () => ({
  WeimianBackend: {
    auth: vi.fn(async () => ({ authenticated: true, username: 'm', csrf_token: 't', expires_at: 0 })),
    settings: vi.fn(async () => ({ timezone: 'Asia/Shanghai' })),
    listConversations: vi.fn(async () => ({ items: [{ id: 'c1', title: '主聊天', created_at: 0, updated_at: 0 }] })),
    companionProfile: vi.fn(async () => ({ name: '阿澈', persona: '', avatar_url: null })),
    stickers: vi.fn(async () => ({ items: [] })),
    conversation: vi.fn((_id: string) => later(server.delay.conversation, () => (
      { id: 'c1', title: '主聊天', created_at: 0, updated_at: 0, messages: snapshot(), has_more: false }))),
    replyJob: vi.fn((_c: string, id: string) => later(server.delay.replyJob, () => (
      { id, status: server.job?.status || 'succeeded', conversation_id: 'c1', error: null }))),
    activeReplyJob: vi.fn(() => later(server.delay.active, () => server.job && (server.job.status === 'pending' || server.job.status === 'running')
      ? { id: server.job.id, status: server.job.status, conversation_id: 'c1', error: null } : null)),
    cancelReplyJobs: vi.fn((_c: string) => {
      server.cancelCalls += 1;
      return later(server.delay.cancel, () => {
        if (server.failCancel > 0) {
          server.failCancel -= 1;
          if (server.cancelTookEffect) stopJob();
          throw new Error('请求失败（500）');
        }
        stopJob();
        return { cancelled: 1 };
      });
    }),
    codeTaskReviews: vi.fn(async () => ({ items: [] })),
  },
}));
vi.mock('../components/useCodeTaskReports', () => ({ useCodeTaskReports: () => {} }));
vi.mock('../shell/localStore', () => ({ backgroundStyle: () => undefined }));
vi.mock('../shell/ShellContext', () => ({
  useShell: () => ({ closeApp: () => {}, addToast: () => {}, names: { companion: '阿澈', user: '小满' }, backgrounds: {} }),
}));

const msg = (id: string, role: 'user' | 'assistant', content: string, status: WeimianMessage['status'], at: number): WeimianMessage =>
  ({ id, role, content, status, created_at: 1_790_000_000 + at, updated_at: 1_790_000_000 + at });

const startedJob = () => {
  server.job = { id: 'job-1', status: 'running' };
  server.messages.push(msg('placeholder', 'assistant', '', 'streaming', 20));
};

let container: HTMLDivElement;
let root: Root;
let confirmSpy: ReturnType<typeof vi.fn>;
const advance = async (ms: number) => {
  for (let passed = 0; passed < ms; passed += 50) {
    await act(async () => { await vi.advanceTimersByTimeAsync(Math.min(50, ms - passed)); });
  }
};
const text = () => container.textContent || '';
const stopButton = () => Array.from(container.querySelectorAll('button'))
  .find(item => /后台回复中|正在停止/.test(item.textContent || '')) as HTMLButtonElement | undefined;
const click = async (button?: HTMLButtonElement) => {
  await act(async () => { button?.dispatchEvent(new MouseEvent('click', { bubbles: true })); });
};

const mount = async () => {
  const { default: WeimianChat } = await import('./WeimianChat');
  await act(async () => { root.render(<WeimianChat />); });
  await advance(200);
};

beforeEach(() => {
  vi.useFakeTimers();
  Element.prototype.scrollTo = function scrollTo() {} as any;
  Element.prototype.scrollIntoView = function scrollIntoView() {} as any;
  confirmSpy = vi.fn(() => true);
  (window as any).confirm = confirmSpy;
  Object.assign(server, {
    messages: [msg('u1', 'user', '在吗', 'complete', 10)], job: null, cancelCalls: 0, failCancel: 0, cancelTookEffect: true,
    delay: { conversation: 10, replyJob: 10, active: 10, cancel: 300 },
  });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.useRealTimers();
});

describe('取消后台回复', () => {
  it('连点停止只确认一次、只发一个取消请求，按钮马上显示「正在停止…」并变灰', async () => {
    startedJob();
    await mount();
    expect(stopButton()).toBeTruthy();
    await click(stopButton());
    await click(stopButton());
    await click(stopButton());
    expect(stopButton()?.textContent).toContain('正在停止');
    expect(stopButton()?.disabled).toBe(true);
    await advance(1000);
    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(server.cancelCalls).toBe(1);
  });

  it('取消报 500 但服务器其实已停：页面自己复位，不用退出重进，也不留红条', async () => {
    startedJob();
    server.failCancel = 1;
    server.cancelTookEffect = true;
    await mount();
    await click(stopButton());
    await advance(2000);
    expect(stopButton()).toBeUndefined();
    expect(text()).not.toContain('后台回复中');
    expect(text()).not.toContain('请求失败');
    expect(text()).toContain('在吗');
  });

  it('取消报 500 且回复真还在跑：保留停止按钮并提示稍后再点，再点能停下', async () => {
    startedJob();
    server.failCancel = 1;
    server.cancelTookEffect = false;
    await mount();
    await click(stopButton());
    await advance(2000);
    expect(text()).toContain('停止没成功');
    const again = stopButton();
    expect(again?.textContent).toContain('后台回复中');
    expect(again?.disabled).toBe(false);
    await click(again);
    await advance(2000);
    expect(server.cancelCalls).toBe(2);
    expect(stopButton()).toBeUndefined();
    expect(text()).not.toContain('停止没成功');
  });

  it('取消成功后防重复标记会放开：下一次后台回复还能再停', async () => {
    startedJob();
    await mount();
    await click(stopButton());
    await advance(2000);
    expect(stopButton()).toBeUndefined();
    // 服务器上又起了一个后台回复（比如用户重新发了一条），重新进对话后能再停。
    server.messages.push(msg('u2', 'user', '再说一次', 'complete', 30));
    startedJob();
    await act(async () => root.unmount());
    root = createRoot(container);
    await mount();
    await click(stopButton());
    await advance(2000);
    expect(server.cancelCalls).toBe(2);
    expect(stopButton()).toBeUndefined();
  });
});
