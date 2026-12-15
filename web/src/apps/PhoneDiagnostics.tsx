import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowsClockwise, CheckCircle, DeviceMobile, WarningCircle } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';

const PHONE_HEALTH = '/api/phone/health';

const PhoneDiagnostics: React.FC = () => {
  const { closeApp } = useShell();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState('');
  const [openError, setOpenError] = useState('');
  const openReportPage = () => {
    setOpenError('');
    if (!navigator.userAgent.includes('WeimianAndroid/')) {
      setOpenError('请在未眠 Android App 内打开此页，才能进入手机与手环上报页。');
      return;
    }
    window.location.href = 'weimian://phone-report';
  };
  const check = async () => {
    setBusy(true); setError('');
    try { const r = await fetch(PHONE_HEALTH, { cache: 'no-store' }); if (!r.ok) throw new Error(`HTTP ${r.status}`); setResult(await r.json()); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  useEffect(() => { void check(); }, []);
  return <div className="h-full overflow-y-auto bg-slate-50 text-slate-800">
    <header className="sticky top-0 z-10 flex items-center gap-3 border-b bg-white/90 px-3 pb-3 pt-9 backdrop-blur-xl"><button onClick={closeApp} className="rounded-full bg-slate-100 p-2"><ArrowLeft size={21}/></button><div><b>手机与手环</b><div className="text-[10px] text-slate-400">上报与提醒同步诊断</div></div></header>
    <main className="space-y-4 p-4"><section className="rounded-2xl bg-white p-4 shadow-sm"><div className="flex items-center gap-3">{error ? <WarningCircle size={28} className="text-rose-500"/> : <CheckCircle size={28} className="text-emerald-500"/>}<div><b>{error ? '连接异常' : result?.fresh ? '手机数据在线' : '等待手机上报'}</b><p className="mt-1 text-xs text-slate-500">{error || (result ? `最近上报：${result.last_report || '暂无'} · 权限状态：${result.health_ready ? '已就绪' : '未就绪'}` : '正在检查…')}</p></div></div><button onClick={openReportPage} className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 py-3 text-sm text-white"><DeviceMobile size={18}/>打开手机上报页</button>{openError && <p className="mt-2 text-xs text-rose-600">{openError}</p>}<button onClick={()=>void check()} disabled={busy} className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white py-3 text-sm text-slate-700 disabled:opacity-50"><ArrowsClockwise size={17} className={busy ? 'animate-spin' : ''}/>{busy ? '刷新中…' : '刷新服务器状态'}</button></section><section className="rounded-2xl bg-amber-50 p-4 text-xs leading-6 text-amber-900">先打开手机上报页完成读取和上报，再返回这里刷新服务器状态。</section></main>
  </div>;
};
export default PhoneDiagnostics;
