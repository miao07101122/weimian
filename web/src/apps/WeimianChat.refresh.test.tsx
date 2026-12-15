// 复现的问题：消息其实回复成功了，但页面没有显示，要退出重进才显示。
// 用一个能控制快慢的假服务器复现：后台回复刚存好的那一刻，页面拿到的"任务状态"和"聊天记录"不是同一时刻的。
import React from 'react';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WeimianMessage, WeimianReplyJob } from '../lib/weimianBackend';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const server = vi.hoisted(() => ({
  messages: [] as WeimianMessage[],
  job: null as null | { id: string; status: WeimianReplyJob['status'] },
  /** 每个接口多久回来（毫秒）：模拟服务器忙、手机网络慢。 */
  delay: { conversation: 10, replyJob: 10, active: 10 },
  inflight: 0,
  maxInflight: 0,
  failReplyJob: 0,
  /** 接下来几次任务状态请求永远不回来（手机换网时悬着的连接）。 */
  hangReplyJob: 0,
}));

const later = <T,>(ms: number, value: () => T): Promise<T> => {
  server.inflight += 1; server.maxInflight = Math.max(server.maxInflight, server.inflight);
  return new Promise<T>((resolve, reject) => setTimeout(() => {
    server.inflight -= 1;
    try { resolve(value()); } catch (reason) { reject(reason); }
  }, ms));
};
const snapshot = () => server.messages.map(item => ({ ...item }));

vi.mock('../lib/weimianBackend', () => ({
  WeimianBackend: {
    auth: vi.fn(async () => ({ authenticated: true, username: 'm', csrf_token: 't', expires_at: 0 })),
    settings: vi.fn(async () => ({ timezone: 'Asia/Shanghai' })),
    listConversations: vi.fn(async () => ({ items: [{ id: 'c1', title: '主聊天', created_at: 0, updated_at: 0 }] })),
    companionProfile: vi.fn(async () => ({ name: '阿远', persona: '', avatar_url: null })),
    stickers: vi.fn(async () => ({ items: [] })),
    // 聊天记录是服务器"读的那一刻"的样子，回到手机上可能已经晚了。
    conversation: vi.fn((_id: string) => {
      const value = { id: 'c1', title: '主聊天', created_at: 0, updated_at: 0, messages: snapshot(), has_more: false };
      return later(server.delay.conversation, () => value);
    }),
    // 任务状态按回来那一刻算（线上它比聊天记录读得晚，常常已经是"完成"）。
    replyJob: vi.fn((_c: string, id: string) => {
      if (server.hangReplyJob > 0) { server.hangReplyJob -= 1; return new Promise(() => {}); }
      return later(server.delay.replyJob, () => {
        if (server.failReplyJob > 0) { server.failReplyJob -= 1; throw new Error('请求失败（500）'); }
        return { id, status: server.job?.status || 'succeeded', conversation_id: 'c1', error: null };
      });
    }),
    activeReplyJob: vi.fn(() => later(server.delay.active, () => server.job && (server.job.status === 'pending' || server.job.status === 'running')
      ? { id: server.job.id, status: server.job.status, conversation_id: 'c1', error: null } : null)),
    codeTaskReviews: vi.fn(async () => ({ items: [] })),
  },
}));
vi.mock('../components/useCodeTaskReports', () => ({ useCodeTaskReports: () => {} }));
vi.mock('../shell/localStore', () => ({ backgroundStyle: () => undefined }));
vi.mock('../shell/ShellContext', () => ({
  useShell: () => ({ closeApp: () => {}, addToast: () => {}, names: { companion: '阿远', user: '小满' }, backgrounds: {} }),
}));

const msg = (id: string, role: 'user' | 'assistant', content: string, status: WeimianMessage['status'], at: number): WeimianMessage =>
  ({ id, role, content, status, created_at: 1_790_000_000 + at, updated_at: 1_790_000_000 + at });

/** 后台任务开始：服务器先插一条"生成中"的占位。 */
const startedJob = () => {
  server.job = { id: 'job-1', status: 'running' };
  server.messages.push(msg('placeholder', 'assistant', '', 'streaming', 20));
};
/** 服务器把回复存好、再把任务标成完成（线上两步之间只有几毫秒）。 */
const finishReply = (text = '我回来啦') => {
  server.messages = server.messages.filter(item => item.id !== 'placeholder');
  server.messages.push(msg('placeholder', 'assistant', text, 'complete', 20));
  if (server.job) server.job.status = 'succeeded';
};

let container: HTMLDivElement;
let root: Root;
// 分小段推进时间：真手机上每个回应回来后 React 立刻提交；一次推进很久会把好几轮挤进同一个 act。
const advance = async (ms: number) => {
  for (let passed = 0; passed < ms; passed += 50) {
    await act(async () => { await vi.advanceTimersByTimeAsync(Math.min(50, ms - passed)); });
  }
};
const text = () => container.textContent || '';

const mount = async () => {
  const { default: WeimianChat } = await import('./WeimianChat');
  await act(async () => { root.render(<WeimianChat />); });
  await advance(100);
};

beforeEach(() => {
  vi.useFakeTimers();
  Element.prototype.scrollTo = function scrollTo() {} as any;
  Element.prototype.scrollIntoView = function scrollIntoView() {} as any;
  Object.assign(server, {
    messages: [msg('u1', 'user', '在吗', 'complete', 10)], job: null, inflight: 0, maxInflight: 0,
    failReplyJob: 0, hangReplyJob: 0, delay: { conversation: 10, replyJob: 10, active: 10 },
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

describe('回复在服务器完成后页面要显示出来', () => {
  it('"任务已完成"配上一份回复存好前读的旧记录时，不会停在旧样子', async () => {
    startedJob();
    // 聊天记录这次请求先读（回复还没存），任务状态这次请求后读（已完成），两份一起回到手机。
    server.delay = { conversation: 900, replyJob: 1500, active: 10 };
    await mount();
    await advance(1700);
    finishReply();
    await advance(20_000);
    expect(text()).toContain('我回来啦');
    expect(text()).not.toContain('停止生成');
    expect(text()).not.toContain('后台回复中');
  });

  it('打开页面时回复恰好写完：先问任务再读记录，不会留下一个没人管的"生成中"', async () => {
    startedJob();
    server.delay = { conversation: 1000, replyJob: 10, active: 500 };
    await mount();
    // 页面已经发出请求，服务器这时把回复存好、任务标成完成。
    finishReply();
    await advance(20_000);
    expect(text()).toContain('我回来啦');
    expect(text()).not.toContain('停止生成');
  });

  it('服务器慢的时候不叠请求：同一时刻最多一个在路上', async () => {
    startedJob();
    server.delay = { conversation: 4000, replyJob: 3000, active: 10 };
    await mount();
    server.maxInflight = server.inflight;
    await advance(30_000);
    finishReply();
    await advance(30_000);
    expect(server.maxInflight).toBe(1);
    expect(text()).toContain('我回来啦');
  });

  it('轮询偶尔 500（database is locked）不打断，回复照样显示，也不留红条', async () => {
    startedJob();
    await mount();
    server.failReplyJob = 2;
    await advance(3000);
    finishReply();
    await advance(10_000);
    expect(text()).toContain('我回来啦');
    expect(text()).not.toContain('请求失败');
  });

  it('一次请求悬着不回来，轮询也不会卡死', async () => {
    startedJob();
    server.hangReplyJob = 1;
    await mount();
    finishReply();
    await advance(30_000);
    expect(text()).toContain('我回来啦');
    expect(text()).not.toContain('后台回复中');
  });
});

describe('保底问候要能认出来', () => {
  it('delivery=silence_greeting 的阿远消息显示「保底问候」标签，普通消息不显示', async () => {
    server.messages = [
      msg('u1', 'user', '在吗', 'complete', 10),
      { ...msg('g1', 'assistant', '好久没听到你说话', 'complete', 20), delivery: 'silence_greeting' },
      { ...msg('a1', 'assistant', '我自己想起你了', 'complete', 30), delivery: 'chat' },
    ];
    await mount();
    await advance(500);
    expect(text()).toContain('好久没听到你说话');
    expect(text().split('保底问候').length - 1).toBe(1);
    const tag = Array.from(container.querySelectorAll('div')).find(el => el.textContent === '保底问候');
    expect(tag?.getAttribute('title')).toContain('阿远');
  });
});
