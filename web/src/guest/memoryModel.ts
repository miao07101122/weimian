/**
 * 游客模式：用访客自己配置的模型整理记忆（可选功能）。
 *
 * 读最近的聊天记录，请模型挑出值得长期记住的事实，去掉和已有记忆重复的，写进本地记忆（标签「模型整理」）。
 * 请求由浏览器直接发给访客配置的接口（modelLink.ts），不经过任何中间服务器；不 console 输出任何内容。
 */
import { dayOf, nowSec, type GuestMemory, type GuestState } from './seed';
import { guestState, mutateGuest, nextGuestId } from './store';
import { logActivity } from './mockApi';
import { completeChat, ModelLinkError, type ChatPrompt, type ModelLinkConfig } from './modelLink';

export type MemoryDraft = { title: string; body: string; evidence: string };
export const ORGANIZED_TAG = '模型整理';
const DEMO_NOTICE = /（游客模式：这是浏览器本地生成的示例回复，没有调用真实模型。）/g;
const MAX_LINES = 60;
const MAX_DRAFTS = 8;

/** 最近的对话（按时间排，跨对话），每行「谁：说了什么」。 */
export function recentDialogue(s: GuestState, limit = MAX_LINES): string[] {
  const user = s.profile.user_name || '用户';
  const companion = s.profile.name || '助手';
  const lines: Array<{ at: number; text: string }> = [];
  for (const conv of s.conversations) {
    if (conv.archived) continue;
    for (const m of s.messages[conv.id] || []) {
      if (m.role !== 'user' && m.role !== 'assistant') continue;
      if (m.status !== 'complete' || (m.content_type && m.content_type !== 'text')) continue;
      const content = m.content.replace(DEMO_NOTICE, '').trim();
      if (content) lines.push({ at: m.created_at, text: `${m.role === 'user' ? user : companion}：${content.slice(0, 300)}` });
    }
  }
  return lines.sort((a, b) => a.at - b.at).slice(-limit).map(l => l.text);
}

export function buildOrganizePrompt(s: GuestState, lines: string[]): ChatPrompt {
  const user = s.profile.user_name || '用户';
  const known = s.memories.slice(0, 40).map(m => `- ${m.title}：${m.body.slice(0, 120)}`).join('\n') || '（暂无）';
  return {
    system: [
      `你在帮「${s.profile.name || '助手'}」整理关于${user}的长期记忆。`,
      `从对话里挑出值得长期记住的、关于${user}的稳定事实（喜好、习惯、重要的人和事、计划目标）。`,
      '不要记一次性的闲聊，不要重复已有记忆，不要编造对话里没有的内容。',
      `最多 ${MAX_DRAFTS} 条。只输出一个 JSON 数组，不要任何其他文字，格式：`,
      '[{"title":"不超过16字的标题","body":"一句话写清这件事","evidence":"对话里的原话"}]',
      '没有值得记的就输出 []。',
    ].join('\n'),
    messages: [{ role: 'user', content: `已有记忆：\n${known}\n\n最近的对话：\n${lines.join('\n')}` }],
    maxTokens: 1200,
  };
}

/** 从模型回复里取出 JSON 数组；容忍代码块包裹和前后多余文字。 */
export function parseDrafts(text: string): MemoryDraft[] {
  const start = text.indexOf('[');
  const end = text.lastIndexOf(']');
  if (start < 0 || end <= start) throw new ModelLinkError('protocol', '模型没有按要求返回整理结果，可以再试一次，或换一个更擅长按格式输出的模型。');
  let raw: unknown;
  try { raw = JSON.parse(text.slice(start, end + 1)); } catch {
    throw new ModelLinkError('protocol', '模型返回的整理结果格式不对，可以再试一次。');
  }
  if (!Array.isArray(raw)) return [];
  return raw
    .map(item => ({
      title: String((item as MemoryDraft)?.title ?? '').trim().slice(0, 16),
      body: String((item as MemoryDraft)?.body ?? '').trim().slice(0, 200),
      evidence: String((item as MemoryDraft)?.evidence ?? '').trim().slice(0, 200),
    }))
    .filter(d => d.body)
    .slice(0, MAX_DRAFTS);
}

const squash = (t: string) => t.replace(/[\s，。、！？,.!?：:；;]/g, '');
function isDuplicate(d: MemoryDraft, existing: GuestMemory[]): boolean {
  const body = squash(d.body);
  return existing.some(m => {
    const other = squash(m.body);
    return (d.title && m.title === d.title) || (body && other && (other.includes(body) || body.includes(other)));
  });
}

/** 整理并写回本地；返回新增和跳过（重复）的条数。出错抛 ModelLinkError。 */
export async function organizeWithModel(config: ModelLinkConfig, signal?: AbortSignal | null): Promise<{ added: number; skipped: number }> {
  const s = await guestState();
  const lines = recentDialogue(s);
  if (!lines.length) throw new ModelLinkError('config', '最近还没有聊天内容可以整理，先去聊几句吧。');
  const drafts = parseDrafts(await completeChat(config, buildOrganizePrompt(s, lines), signal));
  return mutateGuest(draft => {
    let added = 0;
    let skipped = 0;
    const at = nowSec();
    for (const d of drafts) {
      if (isDuplicate(d, draft.memories)) { skipped += 1; continue; }
      draft.memories.unshift({
        id: nextGuestId(draft, 'mem'), kind: 'fact', title: d.title || d.body.slice(0, 16), body: d.body, date: dayOf(at),
        tags: [ORGANIZED_TAG], evidence: d.evidence ? [d.evidence] : [], favorite: false, quiet: false, doubt: false, updated_at: at,
      });
      added += 1;
    }
    logActivity(draft, 'memory', added ? `用模型整理记忆：新增 ${added} 条` : '用模型整理记忆：没有新内容', 'companion');
    return { added, skipped };
  });
}
