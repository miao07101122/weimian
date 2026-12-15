import { describe, expect, it, vi } from 'vitest';
vi.mock('./localStore', () => ({ getItem: vi.fn(), setItem: vi.fn() }));
import { APPS, AppID } from './apps';
import { APPS_PER_PAGE, defaultLayout, normalizeLayout, paginate, placeItem, WIDGETS, type HomeItem } from './homeLayout';

describe('homeLayout', () => {
  it('default has widgets first, plan book first app, dock of four', () => {
    const l = defaultLayout();
    expect(l.home.slice(0, 3)).toEqual(WIDGETS);
    expect(l.home[3]).toBe(AppID.PlanBook);
    expect(l.dock).toHaveLength(4);
  });

  it('normalize drops unknown/duplicate ids and appends missing apps', () => {
    const l = normalizeLayout({ home: ['bogus', AppID.QuoteAlbum, AppID.QuoteAlbum, 'w:clock'], dock: [AppID.Chat, AppID.QuoteAlbum] });
    expect(l.dock).toEqual([AppID.Chat, AppID.QuoteAlbum]);
    expect(l.home.filter(id => id === AppID.QuoteAlbum)).toHaveLength(0);
    expect(l.home).toContain('w:note');
    expect(l.home).toContain(AppID.Activity);
    expect(new Set(l.home).size).toBe(l.home.length);
    expect(normalizeLayout({ home: [], dock: [] })).toEqual(defaultLayout());
  });

  it('reorders within home', () => {
    const l = defaultLayout();
    const next = placeItem(l, 'w:clock', 'home', 2);
    expect(next.home.slice(0, 3)).toEqual(['w:note', 'w:companion', 'w:clock']);
  });

  it('home app onto a full dock swaps with the neighbour', () => {
    const l = defaultLayout();
    const from = l.home.indexOf(AppID.QuoteAlbum);
    const next = placeItem(l, AppID.QuoteAlbum, 'dock', 0);
    expect(next.dock).toHaveLength(4);
    expect(next.dock[0]).toBe(AppID.QuoteAlbum);
    expect(next.home[from]).toBe(l.dock[0]);
  });

  it('widgets cannot go into the dock; dock keeps at least one app', () => {
    const l = defaultLayout();
    expect(placeItem(l, 'w:note', 'dock', 0)).toBe(l);
    const one = { home: l.home, dock: [AppID.Chat] };
    expect(placeItem(one, AppID.Chat, 'home', 0)).toBe(one);
  });

  it('paginates by app count, widgets ride along', () => {
    const l = defaultLayout();
    const pages = paginate(l.home);
    const appCount = l.home.filter(id => !id.startsWith('w:')).length;
    // 页数按应用个数算，组件不占名额；首页先放满 APPS_PER_PAGE 个应用
    expect(pages).toHaveLength(Math.max(1, Math.ceil(appCount / APPS_PER_PAGE)));
    expect(pages[0].filter(id => !id.startsWith('w:'))).toHaveLength(Math.min(APPS_PER_PAGE, appCount));
    expect(pages.flat().filter(id => !id.startsWith('w:'))).toHaveLength(appCount);
    expect(pages[0].slice(0, 3)).toEqual(WIDGETS);
    // 再用一份刚好超过一页的列表测翻页：第 APPS_PER_PAGE+1 个应用开新页，组件不占名额
    const apps = APPS.map(app => app.id);
    const many: HomeItem[] = [...WIDGETS, ...Array.from({ length: APPS_PER_PAGE + 1 }, (_, i) => apps[i % apps.length])];
    const split = paginate(many);
    expect(split).toHaveLength(2);
    expect(split[0].slice(0, 3)).toEqual(WIDGETS);
    expect(split[0].filter(id => !id.startsWith('w:'))).toHaveLength(APPS_PER_PAGE);
    expect(split[1]).toHaveLength(1);
  });
});
