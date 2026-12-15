import React from 'react';

export const ActivityRecord: React.FC<{content: string}> = ({content}) => {
  const lines = content.split('\n');
  const narrative: string[] = [], tools: string[] = [];
  let inTools = false;
  for (const line of lines) {
    if (/^(工具详情：|已保存的工具执行结果：|做过的事：)$/.test(line.trim())) { inTools = true; continue; }
    if (/^(下次准备：|下次定时：|中断原因：|为什么：|想法：|做了什么：)/.test(line)) inTools = false;
    (inTools ? tools : narrative).push(line);
  }
  return <section className="rounded-xl bg-amber-50 px-3 py-2 text-amber-950">
    <div className="text-xs font-semibold">自由活动</div>
    <div className="mt-2 whitespace-pre-wrap text-[11px] leading-5 text-amber-900/85">{narrative.join('\n')}</div>
    {tools.length > 0 && <details className="mt-2 border-t border-amber-200 pt-2"><summary className="cursor-pointer text-xs">工具详情 · {tools.filter(line => line.startsWith('- ')).length} 次</summary><pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all text-[10px]">{tools.join('\n')}</pre></details>}
  </section>;
};

