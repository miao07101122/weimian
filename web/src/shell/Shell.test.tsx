import React from 'react';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { APPS, DOCK_APPS } from './apps';
import { Shell } from './Shell';
import { ShellProvider, useShell } from './ShellContext';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('./localStore', () => ({
  DEFAULT_PROFILE: { name: '', avatar: '' },
  loadUserProfile: vi.fn(async () => ({ name: '小满', avatar: '' })),
  saveUserProfile: vi.fn(async () => {}),
  loadBackgrounds: vi.fn(async () => ({})),
  saveBackgrounds: vi.fn(async () => {}),
  backgroundStyle: (url?: string) => (url ? { backgroundImage: `url("${url}")` } : undefined),
}));

vi.mock('../lib/weimianBackend', () => ({
  WeimianBackend: {
    companionProfile: vi.fn(async () => ({ name: '阿眠', persona: '', avatar_url: null, user_name: '小鱼' })),
    noteCard: vi.fn(async () => ({ note: null })),
    listConversations: vi.fn(async () => ({ items: [{ id: 'c1', title: '', preview: '晚安', created_at: 0, updated_at: 0 }] })),
  },
}));

vi.mock('../apps/PlanBookApp', () => ({
  default: () => {
    const { closeApp, names } = useShell();
    return <button type="button" onClick={closeApp}>计划本页面 {names.companion}/{names.user}</button>;
  },
}));

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const flush = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
const button = (label: string) => container.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);

describe('Shell', () => {
  it('desktop lists every page once, dock pages without labels', async () => {
    act(() => root.render(<ShellProvider><Shell /></ShellProvider>));
    await flush();
    for (const app of APPS) expect(button(app.name), app.name).not.toBeNull();
    const labels = [...container.querySelectorAll('button[aria-label] span.truncate')].map(el => el.textContent);
    for (const id of DOCK_APPS) expect(labels).not.toContain(APPS.find(app => app.id === id)!.name);
    expect(container.textContent).toContain('阿眠');
    expect(container.textContent).toContain('晚安');
  });

  it('opens a page and closeApp returns to the desktop', async () => {
    act(() => root.render(<ShellProvider><Shell /></ShellProvider>));
    await flush();
    act(() => button('计划本')!.click());
    await flush();
    const page = [...container.querySelectorAll('button')].find(el => el.textContent?.startsWith('计划本页面'));
    // 页面拿到的是设置里的名字，不是写死的。
    expect(page?.textContent).toBe('计划本页面 阿眠/小鱼');
    expect(page).toBeDefined();
    act(() => page!.click());
    await flush();
    expect(button('计划本')).not.toBeNull();
  });
});
