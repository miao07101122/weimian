import { describe, expect, it } from 'vitest';
import { durationText, recentExercises, sleepByNight, staleNotice, syncText, trend } from './healthBand';
import type { WeimianBandDay } from './weimianBackend';

const at = (m: number, d: number, h = 8, min = 0) => new Date(2026, m - 1, d, h, min).getTime() / 1000;
const day = (iso: string, extra: Partial<WeimianBandDay> = {}): WeimianBandDay => ({
  day: iso, generated_at: null, received_at: null, has_data: true, steps: null,
  heart_rate: { latest: null, latest_at: null, avg: null, min: null, max: null },
  spo2: { latest: null, latest_at: null }, sleep: null, exercises: [], ...extra,
});

describe('band helpers', () => {
  it('formats durations', () => {
    expect(durationText(466)).toBe('7小时46分');
    expect(durationText(480)).toBe('8小时');
    expect(durationText(25)).toBe('25分');
    expect(durationText(null)).toBe('—');
  });

  it('says how long the band has been silent', () => {
    expect(staleNotice(1, '2026-10-31')).toBeNull();
    expect(staleNotice(16, '2026-10-15')).toEqual({ title: '手环已经 16 天没同步了', detail: '打开中转 App 重新登录一下（最后一次有数据是 10月15日）。' });
  });

  it('counts each night once, on the day she woke up', () => {
    const night = { start: at(10, 30, 23, 30), end: at(10, 31, 7, 16), minutes: 466, stages: { 深睡: 80 } };
    const nap = { start: at(10, 31, 13), end: at(10, 31, 13, 40), minutes: 40, stages: {} };
    // 10-31 和 11-01 两次上报都带着同一觉；11-01 那次还带了午睡
    const nights = sleepByNight([day('2026-10-31', { sleep: night }), day('2026-11-01', { sleep: nap })]);
    expect([...nights.keys()]).toEqual(['2026-10-31']);
    expect(nights.get('2026-10-31')?.minutes).toBe(466);
  });

  it('builds a trend with gaps instead of zeros', () => {
    const days = [
      day('2026-10-29', { steps: 8000, heart_rate: { latest: 70, latest_at: null, avg: 71.4, min: 50, max: 120 } }),
      day('2026-10-30', { has_data: false, steps: 0 }), // 中转 App 掉登录那天上报的 0
      day('2026-10-31', { steps: 4321, sleep: { start: at(10, 30, 23), end: at(10, 31, 7), minutes: 480, stages: {} } }),
    ];
    const points = trend(days, '2026-11-01', 4);
    expect(points.map(p => p.day)).toEqual(['2026-10-29', '2026-10-30', '2026-10-31', '2026-11-01']);
    expect(points.map(p => p.steps)).toEqual([8000, null, 4321, null]);
    expect(points.map(p => p.sleep)).toEqual([null, null, 480, null]);
    expect(points[0].heart).toBe(71.4);
    // 跨月：30 天的窗口从上个月开始
    expect(trend(days, '2026-11-01', 30)[0].day).toBe('2026-10-03');
  });

  it('lists exercises once each, newest first', () => {
    const run = { name: '跑步', start: at(10, 30, 19), end: at(10, 30, 19, 30), minutes: 30 };
    const walk = { name: '步行', start: at(10, 31, 20), end: at(10, 31, 20, 40), minutes: 40 };
    const list = recentExercises([day('2026-10-30', { exercises: [run] }), day('2026-10-31', { exercises: [walk, run] })]);
    expect(list.map(e => e.name)).toEqual(['步行', '跑步']);
  });

  it('describes when it last synced', () => {
    expect(syncText(at(11, 1, 8, 30), '2026-11-01')).toBe('今天 08:30 同步');
    expect(syncText(at(10, 31, 22, 5), '2026-11-01')).toBe('昨天 22:05 同步');
    expect(syncText(at(10, 15, 9), '2026-11-01')).toBe('10月15日 09:00 同步');
    expect(syncText(null, '2026-11-01')).toBe('');
  });
});
