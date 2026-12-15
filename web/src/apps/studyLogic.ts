// 学习 App 里不碰界面的部分：复习队列怎么走、各种时间和状态怎么说。单独放这里好写测试。
import type { PauseItem, PhoneState, VocabGrade, VocabStatus, VocabWord } from '../lib/studyBackend';

/** 这一轮复习：queue[0] 是眼前这张；done 是这一轮评过几次（不认识的会回到队尾再出一次）。 */
export type ReviewSession = { day: string; queue: VocabWord[]; done: number; extra: number };

/** 顺序：平时该复习的 → 新词 → 考前提前词。 */
export const startSession = (day: string, due: VocabWord[], fresh: VocabWord[], extra = 0, ahead: VocabWord[] = []): ReviewSession =>
  ({ day, queue: dedupe([...due, ...fresh, ...ahead]), done: 0, extra });

const dedupe = (words: VocabWord[]) => {
  const seen = new Set<string>();
  return words.filter(w => (seen.has(w.id) ? false : (seen.add(w.id), true)));
};

/** 总数 = 评过的 + 还没评的，进度条用。 */
export const sessionTotal = (s: ReviewSession) => s.done + s.queue.length;

/** 评一张：认识/模糊就过去了，不认识放到队尾，这一轮末尾再见。 */
export const gradeFront = (s: ReviewSession, grade: VocabGrade): ReviewSession => {
  const [word, ...rest] = s.queue;
  if (!word) return s;
  return { ...s, queue: grade === 'forgot' ? [...rest, word] : rest, done: s.done + 1 };
};

/** 撤销（或评分没存上）：这个词回到最前面，评过的次数减一。队尾那张"不认识"的副本也去掉。 */
export const restoreFront = (s: ReviewSession, word: VocabWord): ReviewSession =>
  ({ ...s, queue: [word, ...s.queue.filter(w => w.id !== word.id)], done: Math.max(0, s.done - 1) });

/**
 * 回到复习页时接着上次：同一天就保留评过的次数和顺序，服务器上已经不用复习的（比如在聊天里评过了）去掉，
 * 新冒出来的（比如刚加的新词）接在后面。换了一天就重新开始。
 */
export const resumeSession = (cached: ReviewSession | null, day: string, due: VocabWord[], fresh: VocabWord[], ahead: VocabWord[] = []): ReviewSession => {
  const server = startSession(day, due, fresh, cached?.day === day ? cached.extra : 0, ahead);
  if (!cached || cached.day !== day) return server;
  const latest = new Map(server.queue.map(w => [w.id, w]));
  const kept = cached.queue.filter(w => latest.has(w.id)).map(w => latest.get(w.id)!);
  const keptIds = new Set(kept.map(w => w.id));
  return { ...server, queue: [...kept, ...server.queue.filter(w => !keptIds.has(w.id))], done: cached.done };
};

export const STATUS_NAMES: Record<VocabStatus, string> = { new: '没学过', learning: '学习中', familiar: '较熟', mastered: '掌握' };

const INTERVAL_DAYS = [0, 1, 2, 4, 7, 15, 30];
/** 评分按钮下的小字：这个词下次什么时候再见。 */
export const nextSeenText = (word: VocabWord, grade: VocabGrade) => {
  if (grade === 'forgot') return '这轮再来';
  if (grade === 'fuzzy') return '明天';
  const days = INTERVAL_DAYS[Math.min(6, word.box + 1)];
  return days === 1 ? '明天' : `${days}天后`;
};

const dayKey = (d: Date) => `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;

/** 词表里每个词的"下次复习"。 */
export const dueText = (word: VocabWord, now = new Date()) => {
  if (word.box === 0) return '还没学';
  const due = new Date(word.due_at * 1000);
  if (due.getTime() <= now.getTime() || dayKey(due) === dayKey(now)) return '今天复习';
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  if (dayKey(due) === dayKey(tomorrow)) return '明天复习';
  const days = Math.round((new Date(due.getFullYear(), due.getMonth(), due.getDate()).getTime() - new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()) / 86400000);
  return days < 7 ? `${days}天后复习` : `${due.getMonth() + 1}月${due.getDate()}日复习`;
};

/** 加词以后的一句话。 */
export const addResultText = (r: { added: string[]; existing: { word: string }[]; invalid: string[] }) => {
  const bits = [r.added.length ? `新加了 ${r.added.length} 个` : '没有新加的词'];
  if (r.existing.length) bits.push(`${r.existing.length} 个本来就有，没动：${r.existing.slice(0, 5).map(i => i.word).join('、')}${r.existing.length > 5 ? '…' : ''}`);
  if (r.invalid.length) bits.push(`没认出：${r.invalid.slice(0, 5).join('、')}`);
  return bits.join('；');
};

const pad = (n: number) => String(n).padStart(2, '0');
const hm = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** 还剩多久：按整分钟往上取，不到一分钟也说"1 分钟"。 */
export const leftText = (until: number, nowSec: number) => {
  const minutes = Math.max(0, Math.ceil((until - nowSec) / 60));
  if (minutes <= 0) return '到时间了';
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? (m ? `${h} 小时 ${m} 分` : `${h} 小时`) : `${m} 分钟`;
};

/** 到几点：今天只写时间，明天写"明天"。 */
export const clockText = (at: number, now = new Date()) => {
  const d = new Date(at * 1000);
  if (dayKey(d) === dayKey(now)) return hm(d);
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  return dayKey(d) === dayKey(tomorrow) ? `明天 ${hm(d)}` : `${d.getMonth() + 1}月${d.getDate()}日 ${hm(d)}`;
};

/** 最近记录里的时间段："11月1日 20:38–21:23"，今天的不写日期。 */
export const rangeText = (item: Pick<PauseItem, 'started_at' | 'until'>, now = new Date()) => {
  if (!item.started_at || !item.until) return '';
  const start = new Date(item.started_at * 1000);
  const day = dayKey(start) === dayKey(now) ? '今天' : `${start.getMonth() + 1}月${start.getDate()}日`;
  return `${day} ${hm(start)}–${hm(new Date(item.until * 1000))}`;
};

/** 最近记录右边的一句。active/pending/resuming 出现在这里是因为刚好到点、手机还没回话。 */
export const RECENT_STATE_TEXT: Record<PauseItem['state'], string> = {
  ended: '到时间恢复', active: '到时间恢复', resumed: '提前恢复了', resuming: '提前恢复了',
  missed: '没生效（手机当时没联网）', pending: '没生效（手机当时没联网）', failed: '没成功', unknown: '',
};

/** 选 App 时的小字："1小时5分""25分钟"；手机按整分钟往下取，0 就是不到一分钟。 */
export const durShort = (minutes: number) => {
  if (minutes <= 0) return '不到1分钟';
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h}小时${m ? `${m}分` : ''}` : `${m}分钟`;
};

/** 谁设的：页面上设的是"我设的"，伴侣用工具设的写伴侣的名字。 */
export const setByText = (item: Pick<PauseItem, 'set_by'>, names: { companion: string }) =>
  item.set_by === 'user' ? '我设的' : item.set_by === 'companion' ? `${names.companion}设的` : '别处设的';

/** 手机那边的情况：标题、说明、能不能现在暂停。ready/unknown 不用提示。 */
export const phoneNotice = (phone: { state: PhoneState; last_report: string; stale: boolean }) => {
  switch (phone.state) {
    case 'offline':
      return { tone: 'muted', title: '暂时连不上手机服务', body: '可能是服务器在重启或网络不好，等一会儿点右上角刷新。已经暂停的 App 不受影响，手机会照常到点恢复。', canPause: false } as const;
    case 'never':
      return { tone: 'warn', title: '还没收到手机的消息', body: '打开手机上的未眠 App，允许它在后台运行，等一两分钟再刷新。', canPause: false } as const;
    case 'old_app':
      return { tone: 'warn', title: '手机上的未眠 App 版本太旧', body: '暂停App 要 5.2.0 以上的版本，先在手机上更新未眠 App。', canPause: false } as const;
    case 'no_accessibility':
      return { tone: 'warn', title: '手机上还没打开「暂停App」', body: '', canPause: false, steps: true } as const;
    default:
      if (phone.stale) return { tone: 'muted', title: `手机${phone.last_report}上报`, body: '可能被系统清了后台。现在设也行，手机联网后才会生效。', canPause: true } as const;
      return null;
  }
};

export const ACCESSIBILITY_STEPS = [
  '打开手机上的未眠 App，进设置页',
  '点⑥「打开暂停App」',
  '在无障碍里找到「已下载的应用」或「更多服务」，打开「未眠 · 暂停App」',
  '小米手机最好再把未眠的省电策略设成「无限制」，不然可能被系统关掉',
];


/** 默写对比：按词拆开，忽略大小写和首尾标点；返回每个标准答案词是否写对，以及多写的词。 */
export type DiffPart = { text: string; ok: boolean };
const norm = (w: string) => w.toLowerCase().replace(/^[^a-z0-9]+|[^a-z0-9]+$/g, '');
export const diffAnswer = (typed: string, answer: string): { parts: DiffPart[]; extra: string[]; allRight: boolean } => {
  const given = typed.split(/\s+/).map(norm).filter(Boolean);
  const pool = new Map<string, number>();
  for (const w of given) pool.set(w, (pool.get(w) ?? 0) + 1);
  const parts = answer.split(/\s+/).filter(Boolean).map(text => {
    const alts = [norm(text), ...text.split('/').map(norm)].filter(Boolean);   // sb./sth. 写哪一个都算对
    const hit = alts.find(k => (pool.get(k) ?? 0) > 0);
    if (hit) { pool.set(hit, (pool.get(hit) ?? 0) - 1); return { text, ok: true }; }
    return { text, ok: alts.length === 0 };   // 纯标点（比如省略号）不算错
  });
  const extra = [...pool.entries()].flatMap(([w, n]) => Array(n).fill(w));
  return { parts, extra, allRight: parts.every(p => p.ok) && extra.length === 0 };
};
