import { describe, expect, it } from 'vitest';
import { dayKey, dayLabel, statusLine, stampText, wakeText } from './CoupleTraces';

describe('couple traces helpers', () => {
  const now = new Date(2026, 9, 31, 17, 0);
  const at = (y: number, m: number, d: number, h = 9, min = 5) => new Date(y, m - 1, d, h, min).getTime() / 1000;

  it('shows year only for other years', () => {
    expect(stampText(at(2026, 10, 31), now)).toBe('10月31日 09:05');
    expect(stampText(at(2025, 1, 3, 23, 0), now)).toBe('2025年1月3日 23:00');
  });

  it('labels days relative to today', () => {
    expect(dayLabel(dayKey(at(2026, 10, 31)), now)).toBe('今天');
    expect(dayLabel(dayKey(at(2026, 10, 30)), now)).toBe('昨天');
    expect(dayLabel(dayKey(at(2025, 12, 31)), now)).toBe('2025年12月31日');
  });

  it('describes when the companion wakes next', () => {
    expect(wakeText(at(2026, 10, 31, 20, 30), now)).toBe('20:30');
    expect(wakeText(at(2026, 11, 1, 0, 0), now)).toBe('明天 00:00');
    const base = { running_since: null, running_thought: '', last_wake_at: null, next_wake_at: null, paused_until: null, next_intention: '' };
    expect(statusLine({ ...base, state: 'running' }, now)).toBe('正在自由活动');
    expect(statusLine({ ...base, state: 'waiting', next_wake_at: at(2026, 10, 31, 20, 30) }, now)).toBe('预计 20:30 醒来');
    expect(statusLine({ ...base, state: 'paused', paused_until: at(2026, 11, 1, 0, 0) }, now)).toBe('今天歇着，明天 00:00 再醒');
    expect(statusLine({ ...base, state: 'waiting' }, now)).toBe('在休息');
  });
});
