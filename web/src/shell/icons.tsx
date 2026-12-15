import React from 'react';
import {
  BookOpenText, ChatCircleDots, ChartLineUp, Coins, DeviceMobile, GearSix, Handshake, Heart, Hourglass, IdentificationBadge, Notebook,
  NotePencil, Pulse, Quotes, Sparkle, Wallet, Lifebuoy, type Icon,
} from '@phosphor-icons/react';
import { AppID, type AppConfig } from './apps';

const ICONS: Record<AppID, Icon> = {
  [AppID.Launcher]: Sparkle,
  [AppID.Character]: IdentificationBadge,
  [AppID.MemoryPalace]: Hourglass,
  [AppID.Chat]: ChatCircleDots,
  [AppID.PlanBook]: NotePencil,
  [AppID.Collaboration]: Handshake,
  [AppID.CheckPhone]: DeviceMobile,
  [AppID.User]: Coins,
  [AppID.Journal]: Notebook,
  [AppID.Activity]: ChartLineUp,
  [AppID.Couple]: Heart,
  [AppID.Ledger]: Wallet,
  [AppID.Health]: Pulse,
  [AppID.Guide]: Lifebuoy,
  [AppID.Study]: BookOpenText,
  [AppID.QuoteAlbum]: Quotes,
  [AppID.ServerSettings]: GearSix,
  [AppID.AutonomySettings]: Sparkle,
};

// 每个图标一个颜色槽（1 赭红 2 琥珀 3 草绿 4 蓝 5 玫瑰 6 紫），具体色值随主题变（themes.css 的 --icon-N）。
const ICON_SLOT: Partial<Record<AppID, number>> = {
  [AppID.Character]: 6, [AppID.MemoryPalace]: 6, [AppID.Chat]: 3, [AppID.PlanBook]: 2, [AppID.Study]: 3,
  [AppID.QuoteAlbum]: 1, [AppID.Collaboration]: 4, [AppID.CheckPhone]: 4, [AppID.User]: 2, [AppID.Journal]: 1,
  [AppID.Activity]: 4, [AppID.Couple]: 5, [AppID.Ledger]: 3, [AppID.Health]: 5, [AppID.ServerSettings]: 1, [AppID.Guide]: 2,
};

export const AppIcon: React.FC<{ app: AppConfig; onOpen: (app: AppConfig) => void; showLabel?: boolean; badge?: number }> = ({
  app,
  onOpen,
  showLabel = true,
  badge = 0,
}) => {
  const IconComponent = ICONS[app.id];
  const tint = `var(--icon-${ICON_SLOT[app.id] ?? 1})`;
  return (
    <button
      type="button"
      onClick={() => onOpen(app)}
      className="group relative flex flex-col items-center gap-1.5 transition-transform duration-200 active:scale-95"
      aria-label={app.name}
    >
      <span className="relative flex h-14 w-14 items-center justify-center rounded-[1.1rem] border shadow-float"
        style={{ color: tint, background: `color-mix(in srgb, ${tint} 13%, var(--tile))`, borderColor: `color-mix(in srgb, ${tint} 22%, transparent)` }}
      >
        <IconComponent size={26} weight="duotone" />
        {badge > 0 && (
          <span className="absolute -right-1 -top-1 flex h-5 min-w-5 items-center justify-center rounded-full border-2 border-page bg-red-500 px-1 text-[9px] font-bold text-white">
            {badge > 9 ? '9+' : badge}
          </span>
        )}
      </span>
      {showLabel && <span className="max-w-[4.5rem] truncate text-[10px] font-semibold tracking-[0.08em] opacity-90">{app.name}</span>}
    </button>
  );
};
