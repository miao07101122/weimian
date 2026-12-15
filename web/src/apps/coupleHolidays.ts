/**
 * 倒数日里的节日：法定节假日 + 情人节、520、七夕、元宵。前端自己算，不存库，伴侣那边看不到。
 * 农历节日和清明的公历日期取自香港天文台《公历与农历日期对照表》（香港时间=北京时间），覆盖 2025–2060；
 * 表外的年份只剩公历节日。不用浏览器的 Intl 农历：它把 2027、2030 年春节算错了一天，安卓 WebView 也未必带农历数据。
 */
import type{WeimianCountdown}from'../lib/weimianBackend';

export type Holiday={key:string;title:string;date:string;days_until:number;legal:boolean;lunar:string};

/** 每年 6 段 MMDD：春节 元宵 端午 七夕 中秋 清明 */
const LUNAR:Record<number,string>={
 2025:'012902120531082910060404',2026:'021703030619081909250405',2027:'020602200609080809150405',2028:'012602090528082610030404',2029:'021302270616081609220404',2030:'020302170605080509120405',
 2031:'012302060624082410010405',2032:'021102250612081209190404',2033:'013102140601080109080404',2034:'021903050620082009270405',2035:'020802220610081009160405',2036:'012802110530082810040404',
 2037:'021503010618081709240404',2038:'020402180607080709130405',2039:'012402070527082610020405',2040:'021202260614081409200404',2041:'020102150603080309100404',2042:'012202050622082209280404',
 2043:'021002240611081109170405',2044:'013002130531073110050404',2045:'021703030619081909250404',2046:'020602200608080809150404',2047:'012602090529082710040405',2048:'021402280615081609220404',
 2049:'020202160604080509110404',2050:'012302060623082309300404',2051:'021102250613081209190405',2052:'020102150601080109070404',2053:'021903050620082009260404',2054:'020802220610081009160404',
 2055:'012802110530082910050405',2056:'021502290617081709240404',2057:'020402180606080609130404',2058:'012402070625082510020404',2059:'021202260614081409210405',2060:'020202160603080209090404',
};

const DAY=86400000;
const toTime=(iso:string)=>Date.parse(`${iso}T00:00:00Z`);
const fromTime=(t:number)=>new Date(t).toISOString().slice(0,10);
export const daysBetween=(from:string,to:string)=>Math.round((toTime(to)-toTime(from))/DAY);
/** 北京时间的今天 YYYY-MM-DD（和后端倒数日一样按北京时间算，不看手机时区）。 */
export const beijingToday=(now=Date.now())=>fromTime(now+8*3600000);

const fixed=(md:string)=>(y:number)=>`${y}-${md}`;
const fromTable=(slot:number)=>(y:number)=>{const s=LUNAR[y];return s?`${y}-${s.slice(slot*4,slot*4+2)}-${s.slice(slot*4+2,slot*4+4)}`:null};
const spring=fromTable(0);

type Def={key:string;title:string;legal:boolean;lunar:string;at:(y:number)=>string|null};
const DEFS:Def[]=[
 {key:'new_year',title:'元旦',legal:true,lunar:'',at:fixed('01-01')},
 {key:'valentine',title:'情人节',legal:false,lunar:'',at:fixed('02-14')},
 {key:'new_year_eve',title:'除夕',legal:true,lunar:'腊月最后一天',at:y=>{const s=spring(y);return s?fromTime(toTime(s)-DAY):null}},
 {key:'spring',title:'春节',legal:true,lunar:'正月初一',at:spring},
 {key:'lantern',title:'元宵节',legal:false,lunar:'正月十五',at:fromTable(1)},
 {key:'qingming',title:'清明节',legal:true,lunar:'',at:fromTable(5)},
 {key:'labor',title:'劳动节',legal:true,lunar:'',at:fixed('05-01')},
 {key:'520',title:'520',legal:false,lunar:'',at:fixed('05-20')},
 {key:'dragon',title:'端午节',legal:true,lunar:'五月初五',at:fromTable(2)},
 {key:'qixi',title:'七夕',legal:false,lunar:'七月初七',at:fromTable(3)},
 {key:'mid_autumn',title:'中秋节',legal:true,lunar:'八月十五',at:fromTable(4)},
 {key:'national',title:'国庆节',legal:true,lunar:'',at:fixed('10-01')},
];

/** 每个节日取今天及以后最近的一次（今天当天 days_until=0），近的在前。 */
export const upcomingHolidays=(today:string):Holiday[]=>{
 const year=Number(today.slice(0,4));const rows:Holiday[]=[];
 for(const d of DEFS)for(const y of [year,year+1]){const date=d.at(y);if(!date)continue;const n=daysBetween(today,date);if(n<0)continue;rows.push({key:`${d.key}-${y}`,title:d.title,date,days_until:n,legal:d.legal,lunar:d.lunar});break}
 return rows.sort((a,b)=>a.days_until-b.days_until);
};

/** 自己已经记了同一天同名的（比如自己加了"七夕"），节日那条就不再重复显示。 */
export const withoutDuplicates=(holidays:Holiday[],personal:WeimianCountdown[])=>holidays.filter(h=>!personal.some(p=>p.next_date===h.date&&(p.title.includes(h.title)||h.title.includes(p.title))));

export const holidaySubtitle=(h:Holiday)=>[h.date.replace(/-/g,'.'),h.lunar].filter(Boolean).join(' · ');

export type NearestDay={title:string;days_until:number;holiday:boolean};
/** 情侣空间首页那一行：自己记的日子和节日里最近的一个（在一起那天不算，它单独显示天数）。同一天自己记的优先。 */
export const nearestDay=(items:WeimianCountdown[],today:string):NearestDay|null=>{
 const personal=items.filter(x=>!x.relationship_start&&x.days_until!==null);
 const all:NearestDay[]=[...personal.map(x=>({title:x.title,days_until:x.days_until as number,holiday:false})),...withoutDuplicates(upcomingHolidays(today),personal).map(h=>({title:h.title,days_until:h.days_until,holiday:true}))];
 return all.sort((a,b)=>a.days_until-b.days_until)[0]||null;
};
