import React from 'react';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ShellProvider } from '../shell/ShellContext';
import { AppID } from '../shell/apps';
import { localToday } from '../lib/dates';
import WeimianHealth from './WeimianHealth';
import WeimianCouple from './WeimianCouple';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('../shell/localStore', () => ({
  DEFAULT_PROFILE: { name: '', avatar: '' },
  loadUserProfile: vi.fn(async () => ({ name: '', avatar: '' })),
  saveUserProfile: vi.fn(async () => {}),
  loadBackgrounds: vi.fn(async () => ({})),
  saveBackgrounds: vi.fn(async () => {}),
  backgroundStyle: () => undefined,
  shrinkImage: vi.fn(),
}));

const backend = vi.hoisted(() => ({
  companionProfile: vi.fn(async () => ({ name: '阿眠', persona: '', avatar_url: null, user_name: '小鱼' })),
  healthBand: vi.fn(async (): Promise<any> => ({ available: false })),
  periodDays: vi.fn(async (): Promise<any> => ({ today: '', days: [] })),
  changePeriodDays: vi.fn(async (): Promise<any> => ({ today: '', days: [] })),
  coupleMonth: vi.fn(async (): Promise<any> => ({ items: [] })),
  coupleItems: vi.fn(async () => ({ items: [] })),
  countdowns: vi.fn(async () => ({ today: '', items: [] })),
  addCoupleItem: vi.fn(async () => ({})),
  updateCoupleItem: vi.fn(async () => ({})),
  deleteCoupleItem: vi.fn(async () => ({})),
}));
vi.mock('../lib/weimianBackend', () => ({ WeimianBackend: backend }));

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  sessionStorage.clear();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.clearAllMocks(); });

const flush = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
const render = async (node: React.ReactNode) => { act(() => root.render(<ShellProvider initialApp={AppID.Health}>{node}</ShellProvider>)); await flush(); await flush(); };
const tab = (label: string) => [...container.querySelectorAll<HTMLButtonElement>('[role="tab"]')].find(el => el.textContent === label)!;
const text = () => container.textContent || '';

describe('health app', () => {
  it('band tab says the phone is unreachable instead of erroring', async () => {
    await render(<WeimianHealth />);
    expect([...container.querySelectorAll('[role="tab"]')].map(el => el.textContent)).toEqual(['手环', '心情', '经期']);
    expect(text()).toContain('暂时连不上手机');
  });

  it('band tab warns when the band stopped syncing', async () => {
    const today = localToday();
    backend.healthBand.mockResolvedValueOnce({
      available: true, today, last_data_day: '2026-10-15', stale_days: 16, never_synced: false, latest: null,
      status: { reported: true, available: true, permission_ready: true, error: '', received_at: 1, missing_permissions: [] },
      days: [{ day: '2026-10-15', generated_at: 1, received_at: 1, has_data: true, steps: 4321, heart_rate: { latest: 66, latest_at: null, avg: 70, min: 50, max: 120 }, spo2: { latest: null, latest_at: null }, sleep: null, exercises: [] }],
    });
    await render(<WeimianHealth />);
    expect(text()).toContain('手环已经 16 天没同步了');
    expect(text()).toContain('打开中转 App 重新登录');
    expect(text()).toContain('10月15日的步数');
    expect(text()).toContain('4,321');
  });

  it('period tab toggles today and shows the estimate disclaimer', async () => {
    const today = localToday();
    backend.periodDays.mockResolvedValueOnce({ today, days: [] });
    backend.changePeriodDays.mockResolvedValueOnce({ today, days: [today] });
    await render(<WeimianHealth />);
    act(() => tab('经期').click());
    await flush();
    expect(text()).toContain('还没有记录');
    expect(text()).toContain('不能当避孕依据');
    expect(text()).toContain('阿眠也能看到这些记录');
    expect(text()).not.toMatch(/伴侣|用户/);
    const toggle = container.querySelector<HTMLButtonElement>('[role="switch"][aria-label="今天是经期"]')!;
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    await act(async () => { toggle.click(); });
    await flush();
    expect(backend.changePeriodDays).toHaveBeenCalledWith({ mark: [{ start: today }] });
    expect(text()).toContain('经期第 1 天');
    expect(text()).toContain('数据少，先按常见值估');
    expect(container.querySelector('[role="switch"][aria-label="今天是经期"]')!.getAttribute('aria-checked')).toBe('true');
  });

  it('mood tab uses the configured names and reads by month', async () => {
    const today = localToday();
    backend.coupleMonth.mockResolvedValue({ items: [
      { id: 'm1', kind: 'mood', title: '想念', content: '今天下雨', actor: 'companion', event_date: today, metadata: { mood: '想念' }, created_at: 1, updated_at: 1 },
    ] });
    await render(<WeimianHealth />);
    act(() => tab('心情').click());
    await flush(); await flush();
    expect(backend.coupleMonth).toHaveBeenCalledWith('mood', today.slice(0, 7));
    expect(text()).toContain('阿眠');
    expect(text()).toContain('小鱼');
    expect(text()).toContain('今天下雨');
    expect(text()).not.toMatch(/伴侣|用户/);
  });

  it('couple space no longer has the mood calendar', async () => {
    await render(<WeimianCouple />);
    // 首页"在一起N天"右边是倒数日那一行（main 上把打卡换成了它），功能格正好 6 个
    expect(container.querySelector('button[aria-label="倒数日"]')).not.toBeNull();
    const cells = [...container.querySelectorAll('.grid-cols-3 > button b')].map(el => el.textContent);
    expect(cells).toEqual(['情书', '心愿单', 'TA的动态', '悄悄话', '留言签', '近况']);
    expect(text()).not.toContain('心情日历');
    expect(text()).not.toContain('打卡');
  });
});
