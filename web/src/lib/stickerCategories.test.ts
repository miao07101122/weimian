import { describe, expect, it } from 'vitest';
import { FILTER_ALL, FILTER_NONE, countByCategory, filterStickers, mergeCategories } from './stickerCategories';

const items = [
  { id: '1', name: '哭哭', url: '/a', description: '委屈时', category: '委屈哭泣' },
  { id: '2', name: '转圈', url: '/b' },
  { id: '3', name: '朕乏了', url: '/c', description: '累了', category: '宫廷梗' },
  { id: '4', name: '大哭', url: '/d', category: ' 委屈哭泣 ' },
];

describe('stickerCategories', () => {
  it('旧表情没有分类也能出现在「全部」和「未分类」里', () => {
    expect(filterStickers(items, FILTER_ALL, '').length).toBe(4);
    expect(filterStickers(items, FILTER_NONE, '').map(i => i.id)).toEqual(['2']);
  });
  it('按分类筛、按名称/说明/分类名搜、多个词都要命中', () => {
    expect(filterStickers(items, '委屈哭泣', '').map(i => i.id)).toEqual(['1', '4']);
    expect(filterStickers(items, FILTER_ALL, '累了').map(i => i.id)).toEqual(['3']);
    expect(filterStickers(items, FILTER_ALL, '宫廷').map(i => i.id)).toEqual(['3']);
    expect(filterStickers(items, '委屈哭泣', '大 哭').map(i => i.id)).toEqual(['4']);
    expect(filterStickers(items, '宫廷梗', '哭')).toEqual([]);
  });
  it('分类列表：后端顺序在前，用到没登记的补后面，去重去空', () => {
    expect(mergeCategories(['宫廷梗', '空的', '宫廷梗'], items)).toEqual(['宫廷梗', '空的', '委屈哭泣']);
    expect(mergeCategories(undefined, [{ id: 'x', name: 'x', url: '/x' }])).toEqual([]);
  });
  it('数量统计', () => {
    expect(countByCategory(items)).toEqual({ all: 4, none: 1, byCategory: { 委屈哭泣: 2, 宫廷梗: 1 } });
  });
});
