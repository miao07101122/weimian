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
import { StickerManager, localProblem } from './StickerManager';

const ITEMS = [
  { id: 's1', name: '哭哭', url: '/a', category: '委屈哭泣' },
  { id: 's2', name: '转圈', url: '/c' },
];
const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });
const click = (el: Element | null | undefined) => act(async () => { (el as HTMLElement).click(); });
const typeInto = (el: Element, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
});
const btn = (host: HTMLElement, text: string) => [...host.querySelectorAll('button')].find(b => (b.textContent || '').startsWith(text)) as HTMLButtonElement | undefined;
const status = (host: HTMLElement) => host.querySelector('[role="status"]') as HTMLElement | null;
async function mount() {
  const host = document.createElement('div'); document.body.append(host);
  await act(async () => { createRoot(host).render(<StickerManager />); });
  await flush();
  return host;
}
const pickFiles = async (host: HTMLElement, files: File[]) => {
  const input = host.querySelector('input[type="file"]') as HTMLInputElement;
  Object.defineProperty(input, 'files', { value: files, configurable: true });
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
};

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset());
  api.stickers.mockResolvedValue({ items: ITEMS, categories: ['委屈哭泣'] });
});

describe('表情包管理：点了要有反应', () => {
  it('什么图都没选就点上传：按钮可点，并且说清楚先选图片', async () => {
    const host = await mount();
    const up = btn(host, '上传添加')!;
    expect(up.disabled).toBe(false);
    await click(up);
    expect(api.uploadSticker).not.toHaveBeenCalled();
    expect(status(host)!.textContent).toContain('还没选图片');
    expect(status(host)!.className).toContain('rose');
  });

  it('选的图全都格式不对：点上传会说明原因，不是没反应', async () => {
    const host = await mount();
    await pickFiles(host, [new File(['x'], '文档.txt', { type: 'text/plain' })]);
    expect(host.textContent).toContain('格式不对');
    await click(btn(host, '上传添加'));
    expect(status(host)!.textContent).toContain('没有能上传的图片');
  });

  it('浏览器没给出文件类型（type 为空）时按扩展名放行，后端再按内容校验', async () => {
    expect(localProblem(new File(['x'], 'a.webp', { type: '' }))).toBe('');
    expect(localProblem(new File(['x'], 'a.JPG', { type: '' }))).toBe('');
    expect(localProblem(new File(['x'], 'a.bmp', { type: '' }))).toContain('格式不对');
    expect(localProblem(new File([new Uint8Array(2 * 1024 * 1024 + 1)], 'b.png', { type: 'image/png' }))).toContain('超过 2MB（这张 2.0MB）');
    api.uploadSticker.mockImplementation(async (_f: File, name: string) => ({ item: { id: name, name, url: '/n' }, items: [...ITEMS, { id: name, name, url: '/n' }], categories: [] }));
    const host = await mount();
    await pickFiles(host, [new File(['x'], '新图.webp', { type: '' })]);
    await click(btn(host, '上传 1 张')); await flush();
    expect(api.uploadSticker).toHaveBeenCalledTimes(1);
    expect(status(host)!.textContent).toContain('已添加 1 张');
    expect(status(host)!.className).not.toContain('rose');
  });

  it('上传失败：出错提示红色、显示具体原因，按钮恢复可再点', async () => {
    api.uploadSticker.mockRejectedValue(new Error('图片太大，服务器没收（最大 2MB）。'));
    const host = await mount();
    await pickFiles(host, [new File(['x'], '大.png', { type: 'image/png' })]);
    await click(btn(host, '上传 1 张')); await flush();
    expect(status(host)!.textContent).toContain('失败 1 张');
    expect(host.textContent).toContain('图片太大，服务器没收');
    expect(status(host)!.className).toContain('rose');
    expect(btn(host, '上传 1 张')!.disabled).toBe(false);
  });

  it('上传过程中出了没料到的错：也有提示，按钮不会一直卡在「上传中…」', async () => {
    api.uploadSticker.mockImplementation(() => { throw new Error('炸了'); });
    const host = await mount();
    await pickFiles(host, [new File(['x'], 'a.png', { type: 'image/png' })]);
    await click(btn(host, '上传 1 张')); await flush();
    expect(host.textContent).not.toContain('上传中…');
    expect(host.textContent).toMatch(/失败 1 张|炸了/);
    expect(btn(host, '上传 1 张')!.disabled).toBe(false);
  });

  it('编辑保存：名字空着、撞名都有提示（撞名提示在编辑行里也能看到）', async () => {
    api.updateSticker.mockRejectedValue(new Error('已经有同名表情包了，换个名字。'));
    const host = await mount();
    await click(btn(host, '编辑'));
    const nameInput = host.querySelector('input[aria-label="新名字"]') as HTMLInputElement;
    await typeInto(nameInput, '');
    await click(btn(host, '保存'));
    expect(api.updateSticker).not.toHaveBeenCalled();
    expect(status(host)!.textContent).toBe('名字不能为空。');
    await typeInto(nameInput, '转圈');
    await click(btn(host, '保存')); await flush();
    expect(api.updateSticker).toHaveBeenCalledTimes(1);
    expect(status(host)!.textContent).toContain('已经有同名表情包了');
    expect(status(host)!.className).toContain('rose');
    const inline = [...host.querySelectorAll('p')].filter(p => p.textContent === '已经有同名表情包了，换个名字。' && !p.getAttribute('role'));
    expect(inline.length).toBe(1);
  });

  it('分类：名字空着点添加、没勾表情就点移动、没选分类点移动，都会说清楚', async () => {
    const host = await mount();
    await click(btn(host, '添加分类'));
    expect(api.createStickerCategory).not.toHaveBeenCalled();
    expect(status(host)!.textContent).toContain('先写分类名');
    await click(btn(host, '批量选择'));
    await click(btn(host, '移动'));
    expect(status(host)!.textContent).toContain('先勾选要移动的表情');
    await click(host.querySelector('input[aria-label="选择 哭哭"]'));
    await click(btn(host, '移动'));
    expect(status(host)!.textContent).toContain('先选好要移到哪个分类');
    expect(api.assignStickers).not.toHaveBeenCalled();
  });
});
