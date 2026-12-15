"""记忆页「召回」：每轮自动带了哪些记忆（deliveries 表）、为什么没带；以及召回模拟（拿一句话走一遍真实流程，不记录）。

11-12 她要的：他有时候没想起来，要能看出是没召回、没过门槛、还是被冷却挡了。
"""
from __future__ import annotations

import json

from .. import store
from ..recall import Outcome
from .pages import Ctx, mid, more
from .render import empty, esc, head, page, url, when
from .views import session_name

PAGE = 30
GONE = ("（这条已经不在了）", "", "")
WHY = {"vector_top": "最像的前几名", "vector_floor": "够像", "cue": "说法对上了", "keyword": "关键词对上了",
        "related": "关联带出来的"}
SKIP = {"too_long": "这句太长了，不查", "skip_route": "像闲聊或眼前的事，判断不用查"}


def summary(status: str, detail: dict, selected: list, threshold: float) -> str:
    """一句大白话：这轮带了什么 / 为什么没带。"""
    pool = detail.get("pool") or []
    best = max((p.get("rerank", 0.0) for p in pool), default=None)
    if status == "matched":
        held = len(detail.get("cooldown") or [])
        return f"带了 {len(selected)} 条" + (f"，另有 {held} 条前几轮刚带过没再带" if held else "")
    if status == "skipped":
        reason = (detail.get("route") or dict()).get("reason", "")
        return "没查：" + SKIP.get(reason, "判断这句不用查")
    if status == "error":
        return "出错了，这轮没带：" + str(detail.get("error") or "原因没记下")
    if status == "off":
        return "召回没开（向量或重排模型没配）"
    if status == "empty":
        return "这轮她没有新的话（只发了图或工具续轮），没查"
    if detail.get("cooldown"):
        return "找到了，但前几轮刚带过，这轮不重复带"
    if not pool:
        return "查了，库里没有够像的记忆"
    if best is None:
        return "查了，没有过门槛的"
    return f"查了，最像的一条 {best:.2f} 分，没到门槛 {threshold:.2f}，没带"


def bare(ref: str) -> str:
    return ref.split(":", 1)[1] if ":" in ref else ref


def verdict(memory_id: str, score, picked: set, cool: set, threshold: float) -> str:
    if memory_id in picked:
        return "带了"
    if memory_id in cool:
        return "刚带过"
    if score is not None and score >= threshold:
        return "过了门槛但只带前两条"
    return "没过门槛"


def entry(conn, *, at, session, query, status, selected, detail, threshold: float) -> dict:
    pool = detail.get("pool") or []
    image_pool = (detail.get("image") or dict()).get("pool") or []
    picked = {bare(s) for s in selected}
    cool = {bare(s) for s in detail.get("cooldown") or []}
    ids = {p["id"] for p in pool} | {p["id"] for p in image_pool} | picked
    titles = dict()
    if ids:
        marks = ",".join("?" * len(ids))
        titles = {r["id"]: (r["title"], r["kind"], r["status"]) for r in conn.execute(
            f"SELECT id, title, kind, status FROM memories WHERE id IN ({marks})", list(ids))}
    rows = []
    for p in sorted(pool, key=lambda p: -p.get("rerank", p.get("vector", 0.0))):
        title, kind, state = titles.get(p["id"], GONE)
        rows.append({"id": p["id"], "title": title, "kind": kind, "state": state, "rerank": p.get("rerank"),
            "vector": p.get("vector"), "why": WHY.get(p.get("why", ""), ""),
            "result": verdict(p["id"], p.get("rerank"), picked, cool, threshold)})
    for p in image_pool:
        title, kind, state = titles.get(p["id"], GONE)
        rows.append({"id": p["id"], "title": title, "kind": kind, "state": state, "rerank": p.get("rerank"),
            "vector": p.get("vector"), "why": "图片像", "result": "带了" if p["id"] in picked else "没带"})
    cards = [{"id": bare(s), "title": titles.get(bare(s), GONE)[0]} for s in selected]
    return {"at": at, "session": session, "session_name": session_name(session) if session else "", "query": query,
        "status": status, "summary": summary(status, detail, selected, threshold), "cards": cards,
        "candidates": rows, "ms": detail.get("ms")}


def log(path, *, threshold: float, session: str = "", only: str = "", before: int | None = None) -> dict:
    """最近的召回记录，新的在前。only=missed 只看没带上的。"""
    where, params = ["1=1"], []
    if session:
        where.append("session=?")
        params.append(session)
    if only == "missed":
        where.append("selected='[]'")
    if before:
        where.append("id < ?")
        params.append(before)
    with store.reading(path) as conn:
        rows = conn.execute(f"SELECT * FROM deliveries WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
            (*params, PAGE + 1)).fetchall()
        items = []
        for r in rows[:PAGE]:
            detail = json.loads(r["detail"])
            one = entry(conn, at=r["at"], session=r["session"], query=r["query"], status=detail.get("status", ""),
                selected=json.loads(r["selected"]), detail=detail, threshold=threshold)
            one["id"] = r["id"]
            items.append(one)
        sessions = [{"session": s, "name": session_name(s), "count": n} for s, n in conn.execute(
            "SELECT session, count(*) FROM deliveries GROUP BY session ORDER BY max(id) DESC LIMIT 8")]
        total = conn.execute("SELECT count(*) FROM deliveries").fetchone()[0]
    return {"items": items, "sessions": sessions, "session": session, "only": only, "total": total,
        "next_before": rows[PAGE - 1]["id"] if len(rows) > PAGE else None, "threshold": threshold}


def simulated(path, query: str, outcome: Outcome, threshold: float, cooldown_from: str) -> dict:
    """模拟结果：和记录同一个样子，多一份「模型会看到的内容」。"""
    with store.reading(path) as conn:
        one = entry(conn, at="", session="", query=query, status=outcome.status, selected=outcome.selected,
            detail=outcome.detail, threshold=threshold)
    one["context"] = outcome.context
    one["cooldown_from"] = cooldown_from
    return one


# ---------- HTML ----------

def candidate_html(c: dict) -> str:
    score = f'{c["rerank"]:.2f}' if c["rerank"] is not None else "—"
    cls = {"带了": "rc-yes", "刚带过": "rc-cool"}.get(c["result"], "rc-no")
    gone = ' <span class="tag">已不是有效状态</span>' if c["state"] not in ("", "active") else ""
    why = " · " + esc(c["why"]) if c["why"] else ""
    return (f'<li class="{cls}"><b>{esc(score)}</b><a href="{mid(c["id"])}">{esc(c["title"])}</a>{gone}'
        f'<small>{esc(c["result"])}{why}</small></li>')


def entry_html(e: dict, *, open_all: bool = False) -> str:
    cards = "".join(f'<a class="rc-card" href="{mid(c["id"])}">{esc(c["title"])}</a>' for c in e["cards"])
    rows = "".join(candidate_html(c) for c in e["candidates"])
    cand = ""
    if rows:
        cand = (f'<details class="rc-more"{" open" if open_all else ""}><summary>看候选 · {len(e["candidates"])} 条'
            f'</summary><ol class="rc-list">{rows}</ol></details>')
    meta = " · ".join(x for x in (when(e["at"]) if e["at"] else "", esc(e["session_name"])) if x)
    said = esc(e["query"]) if e["query"] else '<span class="dim">（没有文字）</span>'
    top = f'<p class="rc-meta">{meta}</p>' if meta else ""
    box = f'<div class="rc-cards">{cards}</div>' if cards else ""
    return (f'<article class="rc {"rc-hit" if cards else "rc-miss"}">{top}<p class="rc-q">{said}</p>'
        f'<p class="rc-sum">{esc(e["summary"])}</p>{box}{cand}</article>')


def simulated_html(e: dict) -> str:
    seen = ""
    if e.get("context"):
        seen = (f'<details class="rc-more"><summary>他会看到的内容</summary>'
            f'<pre class="rc-pre">{esc(e["context"])}</pre></details>')
    note = (f'<p class="dim">按{esc(e["cooldown_from"])}现在的情况算（前几轮刚带过的不重复带）。'
        f'只是试一下，不记录，也不算「被想起」。</p>')
    return entry_html(e, open_all=True) + seen + note


def page_html(ctx: Ctx, d: dict, *, ready: bool) -> str:
    n = ctx.names
    note = (f"{n.ai}每轮回你之前，系统会按你那句话找旧记忆带给他（最多两条）。这里能看每一轮带了什么、没带是为什么；"
        f"也能拿一句话试一下，看现在会不会想起来。分数满分 1，过 {d['threshold']:.2f} 才带。")
    if ready:
        sim = (f'<form class="edit rc-sim" data-recall-form data-api="{esc(url("api/recall/simulate"))}">'
            f'<label>试一句 <small>写成你平时会说的话，比如「我大几了」</small>'
            f'<textarea name="query" rows="2" maxlength="2000" required placeholder="输入一句话，看会带出哪些记忆"></textarea></label>'
            f'<div class="dlg-btns"><button type="submit" class="btn btn-main">试一下</button></div>'
            f'<div data-recall-result></div></form>')
    else:
        sim = empty("召回没开", "向量或重排模型没配好，试不了")
    tabs = "".join(
        f'<a class="seg{" is-on" if d["only"] == k else ""}" href="{url("recall", only=k, session=d["session"])}">{esc(label)}</a>'
        for k, label in (("", "全部"), ("missed", "只看没带上的")))
    wins = ""
    if len(d["sessions"]) > 1:
        everything = [{"session": "", "name": "所有窗口", "count": d["total"]}, *d["sessions"]]
        wins = '<div class="segs rc-wins">' + "".join(
            f'<a class="seg{" is-on" if d["session"] == s["session"] else ""}" '
            f'href="{url("recall", session=s["session"], only=d["only"])}">{esc(s["name"])}<small>{s["count"]}</small></a>'
            for s in everything) + "</div>"
    items = "".join(entry_html(e) for e in d["items"])
    nxt = url("recall", session=d["session"], only=d["only"], before=d["next_before"]) if d["next_before"] else None
    listing = f'<div class="rcs" id="list">{items}</div>' if items else empty("还没有记录")
    body = (head("召回", note) + '<h2 class="sub">召回模拟</h2>' + sim + '<h2 class="sub">每轮带了什么</h2>'
        + f'<div class="segs">{tabs}</div>' + wins + listing + more(nxt, f"再看 {PAGE} 轮"))
    return page("召回", "recall", body, badges=ctx.badges)
