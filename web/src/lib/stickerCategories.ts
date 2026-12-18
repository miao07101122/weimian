import type { WeimianSticker } from './weimianBackend';

/** 筛选条里的两个固定项：全部、未分类。分类名不能和它们撞（后端也不让建）。 */
export const FILTER_ALL = '__all__';
export const FILTER_NONE = '__none__';

export const categoryOf = (sticker: Pick<WeimianSticker, 'category'>) => (sticker.category || '').trim();

/** 有序分类列表：后端给的顺序在前，表情上用到但没登记的补在后面；旧表情没分类就不会产生分类。 */
export const mergeCategories = (stored: string[] | undefined, items: WeimianSticker[]): string[] => {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const raw of [...(stored || []), ...items.map(categoryOf)]) {
    const name = (raw || '').trim();
    if (name && !seen.has(name)) { seen.add(name); result.push(name); }
  }
  return result;
};

/** 按分类 + 关键词（名称/说明/分类名）筛。关键词空格分开，每个词都要命中。 */
export const filterStickers = (items: WeimianSticker[], filter: string, query: string): WeimianSticker[] => {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return items.filter(item => {
    const cat = categoryOf(item);
    if (filter === FILTER_NONE ? cat !== '' : filter !== FILTER_ALL && cat !== filter) return false;
    if (!words.length) return true;
    const hay = `${item.name} ${item.description || ''} ${cat}`.toLowerCase();
    return words.every(word => hay.includes(word));
  });
};

export const countByCategory = (items: WeimianSticker[]) => {
  const byCategory: Record<string, number> = {};
  let none = 0;
  for (const item of items) { const cat = categoryOf(item); if (cat) byCategory[cat] = (byCategory[cat] || 0) + 1; else none += 1; }
  return { all: items.length, none, byCategory };
};

/** 聊天页「我的表情包」里按链接添加：名称/链接不合格时返回要给用户看的那句话，合格返回空串。 */
export const stickerLinkProblem = (name: string, url: string, existing: Pick<WeimianSticker, 'name'>[] = []): string => {
  const n = name.trim(); const u = url.trim();
  if (!n) return '先写表情名称。';
  if (/[[\]]/.test(n)) return '名称里不能有方括号。';
  if (n.length > 40) return '名称最长 40 个字。';
  if (!u) return '先填图片链接（https://…）。要传本地图片请到「设置 → 表情包」。';
  if (!/^https?:\/\//i.test(u)) return '图片链接要以 http:// 或 https:// 开头。要传本地图片请到「设置 → 表情包」。';
  if (existing.some(item => item.name.trim() === n)) return '已经有同名表情包了，换个名字。';
  return '';
};
