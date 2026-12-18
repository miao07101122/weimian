import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock('../shell/ShellContext', () => ({ useShell: () => ({ names: { companion: '阿澈', user: '我' } }) }));
const api = vi.hoisted(() => ({
  stickers: vi.fn(), uploadSticker: vi.fn(), updateSticker: vi.fn(), deleteSticker: vi.fn(),
  createStickerCategory: vi.fn(), renameStickerCategory: vi.fn(), deleteStickerCategory: vi.fn(), assignStickers: vi.fn(), autoCategorizeStickers: vi.fn(),
  clientLog: vi.fn(),
}));
vi.mock('../lib/weimianBackend', () => ({ WeimianBackend: api }));
import { StickerManager, localProblem } from './StickerManager';

const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); });
const click = (el: Element | null | undefined) => act(async () => { (el as HTMLElement).click(); });
const status = (host: HTMLElement) => host.querySelector('[role="status"]') as HTMLElement | null;
const step = (host: HTMLElement) => host.querySelector('[data-testid="sticker-step"]')!.textContent || '';
const logged = (event: string) => api.clientLog.mock.calls.some(c => c[0] === event);
const mainInput = (host: HTMLElement) => host.querySelector('input[aria-label="选择图片"]') as HTMLInputElement;
const roots: Array<{ unmount: () => void }> = [];
async function mount() {
  const host = document.createElement('div'); document.body.append(host);
  const root = createRoot(host); roots.push(root);
  await act(async () => { root.render(<StickerManager />); });
  await flush();
  return host;
}
const pickFiles = async (input: HTMLInputElement, files: File[]) => {
  Object.defineProperty(input, 'files', { value: files, configurable: true });
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
};
const png = (name = 'a.png', type = 'image/png', size = 8) => new File([new Uint8Array(size).fill(1)], name, { type });
const typeInto = (el: Element, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
});

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset());
  api.stickers.mockResolvedValue({ items: [], categories: [] });
  api.clientLog.mockResolvedValue(undefined);
});
afterEach(async () => { vi.useRealTimers(); await act(async () => { roots.splice(0).forEach(r => r.unmount()); }); document.body.innerHTML = ''; });

describe('表情包选图：手机壳里每一步都有说法', () => {
  it('accept 放宽成 image/*，并且有备用入口', async () => {
    const host = await mount();
    expect(mainInput(host).accept).toBe('image/*');
    const backup = host.querySelector('input[aria-label="备用选择图片"]') as HTMLInputElement;
    expect(backup).toBeTruthy();
    expect(backup.accept).toBe('');
    expect(backup.multiple).toBe(false);
  });

  it('当前步骤随状态变化：选图 → 检查并上传 → 完成', async () => {
    const host = await mount();
    expect(step(host)).toContain('第 1 步');
    await pickFiles(mainInput(host), [png()]);
    expect(step(host)).toContain('第 2 步');
    expect(status(host)!.textContent).toContain('已收到 1 张图片');
    expect(status(host)!.textContent).toContain('下一步：点下面的「上传 1 张」');
    expect(logged('picked')).toBe(true);
  });

  it('选择器返回 0 张：红字说明并写日志', async () => {
    const host = await mount();
    await pickFiles(mainInput(host), []);
    expect(status(host)!.textContent).toContain('0 张');
    expect(status(host)!.className).toContain('rose');
    expect(logged('picked_zero')).toBe(true);
  });

  it('文件是空的（0 字节）/ HEIC：各给明确原因', async () => {
    expect(localProblem(png('空.png', 'image/png', 0))).toContain('0 字节');
    expect(localProblem(png('IMG.heic', 'image/heic', 9))).toContain('HEIC');
    expect(localProblem(png('IMG.HEIF', '', 9))).toContain('HEIC');
    const host = await mount();
    await pickFiles(mainInput(host), [png('空.png', 'image/png', 0)]);
    expect(host.textContent).toContain('0 字节');
    expect(status(host)!.textContent).toContain('都不能用');
  });

  it('安卓常见的怪类型（空 / octet-stream / image/jpg）只要后缀对就放行；没后缀的怪类型不放', () => {
    expect(localProblem(png('a.jpg', 'application/octet-stream'))).toBe('');
    expect(localProblem(png('a.jpg', 'image/jpg'))).toBe('');
    expect(localProblem(png('a.webp', ''))).toBe('');
    expect(localProblem(png('image:1234', 'application/octet-stream'))).toContain('格式不对');
    expect(localProblem(png('a.txt', 'application/octet-stream'))).toContain('格式不对');
  });

  it('点了选择文件但 3 秒内选择器没弹出：提示并写日志；弹出了就不提示', async () => {
    const host = await mount();
    vi.useFakeTimers();
    await click(mainInput(host));
    expect(status(host)!.textContent).toContain('正在打开');
    await act(async () => { vi.advanceTimersByTime(3100); });
    expect(status(host)!.textContent).toContain('没弹出来');
    expect(logged('picker_not_shown')).toBe(true);

    api.clientLog.mockClear();
    await click(mainInput(host));
    await act(async () => { window.dispatchEvent(new Event('blur')); });
    await act(async () => { vi.advanceTimersByTime(3100); });
    expect(status(host)!.textContent).not.toContain('没弹出来');
    expect(logged('picker_not_shown')).toBe(false);
  });

  it('选择器开了又关、页面没收到任何文件：1.5 秒后提示并写日志', async () => {
    const host = await mount();
    vi.useFakeTimers();
    await click(mainInput(host));
    await act(async () => { window.dispatchEvent(new Event('blur')); });
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    await act(async () => { vi.advanceTimersByTime(1600); });
    expect(status(host)!.textContent).toContain('选择器关闭了');
    expect(status(host)!.className).toContain('rose');
    expect(logged('picker_no_result')).toBe(true);
  });

  it('选择器关闭后文件正常回来：不会误报“没收到”', async () => {
    const host = await mount();
    vi.useFakeTimers();
    await click(mainInput(host));
    await act(async () => { window.dispatchEvent(new Event('blur')); });
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    await pickFiles(mainInput(host), [png()]);
    await act(async () => { vi.advanceTimersByTime(2000); });
    expect(status(host)!.textContent).toContain('已收到 1 张图片');
    expect(logged('picker_no_result')).toBe(false);
  });

  it('备用选择器、粘贴图片都能把图加进来', async () => {
    const host = await mount();
    await pickFiles(host.querySelector('input[aria-label="备用选择图片"]') as HTMLInputElement, [png('b.png')]);
    expect(host.textContent).toContain('b.png');
    const paste = new Event('paste', { bubbles: true }) as any;
    paste.clipboardData = { files: [png('p.png')] };
    await act(async () => { host.querySelector('input[aria-label="图片链接"]')!.dispatchEvent(paste); });
    expect(host.textContent).toContain('p.png');
    expect(api.clientLog.mock.calls.some(c => String(c[1]).includes('via=粘贴'))).toBe(true);
  });

  it('从链接添加：成功会进待上传；空链接、坏链接、读不到都有中文提示', async () => {
    const host = await mount();
    const addBtn = () => [...host.querySelectorAll('button')].find(b => b.textContent === '从链接添加')!;
    await click(addBtn());
    expect(status(host)!.textContent).toContain('先把图片链接粘贴');

    await typeInto(host.querySelector('input[aria-label="图片链接"]')!, 'ftp://x.com/a.png');
    await click(addBtn());
    expect(status(host)!.textContent).toContain('http 或 https');

    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, blob: async () => new Blob([new Uint8Array(8).fill(1)], { type: 'image/png' }) })
      .mockResolvedValueOnce({ ok: false, status: 404 })
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await typeInto(host.querySelector('input[aria-label="图片链接"]')!, 'https://img.example.com/cat');
      await click(addBtn()); await flush();
      expect(host.textContent).toContain('cat.png');
      expect(status(host)!.textContent).toContain('已收到 1 张图片');

      await typeInto(host.querySelector('input[aria-label="图片链接"]')!, 'https://img.example.com/gone.png');
      await click(addBtn()); await flush();
      expect(status(host)!.textContent).toContain('404');
      expect(logged('link_fail')).toBe(true);

      await typeInto(host.querySelector('input[aria-label="图片链接"]')!, 'https://img.example.com/x.png');
      await click(addBtn()); await flush();
      expect(status(host)!.textContent).toContain('不允许网页直接读取');
    } finally { vi.unstubAllGlobals(); }
  });

  it('页面 JS 异常：屏幕上有说法，并上报', async () => {
    const host = await mount();
    await act(async () => { window.dispatchEvent(new ErrorEvent('error', { message: 'boom', filename: 'x.js', lineno: 3 })); });
    expect(status(host)!.textContent).toContain('页面出了点小错：boom');
    expect(status(host)!.className).toContain('rose');
    expect(logged('js_error')).toBe(true);
  });

  it('上传结果也写日志；日志接口坏了不影响使用', async () => {
    api.clientLog.mockRejectedValue(new Error('日志坏了'));
    api.uploadSticker.mockResolvedValue({ items: [{ id: 's9', name: 'a', url: '/a' }], categories: [] });
    const host = await mount();
    await pickFiles(mainInput(host), [png()]);
    await click([...host.querySelectorAll('button')].find(b => (b.textContent || '').startsWith('上传 1 张')));
    await flush();
    expect(status(host)!.textContent).toContain('已添加 1 张');
    expect(logged('upload_start')).toBe(true);
    expect(logged('upload_done')).toBe(true);
  });
});
