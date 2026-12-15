"""她话里说到的日子：「上周三」「去年 12 月」「3 月 4 号」「前天」→ 具体的日期区间（北京时间）。

自动召回用：话里点了日子，就把那几天的记忆也拿去重排（recall.py 第 9 点）。只认说得出范围的说法；
「今天」不算（今天的事本来就在聊天里），「最近」「上次」这种没有范围的也不算。不调模型。
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
NUM = r"(\d{1,4}|[零〇一二两三四五六七八九十]{1,3})"
WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6, "末": 5}
WEEK = r"(?:周|星期|礼拜)"


def number(text: str) -> int | None:
    """"12" / "十二" / "二十一" / "三" → 整数；认不出返回 None。"""
    if text.isdigit():
        return int(text)
    if not text or any(ch not in DIGITS and ch != "十" for ch in text):
        return None
    if "十" not in text:
        return DIGITS[text] if len(text) == 1 else None
    head, _, tail = text.partition("十")
    tens = DIGITS[head] if head else 1
    return tens * 10 + (DIGITS[tail] if tail else 0)


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _safe(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


PART = r"(上旬|中旬|下旬|月初|月中|月底|月末|初|中|底|末)?"


def _part(start: date, end: date, part: str | None) -> tuple[date, date]:
    """月初/上旬 = 1~10 号，月中/中旬 = 11~20 号，月底/下旬 = 21 号到月末。"""
    if not part:
        return start, end
    if part in ("上旬", "月初", "初"):
        return start, start.replace(day=10)
    if part in ("中旬", "月中", "中"):
        return start.replace(day=11), start.replace(day=20)
    return start.replace(day=21), end


FIXED_DAYS = {"元旦": ((1, 1), (1, 1)), "情人节": ((2, 14), (2, 14)), "国庆": ((10, 1), (10, 7)),
              "平安夜": ((12, 24), (12, 24)), "圣诞": ((12, 25), (12, 25))}      # 只收公历固定的；农历节日不猜


def _back_months(today: date, n: int) -> tuple[int, int]:
    index = today.year * 12 + today.month - 1 - n
    return index // 12, index % 12 + 1


def spans(text: str, today: date) -> list[tuple[str, date, date]]:
    """返回 [(话里的原词, 起, 止)]，按在话里出现的先后；同一段文字只认一种说法（长的优先）。"""
    found: list[tuple[int, int, str, date, date]] = []

    def add(m: re.Match, start: date | None, end: date | None) -> None:
        if start is None or end is None or start > end or start > today:
            return                                    # 认不出，或者说的是以后的日子（召回只找过去的）
        if any(m.start() < e and s < m.end() for s, e, *_ in found):
            return
        found.append((m.start(), m.end(), m.group(0), start, min(end, today)))

    monday = today - timedelta(days=today.weekday())
    # 完整日期：2026-11-03 / 2026年11月3日 / 2026年11月
    for m in re.finditer(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})[日号]?", text):
        d = _safe(int(m[1]), int(m[2]), int(m[3]))
        add(m, d, d)
    for m in re.finditer(r"(\d{4})年" + NUM + "月(?:份)?" + PART, text):
        month = number(m[2])
        if month and 1 <= month <= 12:
            add(m, *_part(*_month(int(m[1]), month), m[3]))
    # 去年/前年/今年 + 几月(几号)
    for m in re.finditer(r"(今年|去年|前年)" + NUM + "月(?:份)?(?:" + NUM + "[日号]|" + PART + ")", text):
        year = today.year - {"今年": 0, "去年": 1, "前年": 2}[m[1]]
        month, day = number(m[2]), number(m[3]) if m[3] else None
        if not month or not 1 <= month <= 12:
            continue
        if day:
            d = _safe(year, month, day)
            add(m, d, d)
        else:
            add(m, *_part(*_month(year, month), m[4]))
    # 几月几号（没说年份：今年的，还没到就算去年的）
    for m in re.finditer(NUM + "月" + NUM + "[日号]", text):
        month, day = number(m[1]), number(m[2])
        if month and day and 1 <= month <= 12:
            d = _safe(today.year, month, day)
            if d and d > today:
                d = _safe(today.year - 1, month, day)
            add(m, d, d)
    # 上周三 / 这周一 / 上上周 / 上周
    for m in re.finditer(r"(上上|上个?|这个?|本)" + WEEK + r"([一二三四五六日天末])?", text):
        back = {"上上": 2, "上": 1, "上个": 1}.get(m[1], 0)
        start = monday - timedelta(weeks=back)
        if m[2] == "末":
            add(m, start + timedelta(days=5), start + timedelta(days=6))
        elif m[2]:
            d = start + timedelta(days=WEEKDAY[m[2]])
            add(m, d, d)
        else:
            add(m, start, start + timedelta(days=6))
    # 上个月 / 上上个月 / 这个月 / N 个月前
    for m in re.finditer(r"(上上个?月|上个?月|这个?月|本月)(?!经)" + PART, text):
        back = 2 if m[1].startswith("上上") else 1 if m[1].startswith("上") else 0
        add(m, *_part(*_month(*_back_months(today, back)), m[2]))
    for m in re.finditer(NUM + r"个月(?:之?前|以前)", text):
        n = number(m[1])
        if n and n <= 36:
            add(m, *_month(*_back_months(today, n)))
    # N 天前 / N 周前
    for m in re.finditer(NUM + r"天(?:之?前|以前)", text):
        n = number(m[1])
        if n and n <= 400:
            d = today - timedelta(days=n)
            add(m, d - timedelta(days=1 if n > 6 else 0), d + timedelta(days=1 if n > 6 else 0))   # 说"十天前"多半记不准，前后放一天
    for m in re.finditer(NUM + r"(?:个)?" + WEEK + r"(?:之?前|以前)", text):
        n = number(m[1])
        if n and n <= 60:
            start = monday - timedelta(weeks=n)
            add(m, start, start + timedelta(days=6))
    # 去年 / 前年（单说年份）
    for m in re.finditer(r"去年|前年", text):
        year = today.year - (1 if m[0] == "去年" else 2)
        add(m, date(year, 1, 1), date(year, 12, 31))
    # 大前天 / 前天 / 昨天
    for m in re.finditer(r"大前天|前天|昨[天晚]", text):
        d = today - timedelta(days={"大前天": 3, "前天": 2}.get(m[0], 1))
        add(m, d, d)
    # 单说几月（"十月那次"）：今年的，还没到就算去年的。放最后，前面认过的不重复
    for m in re.finditer(r"(?<![\d年个])" + NUM + r"月(?:份)?(?![\d零〇一二两三四五六七八九十经])" + PART, text):
        month = number(m[1])
        if month and 1 <= month <= 12:
            year = today.year if month <= today.month else today.year - 1
            add(m, *_part(*_month(year, month), m[2]))
    # 公历固定的节日：最近过去的那一次
    for m in re.finditer("(" + "|".join(FIXED_DAYS) + ")节?", text):
        (m1, d1), (m2, d2) = FIXED_DAYS[m[1]]
        year = today.year if date(today.year, m1, d1) <= today else today.year - 1
        add(m, date(year, m1, d1), date(year, m2, d2))
    found.sort()
    return [(word, start, end) for _, _, word, start, end in found]


def annotate(text: str, found: list[tuple[str, date, date]]) -> str:
    """把话里的日子标上具体日期，送重排用：「上周三我们干嘛了」→「上周三（2026-11-04）我们干嘛了」。"""
    for word, start, end in found:
        label = start.isoformat() if start == end else f"{start.isoformat()} 到 {end.isoformat()}"
        if label in word:
            continue
        text = text.replace(word, f"{word}（{label}）", 1)
    return text


def ago(day: str, today: date) -> str:
    """"2026-11-01" 离今天多久，给召回卡片用：今天 / 昨天 / 3 天前 / 2 周前 / 3 个月前 / 1 年 2 个月前。"""
    try:
        then = date.fromisoformat(day[:10])
    except (TypeError, ValueError):
        return ""
    days = (today - then).days
    if days < 0:
        return ""
    if days == 0:
        return "今天"
    if days == 1:
        return "昨天"
    if days < 14:
        return f"{days} 天前"
    if days < 60:
        return f"{days // 7} 周前"
    months = (today.year - then.year) * 12 + today.month - then.month - (today.day < then.day)
    if months < 12:
        return f"{max(2, months)} 个月前"
    years, rest = divmod(months, 12)
    return f"{years} 年前" if not rest else f"{years} 年 {rest} 个月前"
