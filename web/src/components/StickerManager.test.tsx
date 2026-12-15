import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock('../shell/ShellContext', () => ({ useShell: () => ({ names: { companion: '阿澈', user: '我' } }) }));
const api = vi.hoisted(() => ({
  stickers: vi.fn(async () => ({ items: [{ id: 's1', name: '转圈', url: '/x', description: '开心时' }] })),
  uploadSticker: vi.fn(),
  updateSticker: vi.fn(async () => ({ item: {}, items: [{ id: 's1', name: '得意', url: '/x' }] })),
  deleteSticker: vi.fn(async () => ({ items: [] })),
}));
vi.mock('../lib/weimianBackend', () => ({ WeimianBackend: api }));
import { StickerManager, nameFromFile, uniqueName } from './StickerManager';

const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });
const click = (el: Element | null | undefined) => act(async () => { (el as HTMLElement).click(); });

describe('StickerManager', () => {
  it('列出、编辑、删除前确认，提示用设置里的名字', async () => {
    const host = document.createElement('div'); document.body.append(host);
    await act(async () => { createRoot(host).render(<StickerManager />); });
    await flush();
    expect(host.textContent).toContain('转圈');
    expect(host.textContent).toContain('开心时');
    expect(host.textContent).toContain('阿澈');
    expect(host.textContent).not.toContain('阿远');
    const btn = (t: string) => [...host.querySelectorAll('button')].find(b => b.textContent === t);
    await click(btn('编辑'));
    const nameInput = host.querySelector('input[aria-label="新名字"]') as HTMLInputElement;
    await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(nameInput, '得意'); nameInput.dispatchEvent(new Event('input', { bubbles: true })); });
    await click(btn('保存')); await flush();
    expect(api.updateSticker).toHaveBeenCalledWith('s1', { name: '得意', description: '开心时' });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    await click(btn('删除'));
    expect(api.deleteSticker).not.toHaveBeenCalled();
    await click(btn('删除')); await flush();
    expect(confirm.mock.calls[0][0]).toContain('阿澈');
    expect(api.deleteSticker).toHaveBeenCalledWith('s1');
    expect(host.textContent).toContain('共 0 个');
  });

  it('文件名变名字、重名加后缀', () => {
    expect(nameFromFile('[开心]转圈.final.png')).toBe('开心转圈.final');
    expect(uniqueName('转圈', new Set(['转圈', '转圈-2']))).toBe('转圈-3');
    expect(uniqueName('新的', new Set(['转圈']))).toBe('新的');
  });

  it('批量选图：本地挑出超大和格式不对，能改名、去掉，逐张上传，失败不影响其他', async () => {
    api.stickers.mockResolvedValueOnce({ items: [{ id: 's1', name: '转圈', url: '/x', description: '' }] });
    let list = [{ id: 's1', name: '转圈', url: '/x' }];
    api.uploadSticker.mockReset();
    api.uploadSticker.mockImplementation(async (_f: File, name: string) => {
      if (name === '撞名') throw new Error('已经有同名表情包了，换个名字。');
      list = [...list, { id: name, name, url: '/y' }];
      return { item: list[list.length - 1], items: list };
    });
    const host = document.createElement('div'); document.body.append(host);
    await act(async () => { createRoot(host).render(<StickerManager />); });
    await flush();
    const mk = (n: string, type = 'image/png', size = 10) => new File([new Uint8Array(size)], n, { type });
    const files = [mk('转圈.png'), mk('[哭]哭.gif', 'image/gif'), mk('大图.png', 'image/png', 2 * 1024 * 1024 + 1), mk('文档.txt', 'text/plain'), mk('多余.png'), mk('撞名.webp', 'image/webp')];
    const input = host.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input.multiple).toBe(true);
    Object.defineProperty(input, 'files', { value: files, configurable: true });
    await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
    const names = () => [...host.querySelectorAll('input[aria-label="名字"]')].map(i => (i as HTMLInputElement).value);
    expect(names()).toEqual(['转圈-2', '哭哭', '多余', '撞名']);
    expect(host.textContent).toContain('超过 2MB');
    expect(host.textContent).toContain('格式不对');
    const rows = [...host.querySelectorAll('ul[aria-label="待上传"] > li')];
    await click([...rows[4].querySelectorAll('button')].find(b => b.textContent === '去掉'));
    expect(names()).toEqual(['转圈-2', '哭哭', '撞名']);
    const nameInput = host.querySelectorAll('input[aria-label="名字"]')[1] as HTMLInputElement;
    await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(nameInput, '大哭'); nameInput.dispatchEvent(new Event('input', { bubbles: true })); });
    const up = [...host.querySelectorAll('button')].find(b => b.textContent?.startsWith('上传 3 张'));
    await click(up); await flush();
    expect(api.uploadSticker.mock.calls.map(c => c[1])).toEqual(['转圈-2', '大哭', '撞名']);
    expect(host.textContent).toContain('成功 2 张，失败 1 张');
    expect(host.textContent).toContain('已经有同名表情包了');
    expect(host.textContent).toContain('共 3 个');
  });
});
