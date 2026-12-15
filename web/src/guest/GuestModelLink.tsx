/**
 * 游客模式：「模型接入」配置面板（全部可选）。
 *
 * - 不填：聊天走浏览器本地的示例回复（会标注是演示回复）。
 * - 填了：浏览器直接请求访客自己配置的接口，不经过任何中间服务器。
 * - 密钥只存在访客浏览器的 localStorage，保存后只显示打码形式，可一键清除。
 */
import React, { useEffect, useState } from 'react';
import { CheckCircle, Eye, EyeSlash, LockKey, PlugsConnected, Trash, WarningCircle } from '@phosphor-icons/react';
import {
  clearModelLink, describeModelLinkError, endpointOf, loadModelLink, maskKey, MODEL_LINK_KINDS,
  normalizeConfig, onModelLinkChange, saveModelLink, testModelLink,
  type ModelLinkConfig, type ModelLinkKind,
} from './modelLink';

const input = 'w-full rounded-xl bg-stone-100 px-3 py-2.5 text-sm outline-none focus:ring-2 focus:ring-accent-300';

type Note = { tone: 'ok' | 'error' | 'info'; text: string } | null;

const Field: React.FC<{ label: string; hint?: string; children: React.ReactNode }> = ({ label, hint, children }) => (
  <label className="block">
    <span className="mb-1 block text-xs text-stone-500">{label}</span>
    {children}
    {hint && <span className="mt-1 block text-[11px] leading-4 text-stone-400">{hint}</span>}
  </label>
);

export const GuestModelLink: React.FC = () => {
  const [saved, setSaved] = useState<ModelLinkConfig | null>(() => loadModelLink());
  const [kind, setKind] = useState<ModelLinkKind>(saved?.kind ?? 'openai');
  const [baseUrl, setBaseUrl] = useState(saved?.baseUrl ?? '');
  const [model, setModel] = useState(saved?.model ?? '');
  // 已保存的密钥不回填到输入框，只显示打码；留空表示沿用已保存的密钥
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [busy, setBusy] = useState<'test' | 'save' | null>(null);
  const [note, setNote] = useState<Note>(null);

  useEffect(() => onModelLinkChange(() => setSaved(loadModelLink())), []);

  const kindInfo = MODEL_LINK_KINDS.find(k => k.id === kind)!;
  const draft = (): ModelLinkConfig => ({ kind, baseUrl, model, apiKey: apiKey.trim() || saved?.apiKey || '' });

  let preview = '';
  try { if (baseUrl.trim()) preview = endpointOf({ kind, baseUrl }); } catch { preview = ''; }

  const test = async () => {
    if (busy) return;
    const config = draft();
    try { normalizeConfig(config); } catch (error) { setNote({ tone: 'error', text: describeModelLinkError(error, config) }); return; }
    setBusy('test');
    setNote({ tone: 'info', text: '正在从浏览器直接连接你填的接口…' });
    try {
      const result = await testModelLink(config);
      setNote({ tone: 'ok', text: `连接成功（${result.ms} 毫秒）。模型回复：「${result.sample || '（空）'}」。记得点「保存到本机」。` });
    } catch (error) {
      setNote({ tone: 'error', text: describeModelLinkError(error, config) });
    } finally {
      setBusy(null);
    }
  };

  const save = () => {
    if (busy) return;
    const config = draft();
    setBusy('save');
    try {
      const next = saveModelLink(config);
      setBaseUrl(next.baseUrl);
      setModel(next.model);
      setApiKey('');
      setShowKey(false);
      setNote({ tone: 'ok', text: '已保存到这台设备的浏览器。之后聊天会直接请求你配置的模型。' });
    } catch (error) {
      setNote({ tone: 'error', text: describeModelLinkError(error, config) });
    } finally {
      setBusy(null);
    }
  };

  const clear = () => {
    if (!window.confirm('清除模型接入配置？密钥会从这台设备的浏览器里删掉，聊天回到本地示例回复。')) return;
    clearModelLink();
    setBaseUrl('');
    setModel('');
    setApiKey('');
    setKind('openai');
    setNote({ tone: 'info', text: '已清除。聊天回到本地示例回复。' });
  };

  const noteClass = note?.tone === 'ok'
    ? 'bg-emerald-50 text-emerald-800'
    : note?.tone === 'error' ? 'bg-rose-50 text-rose-700' : 'bg-stone-100 text-stone-600';

  return (
    <section aria-label="模型接入" className="space-y-4 rounded-2xl bg-white p-4 shadow-sm">
      <div className="flex items-start gap-2">
        <PlugsConnected size={20} className="mt-0.5 shrink-0 text-accent-600" />
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">模型接入（可选）</h2>
          <p className="mt-1 text-xs leading-5 text-stone-500">
            填上你自己的模型接口，聊天和记忆整理就会用真实模型。不填也能用，聊天会用浏览器本地生成的演示回复。
          </p>
        </div>
        <span className={`shrink-0 rounded-full px-2 py-1 text-[10px] ${saved ? 'bg-emerald-50 text-emerald-700' : 'bg-stone-100 text-stone-500'}`}>
          {saved ? '已接入' : '演示回复'}
        </span>
      </div>

      <div className="flex gap-2 rounded-xl bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">
        <LockKey size={16} className="mt-0.5 shrink-0" />
        <span>
          密钥只保存在这台设备的浏览器里（localStorage），不会上传到任何服务器，不会写进导出数据，也不会出现在日志里。
          请求由浏览器直接发给你填的接口。在公共电脑上用完记得点「清除」。
        </span>
      </div>

      <Field label="接口类型" hint={kindInfo.hint}>
        <select className={input} value={kind} onChange={e => setKind(e.target.value as ModelLinkKind)}>
          {MODEL_LINK_KINDS.map(k => <option key={k.id} value={k.id}>{k.label}</option>)}
        </select>
      </Field>

      <Field label="Base URL" hint={preview ? `实际请求地址：${preview}` : '填你使用的模型服务提供的接口地址，必须是 https://（本机 localhost 除外）。'}>
        <input
          className={input} value={baseUrl} onChange={e => setBaseUrl(e.target.value)}
          placeholder="https://你的接口地址/v1" inputMode="url" autoComplete="off" spellCheck={false}
        />
      </Field>

      <Field label="API Key" hint={saved ? `已保存：${maskKey(saved.apiKey)}。留空表示继续用这个密钥，填新的会替换。` : '在你使用的模型服务后台创建的密钥。'}>
        <div className="flex gap-2">
          <input
            className={input} type={showKey ? 'text' : 'password'} value={apiKey} onChange={e => setApiKey(e.target.value)}
            placeholder={saved ? maskKey(saved.apiKey) : '粘贴你的 API Key'}
            autoComplete="off" spellCheck={false} name="weimian-guest-model-key"
          />
          <button
            type="button" onClick={() => setShowKey(v => !v)} disabled={!apiKey}
            aria-label={showKey ? '隐藏输入的密钥' : '显示输入的密钥'}
            className="shrink-0 rounded-xl bg-stone-100 px-3 text-stone-500 disabled:opacity-35"
          >
            {showKey ? <EyeSlash size={16} /> : <Eye size={16} />}
          </button>
        </div>
      </Field>

      <Field label="模型名" hint="按你使用的服务里的模型 ID 原样填写。">
        <input className={input} value={model} onChange={e => setModel(e.target.value)} placeholder="模型 ID" autoComplete="off" spellCheck={false} />
      </Field>

      {note && (
        <p role={note.tone === 'error' ? 'alert' : 'status'} className={`flex gap-2 rounded-xl p-3 text-xs leading-5 ${noteClass}`}>
          {note.tone === 'ok' ? <CheckCircle size={16} className="mt-0.5 shrink-0" /> : note.tone === 'error' ? <WarningCircle size={16} className="mt-0.5 shrink-0" /> : null}
          <span className="min-w-0 break-words">{note.text}</span>
        </p>
      )}

      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={() => void test()} disabled={Boolean(busy)} className="rounded-xl bg-stone-100 py-2.5 text-sm disabled:opacity-35">
          {busy === 'test' ? '正在测试…' : '测试连接'}
        </button>
        <button type="button" onClick={save} disabled={Boolean(busy)} className="rounded-xl bg-stone-900 py-2.5 text-sm font-semibold text-white disabled:opacity-35">
          保存到本机
        </button>
      </div>
      {saved && (
        <button type="button" onClick={clear} className="flex w-full items-center justify-center gap-1 rounded-xl bg-rose-50 py-2.5 text-sm text-rose-600">
          <Trash size={15} />清除模型接入（删掉本机保存的密钥）
        </button>
      )}

      <details className="rounded-xl bg-stone-50 p-3 text-[11px] leading-5 text-stone-500">
        <summary className="cursor-pointer text-stone-600">连不上？</summary>
        <ul className="mt-2 list-disc space-y-1 pl-4">
          <li>有些接口只允许服务器调用，不允许网页直接跨域访问（CORS），浏览器会直接拦下请求。这种情况需要换一个支持浏览器直连的接口地址。</li>
          <li>Anthropic 接口会自动带上浏览器直连需要的请求头，不用手动设置。</li>
          <li>报 401/403 通常是密钥不对或接口类型选错了；报 404 通常是 Base URL 或模型名不对。</li>
        </ul>
      </details>
    </section>
  );
};

export default GuestModelLink;
