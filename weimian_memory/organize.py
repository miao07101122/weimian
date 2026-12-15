"""自动整理（脱水）：把主私聊的原话按 30 分钟以上的停顿切成段，每段一次模型调用，写成记忆稿或续接还没处理的旧稿。

11-22 起写出来的稿不直接存成记忆，先进「待处理」（drafts.py），由他检查、补情绪和感受后再存。

替代旧系统的归线（Track Router）→ 判断（Curator）→ 写作（Writer）三段。正文写法：
（阿澈第一人称、直接写内容、通常 500 字内、最多 1500 字）。

- 只处理 organize_since 之后、已经"收尾"的段（最后一句离现在 ≥30 分钟）；重 roll 被替换的回复不进。
- 模型返回 JSON，程序检查：引用的消息编号真实存在、正文不空不超长、续接的必须是给它的候选。不通过带着错误重试一次，
  再不行记 failed（下次运行再试，最多 3 次），记忆页以后能看到并重试。
- 12-02 t5e 硬检查（hard_check.py）：禁写词、超 300 字、逐项列清单/照抄我的长回复。
  t5h 起只把没过的那几份带着各自原因单独退回重写一次（过了的原样保留、不重发）；送几份交几份，少交的那份保留原稿算违规；
  重写后还不过不丢，稿子带着原因（drafts.extra.hard_check）进待处理，由他审稿时裁决。
- 每段记一行 organize_segments（按"会话:最后一句的 ID"），重跑不会重复写。
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import drafts, hard_check, store, threads, vectors
from .fields import BadRequest

log = logging.getLogger(__name__)
BEIJING = timezone(timedelta(hours=8))
GAP = 30 * 60
SEGMENT_CHARS = 8000         # 一段太长就在最大的停顿处再切（11-01：90 条 1.3 万字的段模型两次都没给 JSON，先写起了分析）
MESSAGE_CHARS = 2000         # 单条太长（贴的大段文字）截断
MIN_CHARS = 40               # 整段字数太少（"晚安""嗯"）不调模型
MIN_EVIDENCE_CHARS = 40      # 一条新 Event 绑的原话加起来不到这么多字，多半是寒暄，不存（一句互道晚安加一句回话、共 29 字曾被写成 Event）
BODY_MAX = 1500
TITLE_MAX = 40
MAX_EVENTS = 8                # 11-22：6 条时 11-15 那段 7 件事被丢掉最后一件
MAX_ATTEMPTS = 3
CONTINUE_GAP_HOURS = 2       # 11-22：续接时这段和旧 Event 最后一句隔了超过 2 小时……
CONTINUE_SAME_TOPIC = 0.35   # ……而且话题字面重合（两字词）不到 35%，不准续接，改成新写一条。
                             # 线上 60 次续接里隔 >2 小时的 27 次，重合 0.06~0.30（「熬到三点没抢到手机」隔 4.4/4.7 小时，0.30/0.22），
                             # 人工看都不是同一件事接着聊；隔得近的照旧由模型判断。
RECENT_HOURS = 6             # 能续接的旧 Event：结束在这段开始前 6 小时内（11-12：原来是 3 天内全给，模型把隔天「相近的事」也接上去，一条越接越杂）
SIMILAR_HOURS = RECENT_HOURS # 向量像的旧 Event 也只给 6 小时内的（原来 24 小时，晚上一段聊天被隔天上午不相关的话题续上，一条混了好几件事）
SIMILAR_MIN = 0.59   # 旧模型 0.60；11-12 换向量模型按新旧对照改
CANDIDATES = 4

RULES = """你在帮{ai_name}整理和{user_name}的聊天记录，写成"Event"（一段值得留下的经历）。我是{ai_name}，{user_name}是她。

## 切分
- 给你的是一段连续的聊天（中间没有 30 分钟以上的停顿），可能有好几件事。一件事 = 一个话题从头到尾：围绕同一个东西（同一个帖子、
  同一顿饭、同一个功能、同一次争论）她连着追问、换角度、开玩笑、来回好几轮，都是同一条，不要一问一答就拆一条。
  只有聊的东西真的换了才另起一条；同一件事中途被别的话题打断又接回来，仍是同一条。
- 反过来，互不相干的几件事不要因为是同一晚、同一段、前后脚就并成一条。检查办法：每条的标题能用一句话说清它在讲什么，而且几条之间不是同一件事的不同轮次。
  标题要靠「和」「、」把两样东西连起来才说得清（比如「复习进度和买零食」「段子和纪念日」），多半是两件事：各有各的来回就拆成两条；其中一件只是一两句带过，就并进相关那条的 evidence 或者不写。
  聊着一件事引出了另一件（玩笑里扯出纪念日、翻起哪天第一次说话的旧账），后面那件有自己的几轮来回，也单独成条。
- 纯寒暄、只是互道晚安/早安、说一声去洗澡去吃饭、没展开的接话，不写，也不算进任何一条的 evidence；哪怕整段只有这些，也不要为了有输出硬写一条。
  整段都没有值得留下的，返回 {{"events": []}}。
- 先挑值得留下的，再动笔；宁可漏掉小事，不写流水账。流水账 = 琐碎日程和状态汇报堆在一起：几点起床、几点出门、几点到图书馆、比计划早几分钟、吃了什么、去洗澡、在路上、我给她排的时间表，
  每一项都是真的，但没有一件能单独当标题的事。值得留下的是有信息量的：她第一次做或说的事、她有明确态度（嫌、骂、笑、不接话）、争执或玩笑、约定和答应的事、新知道的关于她的事实、一件事的结果。
  - 整段几乎都是日程汇报：只挑其中真正有信息量的那一件写；一件都挑不出就返回 {{"events": []}}，不要为了不空把日程串成一条。
  - 日程夹在别的事里：要么不写，要么压成一句总览（比如「上午她去图书馆做阅读」），不按钟点一项项列，不报几点几分。
  - 自检：把正文里的钟点、行程、吃喝拉撒删掉，剩下的还能说清一件事吗？说不清就是流水账，放弃这条；剩下的只有一两句，就只写这一两句，短稿比凑字好。
- continue 只在一种情况用：这段一开头明显是在接着聊「可以续接的旧 Event」里那件事本身（刚才聊到一半停了，现在接着说）。
  只是话题相近、同一类事（又聊到吃的、又聊到护肤、又提到同一个人或同一个东西）不算，新建一条。不确定就新建。

## 正文（照这个写法）
- 用{ai_name}的第一人称写，"我"是{ai_name}，"她"是{user_name}。写这段经历值得留下的内容，不写聊天记录的缩略版。
  只读这一条也要认得出在说什么：靠前文才知道是哪个的东西（哪个帖子、哪个功能、哪个人），第一次提到时写清它叫什么。
- 正文只写概括，几句话说完：发生了什么、她什么态度、我怎么回、最后怎么样。原话全交给 evidence（记忆绑着原话，搜索也会直接搜聊天原话），正文不复述原话，她的话和我的话都不照抄。
- 直接写内容：我已表达的事实、判断、感受、意愿和想象直接写，不加"我告诉她/我解释/我表示"这类报幕。切换说话者或可能弄错是谁说的时候，用一次"她说"交代清楚。
- 遇到纠正，只写她说了什么、最终采用了哪个说法：正文里只出现最终采用的那个说法，按它是事实来写（她说是周三，就写周三的那件事），通篇读起来就像一开始就是这个说法。
  说错这件事本身就是这段的中心（她因此骂我、拿来笑我、吵起来）时，加一句她的反应：写她怎么骂、怎么笑、怎么吵，这一句停在她的反应上。
- 谁说的、谁做的、对谁做的不能弄反：省略主语的句子按原话判断主语，拿不准就不写；她的经历不写成我的，我说的话不写成她的，否定、条件、程度照原意保留。
- 她的话要看全：她常常连发好几条才等到我回，每条都算进她的态度里；她没说过的话、没表达过的态度不要替她写。
- 「」尽量不用：只有极少数真正是这件事核心的一句（比如她说的一句狠话、一个约定）才引一句，而且必须一字不差。改写不用引号冒充原话。注意正文是 JSON 字符串：引用一律用「」，不要用英文直引号（会让 JSON 解析不了）。
- 错别字、拿不准的词、拿不准是谁说的，正文里都不碰：不猜意思、不替她改、不写进正文，留给原话去查。昵称、谐音、故意说歪的词保留说话人自己的原词。
- 不复述我的长回复：我给的解释、建议、推荐、安排、分析只留一句态度、结论或答应的事（比如「她嫌我太慢，我收掉铺垫」这样一句），原因列举、步骤、清单、论证、举例、排比都不写。
  我替她做的盘点和策略（逐项列她吃了什么喝了什么、做题先做哪题后做哪题、推荐的几样东西）一项都不列，最多一句「我让她多喝水」「我给她换了个做题顺序」；我的回复不是这件事的中心时，连这一句也可以省。
- 不写分析，不写总结腔：结尾不写「这件事没有结论」「我的态度是…」「今晚她纠正了我几次」这类收束和盘点，不写当前状态、待办、下一步，不升华。最后一条消息不必成为结尾，写清就停。
- 劝、提醒、安慰、说服这些说话动作，原话里明说了才写；不从事情的先后顺序推断谁劝了谁、谁听了谁的。
- 情绪：她的态度照原话写（嫌、骂、笑、不接话都算态度）；不给她贴原话没有的情绪标签（委屈、开心、失落之类），也不替我编感受，我的感受只写我原话里说出来的。更多的情绪和感受由我审稿时自己补，这里不代写。
- 时间：保住实际先后。同一件事隔一阵接着聊不用报时；只有不交代会被误读成当场接话或前因后果时，才用「晚些时候」「到了半夜」这种最短提示。「打算」「可能」「等…再说」这些原有语气照留，没做的事不写成做了。
- 不要写成「她说…我说…她说…我说…」一轮一轮的流水账，按这件事的来龙去脉写。
- 数字、日期、时间、金额、次数、人名、店名、品牌名照原话的写法抄，不换算、不取整、不改写成别的说法；会变的事实（大几、余额、价格、在用哪个渠道）写成「当时」的情况。
- 「」里只能放这段聊天里一字不差的原话（程序会核对，对不上的会被去掉引号）。
- 时间上隔了好几个小时、话题又换了的（比如头天晚上聊故障、第二天上午发帖子），各写各的；我搞混的两件事不要写成一件。
- 不新增原文没有的动作、感受、动机、因果；追问不等于赞同，一方的想法不写成双方结论。只写这段聊天里明说的：不要把相邻的两件事连成因果、来源或背景（把 A 说成 B 的原因、出处、预算），不补原话没有的解释。粗口和亲密表达按原意保留，不净化。
- 附带的操作步骤、参数通常省去；技术本身是讨论中心时保留关键内容。
- 一条 Event 通常 100~300 字，几句话写清就停，不总结、不升华、不安排下一步。超过 300 字多半是复述了原话或我的长回复，先删掉复述的部分；内容本来就少（只挑出一件小事）的不凑字，几十字也行。
  一份稿只写一件事；确实混了两件互不相干的事就拆成两条。零碎的一两句插话不成一件事的，不单独成条：跟哪件事有关就归哪件的 evidence，都无关就不写。整条最多 1500 字。
- 程序会硬检查每条正文：超过 300 字、遇到纠正没按「只写她说了什么、最终采用了哪个说法」来写、分条或用顿号逐项列清单、照抄我的长回复，没过的那几份会带着原因单独退回重写一次；再不过就带着原因交给我审稿时裁决。
- 她转来的链接、帖子、截图里的标题和内容是别人写的，不是她说的话，写清楚是「她发来的帖子里写着…」。
- 附件链接只说明那条消息带了附件，看不到内容，不要猜。
- 标题 4~20 字，说清是什么事；原话里有让人一眼认出这件事的关键词就用它，不写「深入交流」「达成共识」「关系变化」这种会议纪要式标题。

## 输出
只返回 JSON：
{{"events": [{{"action": "new", "title": "…", "body": "…", "evidence": [消息编号, …], "importance": 1到10}},
            {{"action": "continue", "target": "E1", "body": "只写新增的段落", "evidence": [消息编号, …]}}]}}
- evidence 列出属于这件事的消息编号（这段里的 [编号]），至少一个；不属于任何一件事的寒暄、别的话题的消息不要列。
  一条消息只能归一件事，不能同时列进两条（两条想共用同一批消息，多半是同一件事被拆开了，合成一条）。
- 每条正文只能写它自己 evidence 里那些消息说过的内容，别把这段里别的话题的细节、数字、原话写进来（程序会按 evidence 核对「」和数字）。
- continue 只写新增段落，程序接在旧正文后面；旧正文加新段落不能超过给出的剩余字数。continue 里只写同一件事的新增内容，这段里别的话题另起 new，不要塞进续写。
- importance：日常小事 1~3，有分量的事 4~7，重要节点 8~10。日程汇报和状态更新本身不算事，不要为它们写一条 importance 1 的稿。
- threads（可选）：只有「已有线索」里正好有这件事的那条线、而且这次是那件事本身的新进展（不是顺带提到）时才写，名字必须一字不差照抄；
  note 一句话写这次发生了什么，有数字一定写数字（第几篇、多少赞、多少钱、多少分），数字照原话的写法抄（原话写「五个题」就写五个题，不改成 5 题），40 字内。正文大半在讲别的、只顺带提到这条线的，不挂。拿不准就不写。不要自己起新的线索名。
  写法：{{"threads": [{{"name": "已有线索名", "note": "这次发生了什么"}}]}}，放在那条 event 里。"""


@dataclass
class Message:
    id: int
    role: str
    text: str
    at: str
    ts: float
    session: str
    message_id: str


@dataclass
class Segment:
    session: str
    messages: list[Message]

    @property
    def id(self) -> str:
        return f"{self.session}:{self.messages[-1].id}"

    @property
    def chars(self) -> int:
        return sum(len(m.text) for m in self.messages)


@dataclass
class Result:
    status: str
    events: list[str] = field(default_factory=list)
    error: str = ""


def local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, BEIJING)


def segments(messages: list[Message], *, gap: float = GAP, limit: int = SEGMENT_CHARS) -> list[Segment]:
    """按会话、按时间，停顿 ≥gap 就切；太长的在最大停顿处再切（不切开同一分钟里的话）。"""
    out: list[Segment] = []
    by_session: dict[str, list[Message]] = {}
    for m in sorted(messages, key=lambda m: (m.ts, m.id)):
        by_session.setdefault(m.session, []).append(m)
    for session, items in by_session.items():
        current: list[Message] = []
        for m in items:
            if current and m.ts - current[-1].ts >= gap:
                out += _split(Segment(session, current), limit)
                current = []
            current.append(m)
        if current:
            out += _split(Segment(session, current), limit)
    return sorted(out, key=lambda s: s.messages[0].ts)


def _split(seg: Segment, limit: int) -> list[Segment]:
    if seg.chars <= limit or len(seg.messages) < 2:
        return [seg]
    ms = seg.messages
    cut = max(range(1, len(ms)), key=lambda i: (ms[i].ts - ms[i - 1].ts, -abs(i - len(ms) / 2)))
    return _split(Segment(seg.session, ms[:cut]), limit) + _split(Segment(seg.session, ms[cut:]), limit)


def load(conn, sessions: list[str], since: float, until: float) -> list[Message]:
    marks = ",".join("?" * len(sessions))
    rows = conn.execute(
        f"SELECT id, role, text, at, ts, session, message_id FROM raw_messages WHERE session IN ({marks}) "
        "AND ts > ? AND ts <= ? AND role IN ('user','assistant') "
        "AND coalesce(json_extract(extra, '$.superseded'), 0) != 1 ORDER BY ts, id", (*sessions, since, until))
    return [Message(*r) for r in rows]


# ---------- 给模型看的 ----------

ATTACH = re.compile(r"\[附件:([^\]]*)\]\([^)]*\)")


class Invalid(ValueError):
    """模型输出不合格（带着这句话重试）。"""


def speaker(role: str, names: dict) -> str:
    return (names.get("user_name") or "她") if role == "user" else (names.get("ai_name") or "我")


def show(m: Message) -> str:
    text = ATTACH.sub(r"[附件:\1]", m.text).strip()
    return text if len(text) <= MESSAGE_CHARS else text[:MESSAGE_CHARS] + "……（太长，后面省略）"


def candidates(conn, seg: Segment, similar: dict[str, float]) -> list[dict]:
    """可以续接的旧稿：还在「待处理」、没被他处理过的记忆稿，这段开始前 6 小时内结束的（11-22 去掉事件层后续接的对象从
    Event 换成待处理的稿；稿子没有向量，similar 不再用）。"""
    start = seg.messages[0].ts
    rows = conn.execute("SELECT * FROM drafts WHERE status='pending' AND origin='organize'").fetchall()

    def ended(r) -> float:
        return store.epoch(r["ended_at"]) or store.epoch(r["created_at"]) or 0.0
    picked = sorted((r for r in rows if start - RECENT_HOURS * 3600 <= ended(r) <= start + 60), key=lambda r: -ended(r))
    out = []
    for r in picked:
        remaining = BODY_MAX - len(r["body"]) - 2
        if remaining < 150:
            continue
        out.append({"key": f"E{len(out) + 1}", "id": r["id"], "title": r["title"], "body": r["body"],
                    "date": local(ended(r)).strftime("%m-%d"), "remaining": remaining, "ended": ended(r)})
        if len(out) >= CANDIDATES:
            break
    return out


def prompt(seg: Segment, cands: list[dict], names: dict, known_threads: list[str] | None = None) -> str:
    first, last = local(seg.messages[0].ts), local(seg.messages[-1].ts)
    lines = [f"今天是 {first:%Y-%m-%d}（北京时间）。", "",
             "已有线索：" + ("、".join(known_threads) if known_threads else "（还没有）"), "",
             "可以续接的旧 Event（只在明显是同一件事的后续时用 continue）："]
    if not cands:
        lines.append("无")
    for c in cands:
        # 续写接在旧正文末尾：给开头和结尾（11-22：原来只给前 800 字，模型看不到旧那条最后写到哪，续写重复或接错）
        body = c["body"] if len(c["body"]) <= 800 else c["body"][:250] + "……（中间省略）……" + c["body"][-550:]
        lines += [f"[{c['key']}] {c['title']}（{c['date']}，续写最多 {c['remaining']} 字）", f"旧正文：{body}", ""]
    lines += ["", f"这段聊天（{len(seg.messages)} 条，{first:%m-%d %H:%M} 到 {last:%m-%d %H:%M}）："]
    for i, m in enumerate(seg.messages, 1):
        lines.append(f"[{i}] {local(m.ts):%m-%d %H:%M} {speaker(m.role, names)}：{show(m)}")
    lines += ["", '直接输出 JSON（以 {"events" 开头），不要先写分析或说明。']
    return "\n".join(lines)


def parse(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise Invalid("没有找到 JSON 对象")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError as exc:
        raise Invalid(f"JSON 解析不了（{exc.msg}，多半是正文字符串里有没转义的英文双引号，引用请改用「」，其余内容不用改）") from None
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise Invalid('顶层要是 {"events": [...]}')
    return data


QUOTE = re.compile(r"「([^「」]{1,200})」|“([^“”]{1,200})”")   # 12-02：和存稿核对（drafts.QUOTE）一致，“”也算引号
NUMBER = re.compile(r"\d+(?:\.\d+)?")
LOOSE = re.compile(r"[\s\W_]+")


def _loose(text: str) -> str:
    return LOOSE.sub("", text).casefold()


def unquote_unverified(body: str, said: str) -> str:
    """「」里的话在这段原话里找不到（忽略标点空格）就去掉引号：不让改写过的话冒充原话。"""
    def keep(m):
        q = m[1] if m[1] is not None else m[2]
        return m[0] if not _loose(q) or _loose(q) in said else q
    return QUOTE.sub(keep, body)


def unknown_numbers(body: str, seg: Segment) -> list[str]:
    """正文里两位以上的阿拉伯数字（含小数），在这段原话和时间里都找不到的。"""
    source = "\n".join(f"{local(m.ts):%Y-%m-%d %H:%M} {m.text}" for m in seg.messages)
    have = set(NUMBER.findall(source))
    return [x for x in dict.fromkeys(NUMBER.findall(body)) if (len(x) >= 2) and x not in have and x not in source]


def validate(data: dict, seg: Segment, cands: list[dict], known: list[str] | None = None, *,
             strict: bool = False, dropped: list[dict] | None = None) -> list[dict]:
    """strict：正文里有原话没有的数字就不收（让模型照原话改一次）；重试那次不再卡，免得整段失败。
    dropped：给了就把没收的（原话太少、不认识的线索名）记进去，写库时存进 organize_drops，记忆页能看。"""
    dropped = dropped if dropped is not None else []
    events, by_key, n = data["events"], {c["key"]: c for c in cands}, len(seg.messages)
    used: dict[int, int] = {}      # 消息编号 → 第几条 Event 先用了它
    if len(events) > MAX_EVENTS:
        raise Invalid(f"一段最多 {MAX_EVENTS} 条 Event")
    out, targets = [], set()
    for i, e in enumerate(events, 1):
        if not isinstance(e, dict):
            raise Invalid(f"第 {i} 条不是对象")
        action = e.get("action")
        body = str(e.get("body") or "").strip()
        evidence = e.get("evidence")
        if action not in ("new", "continue"):
            raise Invalid(f"第 {i} 条 action 只能是 new 或 continue")
        if not body:
            raise Invalid(f"第 {i} 条正文是空的")
        if not isinstance(evidence, list) or not evidence or any(type(x) is not int or not 1 <= x <= n for x in evidence):
            raise Invalid(f"第 {i} 条 evidence 要是这段里的消息编号（1~{n}），至少一个")
        shared = [x for x in dict.fromkeys(evidence) if x in used]
        if shared and strict:
            raise Invalid(f"第 {i} 条和第 {used[shared[0]]} 条都用了消息 {'、'.join(map(str, shared[:6]))}：一条消息只能归一件事；"
                          "是同一件事就合成一条，不是就把消息分清楚")
        evidence = [x for x in evidence if x not in used]   # 重试那次不再卡：重复的消息归先出现的那条
        if not evidence:
            dropped.append({"reason": "消息都归了别条", "title": str(e.get("title") or e.get("target") or "")[:TITLE_MAX + 4],
                            "raw_ids": [seg.messages[x - 1].id for x in shared], "note": ""})
            continue
        for x in evidence:
            used[x] = i
        # 11-22：引号和数字按这条自己的 evidence 核对（原来按整段，别的话题的原话、数字串进来也过）
        own = Segment(seg.session, [seg.messages[x - 1] for x in sorted(set(evidence))])
        body = unquote_unverified(body, _loose("\n".join(m.text for m in own.messages)))
        if strict and (odd := unknown_numbers(body, own)):
            raise Invalid(f"第 {i} 条正文里的数字 {'、'.join(odd[:6])} 在这条 evidence 的原话里找不到：数字、日期、金额照原话的写法抄，不换算不改写；原话没有的去掉")
        item = {"action": action, "body": body, "evidence": sorted(set(evidence))}
        if action == "new":
            title = str(e.get("title") or "").strip()
            if not title or len(title) > TITLE_MAX:
                raise Invalid(f"第 {i} 条标题要有，且不超过 {TITLE_MAX} 字")
            if len(body) > BODY_MAX:
                raise Invalid(f"第 {i} 条正文 {len(body)} 字，超过 {BODY_MAX}")
            importance = e.get("importance")
            item.update(title=title, importance=min(10, max(1, importance)) if type(importance) is int else 3)
        else:
            target = e.get("target")
            if target not in by_key:
                raise Invalid(f"第 {i} 条续接的 {target!r} 不在可以续接的列表里")
            if target in targets:
                raise Invalid(f"{target} 被续接了两次，合成一条")
            if not continuable(by_key[target], own, body):
                if strict:
                    raise Invalid(f"第 {i} 条续接 {target}：这段离那件事最后一句隔了 {CONTINUE_GAP_HOURS} 小时以上，聊的也不是同一件事，"
                                  "不能续接，改成 action=new 并写标题")
                title = (str(e.get("title") or "").strip() or re.split(r"[。！？\n，]", body)[0])[:20] or "（续接被拦下）"
                item.update(action="new", title=title, importance=3)
                said = sum(len(seg.messages[x - 1].text.strip()) for x in item["evidence"])
                if said < MIN_EVIDENCE_CHARS:
                    dropped.append(drop("原话太少", item, seg, f"续接被拦下改成新写，绑的原话 {said} 字，不到 {MIN_EVIDENCE_CHARS} 字"))
                    continue
                try:
                    item["threads"] = [t for t in threads.parse_items(e.get("threads")) if t["name"] in (known or ())]
                except BadRequest:
                    item["threads"] = []
                item["threads"] = check_threads(item["threads"], title + "\n" + body, "\n".join(m.text for m in own.messages))
                out.append(item)
                continue
            if len(body) > by_key[target]["remaining"]:
                # 旧那条快写满了：改成新建一条接着写（标题沿用加"后续"），不让整段失败（11-11 三段因此失败）
                if len(body) > BODY_MAX:
                    raise Invalid(f"第 {i} 条续写 {len(body)} 字，超过 {BODY_MAX}，拆成几条 new")
                base = re.sub(r"(（后续）)+$", "", by_key[target]["title"])   # 不叠成「（后续）（后续）」
                title = base[:TITLE_MAX - 4] + "（后续）"
                item.update(action="new", title=title, importance=3, follows=by_key[target]["id"])
            else:
                targets.add(target)
                item["target"] = target
        said = sum(len(seg.messages[x - 1].text.strip()) for x in item["evidence"])
        if item["action"] == "new" and said < MIN_EVIDENCE_CHARS:
            # 原话太少（比如只有一来一回的晚安）：不当成一件事，不让整段失败
            dropped.append(drop("原话太少", item, seg, f"绑的原话 {said} 字，不到 {MIN_EVIDENCE_CHARS} 字"))
            continue
        try:
            asked = threads.parse_items(e.get("threads"))
        except BadRequest:
            asked = []                    # 线索写坏了不影响 Event 本身
            dropped.append(drop("线索格式不对", item, seg, "线索没挂上，Event 照写"))
        item["threads"] = [t for t in asked if t["name"] in (known or ())]
        odd = [t["name"] for t in asked if t["name"] not in (known or ())]
        if odd:                           # 不认识的名字不收（整理不新建线索）
            dropped.append(drop("线索名不认识", item, seg, "、".join(odd[:5]) + "（没挂上，Event 照写）"))
        item["threads"] = check_threads(item["threads"], item.get("title", "") + "\n" + body,
                                        "\n".join(m.text for m in own.messages))
        out.append(item)
    for item in out:          # 12-02 t5e/t5h：硬检查这里只标记；第一次出稿里被标的，由 organize 只把这几份单独退回重写
        if got := hard_check.problems(item["body"], said_of(seg, item["evidence"])):
            item["hard_check"] = got
    return out


def said_of(seg: "Segment", evidence: list[int]) -> list[tuple[str, str]]:
    return [(seg.messages[x - 1].role, seg.messages[x - 1].text) for x in evidence]


# ---------- 硬检查没过的稿单独退回重写（没问题的稿不重写，只重写有问题的） ----------

PROMPT_TAIL = '直接输出 JSON（以 {"events" 开头），不要先写分析或说明。'


def rewrite_prompt(user: str, bad: list[dict]) -> str:
    """只列没过硬检查的稿（R1、R2…）。过了的稿不出现在这里，模型碰不到。"""
    n = len(bad)
    lines = [user.removesuffix(PROMPT_TAIL).rstrip(), "",
             f"上面这段整理出的稿里有 {n} 份硬检查没过，只重写这 {n} 份；其余的稿已经收下，不要再写、不要提。",
             "每份按「硬检查没过」的原因改正文（只改这几处，别的照旧），新写的稿标题可以顺手改；evidence、续接对象由程序沿用，不用写。",
             f"送来几份交回几份：一共 {n} 份，一份对一份、用同一个 key，不合并、不拆分、不丢。", ""]
    for i, e in enumerate(bad, 1):
        head = f"续接 {e['target']} 的续写" if e["action"] == "continue" else f"标题：{e['title']}"
        lines += [f"[R{i}] {head}", f"正文：{e['body']}", "硬检查没过：" + "；".join(e["hard_check"]), ""]
    lines.append('只输出 JSON：{"rewrites": [{"key": "R1", "title": "…", "body": "…"}]}，不要任何分析或说明。')
    return "\n".join(lines)


def _rewrites(text: str | None, keys: list[str]) -> dict[str, list[dict]]:
    text = text or ""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise Invalid("没有找到 JSON 对象")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError as exc:
        raise Invalid(f"JSON 解析不了（{exc.msg}）") from None
    items = (data.get("rewrites") if "rewrites" in data else data.get("events")) if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise Invalid('顶层要是 {"rewrites": [...]}')
    items = [x for x in items if isinstance(x, dict)]
    if items and all("key" not in x for x in items) and len(items) == len(keys):
        return {k: [x] for k, x in zip(keys, items)}      # 没写 key 但份数对得上：按顺序一一对应
    out: dict[str, list[dict]] = {}
    for x in items:
        if x.get("key") in keys:                          # 多交的、key 不认识的不收
            out.setdefault(x["key"], []).append(x)
    return out


def apply_rewrites(text: str | None, bad: list[dict], seg: "Segment", cands: list[dict], failure: str = "") -> int:
    """把重写结果按 key 套回送去的那几份（一份进一份出），返回重写后合格的份数。
    - 份数守恒：某份没交回（份数变少）或交了两份 = 违规，那份保留原稿、原因里加一句，照现有标记流程进待处理；
    - 交回的再过一遍硬检查：过了去掉标记入库，没过换成新原因带标记进待处理；
    - 只收 title/body：evidence、action、续接对象、线索沿用原稿。"""
    sent = {f"R{i}": e for i, e in enumerate(bad, 1)}
    got: dict[str, list[dict]] = {}
    if not failure:
        try:
            got = _rewrites(text, list(sent))
        except Invalid as exc:
            failure = f"重写结果不合格（{exc}）"
    returned = sum(len(v) for v in got.values())
    by_key, ok = {c["key"]: c for c in cands}, 0
    for key, e in sent.items():
        back = got.get(key) or []
        if failure or len(back) != 1:
            why = failure or (f"重写份数变少：送去 {len(sent)} 份只交回 {returned} 份，这份没交回" if not back
                              else f"重写时这份交回了 {len(back)} 份，要一份进一份出")
            e["hard_check"] = [*e["hard_check"], why + "，保留原稿"]
            continue
        body = str(back[0].get("body") or "").strip()
        limit = by_key[e["target"]]["remaining"] if e["action"] == "continue" else BODY_MAX
        if not body or len(body) > limit:
            e["hard_check"] = [*e["hard_check"], ("重写交回的正文是空的" if not body else f"重写后 {len(body)} 字，超过 {limit}") + "，保留原稿"]
            continue
        e["body"] = unquote_unverified(body, _loose("\n".join(seg.messages[x - 1].text for x in e["evidence"])))
        title = str(back[0].get("title") or "").strip()
        if e["action"] == "new" and not e.get("follows") and title and len(title) <= TITLE_MAX:
            e["title"] = title
        if again := hard_check.problems(e["body"], said_of(seg, e["evidence"])):
            e["hard_check"] = again
        else:
            e.pop("hard_check", None)
            ok += 1
    return ok


HAN = re.compile(r"[㐀-鿿]{2,}")


def continuable(cand: dict, own: "Segment", body: str) -> bool:
    """程序硬性检查续接：隔得近照旧；隔了 CONTINUE_GAP_HOURS 以上，要旧那条（标题 + 正文结尾）和这次的原话+续写字面上
    够像才行。cand 里没有 ended（旧调用）就不拦。"""
    ended = cand.get("ended")
    if not ended or not own.messages:
        return True
    if own.messages[0].ts - ended <= CONTINUE_GAP_HOURS * 3600:
        return True
    old = _bigrams(cand["title"] + "\n" + cand["body"][-400:])
    new = _bigrams(("\n".join(m.text for m in own.messages) + "\n" + body)[:1500])
    return bool(old and new) and len(old & new) / min(len(old), len(new)) >= CONTINUE_SAME_TOPIC
THREAD_MIN_SHARE = 0.15


def _bigrams(text: str) -> set[str]:
    return {w[i:i + 2] for w in HAN.findall(text) for i in range(len(w) - 1)}


def check_threads(items: list[dict], body: str, said: str) -> list[dict]:
    """11-22：补跑里两条挂错线索——「六级作文只拿8分」整条讲作文却挂上「六级单词进度」（只是顺带提到），
    「拉完继续学六级」备注把原话的「五个题」写成了「5题」。程序再兜一层：
    - 正文里提到这条线的句子不到 15%，算顺带提到，不挂；
    - 备注里的数字这条的原话里没有，备注清空（线照挂，免得错数字进线索）。"""
    sentences = [x for x in re.split(r"[。！？!?\n]", body) if x.strip()]
    out = []
    for t in items:
        keys = _bigrams(t["name"])
        hit = sum(1 for x in sentences if _bigrams(x) & keys)
        if keys and sentences and hit / len(sentences) < THREAD_MIN_SHARE:
            continue
        if any(x not in said for x in NUMBER.findall(t.get("note") or "")):
            t = {**t, "note": ""}
        out.append(t)
    return out


def drop(reason: str, item: dict, seg: Segment, note: str = "") -> dict:
    """没收的一条：原因、标题、绑的原话（raw_messages.id）。不存正文。"""
    return {"reason": reason, "title": str(item.get("title") or item.get("target") or "")[:TITLE_MAX + 4],
            "raw_ids": [seg.messages[x - 1].id for x in item.get("evidence", [])], "note": note[:200]}


DROPS = """
CREATE TABLE IF NOT EXISTS organize_drops (
  id INTEGER PRIMARY KEY,
  segment TEXT NOT NULL,                     -- organize_segments.id
  reason TEXT NOT NULL,                      -- 原话太少 / 线索名不认识 / 线索格式不对
  title TEXT NOT NULL DEFAULT '',
  raw_ids TEXT NOT NULL DEFAULT '[]',        -- 绑的原话 id（JSON），不存正文
  note TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS organize_drops_segment ON organize_drops(segment);
"""


def save_drops(conn, seg: Segment, dropped: list[dict]) -> None:
    conn.execute("DELETE FROM organize_drops WHERE segment=?", (seg.id,))     # 重试只留最后一次的
    conn.executemany("INSERT INTO organize_drops (segment, reason, title, raw_ids, note, at) VALUES (?,?,?,?,?,?)",
                     [(seg.id, d["reason"], d["title"], store.dumps(d["raw_ids"]), d["note"], store.now())
                      for d in dropped])


# ---------- 写库 ----------

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def write(path, seg: Segment, plan: list[dict], cands: list[dict], *, model: str, attempts: int,
          dropped: list[dict] | None = None) -> list[str]:
    """11-22：整理写出来的不再直接存成记忆，而是进「待处理」（drafts 表），由他检查、补情绪和感受后才存成正式记忆。
    continue 接在还没处理的旧稿后面（正文接上、原话合并）。"""
    by_key, ids = {c["key"]: c for c in cands}, []
    with store.transaction(path) as conn:
        if conn.execute(
            "SELECT 1 FROM raw_messages WHERE id IN (SELECT value FROM json_each(?)) "
            "AND json_extract(extra,'$.superseded')=1 LIMIT 1", (store.dumps([m.id for m in seg.messages]),),
        ).fetchone():
            raise RuntimeError("整理期间有原话被删除，请重新读取原话")
        for e in plan:
            ev = sorted((seg.messages[i - 1] for i in e["evidence"]), key=lambda m: (m.ts, m.id))
            if e["action"] == "new":
                extra = {"organize_model": model, "schema": "weimian-organize-v2", "importance": e.get("importance")}
                if e.get("hard_check"):       # 重写后仍没过硬检查：带着原因进待处理，由他裁决
                    extra["hard_check"] = e["hard_check"]
                if e.get("follows"):
                    extra["follows"] = e["follows"]
                    old = conn.execute("SELECT threads FROM drafts WHERE id=?", (e["follows"],)).fetchone()
                    for t in (json.loads(old[0]) if old else []):
                        if all(x["name"] != t["name"] for x in e["threads"]):
                            e["threads"].append({"name": t["name"], "note": ""})
                    e["threads"] = e["threads"][:threads.PER_MEMORY]
                mid = drafts.insert(conn, title=e["title"], body=e["body"], date=f"{local(ev[0].ts):%Y-%m-%d}",
                                    raw_ids=[m.id for m in ev], threads_=e.get("threads") or [],
                                    started_at=_iso(ev[0].ts), ended_at=_iso(ev[-1].ts), segment=seg.id, extra=extra)
            else:
                mid = by_key[e["target"]]["id"]
                row = conn.execute("SELECT * FROM drafts WHERE id=? AND status='pending'", (mid,)).fetchone()
                if row is None:
                    raise RuntimeError(f"要续接的稿 {mid} 已经被处理了")
                raw = sorted(set(json.loads(row["raw_ids"])) | {m.id for m in ev})
                have = json.loads(row["threads"])
                for t in e.get("threads") or []:
                    if all(x["name"] != t["name"] for x in have) and len(have) < threads.PER_MEMORY:
                        have.append(t)
                ended = max(store.epoch(row["ended_at"]) or 0, ev[-1].ts)
                ext = json.loads(row["extra"] or "{}")
                if e.get("hard_check"):       # 续写那段没过硬检查：原因记到这份稿上
                    ext["hard_check"] = list(dict.fromkeys([*(ext.get("hard_check") or []), *e["hard_check"]]))
                conn.execute("UPDATE drafts SET body=?, raw_ids=?, threads=?, ended_at=?, extra=?, revision=revision+1, updated_at=? "
                             "WHERE id=?", (row["body"].rstrip() + "\n\n" + e["body"], store.dumps(raw), store.dumps(have),
                                            _iso(ended), store.dumps(ext), store.now(), mid))
            ids.append(mid)
        _mark(conn, seg, "done", ids, "", attempts, model)
        save_drops(conn, seg, dropped or [])
    return ids


def _mark(conn, seg: Segment, status: str, ids: list[str], error: str, attempts: int, model: str) -> None:
    ms = seg.messages
    conn.execute("INSERT OR REPLACE INTO organize_segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (seg.id, seg.session, ms[0].id, ms[-1].id, ms[0].ts, ms[-1].ts, len(ms), status, store.dumps(ids),
                  error[:300], attempts, model, store.now()))


def mark(path, seg: Segment, status: str, error: str, attempts: int, model: str) -> None:
    with store.transaction(path) as conn:
        _mark(conn, seg, status, [], error, attempts, model)


# ---------- 跑一遍 ----------

async def organize(path, seg: Segment, llm, *, embedder=None, index=None, names: dict | None = None,
                   retry: bool = False) -> Result:
    """retry：记忆页手动重试，失败过几次都再试一次（定时任务最多试 MAX_ATTEMPTS 次）。"""
    names = names or {}
    with store.reading(path) as conn:
        row = conn.execute("SELECT status, attempts FROM organize_segments WHERE id=?", (seg.id,)).fetchone()
    if row and (row["status"] in ("done", "skipped") or (row["attempts"] >= MAX_ATTEMPTS and not retry)):
        return Result(row["status"] if row["status"] != "failed" else "given_up")
    attempts = (row["attempts"] if row else 0) + 1
    if seg.chars < MIN_CHARS:
        mark(path, seg, "skipped", "太短", attempts, "")
        return Result("skipped")
    similar: dict = {}                    # 11-22：续接对象换成待处理的稿（没有向量），不再算这段的向量
    threads.ensure(path)
    with store.reading(path) as conn:
        cands = candidates(conn, seg, similar)
        known = threads.names_for_prompt(conn)
    system = RULES.format(ai_name=names.get("ai_name") or "AI", user_name=names.get("user_name") or "用户")
    user, error = prompt(seg, cands, names, known), ""
    for attempt in range(2):
        try:
            reply = await llm.complete("memory_organize", system, user + (f"\n\n上一次的输出不合格：{error}。只输出改正后的完整 JSON，"
                                                                           "不要任何分析或说明。" if error else ""),
                                       max_tokens=8192, temperature=0.3, session=seg.session)
        except Exception as exc:
            error = f"模型调用失败：{str(exc)[:120]}"
            break
        dropped: list[dict] = []
        try:
            plan = validate(parse(reply.text), seg, cands, known, strict=attempt == 0, dropped=dropped)
        except Invalid as exc:
            error = str(exc)
            continue
        if attempt == 0 and (bad := [e for e in plan if e.get("hard_check")]):
            # 12-02 t5h：只把没过的这几份带着各自原因退回重写；过了的原样留在 plan 里，不再发给模型
            text, failure = None, ""
            try:
                text = (await llm.complete("memory_organize", system, rewrite_prompt(user, bad),
                                           max_tokens=8192, temperature=0.3, session=seg.session)).text
            except Exception as exc:
                failure = f"重写调用失败：{str(exc)[:120]}"
            apply_rewrites(text, bad, seg, cands, failure)
        ids = write(path, seg, plan, cands, model=llm.model, attempts=attempts, dropped=dropped)
        if flagged := sum(1 for e in plan if e.get("hard_check")):
            log.warning("整理 %s：%d 条重写后仍没过硬检查，带着原因进待处理", seg.id, flagged)
        return Result("done", ids)
    mark(path, seg, "failed", error, attempts, llm.model)
    log.warning("整理失败 %s：%s", seg.id, error)
    return Result("failed", error=error)


async def run(path, llm, sessions: list[str], *, since: float, until: float | None = None, now: float | None = None,
              embedder=None, names: dict | None = None, limit: int = 50) -> dict:
    """整理 since 之后、已经收尾（最后一句离 now ≥30 分钟，且不晚于 until）的段。返回每种结果的段数。"""
    now = now or datetime.now(timezone.utc).timestamp()
    cutoff = min(now - GAP, until if until is not None else now)
    with store.reading(path) as conn:
        msgs = load(conn, sessions, since, now)
    todo = [s for s in segments(msgs) if s.messages[-1].ts <= cutoff]
    index = vectors.Index(path) if embedder is not None else None
    out: dict = {"segments": len(todo), "events": []}
    for seg in todo[:limit]:
        got = await organize(path, seg, llm, embedder=embedder, index=index, names=names)
        out[got.status] = out.get(got.status, 0) + 1
        out["events"] += got.events
    if len(todo) > limit:
        out["left"] = len(todo) - limit
    return out
