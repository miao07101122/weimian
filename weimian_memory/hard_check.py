"""整理出稿的程序硬检查。整理（organize.py）和审稿存稿（drafts.recheck）共用这一份判据。

程序能判的违规：
- 禁写词：登记纠正、认错、记错的说法（BANNED，可往里加）；「」里的原话不算（引号已经由程序核对过是原话）；
- 正文超过 300 字；
- 逐项复述清单：分条编号、①②、首先/其次/最后、一句里一串顿号、一串分号；
- 照抄我的长回复：和这条绑的某条长回复（assistant，120 字以上）连续 20 字一样。

处理（organize.validate / organize.organize）：第一次出稿不过，带着这里返回的原因退回重写一次；重写后还不过，不丢，
稿子带着原因（drafts.extra.hard_check）进待处理，由他在 review_memory_drafts 时裁决——有价值就按规则自己重写再存
（存的时候再查一遍），没价值就拒绝。
"""
from __future__ import annotations

import re

BODY_LIMIT = 300
COPY_WINDOW = 20      # 正文和我的某条长回复连续这么多字（去掉标点空格）一样，算照抄
LONG_REPLY = 120      # 多长的回复算长回复

# 禁写词：(正则, 告诉模型的写法)。发现新的变体往这里加。
BANNED = [
    (r"被她纠正", "被她纠正了"),
    (r"她(?:立刻|马上|又|当场|赶紧)?纠正(?:了)?我", "她纠正我"),
    (r"纠正了我", "纠正了我"),
    (r"我(?:就|也|只好|只能)?认了", "我认了"),
    (r"[认背]了这口锅", "认了这口锅"),
    (r"我(?:又|还)?记成", "我记成了"),
    (r"我(?:又|还)?记错", "我记错了"),
    (r"我(?:马上|立刻)?认错", "我认错"),
    (r"我(?:马上|立刻)?收回", "我收回"),
    (r"我(?:马上|立刻)?改口", "我改口"),
    (r"我以为[^。！？!?\n]{0,30}结果", "我以为…结果…"),
]
BANNED_RE = [(re.compile(p), label) for p, label in BANNED]

QUOTE = re.compile(r"「([^「」]{1,200})」|“([^“”]{1,200})”")     # 和 organize / drafts 的 QUOTE 一致
LOOSE = re.compile(r"[\s\W_]+")
MARK_LINE = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.、)）]|[①-⑳]|[（(](?:\d{1,2}|[一二三四五六七八九十]{1,2})[)）]|[一二三四五六七八九十]{1,2}、)",
                       re.M)
CIRCLED = re.compile(r"[①-⑳]")
ORDER = re.compile(r"(首先|其次|再次|然后|最后|第[一二三四五六七八九十]|一是|二是|三是)[，,：:、]")


def _loose(text: str) -> str:
    return LOOSE.sub("", text).casefold()


def listing(text: str) -> str:
    """正文像不像在逐项列清单，像就返回说明，不像返回空串。"""
    if len(MARK_LINE.findall(text)) >= 2:
        return "分条列项（每行一个编号或圆点）"
    if len(CIRCLED.findall(text)) >= 2:
        return "用①②编号逐项列"
    if len(set(ORDER.findall(text))) >= 3:
        return "按「首先/其次/最后」「第一/第二」逐项列"
    for s in re.split(r"[。！？!?\n]", text):
        if s.count("、") >= 4:
            return f"一句里用顿号连着列了 {s.count('、') + 1} 样（「{s.strip()[:20]}…」）"
    if text.count("；") + text.count(";") >= 3:
        return "用分号逐项列"
    return ""


def copied(text: str, said) -> bool:
    """正文有没有连续 COPY_WINDOW 字和这条绑的某条长回复（assistant）一样。"""
    body = _loose(text)
    if len(body) < COPY_WINDOW:
        return False
    for role, t in said:
        src = _loose(t or "")
        if role != "assistant" or len(src) < LONG_REPLY:
            continue
        if any(body[i:i + COPY_WINDOW] in src for i in range(len(body) - COPY_WINDOW + 1)):
            return True
    return False


def problems(body: str, said=()) -> list[str]:
    """body：这条正文（续接时是新增那段）；said：这条绑的原话 [(role, text)]。返回违规原因（空 = 通过）。"""
    out = []
    plain = QUOTE.sub("「」", body)            # 引号里是核对过的原话，不算禁写词、不算照抄
    hit = list(dict.fromkeys(label for pat, label in BANNED_RE if pat.search(plain)))
    if hit:
        out.append("正文有禁写词" + "、".join(f"「{h}」" for h in hit) + "：纠正后直接写对的说法，不登记纠正、认错、记错的动作")
    n = len(re.sub(r"\s", "", body))
    if n > BODY_LIMIT:
        out.append(f"正文 {n} 字，超过 {BODY_LIMIT} 字：多半复述了原话或我的长回复，删掉复述的部分，几句话写清就停")
    if kind := listing(plain):
        out.append(f"正文{kind}：我的解释、建议、清单只留一句结论，不逐项列")
    if copied(plain, said):
        out.append(f"正文照抄了我的长回复（连续 {COPY_WINDOW} 字以上一样）：长回复只留一句态度或结论")
    return out
