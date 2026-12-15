import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowClockwise, ArrowLeft, Coins, Target } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';
import { WeimianBackend, type WeimianTreasuryStatus } from '../lib/weimianBackend';

const money = (value: number | null | undefined) => `¥${Number(value || 0).toFixed(2)}`;

const TreasuryApp: React.FC = () => {
  const { closeApp } = useShell();
  const [data, setData] = useState<WeimianTreasuryStatus | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setData(await WeimianBackend.treasuryStatus()); setError(''); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const [tab, setTab] = useState<'income' | 'expense'>('income');
  const account = data?.account;
  const shown = useMemo(() => (data?.entries || []).filter(entry => entry.kind === tab), [data, tab]);
  const shownTotal = shown.reduce((sum, entry) => sum + Number(entry.amount || 0), 0);
  return <div className="flex h-full flex-col bg-page text-[#453b35]">
    <header className="flex items-center gap-3 border-b border-black/10 px-4 py-3">
      <button onClick={closeApp} className="p-2" title="返回"><ArrowLeft size={21} /></button>
      <div className="min-w-0 flex-1"><div className="text-[10px] font-semibold tracking-[.2em] text-[#9a6c3d]">TREASURY</div><h1 className="text-lg font-semibold">小金库</h1></div>
      <button onClick={() => void load()} className="p-2" title="刷新"><ArrowClockwise size={19} className={loading ? 'animate-spin' : ''} /></button>
    </header>
    {error ? <p className="m-4 rounded-xl bg-red-100 p-3 text-xs text-red-700">{error}</p> : account ? <main data-testid="treasury-scroll" className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4 pb-8" style={{ touchAction: 'pan-y', WebkitOverflowScrolling: 'touch' }}>
      <section className="rounded-3xl bg-[#ead5b4] p-5 shadow-sm"><div className="flex items-center gap-2 text-sm text-[#765a3c]"><Coins size={20} /> 当前余额</div><div className="mt-2 text-4xl font-semibold">{money(account.balance)}</div><div className="mt-4 h-2 overflow-hidden rounded-full bg-white/60"><div className="h-full rounded-full bg-[#9a6c3d]" style={{ width: `${account.progress}%` }} /></div><div className="mt-2 flex justify-between text-xs text-[#765a3c]"><span>目标 {money(account.target)}</span><span>还差 {money(account.remaining)}</span></div></section>
      <section className="rounded-2xl bg-white/70 p-4"><div className="flex items-center gap-2 font-medium"><Target size={18} /> 今日收益</div><div className="mt-3 grid grid-cols-2 gap-3 text-sm"><div>签到 <b>{money(data.today.checkin_amount)}</b></div><div>任务 <b>{money(data.today.task_amount)}</b></div><div>小红书 <b>{money(data.today.xhs_amount)}</b></div><div>罚款 <b>-{money(data.today.penalty_amount)}</b></div></div></section>
      {data.month ? <section className="grid grid-cols-2 gap-3 rounded-2xl bg-white/70 p-4 text-sm"><div>本月收入 <b>{money(data.month.income)}</b></div><div>本月支出 <b>{money(data.month.expense)}</b></div>{data.all_time ? <><div>累计收入 <b>{money(data.all_time.income)}</b></div><div>累计支出 <b>{money(data.all_time.expense)}</b></div></> : null}</section> : null}
      <section className="rounded-2xl bg-white/70 p-4"><div className="flex items-center gap-2"><div className="flex-1 font-medium">账面明细</div><div role="tablist" className="flex rounded-full bg-black/5 p-0.5 text-xs">{(['income', 'expense'] as const).map(kind => <button key={kind} role="tab" aria-selected={tab === kind} onClick={() => setTab(kind)} className={`rounded-full px-3 py-1 ${tab === kind ? 'bg-white font-semibold shadow-sm' : 'text-[#8d8279]'}`}>{kind === 'income' ? '收入' : '支出'}</button>)}</div></div>
        <div className="mt-2 text-xs text-[#765a3c]">{tab === 'income' ? '收入' : '支出'}合计 <b data-testid="treasury-tab-total">{tab === 'income' ? '+' : '-'}{money(shownTotal)}</b> · {shown.length} 笔</div>
        {shown.length ? <ul className="mt-2 divide-y divide-black/5" aria-label={tab === 'income' ? '小金库收入' : '小金库支出'}>{shown.map(entry => <li key={entry.id} className="flex items-center gap-3 py-2 text-sm"><div className="min-w-0 flex-1"><div className="truncate">{entry.note || entry.category || (entry.kind === 'income' ? '收入' : '支出')}</div><div className="text-[11px] text-[#8d8279]">{entry.date}</div></div><b className={entry.kind === 'income' ? 'text-emerald-700' : 'text-[#453b35]'}>{entry.kind === 'income' ? '+' : '-'}{money(entry.amount)}</b></li>)}</ul> : <p className="mt-2 text-xs text-[#8d8279]">{data.entries?.length ? `还没有${tab === 'income' ? '收入' : '支出'}。` : '还没有账目。'}</p>}</section>
      <p className="text-center text-xs text-[#8d8279]">小金库已与共同记账本分离；记账和签到由小金库专用工具管理。</p>
    </main> : <div className="p-6 text-center text-sm text-[#8d8279]">小金库账户不存在。</div>}
  </div>;
};

export default TreasuryApp;
