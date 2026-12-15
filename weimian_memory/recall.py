"""自动召回：每轮按她这句话找旧记忆，最多带 2 条。

流程：

1. 本轮用户话：最后一条 user（跳过末尾 system），去掉附件链接、外部上下文块；工具续轮没有新话，不召回。
2. 要不要查：太长的、只有语气词的不查（不调模型）；其余都查，闲聊靠第 3 点的向量门槛挡掉。
3. 候选：向量（整篇/分段取高的）加一点"新近"（同批里越新越高，最多 +0.015；话里有"最近/上次"等 +0.05）排序，
   前 6 名直接进；7~20 名要向量 ≥0.50，或 Scene 的 cue ≥0.55、Event 的关键词（各最多 3 条）。
   默认所有候选都要过向量门槛（floor_all，前 6 名也一样），少一点命中换不误召回。
4. 关联：候选里某条的关联记忆（按向量排名第一个不在候选里的）给一次重排机会，不加分。
5. 重排：Qwen3-Reranker-8B，≥0.75，取前 2。送重排的问题里"你的/我的"换成名字（引号里的不换；
   向量用原话）。重排失败就不带，不拿向量分顶替。
6. 冷却：同一窗口最近 5 轮带过的不再带；赢家在冷却里不拿更弱的补位。
7. 渲染：[typed_memory ref=…] 块（Home 那边按这个格式读）。挂了图的记忆在卡片里多几行"有 N 张图"和图片描述；
   挂在线索上的多一行 thread（这条线最近几步，threads.py），前后的事能穿起来。
8. 图片（需求 12）：她这轮发了图时，Home 先让看图模型描述（本轮末尾那条 system 消息，seen_text 取），
   拿描述和记忆里的图片描述比（文字向量，两边都按文档算），≥0.60 的前 3 条另外重排一次（问题是"她发来一张图片…"），
   过 0.75 的和文字候选一起排，同样最多 2 张卡片、同样冷却。没发图（seen 为空）时和原来一模一样，不多调任何模型；
   文字那一路送重排的也不带图片描述（选谁、分数不变），只是挂了图的记忆卡片上多几行图片说明。
9. 11-13 加的几条（都不多调模型）：
   - 标了「别主动想起」(quiet) 的不参与自动召回（主动搜、按 ID 读照常）。
   - 她话里点了日子（when.spans：上周三 / 去年 12 月 / 3 月 4 号 / 前天…）：那几天的记忆里向量排前几名的也进候选（why=date），
     这一轮送重排的问题标上具体日期、每条文档前面加一行 date。话里没点日子的轮次和原来完全一样。
   - 她在追问往事（ASKS_BACK：还记得…/上次说的…/我说过…）：这一轮不看冷却，刚带过的也再带。
   - 卡片日期后面多一行 ago（距今多久），防止把旧事当成最近的；她标过「不准确」的多一行 doubt。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import images, memories, rerank, store, threads, when
from .search import Filters, allowed, keyword
from .text import FILLER, evidence_text, tokens

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Policy:
    threshold: float = 0.85       # 重排门槛。旧 Qwen3-Reranker-8B 用 0.70；11-12 换 qwen3.7-text-rerank（分数整体偏高），47 题扫 0.55~0.96：0.85 命中 29/32、闲聊误召回 1/15（eval/eval_new_models.py）
    max_cards: int = 2
    pool: int = 20                # 进重排的最多条数
    base: int = 6                 # 前几名不看门槛直接进（floor_all 时也要过 floor）
    floor: float = 0.48           # 向量门槛（换向量模型时按新旧对照从 0.50 调到 0.48）
    floor_all: bool = True        # 所有候选都要过 floor（见模块说明第 3 点）
    cue_floor: float = 0.50       # 旧模型 0.55
    expansion: int = 3            # cue / 关键词各最多补几条
    fresh: float = 0.015
    fresh_recent: float = 0.05
    association: bool = True
    cooldown_turns: int = 5
    body_chars: int = 1200        # 卡片正文最多多少字
    deadline: float = 20.0        # 向量+重排总共最多等几秒，超时就这轮不带
    max_query: int = 12000        # 太长的（自由活动唤醒提示 3 万多字）不查：截断后算向量、重排都不可靠
    # 图片（第 8 点）。0.60 是估的：同一张图两次描述应在 0.8 以上，题材不同的在 0.6 以下；真实图片攒够了再校准
    image_floor: float = 0.59
    image_pool: int = 3
    # 她话里点了日子时，那几天的记忆最多另外进几条候选（0=不认日子）。11-19 先关着：会多送几条去重排，
    # 要先跑 47 题对照（调向量/重排接口，花钱，要先确认）确认不变差再开，开就改成 4
    date_pool: int = 0
    # 字面通道（研究报告第 2 条）：引号里的词、或很短的问句，按字面在记忆正文和原话里找，最多另外进几条候选
    # （不看向量分，仍要过放宽的重排门槛）。0=关。11-22 复测（2e04618，10 道具体词题+15 道闲聊）：关 4/10、开 9/10，
    # 闲聊误召回都是 1/15（你爱我吗，不是字面带的；闲聊没有一题出字面候选），所以默认开 2 条
    literal: int = 2
    literal_threshold: float = 0.60   # 字面命中的重排门槛。11-22 复测：答案的字面候选每题最高分 0.656~0.999，闲聊 0 条字面候选，保持 0.60
    image_chars: int = 1500       # 看图结果最多取多少字算向量、送重排（看图模型 max_tokens 1200）
    # t5z（t5y 吸收清单 1~5）：她的话和前文分开查。split_context=False 且 trivial=False = t5w 拼长查询（评测对照、回滚用）
    split_context: bool = True
    context_discount: float = 0.7  # 前文那一路的向量分打几折；0 = 不用前文。47 题+补充集对照 0.3/0.5/0.7，0.7 闲聊误带最少，定 0.7
    max_lines: int = 10           # 她连发的最多逐条查几条（早期试验，含她这条）
    trivial: bool = True          # 语气词表先挡，挡掉的不算向量


_QUOTED = re.compile(r'''(“[^”]*”|「[^」]*」|『[^』]*』|‘[^’]*’|"[^"]*"|'[^']*'|`+[^`]*`+)''')
_POSSESSIVE = re.compile(r"(?<!迷)你的|(?<![自忘])我的")
_PLACEHOLDER_NAMES = frozenset({"", "AI", "User", "用户"})


def rerank_query(query: str, names: dict | None) -> str:
    """她说"你的…""我的…"时，送重排的问题换成"阿澈的…""小满的…"（名字来自设置，不写死）。"""
    names = names or {}
    swap = {}
    if str(names.get("ai_name") or "").strip() not in _PLACEHOLDER_NAMES:
        swap["你的"] = names["ai_name"].strip() + "的"
    if str(names.get("user_name") or "").strip() not in _PLACEHOLDER_NAMES:
        swap["我的"] = names["user_name"].strip() + "的"
    if swap:
        parts = _QUOTED.split(query)
        for i in range(0, len(parts), 2):
            parts[i] = _POSSESSIVE.sub(lambda m: swap.get(m[0], m[0]), parts[i])
        query = "".join(parts)
    if SPEAKER_PREFIX:
        # 11-11 试验：单独的「我/你」也换成名字（「我大几了」→「小满大几了」）。加"小满说："前缀那版 47 题误召回 10/15，不要
        ai, user = str(names.get("ai_name") or "").strip(), str(names.get("user_name") or "").strip()
        bare = {}
        if ai not in _PLACEHOLDER_NAMES:
            bare["你"] = ai
        if user not in _PLACEHOLDER_NAMES:
            bare["我"] = user
        if bare:
            parts = _QUOTED.split(query)
            for i in range(0, len(parts), 2):
                parts[i] = _BARE.sub(lambda m: bare.get(m[0], m[0]), parts[i])
            query = "".join(parts)
    return query


SPEAKER_PREFIX = False
_BARE = re.compile(r"(?<![自迷])(?:我|你)(?![们])")


# 她在追问往事：这一轮不看冷却（刚带过的也再带一次，不然她问「还记得吗」反而答不上）
ASKS_BACK = ("还记得", "记不记得", "记得吗", "记得不", "你忘了", "忘了吗", "忘记了吗", "之前说", "上次说", "以前说", "那天说",
             "我说过", "你说过", "跟你说过", "和你说过", "告诉过你", "跟你讲过", "那件事", "那次", "那回")


def asks_back(query: str) -> bool:
    return any(w in query for w in ASKS_BACK)


RECENT_WORDS = ("最近", "近期", "近来", "最新", "刚才", "刚刚", "上次", "后来", "后续", "现在", "目前")
STATUSES = ("active",)            # 自动召回只带有效的；已过时/归档/被替代的只能主动搜

# 用户话里不算"她说的话"的部分：客户端和本服务自己包上去的标签块、Home 的附件链接（最后一条，存原话时保留）
_WRAPPER_TAGS = ("weimian_live_context", "weimian_current_time", "home_runtime_context", "workspace_attachment",
                 "attachment", "worldbook")
_STRIP = [re.compile(r"<(%s)\b[^>]*>[\s\S]*?</\1\s*>\s*(?:Current user message:\s*)?" % "|".join(_WRAPPER_TAGS),
                     re.IGNORECASE),
          re.compile(r"<attachment\b[^>]*/>", re.IGNORECASE),
          re.compile(r"\[附件:[^\]]*\]\([^)]*\)")]
_LEADING = [re.compile(r"^\s*<proxy_sender\b[^>]*/>\s*", re.IGNORECASE), re.compile(r"^\s*【\s*系统提示[^】]*】\s*")]
# 客户端自动带的【…】上下文块：标题以这些词开头，或者整个标题是英文。普通的【聊天】【转发】之类保留
_CONTEXT_TITLE = re.compile(r"^(?:当前|最近|近期|相关|工作区|工具|屏幕|应用)|^[A-Za-z][A-Za-z ]*$")


def is_context_title(title: str) -> bool:
    return bool(_CONTEXT_TITLE.search(title.strip()))


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or p.get("input_text") or "") for p in content
                         if isinstance(p, dict) and p.get("type") in ("text", "input_text"))
    return ""


def clean(text: str, keep_links: bool = False) -> str:
    """keep_links：存原话时留着附件链接（_STRIP 最后一条），召回时去掉。"""
    for pattern in (_STRIP[:-1] if keep_links else _STRIP):
        text = pattern.sub("\n", text)
    changed = True
    while changed:
        before = text
        for pattern in _LEADING:
            text = pattern.sub("", text, count=1)
        changed = text != before
    kept, skipping = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("【") and "】" in s:
            skipping = is_context_title(s[1:s.index("】")])
            if skipping:
                continue
        if not skipping:
            kept.append(line)
    return "\n".join(kept).strip()


def current_turn(messages: list) -> tuple[int, str] | None:
    """本轮用户话（下标, 清理后的文字，可能为空）。最后一条非 system 不是 user（工具续轮）就返回 None。"""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if not isinstance(m, dict) or m.get("role") == "system":
            continue
        if m.get("role") != "user":
            return None
        return i, clean(text_of(m.get("content")))
    return None


CONTEXT_CHARS = 800               # 自动召回查询最多多少字（t5w 方案 A）
_INNER_VOICE = re.compile(r"<inner_voice\b[^>]*>[\s\S]*?</inner_voice\s*>", re.IGNORECASE)
_THINKING = re.compile(r"<thinking\b[^>]*>[\s\S]*?</thinking\s*>", re.IGNORECASE)
_THINKING_TAIL = re.compile(r"^[\s\S]*?</thinking\s*>", re.IGNORECASE)   # 只剩后半截的思考（开头没有 <thinking>）
_VOICE_TAG = re.compile(r"</?voice\b[^>]*>", re.IGNORECASE)


def _reply_text(content) -> str:
    """阿澈说的话：去心声、去思考块，<voice> 只去标签留内容（t5z：原话表里带思考 35 条、带 voice 62 条）。"""
    t = _THINKING_TAIL.sub("", _THINKING.sub("", _INNER_VOICE.sub("", text_of(content))))
    return clean(_VOICE_TAG.sub("", t))


def context_parts(messages: list, index: int) -> tuple[list[str], list[str]]:
    """她这条（下标 index）前面的话：(连着发、还没被回的几条, 上一轮 [她上一句, 阿澈上一句])，都按时间从早到晚、清理过。
    阿澈那句去心声、去思考块、<voice> 只留内容；工具轮、只调工具没说话的跳过。"""
    def own(m):
        return clean(text_of(m.get("content")))

    def skip(m):
        return not isinstance(m, dict) or m.get("role") == "system"

    earlier: list[str] = []           # 从近到远
    i = index - 1
    while i >= 0:                     # 连着发、还没被回的
        m = messages[i]
        if skip(m):
            i -= 1
            continue
        if m.get("role") != "user":
            break
        if own(m):
            earlier.append(own(m))
        i -= 1
    n_burst = len(earlier)
    reply = ""
    while i >= 0:                     # 阿澈上一句：最近一条有字的 assistant（跳过工具结果、只调工具没说话的）
        m = messages[i]
        i -= 1
        if skip(m) or m.get("role") == "tool":
            continue
        if m.get("role") != "assistant":
            i += 1
            break
        reply = _reply_text(m.get("content"))
        if reply:
            break
    if reply:
        earlier.append(reply)
        while i >= 0:                 # 她上一句（中间隔着的工具轮跳过）
            m = messages[i]
            i -= 1
            if skip(m) or m.get("role") == "tool" or (m.get("role") == "assistant" and not text_of(m.get("content")).strip()):
                continue
            if m.get("role") == "user" and own(m):
                earlier.append(own(m))
            break
    return earlier[:n_burst][::-1], earlier[n_burst:][::-1]


def context_query(messages: list, index: int, limit: int = CONTEXT_CHARS) -> str:
    """t5w 拼长查询（Policy.split_context=False 时用）：她这条 + 前面连着发、还没被回的几条 + 上一轮（阿澈上一句、她上一句），
    按时间顺序用换行拼起来，总长不超过 limit：她这条整句保留，前文从近往远放，放不下的那段只留后半截。
    不加「她说/阿澈说」前缀（11-11 试过加前缀，误召回变多）。没有前文时就是她这条本身（和改前一字不差）。"""
    burst, prior = context_parts(messages, index)
    current = clean(text_of(messages[index].get("content")))
    budget, kept = limit - len(current), []
    for t in [*reversed(burst), *reversed(prior)]:     # 从近到远
        room = budget - 1             # 换行占 1 字
        if room <= 0:
            break
        t = t[-room:]
        kept.append(t)
        budget -= len(t) + 1
    return "\n".join([*reversed(kept), current]).strip()


# ---------- t5z：她的话和前文分开查（t5y 吸收清单 1~5） ----------
_PUNCT = re.compile(r"[\W_]+")
# 清单 5：整句只是应声/语气词。只认表里的，不按长度挡（「外公」两个字也要查）
TRIVIAL = re.compile(r"(?:嗯+|唔+|哦+|噢+|喔+|好+的?|好吧|行吧?|可以|ok+|okay|收到|继续|了解|知道了|明白|哈+|嘿+|呵+|嘻+|233+|666+)",
                     re.IGNORECASE)
# 清单 1：她这条在指前面的事。判闲聊只看她的话；只有带这些词、又有前文时，才不跳过（「那个好吃吗」）
REFERS = ("那个", "这个", "那家", "这家", "那次", "这次", "上次", "之前", "以前", "后来", "然后呢", "这事", "那事", "它")


def is_trivial(text: str) -> bool:
    """去掉标点、表情后整句是表里的应声词，或什么都不剩。"""
    core = _PUNCT.sub("", text or "")
    return not core or bool(TRIVIAL.fullmatch(core))


def refers_back(query: str) -> bool:
    return asks_back(query) or any(w in query for w in REFERS)


def her_lines(query: str, burst, limit: int) -> list[str]:
    """清单 4（早期试验）：她的话逐条查。连发的几条去掉标点后不到 2 字的不查、去重，留最近的；她这条一定在、排最后。"""
    lines = [t for t in dict.fromkeys((x or "").strip() for x in burst)
             if t and t != query and len(_PUNCT.sub("", t)) >= 2]
    return [*lines[-(limit - 1):], query] if limit > 1 and lines else [query]


def best_of(index, mine: list, prior=None, discount: float = 1.0) -> tuple[dict, dict]:
    """清单 3、4：她的每条话各查一次取最高；前文那一路分数打折后一起比。返回和 index.best 一样的 (body, cue)。"""
    body: dict[str, tuple[float, int]] = {}
    cue: dict[str, float] = {}
    runs = [(v, 1.0) for v in mine] + ([(prior, discount)] if prior is not None and discount > 0 else [])
    for v, w in runs:
        b, c = index.best(v)
        for m, (s, part) in b.items():
            s = s * w if s > 0 else s
            if s > body.get(m, (-2.0, 0))[0]:
                body[m] = (s, part)
        for m, s in c.items():
            s = s * w if s > 0 else s
            if s > cue.get(m, -2.0):
                cue[m] = s
    return body, cue


def seen_text(messages: list, index: int) -> str:
    """她这句话（下标 index）后面那条 system 里，看图模型对本轮图片的描述；没有返回空串。

    只认 Home _attachment_context 的固定前缀（images.VISION_PREFIX），而且要在开头或空行后面
    （前面可能拼着文本附件的正文）。小红书/视频那几种 system 消息前缀不同，不算。
    """
    for m in messages[index + 1:]:
        if not isinstance(m, dict) or m.get("role") != "system" or m.get("_weimian_runtime_context"):
            continue
        text = text_of(m.get("content"))
        if text.startswith(images.VISION_PREFIX):
            return text[len(images.VISION_PREFIX):].strip()
        at = text.find("\n\n" + images.VISION_PREFIX)
        if at >= 0:
            return text[at + 2 + len(images.VISION_PREFIX):].strip()
    return ""


# ---------- 候选 ----------

def memory_day(row) -> str:
    """记忆按哪天算：Event 用当地日期/开始时间，Scene 用记忆日期，没有就用写入时间。"""
    extra = json.loads(row["extra"] or "{}")
    if row["kind"] == "event":
        return row["date"] or str(extra.get("source_started_at") or "")
    return row["date"] or str(extra.get("created") or "") or row["created_at"]


def _ts(value: str) -> float:
    if not value:
        return 0.0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(value[:10], "%Y-%m-%d")
        except ValueError:
            return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def ranked(body: dict, catalog: dict, query: str, policy: Policy) -> list[tuple[str, float, float]]:
    """所有能召回的记忆按（向量分 + 新近加分）排，返回 (id, 向量分, 排序分)。"""
    weight = policy.fresh_recent if any(w in query for w in RECENT_WORDS) else policy.fresh
    rows = [(m, body[m][0]) for m in catalog if m in body]
    dated = sorted({catalog[m]["ts"] for m, _ in rows if catalog[m]["ts"] > 0})
    position = {t: (i / (len(dated) - 1) if len(dated) > 1 else 1.0) for i, t in enumerate(dated)}
    out = [(m, s, s + weight * position.get(catalog[m]["ts"], 0.0)) for m, s in rows]
    out.sort(key=lambda r: (-r[2], -catalog[r[0]]["ts"], -r[1], r[0]))
    return out


def pool(order: list, cue: dict, kw: list[str], kinds: dict, policy: Policy) -> list[tuple[str, str]]:
    """进重排的候选 (id, 为什么进)。cue 和关键词只能从向量排名里挑，不加分。"""
    if policy.floor_all:
        order = [r for r in order if r[1] >= policy.floor]
    cue_ok = sorted((m for m, s in cue.items() if s >= policy.cue_floor and kinds.get(m) == "scene"),
                    key=lambda m: -cue[m])[:10]
    kw_ok = [m for m in kw if kinds.get(m) == "event"][:10]   # 关键词扩展只给 Event；11-22 去掉事件层后为空，字面通道接手
    chosen, used = [], {"cue": 0, "keyword": 0}
    for rank, (m, s, _) in enumerate(order[:policy.pool], 1):
        if rank <= policy.base:
            chosen.append((m, "vector_top"))
        elif s >= policy.floor:
            chosen.append((m, "vector_floor"))
        elif m in cue_ok and used["cue"] < policy.expansion:
            chosen.append((m, "cue"))
            used["cue"] += 1
        elif m in kw_ok and used["keyword"] < policy.expansion:
            chosen.append((m, "keyword"))
            used["keyword"] += 1
    have, listed = {m for m, _ in chosen}, {r[0] for r in order}
    for source, name in ((cue_ok, "cue"), (kw_ok, "keyword")):
        for m in source:
            if used[name] >= policy.expansion or len(chosen) >= policy.pool:
                break
            if m in listed and m not in have:
                chosen.append((m, name))
                have.add(m)
                used[name] += 1
    return chosen


COMMON_MEMORIES = 8         # 一个词整串出现在超过这么多条记忆里，或
COMMON_RAW = 120            # 超过这么多句原话里，就算常见词，不走字面通道（某个口头禅原话 105 句，仍算专有）
LITERAL_CHARS = 16          # 去掉口头语后不超过这么多字算「短问题」
SMALL_TALK = re.compile(r"(?:早(?:上好|安)?|晚(?:上好|安)|午安|你好|在吗|在干嘛|在忙吗|嗯+|好的?|哈+|么么哒|饿了|"
                        r"(?:你)?(?:还)?爱我(?:吗|不爱我)?|今天好累啊?|我去洗澡了)(?:[呀啊呢嘛哦宝贝～~！!。？?]+)?")
                        # 借早期原型 raw_search.py 的寒暄判断：寒暄不走字面通道


# 问句里的功能词：口头语、疑问词、语气词、代词、泛指的词。按这些切开，剩下的片段当「专有名词/原话」
_LEAD = re.compile(r"^(?:你说过?|我说过?|说好的?|还记得|记不记得|你还记得|我们|咱们)")
_STOP = sorted(set(FILLER) | {
    "是谁", "是哪个", "是哪", "哪个", "哪里", "哪天", "哪门", "哪儿", "怎么回事", "怎么来的", "怎么样", "是怎么", "为什么",
    "啥时候", "什么时候", "时候", "那次", "那天", "那回", "那个", "这个", "那件事", "的事", "来的", "来着", "的梗", "梗",
    "是怎么回事", "在干嘛", "干嘛", "今天", "到底", "几号", "帮我", "想个",
    "游戏", "里的", "说的", "谁说", "是", "谁", "了", "吗", "呢", "吧", "啊", "呀", "嘛", "哦", "的", "你", "我", "他", "她",
}, key=len, reverse=True)
_SPLIT = re.compile("|".join(map(re.escape, _STOP)) + r"|[\s，。！？!?、,.~～：:；;]+")
TERM_MAX = 10


def literal_terms(query: str) -> list[str]:
    """要按字面找的词：有引号就只要引号里的；没有就把问句按口头语、疑问词、语气词切开，
    留 2~10 字的片段（人名、店名、外号、她的原话）。寒暄返回空。"""
    quoted = [q.strip("“”「」『』‘’\"'` ") for q in _QUOTED.findall(query)]
    quoted = [q for q in quoted if len(q) >= 2]
    if quoted:
        return quoted
    q = re.sub(r"[\s，。！？!?、,.~～]+", "", query)
    if not q or SMALL_TALK.fullmatch(q):
        return []
    q = _LEAD.sub("", q)
    return list(dict.fromkeys(p for p in _SPLIT.split(q) if 2 <= len(p) <= TERM_MAX))


def _all_of(term: str) -> str:
    """一个词 → FTS5「这几个两字词都要有」。索引里的两字词是去重过的（重复出现的只留第一次），
    不能用短语（相邻）匹配，所以先用「都要有」缩小范围，再拿原文核对整串。"""
    return " AND ".join('"' + t.replace('"', '""') + '"' for t in tokens(term))


def literal(conn, query: str, ok: set[str], rows: dict) -> list[tuple[str, int | None]]:
    """字面通道的候选 [(记忆 id, 命中的原话 id 或 None)]：抽出来的词整串出现在记忆标题/正文里，
    或整串出现在它绑的原话里。按「整串出现在正文」在前、原话里新的在前排。
    11-22 改：原来按两字词覆盖三分之二，常见字组（「一次」「小满」）把 LIMIT 300 占满，真正那句排不进来；
    现在要求两字词都在、再用原文核对整串（Resurface 把一段中文当一整个词精确匹配，同一个意思）。"""
    terms = [t for t in literal_terms(query) if len(t) >= 2]
    out: dict[str, tuple[int, float, int | None]] = {}
    for term in terms:
        phrase = _all_of(term)
        if not phrase:
            continue
        low = term.casefold()
        before = dict(out)
        ids = [r[0] for r in conn.execute("SELECT memory_id FROM memory_terms WHERE memory_terms MATCH ? LIMIT 200",
                                          ("{title body} : (" + phrase + ")",))]
        for r in conn.execute(f"SELECT id, title, body FROM memories WHERE id IN ({','.join('?' * len(ids))})", ids) \
                if ids else ():
            if r[0] in ok and r[0] in rows and low in (r[1] + "\n" + r[2]).casefold():
                out[r[0]] = max(out.get(r[0], (0, 0.0, None)), (2, 0.0, None))
        try:
            hits = conn.execute("SELECT t.rowid, r.text, r.ts FROM raw_terms t JOIN raw_messages r ON r.id=t.rowid "
                                "WHERE raw_terms MATCH ? ORDER BY r.ts DESC LIMIT 200",
                                ("{text} : (" + phrase + ")",)).fetchall()
        except Exception:                             # 旧库没有原话索引
            hits = []
        good = {h[0]: h[2] for h in hits if low in (h[1] or "").casefold()}
        mem_hits = sum(1 for m, v in out.items() if v[0] == 2)
        if len(good) > COMMON_RAW or mem_hits > COMMON_MEMORIES:
            # 太常见的词（「天气」「生日」）不算专有名词：这个词整个不走字面通道（只看稀有的，像 IDF）
            out = {m: v for m, v in before.items()}
            continue
        if good:
            from .rawindex import owners
            for raw_id, mems in owners(conn, list(good)).items():
                for m in mems:
                    mid = m["id"].split(":", 1)[1]
                    if mid in ok and mid in rows:
                        out[mid] = max(out.get(mid, (0, 0.0, None)), (1, good[raw_id], raw_id))
    return [(m, v[2]) for m, v in sorted(out.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))]


def literal_passage(conn, raw_id: int) -> str | None:
    """字面命中的那句原话和前后各一句，送重排时当这条记忆的「命中段」（Resurface：命中带前后轮）。"""
    from .rawindex import _window
    try:
        lines = _window(conn, raw_id, 1)
    except Exception:
        return None
    return "\n".join(("她：" if r["role"] == "user" else "你：") + r["text"][:200] for r in lines) or None


def neighbor(conn, ids: list[str], order: list) -> str | None:
    """候选的关联记忆里，向量排名最靠前、还不在候选里的那条（给一次重排机会，不加分）。"""
    if not ids:
        return None
    marks = ",".join("?" * len(ids))
    linked = {r[0] for r in conn.execute(f"SELECT b FROM relations WHERE a IN ({marks}) "
                                         f"UNION SELECT a FROM relations WHERE b IN ({marks})", (*ids, *ids))}
    have = set(ids)
    return next((m for m, _, _ in order if m in linked and m not in have), None)


# ---------- 卡片 ----------

DATE_KEYS = ("date", "end_date", "date_basis", "started_at", "ended_at", "local_start", "local_end", "timezone",
             "recorded_at", "ago")
WIKILINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
HINT = "可能是你的相关记忆，若无关可忽略"
# 提示里写 Home 实际的读记忆工具名
READ_HINT = "需要看全文和原话时，用 read_memory_bucket(bucket_id=上面的 ref) 读取。"


def dates(row, today=None) -> dict:
    """卡片上的日期行。today（北京日期）给了就多一行 ago：距今多久。"""
    extra = json.loads(row["extra"] or "{}")
    if row["kind"] == "event":
        start, end = str(extra.get("source_started_at") or ""), str(extra.get("source_ended_at") or "")
        day, end_day = row["date"] or start[:10], str(extra.get("local_end_date") or "") or end[:10]
        v = {"date": day, "end_date": end_day, "date_basis": "source_messages" if day or start or end else "",
             "started_at": start, "ended_at": end}
        if not start and day and extra.get("local_start_time"):
            v["local_start"] = f"{day} {extra['local_start_time']}"
        if not end and end_day and extra.get("local_end_time"):
            v["local_end"] = f"{end_day} {extra['local_end_time']}"
        if any(v.get(k) for k in ("started_at", "ended_at", "local_start", "local_end")):
            v["timezone"] = "Asia/Shanghai"
    else:
        v = {"date": row["date"], "date_basis": "memory_date" if row["date"] else ""}
    if not any(v.get(k) for k in ("date", "started_at", "ended_at")):
        v = {"recorded_at": str(extra.get("created") or extra.get("created_at") or row["created_at"] or "")}
    if today is not None:
        v["ago"] = when.ago(v.get("date") or v.get("started_at") or v.get("recorded_at") or "", today)
    return {k: v[k] for k in DATE_KEYS if v.get(k)}


def _compact(text: str) -> str:
    return " ".join(WIKILINK.sub(lambda m: m.group(2) or m.group(1), text or "").split())


def excerpt(text: str, passage: str | None, limit: int) -> str:
    """正文压成一行，超长时截一段；命中的是后面的分段就从那段前面一点开始截。"""
    compact = _compact(text)
    if len(compact) <= limit:
        return compact
    start = 0
    if passage:
        at = compact.find(_compact(passage)[:40])
        if at > limit // 2:
            start = at - limit // 4
    piece = compact[start:start + limit].rstrip()
    return ("..." if start else "") + piece + ("..." if start + limit < len(compact) else "")


def picture_lines(pics: list[dict], matched: int | None) -> list[str]:
    """卡片里的图片：几张、每张的描述（截短）和你写的备注；她这轮发的图像哪张就标出来。"""
    out = [f"images: 有 {len(pics)} 张图（缩略图在记忆页，这里是存图时写的描述）"]
    for p in pics:
        line = f"  [图{p['n']}] {_compact(p['description'])[:160]}"
        if p.get("note"):
            line += f"（{p['note']}）"
        if p["n"] == matched:
            line += " ← 和她这轮发的图像"
        out.append(line)
    return out


ATTACHMENT = re.compile(r"\[附件:[^\]]*\]\([^)]*\)")
SAID_LINES, SAID_CHARS, SAID_EACH = 8, 640, 100
# 她在追问细节（asks_back：还记得…/上次说的…/那次…）时多翻一些原话：句数、总字数放宽到这么多（清单 12，不调模型）
DEEP_LINES, DEEP_CHARS = 16, 1400
SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]*")
INNER = re.compile(r"<inner_voice>[\s\S]*?(?:</inner_voice>|$)", re.IGNORECASE)


def said_lines(conn, row, query: str, *, lines: int = SAID_LINES, chars: int = SAID_CHARS) -> list[str]:
    """这条记忆当时两个人的原话（底账）：取它绑的原话那段时间里她和你说的话（Scene 用写成它的那个 Event 的），
    挑和这轮问题最沾边的几句，两边都留，按先后排。记忆正文是加工过的，数字、日期、原词以这几句为准。不调模型。

    她的话一条一句；你的回复长，按句拆开挑。"""
    from .text import tokens
    owner = row["id"]           # 11-22 起原话证据都挂在 Scene 自己身上（旧 Event 的证据迁移时复制过来了）
    span = conn.execute("SELECT min(ts), max(ts), min(session) FROM evidence WHERE memory_id=? AND active=1 "
                        "AND ts IS NOT NULL AND session!=''", (owner,)).fetchone()
    if not span or span[0] is None:
        return []
    said = conn.execute(
        "SELECT role, text FROM raw_messages WHERE session=? AND role IN ('user','assistant') AND ts BETWEEN ? AND ? "
        "AND coalesce(json_extract(extra, '$.weimian_wake_stub'), 0) != 1 "
        "AND coalesce(json_extract(extra, '$.superseded'), 0) != 1 ORDER BY ts, id LIMIT 300",
        (span[2], span[0] - 300, span[1] + 5)).fetchall()
    want = set(tokens(query))
    scored = []
    for role, text in said:
        text = ATTACHMENT.sub("[图片]", text)
        pieces = [text] if role == "user" else SENTENCE.findall(INNER.sub("", text))
        for piece in pieces:
            line = _compact(piece).strip("*# ")
            if len(line) < 2:
                continue
            digits = any(ch.isdigit() for ch in line)
            score = len(want & set(tokens(line))) * 2 + digits + min(len(line), 40) / 80
            scored.append((score, len(scored), role, line[:SAID_EACH]))
    best = sorted(scored, key=lambda x: (-x[0], x[1]))
    picked, used = [], 0

    def take(items, limit):
        nonlocal used
        for item in items:
            if len(picked) >= limit:
                break
            if item in picked or used + len(item[3]) > chars:
                continue
            picked.append(item)
            used += len(item[3])
    take([x for x in best if x[2] == "user"], lines // 2)                       # 两边各先留一半位置
    take([x for x in best if x[2] == "assistant"], len(picked) + lines // 2)
    take(best, lines)
    return [("她：" if role == "user" else "你：") + line for _, _, role, line in sorted(picked, key=lambda x: x[1])]


def render(cards: list[dict]) -> str:
    parts = []
    for c in cards:
        parts.append("\n".join([f"[typed_memory ref={c['ref']}]", f"title: {c['title']}",
                                *(f"{k}: {v}" for k, v in c["dates"].items()),
                                *([f"doubt: {c['doubt']}"] if c.get("doubt") else []), HINT, "text: |",
                                *(f"  {line}" for line in c["text"].splitlines()),
                                *(["original_words: 你们当时的原话（没改过；数字、日期、原词和上面正文不一致时以这里为准）",
                                   *(f"  - {line}" for line in c["said"])] if c.get("said") else []),
                                *(picture_lines(c["pictures"], c.get("matched_image")) if c.get("pictures") else []),
                                *threads.trail_lines(c.get("trails") or []),
                                "[/typed_memory]"]))
    if parts:
        parts.append(READ_HINT)
    return "\n\n".join(parts)


# ---------- 主流程 ----------

@dataclass
class Outcome:
    status: str                   # matched / no_match / skipped（太长或只有语气词，不查） / empty / off / error
    selected: list[str] = field(default_factory=list)   # scene:… / event:…
    context: str = ""
    detail: dict = field(default_factory=dict)


@dataclass
class _Scored:
    """送过重排的候选：detail（记进 deliveries）、重排分、行、命中的分段、命中的是第几张图。"""
    detail: dict
    scores: dict
    rows: dict
    passage: dict = field(default_factory=dict)
    matched_image: dict = field(default_factory=dict)
    query: str = ""               # 她这轮的话（挑原话用）


async def recall(path, index, embedder, reranker, query: str, cooldown: set[str],
                 policy: Policy = Policy(), routes=None, names: dict | None = None,
                 exclude: frozenset[str] = frozenset(), seen: str = "", search: str = "",
                 burst: tuple[str, ...] = (), context: str = "") -> Outcome:
    """找这句话该带的记忆。向量/重排出错直接抛出，由调用方记下状态、这轮不带。

    names：{"ai_name", "user_name"}，给重排换"你的/我的"用。exclude：不参与的记忆 ID（影子对比时排除当时还没写的）。
    seen：看图模型对她这轮图片的描述（seen_text）；空 = 没发图，结果和加图片功能之前一模一样。
    search：拼了前文的查询（context_query），只在 policy.split_context=False 时用（t5w 做法）。
    burst / context（t5z，split_context=True 时用）：她前面连着发还没被回的几条（早→晚）、上一轮前文。
    两个都空 = 和改前完全一样（除了语气词表）。
    """
    if embedder is None or reranker is None:
        return Outcome("off")
    started = time.monotonic()
    text = await _by_text(path, index, embedder, reranker, query, policy, routes, names, exclude, started, search,
                          burst, context) \
        if query else Outcome("empty")
    if seen.strip():
        text = await _by_picture(path, embedder, reranker, query, seen, policy, exclude, text)
    if isinstance(text, Outcome):
        return text
    return _finish(path, text, cooldown, policy, started)


async def _by_text(path, index, embedder, reranker, query, policy, routes, names, exclude, started, search="",
                   burst=(), context=""):
    """按她这句话找（第 1~6 点，就是加图片前的整个流程）。返回 Outcome（不用重排就结束了）或 _Scored。"""
    if len(query) > policy.max_query:
        return Outcome("skipped", detail={"route": {"action": "skip", "reason": "too_long"}, "chars": len(query)})
    if policy.trivial and is_trivial(query) and all(is_trivial(b) for b in burst):     # 清单 5：不算向量
        return Outcome("skipped", detail={"route": {"action": "skip", "reason": "trivial"},
                                          "ms": int((time.monotonic() - started) * 1000)})
    notes: dict = {}
    if policy.split_context:
        lines = her_lines(query, burst, policy.max_lines)
        mine = "\n".join(lines)       # 她的话（连发 + 这条）：判闲聊、送重排都只用它（清单 1、2）
        context = (context or "").strip()[-CONTEXT_CHARS:]
        texts = list(dict.fromkeys([*lines, mine, *([context] if context else [])]))
        got = dict(zip(texts, await embedder.embed(texts, query=True)))    # 一次请求全算完
        route = routes.decide(got[mine]) if routes is not None else None
        if route and route["action"] == "skip" and context and refers_back(query):
            route = {"action": "recall", "reason": "refers_back", "own": route}   # 「那个好吃吗」：指着前文，不跳
        if route and route["action"] == "skip":
            return Outcome("skipped", detail={"route": route, "ms": int((time.monotonic() - started) * 1000)})
        body, cue = await asyncio.to_thread(best_of, index, [got[t] for t in dict.fromkeys([*lines, mine])],
                                            got[context] if context else None, policy.context_discount)
        asked_text = recent_text = mine
        if len(lines) > 1:
            notes["lines"] = len(lines)
        if context:
            notes["context_chars"] = len(context)
    else:                             # t5w：拼长查询算向量、送重排
        search = search if search and search != query else ""
        if search:
            qv, sv = await embedder.embed([query, search], query=True)
        else:
            qv = sv = (await embedder.embed([query], query=True))[0]
        route = routes.decide(qv) if routes is not None else None
        if route and route["action"] == "skip" and search:
            wide = routes.decide(sv)
            if wide["action"] != "skip":
                route = {**wide, "own": route}
        if route and route["action"] == "skip":
            return Outcome("skipped", detail={"route": route, "ms": int((time.monotonic() - started) * 1000)})
        body, cue = await asyncio.to_thread(index.best, sv)
        asked_text, recent_text = search or query, query
        if search:
            notes["search_chars"] = len(search)
    today = datetime.fromisoformat(store.today()).date()
    with store.reading(path) as conn:
        ok = allowed(conn, Filters(statuses=STATUSES, unprompted=True))
        rows = {r["id"]: r for r in conn.execute(
            f"SELECT * FROM memories WHERE status IN ({','.join('?' * len(STATUSES))})", STATUSES)
            if r["id"] in ok and r["id"] not in exclude}
        ok -= exclude
        catalog = {m: {"kind": r["kind"], "ts": _ts(memory_day(r))} for m, r in rows.items()}
        order = ranked(body, catalog, recent_text, policy)
        kw = keyword(conn, query, ok)
        chosen = pool(order, cue, kw, {m: c["kind"] for m, c in catalog.items()}, policy)
        if chosen and policy.association:
            extra = neighbor(conn, [m for m, _ in chosen], order)
            if extra:
                chosen.append((extra, "related"))
        literal_hit: dict[str, int | None] = {}
        literal_said: dict[str, str | None] = {}
        if policy.literal:
            have = {m for m, _ in chosen}
            for m, raw_id in literal(conn, query, ok, rows):
                if len(literal_hit) >= policy.literal:
                    break
                literal_hit[m] = raw_id           # 已经在候选里的也标上：门槛按字面命中放宽
                if raw_id is not None:
                    literal_said[m] = literal_passage(conn, raw_id)
                if m not in have:
                    chosen.append((m, "literal"))
                    have.add(m)
        said_days = when.spans(query, today) if policy.date_pool else []
        if said_days:                      # 她点了日子：那几天的记忆按向量名次另外进几条（不看门槛，重排说了算）
            have, added = {m for m, _ in chosen}, 0
            for m, _, _ in order:
                if added >= policy.date_pool:
                    break
                day = memory_day(rows[m])[:10]
                if m not in have and any(a.isoformat() <= day <= b.isoformat() for _, a, b in said_days):
                    chosen.append((m, "date"))
                    added += 1
        passage = {}
        for m, _ in chosen:
            part = body[m][1] if m in body else 0
            if part > 0:
                hit = conn.execute("SELECT text FROM vectors WHERE memory_id=? AND part=?", (m, part)).fetchone()
                passage[m] = hit[0] if hit else None
    # 文字这一路送重排的文字不带图片描述：没发图的轮次，选谁、分数都和加图片功能前一样（只有卡片多几行图片说明）
    detail = {"pool": [{"id": m, "why": why, "vector": round(body[m][0], 4) if m in body else None} for m, why in chosen],
              "passed_floor": sum(r[1] >= policy.floor for r in order), "ranked": len(order)}
    if route:
        detail["route"] = route
    detail.update(notes)
    if literal_hit:
        detail["literal"] = {m: r for m, r in literal_hit.items()}
    if said_days:
        detail["dates"] = [{"said": w, "from": a.isoformat(), "to": b.isoformat()} for w, a, b in said_days]
    if not chosen:
        detail["ms"] = int((time.monotonic() - started) * 1000)
        return Outcome("no_match", detail=detail)
    ids = [m for m, _ in chosen]
    docs = [rerank.document(rows[m]["kind"], rows[m]["title"], rows[m]["body"], passage.get(m)) for m in ids]
    # 字面命中在原话里：送重排的文字前面加上命中的那几句原话（Resurface：命中带前后轮一起交出去）
    docs = [("said:\n" + literal_said[m] + "\n" + d)[:rerank.MAX_CHARS] if literal_said.get(m) else d
            for m, d in zip(ids, docs)]
    asked = rerank_query(asked_text, names)
    if said_days:                          # 点了日子的轮次：问题标上具体日期，文档带上自己的日期，重排才对得上
        asked = when.annotate(asked, said_days)
        docs = [(f"date: {memory_day(rows[m])[:10]}\n" + d)[:rerank.MAX_CHARS] for m, d in zip(ids, docs)]
    scores = dict(zip(ids, await reranker.score(asked, docs)))
    for item in detail["pool"]:
        item["rerank"] = round(scores[item["id"]], 4)
    return _Scored(detail, scores, {m: rows[m] for m in ids}, passage, query=query)


def image_query(seen: str, said: str, limit: int) -> str:
    """图片那一路送重排的问题：看图结果 + 她这句话（有的话）。"""
    out = "她发来一张图片，看图结果：" + seen[:limit]
    return out + (f"\n她说：{said[:limit]}" if said else "")


async def _by_picture(path, embedder, reranker, query, seen, policy, exclude, text):
    """她这轮发了图：看图结果和记忆里的图片描述比，像的另外重排一次，并进文字那一路的结果。"""
    seen = seen.strip()[:policy.image_chars]
    info: dict = {"chars": len(seen)}
    with store.reading(path) as conn:
        ok = (allowed(conn, Filters(statuses=STATUSES, unprompted=True)) - exclude) if images.has_vectors(conn) else set()
    hits = {}
    if ok:
        qv = (await embedder.embed([seen], query=False))[0]     # 两边都是"一段图片描述"，按文档算
        with store.reading(path) as conn:
            found = images.best(conn, qv, ok)
        hits = dict(sorted(((m, v) for m, v in found.items() if v[0] >= policy.image_floor),
                           key=lambda kv: -kv[1][0])[:policy.image_pool])
    else:
        info["note"] = "库里还没有带向量的图片"
    if not hits:
        info["pool"] = []
        if isinstance(text, _Scored):
            text.detail["image"] = info
            return text
        return Outcome(text.status, detail={**text.detail, "image": info})   # 状态照文字那一路
    with store.reading(path) as conn:
        rows = {r["id"]: r for r in conn.execute(
            f"SELECT * FROM memories WHERE id IN ({','.join('?' * len(hits))})", list(hits))}
        pics = images.of(conn, list(hits))
    ids = [m for m in hits if m in rows]
    docs = [rerank.document(rows[m]["kind"], rows[m]["title"], rows[m]["body"], None, images.summary(pics.get(m)))
            for m in ids]
    scores = dict(zip(ids, await reranker.score(image_query(seen, query, policy.image_chars), docs)))
    info["pool"] = [{"id": m, "image": hits[m][1], "vector": round(hits[m][0], 4), "rerank": round(scores[m], 4)}
                    for m in ids]
    matched = {m: hits[m][1] for m in ids if scores[m] >= policy.threshold}
    if isinstance(text, _Scored):
        text.detail["image"] = info
        for m in ids:
            text.rows.setdefault(m, rows[m])
            text.scores[m] = max(text.scores.get(m, -1.0), scores[m])
        text.matched_image.update(matched)
        return text
    detail = {**text.detail, "text_status": text.status, "image": info}
    return _Scored(detail, scores, {m: rows[m] for m in ids}, {}, matched, query=query)


SAME_BODY = 0.6      # Event 和 Scene 正文两字词重合到这个比例（按短的那条算）就当同一件事


def _overlap(a: str, b: str) -> float:
    x, y = set(tokens(a)), set(tokens(b))
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def dedupe(passed: list[str], rows: dict) -> tuple[list[str], dict[str, str]]:
    """11-22 去掉事件层后候选里只有 Scene，这里不再去掉什么；留着是为了旧库里还没迁的 Event。
    同一件事的 Event 和 Scene 只留 Scene（Scene 由这个 Event 写成，或正文高度重合）。不调模型。
    返回 (留下的，按原顺序；{去掉的 Event: 留下的 Scene})。Scene 的位置用两者里靠前的那个。"""
    scenes = [m for m in passed if rows[m]["kind"] == "scene"]
    same: dict[str, str] = {}
    for m in passed:
        if rows[m]["kind"] != "event":
            continue
        for s in scenes:
            if rows[s]["source_event_id"] == m or _overlap(rows[m]["body"], evidence_text(rows[s]["body"])) >= SAME_BODY:
                same[m] = s
                break
    out: list[str] = []
    for m in passed:
        keep = same.get(m, m)
        if keep not in out:
            out.append(keep)
    return out, same


def _finish(path, s: _Scored, cooldown: set[str], policy: Policy, started: float) -> Outcome:
    """过门槛、冷却、出卡片（第 5~7 点）。"""
    detail, scores, rows = s.detail, s.scores, s.rows
    ids = list(scores)
    lit = detail.get("literal") or {}
    # 字面命中（她话里的专有名词/原话整串出现在这条记忆或它的原话里）门槛放宽到 literal_threshold：
    # 重排看「雨天不出门」这类短句和记忆正文常给 0.6~0.8，过不了 0.85。仍要过放宽后的门槛，不是直接带。
    passed = sorted((m for m in ids if scores[m] >= (policy.literal_threshold if m in lit else policy.threshold)),
                    key=lambda m: -scores[m])
    passed, same = dedupe(passed, rows)
    if same:
        detail["same_as"] = {f"{rows[a]['kind']}:{a}": f"{rows[b]['kind']}:{b}" for a, b in same.items()}
    passed = passed[:policy.max_cards]
    ref = {m: f"{rows[m]['kind']}:{m}" for m in ids}
    detail["passed"] = [ref[m] for m in passed]
    held = [m for m in passed if ref[m] in cooldown]      # 冷却中的不带，也不拿更弱的补位
    deep = asks_back(s.query)                             # 她在追问细节：原话多翻一些（清单 12）
    if held and deep:                       # 她在追问往事：刚带过的也再带
        detail["cooldown_skipped"] = [ref[m] for m in held]
        held = []
    if held:
        detail["cooldown"] = [ref[m] for m in held]
    shown = [m for m in passed if m not in held]
    pics, trails, said = {}, {}, {}
    if shown:
        with store.reading(path) as conn:
            pics = images.of(conn, shown)
            try:                         # 线索表可能还没建（旧库/测试），没有就不带
                trails = {m: threads.trail(conn, m) for m in shown}
            except Exception:
                trails = {}
            try:
                size = {"lines": DEEP_LINES, "chars": DEEP_CHARS} if deep else {}
                said = {m: said_lines(conn, rows[m], s.query, **size) for m in shown}
                if deep and any(said.values()):
                    detail["said_deep"] = True
            except Exception:
                log.exception("取原话出错，这轮卡片不带原话")
                said = {}
    cards = []
    today = datetime.fromisoformat(store.today()).date()
    for m in shown:
        r = rows[m]
        text = excerpt(evidence_text(r["body"]) if r["kind"] == "scene" else r["body"], s.passage.get(m),
                       max(160, min(2400, policy.body_chars)))
        if text:
            cards.append({"ref": ref[m], "title": (r["title"] or m).strip(), "dates": dates(r, today), "text": text,
                          "doubt": memories.DOUBT_HINT.format(r["doubt"]) if r["doubt"] else "",
                          "pictures": pics.get(m), "matched_image": s.matched_image.get(m),
                          "trails": trails.get(m), "said": said.get(m)})
    detail["ms"] = int((time.monotonic() - started) * 1000)
    if not cards:
        return Outcome("no_match", detail=detail)
    return Outcome("matched", [c["ref"] for c in cards], render(cards), detail)
