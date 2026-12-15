// 日期小工具：日子一律用 YYYY-MM-DD 字符串，加减天数按 UTC 算（不受时区和夏令时影响）。

const DAY_MS = 86_400_000;
export const pad2 = (n: number) => String(n).padStart(2, '0');

/** YYYY-MM-DD → 从 1970-01-01 起第几天。 */
export const dayNum = (iso: string) => {
  const [y, m, d] = iso.split('-').map(Number);
  return Math.round(Date.UTC(y, m - 1, d) / DAY_MS);
};
export const isoOf = (n: number) => {
  const d = new Date(n * DAY_MS);
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}`;
};
export const addDays = (iso: string, days: number) => isoOf(dayNum(iso) + days);
/** a 比 b 晚几天 */
export const diffDays = (a: string, b: string) => dayNum(a) - dayNum(b);
/** 本机今天（或某个时刻）的 YYYY-MM-DD。 */
export const localToday = (now = new Date()) => `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}`;
/** 秒级时间戳是本机哪一天。 */
export const dayOf = (epochSec: number) => localToday(new Date(epochSec * 1000));
export const hm = (epochSec: number) => { const d = new Date(epochSec * 1000); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; };
/** 11月1日 */
export const md = (iso: string) => `${Number(iso.slice(5, 7))}月${Number(iso.slice(8, 10))}日`;
/** 0=周日 */
export const weekdayOf = (iso: string) => (dayNum(iso) + 4) % 7;
/** '2026-11' 往前/后挪几个月 */
export const shiftMonth = (month: string, delta: number) => {
  const [y, m] = month.split('-').map(Number);
  const total = y * 12 + (m - 1) + delta;
  return `${Math.floor(total / 12)}-${pad2((total % 12) + 1)}`;
};
export const daysInMonth = (month: string) => {
  const [y, m] = month.split('-').map(Number);
  return new Date(Date.UTC(y, m, 0)).getUTCDate();
};
/** 今天、昨天，或者 11月1日（不是今年的带年份） */
export const dayLabel = (iso: string, today: string) => {
  const gap = diffDays(today, iso);
  if (gap === 0) return '今天';
  if (gap === 1) return '昨天';
  return iso.slice(0, 4) === today.slice(0, 4) ? md(iso) : `${iso.slice(0, 4)}年${md(iso)}`;
};
