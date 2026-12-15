import React from 'react';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock('../shell/ShellContext', () => ({ useShell: () => ({ closeApp: vi.fn(), names: { companion: '阿眠', user: '小鱼' } }) }));
const api = vi.hoisted(() => ({ WeimianBackend: { treasuryStatus: vi.fn() } }));
vi.mock('../lib/weimianBackend', () => api);
import TreasuryApp from './TreasuryApp';

let container: HTMLDivElement; let root: Root;
beforeEach(() => { container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); });

it('shows balance and ledger entries', async () => {
  api.WeimianBackend.treasuryStatus.mockResolvedValue({
    account: { id: 't', name: '小金库', balance: 511.55, target: 699, remaining: 187.45, progress: 73.18, hidden: 1, archived: 1 },
    today: { date: '2026-11-22', checkin_amount: null, task_amount: 0, xhs_amount: 0, penalty_amount: 0, total: 0 },
    recent_events: [], month: { key: '2026-11', income: 30, expense: 40 }, all_time: { income: 656.28, expense: 144.73 },
    entries: [{ id: 'e1', kind: 'expense', amount: 39.99, date: '2026-11-12', note: '玩偶礼物', actor: 'companion', category: '' }, { id: 'e2', kind: 'income', amount: 1.9, date: '2026-11-18', note: '签到', actor: 'companion', category: '' }],
  });
  await act(async () => { root.render(<TreasuryApp />); });
  const text = container.textContent || '';
  expect(text).toContain('¥511.55');
  expect(text).toContain('签到'); expect(text).toContain('+¥1.90'); expect(text).not.toContain('玩偶礼物');
  const expenseTab = [...container.querySelectorAll('button[role="tab"]')].find(b => b.textContent === '支出') as HTMLButtonElement;
  await act(async () => { expenseTab.click(); });
  expect(container.textContent).toContain('玩偶礼物'); expect(container.textContent).toContain('-¥39.99');
  expect(container.querySelector('[data-testid="treasury-tab-total"]')?.textContent).toBe('-¥39.99');
  expect(text).toContain('累计支出 ¥144.73');
});

it('still renders when the backend has no entries field (old server)', async () => {
  api.WeimianBackend.treasuryStatus.mockResolvedValue({ account: { id: 't', name: '小金库', balance: 5, target: 699, remaining: 694, progress: 1, hidden: 1, archived: 1 }, today: { date: 'd', checkin_amount: null, task_amount: 0, xhs_amount: 0, penalty_amount: 0, total: 0 }, recent_events: [] });
  await act(async () => { root.render(<TreasuryApp />); });
  expect(container.textContent).toContain('¥5.00');
  expect(container.textContent).toContain('还没有账目');
});

it('detail area is its own vertical scroll container (mobile)', async () => {
  api.WeimianBackend.treasuryStatus.mockResolvedValue({ account: { id: 't', name: '小金库', balance: 5, target: 699, remaining: 694, progress: 1, hidden: 1, archived: 1 }, today: { date: 'd', checkin_amount: null, task_amount: 0, xhs_amount: 0, penalty_amount: 0, total: 0 }, recent_events: [],
    entries: [{ id: 'a', kind: 'income', amount: 1, date: 'd', note: 'x', actor: 'companion', category: '' }, { id: 'b', kind: 'income', amount: 2.5, date: 'd', note: 'y', actor: 'user', category: '' }] });
  await act(async () => { root.render(<TreasuryApp />); });
  const main = container.querySelector('[data-testid="treasury-scroll"]') as HTMLElement;
  expect(main.className).toContain('overflow-y-auto'); expect(main.className).toContain('min-h-0'); expect(main.className).toContain('flex-1');
  expect(main.style.touchAction).toBe('pan-y');
  expect(container.querySelector('[data-testid="treasury-tab-total"]')?.textContent).toBe('+¥3.50');
});
