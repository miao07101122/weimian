import { afterEach, describe, expect, it, vi } from 'vitest';
import { WeimianBackend } from './weimianBackend';
import { stickerLinkProblem } from './stickerCategories';

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const file = () => new File([new Uint8Array(4)], 'a.png', { type: 'image/png' });

/** 假的 fetch：/api/auth/me 每次发一个新 CSRF；上传按给定的顺序依次回应。 */
let tokens = 0; // 跨用例递增：模块里缓存着上一条用例的令牌，刷新后必须拿到不一样的
function fakeServer(uploads: Array<() => Response | Promise<Response>>) {
  const seen: string[] = [];
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/auth/me') { tokens += 1; return json({ csrf_token: `t${tokens}` }); }
    seen.push(String((init?.headers as Record<string, string>)['X-CSRF-Token']));
    const next = uploads.shift();
    if (!next) throw new Error('多余的上传请求');
    return next();
  });
  vi.stubGlobal('fetch', fn);
  return { fn, seen };
}

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('uploadSticker 的报错和重试', () => {
  it('代理层回的 HTML 413：说图片太大，不是「请求失败（413）」', async () => {
    fakeServer([() => new Response('<html>413 Request Entity Too Large</html>', { status: 413 })]);
    await expect(WeimianBackend.uploadSticker(file(), '图', '')).rejects.toThrow('图片太大');
  });

  it('502/503/504：说服务器暂时没连上', async () => {
    fakeServer([() => new Response('bad gateway', { status: 502 })]);
    await expect(WeimianBackend.uploadSticker(file(), '图', '')).rejects.toThrow('服务器暂时没连上');
  });

  it('后端的中文报错原样带出来', async () => {
    fakeServer([() => json({ detail: '已经有同名表情包了，换个名字。' }, 409)]);
    await expect(WeimianBackend.uploadSticker(file(), '图', '')).rejects.toThrow('已经有同名表情包了');
  });

  it('断网：说网络连接失败', async () => {
    fakeServer([() => { throw new TypeError('Failed to fetch'); }]);
    await expect(WeimianBackend.uploadSticker(file(), '图', '')).rejects.toThrow('网络连接失败');
  });

  it('安全令牌过期（403）：自动刷新后重试一次，成功就不报错', async () => {
    const { fn, seen } = fakeServer([() => json({ detail: 'CSRF' }, 403), () => json({ item: { id: 'x', name: '图', url: '/u' }, items: [], categories: [] })]);
    const result = await WeimianBackend.uploadSticker(file(), '图', '好看', '宫廷梗');
    expect(result.item.id).toBe('x');
    const uploadCalls = fn.mock.calls.filter(c => c[0] === '/api/app/stickers/upload');
    expect(uploadCalls.length).toBe(2);
    expect(seen[0]).not.toBe(seen[1]);
    const form = (uploadCalls[1][1] as RequestInit).body as FormData;
    expect(form.get('category')).toBe('宫廷梗');
    expect(form.get('description')).toBe('好看');
  });

  it('一直 403：只重试一次，然后给出中文提示', async () => {
    fakeServer([() => json({}, 403), () => json({}, 403)]);
    await expect(WeimianBackend.uploadSticker(file(), '图', '')).rejects.toThrow('安全校验');
  });

  it('卡住不回应：60 秒后超时并提示，不会一直转圈', async () => {
    vi.useFakeTimers();
    const fn = vi.fn((url: string, init?: RequestInit) => {
      if (url === '/api/auth/me') return Promise.resolve(json({ csrf_token: 'tx' }));
      return new Promise<Response>((_resolve, reject) => init!.signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))));
    });
    vi.stubGlobal('fetch', fn);
    const pending = WeimianBackend.uploadSticker(file(), '图', '');
    const check = expect(pending).rejects.toThrow('上传超时');
    await vi.advanceTimersByTimeAsync(60_000);
    await check;
  });
});

describe('聊天页「我的表情包」按链接添加的校验', () => {
  it('每种不合格的情况都有一句话说明，合格返回空', () => {
    expect(stickerLinkProblem('', 'https://a/b.png')).toContain('名称');
    expect(stickerLinkProblem('[哭]', 'https://a/b.png')).toContain('方括号');
    expect(stickerLinkProblem('哭', '')).toContain('图片链接');
    expect(stickerLinkProblem('哭', 'ftp://a')).toContain('http');
    expect(stickerLinkProblem('哭', 'https://a/b.png', [{ name: '哭' }])).toContain('同名');
    expect(stickerLinkProblem('哭', ' https://a/b.png ', [{ name: '笑' }])).toBe('');
  });
});
