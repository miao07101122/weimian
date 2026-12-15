"""记忆页 HTML：记忆列表/搜索、一条的详情、改、修改历史。其他几页在 pages_more.py。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from urllib.parse import quote

from .render import (STATUS, Names, chips, day_label, empty, esc, head, markdown, page, url, when)


@dataclass
class Ctx:
    names: Names
    badges: dict = field(default_factory=dict)


def mid(memory_id: str) -> str:
    return url("m/" + quote(memory_id, safe=""))


def attr(value) -> str:
    return esc(json.dumps(value, ensure_ascii=False))


def tags(c: dict) -> str:
    out = []
    if c["status"] != "active":
        out.append(f'<span class="tag tag-{esc(c["status"])}">{esc(STATUS[c["status"]])}</span>')
    if c.get("pinned"):
        out.append('<span class="tag tag-pin">身份入口</span>')
    if c.get("favorite"):
        out.append('<span class="tag tag-fav">收藏</span>')
    return "".join(out)


def recalled(c: dict) -> str:
    n = c["recalled"]["count"]
    text = f"被想起 {n} 次" if n else "还没被想起"
    if c.get("scene_id"):
        text += " · 已写成 Scene"
    return text


def card(c: dict, *, extra: str = "", link: bool = True) -> str:
    """link=False：整张卡不是链接（卡里还有按钮），只有标题能点。"""
    title = esc(c["title"]) if link else f'<a href="{mid(c["id"])}">{esc(c["title"])}</a>'
    inner = (f'<div class="card-top"><span class="date">{esc(day_label(c["date"]))}</span>{tags(c)}</div>'
             f'<h3>{title}</h3>'
             + (f'<p class="pv">{esc(c["preview"])}</p>' if c.get("preview") else "")
             + f'<div class="card-foot">{chips(c["moods"][:4], "mood")}<span class="rec">{esc(recalled(c))}</span></div>')
    if link:
        return f'<a class="card" href="{mid(c["id"])}">{inner}</a>'
    return f'<div class="card">{inner}{extra}</div>'


def more(href: str | None, label: str = "再往前翻") -> str:
    return f'<a class="more" data-more href="{esc(href)}">{esc(label)}</a>' if href else ""


def option(value: str, label: str, current: str) -> str:
    return f'<option value="{esc(value)}"{" selected" if value == current else ""}>{esc(label)}</option>'


def index(ctx: Ctx, ov: dict, result: dict, *, q: str, kind: str, status: str, mood: str, cursor: str | None,
          fav: bool = False) -> str:
    c, ai = ov["counts"], ctx.names.ai
    scenes = c.get("scene_active", 0)
    stale = c.get("scene_outdated", 0)
    archived = c.get("scene_archived", 0)
    todo = [("drafts", ov["drafts"], f"份记忆稿等{ctx.names.ai}检查"), ("organize", ov["organize"], "段整理失败"),
            ("duplicates", ov["duplicate_pairs_open"], "对可能重复"), ("unused", ov["never_used"], "条从没被想起")]
    todo_html = "".join(f'<a href="{url(k)}"><b>{n}</b>{esc(t)}</a>' for k, n, t in todo if n)
    shelf = (f'<section class="shelf"><div class="shelf-nums"><div><b>{scenes}</b><span>长期记忆</span></div>'
             f'<div><b>{stale}</b><span>已过时</span></div>'
             f'<div><b>{archived}</b><span>归档</span></div></div>'
             + (f'<div class="todo">{todo_html}</div>' if todo_html else "") + "</section>")
    form = (f'<form class="search" method="get" action="/memory/" role="search">'
            f'<input type="search" name="q" value="{esc(q)}" placeholder="找标题、正文、原话、情绪…" aria-label="搜索">'
            f'<div class="filters"><select name="status" aria-label="状态">{option("active", "有效的", status)}{option("outdated", "已过时", status)}'
            f'{option("archived", "已归档", status)}{option("all", "全部状态", status)}</select>'
            f'<select name="fav" aria-label="收藏">{option("", "全部", "1" if fav else "")}'
            f'{option("1", "只看收藏", "1" if fav else "")}</select>'
            + (f'<input type="hidden" name="mood" value="{esc(mood)}">' if mood else "")
            + '<button type="submit">找</button></div></form>')
    mood_html = ""
    if ov["moods"]:
        def mood_link(m):
            on = m["mood"] == mood
            href = url("", q=q, kind=kind, status=None if status == "active" else status, mood=None if on else m["mood"],
                       fav="1" if fav else None)
            return f'<a class="mood{" is-on" if on else ""}" href="{esc(href)}">{esc(m["mood"])}<small>{m["count"]}</small></a>'
        mood_html = '<div class="mood-row" aria-label="按情绪看">' + "".join(mood_link(m) for m in ov["moods"]) + "</div>"
    filtered = q or mood or fav or status != "active"
    label = f"找到 {result['total']} 条" if filtered else f"最近的记忆 · 共 {result['total']} 条"
    reset = f'<a href="{url("")}">清空</a>' if filtered else ""
    items = "".join(card(i) for i in result["items"])
    nxt = url("", q=q, kind=kind, status=None if status == "active" else status, mood=mood,
              fav="1" if fav else None, cursor=result["next_cursor"]) if result["next_cursor"] else None
    body = ((shelf if not filtered else "") + form + mood_html + f'<div class="list-head"><span>{esc(label)}</span>{reset}</div>'
            + (f'<div class="cards" id="list">{items}</div>' if items else
               empty("这里还是空的", "换个词、换个状态，或者清空搜索。" if filtered else f"{ai}还没有写下记忆。"))
            + more(nxt))
    return page("记忆", "", body, badges=ctx.badges)


def detail(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    meta = f'{esc(day_label(d["shown_date"]))} · 第 {d["revision"]} 版'
    if not d["date"]:
        meta += ' · <span title="没写日期，这是存进来的日子">没写日期</span>'
    notices = []
    if d["status"] == "outdated":
        rb = d.get("replaced_by")
        new = (f'新版是<a href="{mid(rb["id"])}">「{esc(rb["title"] or rb["id"])}」</a>' if rb else "没有指定新版")
        notices.append(f'<p class="notice">已过时：自动召回不再带它，搜索还能搜到。{new}</p>')
    elif d["status"] == "archived":
        notices.append('<p class="notice">已归档：自动召回和搜索都不再给它，原文留着，能恢复。</p>')
    elif d["status"] == "superseded":
        rb = d.get("replaced_by")
        notices.append('<p class="notice">这是旧版 Event，已经被整理出的新版替代'
                       + (f'：<a href="{mid(rb["id"])}">看新版</a>' if rb else "") + "。</p>")
    if d["pinned"]:
        notices.append(f'<p class="notice notice-soft">这条是{esc(n.ai)}的自我身份入口，{esc(n.ai)}自己的工具改不了它。</p>')
    mood = chips(d["moods"], "mood")
    sheet = (f'<article class="sheet"><p class="meta">{meta}</p><h1 class="title">{esc(d["title"])}</h1>'
             f'<div class="tag-row">{tags(d)}{mood}</div>{"".join(notices)}'
             f'<div class="prose">{markdown(d["body"])}</div>{images_html(d)}</article>')
    return page(d["title"], "", back() + sheet + facts(ctx, d) + actions(ctx, d) + dialogs(ctx, d), badges=ctx.badges)


def back(href: str = "/memory/", label: str = "返回") -> str:
    return f'<a class="back" data-back href="{esc(href)}">‹ {esc(label)}</a>'



def images_html(d: dict) -> str:
    """图片记忆（另一分支）合并后 full() 会带 images；这里先认上，没有就不显示。"""
    pics = d.get("images")
    if not isinstance(pics, list) or not pics:
        return ""
    items = "".join(f'<figure><img loading="lazy" src="{url("api/images/" + quote(d["id"], safe="") + "/" + str(p.get("n")))}"'
                    f' alt="{esc(p.get("description", ""))}"><figcaption>{esc(p.get("note") or p.get("description", ""))}'
                    f'</figcaption></figure>' for p in pics if isinstance(p, dict))
    return f'<section class="pics"><h2>图片</h2><div class="pic-row">{items}</div></section>'


def span_text(start: str, end: str) -> str:
    """10月24日 12:20 — 12:22（同一天只写结束的时刻）"""
    a, b = when(start), when(end) if end and end != start else ""
    if b and a.split(" ")[0] == b.split(" ")[0]:
        b = b.split(" ")[-1]
    return a + (" — " + b if b else "")


def row(label: str, value: str) -> str:
    return f'<div class="fact"><dt>{esc(label)}</dt><dd>{value}</dd></div>' if value else ""


def link_to(item: dict, note: str = "") -> str:
    return (f'<a href="{mid(item["id"])}">{esc(item.get("title") or item["id"])}</a>'
            + (f' <small>{esc(note)}</small>' if note else ""))


def facts(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    hits = d.get("hits", {})
    rec = d["recalled"]
    if rec["count"]:
        parts = "、".join(f"{label} {hits[k]}" for k, label in (("recall", "自动想起"), ("search", "搜到"), ("read", "翻开"))
                         if hits.get(k))
        recalled_text = f'{rec["count"]} 次（{parts}）· 最近 {when(rec["last"])}'
    else:
        recalled_text = "还没有（只算自动想起、搜到、翻开；记忆页里看不算）"
    related = "".join(f'<li>{link_to({"id": r["bare"], "title": r["title"]})} <small>{esc(r["label"])}'
                      f'{" · " + esc(STATUS.get(r.get("status") or "active")) if r.get("status") else ""}</small>'
                      + (f'<br><small class="dim">{esc(r["note"])}</small>' if r.get("note") and r["relation"] != "updates" else "")
                      + "</li>"
                      for r in d.get("related", []))
    replaces = "、".join(link_to(r) for r in d.get("replaces", []))
    origin = {"legacy-import": "从旧系统搬来", "write": f"{n.ai}自己写的", "promote": "沉淀时写成", "draft": "整理稿",
              "organize": "每天自动整理出来的"}.get(d["origin"], d["origin"])
    source = ""
    if d.get("draft"):
        source = {"accepted": f"{esc(n.ai)}检查整理稿后存的", "rewritten": f"{esc(n.ai)}看着原话重写后存的"}.get(d["draft"]["status"], "")
    span = ""
    if d["span"][0]:
        span = esc(span_text(*d["span"]))
    dl = (row("想起它的说法", chips(d.get("cues") or [], "cue")) + row("关联", f"<ul>{related}</ul>" if related else "")
          + row("替代了", replaces) + row("被想起", esc(recalled_text))
          + row("来源", esc(origin) + (" · " + source if source else "")) + row("原话时间", span)
          + row("他的感受", esc(d["draft"]["feeling"]) if d.get("draft") and d["draft"].get("feeling") else "")
          + row("写下", esc(when(d["created_at"]))) + row("最后改", esc(when(d["updated_at"]))))
    evidence = "<p>原话：暂未找到对应的聊天记录。</p>" if d["kind"] == "scene" else ""
    if d.get("evidence"):
        lines = "".join(f'<li class="say say-{esc(e["role"])}"><b>{esc(n.speaker(e["role"]))}</b>'
                        f'<time>{esc(when(e["at"]))}</time><p>{esc(e["text"])}</p></li>' for e in d["evidence"])
        evidence = (f'<details class="evidence"><summary>当时的原话 · {len(d["evidence"])} 句</summary>'
                    f'<ol>{lines}</ol></details>')
    return f'<section class="facts"><dl>{dl}</dl>{evidence}</section>'
def status_api(d: dict) -> str:
    return url("api/memories/" + quote(d["id"], safe="") + "/status")


def actions(ctx: Ctx, d: dict) -> str:
    hist = f'<a class="btn btn-ghost" href="{mid(d["id"])}/history">历史 · {d["revisions"]}</a>'
    if d["status"] == "superseded":
        return f'<div class="bar">{hist}</div>'
    btn = [f'<a class="btn" href="{mid(d["id"])}/edit">改</a>']
    if d["status"] in ("active", "archived"):
        btn.append('<button type="button" class="btn" data-open="outdate">标过时</button>')
    if d["status"] == "active":
        btn.append('<button type="button" class="btn" data-open="archive">归档</button>')
    if not d["pinned"]:
        flags = url("api/memories/" + quote(d["id"], safe="") + "/flags")

        def flag(key, on, label_on, label_off, done_on, done_off):
            return (f'<button type="button" class="btn btn-ghost" data-post="{flags}" data-body="{attr({key: not on})}" '
                    f'data-done="{done_off if on else done_on}">{label_off if on else label_on}</button>')
        btn.append(flag("favorite", d.get("favorite"), "收藏", "取消收藏", "收藏了", "取消收藏了"))
    if d["status"] != "active":
        btn.append(f'<button type="button" class="btn btn-main" data-post="{status_api(d)}" '
                   f'data-body="{attr({"status": "active"})}" data-done="已恢复成有效" data-after="reload">恢复</button>')
    return f'<div class="bar">{"".join(btn)}{hist}</div>'


def dialogs(ctx: Ctx, d: dict) -> str:
    if d["status"] == "superseded":
        return ""
    api = status_api(d)
    buttons = ('<div class="dlg-btns"><button value="cancel" class="btn btn-ghost" formnovalidate>算了</button>'
               '<button value="ok" class="btn btn-main">{}</button></div>')
    outdate = (f'<dialog id="outdate" class="dlg"><form method="dialog" data-status-form data-api="{api}" '
               f'data-status="outdated" data-done="已标成已过时"><h2>标成已过时</h2>'
               f'<p>自动召回不再带它，搜索还能搜到，会标"已过时"。正文都留着，随时能恢复。</p>'
               f'<label>新版是哪条 <small>可以不选</small><input type="search" data-pick placeholder="搜新版的标题或内容" '
               f'data-exclude="{esc(d["id"])}" autocomplete="off"></label><div class="pick-list" data-pick-list></div>'
               f'<input type="hidden" name="replaced_by"><label>原因 <small>可以不写</small><input name="reason" '
               f'maxlength="300" placeholder="比如：后来改主意了"></label>{buttons.format("标过时")}</form></dialog>')
    archive = (f'<dialog id="archive" class="dlg"><form method="dialog" data-status-form data-api="{api}" '
               f'data-status="archived" data-done="已归档"><h2>归档</h2>'
               f'<p>归档后自动召回和搜索都不再给它，原文留着，能恢复。只是说法过时了的话，用"标过时"更合适。</p>'
               f'<label>原因 <small>可以不写</small><input name="reason" maxlength="300"></label>'
               f'{buttons.format("归档")}</form></dialog>')
    return outdate + archive


def edit(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    api = url("api/memories/" + quote(d["id"], safe="") + "/edit")
    fields = [f'<label>标题<input name="title" required maxlength="200" value="{esc(d["title"])}"></label>',
              f'<label>日期<input type="date" name="date" value="{esc(d["date"])}"></label>']
    if d["kind"] == "scene":
        fields.append(f'<label>情绪 <small>用逗号分开，不限种类</small><input name="moods" '
                      f'value="{esc("，".join(d["moods"]))}" placeholder="比如：想念，安心"></label>')
        fields.append(f'<label>想起它的说法 <small>一行一个，最多 8 个</small><textarea name="cues" rows="3">'
                      f'{esc(chr(10).join(d.get("cues") or []))}</textarea></label>')
    fields.append(f'<label>正文<textarea name="body" rows="14" required>{esc(d["body"])}</textarea></label>')
    form = (f'<form class="edit" data-edit-form data-api="{api}" data-revision="{d["revision"]}" '
            f'data-back="{mid(d["id"])}" data-kind="{esc(d["kind"])}">{"".join(fields)}'
            f'<div class="edit-foot"><label>为什么改 <small>必填，会记进修改历史</small><input name="reason" required '
            f'maxlength="300" placeholder="比如：日期记错了"></label>'
            f'<p class="dim">保存后是第 {d["revision"] + 1} 版，这一版留在历史里。</p>'
            f'<div class="dlg-btns"><a class="btn btn-ghost" href="{mid(d["id"])}">不改了</a>'
            f'<button type="submit" class="btn btn-main">保存</button></div></div></form>')
    return page("改：" + d["title"], "", back(mid(d["id"]), "返回这条") + head("改这条记忆", "", d["title"]) + form,
                badges=ctx.badges)


def inline_diff(parts) -> str:
    tag = {"same": "span", "del": "del", "add": "ins"}
    return "".join(f"<{tag[k]}>{esc(t)}</{tag[k]}>" for k, t in parts)


def history(ctx: Ctx, h: dict) -> str:
    n = ctx.names
    items = []
    for it in h["items"]:
        top = (f'<div class="rev-top"><b>第 {it["number"]} 版</b><span>{esc(n.actor(it["actor"]))}</span>'
               f'<time>{esc(when(it["at"], year=True))}</time></div>')
        reason = it["reason"] or ("当时没有记原因" if it["actor"] in ("legacy", "") else "")
        lines = []
        for c in it["changes"]:
            if "diff" in c:
                lines.append(f'<div class="chg"><dt>{esc(c["label"])}</dt><dd class="diff">{inline_diff(c["diff"])}</dd></div>')
            else:
                lines.append(f'<div class="chg"><dt>{esc(c["label"])}</dt><dd><del>{esc(c["old"])}</del> → '
                             f'<ins>{esc(c["new"])}</ins></dd></div>')
        if it["first"]:
            body = (f'<details><summary>这一版的全文</summary><h3>{esc(it["title"])}</h3>'
                    f'<div class="prose">{markdown(it["body"])}</div></details>')
        else:
            body = f'<dl>{"".join(lines)}</dl>' if lines else '<p class="dim">看得到的字段没变（可能只改了关联）。</p>'
        why = f'<p class="rev-why">{esc(reason)}</p>' if reason else ""
        items.append(f'<article class="rev">{top}{why}{body}</article>')
    note = f'共 {len(h["items"])} 版，最新的在上面。每版是改完以后的样子：划掉的是删了的，绿底的是加上的。'
    return page("修改历史", "", back(mid(h["id"]), "返回这条") + head("修改历史", note, h["title"])
                + f'<div class="revs">{"".join(items)}</div>', badges=ctx.badges)


def not_found(ctx: Ctx, message: str) -> str:
    return page("没找到", "", back() + empty(message, "可能换了 ID，回列表搜一下。"), badges=ctx.badges)
