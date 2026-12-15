/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['var(--app-font)', 'sans-serif'],
      },
      colors: {
        // 所有主题色走 CSS 变量（src/themes.css），切主题时即时生效。
        ...Object.fromEntries(['stone', 'emerald', 'amber', 'rose', 'sky', 'slate', 'accent'].map(p => [p, Object.fromEntries(
          ['50', '100', '200', '300', '400', '500', '600', '700', '800', '900', '950'].map(k => [k, `rgb(var(--c-${p}-${k}) / <alpha-value>)`]),
        )])),
        white: 'rgb(var(--c-surface) / <alpha-value>)',
        page: 'rgb(var(--c-page) / <alpha-value>)',
        ink: 'rgb(var(--c-ink) / <alpha-value>)',
        'on-ink': 'rgb(var(--c-ink-text) / <alpha-value>)',
        line: 'var(--line)',
        'line-strong': 'var(--line-strong)',
        primary: 'hsl(var(--primary-hue), var(--primary-sat), var(--primary-lightness))',
        'primary-light': 'hsl(var(--primary-hue), var(--primary-sat), 92%)',
      },
      // 卡片阴影统一成两档：card 平铺卡片，float 浮起的卡片/面板。
      boxShadow: {
        card: '0 1px 3px rgba(91,72,51,0.07)',
        float: '0 6px 18px rgba(91,72,51,0.07)',
      },
      animation: {
        'fade-in': 'fadeIn 0.35s cubic-bezier(0.4, 0, 0.2, 1)',
        'slide-up': 'slideUp 0.35s cubic-bezier(0.25, 1, 0.5, 1)',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0', transform: 'scale(0.97) translateY(4px)' },
          '100%': { opacity: '1', transform: 'scale(1) translateY(0)' },
        },
        slideUp: {
          '0%': { transform: 'translateY(100%)', opacity: '0' },
          '100%': { transform: 'translateY(0)', opacity: '1' },
        },
      },
    },
  },
  plugins: [],
};
