import { describe, expect, it } from 'vitest';
import type { VocabWord } from '../lib/studyBackend';
import {
  addResultText, clockText, dueText, durShort, gradeFront, leftText, nextSeenText, phoneNotice, rangeText, restoreFront,
  resumeSession, sessionTotal, setByText, startSession,
} from './studyLogic';

const w = (id: string, box = 0, due_at = 0): VocabWord => ({
  id, word: id, meaning: `${id}的意思`, source: '', example: '', added_by: 'user', box, due_at, reviews: 0, correct: 0, lapses: 0,
  introduced_on: null, last_reviewed_at: null, status: box === 0 ? 'new' : 'learning',
});
const ids = (s: { queue: VocabWord[] }) => s.queue.map(x => x.id);

describe('review session', () => {
  it('due words first, then new; duplicates once', () => {
    const s = startSession('2026-11-01', [w('a', 1), w('b', 2)], [w('c'), w('a', 1)]);
    expect(ids(s)).toEqual(['a', 'b', 'c']);
    expect(sessionTotal(s)).toBe(3);
  });

  it('know moves on, forgot comes back at the end and grows the total', () => {
    let s = startSession('d', [w('a', 1)], [w('b'), w('c')]);
    s = gradeFront(s, 'know');
    expect(ids(s)).toEqual(['b', 'c']);
    s = gradeFront(s, 'forgot');
    expect(ids(s)).toEqual(['c', 'b']);
    expect(s.done).toBe(2);
    expect(sessionTotal(s)).toBe(4);
    s = gradeFront(gradeFront(s, 'fuzzy'), 'know');
    expect(s.queue).toEqual([]);
    expect(gradeFront(s, 'know')).toBe(s);
  });

  it('undo puts the word back in front and drops the forgot copy', () => {
    let s = startSession('d', [], [w('a'), w('b')]);
    s = gradeFront(s, 'forgot');
    expect(ids(s)).toEqual(['b', 'a']);
    s = restoreFront(s, w('a'));
    expect(ids(s)).toEqual(['a', 'b']);
    expect(s.done).toBe(0);
    // 撤销一张已经过去的：回到最前面。
    s = restoreFront(gradeFront(s, 'know'), w('a'));
    expect(ids(s)).toEqual(['a', 'b']);
    // 撤销的是这一轮之前评的词：也放到前面，次数不会变成负的。
    expect(restoreFront(startSession('d', [], []), w('z')).done).toBe(0);
  });

  it('resume keeps progress and order for the same day, drops graded-elsewhere, appends new', () => {
    let cached = startSession('d1', [w('a', 1)], [w('b'), w('c')], 10);
    cached = gradeFront(cached, 'know');
    cached = gradeFront(cached, 'forgot'); // queue: c, b
    const resumed = resumeSession(cached, 'd1', [w('b', 1)], [w('d')]);
    // c 在服务器上已经没有了（别处评过），b 留着、换成服务器上的新状态，d 是新冒出来的。
    expect(ids(resumed)).toEqual(['b', 'd']);
    expect(resumed.queue[0].box).toBe(1);
    expect(resumed.done).toBe(2);
    expect(resumed.extra).toBe(10);
    const nextDay = resumeSession(cached, 'd2', [w('x', 1)], []);
    expect(nextDay.done).toBe(0);
    expect(nextDay.extra).toBe(0);
    expect(ids(resumeSession(null, 'd1', [], [w('n')]))).toEqual(['n']);
  });
});

describe('vocab text', () => {
  const now = new Date(2026, 10, 1, 21, 0);
  const at = (d: number, h = 4) => new Date(2026, 10, d, h, 0).getTime() / 1000;

  it('says when a word comes back', () => {
    expect(nextSeenText(w('a', 0), 'know')).toBe('明天');
    expect(nextSeenText(w('a', 2), 'know')).toBe('4天后');
    expect(nextSeenText(w('a', 6), 'know')).toBe('30天后');
    expect(nextSeenText(w('a', 3), 'fuzzy')).toBe('明天');
    expect(nextSeenText(w('a', 3), 'forgot')).toBe('这轮再来');
  });

  it('due text in the word list', () => {
    expect(dueText(w('a', 0), now)).toBe('还没学');
    expect(dueText(w('a', 1, at(1)), now)).toBe('今天复习');
    expect(dueText(w('a', 1, at(2)), now)).toBe('明天复习');
    expect(dueText(w('a', 2, at(5)), now)).toBe('4天后复习');
    expect(dueText(w('a', 5, at(20)), now)).toBe('11月20日复习');
  });

  it('add result sentence', () => {
    expect(addResultText({ added: ['a', 'b'], existing: [], invalid: [] })).toBe('新加了 2 个');
    expect(addResultText({ added: [], existing: [{ word: 'x' }], invalid: ['中文'] })).toBe('没有新加的词；1 个本来就有，没动：x；没认出：中文');
  });
});

describe('pause text', () => {
  const now = new Date(2026, 10, 1, 21, 0);
  const sec = now.getTime() / 1000;

  it('time left rounds up to whole minutes', () => {
    expect(leftText(sec + 30, sec)).toBe('1 分钟');
    expect(leftText(sec + 45 * 60, sec)).toBe('45 分钟');
    expect(leftText(sec + 120 * 60, sec)).toBe('2 小时');
    expect(leftText(sec + 125 * 60 - 10, sec)).toBe('2 小时 5 分');
    expect(leftText(sec - 5, sec)).toBe('到时间了');
  });

  it('clock and range text', () => {
    expect(clockText(sec + 30 * 60, now)).toBe('21:30');
    expect(clockText(sec + 4 * 3600, now)).toBe('明天 01:00');
    expect(rangeText({ started_at: sec - 3600, until: sec - 1800 }, now)).toBe('今天 20:00–20:30');
    expect(rangeText({ started_at: sec - 86400, until: sec - 86400 + 600 }, now)).toBe('10月31日 21:00–21:10');
    expect(rangeText({ started_at: null, until: null }, now)).toBe('');
  });

  it('short durations for app chips', () => {
    expect(durShort(25)).toBe('25分钟');
    expect(durShort(60)).toBe('1小时');
    expect(durShort(65)).toBe('1小时5分');
    expect(durShort(0)).toBe('不到1分钟');
  });

  it('who set it uses the configured name', () => {
    expect(setByText({ set_by: 'user' }, { companion: '阿眠' })).toBe('我设的');
    expect(setByText({ set_by: 'companion' }, { companion: '阿眠' })).toBe('阿眠设的');
    expect(setByText({ set_by: 'other' }, { companion: '阿眠' })).toBe('别处设的');
  });

  it('phone notices block pausing only when it cannot work', () => {
    expect(phoneNotice({ state: 'ready', last_report: '刚刚', stale: false })).toBeNull();
    expect(phoneNotice({ state: 'unknown', last_report: '', stale: false })).toBeNull();
    expect(phoneNotice({ state: 'offline', last_report: '', stale: false })?.canPause).toBe(false);
    expect(phoneNotice({ state: 'no_accessibility', last_report: '', stale: false })).toMatchObject({ canPause: false, steps: true });
    expect(phoneNotice({ state: 'old_app', last_report: '', stale: false })?.title).toContain('版本太旧');
    expect(phoneNotice({ state: 'ready', last_report: '3小时前', stale: true })).toMatchObject({ canPause: true, title: '手机3小时前上报' });
  });
});


import { diffAnswer } from './studyLogic';

describe('diffAnswer', () => {
  it('全对：忽略大小写和标点', () => {
    const r = diffAnswer('Make full use of', 'make full use of');
    expect(r.allRight).toBe(true);
    expect(r.extra).toEqual([]);
  });
  it('漏词和错词会标出来，多写的词单独列', () => {
    const r = diffAnswer('make use of it', 'make full use of');
    expect(r.parts.map(p => p.ok)).toEqual([true, false, true, true]);
    expect(r.extra).toEqual(['it']);
    expect(r.allRight).toBe(false);
  });
  it('省略号和 sb./sth. 这类写法不会误判', () => {
    expect(diffAnswer('be fond of sb', 'be fond of sb./sth.').parts.every(p => p.ok)).toBe(true);
    expect(diffAnswer('it is said that', 'It is said that...').allRight).toBe(true);
    expect(diffAnswer('a', 'a ...').allRight).toBe(true);
    expect(diffAnswer('be fond of sth', 'be fond of sb./sth.').allRight).toBe(true);
    expect(diffAnswer('be fond of sb./sth.', 'be fond of sb./sth.').allRight).toBe(true);
    expect(diffAnswer('be fond of him', 'be fond of sb./sth.').allRight).toBe(false);
  });
  it('空答案全部算错', () => {
    const r = diffAnswer('', 'thrive here');
    expect(r.parts.map(p => p.ok)).toEqual([false, false]);
  });
});

describe('考前提前词（t6g）', () => {
  it('顺序是平时复习 → 新词 → 提前词，重复的只出一次', () => {
    const s = startSession('d', [w('a', 1)], [w('b')], 0, [w('x', 5), w('a', 1)]);
    expect(ids(s)).toEqual(['a', 'b', 'x']);
    expect(sessionTotal(s)).toBe(3);
  });
  it('不传提前词和原来一样', () => {
    expect(ids(startSession('d', [w('a', 1)], [w('b')]))).toEqual(['a', 'b']);
  });
  it('中途回来：没评完的接着出，新冒出来的提前词排在最后', () => {
    let s = startSession('d', [w('a', 1), w('b', 1)], [w('c')], 0, [w('x', 5)]);
    s = gradeFront(s, 'know');
    const resumed = resumeSession(s, 'd', [w('b', 1), w('n', 1)], [w('c')], [w('x', 5), w('y', 5)]);
    expect(ids(resumed)).toEqual(['b', 'c', 'x', 'n', 'y']);
    expect(resumed.done).toBe(1);
  });
  it('换了一天按新顺序重排', () => {
    const s = startSession('d1', [w('a', 1)], [], 0, [w('x', 5)]);
    expect(ids(resumeSession(s, 'd2', [w('b', 1)], [w('c')], [w('y', 5)]))).toEqual(['b', 'c', 'y']);
  });
});
