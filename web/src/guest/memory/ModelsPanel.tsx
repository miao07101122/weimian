/**
 * 游客版记忆页 ·「模型」：记忆服务的网关模型清单和各项任务用哪个模型（对齐服务端 /memory/models）。
 *
 * 游客模式全部是本机模拟：
 * - 「拉取模型」只校验地址和 key，返回本地示例模型名，不连任何真实渠道；
 * - key 只存在这台设备的浏览器里，界面只显示打码形式，导出和备份都不带 key；
 * - 这里配的是记忆服务的模型清单 / 任务模型（真实部署在服务器上，对应 models.json 和 task-models.json），
 *   和「服务器设置 → 模型接入」（游客聊天时浏览器直连访客自己的模型，BYOK）不是一回事。
 */
import React, { useMemo, useState } from 'react';
import { Trash } from '@phosphor-icons/react';
import {
  addModels, demoFetchModels, effectiveModel, maskSecret, OFF, removeModel, setTaskModel, TASKS,
  type MemoryExtra, type Protocol, type TaskSlot,
} from '../memoryExtra';
import { Btn, Card, Chip, DemoNote, Field, Head, inputCls, SubHead, useAction, useExtra } from '../memoryUi';

const PROTOCOLS: Array<[Protocol, string]> = [['anthropic', 'Claude 格式（/v1/messages）'], ['openai', '通用格式（/v1/chat/completions）']];
const hostOf = (base: string) => { try { return new URL(base).hostname; } catch { return base; } };
/** 不选时实际用哪个（把这一项当成没选再算一遍）。 */
const defaultFor = (slot: TaskSlot, d: MemoryExtra) => effectiveModel(slot, { ...d, tasks: { ...d.tasks, [slot]: '' } });

const TaskSelect: React.FC<{ slot: TaskSlot; label: string; note: string; d: MemoryExtra; onPick: (slot: TaskSlot, v: string) => void }> = ({ slot, label, note, d, onPick }) => {
  const def = defaultFor(slot, d);
  const isFallback = slot === 'fallback';
  const defaultOff = TASKS.find(t => t.task === slot)?.defaultOff;
  const followLabel = isFallback ? '不用备用（默认）' : defaultOff ? '跟默认（这项默认停用）' : def ? `跟默认（${def}）` : '跟默认（没配）';
  return (
    <Field label={label} hint={note}>
      <select aria-label={`${label}用的模型`} value={d.tasks[slot] || ''} onChange={e => onPick(slot, e.target.value)} className={inputCls}>
        <option value="">{followLabel}</option>
        <option value={OFF}>{isFallback ? '不用备用' : '停用'}</option>
        {d.models.map(m => <option key={m.name} value={m.name}>{m.name}</option>)}
      </select>
    </Field>
  );
};

export const ModelsPanel: React.FC = () => {
  const d = useExtra();
  const { run, busy } = useAction();
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [protocol, setProtocol] = useState<Protocol>('anthropic');
  const [fetched, setFetched] = useState<{ names: string[]; have: string[] } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [manual, setManual] = useState('');
  const [alias, setAlias] = useState('');
  const [formError, setFormError] = useState('');

  const chosen = useMemo(() => [...new Set([...picked, ...manual.split(/[,，]/).map(s => s.trim()).filter(Boolean)])], [picked, manual]);

  const pick = (slot: TaskSlot, v: string) => void run(() => setTaskModel(slot, v), '已保存，下一次调用就用新的');
  const fetchList = () => {
    setFormError('');
    try {
      const r = demoFetchModels(baseUrl, apiKey);
      setFetched(r);
      setPicked([]);
    } catch (e) {
      setFetched(null);
      setFormError(e instanceof Error ? e.message : '拉不到模型列表');
    }
  };
  const add = () => {
    setFormError('');
    void run(() => {
      try {
        const added = addModels({ base_url: baseUrl, api_key: apiKey, protocol, names: chosen, alias });
        if (!added.length) throw new Error('选的模型都已经在清单里了');
        setFetched(null); setPicked([]); setManual(''); setAlias(''); setApiKey('');
      } catch (e) {
        setFormError(e instanceof Error ? e.message : '没加上');
        throw e;
      }
    }, '加好了，上面的任务里就能选到');
  };
  const remove = (name: string) => {
    if (!window.confirm(`从清单里删掉「${name}」？`)) return;
    void run(() => removeModel(name), '已删除');
  };

  return (
    <div>
      <Head title="模型" note="这里列的是记忆服务能用的模型，以及聊天、后台整理、认知、防撤退等各项用哪个。想加新渠道：填地址和 key，点「拉取模型」，勾上要的再点「添加」。" />
      <DemoNote>
        游客模式：这一页是本机模拟的网关设置，存在这台设备的浏览器里，刷新还在。「拉取模型」返回的是演示用的示例模型名，不会连接你填的渠道；key 只存本机、只显示打码形式，不进导出和备份。
        它和「服务器设置 → 模型接入」不同：那里填的是游客聊天时浏览器直连的你自己的模型（BYOK）；这里对应真实部署里服务器上的模型清单和任务模型。
      </DemoNote>

      <SubHead>后台各项用哪个模型</SubHead>
      <Card label="任务模型" className="space-y-3">
        <p className="text-[11px] text-stone-500">选了马上生效（下一次调用就用新的）。「停用」就是这项不跑、不花钱。</p>
        {TASKS.map(t => <TaskSelect key={t.task} slot={t.task} label={t.label} note={t.note} d={d} onPick={pick} />)}
        <TaskSelect slot="fallback" label="备用模型" note="上面哪项的模型调用失败，就换它再试一次" d={d} onPick={pick} />
      </Card>

      <SubHead>加一个渠道</SubHead>
      <Card label="加一个渠道" className="space-y-3">
        <Field label="地址" hint="渠道给的接口地址，一般以 /v1 结尾">
          <input aria-label="渠道地址" value={baseUrl} onChange={e => setBaseUrl(e.target.value)} inputMode="url" autoComplete="off" placeholder="https://api.example.com/v1" className={inputCls} />
        </Field>
        <Field label="key" hint="只存在这台设备">
          <input aria-label="渠道 key" type="password" value={apiKey} onChange={e => setApiKey(e.target.value)} autoComplete="off" placeholder="sk-…" className={inputCls} />
        </Field>
        <Field label="格式" hint="Claude 格式才有提示缓存；不确定就先试第一个">
          <select aria-label="渠道协议" value={protocol} onChange={e => setProtocol(e.target.value as Protocol)} className={inputCls}>
            {PROTOCOLS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </Field>
        <div className="flex justify-end"><Btn onClick={fetchList} disabled={busy}>拉取模型（演示）</Btn></div>
        {fetched && (
          <fieldset className="rounded-xl bg-stone-50 p-3" aria-label="拉到的模型">
            <legend className="text-[11px] text-stone-500">拉到 {fetched.names.length} 个（演示数据，不是你填的渠道返回的）</legend>
            <div className="mt-1 grid gap-1 sm:grid-cols-2">
              {fetched.names.map(n => {
                const have = fetched.have.includes(n);
                return (
                  <label key={n} className={`flex items-center gap-2 text-xs ${have ? 'text-stone-400' : ''}`}>
                    <input type="checkbox" aria-label={`选择 ${n}`} checked={picked.includes(n)}
                      onChange={e => setPicked(p => (e.target.checked ? [...p, n] : p.filter(x => x !== n)))} />
                    {n}{have && <small>（清单里已有）</small>}
                  </label>
                );
              })}
            </div>
          </fieldset>
        )}
        <Field label="拉不到的话手动填模型名" hint="多个用逗号隔开">
          <input aria-label="手动填模型名" value={manual} onChange={e => setManual(e.target.value)} autoComplete="off" placeholder="demo-chat-large" className={inputCls} />
        </Field>
        <Field label="自定义名称" hint="可不填。只选一个时它就是名字；选多个时接在每个模型名后面">
          <input aria-label="自定义名称" value={alias} onChange={e => setAlias(e.target.value)} maxLength={60} autoComplete="off" placeholder="比如：备用线路" className={inputCls} />
        </Field>
        {formError && <p role="alert" className="text-xs text-rose-600">{formError}</p>}
        <div className="flex items-center justify-end gap-2">
          <span className="text-[11px] text-stone-400">已选 {chosen.length} 个</span>
          <Btn variant="main" disabled={busy || !chosen.length} onClick={add}>添加</Btn>
        </div>
      </Card>

      <SubHead>现在能用的 · {d.models.length} 个</SubHead>
      <ul className="space-y-2" aria-label="模型清单">
        {d.models.map(m => {
          const users = TASKS.filter(t => effectiveModel(t.task, d) === m.name).map(t => t.label);
          if (effectiveModel('fallback', d) === m.name) users.push('备用模型');
          return (
            <li key={m.name}><Card>
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium">{m.name}</div>
                  <div className="text-[10px] text-stone-400">{hostOf(m.base_url)}{m.model !== m.name ? ` · 实际模型 ${m.model}` : ''}</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    <Chip tone="violet">{m.protocol === 'anthropic' ? 'Claude 格式' : '通用格式'}</Chip>
                    {m.prompt_cache === 'explicit' && <Chip tone="green">缓存</Chip>}
                    {m.custom ? <Chip tone="amber">自己加的</Chip> : <Chip>示例清单</Chip>}
                    {m.api_key ? <Chip>key {maskSecret(m.api_key)}</Chip> : m.api_key_env ? <Chip>key 走环境变量 {m.api_key_env}</Chip> : null}
                  </div>
                  {!!users.length && <p className="mt-1 text-[10px] text-stone-500">正在用：{users.join('、')}</p>}
                </div>
                <button type="button" aria-label={`删除模型 ${m.name}`} disabled={busy} onClick={() => remove(m.name)}
                  className="rounded-full bg-stone-100 p-2 text-rose-600 disabled:opacity-50"><Trash size={15} /></button>
              </div>
            </Card></li>
          );
        })}
      </ul>
    </div>
  );
};

export default ModelsPanel;
