import type { WeimianMessage } from './weimianBackend';

/**
 * 一轮 = 同一个人连着发的几条（伴侣一次回复常拆成好几个气泡）。
 * 下一条换人了，或者已经是列表最后一条，就是这一轮的最后一条——时间戳只挂在这条上。
 */
export function isTurnEnd(messages: Pick<WeimianMessage, 'role'>[], index: number): boolean {
  if (index < 0 || index >= messages.length) return false;
  return index === messages.length - 1 || messages[index + 1].role !== messages[index].role;
}

/**
 * 倒序列表（最新在最前，比如账本）的同一判断：按时间算一轮的最后一条，是这一段在列表里的第一条。
 * 所以是列表第一条，或者上面那条换了人，就算一轮的结尾。
 */
export function isTurnEndNewestFirst<T>(items: T[], index: number, who: (item: T) => string): boolean {
  if (index < 0 || index >= items.length) return false;
  return index === 0 || who(items[index - 1]) !== who(items[index]);
}
