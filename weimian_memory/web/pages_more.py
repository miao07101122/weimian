"""记忆页 HTML：日期线、里程碑、沉淀、整理、可能重复、从没被想起。"""
from __future__ import annotations

from datetime import date as calendar_date

from .pages import Ctx, attr, card, more, mid, span_text, tags
from .render import WEEKDAYS, chips, empty, esc, head, markdown, page, url, when


def month_label(month: str | None, *, year: bool = True) -> str:
    if not month:
        return ""
    y, m = month.split("-")
    return f"{y}年{int(m)}月" if year else f"{int(m)}月"


def timeline(ctx: Ctx, t: dict) -> str:
    if not t["month"]:
        return page("日期线", "timeline", head("日期线") + empty("还没有记忆可以翻"), badges=ctx.badges)
    chips_html, last_year = [], None
    for m in t["months"]:
        y = m["month"][:4]
        label = month_label(m["month"], year=y != last_year)
        last_year = y
        on = ' class="mchip is-on" aria-current="true"' if m["month"] == t["month"] else ' class="mchip"'
        chips_html.append(f'<a{on} href="{url("timeline", month=m["month"], kind=t["kind"])}">{esc(label)}'
                          f'<small>{m["count"]}</small></a>')
    kinds = ""
    top = (f'<header class="diary-head"><p class="eyebrow">日期线</p><h1>{esc(month_label(t["month"]))}</h1>'
           f'<p>这个月写下 {t["count"]} 条，翻到哪天是哪天。</p></header>'
           f'<div class="mstrip" data-scroll-on>{"".join(chips_html)}</div>{kinds}')
    pages = []
    for d in t["days"]:
        try:
            dd = calendar_date.fromisoformat(d["day"])
            num, wk = str(dd.day), f"周{WEEKDAYS[dd.weekday()]}"
        except ValueError:
            num, wk = "?", ""
        entries = "".join(
            f'<a class="entry" href="{mid(c["id"])}"><div class="entry-t"><b>{esc(c["title"])}</b>{tags(c)}</div>'
            f'{f"<p>{esc(c["preview"])}</p>" if c["preview"] else ""}'
            f'{f"<div class=entry-m>{chips(c["moods"][:4], "mood")}</div>" if c["moods"] else ""}</a>'
            for c in d["items"])
        pages.append(f'<section class="leaf" id="d{esc(d["day"])}"><div class="leaf-date"><b>{esc(num)}</b>'
                     f'<span>{esc(wk)}</span><small>{len(d["items"])} 条</small></div><div class="leaf-body">{entries}</div>'
                     f'</section>')
    nav = '<nav class="pager">'
    nav += (f'<a href="{url("timeline", month=t["prev"], kind=t["kind"])}">‹ {esc(month_label(t["prev"]))}</a>'
            if t["prev"] else "<span></span>")
    nav += (f'<a href="{url("timeline", month=t["next"], kind=t["kind"])}">{esc(month_label(t["next"]))} ›</a>'
            if t["next"] else "<span></span>")
    nav += "</nav>"
    body = top + (f'<div class="book">{"".join(pages)}</div>' if pages else empty("这个月没有这类记忆")) + nav
    return page("日期线", "timeline", body, badges=ctx.badges)


DRAFT_TABS = (("pending", "待处理"), ("done", "已存成记忆"), ("rejected", "拒绝了的"))


def drafts_page(ctx: Ctx, box: dict) -> str:
    n = ctx.names
    note = (f"每天的聊天整理出来先放在这里，由{n.ai}自己对照原话检查（有没有拆错、混错，原话对不对得上），"
            f"补上当时的情绪和他自己的感受，再存成正式记忆；不对的他会重写，或者写明原因拒绝。"
            f"你也可以替他拒绝。")
    segs = "".join(f'<a class="seg{" is-on" if box["tab"] == k else ""}" href="{url("drafts", tab=k)}">{esc(label)}'
                   f'<small>{box["counts"].get(k, 0)}</small></a>' for k, label in DRAFT_TABS)
    cards = []
    for c in box["items"]:
        time = span_text(*c["span"]) if c["span"][0] else c["date"]
        said = "".join(f'<li class="say say-{esc(e["role"])}"><b>{esc(n.speaker(e["role"]))}</b><time>{esc(when(e["at"]))}</time>'
                       f'<p>{esc(e["text"])}</p></li>' for e in c["evidence"])
        evidence = (f'<details class="evidence"><summary>当时的原话 · {len(c["evidence"])} 句</summary><ol>{said}</ol></details>'
                    if c["evidence"] else '<p class="dim">没有绑定原话。</p>')
        who = n.actor(c["actor"]) if c["actor"] else ""
        if c["status"] == "pending":
            target = url("api/drafts/" + c["id"])
            foot = (f'<span class="dim">等{esc(n.ai)}检查</span><button type="button" class="btn" data-open="rej-{esc(c["id"])}">不要这条</button>'
                    f'<dialog id="rej-{esc(c["id"])}" class="dlg"><form method="dialog" data-json-form data-api="{esc(target)}" '
                    f'data-done="拒绝了" data-after="reload"><h2>不要这条</h2><input type="hidden" name="action" value="reject">'
                    f'<label>原因 <small>必填</small><input name="reason" required maxlength="300" placeholder="比如：只是寒暄"></label>'
                    f'<div class="dlg-btns"><button value="cancel" class="btn btn-ghost" formnovalidate>算了</button>'
                    f'<button value="ok" class="btn btn-main">拒绝</button></div></form></dialog>')
        elif c["scene_id"]:
            label = "重写后存了" if c["status"] == "rewritten" else "存了"
            foot = f'<span class="dim">{esc(who)}{label}</span><a class="btn" href="{mid(c["scene_id"])}">看存成的记忆</a>'
        else:
            foot = f'<span class="dim">{esc(who)}拒绝了：{esc(c["reason"] or "没写原因")}</span>'
        origin = '<span class="tag">从旧事件迁来</span>' if c["origin"] == "event-migration" else ""
        cards.append(f'<article class="mail" data-card><p class="mail-time">{esc(time)}{origin}</p>'
                     f'<h3>{esc(c["title"])}</h3><div class="prose clamp">{markdown(c["body"])}</div>'
                     f'{evidence}<div class="mail-foot">{foot}</div></article>')
    empty_text = {"pending": "没有待处理的记忆稿", "done": "还没有存成的", "rejected": "没有拒绝的"}[box["tab"]]
    nxt = url("drafts", tab=box["tab"], offset=box["next_offset"]) if box["next_offset"] else None
    body = (head("待处理", note) + f'<div class="segs">{segs}</div>'
            + (f'<div class="mails" id="list">{"".join(cards)}</div>' if cards else empty(empty_text)) + more(nxt, "再看 20 条"))
    return page("待处理", "drafts", body, badges=ctx.badges)


JOB = {"ok": "跑完了", "error": "出错了", "running": "正在跑"}


def organize(ctx: Ctx, o: dict, *, configured: bool) -> str:
    n = ctx.names
    note = "每天凌晨把前一天的主聊天按停顿切成段，每段写成记忆稿（进「待处理」等他检查）。没写成的段在这里，可以重试（每次重试调一次模型）。"
    job, c = o["job"], o["counts"]
    result = job.get("result") or {}
    if job:
        line = f'{esc(job.get("day", ""))} {esc(JOB.get(job.get("status"), job.get("status", "")))}'
        if result.get("status") == "not_started":
            line += " · 还没设整理起点，没跑"
        elif result:
            line += f' · {result.get("segments", 0)} 段，写了 {result.get("events", 0)} 份记忆稿'
        if job.get("error"):
            line += f' · {esc(job["error"])}'
    else:
        line = "还没跑过"
    warn = "" if configured else '<p class="notice">整理现在停用或没配模型（到「模型」页选），不能重试。</p>'
    status = (f'<section class="panel"><p class="panel-line"><b>最近一次</b>{line}</p><div class="nums">'
              f'<span><b>{c.get("done", 0)}</b>写好的段</span><span><b>{c.get("skipped", 0)}</b>太短跳过</span>'
              f'<span><b>{c.get("failed", 0)}</b>没写成</span></div>{warn}</section>')
    cards = []
    for it in o["items"]:
        span = f'{when(it["first_ts"])} — {when(it["last_ts"]).split(" ")[-1]}'
        said = "".join(f'<li class="say say-{esc(m["role"])}"><b>{esc(n.speaker(m["role"]))}</b><time>{esc(when(m["ts"]))}</time>'
                       f'<p>{esc(m["text"])}</p></li>' for m in it["sample"])
        sample = (f'<details class="evidence"><summary>这段的原话 · {it["messages"]} 句</summary><ol>{said}</ol></details>'
                  if it["found"] else '<p class="dim">原话对不上了（可能被重 roll 替换），不能重试。</p>')
        if it["running"]:
            act = '<span class="tag tag-run">正在重试…</span>'
        else:
            off = "" if configured and it["found"] else " disabled"
            act = (f'<button type="button" class="btn btn-main" data-retry="{esc(it["id"])}"{off}>重试</button>')
        cards.append(f'<article class="seg-card" data-card><p class="mail-time">{esc(span)} · {esc(it["session_name"])}</p>'
                     f'<p class="err">{esc(it["error"] or "没有记原因")}</p>'
                     f'<p class="dim">试过 {it["attempts"]} 次{" · " + esc(it["model"]) if it["model"] else ""}</p>'
                     f'{sample}<div class="mail-foot">{act}</div></article>')
    drops = []
    for d in o.get("dropped") or []:
        said = "".join(f'<li class="say say-{esc(m["role"])}"><b>{esc(n.speaker(m["role"]))}</b><time>{esc(when(m["ts"]))}</time>'
                       f'<p>{esc(m["text"])}</p></li>' for m in d["said"])
        span = when(d["first_ts"]) if d.get("first_ts") else d["at"][:16].replace("T", " ")
        drops.append(f'<li><p class="mail-time">{esc(span)} · {esc(d["session_name"])}</p>'
                     f'<p><b>{esc(d["reason"])}</b> {esc(d["title"])}{" · " + esc(d["note"]) if d["note"] else ""}</p>'
                     + (f'<details class="evidence"><summary>绑的原话 · {len(d["said"])} 句</summary><ol>{said}</ol></details>'
                        if said else "") + '</li>')
    dropped = (f'<section class="panel"><h2>整理时没收的</h2><p class="dim">模型写了、但程序没收的（原话太少多半是寒暄；'
               f'线索名不认识的只是没挂线索，稿子照写）。看到真事被丢了就告诉{esc(n.ai)}。</p>'
               f'<ul class="drops">{"".join(drops)}</ul></section>') if drops else ""
    body = (head("整理", note) + status + (f'<div class="mails" data-organize="{url("api/organize")}">{"".join(cards)}</div>'
                                         if cards else empty("没有整理失败的段")) + dropped)
    return page("整理", "organize", body, badges=ctx.badges)


def duplicates(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    note = (f"内容很像的几条放成一组。是同一件事就点要留下的那条，其他的标“已过时”并指向它（原文都留着，能恢复）；"
            f"确实是几件事就点“是几件事”，互相关联起来。{n.ai}有空时也会自己处理。")
    if not d["scanned"]:
        return page("重复", "duplicates", head("可能重复", note) + empty("还没扫过", "导入后跑一次 duplicates 扫描才有。")
                    + links_section(ctx, d.get("links") or []),
                    badges=ctx.badges)
    groups = []
    for g in d["groups"]:
        ids = [c["id"] for c in g["items"]]
        cards = []
        for c in g["items"]:
            keep = (f'<button type="button" class="btn btn-sm" data-post="{url("api/duplicates/keep")}" '
                    f'data-body="{attr({"keep": c["id"], "ids": ids})}" data-confirm="留这条，组里其他的标成已过时？" '
                    f'data-done="留下了这条，其他的标了已过时" data-after="reload">留这条</button>')
            cards.append(card(c, link=False, extra=f'<div class="card-act">{keep}</div>'))
        sep = (f'<button type="button" class="btn btn-ghost btn-sm" data-post="{url("api/duplicates/separate")}" '
               f'data-body="{attr({"ids": ids, "center": g["center"]})}" data-done="记成了几件事，互相关联" '
               f'data-after="reload">是几件事</button>')
        groups.append(f'<section class="group"><div class="group-top"><span>像 {round(g["score"] * 100)}% · {len(ids)} 条</span>'
                      f'{sep}</div>{f"<p class=dim>{esc(g["note"])}</p>" if g["note"] else ""}'
                      + "".join(f'<p class="err">{esc(x)}</p>' for x in g.get("conflicts") or []) +
                      f'<div class="cards">{"".join(cards)}</div></section>')
    body = head("可能重复", note) + ("".join(groups) if groups else empty("都处理完了", "没有还没处理的重复。"))
    body += links_section(ctx, d.get("links") or [])
    return page("重复", "duplicates", body, badges=ctx.badges)


def unused(ctx: Ctx, u: dict) -> str:
    n = ctx.names
    since = f"从 {u['since']} 开始统计，" if u["since"] else ""
    note = (f"{since}一次都没被{n.ai}想起过（自动想起、搜到、翻开都没有）的有效长期记忆，最早的在前。"
            f"不一定要处理：有的只是还没聊到。")
    items = "".join(card(c) for c in u["items"])
    nxt = url("unused", cursor=u["next_cursor"]) if u["next_cursor"] else None
    body = (head("从没被想起的", note) + f'<p class="count">一共 {u["total"]} 条</p>'
            + (f'<div class="cards" id="list">{items}</div>' if items else empty("每一条都被想起过")) + more(nxt, "再往后"))
    return page("从没被想起的", "unused", body, badges=ctx.badges)


def threads_page(ctx: Ctx, t: dict) -> str:
    n = ctx.names
    note = (f"同一件持续的事（账号、存钱、考试、项目……）按日期串成一条线，{n.ai}聊到其中一步时会看到前后几步。"
            f"新整理的记忆会自动挂上；旧记忆在后台慢慢补" + (f"（还有 {t['left']} 条没看）。" if t["left"] else "。"))
    if t["name"]:
        steps = t["steps"]
        if not steps:
            return page("线索", "threads", head(t["name"], "这条线上还没有记忆", "线索") +
                        f'<a class="more" href="{url("threads")}">‹ 所有线索</a>', badges=ctx.badges)
        rows = []
        for i, e in enumerate(steps, 1):
            gone = f'<span class="tag tag-outdated">{esc(e["status"])}</span>' if e.get("status") else ""
            rows.append(f'<li class="ms"><i aria-hidden="true"></i><div class="ms-card"><p class="ms-date">第 {i} 步 · {esc(e["date"])}</p>'
                        f'<p class="ms-name" style="font-size:16px">{esc(e["note"])}</p>'
                        f'<a href="{mid(e["id"].split(":", 1)[1])}">{esc(e["title"])}</a>{gone}</div></li>')
        sub = f'{len(steps)} 步，{steps[0]["date"]} 到 {steps[-1]["date"]}。数字是当时聊天里说的。'
        return page("线索", "threads", head(t["name"], sub, "线索") + f'<ol class="ms-line">{"".join(rows)}</ol>'
                    + f'<a class="more" href="{url("threads")}">‹ 所有线索</a>', badges=ctx.badges)
    if not t["threads"]:
        return page("线索", "threads", head("线索", note) + empty("还没有线索", "整理新聊天、后台补旧记忆时会慢慢出现"),
                    badges=ctx.badges)
    items = "".join(
        f'<a class="card" href="{url("threads", name=x["name"])}"><div class="card-top"><span class="date">'
        f'{esc(x["first"])} → {esc(x["last"])}</span></div><h3>{esc(x["name"])}</h3>'
        f'<div class="card-foot"><span class="rec">{x["count"]} 步</span></div></a>'
        for x in t["threads"])
    return page("线索", "threads", head("线索", note) + f'<div class="cards">{items}</div>', badges=ctx.badges)


def portraits_page(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    note = (f"{n.ai}对自己、对{n.user}、对你们关系的长期认识，聊天时会一起带给{n.ai}。每天整理完按新记忆更新一次："
            f"「近期」常换，「长期」只在有明确证据时改。不对的地方直接改，会留版本。")
    if d["through"]:
        note += f" 上次自动更新：{when(d['through'])}。"
    parts = []
    who = {"import": "从旧画像导入", "daily": "每日更新", "page": f"{n.user}（记忆页）"}
    for scope, p in d["scopes"].items():
        api = url("api/portraits/" + scope)
        hist = "".join(f'<li><time>{esc(when(h["at"]))}</time> {esc(who.get(h["actor"], h["actor"]))}：{esc(h["reason"])}</li>'
                       for h in d["history"][scope])
        parts.append(
            f'<section class="card portrait"><h3>{esc(d["labels"][scope])}</h3>'
            f'<form class="edit" data-portrait-form data-api="{esc(api)}">'
            f'<label>长期 <small>长期成立的事实、性格、模式</small><textarea name="stable" rows="7" maxlength="900">{esc(p["stable"])}</textarea></label>'
            f'<label>近期 <small>最近一两周</small><textarea name="recent" rows="3" maxlength="400">{esc(p["recent"])}</textarea></label>'
            f'<label>为什么改 <small>必填</small><input name="reason" required maxlength="300" placeholder="比如：她不是大三了，是大四"></label>'
            f'<div class="dlg-btns"><button type="submit" class="btn btn-main">保存这份</button></div></form>'
            + (f'<details class="evidence"><summary>改过 {len(d["history"][scope])} 次</summary><ol>{hist}</ol></details>' if hist else "")
            + '</section>')
    anchor = "".join(f'<p class="dim">还会一起带上：<a href="{mid(a["id"])}">{esc(a["title"])}</a>（受保护，在这条记忆里改）</p>'
                     for a in d["anchors"])
    return page("认知", "portraits", head("认知", note) + anchor + f'<div class="cards">{"".join(parts)}</div>', badges=ctx.badges)


def models_page(ctx: Ctx, d: dict) -> str:
    note = ("这里列的是聊天、自由活动、后台整理能选的模型。想加新渠道：填地址和 key，点「拉取模型」，勾上要的再点「添加」，"
            "加完马上能用，到设置里的模型列表就能选到。key 只存在服务器上，页面不会再显示。")
    rows = []
    for m in d["models"]:
        tags = (f'<span class="tag">{"Claude 格式" if m["protocol"] == "anthropic" else "通用格式"}</span>'
                + ('<span class="tag">缓存</span>' if m["cache"] else "")
                + ('<span class="tag tag-pin">自己加的</span>' if m["custom"] else ""))
        drop = f'<button type="button" class="btn btn-small" data-model-remove="{esc(m["name"])}">删除</button>'
        rows.append(f'<li class="model-row"><div><b>{esc(m["name"])}</b><small>{esc(m["host"])}{" · 实际模型 " + esc(m["model"]) if m["model"] != m["name"] else ""}</small></div>'
                    f'<div class="model-tags">{tags}{drop}</div></li>')
    form = (f'<form class="edit" data-model-form data-api="{esc(url("api/models"))}">'
            '<label>地址 <small>渠道给的接口地址，一般以 /v1 结尾</small>'
            '<input name="base_url" required inputmode="url" autocomplete="off" placeholder="https://example.com/v1"></label>'
            '<label>key<input name="api_key" required type="password" autocomplete="off" placeholder="sk-…"></label>'
            '<label>格式 <small>Claude 模型选第一个才有缓存；不确定就先试第一个，用不了再换</small>'
            '<select name="protocol"><option value="anthropic">Claude 格式（/v1/messages）</option>'
            '<option value="openai">通用格式（/v1/chat/completions）</option></select></label>'
            '<div class="dlg-btns"><button type="button" class="btn" data-model-fetch>拉取模型</button></div>'
            '<div class="model-pick" data-model-pick hidden></div>'
            '<label data-model-manual hidden>拉不到的话手动填模型名 <small>多个用逗号隔开</small>'
            '<input name="manual" autocomplete="off" placeholder="claude-opus-5-5"></label>'
            '<label>自定义名称 <small>可不填。只选一个模型时它就是名字；选多个时接在每个模型名后面。'
            '提示同名、或者想给同一个模型配另一把 key 时填这个</small>'
            '<input name="alias" autocomplete="off" maxlength="60" placeholder="比如：opus-备用"></label>'
            '<div class="dlg-btns"><button type="submit" class="btn btn-main" disabled>添加</button></div></form>')
    body = (head("模型", note) + task_section(d.get("tasks")) + '<h2 class="sub">加一个渠道</h2>' + form
            + f'<h2 class="sub">现在能用的 · {len(d["models"])} 个</h2><ul class="model-list">{"".join(rows)}</ul>')
    return page("模型", "models", body, badges=ctx.badges)


def task_section(t: dict | None) -> str:
    """后台各项用哪个模型：下拉框选了马上存，下一次调用就用新的。"""
    if not t:
        return ""
    def select(key, value, default, *, main=True):
        opts = [("", f'跟默认（{default}）' if default else "跟默认（没配）"),
                ("off", "停用" if main else "不用备用")] + [(m, m) for m in t["models"]]
        return (f'<select data-task-model="{esc(key)}">'
                + "".join(f'<option value="{esc(v)}"{" selected" if v == value else ""}>{esc(label)}</option>' for v, label in opts)
                + '</select>')
    rows = "".join(f'<label>{esc(r["label"])} <small>{esc(r["note"])}</small>{select(r["task"], r["value"], r["default"])}</label>'
                   for r in t["tasks"])
    fb = t["fallback"]
    rows += ('<label>备用模型 <small>上面哪项的模型调用失败，就换它再试一次</small>'
             + select("fallback", fb["value"], fb["default"], main=False) + '</label>')
    return ('<h2 class="sub">后台各项用哪个模型</h2><form class="edit" data-task-form>'
            '<p class="dim">选了马上生效（下一次调用就用新的）。「停用」就是这项不跑、不花钱。</p>' + rows + '</form>')


# ---------- 随身（carry.py：便利贴 / 挂念 / 说到做到） ----------

CARRY_KINDS = [("note", "便利贴", "这几天成立的情况，到期自动撤"), ("concern", "挂念", "还想知道下文的事，太久没动静会淡掉"),
               ("promise", "说到做到", "答应过、到点要兑现的事")]


def carry_page(ctx: Ctx, opened: dict, closed: dict) -> str:
    n = ctx.names
    api = url("api/carry")
    note = (f"{n.ai}每轮都会带着这里开着的条目（只有{n.ai}看得到），一条一句话。{n.ai}自己会记，你也能在这里加、了结；"
            f"长期成立的事写成记忆，不放这里。")

    def row(c: dict) -> str:
        extra = {"note": f"带到 {c.get('until', '')}", "promise": f"约的是 {c.get('due', '')}" + (" · 到点了" if c.get("is_due") else ""),
                 "concern": f"问过 {c.get('asked', 0)} 次"}[c["kind"]]
        who = "你加的" if c["by"] == "page" else f"{n.ai}记的"
        if c["status"] == "open":
            done = {"note": "摘掉", "concern": "了结", "promise": "做到了"}[c["kind"]]
            foot = (f'<button type="button" class="btn btn-ghost" data-post="{api}" data-body="{attr({"action": "close", "id": c["id"]})}" '
                    f'data-done="好了">{done}</button>')
        else:
            extra = (c.get("outcome") or "") + " · " + when(c.get("closed_at") or "")
            foot = (f'<button type="button" class="btn btn-ghost" data-post="{api}" data-body="{attr({"action": "reopen", "id": c["id"]})}" '
                    f'data-done="恢复了">恢复</button>')
        return (f'<article class="mail"><p class="mail-time">{esc(extra)} · {esc(who)}</p>'
                f'<h3>{esc(c["text"])}</h3><div class="mail-foot">{foot}</div></article>')

    parts = [head("随身", note)]
    for kind, label, sub in CARRY_KINDS:
        items = [c for c in opened["items"] if c["kind"] == kind]
        field = {"note": '<label>带到哪天 <small>不填就是 3 天</small><input type="date" name="until"></label>',
                 "promise": '<label>什么时候 <small>必填</small><input type="datetime-local" name="due" required></label>',
                 "concern": ""}[kind]
        form = (f'<details class="evidence"><summary>加一条{esc(label)}</summary>'
                f'<form class="edit" data-json-form data-api="{api}" data-body="{attr({"action": "add", "kind": kind})}" '
                f'data-done="加好了"><label>一句话<input name="text" required maxlength="120"></label>{field}'
                f'<button type="submit" class="btn btn-main">加上</button></form></details>')
        parts.append(f'<section><h2>{esc(label)} <small class="dim">{esc(sub)}</small></h2>'
                     + ("".join(row(c) for c in items) or '<p class="dim">没有开着的</p>') + form + "</section>")
    if closed["items"]:
        parts.append('<details class="evidence"><summary>收起来的 · 最近 ' + str(len(closed["items"])) + ' 条</summary>'
                     + "".join(row(c) for c in closed["items"]) + "</details>")
    return page("随身", "carry", "".join(parts), badges=ctx.badges)


# ---------- 回头想一遍（reflect.py） ----------

def reflect_page(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    note = (f"后台每天挑几条很久没碰的旧记忆，对照后来的记忆想一想还成不成立。只改状态（过时/归档），正文不动；"
            f"觉得改错了点「撤回」。开关在「模型」里的「回头想一遍」，默认停用。看过、觉得还成立的 {d['kept']} 次没列出来。")
    label = {"outdated": "标了过时", "archived": "归档了"}
    rows = []
    for r in d["items"]:
        btn = ("" if r["undone_at"] else
               f'<button type="button" class="btn btn-ghost" data-post="{url("api/reflect/undo")}" '
               f'data-body="{attr({"id": r["id"]})}" data-done="撤回了">撤回</button>')
        state = "已撤回" if r["undone_at"] else label[r["verdict"]]
        new = f' · 新版 <a href="{mid(r["replaced_by"])}">看</a>' if r["replaced_by"] else ""
        rows.append(f'<article class="mail"><p class="mail-time">{esc(when(r["at"]))} · {esc(state)}{new}</p>'
                    f'<h3><a href="{mid(r["memory_id"])}">{esc(r["title"])}</a></h3><p>{esc(r["reason"])}</p>'
                    f'<div class="mail-foot">{btn}</div></article>')
    body = head("回头想一遍", note) + ("".join(rows) or empty("还没改过什么", "开了以后每天早上看几条"))
    return page("回头想", "reflect", body, badges=ctx.badges)


# ---------- 成长轨迹（growth.py） ----------

def growth_page(ctx: Ctx, d: dict) -> str:
    n = ctx.names
    note = f"按月看一路怎么走过来的：那个月写下几条、最多的情绪、收藏的、线索走了几步、{n.ai}的认知改了什么。"
    labels = {"self": "对自己", "user": f"对{n.user}", "relationship": "对关系"}
    rows = []
    for m in reversed(d["items"]):
        fav = "".join(f'<li><a href="{mid(f["id"].split(":", 1)[1])}">{esc(f["title"])}</a></li>' for f in m["favorites"])
        ch = "".join(f'<li>{esc(labels.get(c["scope"], c["scope"]))}：{esc(c["reason"])}</li>' for c in m["portrait_changes"])
        rows.append(f'<li class="ms"><i aria-hidden="true"></i><div class="ms-card"><p class="ms-date">{esc(month_label(m["month"]))}'
                    f' · {m["memories"]} 条' + (f' · 线索 {m["thread_steps"]} 步' if m["thread_steps"] else "") + '</p>'
                    f'<div class="tag-row">{chips(m["moods"], "mood")}</div>'
                    + (f'<p class="dim">收藏的</p><ul>{fav}</ul>' if fav else "")
                    + (f'<p class="dim">认知改了</p><ul>{ch}</ul>' if ch else "") + '</div></li>')
    body = head("成长", note) + (f'<ol class="ms-line">{"".join(rows)}</ol>' if rows else empty("还没有记忆"))
    return page("成长", "growth", body, badges=ctx.badges)


def links_section(ctx: Ctx, items: list) -> str:
    """清单 14：系统按内容相近提的关联，只提议，连不连人定。"""
    if not items:
        return ""
    api = url("api/links")
    rows = []
    for x in items:
        a, b = x["a"].split(":", 1)[1], x["b"].split(":", 1)[1]
        btn = lambda link, label: (f'<button type="button" class="btn btn-ghost btn-sm" data-post="{api}" '  # noqa: E731
                                   f'data-body="{attr({"a": a, "b": b, "link": link})}" data-done="好了" data-after="reload">{label}</button>')
        rows.append(f'<article class="mail"><p class="mail-time">像 {round(x["score"] * 100)}%</p>'
                    f'<h3><a href="{mid(a)}">{esc(x["a_title"])}</a> ↔ <a href="{mid(b)}">{esc(x["b_title"])}</a></h3>'
                    f'<div class="mail-foot">{btn(True, "连上")}{btn(False, "无关")}</div></article>')
    note = f"不是重复、但内容相近的几对，系统提出来，{ctx.names.ai}或你看过再决定连不连。"
    return f'<h2 class="sub">可能有关</h2><p class="dim">{esc(note)}</p>' + "".join(rows)


# ---------- 导出 / 导入（export.py） ----------

def backup_page(ctx: Ctx, counts: dict) -> str:
    n = ctx.names
    note = (f"把{n.ai}的长期记忆（含过时/归档的、关联、线索、原话证据、收藏）存成一个 JSON 文件。"
            f"导入只加库里没有的，已有的一条都不动；先点「先看看」确认会加几条，再点「导入」。自我总入口不导入。")
    form = ('<form class="edit" data-import-form data-api="' + esc(url("api/import")) + '">'
            '<label>选导出的文件<input type="file" name="file" accept="application/json,.json" required></label>'
            '<div class="dlg-btns"><button type="submit" class="btn" value="dry">先看看</button>'
            '<button type="submit" class="btn btn-main" value="real">导入</button></div>'
            '<p class="dim" data-import-result></p></form>')
    body = (head("导出导入", note) + f'<p class="count">现在一共 {counts["total"]} 条</p>'
            f'<p><a class="btn btn-main" href="{url("api/export")}" download>导出</a></p>'
            '<h2 class="sub">导入</h2>' + form)
    return page("导出导入", "backup", body, badges=ctx.badges)


# ---------- 库备份（backup.py） ----------

def backups_page(ctx: Ctx, items: list[dict], cfg) -> str:
    def size(n):
        return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, n // 1024)} KB"
    auto = f"每天北京时间 {cfg.hour} 点后自动备份一次" if cfg.auto else "自动备份关着"
    note = (f"整个记忆库的快照（压缩过）。{auto}，自动和手动一起只留最近 {cfg.keep} 份；恢复前的那份单独留着不删。"
            "恢复会把现在的库整个换成那一份，之后写的都会没掉——所以恢复前会先自动备份一次现在的库。")
    rows = []
    for b in items:
        rows.append(f'<article class="mail"><p class="mail-time">{esc(b["at"])} · {esc(b["kind_label"])} · {esc(size(b["size"]))}</p>'
                    f'<h3>{esc(b["name"])}</h3><div class="mail-foot">'
                    f'<button type="button" class="btn btn-ghost btn-sm" data-restore="{esc(b["name"])}" '
                    f'data-api="{esc(url("api/backups/restore"))}" data-when="{esc(b["at"])}">恢复到这一份</button></div></article>')
    make = (f'<p><button type="button" class="btn btn-main" data-post="{esc(url("api/backups"))}" data-body="{{}}" '
            f'data-done="备份好了">现在备份一份</button></p>')
    body = (head("备份", note) + make + f'<p class="count">一共 {len(items)} 份 · 存在 {esc(cfg.folder)}</p>'
            + ("".join(rows) or empty("还没有备份", "点上面的按钮备份一份")))
    return page("备份", "backups", body, badges=ctx.badges)
