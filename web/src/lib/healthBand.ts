// 健康 · 手环：把手机服务存的"每天最后一次上报"整理成页面要的样子。
// 手机每次上报的是当时读到的：今天的步数、近 3 天的心率、近 4 天里最近的一觉、近 3 天的运动。
// 所以趋势里步数按天就准；睡眠按"醒来那天"归，同一觉不会算两天；心率只能看每天同步时近 3 天的平均。

import type { WeimianBandDay, WeimianBandExercise, WeimianBandSnapshot } from './weimianBackend';
import { addDays, dayOf, diffDays, hm, md } from './dates';

/** 7小时46分 / 25分 */
export const durationText = (minutes: number | null | undefined) => {
  if (minutes === null || minutes === undefined || !Number.isFinite(minutes)) return '—';
  const total = Math.max(0, Math.round(minutes));
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h ? `${h}小时${m ? `${m}分` : ''}` : `${m}分`;
};

/** 手环断了两天以上（和近况里同一个规则）：要她打开中转 App 重新登录。 */
export const staleNotice = (staleDays: number, lastDataDay: string | null) =>
  staleDays >= 2
    ? { title: `手环已经 ${staleDays} 天没同步了`, detail: `打开中转 App 重新登录一下${lastDataDay ? `（最后一次有数据是 ${md(lastDataDay)}）` : ''}。` }
    : null;

/** 每晚睡了多久，按醒来那天归；同一天有两段取长的那段（午睡不顶掉晚上那觉）。 */
export function sleepByNight(days: WeimianBandDay[], latest?: WeimianBandSnapshot | null) {
  const nights = new Map<string, { minutes: number; start: number; end: number; stages: Record<string, number> }>();
  for (const item of [...days, ...(latest ? [latest] : [])]) {
    const s = item.sleep;
    if (!s || !s.end || !s.minutes) continue;
    const day = dayOf(s.end);
    const prev = nights.get(day);
    if (!prev || s.minutes > prev.minutes) nights.set(day, { minutes: s.minutes, start: s.start || s.end - s.minutes * 60, end: s.end, stages: s.stages || {} });
  }
  return nights;
}

export interface TrendPoint { day: string; steps: number | null; sleep: number | null; heart: number | null }

/** 最近 n 天（到 today 为止）每天一个点；那天没同步到真数据的是 null（不画成 0）。 */
export function trend(days: WeimianBandDay[], today: string, n: number, latest?: WeimianBandSnapshot | null): TrendPoint[] {
  const byDay = new Map(days.map(d => [d.day, d]));
  const nights = sleepByNight(days, latest);
  return Array.from({ length: n }, (_, i) => {
    const day = addDays(today, i - n + 1);
    const row = byDay.get(day);
    const real = Boolean(row?.has_data);
    return {
      day,
      steps: real && row?.steps !== null && row?.steps !== undefined ? row.steps : null,
      heart: real && row?.heart_rate.avg ? row.heart_rate.avg : null,
      sleep: nights.get(day)?.minutes ?? null,
    };
  });
}

export const average = (values: (number | null)[]) => {
  const real = values.filter((v): v is number => v !== null);
  return real.length ? real.reduce((a, b) => a + b, 0) / real.length : null;
};

/** 最近的运动（几天的上报里会重复出现同一次，按开始时间去重），新的在前。 */
export function recentExercises(days: WeimianBandDay[], latest?: WeimianBandSnapshot | null, limit = 8): WeimianBandExercise[] {
  const seen = new Map<number, WeimianBandExercise>();
  for (const item of [...days, ...(latest ? [latest] : [])]) for (const e of item.exercises || []) seen.set(e.start, e);
  return [...seen.values()].sort((a, b) => b.start - a.start).slice(0, limit);
}

/** 今天 08:30 同步 / 昨天 22:10 同步 / 10月15日 同步 */
export const syncText = (at: number | null | undefined, today: string) => {
  if (!at) return '';
  const day = dayOf(at);
  const gap = diffDays(today, day);
  return `${gap === 0 ? '今天' : gap === 1 ? '昨天' : md(day)} ${hm(at)} 同步`;
};

/** 睡眠分段的显示顺序和颜色。 */
export const SLEEP_STAGES: { key: string; label: string; color: string }[] = [
  { key: '深睡', label: '深睡', color: 'bg-indigo-400' },
  { key: '浅睡', label: '浅睡', color: 'bg-sky-300' },
  { key: 'REM', label: 'REM', color: 'bg-violet-300' },
  { key: '清醒', label: '清醒', color: 'bg-amber-200' },
  { key: '其他', label: '其他', color: 'bg-stone-200' },
];
