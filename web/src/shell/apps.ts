// 应用 ID 的字符串值与旧前端保持一致，避免已有书签、sessionStorage 等读不懂。
export enum AppID {
  Launcher = 'launcher',
  Character = 'character',
  Chat = 'chat',
  Collaboration = 'collaboration',
  PlanBook = 'plan_book',
  User = 'user',
  Journal = 'journal',
  CheckPhone = 'check_phone',
  MemoryPalace = 'memory_palace',
  Activity = 'weimian_activity',
  ServerSettings = 'weimian_server_settings',
  AutonomySettings = 'weimian_autonomy_settings',
  Couple = 'weimian_couple',
  Ledger = 'weimian_ledger',
  Health = 'weimian_health',
  Guide = 'weimian_guide',
  Study = 'weimian_study',
  QuoteAlbum = 'weimian_quote_album',
}

export type AppTone = 'indigo' | 'violet' | 'green' | 'amber' | 'slate' | 'emerald' | 'cyan' | 'pink' | 'rose';

export interface AppConfig {
  id: AppID;
  name: string;
  tone: AppTone;
  /** 页面自己给顶栏和底部让出安全区；其余页面由外壳统一留白。 */
  selfSafeArea?: boolean;
}

export const APPS: AppConfig[] = [
  { id: AppID.Character, name: '人设', tone: 'indigo', selfSafeArea: true },
  { id: AppID.MemoryPalace, name: '记忆', tone: 'violet', selfSafeArea: true },
  { id: AppID.Chat, name: 'Message', tone: 'green', selfSafeArea: true },
  { id: AppID.PlanBook, name: '计划本', tone: 'amber' },
  { id: AppID.Study, name: '学习', tone: 'green' },
  { id: AppID.QuoteAlbum, name: '截图相册', tone: 'violet', selfSafeArea: true },
  { id: AppID.Collaboration, name: '协作群', tone: 'indigo' },
  { id: AppID.CheckPhone, name: '手机与手环', tone: 'slate', selfSafeArea: true },
  { id: AppID.User, name: '小金库', tone: 'emerald', selfSafeArea: true },
  { id: AppID.Journal, name: 'Notion', tone: 'amber', selfSafeArea: true },
  { id: AppID.Activity, name: '活动记录', tone: 'cyan' },
  { id: AppID.Couple, name: '情侣空间', tone: 'pink' },
  { id: AppID.Ledger, name: '记账本', tone: 'emerald' },
  { id: AppID.Health, name: '健康', tone: 'rose' },
  { id: AppID.Guide, name: '使用指南', tone: 'amber' },
  { id: AppID.ServerSettings, name: '服务器设置', tone: 'indigo' },
];

export const DOCK_APPS: AppID[] = [AppID.Chat, AppID.Activity, AppID.Couple, AppID.ServerSettings];

export const appById = (id: AppID) => APPS.find(app => app.id === id);
