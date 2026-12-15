/** Calendar dates use the server timezone, never the device's timezone. */
export function chatDay(seconds: number, timezone = 'Asia/Shanghai'): string {
  if (!Number.isFinite(seconds)) return '日期未知';
  let formatter: Intl.DateTimeFormat;
  try { formatter = new Intl.DateTimeFormat('en-CA', { timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit' }); }
  catch { formatter = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }); }
  const parts = formatter.formatToParts(new Date(seconds * 1000));
  const field = (name: string) => parts.find(part => part.type === name)?.value;
  return `${field('year')}-${field('month')}-${field('day')}`;
}

export function chatTime(seconds: number, timezone = 'Asia/Shanghai'): string {
  if (!Number.isFinite(seconds)) return '时间未知';
  const options: Intl.DateTimeFormatOptions = { timeZone: timezone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };
  try { return new Intl.DateTimeFormat('zh-CN', options).format(new Date(seconds * 1000)); }
  catch { return new Intl.DateTimeFormat('zh-CN', { ...options, timeZone: 'Asia/Shanghai' }).format(new Date(seconds * 1000)); }
}
