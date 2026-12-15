import {useEffect,useRef} from 'react';
import {type WeimianMessage} from '../lib/weimianBackend';
// Merge background messages and updated activity cards without replacing paginated history.
export function useCodeTaskReports(conversationId:string,enabled:boolean,messages:WeimianMessage[],setMessages:(updater:(current:WeimianMessage[])=>WeimianMessage[])=>void,beforeAppend:()=>void){
 const latest=useRef(messages);latest.current=messages;
 useEffect(()=>{
  if(!conversationId||!enabled)return;
  let alive=true,inFlight=false;
  let watermark=Math.min(...latest.current.map(m=>m.created_at),Math.floor(Date.now()/1000));
  const refresh=async()=>{
   if(inFlight||document.visibilityState==='hidden')return;
   inFlight=true;
   try{
    let after=watermark, rowid=0;
    const items:WeimianMessage[]=[];
    for(;;){
     const response=await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/background-messages?after=${after}&after_rowid=${rowid}`,{credentials:'same-origin',cache:'no-store'});
     if(!response.ok)throw new Error('background sync unavailable');
     const page=await response.json();
     if(!alive)return;
     items.push(...page.items);
     if(!page.has_more){watermark=Math.max(watermark,Number(page.next_after||after)-1);break;}
     if(page.next_after===after&&page.next_rowid===rowid)throw new Error('invalid background cursor');
     after=page.next_after;rowid=page.next_rowid;
    }
    const known=new Map(latest.current.map(m=>[m.id,m]));
    const changes=items.filter(m=>{const old=known.get(m.id);return !old||old.content!==m.content||old.status!==m.status||old.updated_at!==m.updated_at});
    if(changes.length){
     beforeAppend();
     setMessages(current=>{
      const incoming=new Map(changes.map(m=>[m.id,m]));
      const merged=current.map(m=>{const change=incoming.get(m.id);incoming.delete(m.id);return change?{...m,...change}:m});
      return [...merged,...incoming.values()].sort((a,b)=>a.created_at-b.created_at);
     });
    }
   }catch{/* Retry without discarding history or moving the reading position. */}finally{inFlight=false}
  };
  void refresh();const timer=window.setInterval(()=>void refresh(),5000);
  const resume=()=>void refresh();window.addEventListener('focus',resume);document.addEventListener('visibilitychange',resume);
  return()=>{alive=false;window.clearInterval(timer);window.removeEventListener('focus',resume);document.removeEventListener('visibilitychange',resume)};
 },[conversationId,enabled,setMessages,beforeAppend]);
}
