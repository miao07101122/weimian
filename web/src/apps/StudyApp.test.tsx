import React from 'react';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { WeimianApiError } from '../lib/weimianBackend';
import type { PauseOverview, VocabWord } from '../lib/studyBackend';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('../shell/ShellContext', () => ({ useShell: () => ({ closeApp: vi.fn(), names: { companion: '阿眠', user: '小鱼' } }) }));
const api = vi.hoisted(() => ({
  VocabApi: { today: vi.fn(), review: vi.fn(), undo: vi.fn(), stats: vi.fn(), setNewPerDay: vi.fn(), words: vi.fn() },
  PauseApi: { overview: vi.fn(), pause: vi.fn(), resume: vi.fn() },
  ScheduleApi: { overview: vi.fn(), add: vi.fn(), edit: vi.fn(), remove: vi.fn() },
}));
vi.mock('../lib/studyBackend', () => api);

import StudyApp from './StudyApp';

const word = (id: string, box = 0): VocabWord => ({
  id, word: id, meaning: `${id}的意思`, source: '', example: '', added_by: id === 'thrive' ? 'companion' : 'user', box, due_at: 0,
  reviews: 0, correct: 0, lapses: 0, introduced_on: null, last_reviewed_at: null, status: box ? 'learning' : 'new',
});
const stats = { total: 3, new: 2, learning: 1, familiar: 0, mastered: 0, due_today: 1, reviewed_today: 0, today: {} };
const now = Math.floor(Date.now() / 1000);
const overview = (over: Partial<PauseOverview> = {}): PauseOverview => ({
  now, phone: { state: 'ready', last_report: '刚刚', stale: false },
  active: [{ id: 'p1', label: '小红书', state: 'active', status_text: '暂停中', started_at: now - 120, until: now + 58 * 60, minutes_left: 58, opened: 2, emergency_used: false, set_by: 'companion', message: '早点睡' }],
  recent: [], apps: [{ label: '微信', minutes: 65 }, { label: '抖音', minutes: 20 }],
  limits: { min_minutes: 1, max_minutes: 240, max_active: 3, message_limit: 80 }, ...over,
});

const course = { id: 'c1', name: '大学英语', weekday: 1, weekday_name: '周一', start: '10:10', end: '11:50', room: 'A201', teacher: '', note: '', added_by: 'companion' };
const sched = { courses: [course], day: '2026-11-09', clock: '09:00', weekday: 1, weekday_name: '周一', today: [course], next: course, in_class: false, tomorrow: [] };

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  vi.clearAllMocks();
  api.VocabApi.today.mockResolvedValue({ day: '2026-11-01', due: [word('abandon', 1)], new: [word('boost'), word('thrive')], introduced_today: 0, new_per_day: 15, stats });
  api.VocabApi.review.mockResolvedValue({});
  api.PauseApi.overview.mockResolvedValue(overview());
  api.ScheduleApi.overview.mockResolvedValue(sched);
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });
const buttons = () => [...container.querySelectorAll('button')];
const click = async (text: string) => {
  // 先认 aria-label，再认开头的字（"认识"不能点到"不认识"），最后才是包含。
  const all = buttons();
  const el = all.find(b => b.getAttribute('aria-label') === text) || all.find(b => b.textContent?.startsWith(text)) || all.find(b => b.textContent?.includes(text));
  if (!el) throw new Error(`no button ${text}: ${container.textContent}`);
  act(() => el.click());
  await flush();
};

describe('StudyApp', () => {
  it('home shows today, review grades and undoes', async () => {
    act(() => root.render(<StudyApp />));
    await flush();
    expect(container.textContent).toContain('复习 1 · 新词 2');
    expect(container.textContent).toContain('小红书正在歇');
    await click('开始复习');
    expect(container.textContent).toContain('abandon');
    await click('认识');
    expect(api.VocabApi.review).toHaveBeenCalledWith('abandon', 'know');
    expect(container.textContent).toContain('boost');
    await click('不认识');
    // 伴侣加的词用设置里的名字标出来。
    expect(container.textContent).toContain('阿眠加的');
    api.VocabApi.undo.mockResolvedValue({ word: word('boost') });
    await click('撤销上一个');
    expect(api.VocabApi.undo).toHaveBeenCalled();
    expect(container.textContent).toContain('boost');
    expect(container.textContent).toContain('这一轮 1 / 3');
  });

  it('schedule: home card shows next class, page lists it and marks the companion', async () => {
    act(() => root.render(<StudyApp />));
    await flush();
    expect(container.textContent).toContain('下一节：10:10 大学英语 · A201');
    await click('课表');
    expect(container.textContent).toContain('10:10–11:50');
    expect(container.textContent).toContain('阿眠加的');
    expect(container.textContent).toContain('今天');
  });

  it('pause page: who set it, pick one of several matches', async () => {
    act(() => root.render(<StudyApp />));
    await flush();
    await click('暂停App');
    expect(container.textContent).toContain('阿眠设的');
    expect(container.textContent).toContain('「早点睡」');
    expect(container.textContent).toMatch(/还剩5[89] 分钟/); // 往上取整，和手机盖页一样
    expect(container.textContent).not.toContain('阿远');
    await click('抖音');
    api.PauseApi.pause.mockRejectedValueOnce(new WeimianApiError('名字对上好几个 App，选一个：', 409, {
      choices: [{ label: '抖音', app: 'com.ss.android.ugc.aweme' }, { label: '抖音极速版', app: 'com.ss.android.ugc.aweme.lite' }],
    }));
    await click('让抖音歇 30 分钟');
    expect(container.textContent).toContain('选一个');
    api.PauseApi.pause.mockResolvedValueOnce({ id: 'p2', label: '抖音极速版', minutes: 30, until: now + 1800, stale: false });
    await click('com.ss.android.ugc.aweme.lite');
    expect(api.PauseApi.pause).toHaveBeenLastCalledWith('com.ss.android.ugc.aweme.lite', 30, '');
    expect(container.textContent).toContain('抖音极速版歇 30 分钟');
  });

  it('no accessibility: explains how to turn it on and hides the form', async () => {
    api.PauseApi.overview.mockResolvedValue(overview({ phone: { state: 'no_accessibility', last_report: '刚刚', stale: false }, active: [] }));
    act(() => root.render(<StudyApp />));
    await flush();
    await click('暂停App');
    expect(container.textContent).toContain('手机上还没打开「暂停App」');
    expect(container.textContent).toContain('未眠 · 暂停App');
    expect(container.textContent).not.toContain('让一个 App 歇一会儿');
  });

  it('offline: says so without an error', async () => {
    api.PauseApi.overview.mockResolvedValue(overview({ phone: { state: 'offline', last_report: '', stale: false }, active: [], apps: [] }));
    act(() => root.render(<StudyApp />));
    await flush();
    expect(container.textContent).toContain('暂时连不上手机');
    await click('暂停App');
    expect(container.textContent).toContain('暂时连不上手机服务');
    expect(container.querySelector('[role="alert"]')).toBeNull();
  });
});
