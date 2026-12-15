import React, { Suspense, lazy, useState } from 'react';
import { ArrowLeft, ArrowSquareOut } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';
import { isGuestMode } from '../guest/store';

// 游客模式（静态部署）没有服务端记忆页，换成浏览器本地的简化版。
const GuestMemory = lazy(() => import('../guest/GuestMemory'));

const ServerMemory: React.FC = () => {
  const { closeApp } = useShell();
  // 记忆页新旧切换（11-02 起只打在构建产物上，11-12 搬回源码）。新记忆系统上线后新页就是线上的，默认看新页
  const [preview, setPreviewState] = useState(() => { try { return localStorage.getItem('memPreview') !== '0'; } catch { return true; } });
  const setPreview = (value: boolean) => { setPreviewState(value); try { localStorage.setItem('memPreview', value ? '1' : '0'); } catch { /* 无痕模式 */ } };
  const src = `/memory/?preview=${preview ? '1' : '0'}#memory`;
  return (
    <div className="h-full flex flex-col bg-page text-stone-800">
      <header className="shrink-0 border-b border-stone-200 bg-white/90 px-3 pb-3 pt-9 backdrop-blur-xl flex items-center gap-3">
        <button onClick={closeApp} className="p-2 rounded-full hover:bg-stone-100"><ArrowLeft size={21} /></button>
        <div className="min-w-0 flex-1"><div className="font-semibold">记忆</div><div className="text-[10px] text-stone-500">服务器长期记忆</div></div>
        <button onClick={() => setPreview(!preview)} className={`px-3 py-1.5 rounded-full text-xs font-medium ${preview ? 'bg-stone-800 text-white' : 'bg-stone-100 text-stone-700'}`}>{preview ? '新页（点我回旧页）' : '旧页（点我看新页）'}</button>
        <a href={src} target="_blank" rel="noreferrer" className="p-2 rounded-full bg-stone-100"><ArrowSquareOut size={19} /></a>
      </header>
      <iframe key={preview ? 'n' : 'o'} src={src} title="记忆" className="min-h-0 flex-1 w-full border-0 bg-white" />
    </div>
  );
};

const WeimianMemory: React.FC = () => isGuestMode()
  ? <Suspense fallback={null}><GuestMemory /></Suspense>
  : <ServerMemory />;

export default WeimianMemory;
