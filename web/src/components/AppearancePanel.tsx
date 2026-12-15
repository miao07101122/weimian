import React,{useState}from'react';
import{useShell}from '../shell/ShellContext';
import{THEMES,getTheme,setTheme,type ThemeID}from '../shell/theme';
import{shrinkImage,type BackgroundKey}from '../shell/localStore';

const ITEMS:Array<[BackgroundKey,string]>=[['home','主页背景'],['chat','聊天背景'],['couple','情侣空间顶部']];

// 背景只存在这台设备的浏览器里，和"我的头像"一样不上传服务器。
export const AppearancePanel:React.FC=()=>{
 const{backgrounds,setBackground}=useShell();const[error,setError]=useState('');const[theme,setThemeState]=useState<ThemeID>(getTheme());const pickTheme=(id:ThemeID)=>{setTheme(id);setThemeState(id)};
 const pick=async(key:BackgroundKey,file?:File)=>{if(!file)return;setError('');try{setBackground(key,await shrinkImage(file))}catch{setError('图片读取失败，换一张试试。')}};
 return <><section className="space-y-3 rounded-2xl bg-white p-4 shadow-sm"><div><h2 className="font-semibold">主题色</h2></div>
  <div className="grid grid-cols-5 gap-2">{THEMES.map(t=><button key={t.id} type="button" aria-pressed={theme===t.id} onClick={()=>pickTheme(t.id)} className={`flex flex-col items-center gap-1.5 rounded-xl border p-2 text-[11px] ${theme===t.id?'border-accent-600 bg-accent-50 font-semibold text-accent-800':'border-line text-stone-500'}`}><span className="relative h-9 w-9 overflow-hidden rounded-full border border-line" style={{background:t.swatch[0]}}><span className="absolute bottom-0 left-0 h-1/2 w-1/2" style={{background:t.swatch[1]}}/><span className="absolute bottom-0 right-0 h-1/2 w-1/2" style={{background:t.swatch[2]}}/><span className="absolute right-0 top-0 h-1/2 w-1/2" style={{background:t.swatch[3]}}/></span>{t.label}</button>)}</div></section>
 <section className="space-y-4 rounded-2xl bg-white p-4 shadow-sm"><div><h2 className="font-semibold">背景</h2></div>
  {error&&<p className="rounded-xl bg-rose-50 p-2 text-xs text-rose-700">{error}</p>}
  {ITEMS.map(([key,label])=><div key={key} className="flex items-center gap-3"><span className="h-16 w-12 shrink-0 overflow-hidden rounded-xl border border-stone-200 bg-stone-100">{backgrounds[key]&&<img src={backgrounds[key]} alt="" className="h-full w-full object-cover"/>}</span><span className="min-w-0 flex-1 text-sm">{label}<small className="block text-[11px] text-stone-400">{backgrounds[key]?'已自定义':'默认'}</small></span>
   {backgrounds[key]&&<button type="button" onClick={()=>setBackground(key,'')} className="rounded-xl bg-stone-100 px-3 py-2 text-xs">恢复默认</button>}
   <label className="cursor-pointer rounded-xl bg-stone-900 px-3 py-2 text-xs text-white">选图片<input type="file" accept="image/*" className="hidden" onChange={e=>{void pick(key,e.target.files?.[0]);e.target.value=''}}/></label></div>)}
 </section></>;
};
