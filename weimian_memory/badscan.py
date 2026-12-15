"""不调模型地扫出有问题的 Event / Scene（只读）。

判断依据（每条都写明对应哪段聊天）：
- mixed      一条里混了好几件事：绑定的原话中间有 ≥30 分钟的停顿（整理按停顿切段，跨段 = 至少两段聊天拼成一条）
- split      一件事被拆成多条：两条有效的同类记忆共用同一条原话，或同一段聊天里标题高度相似
- thread     线索归错：挂在线索上，但正文几乎不提这条线 / 线索备注里的数字正文和原话都没有
- quote      「」/“”里的话在原话里找不到
- number     正文里两位以上的数字在原话（含时间）里找不到
- source     和来源聊天对不上：原话已被重 roll 替换、原话缺失、日期不在原话时间内、Scene 和来源 Event 原话对不上
- stale      会变的事实（现在大几）和她最新的自述对不上
没有绑定原话的旧 Scene，只做 quote（对全库原话）和 stale 检查。
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))
GAP = 30 * 60
MIXED_GAP = 3 * 3600      # 原话中间停顿超过 3 小时才算"混了几段"（30 分钟~3 小时多是同一件事接着聊，误报太多）
QUOTE = re.compile(r"「([^「」]{2,200})」|“([^“”]{2,200})”")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
LOOSE = re.compile(r"[\s\W_]+")
HAN = re.compile(r"[㐀-鿿]{2,}")
GRADE = re.compile(r"大([一二三四五])")
# 她自己说现在大几：「我已经大三了」「大三了」「大三」
GRADE_SELF = re.compile(r"^(?:我)?(?:已经|现在|都)?(?:是)?大([一二三四五])(?:了|啊|呀|学生)?(?:老弟|宝|哥)?[。！!～~]*$|我(?:已经|现在)(?:是)?大([一二三四五])")
# 正文里不算"断言现在大几"的写法：未来/过去/别人说的/答错
GRADE_SKIP = re.compile(r"(下学期|明年|以后|才会|大[一二三四五](?:寒假|暑假|那年|时|的时候|开学|入学|上学期|下学期)|记成|答|错|旧|以为)")
TITLE_SIMILAR = 0.5


@dataclass
class Finding:
    id: str
    kind: str
    title: str
    problems: list[str] = field(default_factory=list)
    codes: set[str] = field(default_factory=set)
    chats: list[dict] = field(default_factory=list)      # {session, start, end, first_raw, last_raw}

    def add(self, code: str, text: str) -> None:
        self.codes.add(code)
        if text not in self.problems:
            self.problems.append(text)


def loose(text: str) -> str:
    return LOOSE.sub("", text or "").casefold()


def bj(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, BEIJING)


def groups(rows: list[sqlite3.Row], gap: float = GAP) -> list[list[sqlite3.Row]]:
    """按 ≥gap 的停顿把原话分组（同一会话里）。"""
    out: list[list] = []
    for r in sorted(rows, key=lambda r: (r["session"], r["ts"] or 0, r["raw_id"] or 0)):
        if out and out[-1][-1]["session"] == r["session"] and (r["ts"] or 0) - (out[-1][-1]["ts"] or 0) < gap:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def chat_ref(group: list) -> dict:
    return {"session": group[0]["session"], "start": f"{bj(group[0]['ts']):%Y-%m-%d %H:%M}",
            "end": f"{bj(group[-1]['ts']):%Y-%m-%d %H:%M}", "first_raw": group[0]["raw_id"],
            "last_raw": group[-1]["raw_id"], "messages": len(group)}


def bigrams(text: str) -> set[str]:
    return {w[i:i + 2] for w in HAN.findall(text) for i in range(len(w) - 1)}


def jaccard(a: str, b: str) -> float:
    x, y = bigrams(a), bigrams(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def latest_grade(conn) -> tuple[str, float, int] | None:
    """她最近一次明确自述的年级：(大X, ts, raw_id)。"""
    best = None
    for r in conn.execute("SELECT id, text, ts FROM raw_messages WHERE role='user' AND text LIKE '%大%' AND length(text) <= 30 "
                          "AND coalesce(json_extract(extra, '$.superseded'), 0) != 1"):
        m = GRADE_SELF.search(r["text"].strip())
        if m and (best is None or r["ts"] > best[1]):
            best = ("大" + (m[1] or m[2]), r["ts"], r["id"])
    return best


CLAIM = re.compile(r"(?:^|[\s，。；、:：]|她|小满|是|在读)大([一二三四五])(?=[，。；、\s]|学生|了|在读|$)", re.M)
ORDER = "一二三四五"


def grade_claims(body: str) -> list[str]:
    """正文里断言"她现在大几"的地方（去掉引号里的、未来/过去/答错的）。"""
    text = QUOTE.sub("", body)
    out = []
    for m in CLAIM.finditer(text):
        around = text[max(0, m.start() - 8): m.end() + 6]
        if not GRADE_SKIP.search(around):
            out.append("大" + m[1])
    return out


class Raw:
    """全库原话（松散写法拼一起），给没绑原话的旧 Scene 核对引号。"""

    def __init__(self, conn):
        self.all = "\n".join(loose(r[0]) for r in conn.execute(
            "SELECT text FROM raw_messages WHERE role IN ('user','assistant')"))

    def has(self, text: str) -> bool:
        return loose(text) in self.all


def unverified_quotes(body: str, said: str) -> list[str]:
    out = []
    for m in QUOTE.finditer(body):
        q = m[1] or m[2]
        if loose(q) and loose(q) not in said:
            out.append(q)
    return out


def unknown_numbers(body: str, evidence: list) -> list[str]:
    source = "\n".join(f"{bj(r['ts']):%Y-%m-%d %H:%M} {r['text']}" for r in evidence if r["ts"])
    have = set(NUMBER.findall(source))
    return [x for x in dict.fromkeys(NUMBER.findall(body)) if len(x) >= 2 and x not in have and x not in source]


def scan(conn: sqlite3.Connection, *, kinds=("event", "scene")) -> list[Finding]:
    conn.row_factory = sqlite3.Row
    memories = {r["id"]: r for r in conn.execute(
        f"SELECT * FROM memories WHERE status='active' AND kind IN ({','.join('?' * len(kinds))})", kinds)}
    ev: dict[str, list] = {}
    for r in conn.execute("SELECT e.memory_id, e.role, e.text, e.ts, e.session, e.raw_id, r.text AS raw_text, "
                          "coalesce(json_extract(r.extra, '$.superseded'), 0) AS superseded, r.id AS found "
                          "FROM evidence e LEFT JOIN raw_messages r ON r.id = e.raw_id WHERE e.active=1"):
        if r["memory_id"] in memories:
            ev.setdefault(r["memory_id"], []).append(r)
    raw = Raw(conn)
    grade = latest_grade(conn)
    out: dict[str, Finding] = {}

    def f(mid: str) -> Finding:
        if mid not in out:
            row = memories[mid]
            out[mid] = Finding(mid, row["kind"], row["title"])
            rows = ev.get(mid) or ev.get(row["source_event_id"] or "", [])
            out[mid].chats = [chat_ref(g) for g in groups([r for r in rows if r["ts"]])]
        return out[mid]

    for mid, row in memories.items():
        own = ev.get(mid, [])
        rows = own or ev.get(row["source_event_id"] or "", [])
        body = row["body"]
        timed = [r for r in rows if r["ts"]]
        if timed:
            gs = groups(timed, MIXED_GAP)
            if len(gs) >= 2:
                spans = "；".join(f"{c['start']}~{c['end'][-5:]}" for c in map(chat_ref, gs))
                f(mid).add("mixed", f"混了几段聊天：原话分成 {len(gs)} 段（中间停顿超过 3 小时）：{spans}")
            said = loose("\n".join(r["text"] for r in rows))
            if q := unverified_quotes(body, said):
                f(mid).add("quote", "引号里的话原话里找不到：" + "、".join(f"「{x[:20]}」" for x in q[:4]))
            if n := unknown_numbers(body, timed):
                f(mid).add("number", "数字原话里找不到：" + "、".join(n[:6]))
            dates = {f"{bj(r['ts']):%Y-%m-%d}" for r in timed}
            if row["date"] and row["date"] not in dates and row["kind"] == "event":
                f(mid).add("source", f"日期 {row['date']} 不在原话的日期（{'、'.join(sorted(dates))}）里")
        else:
            if q := [x for x in unverified_quotes(body, "") if not raw.has(x)]:
                f(mid).add("quote", "引号里的话全库原话里都找不到：" + "、".join(f"「{x[:20]}」" for x in q[:4]))
        for r in own:
            if r["raw_id"] is not None and r["found"] is None:
                f(mid).add("source", f"绑定的原话 {r['raw_id']} 在原话库里没有")
            elif r["raw_text"] is not None and r["raw_text"] != r["text"]:
                f(mid).add("source", f"绑定的原话 {r['raw_id']} 和原话库里的不一样")
            elif r["superseded"] == 1:
                f(mid).add("source", f"绑定的原话 {r['raw_id']} 是被重 roll 替换掉的回复")
        if grade:
            date_ts = None
            try:
                date_ts = datetime.fromisoformat(row["date"]).replace(tzinfo=BEIJING).timestamp() if row["date"] else None
            except ValueError:
                pass
            wrong = [c for c in grade_claims(body) if ORDER.index(c[1]) < ORDER.index(grade[0][1])]   # 只管比最新自述低的（旧年级）
            # 只管她说新年级之后还在用、或本身没日期/日期早于自述的"现状"类记忆（会被当成现在的事实）
            if wrong:
                f(mid).add("stale", f"写着她{wrong[0]}，她 {bj(grade[1]):%Y-%m-%d} 自述是{grade[0]}（原话 {grade[2]}）；"
                                    + ("没标「当时」" if date_ts is None or date_ts < grade[1] else "和当时原话不符"))

    # 一件事被拆成多条：同类记忆共用原话 / 同段相似标题（Scene 和它来源 Event 不算）
    by_raw: dict[int, set[str]] = {}
    for mid, rows in ev.items():
        for r in rows:
            if r["raw_id"] is not None:
                by_raw.setdefault(r["raw_id"], set()).add(mid)
    pairs: dict[tuple[str, str], int] = {}
    for mids in by_raw.values():
        ms = sorted(mids)
        for i, a in enumerate(ms):
            for b in ms[i + 1:]:
                ra, rb = memories[a], memories[b]
                if ra["kind"] != rb["kind"] or ra["source_event_id"] == b or rb["source_event_id"] == a:
                    continue
                pairs[(a, b)] = pairs.get((a, b), 0) + 1
    seg_of: dict[str, set] = {}
    for mid, rows in ev.items():
        for g in groups([r for r in rows if r["ts"]]):
            seg_of.setdefault(mid, set()).add((g[0]["session"], round(g[0]["ts"] // GAP)))
    ids = sorted(seg_of)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if memories[a]["kind"] == memories[b]["kind"] and (a, b) not in pairs and \
                    memories[a]["source_event_id"] != b and memories[b]["source_event_id"] != a and \
                    memories[a]["date"] == memories[b]["date"] and \
                    jaccard(memories[a]["title"], memories[b]["title"]) >= TITLE_SIMILAR:
                pairs[(a, b)] = 0
    for (a, b), n in pairs.items():
        why = f"共用 {n} 条原话" if n else "同一天标题高度相似"
        f(a).add("split", f"和 {b}（{memories[b]['title']}）像是同一件事被拆开：{why}")
        f(b).add("split", f"和 {a}（{memories[a]['title']}）像是同一件事被拆开：{why}")

    # 线索归错
    for r in conn.execute("SELECT t.name, e.memory_id, e.note FROM thread_entries e JOIN threads t ON t.id=e.thread_id"):
        mid = r["memory_id"]
        if mid not in memories:
            continue
        body = memories[mid]["title"] + "\n" + memories[mid]["body"]
        sentences = [s for s in re.split(r"[。！？!?\n]", body) if s.strip()]
        keys = bigrams(r["name"])
        hit = sum(1 for s in sentences if bigrams(s) & keys)
        if sentences and hit / len(sentences) < 0.15:
            f(mid).add("thread", f"挂在线索「{r['name']}」上，但正文 {len(sentences)} 句里只有 {hit} 句提到，多半是顺带提到")
        source = body + "\n" + "\n".join(x["text"] for x in ev.get(mid, []))
        odd = [x for x in NUMBER.findall(r["note"] or "") if x not in source]
        if odd:
            f(mid).add("thread", f"线索「{r['name']}」备注里的数字 {'、'.join(odd[:4])} 正文和原话里都没有")
    order = {"mixed": 0, "stale": 1, "split": 2, "source": 3, "thread": 4, "quote": 5, "number": 6}
    return sorted(out.values(), key=lambda x: (min(order[c] for c in x.codes), x.kind, x.id))


def segments_for(conn, findings: list[Finding]) -> set[tuple[str, int]]:
    """要重新整理的段（会话, 段里第一条原话 id 的近似）：用每段原话组代表。"""
    return {(c["session"], c["first_raw"]) for x in findings for c in x.chats}


def estimate(conn, findings: list[Finding], rules_chars: int) -> dict:
    """估算重新整理的模型调用次数和 token：每段一次（约 20% 要重试一次），1 个汉字按 1 token 估（偏保守），
    输出每段约 1500 token。只算有原话的 Event；Scene 不在整理里重写。"""
    groups_chars, calls = 0, 0
    seen = set()
    for x in findings:
        if x.kind != "event":
            continue
        for c in x.chats:
            key = (c["session"], c["first_raw"], c["last_raw"])
            if key in seen:
                continue
            seen.add(key)
            row = conn.execute("SELECT coalesce(sum(length(text)), 0) FROM raw_messages WHERE session=? AND id BETWEEN ? AND ?",
                               (c["session"], min(c["first_raw"], c["last_raw"]), max(c["first_raw"], c["last_raw"]))).fetchone()
            groups_chars += min(row[0], 8000 * 2)
            calls += 1
    retry = round(calls * 0.2)
    per_in = rules_chars + 1500                   # 规则 + 候选旧 Event 与格式说明
    tokens_in = (calls + retry) * per_in + groups_chars * 1.2   # 聊天行带时间和说话人
    tokens_out = (calls + retry) * 1500
    return {"segments": calls, "calls": calls + retry, "input_tokens": int(tokens_in), "output_tokens": int(tokens_out)}


def report(findings: list[Finding], est: dict, *, db_label: str, total: dict) -> str:
    lines = ["# 有问题的 Event / Scene 清单（2026-11-22，不调模型扫描）", "",
             f"- 扫描的库：{db_label}（线上库只读副本）",
             f"- 扫描范围：有效（active）的 Event {total.get('event', 0)} 条、Scene {total.get('scene', 0)} 条",
             "- 判断依据：混了几段聊天(mixed) / 会变的事实过期(stale) / 一件事拆成多条(split) / 和来源聊天对不上(source) / "
             "线索归错(thread) / 引号原话找不到(quote) / 数字原话找不到(number)。都是规则判断，会有误报，重新整理前请人工看一眼。",
             "- 「主题」：库里没有单独的主题字段（只有导入时的 domain 元数据），主题归错用线索检查代替。", ""]
    for kind, label in (("event", "Event"), ("scene", "Scene")):
        items = [x for x in findings if x.kind == kind]
        lines += [f"## {label}（{len(items)} 条）", ""]
        for x in items:
            lines.append(f"### {x.id}")
            lines.append(f"- 标题：{x.title}")
            lines.append(f"- 问题：[{'/'.join(sorted(x.codes))}] " + "；".join(x.problems))
            if x.chats:
                lines.append("- 对应聊天：" + "；".join(
                    f"{c['session'][:40]} {c['start']}~{c['end'][-5:]}（原话 {c['first_raw']}~{c['last_raw']}，{c['messages']} 条）"
                    for c in x.chats[:6]) + ("……" if len(x.chats) > 6 else ""))
            else:
                lines.append("- 对应聊天：没有绑定原话（旧导入），只能按引号/年级对全库原话核对")
            lines.append("")
    counts: dict[str, int] = {}
    for x in findings:
        for c in x.codes:
            counts[c] = counts.get(c, 0) + 1
    ev = sum(x.kind == "event" for x in findings)
    lines += ["## 统计", "",
              f"- 有问题的共 {len(findings)} 条：Event {ev} 条，Scene {len(findings) - ev} 条",
              "- 按问题（一条可能有几种）：" + "，".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])),
              f"- 重新整理估算（只算有原话的 Event）：约 {est['segments']} 段聊天，调模型约 {est['calls']} 次（含约 20% 重试），"
              f"输入约 {est['input_tokens'] / 10000:.1f} 万 token、输出约 {est['output_tokens'] / 10000:.1f} 万 token"
              f"（1 汉字按 1 token 偏保守估）",
              "- Scene 不走整理：有问题的 Scene 要在新 Event 选入后重新写成 Scene（每条 1 次模型调用），没绑原话的旧 Scene 只能人工改。",
              ""]
    return "\n".join(lines)
