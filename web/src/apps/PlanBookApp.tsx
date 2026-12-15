import React from 'react';
import { useShell } from '../shell/ShellContext';
import { AppID } from '../shell/apps';

type Scope = 'daily' | 'monthly' | 'yearly' | 'long_term';
type Snapshot = { closing?: {day:string;status:string;error?:string}; day: string; items: { id: string; scope: Scope; period: string; title: string; details: string; status: string }[]; daily: null | { status: string; message_count: number; plan: { notes?: string } } };
const planBookNames: Record<Scope, string> = { daily: '每日', monthly: '每月', yearly: '每年', long_term: '长期' };
// Keep contents in memory while switching apps; only the selected tab persists across reloads.
let planBookCache: Snapshot | null = null;
const planBookScroll: Partial<Record<Scope, number>> = {};
function planBookInitialScope(): Scope {
  try { const saved = sessionStorage.getItem('weimian-plan-book-scope'); if (saved && saved in planBookNames) return saved as Scope; } catch {}
  return 'daily';
}
function planBookToday(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}
export default function PlanBookApp() {
  const { closeApp, openApp, names } = useShell();
  const [data, setData] = React.useState<Snapshot | null>(planBookCache);
  const [scope, setScope] = React.useState<Scope>(planBookInitialScope);
  const [viewDay, setViewDay] = React.useState<string>(planBookToday);
  const [showArchive, setShowArchive] = React.useState(false);
  const [error, setError] = React.useState('');
  const [loading, setLoading] = React.useState(false);
  const contentRef = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    let live = true;
    let busy = false;
    const controller = new AbortController();
    async function load() {
      if (busy || document.visibilityState === 'hidden') return;
      busy = true; setLoading(true);
      try {
        const response = await fetch(`/api/activities/plan-book?day=${encodeURIComponent(viewDay)}`, { credentials: 'same-origin', signal: controller.signal });
        if (!response.ok) throw new Error(response.status === 401 ? '请先登录未眠' : '暂时未能同步计划，稍后会自动重试');
        const value = await response.json() as Snapshot;
        if (live) { planBookCache = value; setData(value); setError(''); }
      } catch (e) { if (live && !controller.signal.aborted) setError(e instanceof Error ? e.message : '暂时无法同步计划'); }
      finally { busy = false; if (live) setLoading(false); }
    }
    void load();
    const timer = window.setInterval(() => void load(), 30000);
    const resume = () => { void load(); };
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('focus', resume);
    return () => { live = false; controller.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange', resume); window.removeEventListener('focus', resume); };
  }, [viewDay]);
  React.useLayoutEffect(() => { if (contentRef.current) contentRef.current.scrollTop = planBookScroll[scope] || 0; }, [scope]);
  function selectScope(next: Scope) {
    try { sessionStorage.setItem('weimian-plan-book-scope', next); } catch {}
    setScope(next);
    setShowArchive(false);
    setViewDay(planBookToday());
  }
  const selectedItems = data?.day === viewDay ? data.items.filter(item => item.scope === scope) : [];
  const pending = selectedItems.filter(item => item.status === 'pending');
  const archived = selectedItems.filter(item => item.status !== 'pending');
  const currentPeriod = scope === 'daily' ? viewDay === planBookToday() : scope === 'monthly' ? viewDay.slice(0,7) === planBookToday().slice(0,7) : scope === 'yearly' ? viewDay.slice(0,4) === planBookToday().slice(0,4) : true;
  const visible = showArchive ? archived : pending;
  const groups = new Map<string, typeof visible>();
  for (const item of visible) {
    const key = item.title.trim();
    groups.set(key, [...(groups.get(key) || []), item]);
  }
  const card: React.CSSProperties = { background: 'rgb(var(--c-surface))', borderRadius: 18, padding: 18, marginBottom: 12 };
  return <div style={{ height: '100%', display: 'flex', flexDirection: 'column', background: 'rgb(var(--c-page))', color: 'rgb(var(--c-text))', fontFamily: 'system-ui' }}>
    <header style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '16px 18px', flexShrink: 0 }}>
      <button type="button" onClick={closeApp} aria-label="退出计划本" style={{ border: 0, background: 'rgb(var(--c-surface))', borderRadius: 12, padding: '8px 12px', color: 'inherit' }}>‹ 返回</button>
      <h1 style={{ flex: 1, fontSize: 20, margin: 0 }}>{names.companion}的计划本</h1>
      <button type="button" onClick={() => openApp(AppID.Study)} style={{ border: 0, background: 'rgb(var(--c-surface))', borderRadius: 12, padding: '8px 12px', color: 'inherit' }}>背单词</button>
      <small style={{ color: 'rgb(var(--c-stone-500))' }} aria-live="polite">{loading ? '同步中' : '自动同步'}</small>
    </header>
    <nav aria-label="计划层级" style={{ display: 'flex', gap: 8, padding: '0 18px 14px', flexShrink: 0 }}>
      {(Object.entries(planBookNames) as [Scope, string][]).map(([key, label]) => <button type="button" key={key} aria-pressed={key === scope} onClick={() => selectScope(key)} style={{ flex: 1, border: 0, borderRadius: 12, padding: '10px 0', background: key === scope ? 'rgb(var(--c-accent-700))' : 'white', color: key === scope ? 'white' : 'rgb(var(--c-accent-700))' }}>{label}</button>)}
    </nav>
    <div ref={contentRef} onScroll={event => { planBookScroll[scope] = event.currentTarget.scrollTop; }} style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '0 18px 18px' }}>
      {error && <p role="alert" style={{ color: '#ac3028' }}>{error}</p>}
      {!data ? <p>正在读取{names.companion}的计划…</p> : <>
        {scope === 'daily' && <label style={{ ...card, display: 'flex', alignItems: 'center', gap: 10 }}>查看日期 <input aria-label="查看日期" type="date" max={planBookToday()} value={viewDay} onChange={event => event.target.value && setViewDay(event.target.value)} />{viewDay !== planBookToday() && <button type="button" onClick={() => setViewDay(planBookToday())} style={{ border: 0, borderRadius: 10, background: 'rgb(var(--c-accent-700))', color: 'rgb(var(--c-surface))', padding: '8px 12px', whiteSpace: 'nowrap' }}>回到今天</button>}</label>}
        {scope === 'monthly' && <label style={{ ...card, display: 'flex', alignItems: 'center', gap: 10 }}>跟进月份 <input aria-label="跟进月份" type="month" max={planBookToday().slice(0, 7)} value={viewDay.slice(0, 7)} onChange={event => event.target.value && setViewDay(`${event.target.value}-01`)} />{viewDay.slice(0, 7) !== planBookToday().slice(0, 7) && <button type="button" onClick={() => setViewDay(planBookToday())} style={{ border: 0, borderRadius: 10, background: 'rgb(var(--c-accent-700))', color: 'rgb(var(--c-surface))', padding: '8px 12px', whiteSpace: 'nowrap' }}>回到本月</button>}</label>}
        {scope === 'yearly' && <label style={{ ...card, display: 'flex', alignItems: 'center', gap: 10 }}>跟进年份 <select aria-label="跟进年份" value={viewDay.slice(0, 4)} onChange={event => setViewDay(`${event.target.value}-01-01`)} style={{ border: 0, borderRadius: 10, background: 'rgb(var(--c-stone-100))', color: 'rgb(var(--c-text))', padding: '9px 12px', fontSize: 15 }}>{Array.from({ length: Number(planBookToday().slice(0, 4)) - 1999 }, (_, index) => Number(planBookToday().slice(0, 4)) - index).map(year => <option key={year} value={year}>{year}年</option>)}</select>{viewDay.slice(0, 4) !== planBookToday().slice(0, 4) && <button type="button" onClick={() => setViewDay(planBookToday())} style={{ border: 0, borderRadius: 10, background: 'rgb(var(--c-accent-700))', color: 'rgb(var(--c-surface))', padding: '8px 12px', whiteSpace: 'nowrap' }}>回到今年</button>}</label>}
        {scope === 'daily' && data.day === viewDay && <details style={card}><summary style={{cursor:'pointer'}}>复盘与整理状态</summary><h2 style={{ margin: '0 0 8px', fontSize: 16 }}>{data.day === planBookToday() ? '今日复盘' : '当日复盘'} · {data.day}</h2><p style={{ margin: 0, lineHeight: 1.6 }}>{data.daily?.status === 'ready' ? `已读完 ${data.daily.message_count} 条昨日聊天并写好当日计划` : '该日期没有已生成的每日复盘。'}</p>{data.daily?.plan?.notes && <p style={{ whiteSpace: 'pre-wrap' }}>{data.daily.plan.notes}</p>}{data.closing && <p style={{fontSize:13,color:'rgb(var(--c-stone-500))'}}>晚间整理 · {data.closing.day} · {({done:'已整理',pending:'等待整理',running:'正在核对',failed:'尚未整理完成，将继续补跑',skipped:'已跳过'} as Record<string,string>)[data.closing.status] || data.closing.status}</p>}</details>}
        <div role="group" aria-label="计划状态" style={{display:'flex',gap:10,marginBottom:16}}>
          <button type="button" aria-pressed={!showArchive} onClick={() => setShowArchive(false)} style={{border:0,borderRadius:10,padding:'9px 12px',background:!showArchive?'rgb(var(--c-accent-700))':'rgb(var(--c-surface))',color:!showArchive?'rgb(var(--c-surface))':'rgb(var(--c-accent-700))'}}>{currentPeriod ? '待办' : '当时未完成'} · {pending.length}</button>
          <button type="button" aria-pressed={showArchive} onClick={() => setShowArchive(true)} style={{border:0,borderRadius:10,padding:'9px 12px',background:showArchive?'rgb(var(--c-accent-700))':'rgb(var(--c-surface))',color:showArchive?'rgb(var(--c-surface))':'rgb(var(--c-accent-700))'}}>已完成 / 已取消 · {archived.length}</button>
        </div>
        {[...groups.entries()].map(([title, entries]) => {
          const item = entries[0];
          return <article key={title} style={card}>
            <small style={{color:'rgb(var(--c-stone-500))'}}>{item.period} · {({pending:'待完成',done:'已完成',cancelled:'已取消'} as Record<string,string>)[item.status]}</small>
            <h2 style={{margin:'8px 0',fontSize:17,textDecoration:item.status==='done'?'line-through':undefined}}>{title}</h2>
            <details><summary style={{fontSize:13,color:'rgb(var(--c-stone-500))',cursor:'pointer'}}>依据与下一步{entries.length > 1 ? ` · ${entries.length} 条同名记录` : ''}</summary>
              {entries.map(entry => <p key={entry.id} style={{whiteSpace:'pre-wrap',lineHeight:1.7,fontSize:14}}>{entry.details || '暂无补充说明'}</p>)}
            </details>
          </article>;
        })}
        {data.day !== viewDay ? <p>正在读取所选日期…</p> : !visible.length && <p>{showArchive ? '这个日期还没有完成或取消的计划。' : '这个日期没有待办。'}</p>}

      </>}
    </div>
  </div>;
}
