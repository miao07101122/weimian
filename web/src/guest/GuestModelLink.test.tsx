import React from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { act } from 'react-dom/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GuestModelLink } from './GuestModelLink';
import { loadModelLink, maskKey } from './modelLink';

// 测试专用的假密钥，不对应任何真实账号
const KEY = 'test-key-abcdefghijklmnop-1111';
(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;

const type = (el: HTMLInputElement, value: string) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};
const button = (text: string) => [...container.querySelectorAll('button')].find(b => b.textContent?.includes(text)) as HTMLButtonElement;

beforeEach(() => {
  localStorage.clear();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

describe('模型接入面板', () => {
  it('未配置时标明演示回复，并提示密钥只存本机', () => {
    act(() => root.render(<GuestModelLink />));
    expect(container.textContent).toContain('演示回复');
    expect(container.textContent).toContain('只保存在这台设备的浏览器里');
  });

  it('保存后输入框清空、页面只显示打码密钥；清除后删掉本机配置', () => {
    act(() => root.render(<GuestModelLink />));
    const [base, key, model] = [...container.querySelectorAll('input')] as HTMLInputElement[];
    act(() => { type(base, 'https://llm.example.test/v1'); type(key, KEY); type(model, 'demo-model'); });
    act(() => button('保存到本机').click());

    expect(loadModelLink()?.apiKey).toBe(KEY);
    expect(container.textContent).toContain('已接入');
    expect(container.textContent).toContain(maskKey(KEY));
    expect(container.innerHTML).not.toContain(KEY);
    expect((container.querySelectorAll('input')[1] as HTMLInputElement).value).toBe('');

    vi.spyOn(window, 'confirm').mockReturnValue(true);
    act(() => button('清除模型接入').click());
    expect(loadModelLink()).toBeNull();
    expect(container.textContent).toContain('演示回复');
  });

  it('填了 http:// 外网地址时给出中文报错，不保存', () => {
    act(() => root.render(<GuestModelLink />));
    const [base, key, model] = [...container.querySelectorAll('input')] as HTMLInputElement[];
    act(() => { type(base, 'http://llm.example.test/v1'); type(key, KEY); type(model, 'demo-model'); });
    act(() => button('保存到本机').click());
    expect(loadModelLink()).toBeNull();
    const alert = container.querySelector('[role=alert]')?.textContent || '';
    expect(alert).toMatch(/https/);
    // 输入框里保留访客刚输入的内容（方便改地址后重试），但报错文字里不能出现密钥
    expect(alert).not.toContain(KEY);
    expect(localStorage.length).toBe(0);
  });
});
