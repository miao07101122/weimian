import { describe, expect, it } from 'vitest';
import { addDays } from './dates';
import { dayKind, forecast, groupRuns, statusText } from './periodPredict';

/** 从 start 起连续 len 天 */
const span = (start: string, len: number) => Array.from({ length: len }, (_, i) => addDays(start, i));
/** 每段 [开始, 天数] */
const periods = (...list: [string, number][]) => list.flatMap(([start, len]) => span(start, len));

describe('period forecast', () => {
  it('regular 28-day cycles', () => {
    const starts = ['2026-05-10', '2026-06-07', '2026-07-05', '2026-08-02', '2026-08-30', '2026-09-27', '2026-10-25'];
    const f = forecast(periods(...starts.map(s => [s, 5] as [string, number])), '2026-11-01');
    expect(f.usedDefaults).toBe(false);
    expect(f.cycleLength).toBe(28);
    expect(f.cycleSamples).toBe(6);
    expect(f.periodLength).toBe(5);
    expect(f.next).toEqual({ start: '2026-11-22', end: '2026-11-26', ovulation: '2026-11-08', fertileStart: '2026-11-03', fertileEnd: '2026-11-09' });
    expect(f.daysUntilNext).toBe(21);
    expect(f.lateDays).toBe(0);
    expect(statusText(f).title).toBe('距下次经期约 21 天');
    // 往后再推两个周期，日历翻到下个月也有
    expect(f.cycles.map(c => c.start)).toEqual(['2026-11-22', '2026-12-20', '2027-01-17']);
  });

  it('only the latest 6 cycles count', () => {
    // 最早那次和后面差 40 天，第 7 个周期以前的不算进平均
    const starts = ['2026-03-31', '2026-05-10', '2026-06-07', '2026-07-05', '2026-08-02', '2026-08-30', '2026-09-27', '2026-10-25'];
    const f = forecast(periods(...starts.map(s => [s, 5] as [string, number])), '2026-11-01');
    expect(f.cycleSamples).toBe(6);
    expect(f.cycleLength).toBe(28);
  });

  it('irregular cycles: averages, and leaves out <15 / >60 day gaps', () => {
    // 周期：26、35、90（漏记，不算）、10（标错，不算）、30
    const f = forecast(periods(['2026-01-05', 4], ['2026-01-31', 6], ['2026-03-07', 5], ['2026-06-05', 3], ['2026-06-15', 5], ['2026-07-15', 5]), '2026-07-25');
    expect(f.usedDefaults).toBe(false);
    expect(f.cycleSamples).toBe(3);
    expect(f.cycleLength).toBe(30); // (26+35+30)/3 = 30.3
    expect(f.periodLength).toBe(5); // 最近 6 段 (4+6+5+3+5+5)/6 = 4.7
    expect(f.next?.start).toBe('2026-08-14');
    expect(f.next?.ovulation).toBe('2026-07-31');
  });

  it('little data: falls back to 28 / 5 and says so', () => {
    const one = forecast(span('2026-10-20', 4), '2026-11-01');
    expect(one.usedDefaults).toBe(true);
    expect(one.cycleLength).toBe(28);
    expect(one.periodLength).toBe(5);
    expect(one.cycleSamples).toBe(0);
    expect(one.next).toEqual({ start: '2026-11-17', end: '2026-11-21', ovulation: '2026-11-03', fertileStart: '2026-10-29', fertileEnd: '2026-11-04' });
    // 两段只有一个周期，还是按常见值
    const two = forecast(periods(['2026-09-20', 5], ['2026-10-20', 5]), '2026-11-01');
    expect(two.usedDefaults).toBe(true);
    expect(two.cycleLength).toBe(28);
    // 一次都没标
    const none = forecast([], '2026-11-01');
    expect(none.next).toBeNull();
    expect(none.cycles).toEqual([]);
    expect(statusText(none).title).toBe('还没有记录');
    expect(dayKind('2026-11-05', none, new Set())).toBeNull();
  });

  it('crosses months and years', () => {
    const f = forecast(span('2026-12-30', 5), '2027-01-10');
    expect(f.runs).toEqual([{ start: '2026-12-30', end: '2027-01-03', length: 5, ongoing: false }]);
    expect(f.next).toEqual({ start: '2027-01-27', end: '2027-01-31', ovulation: '2027-01-13', fertileStart: '2027-01-08', fertileEnd: '2027-01-14' });
    // 闰年二月
    expect(groupRuns(span('2028-02-27', 4), '2028-03-10')[0]).toMatchObject({ start: '2028-02-27', end: '2028-03-01', length: 4 });
    // 跨月的 28 天周期
    const g = forecast(periods(['2026-01-30', 5], ['2026-02-27', 5], ['2026-03-27', 5]), '2026-04-03');
    expect(g.cycleLength).toBe(28);
    expect(g.next?.start).toBe('2026-04-24');
  });

  it('one forgotten day stays in the same period, a longer gap does not', () => {
    const runs = groupRuns(['2026-10-01', '2026-10-02', '2026-10-04', '2026-10-05', '2026-10-09'], '2026-11-01');
    expect(runs.map(r => [r.start, r.end, r.length])).toEqual([['2026-10-01', '2026-10-05', 5], ['2026-10-09', '2026-10-09', 1]]);
  });

  it('late and long-unlogged periods', () => {
    const regular = periods(['2026-08-01', 5], ['2026-08-29', 5], ['2026-09-26', 5]);
    const late = forecast(regular, '2026-10-27');
    expect(late.next?.start).toBe('2026-10-24');
    expect(late.lateDays).toBe(3);
    expect(statusText(late).title).toBe('比估计的晚了 3 天');
    expect(dayKind('2026-10-27', late, new Set(regular))).toBe('predicted'); // 估计的这几天里今天往后还画虚线
    expect(dayKind('2026-10-25', late, new Set(regular))).toBeNull(); // 已经过去的不画
    const stale = forecast(regular, '2027-01-15');
    expect(stale.stale).toBe(true);
    expect(stale.lateDays).toBe(0);
    expect(stale.next?.start).toBe('2027-01-16');
    expect(statusText(stale).title).toBe('已经 111 天没标了');
  });

  it('during a period', () => {
    const days = [...periods(['2026-09-01', 5], ['2026-09-29', 5]), ...span('2026-10-27', 3)];
    const f = forecast(days, '2026-10-29');
    expect(f.dayOfPeriod).toBe(3);
    expect(f.current?.start).toBe('2026-10-27');
    expect(f.lateDays).toBe(0);
    expect(f.next?.start).toBe('2026-11-24');
    expect(statusText(f)).toEqual({ title: '经期第 3 天', detail: '估计 10月31日 前后结束' });
    expect(dayKind('2026-10-30', f, new Set(days))).toBe('predicted');
    expect(dayKind('2026-11-01', f, new Set(days))).toBeNull();
    // 昨天还标着，今天还没标
    const next = forecast(days, '2026-10-30');
    expect(next.dayOfPeriod).toBeNull();
    expect(statusText(next).title).toBe('经期第 4 天？');
  });

  it('marks ovulation and fertile days on the calendar', () => {
    const days = periods(['2026-09-01', 5], ['2026-09-29', 5], ['2026-10-27', 5]);
    const f = forecast(days, '2026-11-02');
    const marked = new Set(days);
    expect(f.next?.ovulation).toBe('2026-11-10');
    expect(dayKind('2026-11-10', f, marked)).toBe('ovulation');
    expect(dayKind('2026-11-05', f, marked)).toBe('fertile');
    expect(dayKind('2026-11-11', f, marked)).toBe('fertile');
    expect(dayKind('2026-11-12', f, marked)).toBeNull();
    expect(dayKind('2026-11-04', f, marked)).toBeNull();
    expect(dayKind('2026-11-24', f, marked)).toBe('predicted');
    expect(dayKind('2026-10-28', f, marked)).toBe('period');
  });
});
