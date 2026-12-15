// 首页布局：桌面上组件和应用的顺序、底栏放哪几个应用。只存在本机（IndexedDB），换设备要重新排。
import { APPS, AppID, DOCK_APPS } from './apps';
import { getItem, setItem } from './localStore';

export type WidgetID = 'w:clock' | 'w:note' | 'w:companion';
export type HomeItem = WidgetID | AppID;
export interface HomeLayout { home: HomeItem[]; dock: AppID[] }
export type Zone = 'home' | 'dock';

export const WIDGETS: WidgetID[] = ['w:clock', 'w:note', 'w:companion'];
export const DOCK_MAX = 4;
export const APPS_PER_PAGE = 8;
const KEY = 'home_layout_v1';

export const isWidget = (id: string): id is WidgetID => id.startsWith('w:');
const appIds = () => APPS.map(app => app.id);

export function defaultLayout(): HomeLayout {
  const grid = appIds().filter(id => !DOCK_APPS.includes(id));
  // 计划本是常用直达入口，默认排在应用最前面。
  const ordered = [AppID.PlanBook, ...grid.filter(id => id !== AppID.PlanBook)];
  return { home: [...WIDGETS, ...ordered], dock: [...DOCK_APPS] };
}

/** 读回来的布局可能是旧版本存的：去掉已经没有的应用、补上新加的，重复的只留一个。 */
export function normalizeLayout(raw: unknown): HomeLayout {
  const fallback = defaultLayout();
  if (!raw || typeof raw !== 'object') return fallback;
  const known = new Set<string>([...WIDGETS, ...appIds()]);
  const seen = new Set<string>();
  const take = (list: unknown) => {
    const out: HomeItem[] = [];
    for (const id of Array.isArray(list) ? list : []) {
      if (typeof id === 'string' && known.has(id) && !seen.has(id)) { seen.add(id); out.push(id as HomeItem); }
    }
    return out;
  };
  const dock = take((raw as HomeLayout).dock).filter((id): id is AppID => !isWidget(id)).slice(0, DOCK_MAX);
  seen.clear();
  dock.forEach(id => seen.add(id));
  const home = take((raw as HomeLayout).home);
  if (!dock.length) return fallback;
  const missingWidgets = WIDGETS.filter(id => !home.includes(id));
  const missingApps = appIds().filter(id => !home.includes(id) && !dock.includes(id));
  return { home: [...missingWidgets, ...home, ...missingApps], dock };
}

/**
 * 把 item 放到 zone 的第 index 位。底栏满了时，被挤出来的那个回到桌面上 item 原来的位置（相当于两个对调）。
 * 组件不能进底栏。返回新布局；放不了就原样返回。
 */
export function placeItem(layout: HomeLayout, item: HomeItem, zone: Zone, index: number): HomeLayout {
  if (zone === 'dock' && isWidget(item)) return layout;
  const fromZone: Zone = layout.dock.includes(item as AppID) ? 'dock' : 'home';
  const fromIndex = (fromZone === 'dock' ? layout.dock : layout.home).indexOf(item as never);
  if (fromIndex < 0) return layout;
  if (fromZone === 'dock' && zone === 'home' && layout.dock.length === 1) return layout; // 底栏至少留一个
  const home = layout.home.filter(id => id !== item);
  const dock = layout.dock.filter(id => id !== item);
  const target: HomeItem[] = zone === 'dock' ? dock : home;
  target.splice(Math.max(0, Math.min(index, target.length)), 0, item);
  if (zone === 'dock' && dock.length > DOCK_MAX) {
    const at = dock.indexOf(item as AppID);
    // 挤掉放下位置旁边的那个（优先后一个），让它回到桌面上被拖的应用原来的位置。
    const outAt = at + 1 < dock.length ? at + 1 : at - 1;
    const [out] = dock.splice(outAt, 1);
    home.splice(Math.min(fromIndex, home.length), 0, out);
  }
  return { home, dock: dock as AppID[] };
}

/** 按应用个数分页：每页最多 8 个应用，组件跟着它前后的应用走，不占应用名额。 */
export function paginate(home: HomeItem[]): HomeItem[][] {
  const pages: HomeItem[][] = [[]];
  let apps = 0;
  for (const id of home) {
    if (!isWidget(id) && apps === APPS_PER_PAGE) { pages.push([]); apps = 0; }
    pages[pages.length - 1].push(id);
    if (!isWidget(id)) apps += 1;
  }
  return pages;
}

export async function loadHomeLayout(): Promise<HomeLayout> {
  try { return normalizeLayout(await getItem(KEY)); } catch { return defaultLayout(); }
}

export async function saveHomeLayout(layout: HomeLayout): Promise<void> {
  try { await setItem(KEY, layout); } catch { /* 存不了就只在这次打开里生效 */ }
}

export async function resetHomeLayout(): Promise<HomeLayout> {
  const layout = defaultLayout();
  await saveHomeLayout(layout);
  return layout;
}
