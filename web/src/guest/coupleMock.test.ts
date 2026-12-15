import { beforeEach, describe, expect, it } from 'vitest';
import { handleGuestRequest } from './index';
import { __setGuestBackendForTests, memoryBackend, resetGuestData, type GuestBackend } from './store';
import { dayOf, nowSec } from './seed';

let backend: GuestBackend;
const call = async (path: string, method = 'GET', body?: unknown) => {
  const res = await handleGuestRequest(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res) throw new Error('没有被游客模式接管');
  return res;
};
const data = async (path: string, method = 'GET', body?: unknown) => (await call(path, method, body)).json();
const reload = () => __setGuestBackendForTests(backend);
const today = () => dayOf(nowSec());
const addDays = (day: string, n: number) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n); return dayOf(Math.floor(d.getTime() / 1000)); };

beforeEach(() => { backend = memoryBackend(); __setGuestBackendForTests(backend); });

describe('游客模式 · 情侣空间', () => {
  it('第一次打开有虚构示例：日常、信、心愿、心情、评论', async () => {
    const { items } = await data('/api/relationships/couple');
    for (const kind of ['moment', 'letter', 'wish', 'mood', 'comment', 'anniversary']) expect(items.some((i: any) => i.kind === kind)).toBe(true);
    const moods = (await data(`/api/relationships/couple?kind=mood&month=${today().slice(0, 7)}`)).items;
    expect(moods.length).toBeGreaterThan(0);
    expect(moods.every((i: any) => i.kind === 'mood' && i.event_date.startsWith(today().slice(0, 7)))).toBe(true);
  });

  it('发日常、改心愿完成、删除连评论一起删；刷新保留，重置复原', async () => {
    const created = await data('/api/relationships/couple', 'POST', { kind: 'moment', content: '游客写的', metadata: {} });
    await data('/api/relationships/couple', 'POST', { kind: 'comment', content: '评论', parent_id: created.id, metadata: {} });
    const wish = (await data('/api/relationships/couple?kind=wish')).items[0];
    await data(`/api/relationships/couple/${wish.id}`, 'PATCH', { metadata: { ...wish.metadata, done: !wish.metadata.done } });
    reload();
    const after = (await data('/api/relationships/couple')).items;
    expect(after.some((i: any) => i.content === '游客写的')).toBe(true);
    expect(after.find((i: any) => i.id === wish.id).metadata.done).toBe(!wish.metadata.done);
    await data(`/api/relationships/couple/${created.id}`, 'DELETE');
    expect((await data('/api/relationships/couple')).items.some((i: any) => i.parent_id === created.id)).toBe(false);
    expect((await call('/api/relationships/couple', 'POST', { kind: 'moment', content: '' })).status).toBe(400);
    await resetGuestData(); reload();
    expect((await data('/api/relationships/couple')).items.some((i: any) => i.content === '游客写的')).toBe(false);
  });

  it('同一天的心情只留一条（再选就是改）', async () => {
    await data('/api/relationships/couple', 'POST', { kind: 'mood', event_date: today(), metadata: { mood: '甜蜜' } });
    await data('/api/relationships/couple', 'POST', { kind: 'mood', event_date: today(), metadata: { mood: '想念' } });
    const mine = (await data('/api/relationships/couple?kind=mood')).items.filter((i: any) => i.event_date === today() && i.actor === 'user');
    expect(mine).toHaveLength(1);
    expect(mine[0].metadata.mood).toBe('想念');
  });
});

describe('游客模式 · 倒数日 / 便利贴 / TA的动态', () => {
  it('倒数日按剩余天数排序，相恋开始日排最前，增改删都生效', async () => {
    const list = await data('/api/relationships/countdowns');
    expect(list.today).toBe(today());
    expect(list.items[0].relationship_start).toBe(true);
    expect(list.items[0].days_since).toBe(200);
    const added = await data('/api/relationships/countdowns', 'POST', { title: '示例旅行', date: addDays(today(), 3), repeat: 'none', note: '' });
    expect(added.days_until).toBe(3);
    const monthly = (await data('/api/relationships/countdowns')).items.find((i: any) => i.repeat === 'monthly');
    expect(monthly.next_date >= today()).toBe(true);
    await data(`/api/relationships/countdowns/${added.id}`, 'PATCH', { title: '改过的旅行' });
    expect((await data('/api/relationships/countdowns')).items.some((i: any) => i.title === '改过的旅行')).toBe(true);
    await data(`/api/relationships/countdowns/${added.id}`, 'DELETE');
    expect((await data('/api/relationships/countdowns')).items.some((i: any) => i.id === added.id)).toBe(false);
    expect((await call('/api/relationships/countdowns', 'POST', { title: '', date: today() })).status).toBe(400);
  });

  it('便利贴能写、带历史；TA的动态有内容', async () => {
    await data('/api/app/note-card', 'POST', { text: '游客留的便利贴' });
    expect((await data('/api/app/note-card')).note.text).toBe('游客留的便利贴');
    const { history } = await data('/api/app/note-card?history=60');
    expect(history[0].text).toBe('游客留的便利贴');
    expect(history.length).toBeGreaterThan(1);
    const feed = await data('/api/app/companion-feed?days=7');
    expect(feed.items.length).toBeGreaterThan(0);
    expect(feed.items.every((i: any) => ['activity', 'look', 'wrote'].includes(i.kind))).toBe(true);
  });
});

describe('游客模式 · 健康', () => {
  it('手环给出 35 天虚构数据，最后一天是今天', async () => {
    const band = await data('/api/health/band?days=35');
    expect(band.available).toBe(true);
    expect(band.days).toHaveLength(35);
    expect(band.days[band.days.length - 1].day).toBe(today());
    expect(band.latest.steps).toBeGreaterThan(0);
    expect(band.latest.sleep.minutes).toBeGreaterThan(0);
  });

  it('经期能标、能清，未来的日子不能标', async () => {
    const before = (await data('/api/health/period')).days.length;
    const start = addDays(today(), -2);
    await data('/api/health/period/days', 'POST', { mark: [{ start, end: today() }], unmark: [] });
    reload();
    const marked = (await data('/api/health/period')).days;
    expect(marked).toContain(start);
    expect(marked).toContain(today());
    await data('/api/health/period/days', 'POST', { mark: [], unmark: [{ start, end: today() }] });
    expect((await data('/api/health/period')).days).not.toContain(today());
    expect((await data('/api/health/period')).days.length).toBeLessThanOrEqual(before);
    expect((await call('/api/health/period/days', 'POST', { mark: [{ start: addDays(today(), 2) }] })).status).toBe(400);
  });
});

describe('游客模式 · 手环睡眠分段', () => {
  it('睡眠分段用页面认识的键名', async () => {
    const band = await data('/api/health/band?days=3');
    const keys = Object.keys(band.latest.sleep.stages);
    for (const k of ['深睡', '浅睡', 'REM', '清醒']) expect(keys).toContain(k);
  });
});
