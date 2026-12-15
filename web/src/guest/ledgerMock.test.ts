import { beforeEach, describe, expect, it } from 'vitest';
import { handleGuestRequest } from './index';
import { __setGuestBackendForTests, memoryBackend, resetGuestData, type GuestBackend } from './store';
import { dayOf, nowSec } from './seed';

let backend: GuestBackend;
const call = async (path: string, method = 'GET', body?: unknown) => {
  const res = await handleGuestRequest(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res) throw new Error('没有被游客模式接管');
  return res;
};
const data = async (path: string, method = 'GET', body?: unknown) => (await call(path, method, body)).json();
const reload = () => __setGuestBackendForTests(backend);
const L = '/api/relationships/ledger';
const balance = async (id: string) => (await data(L)).accounts.find((a: any) => a.id === id).balance as number;
const shiftMonth = (key: string, n: number) => { const [y, m] = key.split('-').map(Number); const d = new Date(y, m - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; };

beforeEach(() => { backend = memoryBackend(); __setGuestBackendForTests(backend); });

describe('游客模式 · 记账本', () => {
  it('第一次打开自动生成虚构的示例账本', async () => {
    const ledger = await data(L);
    expect(ledger.accounts.length).toBeGreaterThan(0);
    expect(ledger.entries.length).toBeGreaterThan(0);
    expect(ledger.categories.some((c: any) => c.kind === 'income')).toBe(true);
    expect(ledger.accounts.find((a: any) => a.id === 'acc-credit').kind).toBe('credit_card');
    expect(ledger.month.key).toBe(dayOf(nowSec()).slice(0, 7));
    expect(ledger.installment_plans[0].items).toHaveLength(6);
  });

  it('记一笔支出改余额，刷新后还在，删掉后余额退回，重置后回到示例', async () => {
    const before = await balance('acc-cash');
    const { id } = await data(`${L}/entries`, 'POST', { kind: 'expense', amount: 10, account_id: 'acc-cash', category_id: 'cat-food', note: '测试' });
    expect(await balance('acc-cash')).toBe(before - 10);
    reload();
    expect((await data(L)).entries.some((e: any) => e.id === id && e.category_name === '餐饮')).toBe(true);
    await data(`${L}/entries/${id}`, 'DELETE');
    expect(await balance('acc-cash')).toBe(before);
    await data(`${L}/entries`, 'POST', { kind: 'income', amount: 99, account_id: 'acc-cash' });
    await resetGuestData(); reload();
    expect(await balance('acc-cash')).toBe(before);
  });

  it('转账两边余额都变；同一账户或金额不对时给出明确提示', async () => {
    const from = await balance('acc-bank'); const to = await balance('acc-wallet');
    await data(`${L}/transfers`, 'POST', { amount: 50, from_account_id: 'acc-bank', to_account_id: 'acc-wallet' });
    expect(await balance('acc-bank')).toBe(from - 50);
    expect(await balance('acc-wallet')).toBe(to + 50);
    const same = await call(`${L}/transfers`, 'POST', { amount: 5, from_account_id: 'acc-bank', to_account_id: 'acc-bank' });
    expect(same.status).toBe(400);
    expect((await same.json()).detail).toContain('同一个账户');
    expect((await call(`${L}/entries`, 'POST', { kind: 'expense', amount: 0 })).status).toBe(400);
  });

  it('删除分类（uncategorize）把流水改成未分类，不删流水', async () => {
    const count = (await data(L)).entries.length;
    const r = await data(`${L}/categories/cat-fun/delete`, 'POST', { strategy: 'uncategorize' });
    expect(r.affected_entries).toBeGreaterThan(0);
    const after = await data(L);
    expect(after.entries).toHaveLength(count);
    expect(after.categories.some((c: any) => c.id === 'cat-fun')).toBe(false);
  });

  it('预算按页面传的 from_period/to_period/amount 结转，可以撤销', async () => {
    const month = (await data(L)).month.key; const prev = shiftMonth(month, -1);
    await data(`${L}/budgets`, 'PUT', { period: prev, category_id: null, amount: 100000 });
    const carry = await data(`${L}/budgets/carry`, 'POST', { from_period: prev, to_period: month, amount: 12, category_id: null });
    expect(carry.amount).toBe(12);
    const total = () => data(L).then(x => x.budgets.find((b: any) => b.category_id === null).amount);
    expect(await total()).toBe(1512);
    await data(`${L}/budgets/carry/${carry.id}/undo`, 'POST');
    expect(await total()).toBe(1500);
    expect((await call(`${L}/budgets/carry`, 'POST', { from_period: prev, to_period: month, amount: 10000000 })).status).toBe(400);
  });

  it('分期入账一期会生成流水；存钱目标、购物清单、模板、导出都能用', async () => {
    const plan = (await data(L)).installment_plans[0];
    const item = plan.items.find((i: any) => i.status === 'scheduled');
    const posted = await data(`${L}/installments/items/${item.id}/post`, 'POST');
    const after = await data(L);
    expect(after.installment_plans[0].posted_count).toBe(plan.posted_count + 1);
    expect(after.entries.some((e: any) => e.id === posted.entry_id)).toBe(true);

    await data(`${L}/savings-goals/lsg-1`, 'PATCH', { saved_amount: 800 });
    await data(`${L}/shopping-items/lsi-1`, 'PATCH', { purchased: true });
    await data(`${L}/templates`, 'POST', { name: '奶茶', kind: 'expense', amount: 15, include_amount: 1 });
    const x = await data(L);
    expect(x.savings_goals.find((g: any) => g.id === 'lsg-1').completed).toBe(1);
    expect(x.shopping_items.find((i: any) => i.id === 'lsi-1').purchased).toBe(1);
    expect(x.templates.some((t: any) => t.name === '奶茶')).toBe(true);

    const csv = await (await call(`${L}/export`)).text();
    expect(csv).toContain('日期,类型,金额');
  });
});
