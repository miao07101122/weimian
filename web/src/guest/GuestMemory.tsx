/**
 * 游客模式的记忆页：真后端的记忆管理页是服务端渲染的（/memory/），静态部署时没有。
 * 这里用浏览器本地数据做一个完整的可操作版，标签结构和服务端 /memory/ 对齐：
 * 记忆（记忆 / 日期线 / 成长 / 导出导入 / 备份）、随身、线索、认知、待处理（记忆稿 / 整理）、
 * 召回检查（召回 / 没想起 / 回头想）、重复、模型（8 组）。
 * 所有数据只存在这台设备的浏览器里（IndexedDB / localStorage），刷新保留。
 */
import React, { useState } from 'react';
import { ArrowLeft, ArrowCounterClockwise } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';
import { resetAllMemoryDemo } from './memoryExtra';
import { useExtra, useGuestMemories } from './memoryUi';
import { MemoryListPanel } from './memory/MemoryListPanel';
import { BackupsPanel, ExportImportPanel, GrowthPanel, TimelinePanel } from './memory/MemoryMorePanels';
import { CarryPanel, DuplicatesPanel, PortraitsPanel, ThreadsPanel } from './memory/MemoryAroundPanels';
import { DraftsPanel, OrganizePanel } from './memory/DraftsPanels';
import { RecallPanel, ReflectPanel, UnusedPanel } from './memory/RecallPanels';
import { ModelsPanel } from './memory/ModelsPanel';

export type PageKey =
  | 'memory' | 'timeline' | 'growth' | 'backup' | 'backups'
  | 'carry' | 'threads' | 'portraits'
  | 'drafts' | 'organize'
  | 'recall' | 'unused' | 'reflect'
  | 'duplicates' | 'models';

/** 和服务端 web/render.py 的 TABS 一一对应。 */
export const MEMORY_TABS: Array<{ key: PageKey; label: string; members: Array<[PageKey, string]> }> = [
  { key: 'memory', label: '记忆', members: [['memory', '记忆'], ['timeline', '日期线'], ['growth', '成长'], ['backup', '导出导入'], ['backups', '备份']] },
  { key: 'carry', label: '随身', members: [] },
  { key: 'threads', label: '线索', members: [] },
  { key: 'portraits', label: '认知', members: [] },
  { key: 'drafts', label: '待处理', members: [['drafts', '记忆稿'], ['organize', '整理']] },
  { key: 'recall', label: '召回检查', members: [['recall', '召回'], ['unused', '没想起'], ['reflect', '回头想']] },
  { key: 'duplicates', label: '重复', members: [] },
  { key: 'models', label: '模型', members: [] },
];

const PANELS: Record<PageKey, React.FC> = {
  memory: MemoryListPanel, timeline: TimelinePanel, growth: GrowthPanel, backup: ExportImportPanel, backups: BackupsPanel,
  carry: CarryPanel, threads: ThreadsPanel, portraits: PortraitsPanel,
  drafts: DraftsPanel, organize: OrganizePanel,
  recall: RecallPanel, unused: UnusedPanel, reflect: ReflectPanel,
  duplicates: DuplicatesPanel, models: ModelsPanel,
};

const GuestMemory: React.FC = () => {
  const { closeApp, addToast } = useShell();
  const extra = useExtra();
  const [memories] = useGuestMemories();
  const [active, setActive] = useState<PageKey>('memory');
  const [resetKey, setResetKey] = useState(0);

  const ids = new Set(memories.map(m => m.id));
  const badges: Partial<Record<PageKey, number>> = {
    drafts: extra.drafts.filter(d => d.status === 'pending').length,
    duplicates: extra.duplicates.filter(p => p.status === 'open' && ids.has(p.a) && ids.has(p.b)).length,
  };
  const group = MEMORY_TABS.find(t => (t.members.length ? t.members.some(([k]) => k === active) : t.key === active))!;
  const Panel = PANELS[active];

  const reset = async () => {
    if (!window.confirm('重置示例数据？你在游客模式里的所有聊天、记忆、计划、学习记录，以及记忆页的模型、备份等都会被清掉，换回一份新的示例数据。')) return;
    await resetAllMemoryDemo();
    setResetKey(k => k + 1);
    addToast('已重置示例数据', 'success');
  };

  return (
    <div className="h-full flex flex-col bg-page text-stone-800">
      <header className="shrink-0 border-b border-stone-200 bg-white/90 px-3 pb-2 pt-9 backdrop-blur-xl">
        <div className="flex items-center gap-3">
          <button onClick={closeApp} aria-label="返回" className="p-2 rounded-full bg-stone-100"><ArrowLeft size={21} /></button>
          <div className="min-w-0 flex-1"><div className="font-semibold">记忆</div><div className="text-[10px] text-stone-500">游客模式 · 只存在这台设备的浏览器里</div></div>
          <button onClick={() => void reset()} className="flex items-center gap-1 rounded-full bg-stone-100 px-3 py-2 text-xs"><ArrowCounterClockwise size={14} />重置示例数据</button>
        </div>
        <nav aria-label="记忆页" className="mt-2 flex gap-1 overflow-x-auto text-xs">
          {MEMORY_TABS.map(t => {
            const keys = t.members.length ? t.members.map(([k]) => k) : [t.key];
            const count = keys.reduce((n, k) => n + (badges[k] || 0), 0);
            const on = t === group;
            return (
              <button key={t.key} type="button" onClick={() => setActive(t.key)} aria-current={on ? 'page' : undefined}
                className={`shrink-0 rounded-full px-3 py-1.5 ${on ? 'bg-stone-800 text-white' : 'bg-stone-100 text-stone-700'}`}>
                {t.label}{count ? <b className="ml-1 rounded-full bg-rose-500 px-1.5 text-[10px] text-white">{count}</b> : null}
              </button>
            );
          })}
        </nav>
        {!!group.members.length && (
          <nav aria-label={`${group.label}里切换`} className="mt-1.5 flex gap-1 overflow-x-auto text-[11px]">
            {group.members.map(([k, label]) => (
              <button key={k} type="button" onClick={() => setActive(k)} aria-current={k === active ? 'page' : undefined}
                className={`shrink-0 rounded-lg px-2.5 py-1 ${k === active ? 'bg-white font-medium shadow-sm' : 'text-stone-500'}`}>
                {label}{badges[k] ? ` · ${badges[k]}` : ''}
              </button>
            ))}
          </nav>
        )}
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto p-4 pb-12">
        <Panel key={`${active}-${resetKey}`} />
      </main>
    </div>
  );
};

export default GuestMemory;
