import { beforeEach, describe, expect, it } from 'vitest';
import { __setGuestBackendForTests, guestState, memoryBackend, mutateGuest } from './store';
import { dayOf, nowSec, type GuestMemory } from './seed';
import {
  __resetExtraCacheForTests, addModels, approveDraft, buildExport, checkBaseUrl, createBackup, createExtraSeed,
  demoFetchModels, editMemory, effectiveModel, historyOf, importJson, loadExtra, maskSecret, mergeDuplicate,
  modelUsers, organizeByRule, rejectDraft, removeModel, restoreBackup, revertHistory, setTaskModel, simulateRecall,
  TASKS, unusedMemories, EXPORT_FORMAT,
} from './memoryExtra';

const LS_KEY = 'weimian-guest-memory-extra';
// 测试专用的假 key，不对应任何真实账号
const KEY = 'sk-test-abcdefgh-123456789';

let backend = memoryBackend();
/** 模拟刷新页面：内存缓存清空，本地存储还在。 */
const refresh = () => { __resetExtraCacheForTests(); __setGuestBackendForTests(backend); };

beforeEach(() => {
  localStorage.clear();
  backend = memoryBackend();
  __setGuestBackendForTests(backend);
  __resetExtraCacheForTests();
});

const mem = (id: string, title: string, body: string, extra: Partial<GuestMemory> = {}): GuestMemory => ({
  id, kind: 'fact', title, body, date: dayOf(nowSec()), tags: [], evidence: [], favorite: false, quiet: false, doubt: false,
  updated_at: nowSec(), ...extra,
});

describe('梦和心绪已删除', () => {
  it('示例数据和任务列表里都没有梦、心绪；防撤退还在', () => {
    const seed = createExtraSeed() as unknown as Record<string, unknown>;
    expect('dreams' in seed).toBe(false);
    const keys = TASKS.map(t => t.task as string);
    expect(keys).not.toContain('dreams');
    expect(keys).not.toContain('persona');
    expect(keys).toContain('anti_retreat');
    expect(JSON.stringify(TASKS)).not.toMatch(/梦|心绪/);
  });

  it('浏览器里存过的旧数据：读到梦和梦/心绪的任务绑定就去掉，并写回本地', () => {
    const old = { ...createExtraSeed(), dreams: [{ id: 'drm-1', body: '旧梦' }], tasks: { organize: 'demo-chat-mini', dreams: 'demo-chat-large', persona: 'off' } };
    localStorage.setItem(LS_KEY, JSON.stringify(old));
    const d = loadExtra() as unknown as Record<string, unknown>;
    expect('dreams' in d).toBe(false);
    expect(d.tasks).toEqual({ organize: 'demo-chat-mini' });
    const saved = localStorage.getItem(LS_KEY) || '';
    expect(saved).not.toContain('dreams');
    expect(saved).not.toContain('persona');
  });
});

describe('本地持久化', () => {
  it('改动刷新后还在', () => {
    rejectDraft('drf-1');
    refresh();
    expect(loadExtra().drafts.find(x => x.id === 'drf-1')?.status).toBe('rejected');
  });

  it('编辑留历史，回退也记一条', async () => {
    await editMemory('mem-1', { title: '图书馆', body: '改过的正文' });
    const [h] = historyOf('mem-1');
    expect(h.after.body).toBe('改过的正文');
    const before = h.before.body;
    await revertHistory(h.id);
    expect((await guestState()).memories.find(m => m.id === 'mem-1')?.body).toBe(before);
    expect(historyOf('mem-1')[0].note).toBe('回退到改之前');
    await editMemory('mem-1', { title: '', body: '' });          // 没变化：不留空记录
    expect(historyOf('mem-1')[0].note).toBe('回退到改之前');
  });
});

describe('待处理', () => {
  it('通过记忆稿变成记忆，处理过的不能再通过', async () => {
    const n = (await guestState()).memories.length;
    await approveDraft('drf-2');
    const s = await guestState();
    expect(s.memories.length).toBe(n + 1);
    expect(s.memories[0]).toMatchObject({ title: '怕冷', tags: ['记忆稿'], evidence: ['好冷，围巾都不够'] });
    await expect(approveDraft('drf-2')).rejects.toThrow(/处理过了/);
  });

  it('规则整理只挑明说的句子，同一句不重复收', async () => {
    await mutateGuest(s => {
      const list = (s.messages as Record<string, unknown[]>)['conv-test'] || [];
      (s.messages as Record<string, unknown[]>)['conv-test'] = [...list, { role: 'user', content: '记住我对芒果过敏' }, { role: 'user', content: '今天天气不错' }];
    });
    const first = await organizeByRule();
    expect(first.added).toBe(1);
    expect(loadExtra().drafts[0]).toMatchObject({ body: '记住我对芒果过敏', status: 'pending', source: '规则整理' });
    const second = await organizeByRule();
    expect(second.added).toBe(0);
    expect(second.skipped).toBeGreaterThanOrEqual(1);
  });
});

describe('重复', () => {
  it('合并后留一条、原话和标签并起来', async () => {
    const pair = loadExtra().duplicates[0];
    await mergeDuplicate(pair.id);
    const s = await guestState();
    expect(s.memories.some(m => m.id === pair.b)).toBe(false);
    expect(s.memories.some(m => m.id === pair.a)).toBe(true);
    expect(loadExtra().duplicates[0].status).toBe('merged');
    await expect(mergeDuplicate(pair.id)).rejects.toThrow(/处理过了/);
  });
});

describe('召回模拟', () => {
  const memories = [
    mem('a', '吃饭偏好', '喜欢米线'),
    mem('b', '口味', '喜欢米线', { quiet: true }),
    mem('c', '记错的', '喜欢米线', { doubt: true }),
    mem('d', '便利贴', '明天交作业', { kind: 'carry' }),
  ];
  it('闲聊、空话不查', () => {
    expect(simulateRecall('嗯嗯', memories).status).toBe('skipped');
    expect(() => simulateRecall('  ', memories)).toThrow(/先写一句话/);
  });
  it('带了、别主动想起、不准确不参与，随身照常列出', () => {
    const r = simulateRecall('想吃米线', memories, { ...loadExtra(), delivered: [] });
    expect(r.selected).toEqual(['a']);
    expect(r.candidates.find(c => c.memory_id === 'b')?.result).toBe('别主动想起');
    expect(r.candidates.some(c => c.memory_id === 'c')).toBe(false);
    expect(r.carried).toEqual(['便利贴']);
  });
  it('前几轮刚带过的不重复带', () => {
    const r = simulateRecall('想吃米线', memories, { ...loadExtra(), delivered: ['a'] });
    expect(r.selected).toEqual([]);
    expect(r.summary).toMatch(/刚带过/);
  });
  it('没想起：从没被召回过的记忆', () => {
    const ids = unusedMemories(memories, { ...loadExtra(), recall: [{ ...loadExtra().recall[0], selected: ['a'] }] }).map(m => m.id);
    expect(ids).toEqual(['b', 'c']);
  });
});

describe('模型（网关设置）', () => {
  it('key 打码、地址校验', () => {
    expect(maskSecret(KEY)).toBe('sk-••••6789');
    expect(maskSecret('short')).toBe('••••');
    expect(checkBaseUrl('https://gw.example.com/v1/')).toBe('https://gw.example.com/v1');
    expect(() => checkBaseUrl('gw.example.com')).toThrow(/http/);
  });

  it('拉取模型（模拟）标出已有的，加渠道、重名拦住', () => {
    expect(() => demoFetchModels('https://gw.example.com/v1', '')).toThrow(/key 没填/);
    const got = demoFetchModels('https://gw.example.com/v1', KEY);
    expect(got.have).toEqual(['demo-chat-large', 'demo-chat-mini']);
    expect(addModels({ base_url: 'https://gw.example.com/v1', api_key: KEY, protocol: 'openai', names: ['demo-reasoner'] })).toEqual(['demo-reasoner']);
    expect(() => addModels({ base_url: 'https://gw.example.com/v1', api_key: KEY, protocol: 'openai', names: ['demo-chat-large'] })).toThrow(/自定义名称/);
    expect(addModels({ base_url: 'https://gw.example.com/v1', api_key: KEY, protocol: 'anthropic', names: ['demo-chat-large'], alias: 'gw' })).toEqual(['gw']);
    expect(loadExtra().models.find(m => m.name === 'gw')).toMatchObject({ prompt_cache: 'explicit', custom: true });
  });

  it('任务绑定：实际用哪个、停用、默认关闭的项', () => {
    expect(effectiveModel('organize')).toBe('demo-chat-mini');
    expect(effectiveModel('portrait')).toBe('demo-chat-large');      // 没选：跟默认
    expect(effectiveModel('reflect')).toBe('');                      // 默认关闭
    setTaskModel('portrait', 'off');
    expect(effectiveModel('portrait')).toBe('');
    setTaskModel('chat', 'demo-chat-mini');
    expect(effectiveModel('anti_retreat')).toBe('demo-chat-mini');
    expect(() => setTaskModel('chat', 'nope')).toThrow(/没有这个模型/);
  });

  it('正在用的模型不能删，没人用的能删', () => {
    expect(modelUsers('demo-chat-mini')).toEqual(['后台整理']);
    expect(() => removeModel('demo-chat-mini')).toThrow(/后台整理/);
    removeModel('demo-chat-large');
    expect(loadExtra().models.map(m => m.name)).toEqual(['demo-chat-mini']);
  });
});

describe('导出导入、备份', () => {
  it('导出不带 key', async () => {
    addModels({ base_url: 'https://gw.example.com/v1', api_key: KEY, protocol: 'openai', names: ['demo-reasoner'] });
    const text = await buildExport();
    expect(text).not.toContain(KEY);
    expect(JSON.parse(text).format).toBe(EXPORT_FORMAT);
  });

  it('导入去重，格式不对给中文报错', async () => {
    const s = await guestState();
    const file = JSON.stringify({ format: EXPORT_FORMAT, memories: [s.memories[0], { id: 'new-1', title: '新的', body: '导入的一条' }, { id: 1 }] });
    expect(await importJson(file)).toEqual({ added: 1, skipped: 2 });
    await expect(importJson('{}')).rejects.toThrow(/格式标记不对/);
    await expect(importJson('not json')).rejects.toThrow(/不是有效的 JSON/);
  });

  it('备份不带 key，恢复后记忆回来、本机 key 还在', async () => {
    addModels({ base_url: 'https://gw.example.com/v1', api_key: KEY, protocol: 'openai', names: ['demo-reasoner'] });
    const n = (await guestState()).memories.length;
    const b = await createBackup('测试');
    expect(JSON.stringify(b)).not.toContain(KEY);
    await mutateGuest(s => { s.memories = []; });
    await restoreBackup(b.id);
    expect((await guestState()).memories.length).toBe(n);
    expect(loadExtra().models.find(m => m.name === 'demo-reasoner')?.api_key).toBe(KEY);
    refresh();
    expect(loadExtra().backups[0].label).toBe('测试');
  });
});
