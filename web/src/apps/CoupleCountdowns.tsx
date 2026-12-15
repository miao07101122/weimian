import React,{useEffect,useMemo,useState}from'react';
import{ArrowLeft,Plus,Trash,X}from'@phosphor-icons/react';
import{WeimianBackend,type WeimianCountdown,type WeimianCountdownInput}from'../lib/weimianBackend';
import{beijingToday,holidaySubtitle,upcomingHolidays,withoutDuplicates,type Holiday}from'./coupleHolidays';

type Repeat=WeimianCountdown['repeat'];
type Draft={id?:string;title:string;date:string;repeat:Repeat;note:string;relationship_start?:boolean};
const REPEATS:{value:Repeat;label:string}[]=[{value:'none',label:'不重复'},{value:'yearly',label:'每年'},{value:'monthly',label:'每月'}];
const emptyDraft=():Draft=>({title:'',date:'',repeat:'yearly',note:''});
const md=(iso:string)=>{const[,m,d]=iso.split('-');return{m:Number(m),d:Number(d)}};

/** 一行副标题：重复方式 · 第几周年 · 下次日期 */
export const countdownSubtitle=(row:WeimianCountdown)=>{
 const bits:string[]=[];
 if(row.repeat==='yearly')bits.push(row.nth?`第${row.nth}周年`:'每年');
 else if(row.repeat==='monthly')bits.push(row.nth?`第${row.nth}个月`:'每月');
 bits.push(row.next_date&&row.next_date!==row.date?`${row.next_date.replace(/-/g,'.')}`:row.date.replace(/-/g,'.'));
 return bits.join(' · ');
};

/** 右边的大数字：还没到显示"还有N天"，过去了显示"已经N天" */
export const countdownBadge=(row:WeimianCountdown)=>row.days_until===0?{label:'就是',value:'今天',unit:''}:row.days_until!==null?{label:'还有',value:String(row.days_until),unit:'天'}:{label:'已经',value:String(row.days_since??0),unit:'天'};

type Props={companionName:string;avatars:React.ReactNode;onBack:()=>void;onChanged:()=>void};

const CoupleCountdowns:React.FC<Props>=({companionName,avatars,onBack,onChanged})=>{
 const[items,setItems]=useState<WeimianCountdown[]>([]);const[today,setToday]=useState(()=>beijingToday());const[loaded,setLoaded]=useState(false);const[draft,setDraft]=useState<Draft|null>(null);const[busy,setBusy]=useState(false);const[error,setError]=useState('');
 const load=async()=>{try{const d=await WeimianBackend.countdowns();setItems(d.items);if(d.today)setToday(d.today);setError('')}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setLoaded(true)}};
 useEffect(()=>{void load()},[]);
 const start=items.find(x=>x.relationship_start);const rest=items.filter(x=>!x.relationship_start);
 const upcoming=rest.filter(x=>x.days_until!==null);const past=rest.filter(x=>x.days_until===null);
 // 最上面的"下一个日子"：自己记的和节日里最近的那个（同一天自己记的优先）；其余节日放"节日"一组
 const holidays=useMemo(()=>withoutDuplicates(upcomingHolidays(today),upcoming),[today,items]);
 const featuredHoliday=holidays[0]&&(!upcoming[0]||holidays[0].days_until<(upcoming[0].days_until as number))?holidays[0]:null;
 // 节日只显示下一个：最近就放顶部卡片；自己记的更近，它就按天数插进"还没到"
 const featured=featuredHoliday?null:upcoming[0];const restUpcoming=featured?upcoming.slice(1):upcoming;
 const soonList:({kind:'mine';row:WeimianCountdown;n:number}|{kind:'holiday';h:Holiday;n:number})[]=[...restUpcoming.map(row=>({kind:'mine' as const,row,n:row.days_until as number})),...(!featuredHoliday&&holidays[0]?[{kind:'holiday' as const,h:holidays[0],n:holidays[0].days_until}]:[])].sort((a,b)=>a.n-b.n);
 const edit=(row:WeimianCountdown)=>setDraft({id:row.id,title:row.title,date:row.date,repeat:row.repeat,note:row.note,relationship_start:row.relationship_start});
 const save=async()=>{if(!draft||busy)return;if((!draft.relationship_start&&!draft.title.trim())||!draft.date){setError(draft.relationship_start?'要选一个日期。':'名字和日期都要填。');return}setBusy(true);setError('');try{const body:WeimianCountdownInput={...(draft.title.trim()?{title:draft.title.trim()}:{}),date:draft.date,note:draft.note.trim(),...(draft.relationship_start?{}:{repeat:draft.repeat})};if(draft.id)await WeimianBackend.updateCountdown(draft.id,body);else if(draft.relationship_start)await WeimianBackend.addCoupleItem({kind:'anniversary',title:'相恋开始日',event_date:draft.date,metadata:{relationship_start:true}});else await WeimianBackend.addCountdown(body);setDraft(null);await load();onChanged()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}};
 const remove=async()=>{if(!draft?.id||busy||!confirm(`删除「${draft.title}」？`))return;setBusy(true);try{await WeimianBackend.deleteCountdown(draft.id);setDraft(null);await load();onChanged()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}};
 const startOrSet=()=>start?edit(start):setDraft({title:'在一起',date:'',repeat:'yearly',note:'',relationship_start:true});

 const Row=({row}:{row:WeimianCountdown})=>{const b=countdownBadge(row);const{m,d}=md(row.next_date||row.date);const done=row.days_until===null;return <button onClick={()=>edit(row)} className={`flex w-full items-center gap-3 rounded-2xl bg-white px-4 py-3.5 text-left shadow-card active:bg-rose-50/60 ${done?'opacity-70':''}`}>
  <span className={`flex h-11 w-11 shrink-0 flex-col items-center justify-center rounded-xl leading-none ${done?'bg-stone-100 text-stone-500':'bg-rose-50 text-rose-500'}`}><small className="text-[9px]">{m}月</small><b className="mt-0.5 text-base font-semibold">{d}</b></span>
  <span className="min-w-0 flex-1"><b className="block truncate text-[15px] font-medium text-stone-800">{row.title}</b><small className="mt-0.5 flex items-center gap-1.5 truncate text-[11px] text-stone-400">{countdownSubtitle(row)}{row.added_by==='companion'&&<span className="rounded-full bg-accent-50 px-1.5 text-[10px] text-accent-500">{companionName}记的</span>}</small>{row.note&&<small className="mt-0.5 block truncate text-[11px] text-stone-400">{row.note}</small>}</span>
  <span className="shrink-0 text-right leading-none"><small className="block text-[10px] text-stone-400">{b.label}</small><b className={`font-serif text-[26px] font-normal ${done?'text-stone-500':'text-rose-500'}`}>{b.value}</b><small className="ml-0.5 text-[11px] text-stone-400">{b.unit}</small></span>
 </button>};
 const LegalTag=({h}:{h:Holiday})=>h.legal?<span className="shrink-0 rounded-full bg-amber-50 px-1.5 text-[10px] text-amber-600">法定假日</span>:null;
 // 节日是算出来的，点了没有可改的，所以不是按钮
 const HolidayRow=({h}:{h:Holiday})=>{const{m,d}=md(h.date);return <div className="flex w-full items-center gap-3 rounded-2xl bg-white px-4 py-3.5 shadow-card">
  <span className="flex h-11 w-11 shrink-0 flex-col items-center justify-center rounded-xl bg-amber-50 leading-none text-amber-600"><small className="text-[9px]">{m}月</small><b className="mt-0.5 text-base font-semibold">{d}</b></span>
  <span className="min-w-0 flex-1"><b className="block truncate text-[15px] font-medium text-stone-800">{h.title}</b><small className="mt-0.5 flex items-center gap-1.5 truncate text-[11px] text-stone-400">{holidaySubtitle(h)}<LegalTag h={h}/></small></span>
  <span className="shrink-0 text-right leading-none">{h.days_until===0?<><small className="block text-[10px] text-stone-400">就是</small><b className="font-serif text-[26px] font-normal text-rose-500">今天</b></>:<><small className="block text-[10px] text-stone-400">还有</small><b className="font-serif text-[26px] font-normal text-rose-500">{h.days_until}</b><small className="ml-0.5 text-[11px] text-stone-400">天</small></>}</span>
 </div>};
 const BigDays=({n}:{n:number})=>n===0?<b className="font-serif text-4xl font-normal text-rose-500">今天</b>:<><small className="mr-1 text-xs text-stone-400">还有</small><b className="font-serif text-5xl font-normal text-rose-500">{n}</b><small className="ml-1 text-xs text-stone-400">天</small></>;

 return <div className="min-h-full bg-page pb-28">
  <header className="sticky top-0 z-20 flex h-16 items-center bg-page/90 px-4 pt-4 backdrop-blur"><button onClick={onBack} className="grid h-9 w-9 place-items-center rounded-full bg-white shadow-sm" aria-label="返回"><ArrowLeft size={20}/></button><h1 className="flex-1 text-center text-base font-semibold">倒数日</h1><div className="w-9"/></header>
  <section className="mx-4 mt-2 overflow-hidden rounded-[28px] bg-gradient-to-b from-rose-100 via-rose-50 to-white px-5 pb-6 pt-6 text-center">
   <div className="mb-3 flex justify-center">{avatars}</div>
   {start?<><p className="text-xs tracking-[0.2em] text-rose-400">在一起</p><p className="my-1 leading-none"><b className="font-serif text-6xl font-normal text-rose-500">{start.days_since??0}</b><span className="ml-1 text-sm text-stone-400">天</span></p><p className="text-[11px] text-stone-400">{start.date.replace(/-/g,'.')} 起{start.days_until!==null&&start.nth?` · 距第${start.nth}周年还有 ${start.days_until} 天`:''}</p></>:<p className="py-4 text-sm text-stone-400">还没设置在一起的日子</p>}
   <button onClick={startOrSet} className="mt-4 rounded-full bg-white/80 px-4 py-1.5 text-xs text-rose-500 shadow-sm">{start?'改日期':'设置日子'}</button>
  </section>
  {featured&&<button onClick={()=>edit(featured)} className="mx-4 mt-4 block w-[calc(100%-2rem)] rounded-3xl bg-white px-5 py-5 text-left shadow-[0_2px_10px_rgba(190,120,130,0.10)]">
   <small className="text-[11px] tracking-wider text-stone-400">下一个日子</small>
   <div className="mt-1 flex items-end"><span className="min-w-0 flex-1"><b className="block truncate text-lg font-medium">{featured.title}</b><small className="text-xs text-stone-400">{countdownSubtitle(featured)}</small></span><span className="shrink-0 leading-none"><BigDays n={featured.days_until as number}/></span></div>
  </button>}
  {featuredHoliday&&<div className="mx-4 mt-4 rounded-3xl bg-white px-5 py-5 shadow-[0_2px_10px_rgba(190,120,130,0.10)]">
   <small className="text-[11px] tracking-wider text-stone-400">下一个日子</small>
   <div className="mt-1 flex items-end"><span className="min-w-0 flex-1"><b className="block truncate text-lg font-medium">{featuredHoliday.title}</b><small className="flex items-center gap-1.5 text-xs text-stone-400">{holidaySubtitle(featuredHoliday)}<LegalTag h={featuredHoliday}/></small></span><span className="shrink-0 leading-none"><BigDays n={featuredHoliday.days_until}/></span></div>
  </div>}
  <main className="px-4">
   {soonList.length>0&&<><h2 className="mb-2 mt-6 px-1 text-xs text-stone-400">还没到</h2><div className="space-y-2">{soonList.map(x=>x.kind==='mine'?<Row key={x.row.id} row={x.row}/>:<HolidayRow key={x.h.key} h={x.h}/>)}</div></>}
   {past.length>0&&<><h2 className="mb-2 mt-6 px-1 text-xs text-stone-400">已经过去</h2><div className="space-y-2">{past.map(row=><Row key={row.id} row={row}/>)}</div></>}
   {loaded&&rest.length===0&&<p className="py-14 text-center text-sm text-stone-400">还没有记下的日子。<br/>生日、纪念日、想一起做的事，都可以记在这里。</p>}
   <p className="mt-8 text-center text-[11px] leading-5 text-stone-300">节日是自动算的<br/>自己记的日子{companionName}也能看、能加、能改</p>
  </main>
  <button onClick={()=>setDraft(emptyDraft())} className="fixed bottom-6 right-6 z-30 grid h-14 w-14 place-items-center rounded-full bg-rose-400 text-white shadow-lg shadow-rose-200" aria-label="添加日子"><Plus size={22}/></button>
  {error&&!draft&&<p className="fixed bottom-24 left-4 right-4 z-30 rounded-xl bg-rose-100 p-3 text-xs text-rose-700">{error}</p>}
  {draft&&<div className="fixed inset-0 z-40 flex items-end bg-black/30" onClick={()=>{setDraft(null);setError('')}}><section className="w-full animate-slide-up rounded-t-[28px] bg-white px-5 pb-8 pt-5" onClick={e=>e.stopPropagation()}>
   <div className="mb-5 flex items-center"><b className="flex-1 text-base">{draft.relationship_start?'在一起的日子':draft.id?'改一下':'记一个日子'}</b><button onClick={()=>{setDraft(null);setError('')}} className="grid h-8 w-8 place-items-center rounded-full bg-stone-100" aria-label="关闭"><X size={16}/></button></div>
   {!draft.relationship_start&&<input value={draft.title} onChange={e=>setDraft({...draft,title:e.target.value})} maxLength={40} placeholder="叫什么，比如：朋友的生日" className="mb-3 w-full rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none"/>}
   <input type="date" value={draft.date} onChange={e=>setDraft({...draft,date:e.target.value})} className="mb-3 w-full rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none"/>
   {!draft.relationship_start&&<div className="mb-3 grid grid-cols-3 gap-1 rounded-xl bg-stone-100 p-1">{REPEATS.map(r=><button key={r.value} onClick={()=>setDraft({...draft,repeat:r.value})} className={`rounded-lg py-2 text-xs ${draft.repeat===r.value?'bg-white font-medium text-rose-500 shadow-sm':'text-stone-500'}`}>{r.label}</button>)}</div>}
   <textarea value={draft.note} onChange={e=>setDraft({...draft,note:e.target.value})} maxLength={200} rows={2} placeholder="备注（可不写）" className="mb-4 w-full resize-none rounded-xl bg-stone-100 px-4 py-3 text-sm outline-none"/>
   {error&&<p className="mb-3 text-xs text-rose-600">{error}</p>}
   <div className="flex gap-2">{draft.id&&!draft.relationship_start&&<button onClick={()=>void remove()} disabled={busy} className="grid w-12 place-items-center rounded-xl bg-rose-50 text-rose-400 disabled:opacity-40" aria-label="删除"><Trash size={18}/></button>}<button onClick={()=>void save()} disabled={busy} className="flex-1 rounded-xl bg-rose-400 py-3 text-sm font-semibold text-white disabled:opacity-40">{busy?'保存中…':'保存'}</button></div>
  </section></div>}
 </div>;
};
export default CoupleCountdowns;
