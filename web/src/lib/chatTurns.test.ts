import { describe, expect, it } from 'vitest';
import { isTurnEnd, isTurnEndNewestFirst } from './chatTurns';

type Role = 'user' | 'assistant';
const list = (...roles: Role[]) => roles.map(role => ({ role }));

describe('isTurnEnd：时间戳只挂在每一轮的最后一条上', () => {
  it('伴侣一次回复拆成几个气泡，只有最后一个算这一轮的结尾', () => {
    const m = list('user', 'assistant', 'assistant', 'assistant');
    expect(m.map((_, i) => isTurnEnd(m, i))).toEqual([true, false, false, true]);
  });

  it('用户连着发几条也只在最后一条显示', () => {
    const m = list('user', 'user', 'assistant', 'user');
    expect(m.map((_, i) => isTurnEnd(m, i))).toEqual([false, true, true, true]);
  });

  it('列表只有一条时它就是结尾', () => {
    expect(isTurnEnd(list('assistant'), 0)).toBe(true);
  });

  it('越界下标不显示', () => {
    const m = list('user', 'assistant');
    expect(isTurnEnd(m, -1)).toBe(false);
    expect(isTurnEnd(m, 2)).toBe(false);
    expect(isTurnEnd([], 0)).toBe(false);
  });
});

type Actor = 'user' | 'companion';
const entries = (...actors: Actor[]) => actors.map(actor => ({ actor }));
const byActor = (e: { actor: Actor }) => e.actor;

describe('isTurnEndNewestFirst：倒序列表（账本）里一轮的最后一条是这一段的第一条', () => {
  it('伴侣连记三笔（最新在前），只有最上面那笔显示时间', () => {
    const e = entries('companion', 'companion', 'companion', 'user');
    expect(e.map((_, i) => isTurnEndNewestFirst(e, i, byActor))).toEqual([true, false, false, true]);
  });

  it('换人就是新的一轮', () => {
    const e = entries('user', 'companion', 'user', 'user');
    expect(e.map((_, i) => isTurnEndNewestFirst(e, i, byActor))).toEqual([true, true, true, false]);
  });

  it('只有一条时它就是结尾', () => {
    expect(isTurnEndNewestFirst(entries('user'), 0, byActor)).toBe(true);
  });

  it('越界下标不显示', () => {
    const e = entries('user', 'companion');
    expect(isTurnEndNewestFirst(e, -1, byActor)).toBe(false);
    expect(isTurnEndNewestFirst(e, 2, byActor)).toBe(false);
    expect(isTurnEndNewestFirst([], 0, byActor)).toBe(false);
  });
});
