/**
 * 游客模式的示例数据：全部在浏览器本地生成，不含任何真实聊天或个人信息。
 * 名字沿用后端离线演示（AI：阿澈，用户：小满）。时间都相对「现在」生成，
 * 所以任何时候打开都像是最近几天的记录。
 */
import type {
  WeimianActivity,
  WeimianCompanionProfile,
  WeimianConversation,
  WeimianMessage,
  WeimianQuote,
  WeimianServerSettings,
  WeimianSticker,
} from '../lib/weimianBackend';
import type { Course, PauseItem, VocabKind, VocabWord } from '../lib/studyBackend';

export const GUEST_VERSION = 1;
export const DEMO_AI = '阿澈';
export const DEMO_USER = '小满';

export type PlanScope = 'daily' | 'monthly' | 'yearly' | 'long_term';
export type PlanItem = { id: string; scope: PlanScope; period: string; title: string; details: string; status: 'pending' | 'done' | 'dropped' };
export type GuestConversation = WeimianConversation & { archived: boolean };
export type GuestMemory = {
  id: string;
  kind: 'scene' | 'fact' | 'carry';
  title: string;
  body: string;
  date: string;
  tags: string[];
  evidence: string[];
  favorite: boolean;
  quiet: boolean;
  doubt: boolean;
  updated_at: number;
};
export type VocabLog = { id: string; word_id: string; grade: 'know' | 'fuzzy' | 'forgot'; day: string; at: number; before: VocabWord };
export type WorkspaceFile = { path: string; content: string };

export type GuestState = {
  version: number;
  seq: number;
  profile: WeimianCompanionProfile;
  note: { text: string; author: 'companion' | 'user'; at: number } | null;
  conversations: GuestConversation[];
  messages: Record<string, WeimianMessage[]>;
  stickers: WeimianSticker[];
  quotes: WeimianQuote[];
  activities: WeimianActivity[];
  plans: PlanItem[];
  vocab: { words: VocabWord[]; new_per_day: number; exam_date: string; log: VocabLog[] };
  courses: Course[];
  pauses: PauseItem[];
  settings: WeimianServerSettings;
  memories: GuestMemory[];
  files: WorkspaceFile[];
};

const pad = (n: number) => String(n).padStart(2, '0');
/** 本地时区的 YYYY-MM-DD。 */
export const dayOf = (sec: number) => { const d = new Date(sec * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
export const nowSec = () => Math.floor(Date.now() / 1000);
const HOUR = 3600;
const DAY = 24 * HOUR;

/** 纯 SVG 的表情包，直接内嵌成 data URL，不需要任何图片文件。 */
const svgSticker = (emoji: string, bg: string) =>
  `data:image/svg+xml;utf8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><rect width="120" height="120" rx="28" fill="${bg}"/><text x="60" y="78" font-size="58" text-anchor="middle">${emoji}</text></svg>`)}`;
export const DEMO_AVATAR = svgSticker('🌙', '#e7e1f5');

const msg = (id: string, role: 'user' | 'assistant', content: string, at: number, extra: Partial<WeimianMessage> = {}): WeimianMessage =>
  ({ id, role, content, content_type: 'text', status: 'complete', created_at: at, updated_at: at, tool_runs: [], ...extra });

const TOOLS: WeimianServerSettings['tools'] = [
  { name: 'search_memory', description: '按关键词和语义检索长期记忆', permission: 'auto', label: '翻记忆', group: 'memory', group_label: '记忆' },
  { name: 'read_memory', description: '读一条记忆全文和原话证据', permission: 'auto', label: '读记忆', group: 'memory', group_label: '记忆' },
  { name: 'write_memory', description: '写一条长期记忆（先查重再存）', permission: 'auto', label: '写记忆', group: 'memory', group_label: '记忆' },
  { name: 'edit_memory', description: '改正一条记忆或标记过时，每次改都留历史', permission: 'auto', label: '改记忆', group: 'memory', group_label: '记忆' },
  { name: 'memory_stats', description: '看记忆概况、没想起过的、收藏、可能重复的', permission: 'auto', label: '记忆概况', group: 'memory', group_label: '记忆' },
  { name: 'review_memory_drafts', description: '处理自动整理出的记忆稿：采纳 / 改写 / 忽略', permission: 'auto', label: '处理记忆稿', group: 'memory', group_label: '记忆' },
  { name: 'memory_threads', description: '看和整理线索（串起相关记忆）', permission: 'auto', label: '线索', group: 'memory', group_label: '记忆' },
  { name: 'keep_in_mind', description: '把要一直记着的事放进随身便利贴', permission: 'auto', label: '随身记着', group: 'memory', group_label: '记忆' },
  { name: 'save_quote', description: '把一段聊天存进截图相册', permission: 'auto', label: '存截图', group: 'album', group_label: '相册' },
  { name: 'add_plan', description: '往计划本里加一条计划', permission: 'auto', label: '加计划', group: 'plan', group_label: '计划本' },
  { name: 'record_ledger', description: '记一笔账', permission: 'confirm', label: '记账', group: 'ledger', group_label: '账本' },
  { name: 'pause_app', description: '暂停手机上的某个 App 一段时间', permission: 'confirm', label: '暂停App', group: 'phone', group_label: '手机' },
  { name: 'web_fetch', description: '打开一个网页读正文', permission: 'deny', label: '读网页', group: 'web', group_label: '网页' },
];

const SETTINGS: WeimianServerSettings = {
  default_model: 'demo-local-model',
  vision_enabled: false, vision_model: '', vision_base_url: '', vision_api_key_configured: false,
  image_generation_enabled: false, image_generation_model: '', image_generation_base_url: '', image_generation_api_key_configured: false,
  context_rounds: 20, tool_rounds: 4,
  response_streaming: true, response_message_mode: 'sentences', response_sticker_mode: 'end',
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai',
  time_awareness_enabled: true,
  weather_location: '演示城市', weather_latitude: null, weather_longitude: null,
  notion_enabled: false, notion_database_id: '', notion_notes_database_id: '', xhs_server_url: '', xhs_platform: 'auto',
  maintenance_web_hosts: [],
  silence_greeting_hours: 0,
  tools: TOOLS,
};

const VOCAB: Array<[string, string, VocabKind, number, string]> = [
  // [词, 释义, 类型, box（0=新词 … 6=掌握）, 例句]
  ['resilient', 'adj. 有韧性的；能迅速恢复的', 'word', 3, 'Kids are surprisingly resilient.'],
  ['procrastinate', 'v. 拖延', 'word', 1, 'Stop procrastinating and open the book.'],
  ['ambiguous', 'adj. 模棱两可的', 'word', 2, 'The ending of the film is deliberately ambiguous.'],
  ['take ... into account', '把……考虑在内', 'phrase', 4, 'We should take the weather into account.'],
  ['a growing number of', '越来越多的', 'phrase', 6, 'A growing number of students study online.'],
  ['substantial', 'adj. 大量的；重大的', 'word', 0, ''],
  ['meticulous', 'adj. 一丝不苟的', 'word', 0, ''],
  ['sustainable', 'adj. 可持续的', 'word', 5, 'Sustainable growth matters more than speed.'],
  ['It is widely believed that ...', '人们普遍认为……（作文模板句）', 'sentence', 2, 'It is widely believed that reading broadens the mind.'],
  ['inevitable', 'adj. 不可避免的', 'word', 1, 'Some mistakes are inevitable.'],
  ['compromise', 'n./v. 妥协', 'word', 0, ''],
  ['in terms of', '就……而言', 'phrase', 3, 'In terms of cost, the bus is better.'],
];

const vocabStatus = (box: number): VocabWord['status'] => box <= 0 ? 'new' : box <= 2 ? 'learning' : box <= 4 ? 'familiar' : 'mastered';

export function createSeed(now = nowSec()): GuestState {
  const today = dayOf(now);
  const month = today.slice(0, 7);
  const year = today.slice(0, 4);
  const c1 = 'demo-conv-daily';
  const c2 = 'demo-conv-study';
  const t = (hoursAgo: number) => now - Math.round(hoursAgo * HOUR);

  const daily: WeimianMessage[] = [
    msg('m1', 'user', '今天图书馆人好多，抢了半天才有座位', t(50)),
    msg('m2', 'assistant', '抢到就是胜利！靠窗那排吗？', t(49.98)),
    msg('m3', 'assistant', '记得中午出去走走，别一坐四个小时。', t(49.97), { inner_voice: '她上次坐太久腰疼，提醒一下。' }),
    msg('m4', 'user', '靠窗的～ 中午去吃了食堂新开的麻辣烫', t(46)),
    msg('m5', 'assistant', '好吃吗？上次你说那家窗口排队很长。', t(45.98)),
    msg('m6', 'user', '一般般，下次还是吃米线', t(26)),
    msg('m7', 'assistant', '记下了：麻辣烫一般，米线更好。', t(25.98), {
      tool_runs: [{ id: 'tr1', round_index: 0, tool_name: 'keep_in_mind', arguments: { text: '食堂麻辣烫一般，她更喜欢米线' }, result: { ok: true }, status: 'complete' }],
    }),
    msg('m8', 'user', '晚上要不要一起把计划本过一遍', t(3)),
    msg('m9', 'assistant', '好呀，我先把今天没做完的两条挪到明天，剩下的你来定。', t(2.98)),
  ];
  const study: WeimianMessage[] = [
    msg('s1', 'user', '帮我抽查一下昨天的单词', t(28)),
    msg('s2', 'assistant', '来：ambiguous 是什么意思？', t(27.98)),
    msg('s3', 'user', '模棱两可的！', t(27.9)),
    msg('s4', 'assistant', '对啦。再来一个难的：meticulous？', t(27.88)),
  ];

  const conversations: GuestConversation[] = [
    { id: c1, title: '日常', preview: daily[daily.length - 1].content, created_at: t(50), updated_at: t(2.98), archived: false },
    { id: c2, title: '背单词', preview: study[study.length - 1].content, created_at: t(28), updated_at: t(27.88), archived: false },
  ];

  const stickers: WeimianSticker[] = [
    { id: 'stk-hug', name: '抱抱', url: svgSticker('🤗', '#fde2e4'), description: '安慰或者想贴贴的时候' },
    { id: 'stk-ok', name: '好的收到', url: svgSticker('👌', '#e2f0cb'), description: '答应下来' },
    { id: 'stk-sleep', name: '晚安', url: svgSticker('😴', '#dfe7fd'), description: '睡前道晚安' },
    { id: 'stk-cheer', name: '加油', url: svgSticker('💪', '#fff1c1'), description: '鼓励' },
  ];

  const quotes: WeimianQuote[] = [{
    id: 'quote-1', title: '麻辣烫不如米线', created_at: t(25.9), count: 2, date: dayOf(t(26)), conversation_id: c1,
    messages: [
      { id: 'm6', conversation_id: c1, role: 'user', content: '一般般，下次还是吃米线', content_type: 'text', created_at: t(26) },
      { id: 'm7', conversation_id: c1, role: 'assistant', content: '记下了：麻辣烫一般，米线更好。', content_type: 'text', created_at: t(25.98) },
    ],
  }, {
    id: 'quote-2', title: '抽查单词', created_at: t(27.8), count: 2, date: dayOf(t(28)), conversation_id: c2,
    messages: [
      { id: 's2', conversation_id: c2, role: 'assistant', content: '来：ambiguous 是什么意思？', content_type: 'text', created_at: t(27.98) },
      { id: 's3', conversation_id: c2, role: 'user', content: '模棱两可的！', content_type: 'text', created_at: t(27.9) },
    ],
  }];

  const activities: WeimianActivity[] = [
    { id: 6, kind: 'chat', summary: '在「日常」里聊了计划本', status: 'ok', actor: 'user', created_at: t(3) },
    { id: 5, kind: 'tool', summary: '随身记着：食堂麻辣烫一般，她更喜欢米线', status: 'ok', actor: 'companion', created_at: t(25.98) },
    { id: 4, kind: 'autonomy', summary: '自由活动：整理了这周的计划，把两条挪到明天', status: 'ok', actor: 'companion', created_at: t(12) },
    { id: 3, kind: 'autonomy', summary: '自由活动：复习了上周的记忆，标了一条收藏', status: 'ok', actor: 'companion', created_at: t(36) },
    { id: 2, kind: 'settings', summary: '把回复方式改成了逐句发', status: 'ok', actor: 'user', created_at: t(60) },
    { id: 1, kind: 'system', summary: '每日自动备份完成（演示数据）', status: 'ok', actor: 'system', created_at: t(20) },
  ];

  const plans: PlanItem[] = [
    { id: 'p1', scope: 'daily', period: today, title: '背 20 个新词', details: '学习 App 里做完今天的复习', status: 'pending' },
    { id: 'p2', scope: 'daily', period: today, title: '图书馆看完第三章', details: '', status: 'done' },
    { id: 'p3', scope: 'daily', period: today, title: '晚上跑步 3 公里', details: '下雨就改成跳绳', status: 'pending' },
    { id: 'p4', scope: 'monthly', period: month, title: '写完课程论文初稿', details: '月底前发给导师', status: 'pending' },
    { id: 'p5', scope: 'monthly', period: month, title: '整理相册', details: '', status: 'done' },
    { id: 'p6', scope: 'yearly', period: year, title: '读完 12 本书', details: '目前 9/12', status: 'pending' },
    { id: 'p7', scope: 'long_term', period: '', title: '学会游泳', details: '先报一个周末班', status: 'pending' },
  ];

  const words: VocabWord[] = VOCAB.map(([word, meaning, kind, box, example], i) => {
    const seen = box > 0;
    return {
      id: `w${i + 1}`, word, meaning, kind, example, source: '演示词库', added_by: i % 3 === 0 ? 'companion' : 'user',
      box, due_at: seen ? (i % 2 === 0 ? now - HOUR : now + box * DAY) : 0,
      reviews: seen ? box * 2 : 0, correct: seen ? box * 2 - (i % 2) : 0, lapses: seen ? i % 3 : 0,
      introduced_on: seen ? dayOf(now - (box + 1) * DAY) : null, last_reviewed_at: seen ? now - (i + 1) * HOUR * 5 : null,
      status: vocabStatus(box),
    };
  });
  const log: VocabLog[] = [];
  for (let back = 1; back <= 6; back += 1) {
    words.filter((_, i) => (i + back) % 3 === 0).forEach((w, j) => {
      const at = now - back * DAY + j * 60;
      log.push({ id: `vl-${back}-${j}`, word_id: w.id, grade: j % 4 === 0 ? 'forgot' : j % 3 === 0 ? 'fuzzy' : 'know', day: dayOf(at), at, before: { ...w } });
    });
  }

  const weekdayName = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const course = (id: string, name: string, weekday: number, start: string, end: string, room: string): Course =>
    ({ id, name, weekday, weekday_name: weekdayName[weekday % 7], start, end, room, teacher: '', note: '', added_by: 'user' });
  const courses: Course[] = [
    course('c1', '高等数学', 1, '08:00', '09:40', '教一 201'),
    course('c2', '大学英语', 2, '10:00', '11:40', '外语楼 305'),
    course('c3', '数据结构', 3, '14:00', '15:40', '实验楼 402'),
    course('c4', '体育（羽毛球）', 4, '16:00', '17:40', '体育馆'),
    course('c5', '线性代数', 5, '08:00', '09:40', '教一 108'),
  ];

  const pauses: PauseItem[] = [{
    id: 'pause-1', label: '短视频', state: 'ended', status_text: '已结束', started_at: t(30), until: t(29), minutes_left: null,
    opened: 2, emergency_used: false, set_by: 'companion', message: '先把这章看完再刷～',
  }];

  const memories: GuestMemory[] = [
    { id: 'mem-1', kind: 'scene', title: '图书馆抢座', body: '她早上去图书馆，人很多，抢了半天才坐到靠窗的位置。我提醒她中午出去走走。', date: dayOf(t(50)), tags: ['学习', '日常'], evidence: ['今天图书馆人好多，抢了半天才有座位', '靠窗的～'], favorite: true, quiet: false, doubt: false, updated_at: t(49) },
    { id: 'mem-2', kind: 'fact', title: '吃饭偏好', body: '食堂新开的麻辣烫她觉得一般，更喜欢米线。', date: dayOf(t(26)), tags: ['饮食'], evidence: ['一般般，下次还是吃米线'], favorite: false, quiet: false, doubt: false, updated_at: t(25) },
    { id: 'mem-3', kind: 'scene', title: '单词抽查', body: '她让我抽查单词，ambiguous 答对了。', date: dayOf(t(28)), tags: ['学习', '英语'], evidence: ['模棱两可的！'], favorite: false, quiet: false, doubt: false, updated_at: t(27) },
    { id: 'mem-4', kind: 'carry', title: '说到做到', body: '答应她每晚一起过一遍计划本。', date: dayOf(t(3)), tags: ['约定'], evidence: ['晚上要不要一起把计划本过一遍'], favorite: false, quiet: false, doubt: false, updated_at: t(2.9) },
    { id: 'mem-5', kind: 'fact', title: '长期目标', body: '她想学会游泳，打算先报周末班。', date: dayOf(t(120)), tags: ['目标'], evidence: [], favorite: false, quiet: true, doubt: false, updated_at: t(119) },
    { id: 'mem-6', kind: 'fact', title: '口味：米线', body: '比起麻辣烫，她更爱吃米线。', date: dayOf(t(40)), tags: ['饮食'], evidence: ['还是米线好吃'], favorite: false, quiet: false, doubt: false, updated_at: t(39) },
  ];

  return {
    version: GUEST_VERSION,
    seq: 1000,
    profile: { name: DEMO_AI, persona: `你是${DEMO_AI}，一个温和、会记事的陪伴者。说话简短自然，会主动关心${DEMO_USER}的学习和作息。`, avatar_url: DEMO_AVATAR, user_name: DEMO_USER },
    note: { text: '今天也要记得喝水 💧', author: 'companion', at: t(4) },
    conversations,
    messages: { [c1]: daily, [c2]: study },
    stickers,
    quotes,
    activities,
    plans,
    vocab: { words, new_per_day: 5, exam_date: '', log },
    courses,
    pauses,
    settings: structuredClone(SETTINGS),
    memories,
    files: [
      { path: 'notes/读书笔记.md', content: '# 读书笔记（演示）\n\n- 第三章：习惯的复利\n- 每天进步一点点，比偶尔猛冲更可靠。\n' },
      { path: 'notes/本周计划.md', content: '# 本周计划（演示）\n\n1. 论文初稿\n2. 每天背 20 个词\n3. 跑步三次\n' },
    ],
  };
}
