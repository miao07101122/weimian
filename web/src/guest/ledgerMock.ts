/**
 * 游客模式 · 记账本：/api/relationships/ledger/* 全部在浏览器本地计算。
 *
 * 数据挂在 GuestState.ledger 上：老的游客数据没有这一块时，第一次用到才生成示例账本，
 * 不用改 seed 版本号，也不会清掉访客已有的聊天/计划。和其他游客数据一起存 IndexedDB，
 * 刷新保留；「重置示例数据」换回新 seed 时这一块自然消失，下次打开重新生成。
 * 示例内容全部虚构（账户名都带「示例」）。
 */
import { dayOf, nowSec, type GuestState } from './seed';
import { GuestHttpError, logActivity, route } from './mockApi';
import { mutateGuest, nextGuestId } from './store';
import type {
  WeimianLedger, WeimianLedgerAccount, WeimianLedgerCategory, WeimianLedgerEntry, WeimianLedgerInstallmentItem,
  WeimianLedgerInstallmentPlan, WeimianLedgerSettings, WeimianLedgerTemplate, WeimianSavingsGoal, WeimianShoppingItem,
} from '../lib/weimianBackend';

type Kind = 'expense' | 'income' | 'transfer';
type Actor = 'user' | 'companion';
export type RawEntry = {
  id: string; kind: Kind; amount: number; original_amount: number | null; discount_amount: number; fee_amount: number;
  category_id: string | null; account_id: string | null; from_account_id: string | null; to_account_id: string | null;
  note: string; entry_date: string; actor: Actor; created_at: number;
};
type RawBudget = { id: string; period: string; category_id: string | null; amount: number };
type RawTemplate = Omit<WeimianLedgerTemplate, 'category_name' | 'account_name'>;
type RawPlan = Pick<WeimianLedgerInstallmentPlan, 'id' | 'name' | 'kind' | 'total_amount' | 'installment_count' | 'first_due_date' | 'account_id' | 'category_id' | 'note'>;
export type LedgerState = {
  accounts: WeimianLedgerAccount[]; categories: WeimianLedgerCategory[]; entries: RawEntry[]; budgets: RawBudget[];
  carries: Array<{ id: string; budget_id: string; amount: number }>; savings_goals: WeimianSavingsGoal[];
  shopping_items: WeimianShoppingItem[]; templates: RawTemplate[]; plans: RawPlan[]; items: WeimianLedgerInstallmentItem[];
  settings: WeimianLedgerSettings;
};

const fail = (status: number, message: string): never => { throw new GuestHttpError(status, message); };
const r2 = (n: number) => Math.round(n * 100) / 100;
const num = (v: unknown, fallback = 0) => { const n = Number(v); return Number.isFinite(n) ? n : fallback; };
const optId = (v: unknown) => (typeof v === 'string' && v ? v : null);
const text = (v: unknown, fallback = '') => (typeof v === 'string' ? v : fallback);
const flag = (v: unknown) => (v ? 1 : 0);
const pad = (n: number) => String(n).padStart(2, '0');
const DAY = 86400;
const isDay = (v: unknown): v is string => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v);
const isMonth = (v: unknown): v is string => typeof v === 'string' && /^\d{4}-\d{2}$/.test(v);
const toDay = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (day: string, n: number) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n); return toDay(d); };
const addMonths = (day: string, n: number) => {
  const [y, m, dd] = day.split('-').map(Number);
  const last = new Date(y, m + n, 0).getDate();
  return toDay(new Date(y, m - 1 + n, Math.min(dd, last), 12));
};
const shiftMonth = (key: string, n: number) => addMonths(`${key}-01`, n).slice(0, 7);
const monthRange = (key: string) => { const [y, m] = key.split('-').map(Number); return { start: `${key}-01`, end: `${key}-${pad(new Date(y, m, 0).getDate())}` }; };
const today = () => dayOf(nowSec());

const DEFAULT_SETTINGS: WeimianLedgerSettings = {
  month_start_day: 1, week_start_day: 1, expense_color: '#e11d48', income_color: '#059669',
  home_card_fields: { income: 'balance', assets: 'net', budget: 'remaining' }, home_theme_image: '', home_theme_height: 160,
};

// ---------- 示例账本 ----------
function seedLedger(): LedgerState {
  const now = nowSec(); const t0 = today();
  const acct = (id: string, name: string, kind: string, balance: number, extra: Partial<WeimianLedgerAccount> = {}): WeimianLedgerAccount => ({
    id, name, kind, balance, note: '', credit_limit: null, used_limit: null, statement_day: null, repayment_day: null,
    include_in_net_assets: 1, hidden: 0, archived: 0, favorite: 0, sort_order: 0, ...extra,
  });
  const accounts = [
    acct('acc-cash', '现金', 'cash', 320, { sort_order: 1 }),
    acct('acc-bank', '示例银行卡', 'debit_card', 4200, { favorite: 1, sort_order: 2 }),
    acct('acc-wallet', '示例零钱', 'electronic_wallet', 186.5, { sort_order: 3 }),
    acct('acc-credit', '示例信用卡', 'credit_card', -560, { credit_limit: 5000, used_limit: 560, statement_day: 5, repayment_day: 20, sort_order: 4 }),
  ];
  const cat = (id: string, name: string, kind: 'expense' | 'income', sort_order: number, parent_id: string | null = null, icon = ''): WeimianLedgerCategory =>
    ({ id, name, kind, parent_id, icon, sort_order });
  const categories = [
    cat('cat-food', '餐饮', 'expense', 1, null, '🍜'), cat('cat-food-b', '早餐', 'expense', 1, 'cat-food'), cat('cat-food-l', '午饭', 'expense', 2, 'cat-food'),
    cat('cat-traffic', '交通', 'expense', 2, null, '🚌'), cat('cat-shop', '购物', 'expense', 3, null, '🛍️'),
    cat('cat-study', '学习', 'expense', 4, null, '📚'), cat('cat-fun', '娱乐', 'expense', 5, null, '🎬'),
    cat('cat-allow', '生活费', 'income', 1, null, '💰'), cat('cat-parttime', '兼职', 'income', 2, null, '🧑‍🏫'),
  ];
  const rows: Array<[number, Kind, number, string | null, string, string, Actor, string?]> = [
    [0, 'expense', 8, 'cat-food-b', 'acc-wallet', '豆浆油条', 'user'],
    [0, 'expense', 16.5, 'cat-food-l', 'acc-wallet', '食堂米线', 'user'],
    [1, 'expense', 4, 'cat-traffic', 'acc-wallet', '公交', 'user'],
    [1, 'expense', 39.9, 'cat-study', 'acc-bank', '练习册（示例）', 'companion'],
    [2, 'expense', 25, 'cat-fun', 'acc-credit', '电影票（示例）', 'user'],
    [2, 'transfer', 300, null, 'acc-bank', '充零钱', 'user', 'acc-wallet'],
    [3, 'income', 1500, 'cat-allow', 'acc-bank', '本月生活费（示例）', 'user'],
    [4, 'expense', 58, 'cat-shop', 'acc-credit', '日用品', 'user'],
    [5, 'expense', 12, 'cat-food-l', 'acc-cash', '麻辣烫', 'user'],
    [6, 'income', 200, 'cat-parttime', 'acc-wallet', '家教兼职（示例）', 'companion'],
    [8, 'expense', 6, 'cat-food-b', 'acc-cash', '包子', 'user'],
    [10, 'expense', 89, 'cat-shop', 'acc-bank', '台灯（示例）', 'user'],
    [13, 'expense', 30, 'cat-fun', 'acc-wallet', '桌游', 'user'],
  ];
  // 示例余额就是「现在」的余额，流水只是历史记录，不再叠加到余额上。
  const entries: RawEntry[] = rows.map(([back, kind, amount, category_id, account, note, actor, to], i) => ({
    id: `le-${i + 1}`, kind, amount, original_amount: null, discount_amount: 0, fee_amount: 0,
    category_id, account_id: kind === 'transfer' ? null : account, from_account_id: kind === 'transfer' ? account : null,
    to_account_id: kind === 'transfer' ? to ?? null : null, note, entry_date: addDays(t0, -back), actor, created_at: now - back * DAY - i * 600,
  }));
  const month = t0.slice(0, 7);
  const first = addDays(t0, -40);
  const plan: RawPlan = { id: 'lip-1', name: '平板分期（示例）', kind: 'expense', total_amount: 2400, installment_count: 6, first_due_date: first, account_id: 'acc-credit', category_id: 'cat-shop', note: '' };
  return {
    accounts, categories, entries,
    budgets: [{ id: 'lb-1', period: month, category_id: null, amount: 1500 }, { id: 'lb-2', period: month, category_id: 'cat-food', amount: 600 }],
    carries: [],
    savings_goals: [
      { id: 'lsg-1', name: '换新耳机', target_amount: 800, saved_amount: 320, target_date: addDays(t0, 60), note: '', completed: 0 },
      { id: 'lsg-2', name: '暑假旅行基金（示例）', target_amount: 3000, saved_amount: 900, target_date: null, note: '', completed: 0 },
    ],
    shopping_items: [
      { id: 'lsi-1', name: '洗衣液', estimated_amount: 25, quantity: 1, note: '', purchased: 0, created_by: 'user' },
      { id: 'lsi-2', name: '笔记本', estimated_amount: 6, quantity: 3, note: '方格的', purchased: 0, created_by: 'companion' },
      { id: 'lsi-3', name: '台灯', estimated_amount: 89, quantity: 1, note: '', purchased: 1, created_by: 'user' },
    ],
    templates: [
      { id: 'ltp-1', name: '早餐', kind: 'expense', category_id: 'cat-food-b', account_id: 'acc-wallet', note: '早餐', amount: 8, include_amount: 1, sort_order: 1 },
      { id: 'ltp-2', name: '公交', kind: 'expense', category_id: 'cat-traffic', account_id: 'acc-wallet', note: '公交', amount: 4, include_amount: 1, sort_order: 2 },
    ],
    plans: [plan],
    items: planItems(plan).map(item => (item.due_date < t0 ? { ...item, status: 'posted' as const } : item)),
    settings: structuredClone(DEFAULT_SETTINGS),
  };
}

function planItems(plan: RawPlan): WeimianLedgerInstallmentItem[] {
  const each = r2(plan.total_amount / plan.installment_count);
  return Array.from({ length: plan.installment_count }, (_, i) => ({
    id: `${plan.id}-i${i + 1}`, plan_id: plan.id, installment_number: i + 1, due_date: addMonths(plan.first_due_date, i),
    amount: i === plan.installment_count - 1 ? r2(plan.total_amount - each * (plan.installment_count - 1)) : each,
    status: 'scheduled' as const, entry_id: null,
  }));
}

/** 取（必要时生成）当前游客的账本。 */
export function ledgerOf(s: GuestState): LedgerState {
  const x = s as GuestState & { ledger?: LedgerState };
  if (!x.ledger) x.ledger = seedLedger();
  return x.ledger;
}

// ---------- 计算 ----------
const account = (L: LedgerState, id: string | null) => (id ? L.accounts.find(a => a.id === id) : undefined);
const category = (L: LedgerState, id: string | null | undefined) => (id ? L.categories.find(c => c.id === id) : undefined);
const needAccount = (L: LedgerState, id: unknown) => account(L, optId(id)) || fail(400, '账户不存在。');

/** 把一笔流水记到（sign=1）或撤出（sign=-1）账户余额。 */
function apply(L: LedgerState, e: RawEntry, sign: 1 | -1): void {
  const move = (id: string | null, delta: number) => { const a = account(L, id); if (a) a.balance = r2(a.balance + sign * delta); };
  if (e.kind === 'expense') move(e.account_id, -(e.amount + e.fee_amount));
  else if (e.kind === 'income') move(e.account_id, e.amount - e.fee_amount);
  else { move(e.from_account_id, -(e.amount + e.fee_amount)); move(e.to_account_id, e.amount); }
}

function viewEntry(L: LedgerState, e: RawEntry): WeimianLedgerEntry {
  const c = category(L, e.category_id); const parent = category(L, c?.parent_id);
  return {
    ...e, category_name: c?.name ?? null, parent_category_name: parent?.name ?? null, account_name: account(L, e.account_id)?.name ?? null,
    from_account_name: account(L, e.from_account_id)?.name ?? null, to_account_name: account(L, e.to_account_id)?.name ?? null,
  };
}
const newestFirst = (a: RawEntry, b: RawEntry) => b.entry_date.localeCompare(a.entry_date) || b.created_at - a.created_at;
const within = (e: RawEntry, start: string, end: string) => e.entry_date >= start && e.entry_date <= end;
const total = (list: RawEntry[], kind: Kind) => r2(list.filter(e => e.kind === kind).reduce((sum, e) => sum + e.amount, 0));

function spent(L: LedgerState, period: string, categoryId: string | null): number {
  const { start, end } = monthRange(period);
  return total(L.entries.filter(e => within(e, start, end) && (!categoryId || e.category_id === categoryId || category(L, e.category_id)?.parent_id === categoryId)), 'expense');
}

const viewTemplate = (L: LedgerState, t: RawTemplate): WeimianLedgerTemplate => ({ ...t, category_name: category(L, t.category_id)?.name ?? null, account_name: account(L, t.account_id ?? null)?.name ?? null });
function viewPlan(L: LedgerState, p: RawPlan): WeimianLedgerInstallmentPlan {
  const items = L.items.filter(i => i.plan_id === p.id).sort((a, b) => a.installment_number - b.installment_number);
  const posted = items.filter(i => i.status === 'posted'); const left = items.filter(i => i.status !== 'posted');
  const sum = (list: WeimianLedgerInstallmentItem[]) => r2(list.reduce((s, i) => s + i.amount, 0));
  return { ...p, category_name: category(L, p.category_id)?.name ?? null, account_name: account(L, p.account_id)?.name ?? null, items, posted_count: posted.length, posted_amount: sum(posted), remaining_count: left.length, remaining_amount: sum(left) };
}

export function buildLedger(L: LedgerState, period?: string | null): WeimianLedger {
  const t0 = today(); const key = isMonth(period) ? period : t0.slice(0, 7);
  const { start, end } = monthRange(key);
  const month = L.entries.filter(e => within(e, start, end));
  const offset = (new Date(`${t0}T12:00:00`).getDay() - L.settings.week_start_day + 7) % 7;
  const wStart = addDays(t0, -offset); const wEnd = addDays(wStart, 6);
  const week = L.entries.filter(e => within(e, wStart, wEnd));
  const counted = L.accounts.filter(a => a.include_in_net_assets && !a.archived);
  const assets = r2(counted.reduce((s, a) => s + Math.max(0, a.balance), 0));
  const liabilities = r2(counted.reduce((s, a) => s + Math.max(0, -a.balance), 0));
  const byCat = new Map<string, number>();
  month.filter(e => e.kind === 'expense').forEach(e => byCat.set(e.category_id ?? '', r2((byCat.get(e.category_id ?? '') ?? 0) + e.amount)));
  const days: WeimianLedger['reports']['daily'] = [];
  for (let d = start; d <= end; d = addDays(d, 1)) {
    const list = month.filter(e => e.entry_date === d); const income = total(list, 'income'); const expense = total(list, 'expense');
    days.push({ date: d, income, expense, total: r2(income - expense) });
  }
  const sorted = [...L.accounts].sort((a, b) => a.sort_order - b.sort_order);
  return {
    accounts: sorted, visible_accounts: sorted.filter(a => !a.hidden && !a.archived), selectable_accounts: sorted.filter(a => !a.archived),
    categories: [...L.categories].sort((a, b) => a.sort_order - b.sort_order),
    entries: [...L.entries].sort(newestFirst).map(e => viewEntry(L, e)),
    budgets: L.budgets.filter(b => b.period === key).map(b => { const used = spent(L, key, b.category_id); return { ...b, category_name: category(L, b.category_id)?.name ?? null, spent: used, remaining: r2(b.amount - used) }; }),
    savings_goals: L.savings_goals, shopping_items: L.shopping_items,
    templates: [...L.templates].sort((a, b) => a.sort_order - b.sort_order).map(t => viewTemplate(L, t)),
    installment_plans: L.plans.map(p => viewPlan(L, p)), settings: L.settings,
    month: { key, income: total(month, 'income'), expense: total(month, 'expense'), balance: r2(total(month, 'income') - total(month, 'expense')), start, end },
    week: { start: wStart, end: wEnd, income: total(week, 'income'), expense: total(week, 'expense'), balance: r2(total(week, 'income') - total(week, 'expense')) },
    assets: { total: assets, liabilities, net: r2(assets - liabilities) },
    reports: {
      expense_by_category: [...byCat].map(([id, amount]) => { const c = category(L, id); return { category_id: id || null, name: c?.name ?? '未分类', parent_category_name: category(L, c?.parent_id)?.name ?? null, amount }; }).sort((a, b) => b.amount - a.amount),
      daily: days,
    },
  };
}

/** 按请求体生成一笔流水（新建和修改共用），校验失败直接抛 400。 */
function makeEntry(L: LedgerState, body: any, base: Partial<RawEntry> = {}): RawEntry {
  const v = { ...base, ...body };
  const kind = v.kind as Kind;
  if (!['expense', 'income', 'transfer'].includes(kind)) fail(400, '类型只能是支出、收入或转账。');
  const amount = r2(num(v.amount, NaN));
  if (!(amount > 0)) fail(400, '金额要大于 0。');
  const entry: RawEntry = {
    id: base.id ?? '', kind, amount, original_amount: v.original_amount == null || v.original_amount === '' ? null : r2(num(v.original_amount)),
    discount_amount: r2(num(v.discount_amount)), fee_amount: r2(Math.max(0, num(v.fee_amount))), category_id: null, account_id: null,
    from_account_id: null, to_account_id: null, note: text(v.note).slice(0, 200), entry_date: isDay(v.entry_date) ? v.entry_date : today(),
    actor: base.actor ?? 'user', created_at: base.created_at ?? nowSec(),
  };
  if (kind === 'transfer') {
    entry.from_account_id = needAccount(L, v.from_account_id).id; entry.to_account_id = needAccount(L, v.to_account_id).id;
    if (entry.from_account_id === entry.to_account_id) fail(400, '转出和转入不能是同一个账户。');
  } else {
    entry.account_id = v.account_id ? needAccount(L, v.account_id).id : null;
    entry.category_id = v.category_id ? (category(L, v.category_id) || fail(400, '分类不存在。')).id : null;
  }
  return entry;
}

const ledgerWrite = <T>(change: (L: LedgerState, s: GuestState) => T, summary?: string) => mutateGuest(s => {
  const out = change(ledgerOf(s), s);
  if (summary) logActivity(s, 'ledger', summary);
  return out;
});
const P = '/api/relationships/ledger';

// ---------- 总览、导出 ----------
route('GET', P, ({ query }) => ledgerWrite(L => buildLedger(L, query.get('period'))));
route('GET', `${P}/export`, () => ledgerWrite(L => {
  const cell = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [['日期', '类型', '金额', '分类', '账户', '备注'].join(',')];
  [...L.entries].sort(newestFirst).map(e => viewEntry(L, e)).forEach(e => lines.push([e.entry_date, { expense: '支出', income: '收入', transfer: '转账' }[e.kind], e.amount, e.category_name, e.kind === 'transfer' ? `${e.from_account_name}→${e.to_account_name}` : e.account_name, e.note].map(cell).join(',')));
  return new Response(`﻿${lines.join('\n')}`, { headers: { 'Content-Type': 'text/csv;charset=utf-8', 'Content-Disposition': 'attachment; filename="ledger-demo.csv"' } });
}));

// ---------- 账户 ----------
const ACCOUNT_TEXT = ['name', 'kind', 'note'] as const;
const ACCOUNT_NUM = ['balance', 'credit_limit', 'used_limit', 'statement_day', 'repayment_day', 'sort_order'] as const;
const ACCOUNT_FLAG = ['include_in_net_assets', 'hidden', 'archived', 'favorite'] as const;
function patchAccount(a: WeimianLedgerAccount, body: any): void {
  ACCOUNT_TEXT.forEach(k => { if (typeof body?.[k] === 'string') a[k] = body[k].slice(0, 60); });
  ACCOUNT_NUM.forEach(k => { if (body && k in body) (a as any)[k] = body[k] === null || body[k] === '' ? (k === 'balance' || k === 'sort_order' ? 0 : null) : r2(num(body[k])); });
  ACCOUNT_FLAG.forEach(k => { if (body && k in body) a[k] = flag(body[k]); });
}
route('POST', `${P}/accounts`, ({ body }) => ledgerWrite((L, s) => {
  if (!text(body?.name).trim()) fail(400, '账户要有名字。');
  const a: WeimianLedgerAccount = { id: nextGuestId(s, 'acc'), name: '', kind: 'cash', balance: 0, note: '', credit_limit: null, used_limit: null, statement_day: null, repayment_day: null, include_in_net_assets: 1, hidden: 0, archived: 0, favorite: 0, sort_order: L.accounts.length + 1 };
  patchAccount(a, body); L.accounts.push(a); return a;
}, '加了一个账户'));
route('GET', `${P}/accounts/:id`, ({ params: [id] }) => ledgerWrite(L => {
  const a = account(L, id) || fail(404, '账户不存在。');
  return { account: a, entries: L.entries.filter(e => [e.account_id, e.from_account_id, e.to_account_id].includes(id)).sort(newestFirst).map(e => viewEntry(L, e)) };
}));
route('PATCH', `${P}/accounts/:id`, ({ params: [id], body }) => ledgerWrite(L => { const a = account(L, id) || fail(404, '账户不存在。'); patchAccount(a, body); return a; }));
route('DELETE', `${P}/accounts/:id`, ({ params: [id] }) => ledgerWrite(L => {
  account(L, id) || fail(404, '账户不存在。');
  if (L.entries.some(e => [e.account_id, e.from_account_id, e.to_account_id].includes(id)) || L.plans.some(p => p.account_id === id)) fail(400, '这个账户还有流水或分期，先把它归档吧。');
  L.accounts = L.accounts.filter(a => a.id !== id); return { ok: true };
}, '删了一个账户'));

// ---------- 流水、转账 ----------
route('POST', `${P}/entries`, ({ body }) => ledgerWrite((L, s) => { const e = { ...makeEntry(L, body), id: nextGuestId(s, 'le') }; L.entries.push(e); apply(L, e, 1); return { ok: true, id: e.id }; }, '记了一笔账'));
route('POST', `${P}/transfers`, ({ body }) => ledgerWrite((L, s) => { const e = { ...makeEntry(L, { ...body, kind: 'transfer' }), id: nextGuestId(s, 'le') }; L.entries.push(e); apply(L, e, 1); return { ok: true, id: e.id }; }, '记了一笔转账'));
route('PATCH', `${P}/entries/:id`, ({ params: [id], body }) => ledgerWrite(L => {
  const old = L.entries.find(e => e.id === id) || fail(404, '这笔账不存在。');
  apply(L, old, -1);
  let next: RawEntry;
  try { next = makeEntry(L, body, old); } catch (error) { apply(L, old, 1); throw error; }
  L.entries = L.entries.map(e => (e.id === id ? next : e)); apply(L, next, 1);
  return { ok: true, id };
}, '改了一笔账'));
route('DELETE', `${P}/entries/:id`, ({ params: [id] }) => ledgerWrite(L => {
  const old = L.entries.find(e => e.id === id) || fail(404, '这笔账不存在。');
  apply(L, old, -1); L.entries = L.entries.filter(e => e.id !== id);
  L.items.forEach(i => { if (i.entry_id === id) { i.status = 'scheduled'; i.entry_id = null; } });
  return { ok: true };
}, '删了一笔账'));

// ---------- 分类 ----------
route('POST', `${P}/categories`, ({ body }) => ledgerWrite((L, s) => {
  const name = text(body?.name).trim() || fail(400, '分类要有名字。');
  const parent = body?.parent_id ? category(L, body.parent_id) || fail(400, '上级分类不存在。') : undefined;
  const c: WeimianLedgerCategory = { id: nextGuestId(s, 'cat'), name, kind: parent?.kind ?? (body?.kind === 'income' ? 'income' : 'expense'), parent_id: parent?.id ?? null, icon: text(body?.icon), sort_order: L.categories.length + 1 };
  L.categories.push(c); return c;
}));
route('PATCH', `${P}/categories/:id`, ({ params: [id], body }) => ledgerWrite(L => {
  const c = category(L, id) || fail(404, '分类不存在。');
  if (typeof body?.name === 'string' && body.name.trim()) c.name = body.name.trim();
  if (typeof body?.icon === 'string') c.icon = body.icon;
  if (body && 'sort_order' in body) c.sort_order = num(body.sort_order, c.sort_order);
  if (body && 'parent_id' in body) c.parent_id = optId(body.parent_id) === id ? c.parent_id : optId(body.parent_id);
  return c;
}));
route('POST', `${P}/categories/:id/delete`, ({ params: [id], body }) => ledgerWrite(L => {
  category(L, id) || fail(404, '分类不存在。');
  const gone = new Set([id, ...L.categories.filter(c => c.parent_id === id).map(c => c.id)]);
  const target = [body?.target_category_id, body?.move_to, body?.replacement_id, body?.to_category_id].map(optId).find(x => x && !gone.has(x) && category(L, x)) ?? null;
  const drop = /delete|remove/.test(text(body?.strategy));
  let affected = 0;
  L.entries = L.entries.filter(e => { if (!e.category_id || !gone.has(e.category_id)) return true; affected += 1; if (drop) { apply(L, e, -1); return false; } e.category_id = target; return true; });
  L.templates.forEach(t => { if (t.category_id && gone.has(t.category_id)) t.category_id = target; });
  L.budgets = L.budgets.filter(b => !b.category_id || !gone.has(b.category_id));
  L.categories = L.categories.filter(c => !gone.has(c.id));
  return { ok: true, affected_entries: affected };
}, '删了一个分类'));

// ---------- 预算 ----------
route('PUT', `${P}/budgets`, ({ body }) => ledgerWrite((L, s) => {
  const period = isMonth(body?.period) ? body.period : today().slice(0, 7); const category_id = optId(body?.category_id);
  const amount = r2(num(body?.amount, NaN)); if (!(amount >= 0)) fail(400, '预算金额不对。');
  let b = L.budgets.find(x => x.period === period && x.category_id === category_id);
  if (!b) { b = { id: nextGuestId(s, 'lb'), period, category_id, amount }; L.budgets.push(b); } else b.amount = amount;
  return { ok: true, id: b.id };
}, '调了预算'));
route('POST', `${P}/budgets/carry`, ({ body }) => ledgerWrite((L, s) => {
  const period = isMonth(body?.to_period) ? body.to_period : isMonth(body?.period) ? body.period : today().slice(0, 7); const category_id = optId(body?.category_id);
  const prevKey = isMonth(body?.from_period) ? body.from_period : shiftMonth(period, -1);
  const prev = L.budgets.find(b => b.period === prevKey && b.category_id === category_id) || fail(400, '上个月没有这项预算，没法结转。');
  const left = r2(prev.amount - spent(L, prevKey, category_id)); if (left <= 0) fail(400, '上个月这项预算没有剩余。');
  const want = r2(num(body?.amount, 0)); if (want > left) fail(400, `最多只能结转 ${left} 元。`); const moved = want > 0 ? want : left;
  let b = L.budgets.find(x => x.period === period && x.category_id === category_id);
  if (!b) { b = { id: nextGuestId(s, 'lb'), period, category_id, amount: 0 }; L.budgets.push(b); }
  b.amount = r2(b.amount + moved);
  const carry = { id: nextGuestId(s, 'lbc'), budget_id: b.id, amount: moved }; L.carries.push(carry);
  return { ok: true, id: carry.id, amount: moved };
}, '结转了预算'));
route('POST', `${P}/budgets/carry/:id/undo`, ({ params: [id] }) => ledgerWrite(L => {
  const c = L.carries.find(x => x.id === id) || fail(404, '没找到这次结转。');
  const b = L.budgets.find(x => x.id === c.budget_id); if (b) b.amount = r2(Math.max(0, b.amount - c.amount));
  L.carries = L.carries.filter(x => x.id !== id); return { ok: true };
}));

// ---------- 设置 ----------
route('GET', `${P}/settings`, () => ledgerWrite(L => L.settings));
route('PUT', `${P}/settings`, ({ body }) => ledgerWrite(L => {
  const st = L.settings;
  if (body && 'month_start_day' in body) st.month_start_day = Math.max(1, Math.min(28, Math.round(num(body.month_start_day, 1))));
  if (body && 'week_start_day' in body) st.week_start_day = num(body.week_start_day) === 0 ? 0 : 1;
  (['expense_color', 'income_color', 'home_theme_image'] as const).forEach(k => { if (typeof body?.[k] === 'string') st[k] = body[k]; });
  if (body && 'home_theme_height' in body) st.home_theme_height = Math.max(80, Math.min(400, num(body.home_theme_height, 160)));
  if (body?.home_card_fields && typeof body.home_card_fields === 'object') st.home_card_fields = { ...st.home_card_fields, ...body.home_card_fields };
  return { ok: true, ...st };
}));

// ---------- 模板 ----------
route('GET', `${P}/templates`, ({ query }) => ledgerWrite(L => ({ items: L.templates.filter(t => !query.get('kind') || t.kind === query.get('kind')).sort((a, b) => a.sort_order - b.sort_order).map(t => viewTemplate(L, t)) })));
function patchTemplate(L: LedgerState, t: RawTemplate, body: any): void {
  if (typeof body?.name === 'string') t.name = body.name.slice(0, 40);
  if (body?.kind === 'expense' || body?.kind === 'income') t.kind = body.kind;
  if (body && 'category_id' in body) t.category_id = body.category_id ? (category(L, body.category_id) || fail(400, '分类不存在。')).id : null;
  if (body && 'account_id' in body) t.account_id = body.account_id ? needAccount(L, body.account_id).id : null;
  if (typeof body?.note === 'string') t.note = body.note;
  if (body && 'amount' in body) t.amount = body.amount === null || body.amount === '' ? null : r2(num(body.amount));
  if (body && 'include_amount' in body) t.include_amount = flag(body.include_amount);
  if (body && 'sort_order' in body) t.sort_order = num(body.sort_order, t.sort_order);
}
route('POST', `${P}/templates`, ({ body }) => ledgerWrite((L, s) => {
  if (!text(body?.name).trim()) fail(400, '模板要有名字。');
  const t: RawTemplate = { id: nextGuestId(s, 'ltp'), name: '', kind: 'expense', category_id: null, account_id: null, note: '', amount: null, include_amount: 0, sort_order: L.templates.length + 1 };
  patchTemplate(L, t, body); L.templates.push(t); return viewTemplate(L, t);
}));
route('PATCH', `${P}/templates/:id`, ({ params: [id], body }) => ledgerWrite(L => { const t = L.templates.find(x => x.id === id) || fail(404, '模板不存在。'); patchTemplate(L, t, body); return viewTemplate(L, t); }));
route('DELETE', `${P}/templates/:id`, ({ params: [id] }) => ledgerWrite(L => { L.templates = L.templates.filter(t => t.id !== id); return { ok: true }; }));

// ---------- 分期 ----------
route('POST', `${P}/installments`, ({ body }) => ledgerWrite((L, s) => {
  const total_amount = r2(num(body?.total_amount, NaN)); const count = Math.round(num(body?.installment_count, NaN));
  if (!(total_amount > 0)) fail(400, '总金额要大于 0。');
  if (!(count >= 1 && count <= 60)) fail(400, '期数要在 1 到 60 之间。');
  const plan: RawPlan = {
    id: nextGuestId(s, 'lip'), name: text(body?.name).trim() || '分期', kind: body?.kind === 'income' ? 'income' : 'expense', total_amount, installment_count: count,
    first_due_date: isDay(body?.first_due_date) ? body.first_due_date : today(), account_id: needAccount(L, body?.account_id).id,
    category_id: body?.category_id ? (category(L, body.category_id) || fail(400, '分类不存在。')).id : null, note: text(body?.note),
  };
  L.plans.push(plan); L.items.push(...planItems(plan)); return viewPlan(L, plan);
}, '加了一个分期'));
route('PATCH', `${P}/installments/items/:id`, ({ params: [id], body }) => ledgerWrite(L => {
  const item = L.items.find(i => i.id === id) || fail(404, '这一期不存在。');
  if (item.status === 'posted') fail(400, '这一期已经入账，先删掉那笔账再改。');
  if (isDay(body?.due_date)) item.due_date = body.due_date;
  if (body && 'amount' in body) { const a = r2(num(body.amount, NaN)); if (!(a > 0)) fail(400, '金额要大于 0。'); item.amount = a; }
  return item;
}));
route('POST', `${P}/installments/items/:id/post`, ({ params: [id] }) => ledgerWrite((L, s) => {
  const item = L.items.find(i => i.id === id) || fail(404, '这一期不存在。');
  if (item.status === 'posted') fail(400, '这一期已经入账了。');
  const plan = L.plans.find(p => p.id === item.plan_id) || fail(404, '分期不存在。');
  const e = { ...makeEntry(L, { kind: plan.kind, amount: item.amount, account_id: plan.account_id, category_id: plan.category_id, note: `${plan.name} 第${item.installment_number}期`, entry_date: item.due_date }), id: nextGuestId(s, 'le') };
  L.entries.push(e); apply(L, e, 1); item.status = 'posted'; item.entry_id = e.id;
  return { ok: true, id: item.id, entry_id: e.id };
}, '分期入账一期'));
route('DELETE', `${P}/installments/:id`, ({ params: [id] }) => ledgerWrite(L => { L.plans = L.plans.filter(p => p.id !== id); L.items = L.items.filter(i => i.plan_id !== id); return { ok: true }; }, '删了一个分期'));

// ---------- 存钱目标、购物清单 ----------
route('POST', `${P}/savings-goals`, ({ body }) => ledgerWrite((L, s) => {
  const name = text(body?.name).trim() || fail(400, '目标要有名字。'); const target = r2(num(body?.target_amount, NaN));
  if (!(target > 0)) fail(400, '目标金额要大于 0。');
  const g: WeimianSavingsGoal = { id: nextGuestId(s, 'lsg'), name, target_amount: target, saved_amount: r2(Math.max(0, num(body?.saved_amount))), target_date: isDay(body?.target_date) ? body.target_date : null, note: text(body?.note), completed: 0 };
  g.completed = g.saved_amount >= g.target_amount ? 1 : 0; L.savings_goals.push(g); return { ok: true, id: g.id };
}, '加了一个存钱目标'));
route('PATCH', `${P}/savings-goals/:id`, ({ params: [id], body }) => ledgerWrite(L => {
  const g = L.savings_goals.find(x => x.id === id) || fail(404, '目标不存在。');
  if (typeof body?.name === 'string' && body.name.trim()) g.name = body.name.trim();
  if (body && 'target_amount' in body) g.target_amount = r2(Math.max(0.01, num(body.target_amount, g.target_amount)));
  if (body && 'saved_amount' in body) g.saved_amount = r2(Math.max(0, num(body.saved_amount, g.saved_amount)));
  const add = num(body?.add_amount ?? body?.deposit_amount ?? body?.deposit, 0); if (add) g.saved_amount = r2(Math.max(0, g.saved_amount + add));
  if (body && 'target_date' in body) g.target_date = isDay(body.target_date) ? body.target_date : null;
  if (typeof body?.note === 'string') g.note = body.note;
  g.completed = body && 'completed' in body ? flag(body.completed) : g.saved_amount >= g.target_amount ? 1 : 0;
  return { ok: true };
}));
route('POST', `${P}/shopping-items`, ({ body }) => ledgerWrite((L, s) => {
  const name = text(body?.name).trim() || fail(400, '要买什么？');
  const item: WeimianShoppingItem = { id: nextGuestId(s, 'lsi'), name, estimated_amount: r2(Math.max(0, num(body?.estimated_amount))), quantity: Math.max(1, Math.round(num(body?.quantity, 1))), note: text(body?.note), purchased: 0, created_by: 'user' };
  L.shopping_items.push(item); return { ok: true, id: item.id };
}));
route('PATCH', `${P}/shopping-items/:id`, ({ params: [id], body }) => ledgerWrite(L => {
  const item = L.shopping_items.find(x => x.id === id) || fail(404, '清单里没有这一项。');
  if (typeof body?.name === 'string' && body.name.trim()) item.name = body.name.trim();
  if (body && 'estimated_amount' in body) item.estimated_amount = r2(Math.max(0, num(body.estimated_amount)));
  if (body && 'quantity' in body) item.quantity = Math.max(1, Math.round(num(body.quantity, 1)));
  if (typeof body?.note === 'string') item.note = body.note;
  if (body && 'purchased' in body) item.purchased = flag(body.purchased);
  return { ok: true };
}));
