import React, { Component, Suspense, lazy, type ErrorInfo } from 'react';
import { AppID, appById } from './apps';
import { Launcher } from './Launcher';
import { useShell } from './ShellContext';
import { backgroundStyle } from './localStore';
import { pad2, useNow } from './useNow';

const ServerSettings = lazy(() => import('../apps/WeimianSettings'));
const PAGES: Partial<Record<AppID, React.LazyExoticComponent<React.ComponentType<any>>>> = {
  [AppID.ServerSettings]: ServerSettings,
  [AppID.AutonomySettings]: ServerSettings,
  [AppID.PlanBook]: lazy(() => import('../apps/PlanBookApp')),
  [AppID.CheckPhone]: lazy(() => import('../apps/PhoneDiagnostics')),
  [AppID.Character]: lazy(() => import('../apps/WeimianCharacterSettings')),
  [AppID.Chat]: lazy(() => import('../apps/WeimianChat')),
  [AppID.User]: lazy(() => import('../apps/TreasuryApp')),
  [AppID.Journal]: lazy(() => import('../apps/WeimianNotion')),
  [AppID.Activity]: lazy(() => import('../apps/WeimianActivity')),
  [AppID.Couple]: lazy(() => import('../apps/WeimianCouple')),
  [AppID.Ledger]: lazy(() => import('../apps/WeimianLedger')),
  [AppID.Health]: lazy(() => import('../apps/WeimianHealth')),
  [AppID.Guide]: lazy(() => import('../apps/UserGuide')),
  [AppID.MemoryPalace]: lazy(() => import('../apps/WeimianMemory')),
  [AppID.Collaboration]: lazy(() => import('../apps/CollaborationApp')),
  [AppID.Study]: lazy(() => import('../apps/StudyApp')),
  [AppID.QuoteAlbum]: lazy(() => import('../apps/QuoteAlbumApp')),
};

class AppErrorBoundary extends Component<{ resetKey: string; onClose: () => void; children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('页面出错', error, info);
  }

  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="flex h-full w-full flex-col items-center justify-center gap-4 bg-stone-900 p-6 text-center text-white">
        <h2 className="text-lg font-bold">页面出错了</h2>
        <p className="max-h-40 max-w-full select-text overflow-auto whitespace-pre-wrap break-all rounded bg-black/30 p-3 font-mono text-xs text-stone-300">
          {this.state.error.message || String(this.state.error)}
        </p>
        <div className="flex gap-3">
          <button type="button" onClick={() => window.location.reload()} className="rounded-full bg-white/15 px-5 py-2 text-sm font-semibold">刷新</button>
          <button type="button" onClick={this.props.onClose} className="rounded-full bg-white px-5 py-2 text-sm font-semibold text-stone-900">回桌面</button>
        </div>
      </div>
    );
  }
}

const LoadingFallback: React.FC = () => (
  <div className="flex h-full w-full items-center justify-center">
    <span className="h-2.5 w-2.5 animate-ping rounded-full bg-current opacity-50" />
  </div>
);

/** 顶部时间栏：Android/浏览器没有系统状态栏遮挡时显示时间。 */
const TimeBar: React.FC = () => {
  const now = useNow();
  return (
    <div className="pointer-events-none absolute left-0 top-0 z-50 flex w-full px-8 text-[11px] font-bold" style={{ paddingTop: 'max(4px, var(--safe-top))', minHeight: '1.5rem' }}>
      {pad2(now.getHours())}:{pad2(now.getMinutes())}
    </div>
  );
};

export const Shell: React.FC = () => {
  const { activeApp, closeApp, toasts, backgrounds } = useShell();
  const onDesktop = activeApp === AppID.Launcher;
  const Page = PAGES[activeApp];
  const padsSafeArea = !onDesktop && !appById(activeApp)?.selfSafeArea;

  return (
    <div className="relative h-full w-full select-none overflow-hidden text-[rgb(var(--c-text))]" style={backgroundStyle(backgrounds.home) || { background: 'var(--wallpaper)' }}>
      {!onDesktop && <div className="absolute inset-0 bg-white/50 backdrop-blur-3xl" />}
      <div
        className="absolute inset-0 z-10 flex flex-col overflow-hidden"
        style={padsSafeArea ? { paddingTop: 'var(--chrome-top)', paddingBottom: 'var(--safe-bottom)' } : undefined}
      >
        <div className="relative flex-1 overflow-hidden">
          <AppErrorBoundary resetKey={activeApp} onClose={closeApp}>
            <Suspense fallback={<LoadingFallback />}>
              <div key={activeApp} className="h-full w-full" style={{ animation: 'appEnterFade 200ms ease-out both' }}>
                {Page ? <Page {...(activeApp === AppID.AutonomySettings ? { initialTab: 'autonomy' } : {})} /> : <Launcher />}
              </div>
            </Suspense>
          </AppErrorBoundary>
        </div>
        <TimeBar />
        <div className="pointer-events-none absolute left-0 top-12 z-[60] flex w-full flex-col items-center gap-2">
          {toasts.map(toast => (
            <div key={toast.id} className="flex max-w-[85%] animate-fade-in items-start gap-3 rounded-2xl border border-black/5 bg-white/95 px-4 py-3 shadow-xl">
              <span className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${toast.type === 'success' ? 'bg-green-500' : toast.type === 'error' ? 'bg-red-500' : 'bg-primary'}`} />
              <span className="min-w-0 whitespace-normal break-words text-left text-xs font-bold leading-5 text-slate-800">{toast.message}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
