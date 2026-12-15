import React, { useState } from 'react';
import { WeimianBackend, type WeimianServerSettings } from '../lib/weimianBackend';
import { useShell } from '../shell/ShellContext';

const input = 'w-full rounded-xl bg-stone-100 px-3 py-2.5 text-sm outline-none focus:ring-2 focus:ring-accent-300';
const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => <label className="block"><span className="mb-1 block text-xs text-stone-500">{label}</span>{children}</label>;

export const WeimianModelProviders: React.FC<{settings: WeimianServerSettings; onChange: (value: WeimianServerSettings) => void; onMessage: (value: string) => void; busy: boolean; setBusy: (value: boolean) => void}> = ({ settings: s, onChange, onMessage, busy, setBusy }) => {
  const { names } = useShell();
  const [visionModels, setVisionModels] = useState<string[]>([]);
  const [imageModels, setImageModels] = useState<string[]>([]);
  const [codeModels, setCodeModels] = useState<string[]>([]);
  const [fallbackModels, setFallbackModels] = useState<string[]>([]);
  const loadModels = async (kind: 'vision' | 'image' | 'code' | 'code_fallback') => {
    setBusy(true);
    try {
      const base_url = kind === 'vision' ? s.vision_base_url : kind === 'image' ? s.image_generation_base_url : kind === 'code_fallback' ? s.code_assistant_fallback_base_url : s.code_assistant_base_url;
      const api_key = kind === 'vision' ? s.vision_api_key : kind === 'image' ? s.image_generation_api_key : kind === 'code_fallback' ? s.code_assistant_fallback_api_key : s.code_assistant_api_key;
      const result = await WeimianBackend.providerModels({ kind, base_url, api_key: api_key || null, protocol: kind === 'code' ? s.code_assistant_protocol || 'auto' : 'auto' });
      if (kind === 'vision') { setVisionModels(result.items); if (!s.vision_model && result.items[0]) onChange({ ...s, vision_model: result.items[0] }); }
      else if (kind === 'image') { setImageModels(result.items); if (!s.image_generation_model && result.items[0]) onChange({ ...s, image_generation_model: result.items[0] }); }
      else if (kind === 'code_fallback') { setFallbackModels(result.items); if (!s.code_assistant_fallback_model && result.items[0]) onChange({ ...s, code_assistant_fallback_model: result.items[0] }); }
      else { setCodeModels(result.items); if (!s.code_assistant_model && result.items[0]) onChange({ ...s, code_assistant_model: result.items[0] }); }
      onMessage(`拉取到 ${result.items.length} 个${kind === 'vision' ? '视觉' : kind === 'image' ? '生图' : '代码助手'}模型`);
    } catch (error) { onMessage(error instanceof Error ? error.message : String(error)); }
    finally { setBusy(false); }
  };
  return <section className="space-y-5 rounded-2xl bg-white p-4 shadow-sm">
    <div className="space-y-3"><h2 className="text-sm font-semibold">视觉模型</h2>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={s.vision_enabled} onChange={e => onChange({ ...s, vision_enabled: e.target.checked })}/>启用看图</label>
      <Field label="Base URL"><input className={input} value={s.vision_base_url || ''} onChange={e => onChange({ ...s, vision_base_url: e.target.value })} placeholder="https://api.example.com/v1"/></Field>
      <Field label="API Key"><input type="password" className={input} value={s.vision_api_key || ''} onChange={e => onChange({ ...s, vision_api_key: e.target.value })} placeholder={s.vision_api_key_configured ? '已配置；留空保持' : '填写密钥'}/></Field>
      <button type="button" disabled={busy || !s.vision_base_url} onClick={() => void loadModels('vision')} className="w-full rounded-xl bg-accent-100 py-2.5 text-xs font-semibold text-accent-700 disabled:opacity-40">拉取视觉模型</button>
      <Field label="视觉模型"><select className={input} value={s.vision_model || ''} onChange={e => onChange({ ...s, vision_model: e.target.value })}><option value="">请选择</option>{[...new Set([s.vision_model, ...visionModels].filter(Boolean))].map(model => <option key={model}>{model}</option>)}</select></Field>
      <button type="button" disabled={busy || !s.vision_model} onClick={async () => { setBusy(true); try { const result = await WeimianBackend.testVision({ model: s.vision_model, base_url: s.vision_base_url, api_key: s.vision_api_key || null }); onMessage(`视觉模型可用：${result.result}`); } catch (error) { onMessage(error instanceof Error ? error.message : String(error)); } finally { setBusy(false); } }} className="text-xs text-accent-600">测试视觉模型</button>
    </div>
    <div className="space-y-3 border-t pt-4"><h2 className="text-sm font-semibold">代码助手</h2>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={Boolean(s.code_assistant_enabled)} onChange={e => onChange({ ...s, code_assistant_enabled: e.target.checked })}/>启用代码助手</label>
      <p className="text-xs text-stone-500">{names.companion}可调用代码助手在隔离工作区读写和测试代码。主线路失败或未配置时使用 GPT 备用（可单独配置，或使用网关已有 GPT）；每次生成请求（含失败和回退）都计入每日预算。</p>
      <Field label="API 地址"><input className={input} value={s.code_assistant_base_url || ''} onChange={e => onChange({ ...s, code_assistant_base_url: e.target.value })} placeholder="https://api.anthropic.com/v1 或兼容地址"/></Field>
      <Field label="API Key"><input type="password" className={input} value={s.code_assistant_api_key || ''} onChange={e => onChange({ ...s, code_assistant_api_key: e.target.value })} placeholder={s.code_assistant_api_key_configured ? '已配置；留空保持' : '填写密钥'}/></Field>
      <button type="button" disabled={busy || !s.code_assistant_base_url} onClick={() => void loadModels('code')} className="w-full rounded-xl bg-sky-100 py-2.5 text-xs font-semibold text-sky-700 disabled:opacity-40">拉取代码模型</button>
      <Field label="API 协议"><select className={input} value={s.code_assistant_protocol || 'auto'} onChange={e => onChange({ ...s, code_assistant_protocol: e.target.value })}><option value="auto">自动（官方 Anthropic / 兼容 OpenAI）</option><option value="anthropic">Anthropic Messages</option><option value="openai">OpenAI 兼容</option></select></Field>
      <Field label="GPT 备用 API 地址（OpenAI 兼容）"><input className={input} value={s.code_assistant_fallback_base_url || ''} onChange={e => onChange({ ...s, code_assistant_fallback_base_url: e.target.value })} placeholder="https://api.openai.com/v1 或兼容地址；留空用网关"/></Field>
      <Field label="GPT 备用 API Key"><input type="password" className={input} value={s.code_assistant_fallback_api_key || ''} onChange={e => onChange({ ...s, code_assistant_fallback_api_key: e.target.value })} placeholder={s.code_assistant_fallback_api_key_configured ? '已配置；留空保持' : '填写备用密钥'}/></Field>
      <button type="button" disabled={busy || !s.code_assistant_fallback_base_url} onClick={() => void loadModels('code_fallback')} className="w-full rounded-xl bg-sky-100 py-2.5 text-xs font-semibold text-sky-700 disabled:opacity-40">拉取 GPT 备用模型</button>
      <Field label="GPT 备用模型"><input list="code-assistant-gpt-models" className={input} value={s.code_assistant_fallback_model || ''} onChange={e => onChange({ ...s, code_assistant_fallback_model: e.target.value })} placeholder="填写 gpt 开头的模型；无独立配置时使用网关别名"/><datalist id="code-assistant-gpt-models">{fallbackModels.filter(m => /^gpt[-\d]/i.test(m)).map(model => <option key={model} value={model}/>)}</datalist></Field>
      <Field label="代码模型"><select className={input} value={s.code_assistant_model || ''} onChange={e => onChange({ ...s, code_assistant_model: e.target.value })}><option value="">请选择</option>{[...new Set([s.code_assistant_model, ...codeModels].filter(Boolean))].map(model => <option key={model}>{model}</option>)}</select></Field>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={s.code_assistant_prefer_claude !== false} onChange={e => onChange({ ...s, code_assistant_prefer_claude: e.target.checked })}/>优先 Claude</label>
      <p className="text-xs text-stone-500">今日已用 {s.code_assistant_requests_today ?? 0} 次；上限为 0 时停止所有主备调用。实际金额以服务商账单为准。</p>
      <Field label="每日生成请求上限（次）"><input className={input} type="number" min="0" value={s.code_assistant_daily_budget ?? 20} onChange={e => onChange({ ...s, code_assistant_daily_budget: +e.target.value })}/></Field>
    </div>
    <div className="space-y-3 border-t pt-4"><h2 className="text-sm font-semibold">图片生成</h2>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={Boolean(s.image_generation_enabled)} onChange={e => onChange({ ...s, image_generation_enabled: e.target.checked })}/>允许{names.companion}生成图片</label>
      <Field label="Base URL"><input className={input} value={s.image_generation_base_url || ''} onChange={e => onChange({ ...s, image_generation_base_url: e.target.value })} placeholder="填写你的生图服务 /v1 地址"/></Field>
      <Field label="API Key"><input type="password" className={input} value={s.image_generation_api_key || ''} onChange={e => onChange({ ...s, image_generation_api_key: e.target.value })} placeholder={s.image_generation_api_key_configured ? '已配置；留空保持' : '填写密钥'}/></Field>
      <button type="button" disabled={busy || !s.image_generation_base_url} onClick={() => void loadModels('image')} className="w-full rounded-xl bg-rose-100 py-2.5 text-xs font-semibold text-rose-700 disabled:opacity-40">拉取生图模型</button>
      <Field label="生图模型"><select className={input} value={s.image_generation_model || ''} onChange={e => onChange({ ...s, image_generation_model: e.target.value })}><option value="">请选择</option>{[...new Set([s.image_generation_model, ...imageModels].filter(Boolean))].map(model => <option key={model}>{model}</option>)}</select></Field>
    </div>
  </section>;
};
