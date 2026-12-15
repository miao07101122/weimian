/** 学习 App 用的接口：背单词（/api/vocab）和暂停App（/api/phone-pauses）。都走同源、登录态和 CSRF 由 request 处理。 */
import { request } from './weimianBackend';

export type VocabStatus = 'new' | 'learning' | 'familiar' | 'mastered';
export type VocabGrade = 'know' | 'fuzzy' | 'forgot';
export type VocabKind = 'word' | 'phrase' | 'sentence' | 'passage';

export type VocabWord = {
  id: string;
  word: string;
  meaning: string;
  source: string;
  example: string;
  kind?: VocabKind;
  added_by: string;
  box: number;
  due_at: number;
  reviews: number;
  correct: number;
  lapses: number;
  introduced_on: string | null;
  last_reviewed_at: number | null;
  status: VocabStatus;
};

export type VocabStats = {
  total: number;
  new: number;
  learning: number;
  familiar: number;
  mastered: number;
  due_today: number;
  reviewed_today: number;
  today: Partial<Record<VocabGrade, number>>;
};

/** ahead：考前提前词，设了考试日才有，排在新词后面；exam_date：生效中的考试日，没设或已过是空。 */
export type VocabToday = { day: string; due: VocabWord[]; new: VocabWord[]; ahead?: VocabWord[]; exam_date?: string; introduced_today: number; new_per_day: number; stats: VocabStats };
export type VocabAddResult = { added: string[]; existing: { word: string; meaning: string }[]; invalid: string[]; total: number };
export type VocabHistoryDay = { day: string; know: number; fuzzy: number; forgot: number; new: number };
export type VocabHistory = { days: VocabHistoryDay[]; streak: number; upcoming: { day: string; count: number }[]; stats: VocabStats };
export type VocabWordInput = { word: string; meaning: string; source?: string; example?: string };

const json = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) });

export const VocabApi = {
  today: (extraNew = 0): Promise<VocabToday> => request(`/api/vocab/today${extraNew ? `?extra_new=${extraNew}` : ''}`),
  review: (id: string, grade: VocabGrade): Promise<{ word: VocabWord; grade: VocabGrade; next_due_at: number }> => request('/api/vocab/review', json({ id, grade })),
  undo: (): Promise<{ word: VocabWord }> => request('/api/vocab/undo', json({})),
  words: (q: string, status: VocabStatus | '', offset = 0, limit = 50, kind: VocabKind | '' = ''): Promise<{ total: number; items: VocabWord[] }> =>
    request(`/api/vocab/words?limit=${limit}&offset=${offset}&status=${status}&kind=${kind}&q=${encodeURIComponent(q)}`),
  addWords: (items: VocabWordInput[]): Promise<VocabAddResult> => request('/api/vocab/words', json({ items })),
  /** 粘贴"单词（释义）"，可以很多个；source 会写成"## 来源"放在最前面，和原来的词库页一样。 */
  pasteWords: (text: string, source = ''): Promise<VocabAddResult> => request('/api/vocab/words', json({ text: source.trim() ? `## ${source.trim()}\n${text}` : text })),
  editWord: (id: string, fields: { meaning?: string; source?: string; example?: string }): Promise<VocabWord> =>
    request(`/api/vocab/words/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(fields) }),
  deleteWord: (id: string): Promise<{ ok: boolean }> => request(`/api/vocab/words/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  setNewPerDay: (value: number): Promise<{ new_per_day: number }> => request('/api/vocab/settings', json({ new_per_day: value })),
  /** 考试日：填 2026-12-12 这样就开启考前提前词，传空字符串关闭。 */
  setExamDate: (value: string): Promise<{ exam_date: string }> => request('/api/vocab/settings', json({ exam_date: value })),
  stats: (days = 14): Promise<VocabHistory> => request(`/api/vocab/stats?days=${days}`),
};

/** 手机能不能暂停：ready 能 / no_accessibility 没开无障碍 / old_app 手机 App 太旧 / never 手机从没上报 / offline 手机服务连不上 / unknown 说不准（照样可以试）。 */
export type PhoneState = 'ready' | 'no_accessibility' | 'old_app' | 'never' | 'offline' | 'unknown';
export type PauseState = 'active' | 'pending' | 'resuming' | 'resumed' | 'ended' | 'missed' | 'failed' | 'unknown';
export type PauseItem = {
  id: string;
  label: string;
  state: PauseState;
  status_text: string;
  started_at: number | null;
  until: number | null;
  minutes_left: number | null;
  opened: number;
  emergency_used: boolean;
  set_by: 'user' | 'companion' | 'other';
  message: string;
};
export type PauseApp = { label: string; minutes: number | null };
export type PauseOverview = {
  now: number;
  phone: { state: PhoneState; last_report: string; stale: boolean };
  active: PauseItem[];
  recent: PauseItem[];
  apps: PauseApp[];
  limits: { min_minutes: number; max_minutes: number; max_active: number; message_limit: number };
};
export type PauseChoice = { label: string; app: string };

export const PauseApi = {
  overview: (): Promise<PauseOverview> => request('/api/phone-pauses'),
  /** 409 时错误的 body.choices 是对上的几个 App（用包名再发一次）。 */
  pause: (app: string, minutes: number, message: string): Promise<{ id: string | null; label: string; minutes: number; until: number; stale: boolean }> =>
    request('/api/phone-pauses', json({ app, minutes, message })),
  resume: (id: string): Promise<{ ok: boolean; message: string }> => request(`/api/phone-pauses/${encodeURIComponent(id)}/resume`, json({})),
};


export type Course = {
  id: string; name: string; weekday: number; weekday_name: string; start: string; end: string;
  room: string; teacher: string; note: string; added_by: string;
};
export type CourseInput = { name: string; weekday: number; start: string; end: string; room?: string; teacher?: string; note?: string };
export type ScheduleOverview = {
  courses: Course[]; day: string; clock: string; weekday: number; weekday_name: string;
  today: Course[]; next: Course | null; in_class: boolean; tomorrow: Course[];
};

export const ScheduleApi = {
  overview: (): Promise<ScheduleOverview> => request('/api/study/schedule'),
  add: (course: CourseInput): Promise<{ added: Course[]; invalid: { name: string; reason: string }[]; overlaps: { name: string; with: string[] }[] }> =>
    request('/api/study/schedule', json(course)),
  edit: (id: string, fields: Partial<CourseInput>): Promise<Course & { overlaps: string[] }> =>
    request(`/api/study/schedule/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(fields) }),
  remove: (id: string): Promise<{ ok: boolean }> => request(`/api/study/schedule/${encodeURIComponent(id)}`, { method: 'DELETE' }),
};
