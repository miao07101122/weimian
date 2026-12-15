import React from 'react';

// 自己画的「回复 / 想一想」图标：一个对话气泡，右上角一颗小星点。颜色跟随 currentColor。
export const ReplyIcon: React.FC<{ size?: number; className?: string; filled?: boolean }> = ({ size = 20, className, filled = false }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
    <path
      d="M4 11.2c0-3.6 3.3-6.2 7.3-6.2 1.2 0 2.3.2 3.3.6M19 10.6c.4.8.6 1.6.6 2.5 0 3.6-3.3 6.3-7.4 6.3-1 0-1.9-.2-2.8-.5L5.2 20l1-3.2C4.8 15.5 4 13.7 4 11.2"
      stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"
      fill={filled ? 'currentColor' : 'none'} fillOpacity={filled ? 0.18 : 0}
    />
    <path d="M18.6 2.6l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" fill="currentColor" />
    <circle cx="9" cy="12.3" r="1" fill="currentColor" />
    <circle cx="12.6" cy="12.3" r="1" fill="currentColor" />
  </svg>
);
