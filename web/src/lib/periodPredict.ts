// 经期预测：只用标过的"这天是经期"的日子算，全是估算，不能当避孕依据。
//
// - 连着的日子算一段经期；中间漏标一天（隔 1 天）也算同一段。
// - 周期长度 = 相邻两段开始日相差的天数，取最近最多 6 个周期；<15 或 >60 天的不算（多半是漏标或标错）。
// - 有效周期不到 2 个（只记过一两次，或者周期都离谱）时，周期按 28 天、经期按 5 天估，并注明"数据少，先按常见值估"。
// - 否则经期长度取最近最多 6 段已经结束的经期的平均；只标了 1 天的段不算（多半只标了开始那天）。
// - 排卵日 = 下次经期开始前 14 天；排卵期（易孕期）= 排卵日前 5 天到后 1 天。

import { addDays, diffDays, md } from './dates';

export const DEFAULT_CYCLE = 28;
export const DEFAULT_PERIOD = 5;
export const MAX_CYCLES = 6;
export const MIN_CYCLE = 15;
export const MAX_CYCLE = 60;
/** 两个标过的日子之间最多隔几天还算同一段（隔 1 天 = 差 2）。 */
const MERGE_DIFF = 2;
/** 晚了超过这么多天还没标，就当是没记，不再说"晚了N天"。 */
export const MAX_LATE = 30;

export interface PeriodRun {
  start: string;
  /** 最后一个标过的日子。 */
  end: string;
  /** 从开始到最后一天一共几天（含中间漏标的那天）。 */
  length: number;
  /** 今天或昨天还标着，可能还没结束。 */
  ongoing: boolean;
}

export interface PredictedCycle {
  start: string;
  end: string;
  ovulation: string;
  fertileStart: string;
  fertileEnd: string;
}

export interface PeriodForecast {
  today: string;
  runs: PeriodRun[];
  cycleLength: number;
  periodLength: number;
  /** 算周期平均用了几个周期（0 表示用的常见值）。 */
  cycleSamples: number;
  periodSamples: number;
  /** 数据少，周期按常见值估。 */
  usedDefaults: boolean;
  /** 今天标着经期时是第几天，否则 null。 */
  dayOfPeriod: number | null;
  /** 现在这段（最近一段、今天或昨天还标着）。 */
  current: PeriodRun | null;
  /** 下一次（或已经推迟的这一次）预测；一次都没标过时为 null。 */
  next: PredictedCycle | null;
  daysUntilNext: number | null;
  /** 比预测的开始日晚了几天（还没来），没晚就是 0。 */
  lateDays: number;
  /** 晚了一个多月还没标：多半是没记，预测从今天往后按规律推。 */
  stale: boolean;
  /** 往后几个周期的预测（日历上画虚线和排卵期用），第一个就是 next。 */
  cycles: PredictedCycle[];
}

export function groupRuns(days: string[], today: string): PeriodRun[] {
  const sorted = [...new Set(days)].filter(d => /^\d{4}-\d{2}-\d{2}$/.test(d)).sort();
  const runs: PeriodRun[] = [];
  for (const day of sorted) {
    const last = runs[runs.length - 1];
    if (last && diffDays(day, last.end) <= MERGE_DIFF) {
      last.end = day;
      last.length = diffDays(day, last.start) + 1;
    } else {
      runs.push({ start: day, end: day, length: 1, ongoing: false });
    }
  }
  const last = runs[runs.length - 1];
  if (last) last.ongoing = diffDays(today, last.end) <= 1 && diffDays(today, last.end) >= 0;
  return runs;
}

const average = (values: number[]) => Math.round(values.reduce((a, b) => a + b, 0) / values.length);

const cycleAt = (start: string, periodLength: number): PredictedCycle => {
  const ovulation = addDays(start, -14);
  return { start, end: addDays(start, periodLength - 1), ovulation, fertileStart: addDays(ovulation, -5), fertileEnd: addDays(ovulation, 1) };
};

export function forecast(days: string[], today: string, horizon = 3): PeriodForecast {
  const runs = groupRuns(days, today);
  const starts = runs.map(r => r.start);
  const gaps = starts.slice(1).map((s, i) => diffDays(s, starts[i])).slice(-MAX_CYCLES);
  const valid = gaps.filter(g => g >= MIN_CYCLE && g <= MAX_CYCLE);
  const usedDefaults = valid.length < 2;
  const cycleLength = usedDefaults ? DEFAULT_CYCLE : average(valid);
  // 经期长度只看已经结束的段；只标了 1 天的不算，太长（>15天）的多半是标错。数据少时和周期一样先按常见值。
  const finished = usedDefaults ? [] : runs.filter(r => !r.ongoing && r.length >= 2 && r.length <= 15).slice(-MAX_CYCLES);
  const periodLength = finished.length ? average(finished.map(r => r.length)) : DEFAULT_PERIOD;
  const last = runs[runs.length - 1];
  const current = last?.ongoing ? last : null;
  const markedToday = Boolean(last && last.end === today);
  const base: PeriodForecast = {
    today, runs, cycleLength, periodLength, cycleSamples: usedDefaults ? 0 : valid.length, periodSamples: finished.length,
    usedDefaults, dayOfPeriod: markedToday && last ? diffDays(today, last.start) + 1 : null, current,
    next: null, daysUntilNext: null, lateDays: 0, stale: false, cycles: [],
  };
  if (!last) return base;
  // 从最近一段的开始日往后推一个周期。正在经期里时下一次就是下个周期，不算晚。
  // 还没来、晚了 MAX_LATE 天以内：照实说晚了几天；再晚多半是没记，就按规律推到今天以后。
  let k = 1;
  let stale = false;
  const late = current ? 0 : diffDays(today, addDays(last.start, cycleLength));
  if (late > MAX_LATE) {
    stale = true;
    while (diffDays(addDays(last.start, cycleLength * k), today) < 0) k += 1;
  }
  const cycles = Array.from({ length: horizon }, (_, i) => cycleAt(addDays(last.start, cycleLength * (k + i)), periodLength));
  const next = cycles[0];
  return { ...base, next, cycles, daysUntilNext: diffDays(next.start, today), lateDays: stale ? 0 : Math.max(0, late), stale };
}

export type DayKind = 'period' | 'predicted' | 'ovulation' | 'fertile' | null;

/** 日历上某一天画什么：标过的经期 > 预测经期（只画今天及以后）> 排卵日 > 排卵期。 */
export function dayKind(day: string, f: PeriodForecast, marked: Set<string>): DayKind {
  if (marked.has(day)) return 'period';
  // 正在经期里，今天和后面几天还没标的，按预测画到估计结束那天。
  if (f.current && day >= f.today && day <= addDays(f.current.start, f.periodLength - 1)) return 'predicted';
  for (const c of f.cycles) {
    if (day >= c.start && day <= c.end && day >= f.today) return 'predicted';
  }
  for (const c of f.cycles) {
    if (day === c.ovulation) return 'ovulation';
    if (day >= c.fertileStart && day <= c.fertileEnd) return 'fertile';
  }
  return null;
}

/** 顶上一句话：经期第几天 / 还有几天 / 晚了几天。 */
export function statusText(f: PeriodForecast): { title: string; detail: string } {
  if (!f.runs.length) return { title: '还没有记录', detail: '标一次经期之后，这里会估算下一次什么时候来。' };
  if (f.current) {
    const end = addDays(f.current.start, f.periodLength - 1);
    if (f.dayOfPeriod === null) return { title: `经期第 ${diffDays(f.today, f.current.start) + 1} 天？`, detail: '昨天还标着。今天还是的话打开下面的开关，结束了就不用管。' };
    return { title: `经期第 ${f.dayOfPeriod} 天`, detail: end >= f.today ? `估计 ${md(end)} 前后结束` : '比平时长一点，结束那天就不用再标了' };
  }
  if (!f.next || f.daysUntilNext === null) return { title: '还没有记录', detail: '' };
  const lastRun = f.runs[f.runs.length - 1];
  if (f.stale) return { title: `已经 ${diffDays(f.today, lastRun.start)} 天没标了`, detail: `上次是 ${md(lastRun.start)} 开始。下面按以前的规律往后推，来了记得标。` };
  if (f.lateDays > 0) return { title: `比估计的晚了 ${f.lateDays} 天`, detail: `原来估计 ${md(f.next.start)} 前后来，晚几天很常见。` };
  if (f.daysUntilNext === 0) return { title: '估计今天前后来', detail: '来了就打开下面的开关。' };
  return { title: `距下次经期约 ${f.daysUntilNext} 天`, detail: `估计 ${md(f.next.start)} 前后` };
}
