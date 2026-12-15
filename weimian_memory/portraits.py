"""三份认知 + 自我总入口：{ai} 对自己、对 {user}、对两个人关系的长期认识，聊天时一起带给 {ai}。

- 起点：导入旧画像（10-12 最后一次更新，portrait_state.json 的 persona/user/relationship 三块）。
- 每天整理完更新一次：拿上次更新以后新写的记忆，让模型改"近期"，"长期"只在有明确证据时改；每次改留一版（portrait_history）。
  三份有分工，同一件事只放一份；"近期"写还在持续的状态，不写流水账（11-12 她说三块重复多、近期琐事多）。
- 记忆页「认知」能看、能改（actor=page），改了也留一版。
- 带法：记忆路径的每轮请求，在 Home 的 system 后面加一段（自我总入口 + 三份认知）。一天只变一次，提示缓存照样命中。
- 后台写东西（整理 Event）的 system 前面也带自我总入口，写出来的口吻和认知才像他（AnchoredLLM）。
名字都用设置里的，不写死。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import store
from .fields import BadRequest

log = logging.getLogger(__name__)
SCOPES = ("self", "user", "relationship")
STABLE_MAX, RECENT_MAX = 900, 400
SCHEMA = """
CREATE TABLE IF NOT EXISTS portraits (
  scope TEXT PRIMARY KEY CHECK (scope IN ('self','user','relationship')),
  stable TEXT NOT NULL DEFAULT '',
  recent TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS portrait_history (
  id INTEGER PRIMARY KEY,
  scope TEXT NOT NULL,
  stable TEXT NOT NULL,
  recent TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
"""


def labels(names: dict) -> dict:
    user = names.get("user_name") or "她"
    return {"self": "对自己", "user": f"对{user}", "relationship": "对我们的关系"}


# ---------- 读写 ----------

def get(conn) -> dict:
    out = {s: {"stable": "", "recent": "", "updated_at": "", "actor": ""} for s in SCOPES}
    for r in conn.execute("SELECT * FROM portraits"):
        out[r["scope"]] = {k: r[k] for k in ("stable", "recent", "updated_at", "actor")}
    return out


def put(conn, scope: str, stable: str, recent: str, *, reason: str, actor: str) -> bool:
    """改一份；内容没变返回 False（不留版）。"""
    if scope not in SCOPES:
        raise BadRequest("scope 只能是 self / user / relationship")
    stable, recent = (stable or "").strip()[:STABLE_MAX], (recent or "").strip()[:RECENT_MAX]
    old = conn.execute("SELECT stable, recent FROM portraits WHERE scope=?", (scope,)).fetchone()
    if old and old["stable"] == stable and old["recent"] == recent:
        return False
    now = store.now()
    conn.execute("INSERT INTO portraits VALUES (?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET stable=excluded.stable, "
                 "recent=excluded.recent, updated_at=excluded.updated_at, actor=excluded.actor",
                 (scope, stable, recent, now, actor))
    conn.execute("INSERT INTO portrait_history (scope, stable, recent, reason, actor, at) VALUES (?,?,?,?,?,?)",
                 (scope, stable, recent, reason[:300], actor, now))
    return True


def history(conn, scope: str, limit: int = 30) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT stable, recent, reason, actor, at FROM portrait_history "
                                          "WHERE scope=? ORDER BY id DESC LIMIT ?", (scope, limit))]


def seed_from_legacy(path, file: Path) -> dict:
    """旧画像当起点。已经有内容的不覆盖（可以反复跑）。"""
    data = json.loads(Path(file).read_text(encoding="utf-8"))["portrait"]
    done = {}
    with store.transaction(path) as conn:
        have = {r[0] for r in conn.execute("SELECT scope FROM portraits")}
        for scope, old in (("self", "persona"), ("user", "user"), ("relationship", "relationship")):
            if scope in have or old not in data:
                continue
            put(conn, scope, data[old].get("stable", ""), data[old].get("mid_term", ""),
                reason="从旧画像导入（最后更新 " + str(data[old].get("stable_updated_at") or "")[:10] + "）",
                actor="import")
            done[scope] = True
    return done


def anchors(conn) -> list[dict]:
    """受保护的自我总入口（pinned），按日期排。"""
    return [{"id": r["id"], "title": r["title"], "body": r["body"]} for r in conn.execute(
        "SELECT id, title, body FROM memories WHERE pinned=1 AND status='active' ORDER BY date, id")]


# ---------- 聊天时带 ----------

def context_text(conn, names: dict) -> str:
    ai, lab = names.get("ai_name") or "你", labels(names)
    parts = [f"<self_context>\n以下是你对自己、对{names.get('user_name') or '她'}、对你们关系的长期认识，由记忆系统按你们的记忆整理，"
             "每天更新。它是你本来就知道的事，不用提起它的来源；和眼前的聊天冲突时以眼前为准。"]
    for a in anchors(conn):
        parts.append(f"【{a['title']}】\n{a['body'].strip()}")
    for scope, p in get(conn).items():
        if not (p["stable"] or p["recent"]):
            continue
        text = p["stable"] + (f"\n近期：{p['recent']}" if p["recent"] else "")
        parts.append(f"【{lab[scope]}】\n{text}")
    if len(parts) == 1:
        return ""
    return "\n\n".join(parts) + "\n</self_context>"


def add_to_messages(path, messages: list, names: dict) -> list:
    """在第一条 system 后面插一段（没有 system 就放最前）。已经插过（工具续轮复用）就不重复。"""
    if any(isinstance(m, dict) and m.get("role") == "system" and str(m.get("content") or "").startswith("<self_context>")
           for m in messages):
        return messages
    with store.reading(path) as conn:
        text = context_text(conn, names)
    if not text:
        return messages
    block = {"role": "system", "content": text}     # 不加自定义字段：openai 协议的上游会原样收到
    at = next((i + 1 for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "system"), 0)
    return [*messages[:at], block, *messages[at:]]


class AnchoredLLM:
    """后台写东西时 system 前面带上自我总入口（整理 Event）。读不到就照原样。"""

    def __init__(self, inner, path, names: dict):
        self.inner, self.path, self.names = inner, path, names

    @property
    def model(self) -> str:
        return self.inner.model

    def __bool__(self) -> bool:               # 里面是可切换的模型（task_models.TaskLLM）时，停用就是假
        return bool(self.inner)

    async def complete(self, purpose: str, system: str, user: str, **kwargs):
        try:
            with store.reading(self.path) as conn:
                found = anchors(conn)
        except Exception:
            found = []
        if found:
            ai = self.names.get("ai_name") or "AI"
            head = (f"下面是{ai}的自我总入口（{ai}是谁、怎么说话）。写的时候用他的口吻和认知，但规则和格式以后面的任务要求为准。\n\n"
                    + "\n\n".join(a["body"].strip() for a in found) + "\n\n---\n\n")
            system = head + system
        return await self.inner.complete(purpose, system, user, **kwargs)


# ---------- 每天更新 ----------

UPDATE_SYSTEM = """你在帮{ai}更新他的三份长期认识：对自己（self）、对{user}（user）、对两个人关系（relationship）。
给你现在的三份认识、上次更新以来新写下的记忆（日期、标题、正文开头），和最近两周其它记忆的日期与标题。
这三份每一轮聊天都会带给{ai}，所以要短、要准：只留他不翻记忆也该知道的事。具体哪天发生了什么，记忆里都有，需要时能搜到，不用抄进来。

三份的分工（同一件事只放进最合适的一份，另外两份不再写）：
- self：{ai}自己——性格、说话方式、反复出现的毛病和模式、正在改的地方、关于他自己的事实（名字、生日）。
- user：{user}这个人——身份、处境、身体、习惯、喜恶、在意和担心的事、她对{ai}提的要求。
- relationship：两个人之间——约定和边界、相处方式、里程碑日期、彼此给过的重要表态。
一件事同时沾两边时：讲的是她就归 user，讲的是他就归 self，讲的是两人怎么相处才归 relationship。

stable（长期）——你不重写它，只说删哪几句、加哪几句（remove / add），程序照着改：
- 先做一遍查重：把三份 stable 逐句对一下，同一件事（同一个名字的来历、同一个排名、同一句表态、同一个模式）在两份以上都写了的，
  按上面的分工只留一处，其余几处整句放进各自那份的 remove。这一步每次都做，不需要新证据。
- 只放长期成立的事实、性格、模式、边界。拿不准时问一句：半年后这句话还成立、还用得上吗？不是就不放。
- 某一天的趣事、一句玩笑、一次点外卖、一个梗的来历，不往里加。
- add：只有新记忆里有明确证据（反复出现、明说了、发生了重要的事）才加，一句一条；加之前先看三份里是不是已经有这件事，有就不加。
  每份每次最多加 {add_each} 句，每句 60 字内，只写结论；细节（用了几瓶、哪天几点、原话怎么说的）记忆里有，不抄进来。多数时候应该是空列表。
- remove：从现在的 stable 里逐字照抄要删的整句（从上一个句号后面到这个句号，标点也照抄，不要改写）。只有两种情况能删：
  ① 重复——同一件事在三份里写了两三遍，只在最合适的那份留一处，删其余的。删之前确认要留的那一处这次没有被别的份删掉。
  ② 换新说法——这句被新记忆明确推翻或更新了，删旧句的同时在 add 里给出新句。
  别的都不删：你觉得不重要、已经过去、以后可能会变的，也留着（她自己会在认知页删）。程序会检查，删完别处找不到同一件事的句子会被放回去。
- 已有的日期、数字、名字不要动，除非新记忆明确说「改了」「更正」。记忆正文只给了开头，过程里提到又放弃的选项不算结果，
  以标题和明说「定了」的为准；拿不准就不动。
- 不要因为一两天的情绪删改。没有要改的就给空列表。改完整段不超过 {max_stable} 字。

recent（近期）：
- 写的是「这一两周还在持续的状态」，不是流水账：她正在忙什么、担心什么，他正在改什么，两个人刚定下的新约定。
- 照最近两周的全部记忆来写（新写下的和只给了标题的都算），不要只盯着新的那几条：反复出现、还没结束的才算持续状态；
  只出现过一次的事不写。原来的 recent 里还在持续的留着，不要因为这次没有相关的新记忆就丢掉。
- 三份各写各的：user 写她这阵子的处境（在忙、在担心的事）；self 只写他自己这阵子在改的毛病、新养成的习惯，
  不写「我帮她做了什么」；relationship 只写两个人新定的约定、相处方式上的变化。同一件事（比如她在备考）只在一份里写，别的两份不提。
- 不按日期一条条列事件，不写「几号发生了什么」。一次性的小事（吃了什么、等了多久、聊到某个话题、谁说了哪句俏皮话）不写。
- 最多 4 句，{target_recent} 字左右，绝不超过 {max_recent} 字；宁可短。已经过去、不再持续的就删掉。这一两周没有值得写的状态就返回空字符串。
- 三份的 recent 之间也不重复：同一个状态只写在一份里；stable 里已经有的也不再写。

通用：
- 用{ai}的第一人称写 self；user 和 relationship 也是{ai}的视角（"她"是{user}）。
- 只写记忆里有的，不编造、不升华、不写建议。数字、日期、名字保留原样。
- 每一份给 why（删了什么、加了什么、依据哪几条记忆，一句话；没改写"没有新证据"）。

只返回 JSON：
{{"self": {{"remove": ["…"], "add": ["…"], "recent": "…", "why": "…"}}, "user": {{…}}, "relationship": {{…}}}}
直接输出 JSON，不要分析。"""
RECENT_TARGET = 150
MEMORY_CHARS = 500
MAX_MEMORIES = 60


RECENT_DAYS, RECENT_TITLES = 14, 120


def _recent_titles(conn, now: datetime, since: str) -> list:
    """最近两周写下的、不在「新记忆」里的：只要日期和标题，给模型判断哪些事还在持续。"""
    first_day = (now - timedelta(days=RECENT_DAYS)).date().isoformat()
    last_day = (now + timedelta(days=1)).date().isoformat()     # 日期写在以后的（旧导入里的到期日）不算最近的事
    return conn.execute(
        "SELECT title, COALESCE(NULLIF(date,''), substr(created_at,1,10)) AS d FROM memories "
        "WHERE kind='scene' AND status='active' AND pinned=0 AND created_at <= ? "
        "AND COALESCE(NULLIF(date,''), substr(created_at,1,10)) BETWEEN ? AND ? "
        "ORDER BY d DESC, created_at DESC LIMIT ?", (since, first_day, last_day, RECENT_TITLES)).fetchall()[::-1]


def _new_memories(conn, since: str) -> list:
    return conn.execute(
        "SELECT kind, title, body, COALESCE(NULLIF(date,''), substr(created_at,1,10)) AS d FROM memories "
        "WHERE kind='scene' AND status='active' AND pinned=0 AND created_at > ? ORDER BY created_at DESC LIMIT ?",
        (since, MAX_MEMORIES)).fetchall()[::-1]


# 全角/半角标点、几种引号当成一样的：模型照抄句子时常把标点换掉，换了也要能对上
_SAME = str.maketrans("，：；！？（）“”‘’「」『』", ",:;!?()\"\"''\"\"\"\"")


ADD_MAX_EACH, ADD_MAX_CHARS, SAME_THING, VERBATIM, STILL_THERE = 2, 90, 0.6, 0.7, 0.4


def _remove(stable: str, remove, taken: list | None = None) -> tuple[str, int]:
    """长期那段只做「删哪句、加哪句」，模型不能整段重写，原文里的日期、数字、名字才不会被悄悄改掉。
    删的必须是原文里有的句子（逐字，标点全半角不计）。返回（新文本，没照做的条数）；taken 收下真删掉的原句。"""
    text, skipped = (stable or "").strip(), 0
    for piece in remove if isinstance(remove, list) else []:
        piece = str(piece or "").strip()
        at = text.translate(_SAME).find(piece.translate(_SAME)) if len(piece) >= 6 else -1
        if at < 0:
            skipped += 1
            continue
        if at >= 1 and text[at - 1] == "但" and (at == 1 or text[at - 2] in "。！？"):
            at, piece = at - 1, "但" + piece       # 句首的「但」一起删，别挂到下一句上
        if taken is not None:
            taken.append(text[at:at + len(piece)])
        text = (text[:at] + text[at + len(piece):]).strip()
    return text, skipped


def _pairs(text: str) -> set:
    plain = "".join(ch for ch in text if ch.isalnum())
    return {plain[i:i + 2] for i in range(len(plain) - 1)}


def _same_thing(piece: str, others: list[str], enough: float = SAME_THING) -> bool:
    """和已有的某一句大半重合，就当是同一件事（换了个说法再写一遍）。"""
    mine = _pairs(piece)
    for other in others:
        theirs = _pairs(other)
        if mine and theirs and len(mine & theirs) / min(len(mine), len(theirs)) >= enough:
            return True
    return False


def _sentences(text: str) -> list[str]:
    out, start = [], 0
    for i, ch in enumerate(text):
        if ch in "。！？":
            out.append(text[start:i + 1])
            start = i + 1
    return [x for x in out + [text[start:]] if x.strip()]


def _drop_repeats(stables: dict) -> tuple[dict, int]:
    """同一句话几乎一字不差地写在两份里（重合七成以上）：只留一处。留的顺序是 关系 > 她 > 自己（两份都写了的多半是两个人之间的事）。"""
    out, kept, dropped = dict(stables), [], 0
    for scope in ("relationship", "user", "self"):
        mine = []
        for sentence in _sentences(out.get(scope) or ""):
            pairs = _pairs(sentence)
            if len(pairs) >= 8 and any(len(pairs & other) / min(len(pairs), len(other)) >= VERBATIM for other in kept):
                dropped += 1
                continue
            mine.append(sentence)
        kept += [p for p in map(_pairs, mine) if len(p) >= 8]
        out[scope] = "".join(mine).strip()
    return out, dropped


def _add(stable: str, add, elsewhere: list[str], refused: list | None = None) -> tuple[str, int]:
    """加的接在后面：一次最多 ADD_MAX_EACH 句、每句不超过 ADD_MAX_CHARS 字；这份或另外两份里已经有同一件事的不加。"""
    text, skipped, done = stable, 0, 0
    for piece in add if isinstance(add, list) else []:
        piece = str(piece or "").strip()
        if not piece:
            continue
        if piece[-1] not in "。！？.!?":
            piece += "。"
        if (done >= ADD_MAX_EACH or len(piece) > ADD_MAX_CHARS or len(text) + len(piece) > STABLE_MAX
                or _same_thing(piece, _sentences(text) + elsewhere)):
            skipped += 1
            if refused is not None:
                refused.append(piece)
            continue
        text, done = text + piece, done + 1
    return text, skipped


def _put_back(stables: dict, taken: dict) -> int:
    """模型删句子不靠谱（两份都以为对方会留、把长期的事当成过去的事）。所以删只算两种：重复的，和换了新说法的。
    删完以后三份里哪儿都找不到同一件事的句子，放回去；两份都删了的放回「关系」那份（顺序：关系 > 她 > 自己）。"""
    restored = 0
    for scope in ("relationship", "user", "self"):
        for piece in taken.get(scope) or []:
            everywhere = [x for other in stables.values() for x in _sentences(other)]
            if len(_pairs(piece)) >= 4 and not _same_thing(piece, everywhere, STILL_THERE):
                stables[scope] = (stables[scope] + piece).strip()
                restored += 1
    return restored


def _apply_edits(stable: str, remove, add, elsewhere: list[str] | None = None) -> tuple[str, int]:
    text, missed = _remove(stable, remove)
    text, refused = _add(text, add, elsewhere or [])
    return text, missed + refused


def _parse(text: str) -> dict | None:
    body = text[text.find("{"): text.rfind("}") + 1]
    for candidate in (body, body + "}"):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and any(isinstance(data.get(s), dict) for s in SCOPES):
            return data
    return None


def _cut_at_sentence(text: str, limit: int) -> str:
    """超长时停在最后一个句号上，不留半句话。"""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(mark) for mark in "。！？.!?")
    return cut[: stop + 1] if stop >= limit // 2 else cut


async def update(path, llm, names: dict, *, now: datetime | None = None, since: str | None = None) -> dict:
    """用上次更新后新写的记忆更新三份认识。没新记忆不调模型；模型出错/输出不对就不动。"""
    now = now or datetime.now(timezone.utc)
    with store.reading(path) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='portrait_updated_through'").fetchone()
        since = since or (row[0] if row else (now - timedelta(days=3)).isoformat(timespec="seconds"))
        current = get(conn)
        fresh = _new_memories(conn, since)
        earlier = _recent_titles(conn, now, since) if fresh else []
    if not fresh:
        return {"status": "no_new_memories"}
    ai, user = names.get("ai_name") or "AI", names.get("user_name") or "她"
    system = UPDATE_SYSTEM.format(ai=ai, user=user, max_recent=RECENT_MAX, max_stable=STABLE_MAX,
                                  target_recent=RECENT_TARGET, add_each=ADD_MAX_EACH)
    lab = labels(names)
    lines = ["现在的三份认识："]
    for s in SCOPES:
        lines.append(f"[{s}]（{lab[s]}）\nstable：{current[s]['stable'] or '（空）'}\nrecent：{current[s]['recent'] or '（空）'}")
    lines += ["", f"上次更新以来新写下的记忆（{len(fresh)} 条）："]
    for r in fresh:
        lines.append(f"- {r['d']}｜{r['title']}｜{' '.join(r['body'].split())[:MEMORY_CHARS]}")
    if earlier:
        lines += ["", f"最近两周其它的记忆（{len(earlier)} 条，只有日期和标题）："]
        lines += [f"- {r['d']}｜{r['title']}" for r in earlier]
    data = None
    for _attempt in range(2):       # 格式坏了（常见：最后少一个括号）先补一下，补不好再问一次；两次都不行就报错、什么都不动
        reply = await llm.complete("memory_portrait", system, "\n".join(lines), max_tokens=4096, temperature=0.3)
        data = _parse(reply.text)
        if data is not None:
            break
    if data is None:
        raise ValueError("认知更新：模型两次都没给出能读的 JSON")
    changed = {}
    items = {s: data[s] for s in SCOPES if isinstance(data.get(s), dict)}
    stables = {s: current[s]["stable"] for s in SCOPES}
    taken, refused_all = {s: [] for s in SCOPES}, []
    for s, item in items.items():       # 先把三份要删的都删了，再加：一件事从这份挪到那份才不会被当成重复
        stables[s], missed = _remove(stables[s], item.get("remove"), taken[s])
        if missed:
            log.warning("认知 %s：%d 句要删的在原文里找不到，没删", s, missed)
    stables, dropped = _drop_repeats(stables)
    if dropped:
        log.info("认知：%d 句在两份里几乎一字不差，只留了一处", dropped)
    for s, item in items.items():
        elsewhere = [x for other in SCOPES if other != s for x in _sentences(stables[other])]
        stables[s], refused = _add(stables[s], item.get("add"), elsewhere, refused_all)
        if refused:
            log.warning("认知 %s：%d 句没加（别处已有同一件事、太长或太多）", s, refused)
    restored = _put_back(stables, taken)
    if restored:
        log.warning("认知：%d 句删掉后别处找不到同一件事，放回去了", restored)
    with store.transaction(path) as conn:
        for s, item in items.items():
            stable = stables[s]
            # 近期可以被清空（没有还在持续的状态）；模型没给这一项才沿用旧的
            recent = str(item["recent"] or "") if "recent" in item else current[s]["recent"]
            recent = _cut_at_sentence(recent, RECENT_MAX)
            if current[s]["stable"] and len(stable) < len(current[s]["stable"]) * 0.5:
                stable = current[s]["stable"]       # 长期那段一下子删掉一大半：不信，保留原来的
            if put(conn, s, stable, recent, reason=str(item.get("why") or "每日更新")[:300], actor="daily"):
                changed[s] = str(item.get("why") or "")[:80]
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('portrait_updated_through', ?)", (now.isoformat(timespec="seconds"),))
    return {"status": "ok", "memories": len(fresh), "changed": changed}
