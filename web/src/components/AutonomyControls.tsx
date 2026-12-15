import {AutonomyLimit} from './AutonomyLimit';
import React from 'react';
import { useShell } from '../shell/ShellContext';

type Theme = {id:string;label:string;kind:string;game:string;daily_rounds:number;tool_rounds:number;enabled:boolean};
type Window = {start:string;end:string};
export const AutonomyControls:React.FC<{settings:Record<string,any>;onChange:(s:any)=>void}>=({settings:s,onChange})=>{
 const{names}=useShell();
 let timezone='Asia/Shanghai';try{timezone=new Intl.DateTimeFormat('zh-CN',{timeZone:s.timezone||'Asia/Shanghai'}).resolvedOptions().timeZone}catch{}
 const themes:Theme[]=s.autonomy_themes||[]; const windows:Window[]=s.autonomy_fixed_quiet_windows||[];
 const updateTheme=(i:number,patch:Partial<Theme>)=>onChange({...s,autonomy_themes:themes.map((t,j)=>j===i?{...t,...patch}:t)});
 const input='rounded-lg bg-stone-100 px-2 py-2 text-sm w-full';
 return <div className="space-y-5">
  <section className="space-y-2"><h3 className="text-sm font-semibold">固定唤醒禁用时段</h3><p className="text-xs text-stone-500">按服务器时区 {timezone}，支持跨午夜。只限制固定唤醒及其失败重试，{names.companion}自设时间不受影响。开始与结束相同表示全天禁用。</p>
   {windows.map((w,i)=><div key={i} className="flex items-center gap-2"><input aria-label={`禁用开始 ${i+1}`} type="time" required className={input} value={w.start} onChange={e=>onChange({...s,autonomy_fixed_quiet_windows:windows.map((v,j)=>j===i?{...v,start:e.target.value}:v)})}/><span>至</span><input aria-label={`禁用结束 ${i+1}`} type="time" required className={input} value={w.end} onChange={e=>onChange({...s,autonomy_fixed_quiet_windows:windows.map((v,j)=>j===i?{...v,end:e.target.value}:v)})}/><button type="button" aria-label={`删除禁用时段 ${i+1}`} onClick={()=>onChange({...s,autonomy_fixed_quiet_windows:windows.filter((_,j)=>j!==i)})}>删除</button></div>)}
   <button type="button" disabled={windows.length>=12} className="text-xs text-accent-600" onClick={()=>onChange({...s,autonomy_fixed_quiet_windows:[...windows,{start:'23:00',end:'08:00'}]})}>＋ 添加禁用时段</button>
   
  </section>
  <section className="space-y-3"><label className="flex gap-2 text-sm font-semibold"><input type="checkbox" checked={s.autonomy_themes_enabled!==false} onChange={e=>onChange({...s,autonomy_themes_enabled:e.target.checked})}/>按工具类别设置限额</label>
   {themes.map((t,i)=><article key={t.id} className="space-y-2 rounded-xl border border-stone-200 p-3"><div className="flex items-center gap-2"><input aria-label={`启用 ${t.label}`} type="checkbox" checked={t.enabled} onChange={e=>updateTheme(i,{enabled:e.target.checked})}/><span className="text-sm font-medium">{t.label}</span></div>
    <div className="grid grid-cols-2 gap-2"><AutonomyLimit label="每天参与活动次数" value={t.daily_rounds} onChange={value=>updateTheme(i,{daily_rounds:value})}/><AutonomyLimit label="每次活动该类工具轮数" value={t.tool_rounds} onChange={value=>updateTheme(i,{tool_rounds:value})}/></div>
    <details className="text-xs text-stone-500"><summary>查看该类工具（{(s.autonomy_tool_coverage||[]).filter((x:any)=>x.category===t.id).length} 个）</summary><ul className="mt-2 space-y-1 break-all">{(s.autonomy_tool_coverage||[]).filter((x:any)=>x.category===t.id).map((x:any)=><li key={x.name}>{x.name}{x.via_group?` · 通过 ${x.via_group} 调用`:''}{!x.available?' · 当前权限或自由活动规则未开放':''}</li>)}</ul></details>
   </article>)}
   <details className="text-xs text-stone-500"><summary>基础调度工具</summary>{(s.autonomy_tool_coverage||[]).filter((x:any)=>x.category==='core').map((x:any)=><div key={x.name}>{x.name}</div>)}</details>
   
  </section>
 </div>;
};
