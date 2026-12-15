// 主题色：只存在这台设备（localStorage），切换即时生效。色值在 src/themes.css。
export const THEMES = [
  { id: 'warm', label: '暖褐', swatch: ['#f8f6f1', '#7c6754', '#b86a4b', '#6f8f5a'], bar: '#f8f6f1' },
  { id: 'mist', label: '雾蓝', swatch: ['#f2f5f8', '#607994', '#5b7fa6', '#6a9a8e'], bar: '#f2f5f8' },
  { id: 'teal', label: '青绿', swatch: ['#f0f6f4', '#458178', '#3f8a7e', '#c29a4e'], bar: '#f0f6f4' },
  { id: 'sakura', label: '樱粉', swatch: ['#faf2f3', '#a86c7a', '#c26f82', '#8fa07a'], bar: '#faf2f3' },
  { id: 'dark', label: '夜间', swatch: ['#1e1c1a', '#c9b8a3', '#e0a07f', '#a8c48f'], bar: '#1e1c1a' },
] as const;
export type ThemeID = (typeof THEMES)[number]['id'];
const KEY = 'weimian_theme';

export const getTheme = (): ThemeID => {
  try {
    const v = localStorage.getItem(KEY);
    return THEMES.some(t => t.id === v) ? (v as ThemeID) : 'warm';
  } catch { return 'warm'; }
};

export const applyTheme = (id: ThemeID) => {
  document.documentElement.dataset.theme = id;
  const bar = THEMES.find(t => t.id === id)?.bar;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', bar || '#f8f6f1');
};

export const setTheme = (id: ThemeID) => {
  try { localStorage.setItem(KEY, id); } catch { /* 存不了就只本次生效 */ }
  applyTheme(id);
};
