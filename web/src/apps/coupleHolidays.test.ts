import{describe,expect,it}from'vitest';
import{beijingToday,daysBetween,nearestDay,upcomingHolidays,withoutDuplicates}from'./coupleHolidays';
import type{WeimianCountdown}from'../lib/weimianBackend';

const day=(over:Partial<WeimianCountdown>):WeimianCountdown=>({id:'x',title:'',date:'2026-01-01',repeat:'none',note:'',relationship_start:false,added_by:'user',next_date:null,days_until:null,days_since:null,nth:null,...over});
const find=(today:string,title:string)=>upcomingHolidays(today).find(h=>h.title===title);

describe('节日日期',()=>{
 it('农历节日对上天文台（含 ICU 算错的 2027、2030 春节）',()=>{
  expect(find('2027-01-01','春节')?.date).toBe('2027-02-06');
  expect(find('2027-01-01','除夕')?.date).toBe('2027-02-05');
  expect(find('2030-01-01','春节')?.date).toBe('2030-02-03');
  expect(find('2026-01-01','七夕')?.date).toBe('2026-08-19');
  expect(find('2026-01-01','中秋节')?.date).toBe('2026-09-25');
  expect(find('2026-01-01','端午节')?.date).toBe('2026-06-19');
  expect(find('2026-01-01','清明节')?.date).toBe('2026-04-05');
  expect(find('2028-01-01','清明节')?.date).toBe('2028-04-04');
 });
 it('2026-11-01：最近的是元旦，61天；过了的节日排到明年',()=>{
  const rows=upcomingHolidays('2026-11-01');
  expect(rows[0]).toMatchObject({title:'元旦',date:'2027-01-01',days_until:61,legal:true});
  expect(find('2026-11-01','国庆节')?.date).toBe('2027-10-01');
  expect(find('2026-11-01','七夕')?.date).toBe('2027-08-08');
  expect(rows).toHaveLength(12);
  expect(rows.map(r=>r.days_until)).toEqual([...rows.map(r=>r.days_until)].sort((a,b)=>a-b));
 });
 it('当天算 0 天',()=>{
  expect(find('2027-05-20','520')?.days_until).toBe(0);
  expect(upcomingHolidays('2027-05-20')[0].title).toBe('520');
 });
 it('除夕跨年：春节在 1 月时除夕在上一年也能找到',()=>{
  expect(find('2027-11-01','除夕')?.date).toBe('2028-01-25');
 });
 it('表外年份只剩公历节日，不报错',()=>{
  const titles=upcomingHolidays('2061-01-01').map(h=>h.title);
  expect(titles).toContain('元旦');
  expect(titles).not.toContain('春节');
 });
 it('北京时间的今天',()=>{
  expect(beijingToday(Date.parse('2026-12-31T16:30:00Z'))).toBe('2027-01-01');
  expect(beijingToday(Date.parse('2026-12-31T15:30:00Z'))).toBe('2026-12-31');
  expect(daysBetween('2026-11-01','2027-01-01')).toBe(61);
 });
});

describe('首页最近的日子',()=>{
 it('没有自己记的就显示最近的节日',()=>{
  const past=day({title:'示例纪念日',date:'2026-08-19',days_since:74});
  const start=day({title:'相恋开始日',relationship_start:true,repeat:'yearly',next_date:'2026-11-05',days_until:4});
  expect(nearestDay([past,start],'2026-11-01')).toEqual({title:'元旦',days_until:61,holiday:true});
 });
 it('自己记的更近就显示自己记的；同一天自己的优先',()=>{
  expect(nearestDay([day({title:'朋友的生日',next_date:'2026-12-08',days_until:37})],'2026-11-01')?.title).toBe('朋友的生日');
  expect(nearestDay([day({title:'跨年',next_date:'2027-01-01',days_until:61})],'2026-11-01')).toEqual({title:'跨年',days_until:61,holiday:false});
 });
 it('自己记了同名同一天的节日，节日那条去掉',()=>{
  const mine=day({title:'七夕',next_date:'2027-08-08',days_until:280});
  expect(withoutDuplicates(upcomingHolidays('2026-11-01'),[mine]).some(h=>h.title==='七夕')).toBe(false);
 });
});
