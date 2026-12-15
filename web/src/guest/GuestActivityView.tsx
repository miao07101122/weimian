/**
 * 游客模式下活动记录里的「用量」「自由活动回放」：真后端是服务端渲染页（iframe 打开 /api/...），
 * iframe 不经过本地模拟层，静态部署时会 404，这里换成用本地活动记录渲染的简化视图。
 */
import React from 'react';
import type { WeimianActivity } from '../lib/weimianBackend';

const LABELS: Record<string, string> = { chat: '聊天', conversation: '会话', tool: '工具', autonomy: '自主活动', settings: '设置', system: '后台' };

export const GuestActivityView: React.FC<{ kind: 'usage' | 'replay'; items: WeimianActivity[] }> = ({ kind, items }) => {
  if (kind === 'usage') {
    const counts = new Map<string, number>();
    items.forEach(item => counts.set(item.kind, (counts.get(item.kind) || 0) + 1));
    return (
      <main className="min-h-0 flex-1 overflow-y-auto p-4 pb-12 space-y-3">
        <section className="rounded-2xl bg-white p-4 shadow-sm">
          <div className="text-xs text-stone-500">模型调用</div>
          <div className="mt-1 text-2xl font-semibold">0 次 · 0 token</div>
          <p className="mt-2 text-xs text-stone-500">游客模式的回复都在浏览器本地生成，没有调用任何模型，也不花钱。自己部署后端后，这里会显示真实用量。</p>
        </section>
        <section className="rounded-2xl bg-white p-4 shadow-sm">
          <div className="text-xs text-stone-500">本地活动记录 · {items.length} 条</div>
          <ul className="mt-2 space-y-1 text-sm">
            {[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([k, n]) => (
              <li key={k} className="flex justify-between"><span>{LABELS[k] || k}</span><b>{n}</b></li>
            ))}
          </ul>
        </section>
      </main>
    );
  }
  const runs = items.filter(item => item.actor === 'companion').sort((a, b) => b.created_at - a.created_at);
  return (
    <main className="min-h-0 flex-1 overflow-y-auto p-4 pb-12">
      
      <ol className="mt-4 space-y-3 border-l-2 border-amber-200 pl-4">
        {runs.map(item => (
          <li key={item.id} className="rounded-2xl bg-white p-4 shadow-sm">
            <div className="flex justify-between text-[10px] text-stone-400"><span>{LABELS[item.kind] || item.kind}</span><time>{new Date(item.created_at * 1000).toLocaleString('zh-CN')}</time></div>
            <p className="mt-2 text-sm">{item.summary}</p>
          </li>
        ))}
        {!runs.length && <li className="py-12 text-center text-sm text-stone-400">还没有记录。</li>}
      </ol>
    </main>
  );
};

export default GuestActivityView;
