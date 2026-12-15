import { describe, expect, it } from 'vitest';
import src from './WeimianSettings.tsx?raw';
const block = (title: string) => {
  const at = src.indexOf(`>${title}</h3>`);
  expect(at, `${title} 分组标题`).toBeGreaterThan(-1);
  const start = src.lastIndexOf('<div className=', at);
  return src.slice(start, src.indexOf('\n', at));
};

describe('设置页 · 天气 / MiniMax 语音 面板样式统一', () => {
  it('不再使用自带边框底色的卡片和强调色小标题', () => {
    expect(src).not.toContain('border-line-strong bg-accent-50/60');
    expect(src).not.toContain('flex items-center gap-1.5 text-xs text-accent-800');
  });
  it.each(['天气', 'MiniMax 语音'])('%s：分组、标题、字段、按钮与其他面板一致', title => {
    const b = block(title);
    expect(b).toContain('space-y-3 border-t border-stone-100 pt-4');
    expect(b).toContain('<h3 className="text-sm font-semibold">');
    expect(b).toContain('<Field label=');
    expect(b).toContain('className={input}');
    expect(b).toContain('w-full rounded-xl bg-accent-100 py-2.5 text-xs font-semibold text-accent-700');
  });
});
