import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { beforeEach, describe, expect, it, vi } from 'vitest';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock('../shell/ShellContext', () => ({ useShell: () => ({ names: { companion: '阿澈', user: '我' } }) }));
const api = vi.hoisted(() => ({
  stickers: vi.fn(), uploadSticker: vi.fn(), updateSticker: vi.fn(), deleteSticker: vi.fn(),
  createStickerCategory: vi.fn(), renameStickerCategory: vi.fn(), deleteStickerCategory: vi.fn(), assignStickers: vi.fn(), autoCategorizeStickers: vi.fn(),
}));
vi.mock('../lib/weimianBackend', () => ({ WeimianBackend: api }));
import { StickerManager } from './StickerManager';

const ITEMS = [
  { id: 's1', name: '哭哭', url: '/a', category: '委屈哭泣' },
  { id: 's2', name: '朕乏了', url: '/b', description: '累了', category: '宫廷梗' },
  { id: 's3', name: '转圈', url: '/c' }, // 旧表情：没有分类
];
const CATS = ['委屈哭泣', '宫廷梗'];

const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });
const click = (el: Element | null | undefined) => act(async () => { (el as HTMLElement).click(); });
const typeInto = (el: Element, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
});
const choose = (el: Element, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(el, value);
  el.dispatchEvent(new Event('change', { bubbles: true }));
});

async function mount() {
  const host = document.createElement('div'); document.body.append(host);
  await act(async () => { createRoot(host).render(<StickerManager />); });
  await flush();
  return host;
}
const alts = (host: HTMLElement) => [...host.querySelectorAll('img')].map(i => i.getAttribute('alt'));
const chip = (host: HTMLElement, label: string) => [...host.querySelectorAll('[aria-label="分类筛选"] button')].find(b => (b.textContent || '').startsWith(`${label} `));
const btn = (host: HTMLElement, text: string) => [...host.querySelectorAll('button')].find(b => b.textContent === text);

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset());
  api.stickers.mockResolvedValue({ items: ITEMS, categories: CATS });
});

describe('StickerManager 分类', () => {
  it('旧表情没分类也正常显示；能按分类筛、按关键词搜', async () => {
    const host = await mount();
    expect(alts(host)).toEqual(['哭哭', '朕乏了', '转圈']);
    expect(chip(host, '全部')!.textContent).toBe('全部 3');
    expect(chip(host, '未分类')!.textContent).toBe('未分类 1');
    await click(chip(host, '未分类'));
    expect(alts(host)).toEqual(['转圈']);
    expect(host.textContent).toContain('当前显示 1 个');
    await click(chip(host, '宫廷梗'));
    expect(alts(host)).toEqual(['朕乏了']);
    await click(chip(host, '全部'));
    await typeInto(host.querySelector('input[aria-label="搜索表情"]')!, '累了');
    expect(alts(host)).toEqual(['朕乏了']);
  });

  it('自动分类：调接口、显示归了几张、列表刷新', async () => {
    api.autoCategorizeStickers.mockResolvedValue({ items: ITEMS.map(i => (i.id === 's3' ? { ...i, category: '日常状态' } : i)), categories: [...CATS, '日常状态'], changed: 1, unmatched: 0 });
    const host = await mount();
    await click(btn(host, '自动分类未分类的表情')); await flush();
    expect(api.autoCategorizeStickers).toHaveBeenCalledTimes(1);
    expect(host.textContent).toContain('自动归了 1 张');
    expect(chip(host, '日常状态')!.textContent).toBe('日常状态 1');
    expect(chip(host, '未分类')!.textContent).toBe('未分类 0');
  });

  it('批量选择后移到某个分类', async () => {
    api.assignStickers.mockResolvedValue({ items: ITEMS.map(i => (i.id === 's1' ? { ...i, category: '宫廷梗' } : i)), categories: CATS, changed: 1 });
    const host = await mount();
    await click(btn(host, '批量选择'));
    await click(host.querySelector('input[aria-label="选择 哭哭"]'));
    expect(host.textContent).toContain('已选 1 张');
    await choose(host.querySelector('select[aria-label="移到分类"]')!, '宫廷梗');
    await click(btn(host, '移动')); await flush();
    expect(api.assignStickers).toHaveBeenCalledWith(['s1'], '宫廷梗');
    expect(host.textContent).toContain('已移动 1 张');
    expect(chip(host, '宫廷梗')!.textContent).toBe('宫廷梗 2');
  });

  it('新建、改名、删除分类', async () => {
    api.createStickerCategory.mockResolvedValue({ items: ITEMS, categories: [...CATS, '我的最爱'] });
    const host = await mount();
    await typeInto(host.querySelector('input[aria-label="新分类名"]')!, '我的最爱');
    await click(btn(host, '添加分类')); await flush();
    expect(api.createStickerCategory).toHaveBeenCalledWith('我的最爱');
    expect(chip(host, '我的最爱')!.textContent).toBe('我的最爱 0');

    api.renameStickerCategory.mockResolvedValue({ items: ITEMS.map(i => (i.id === 's2' ? { ...i, category: '朝堂' } : i)), categories: ['委屈哭泣', '朝堂', '我的最爱'] });
    await click(chip(host, '宫廷梗'));
    vi.spyOn(window, 'prompt').mockReturnValueOnce('朝堂');
    await click(btn(host, '改分类名')); await flush();
    expect(api.renameStickerCategory).toHaveBeenCalledWith('宫廷梗', '朝堂');
    expect(chip(host, '朝堂')!.getAttribute('aria-pressed')).toBe('true');

    api.deleteStickerCategory.mockResolvedValue({ items: ITEMS.map(i => ({ id: i.id, name: i.name, url: i.url })), categories: ['委屈哭泣', '我的最爱'] });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    await click(btn(host, '删除分类'));
    expect(api.deleteStickerCategory).not.toHaveBeenCalled();
    await click(btn(host, '删除分类')); await flush();
    expect(confirm.mock.calls[0][0]).toContain('不会被删');
    expect(api.deleteStickerCategory).toHaveBeenCalledWith('朝堂');
    expect(alts(host)).toEqual(['哭哭', '朕乏了', '转圈']);
    expect(chip(host, '未分类')!.textContent).toBe('未分类 3');
  });

  it('单张编辑：分类变了才带 category，没变不带', async () => {
    api.updateSticker.mockResolvedValue({ item: {}, items: ITEMS, categories: CATS });
    const host = await mount();
    const edit = () => [...host.querySelectorAll('button')].filter(b => b.textContent === '编辑');
    await click(edit()[2]);
    await choose(host.querySelector('select[aria-label="分类"]')!, '宫廷梗');
    await click(btn(host, '保存')); await flush();
    expect(api.updateSticker).toHaveBeenLastCalledWith('s3', { name: '转圈', description: '', category: '宫廷梗' });
    await click(edit()[0]);
    await click(btn(host, '保存')); await flush();
    expect(api.updateSticker).toHaveBeenLastCalledWith('s1', { name: '哭哭', description: '' });
  });

  it('上传时可选分类；不选就交给后端自动归', async () => {
    api.uploadSticker.mockImplementation(async (_f: File, name: string) => ({ item: { id: name, name, url: '/n' }, items: [...ITEMS, { id: name, name, url: '/n' }], categories: CATS }));
    const host = await mount();
    const pickFile = async () => {
      const input = host.querySelector('input[type="file"]') as HTMLInputElement;
      const file = new File(['x'], 'new.png', { type: 'image/png' });
      Object.defineProperty(input, 'files', { value: [file], configurable: true });
      await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
    };
    await pickFile();
    await click([...host.querySelectorAll('button')].find(b => (b.textContent || '').startsWith('上传 ')));
    await flush();
    expect(api.uploadSticker.mock.calls[0].length).toBe(3);
    await choose(host.querySelector('select[aria-label="这批归到的分类"]')!, '宫廷梗');
    await pickFile();
    await click([...host.querySelectorAll('button')].find(b => (b.textContent || '').startsWith('上传 ')));
    await flush();
    expect(api.uploadSticker.mock.calls[1][3]).toBe('宫廷梗');
  });
});
