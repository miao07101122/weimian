import React,{useEffect,useState}from'react';
import{ArrowLeft,ArrowsClockwise,PaperPlaneTilt}from'@phosphor-icons/react';
import{WeimianBackend,type WeimianCompanionFeed,type WeimianFeedItem,type WeimianNoteCard}from'../lib/weimianBackend';

// 情侣空间里的三页：TA的动态（现在在干嘛 + 最近做过的事）、留言签（首页那句话 + 以前的）、近况（TA看到的你）。
// 留言签/近况的数据在手机服务里，连不上时显示提示，不报错。

type Names={companion:string;user:string};
const pad=(n:number)=>String(n).padStart(2,'0');
export const stampText=(at:number,now=new Date())=>{const d=new Date(at*1000);const year=d.getFullYear()!==now.getFullYear()?`${d.getFullYear()}年`:'';return `${year}${d.getMonth()+1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`};

const Page:React.FC<{title:string;onBack:()=>void;onRefresh?:()=>void;busy?:boolean;children:React.ReactNode}>=({title,onBack,onRefresh,busy,children})=><div className="min-h-full bg-page pb-16">
 <header className="sticky top-0 z-20 flex h-16 items-center bg-page/90 px-4 pt-4 backdrop-blur"><button onClick={onBack} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm" aria-label="返回"><ArrowLeft size={20}/></button><h1 className="flex-1 text-center text-base font-semibold">{title}</h1>{onRefresh?<button onClick={onRefresh} disabled={busy} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm disabled:opacity-50" aria-label="刷新"><ArrowsClockwise size={18} className={busy?'animate-spin':''}/></button>:<div className="w-9"/>}</header>
 {children}
</div>;
const Offline=()=><p className="mx-4 mt-4 rounded-2xl bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-800">手机服务暂时连不上，等会儿再刷新看看。</p>;

export const NoteCardsPage:React.FC<{names:Names;onBack:()=>void}>=({names,onBack})=>{
 const[note,setNote]=useState<WeimianNoteCard|null>(null);const[history,setHistory]=useState<WeimianNoteCard[]>([]);const[loaded,setLoaded]=useState(false);const[offline,setOffline]=useState(false);const[text,setText]=useState('');const[busy,setBusy]=useState(false);const[error,setError]=useState('');
 const load=async()=>{try{const data=await WeimianBackend.noteHistory(60);setNote(data.note);setHistory(data.history||[]);setOffline(false)}catch{setOffline(true)}finally{setLoaded(true)}};
 useEffect(()=>{void load()},[]);
 const who=(item:WeimianNoteCard)=>item.author==='user'?(names.user||'我'):names.companion;
 const send=async()=>{const value=text.trim();if(!value||busy)return;setBusy(true);setError('');try{await WeimianBackend.writeNoteCard(value);setText('');await load()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}};
 return <Page title="留言签" onBack={onBack}>
  <section className="mx-4 mt-2 rounded-[28px] bg-gradient-to-b from-rose-100 via-rose-50 to-white px-6 pb-7 pt-8 text-center">
   <p className="text-[11px] tracking-[0.2em] text-rose-400">现在首页上的</p>
   {note?<><blockquote className="mt-4 whitespace-pre-wrap break-words font-serif text-lg leading-9 text-stone-700">{note.text}</blockquote><p className="mt-4 text-[11px] tracking-wider text-stone-400">— {who(note)} · {stampText(note.at)}</p></>:<p className="py-6 text-sm text-stone-400">{loaded?`还空着。等${names.companion}写一句，或者你先写。`:'读取中…'}</p>}
  </section>
  {offline&&<Offline/>}
  <div className="mx-4 mt-4 rounded-2xl bg-white p-3 shadow-card">
   <textarea value={text} onChange={e=>setText(e.target.value)} maxLength={120} rows={2} placeholder={`也给${names.companion}写一句，会换到首页上`} aria-label="写一句留言签" className="w-full resize-none bg-transparent px-1 text-sm leading-6 outline-none"/>
   <div className="flex items-center"><small className="text-[11px] text-stone-300">{text.length}/120</small>{error&&<small className="ml-2 truncate text-[11px] text-rose-500">{error}</small>}<button onClick={()=>void send()} disabled={busy||!text.trim()} className="ml-auto flex items-center gap-1 rounded-full bg-rose-400 px-4 py-1.5 text-xs text-white disabled:opacity-40"><PaperPlaneTilt size={14}/>{busy?'保存中…':'换上'}</button></div>
  </div>
  <main className="px-4">
   {history.length>0&&<><h2 className="mb-2 mt-6 px-1 text-xs text-stone-400">以前的</h2><ol className="space-y-2">{history.map((item,i)=><li key={`${item.at}-${i}`} className="rounded-2xl bg-white px-4 py-3.5 shadow-card"><p className="whitespace-pre-wrap break-words font-serif text-[15px] leading-7 text-stone-700">{item.text}</p><small className="mt-1 block text-[11px] text-stone-400">{who(item)} · {stampText(item.at)}</small></li>)}</ol></>}
   {loaded&&!offline&&note&&history.length===0&&<p className="py-10 text-center text-xs text-stone-300">以前的留言签会留在这里</p>}
  </main>
 </Page>;
};

export const dayKey=(at:number)=>{const d=new Date(at*1000);return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
export const dayLabel=(key:string,now=new Date())=>{const today=dayKey(now.getTime()/1000);const yesterday=dayKey(now.getTime()/1000-86400);if(key===today)return'今天';if(key===yesterday)return'昨天';const[y,m,d]=key.split('-').map(Number);return `${y!==now.getFullYear()?`${y}年`:''}${m}月${d}日`};
const hm=(at:number)=>{const d=new Date(at*1000);return `${pad(d.getHours())}:${pad(d.getMinutes())}`};
/** 下次醒来的说法：今天只写时间，明天写"明天"，再远写日期 */
export const wakeText=(at:number,now=new Date())=>{const key=dayKey(at);if(key===dayKey(now.getTime()/1000))return hm(at);if(key===dayKey(now.getTime()/1000+86400))return `明天 ${hm(at)}`;return `${dayLabel(key,now)} ${hm(at)}`};
/** 状态卡片上的一句话 */
export const statusLine=(s:WeimianCompanionFeed['status'],now=new Date())=>s.state==='running'?'正在自由活动':s.state==='off'?'自由活动关着':s.state==='paused'&&s.paused_until?`今天歇着，${wakeText(s.paused_until,now)} 再醒`:s.next_wake_at?`预计 ${wakeText(s.next_wake_at,now)} 醒来`:'在休息';

const FEED_DOT:Record<WeimianFeedItem['kind'],string>={activity:'bg-accent-300',look:'bg-sky-300',wrote:'bg-rose-300'};
const FEED_TAG:Record<WeimianFeedItem['kind'],string>={activity:'自由活动',look:'看了看你',wrote:'写给你'};

export const CompanionFeedPage:React.FC<{names:Names;avatar:React.ReactNode;onBack:()=>void}>=({names,avatar,onBack})=>{
 const[feed,setFeed]=useState<WeimianCompanionFeed|null>(null);const[offline,setOffline]=useState(false);const[busy,setBusy]=useState(false);const[filter,setFilter]=useState<'all'|WeimianFeedItem['kind']>('all');
 const load=async()=>{setBusy(true);try{setFeed(await WeimianBackend.companionFeed(7));setOffline(false)}catch{setOffline(true)}finally{setBusy(false)}};
 useEffect(()=>{void load()},[]);
 const s=feed?.status;const items=(feed?.items||[]).filter(x=>filter==='all'||x.kind===filter);
 const groups:{key:string;items:WeimianFeedItem[]}[]=[];
 for(const item of items){const key=dayKey(item.at);const last=groups.at(-1);if(last?.key===key)last.items.push(item);else groups.push({key,items:[item]})}
 const Stat=({label,value}:{label:string;value:number})=><span className="flex-1"><b className="block font-serif text-[28px] font-normal leading-none text-rose-500">{value}</b><small className="mt-1 block text-[11px] text-stone-400">{label}</small></span>;
 const Chip=({value,label}:{value:typeof filter;label:string})=><button onClick={()=>setFilter(value)} className={`rounded-full px-3 py-1 text-xs ${filter===value?'bg-stone-800 text-white':'bg-white text-stone-500 shadow-sm'}`}>{label}</button>;
 return <Page title="TA的动态" onBack={onBack} onRefresh={()=>void load()} busy={busy}>
  <section className="mx-4 mt-2 rounded-[28px] bg-gradient-to-b from-rose-100 via-rose-50 to-white px-5 pb-5 pt-6">
   <div className="flex items-center gap-3">{avatar}<div className="min-w-0 flex-1"><b className="block text-base">{names.companion}</b><p className="flex items-center gap-1.5 text-xs text-stone-500">{s?.state==='running'&&<i className="h-2 w-2 animate-pulse rounded-full bg-emerald-400"/>}{s?statusLine(s):'读取中…'}</p></div></div>
   {s&&<div className="mt-4 space-y-1 rounded-2xl bg-white/70 px-4 py-3 text-xs leading-5 text-stone-500">
    {s.state==='running'&&s.running_thought&&<p><span className="text-stone-400">这会儿想：</span>{s.running_thought}</p>}
    {s.state!=='running'&&s.next_intention&&<p><span className="text-stone-400">醒来想做：</span>{s.next_intention}</p>}
    {s.last_wake_at&&<p><span className="text-stone-400">{s.state==='running'?'这次从':'上次醒来：'}</span>{wakeText(s.last_wake_at)}{s.state==='running'?' 开始':''}</p>}
   </div>}
   <div className="mt-4 flex text-center"><Stat label="今天醒来" value={feed?.today.activity??0}/><Stat label="看了看你" value={feed?.today.look??0}/><Stat label="写给你" value={feed?.today.wrote??0}/></div>
  </section>
  {offline&&<p className="mx-4 mt-4 rounded-2xl bg-amber-50 px-4 py-3 text-xs text-amber-800">读取失败，等会儿再刷新看看。</p>}
  <div className="mx-4 mt-5 flex gap-2"><Chip value="all" label="全部"/><Chip value="activity" label="自由活动"/><Chip value="look" label="看了看你"/><Chip value="wrote" label="写给你"/></div>
  <main className="px-4">
   {groups.map(group=><section key={group.key}><h2 className="mb-2 mt-6 px-1 text-xs text-stone-400">{dayLabel(group.key)}</h2><ol className="relative ml-2 border-l border-rose-100 pl-5">{group.items.map((item,i)=><li key={`${item.at}-${item.kind}-${i}`} className="relative pb-4"><i className={`absolute -left-[25px] top-1.5 h-2 w-2 rounded-full ${FEED_DOT[item.kind]}`}/><small className="text-[11px] text-stone-400">{hm(item.at)} · {FEED_TAG[item.kind]}</small><p className="mt-0.5 break-words text-sm leading-6 text-stone-700">{item.text}{item.kind==='look'&&item.detail&&<span className="ml-1 text-xs text-stone-400">（{item.detail}）</span>}</p>{item.kind!=='look'&&item.detail&&<p className="mt-1 break-words rounded-xl bg-white px-3 py-2 text-[13px] leading-6 text-stone-500 shadow-card">{item.detail}</p>}</li>)}</ol></section>)}
   {feed&&items.length===0&&<p className="py-14 text-center text-sm text-stone-400">最近7天这里还没有动静。</p>}
  </main>
 </Page>;
};

export const OverviewPage:React.FC<{names:Names;onBack:()=>void}>=({names,onBack})=>{
 const[lines,setLines]=useState<string[]|null>(null);const[available,setAvailable]=useState(true);const[busy,setBusy]=useState(false);
 const load=async()=>{setBusy(true);try{const data=await WeimianBackend.overview();setLines(data.lines);setAvailable(data.available)}catch{setLines([]);setAvailable(false)}finally{setBusy(false)}};
 useEffect(()=>{void load()},[]);
 return <Page title="近况" onBack={onBack} onRefresh={()=>void load()} busy={busy}>
  <p className="mx-6 mt-2 text-center text-xs leading-5 text-stone-400">{names.companion}问起你最近怎么样时，看到的就是这些。</p>
  {!available&&<Offline/>}
  <main className="mt-4 space-y-2 px-4">
   {lines===null?<p className="py-14 text-center text-sm text-stone-400">读取中…</p>:lines.map((line,i)=><p key={i} className="break-words rounded-2xl bg-white px-4 py-3 text-sm leading-6 text-stone-700 shadow-card">{line}</p>)}
  </main>
 </Page>;
};
