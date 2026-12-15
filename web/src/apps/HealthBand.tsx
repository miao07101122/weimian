// 健康 · 手环：今天的步数、心率、血氧、睡眠、运动，加最近 7/30 天趋势。数据从手机服务来，连不上时只提示不报错。
import React, { useEffect, useMemo, useState } from 'react';
import { Drop, Heartbeat, Moon, PersonSimpleRun, Sneaker, WarningCircle, WifiSlash } from '@phosphor-icons/react';
import { WeimianBackend, type WeimianBand } from '../lib/weimianBackend';
import { dayLabel, dayOf, hm, localToday, md, weekdayOf } from '../lib/dates';
import { SLEEP_STAGES, average, durationText, recentExercises, sleepByNight, staleNotice, syncText, trend, type TrendPoint } from '../lib/healthBand';
import { Card, Notice } from './HealthUi';

const fmt = (n: number) => n.toLocaleString('zh-CN');

const Tile: React.FC<{ icon: React.ReactNode; label: string; value: string; unit?: string; sub?: string; tone: string }> = ({ icon, label, value, unit, sub, tone }) => (
  <div className="rounded-3xl bg-white px-4 py-3.5 shadow-card">
    <p className={`flex items-center gap-1 text-[11px] ${tone}`}>{icon}<span className="text-stone-400">{label}</span></p>
    <p className="mt-1.5 leading-none"><b className="font-serif text-[30px] font-normal text-stone-700">{value}</b>{unit && value !== '—' && <small className="ml-1 text-[11px] text-stone-400">{unit}</small>}</p>
    {sub && <p className="mt-1.5 truncate text-[11px] text-stone-400">{sub}</p>}
  </div>
);

/** 一排小柱子：没数据的那天留空（不画成 0）。心率从比最低值再低一点起画，不然都一样高。 */
const Bars: React.FC<{ points: TrendPoint[]; pick: (p: TrendPoint) => number | null; color: string; fromMin?: boolean; today: string }> = ({ points, pick, color, fromMin, today }) => {
  const values = points.map(pick);
  const real = values.filter((v): v is number => v !== null);
  const max = Math.max(1, ...real);
  const floor = fromMin && real.length ? Math.max(0, Math.min(...real) - 8) : 0;
  const long = points.length > 10;
  return (
    <div>
      <div className={`flex h-20 items-end ${long ? 'gap-[3px]' : 'gap-2'}`}>
        {values.map((v, i) => (
          <span key={points[i].day} className="flex h-full flex-1 items-end" title={`${points[i].day} ${v ?? '没数据'}`}>
            {v === null
              ? <i className="block h-1 w-full rounded-full bg-stone-100" />
              : <i className={`block w-full rounded-t-md rounded-b-sm ${color} ${points[i].day === today ? '' : 'opacity-70'}`} style={{ height: `${Math.max(6, ((v - floor) / Math.max(1, max - floor)) * 100)}%` }} />}
          </span>
        ))}
      </div>
      <div className="mt-1.5 flex text-[10px] text-stone-400">
        {long
          ? <><span className="flex-1">{md(points[0].day)}</span><span className="flex-1 text-center">{md(points[Math.floor(points.length / 2)].day)}</span><span className="flex-1 text-right">今天</span></>
          : points.map(p => <span key={p.day} className={`flex-1 text-center ${p.day === today ? 'text-stone-600' : ''}`}>{p.day === today ? '今' : '日一二三四五六'[weekdayOf(p.day)]}</span>)}
      </div>
    </div>
  );
};

const HealthBand: React.FC = () => {
  const [band, setBand] = useState<WeimianBand | null>(null);
  const [range, setRange] = useState<7 | 30>(7);
  useEffect(() => {
    let cancelled = false;
    WeimianBackend.healthBand(35).then(b => { if (!cancelled) setBand(b); }).catch(() => { if (!cancelled) setBand({ available: false }); });
    return () => { cancelled = true; };
  }, []);

  const data = band && band.available ? band : null;
  const today = data?.today || localToday();
  const days = data?.days || [];
  const points = useMemo(() => trend(days, today, range, data?.latest), [days, today, range, data?.latest]);
  const week = useMemo(() => trend(days, today, 7, data?.latest), [days, today, data?.latest]);
  const nights = useMemo(() => sleepByNight(days, data?.latest), [days, data?.latest]);
  const exercises = useMemo(() => recentExercises(days, data?.latest), [days, data?.latest]);

  if (!band) return <p className="py-20 text-center text-sm text-stone-400">读取中…</p>;
  if (!data) {
    return <Notice icon={<WifiSlash size={18} />} title="暂时连不上手机" detail="手机服务那边没回话，等会儿点右上角刷新再看看。" />;
  }
  if (!data.status.reported) {
    return <Notice icon={<WarningCircle size={18} />} title="手机还没上报过" detail="在未眠 App 里打开「手机与手环」上报页，允许读取健康数据后这里就有了。" />;
  }
  if (!data.status.permission_ready && !data.last_data_day) {
    const missing = data.status.missing_permissions;
    return <Notice icon={<WarningCircle size={18} />} title="还读不到手环数据" detail={`${data.status.error || '健康连接还没授权。'}${missing.length ? `（缺：${missing.join('、')}）` : ''}`} />;
  }

  const stale = staleNotice(data.stale_days, data.last_data_day);
  // 断了几天时，最新一次上报里多半全是 0，就显示最后一天有数据的那次。
  const lastReal = days.filter(d => d.has_data).at(-1) || null;
  const shown = stale ? lastReal : (data.latest?.has_data ? data.latest : lastReal || data.latest);
  const shownDay = stale ? data.last_data_day : today;
  const night = [...nights.entries()].sort((a, b) => b[1].end - a[1].end)[0];
  const stageTotal = night ? SLEEP_STAGES.reduce((sum, s) => sum + (night[1].stages[s.key] || 0), 0) : 0;
  const weekSteps = average(week.map(p => p.steps));
  const rangeAvg = { steps: average(points.map(p => p.steps)), sleep: average(points.map(p => p.sleep)), heart: average(points.map(p => p.heart)) };
  const hr = shown?.heart_rate;
  const weekExercise = exercises.filter(e => dayOf(e.start) >= week[0].day).length;

  return (
    <div>
      {stale && <Notice icon={<WarningCircle size={18} />} title={stale.title} detail={stale.detail} />}
      {data.never_synced && <Notice icon={<WarningCircle size={18} />} title="手环数据一直是空的" detail="手环到健康连接这条路还没通，打开中转 App 看看有没有登录、有没有开同步。" />}

      <section className="mx-4 mt-3 rounded-[28px] bg-gradient-to-b from-rose-100 via-rose-50 to-white px-5 pb-5 pt-6 text-center">
        <p className="flex items-center justify-center gap-1 text-xs tracking-[0.2em] text-rose-400"><Sneaker size={14} />{shownDay && shownDay !== today ? `${md(shownDay)}的步数` : '今天的步数'}</p>
        <p className="my-2 leading-none"><b className="font-serif text-6xl font-normal text-rose-500">{shown?.steps !== null && shown?.steps !== undefined ? fmt(shown.steps) : '—'}</b><span className="ml-1 text-sm text-stone-400">步</span></p>
        <p className="text-[11px] text-stone-400">{syncText(stale ? shown?.received_at : data.status.received_at, today) || '还没同步过'}{weekSteps !== null ? ` · 近7天平均 ${fmt(Math.round(weekSteps))} 步` : ''}</p>
      </section>

      <div className="mx-4 mt-3 grid grid-cols-2 gap-3">
        <Tile icon={<Heartbeat size={14} weight="fill" />} tone="text-rose-400" label="心率" value={hr?.latest ? String(hr.latest) : '—'} unit="次/分"
          sub={hr?.latest ? `${hr.latest_at ? `${hm(hr.latest_at)} 测的 · ` : ''}${hr.min && hr.max ? `近3天 ${hr.min}–${hr.max}` : ''}` : '没同步到'} />
        <Tile icon={<Drop size={14} weight="fill" />} tone="text-sky-400" label="血氧" value={shown?.spo2.latest ? shown.spo2.latest.toFixed(0) : '—'} unit="%"
          sub={shown?.spo2.latest_at ? `${dayLabel(dayOf(shown.spo2.latest_at), today)} ${hm(shown.spo2.latest_at)} 测的` : '没同步到'} />
      </div>
      {hr?.avg && <p className="mx-6 mt-2 text-[11px] text-stone-400">近3天平均心率 {hr.avg.toFixed(0)} 次/分，最低 {hr.min ?? '—'}，最高 {hr.max ?? '—'}</p>}

      <Card title="最近一觉" icon={<Moon size={15} weight="fill" />} right={night && <small className="text-[11px] text-stone-400">{dayLabel(night[0], today)}醒来</small>}>
        {night ? (
          <>
            <p className="leading-none"><b className="font-serif text-[34px] font-normal text-accent-500">{durationText(night[1].minutes)}</b></p>
            <p className="mt-1.5 text-[11px] text-stone-400">{hm(night[1].start)} 睡着 → {hm(night[1].end)} 醒来</p>
            {stageTotal > 0 && <>
              <div className="mt-3 flex h-3 overflow-hidden rounded-full bg-stone-100">
                {SLEEP_STAGES.map(s => night[1].stages[s.key] ? <i key={s.key} className={s.color} style={{ width: `${(night[1].stages[s.key] / stageTotal) * 100}%` }} /> : null)}
              </div>
              <div className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-stone-500">
                {SLEEP_STAGES.filter(s => night[1].stages[s.key]).map(s => <span key={s.key} className="flex items-center gap-1"><i className={`h-2 w-2 rounded-full ${s.color}`} />{s.label} {durationText(night[1].stages[s.key])}</span>)}
              </div>
            </>}
          </>
        ) : <p className="py-2 text-sm text-stone-400">最近没同步到睡眠。</p>}
      </Card>

      <Card title="运动记录" icon={<PersonSimpleRun size={15} weight="fill" />} right={<small className="text-[11px] text-stone-400">近7天 {weekExercise} 次</small>}>
        {exercises.length ? (
          <ul className="divide-y divide-stone-100">
            {exercises.map(e => (
              <li key={e.start} className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-emerald-50 text-emerald-500"><PersonSimpleRun size={18} /></span>
                <span className="min-w-0 flex-1"><b className="block truncate text-sm font-medium text-stone-700">{e.name}</b><small className="text-[11px] text-stone-400">{dayLabel(dayOf(e.start), today)} {hm(e.start)}–{hm(e.end)}</small></span>
                <span className="shrink-0 text-sm text-stone-500">{durationText(e.minutes)}</span>
              </li>
            ))}
          </ul>
        ) : <p className="py-2 text-sm text-stone-400">最近没有运动记录。</p>}
      </Card>

      <Card title="趋势" right={
        <div className="grid grid-cols-2 gap-1 rounded-lg bg-stone-100 p-0.5">
          {([7, 30] as const).map(n => <button key={n} onClick={() => setRange(n)} className={`rounded-md px-2.5 py-1 text-[11px] ${range === n ? 'bg-white font-medium text-rose-500 shadow-sm' : 'text-stone-500'}`}>{n}天</button>)}
        </div>
      }>
        <div className="space-y-5">
          <div>
            <p className="mb-2 flex items-baseline text-xs text-stone-500"><Sneaker size={13} className="mr-1 self-center text-rose-400" />步数<small className="ml-auto text-[11px] text-stone-400">日均 {rangeAvg.steps !== null ? fmt(Math.round(rangeAvg.steps)) : '—'}</small></p>
            <Bars points={points} pick={p => p.steps} color="bg-rose-300" today={today} />
          </div>
          <div>
            <p className="mb-2 flex items-baseline text-xs text-stone-500"><Moon size={13} className="mr-1 self-center text-accent-400" />睡眠<small className="ml-auto text-[11px] text-stone-400">平均 {durationText(rangeAvg.sleep)}</small></p>
            <Bars points={points} pick={p => p.sleep} color="bg-accent-300" today={today} />
          </div>
          <div>
            <p className="mb-2 flex items-baseline text-xs text-stone-500"><Heartbeat size={13} className="mr-1 self-center text-rose-400" />平均心率<small className="ml-auto text-[11px] text-stone-400">{rangeAvg.heart !== null ? `${rangeAvg.heart.toFixed(0)} 次/分` : '—'}</small></p>
            <Bars points={points} pick={p => p.heart} color="bg-rose-200" fromMin today={today} />
          </div>
        </div>
        <p className="mt-4 text-[11px] leading-5 text-stone-400">灰色短条是那天没同步到。心率是每天同步时近3天的平均，睡眠算在醒来那天。手机最多存35天。</p>
      </Card>

      <p className="mx-6 mt-6 text-center text-[11px] leading-5 text-stone-300">手环数据只适合看日常趋势，不是医疗诊断；身体明显不舒服别等手环，直接去看医生。</p>
    </div>
  );
};
export default HealthBand;
