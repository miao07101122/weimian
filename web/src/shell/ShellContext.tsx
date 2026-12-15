import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { AppID } from './apps';
import { WeimianBackend } from '../lib/weimianBackend';
import { DEFAULT_PROFILE, loadBackgrounds, loadUserProfile, saveBackgrounds, saveUserProfile, type BackgroundKey, type Backgrounds, type UserProfile } from './localStore';

export interface Toast {
  id: number;
  message: string;
  type: 'success' | 'error' | 'info';
}

interface ShellContextValue {
  activeApp: AppID;
  openApp: (id: AppID) => void;
  closeApp: () => void;
  toasts: Toast[];
  addToast: (message: string, type?: Toast['type']) => void;
  userProfile: UserProfile;
  updateUserProfile: (profile: UserProfile) => void;
  /** 设置里的伴侣名字和用户称呼；界面上不要写死名字，统一用这里的。 */
  names: Names;
  refreshNames: () => void;
  backgrounds: Backgrounds;
  /** 传空字符串恢复默认背景。 */
  setBackground: (key: BackgroundKey, url: string) => void;
}

export interface Names {
  companion: string;
  user: string;
}

// 还没读到（或没登录）时的兜底称呼，不用具体人名。
export const FALLBACK_NAMES: Names = { companion: 'TA', user: '我' };

const ShellContext = createContext<ShellContextValue | null>(null);

export const ShellProvider: React.FC<{ children: React.ReactNode; initialApp?: AppID }> = ({ children, initialApp = AppID.Launcher }) => {
  const [activeApp, setActiveApp] = useState<AppID>(initialApp);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [userProfile, setUserProfile] = useState<UserProfile>(DEFAULT_PROFILE);
  const [names, setNames] = useState<Names>(FALLBACK_NAMES);
  const [backgrounds, setBackgrounds] = useState<Backgrounds>({});
  const toastSeq = useRef(0);

  const refreshNames = useCallback(() => {
    WeimianBackend.companionProfile()
      .then(profile => setNames({
        companion: profile.name?.trim() || FALLBACK_NAMES.companion,
        user: profile.user_name?.trim() || FALLBACK_NAMES.user,
      }))
      .catch(() => {});
  }, []);

  useEffect(() => {
    refreshNames();
    // 登录后回到页面、或在别的设备改了名字，切回来时重新读一次。
    const onVisible = () => { if (document.visibilityState === 'visible') refreshNames(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [refreshNames]);

  useEffect(() => {
    let cancelled = false;
    loadUserProfile()
      .then(profile => { if (!cancelled) setUserProfile(profile); })
      .catch(() => {});
    loadBackgrounds()
      .then(value => { if (!cancelled) setBackgrounds(value); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const openApp = useCallback((id: AppID) => setActiveApp(id), []);
  const closeApp = useCallback(() => setActiveApp(AppID.Launcher), []);

  const addToast = useCallback((message: string, type: Toast['type'] = 'info') => {
    const id = ++toastSeq.current;
    setToasts(prev => [...prev, { id, message, type }]);
    window.setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), 3000);
  }, []);

  const updateUserProfile = useCallback((profile: UserProfile) => {
    setUserProfile(profile);
    saveUserProfile(profile).catch(() => {});
  }, []);

  const setBackground = useCallback((key: BackgroundKey, url: string) => {
    setBackgrounds(prev => {
      const next = { ...prev };
      if (url) next[key] = url;
      else delete next[key];
      saveBackgrounds(next).catch(() => {});
      return next;
    });
  }, []);

  const value = useMemo<ShellContextValue>(
    () => ({ activeApp, openApp, closeApp, toasts, addToast, userProfile, updateUserProfile, names, refreshNames, backgrounds, setBackground }),
    [activeApp, openApp, closeApp, toasts, addToast, userProfile, updateUserProfile, names, refreshNames, backgrounds, setBackground],
  );

  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
};

export const useShell = () => {
  const ctx = useContext(ShellContext);
  if (!ctx) throw new Error('useShell must be used inside ShellProvider');
  return ctx;
};
