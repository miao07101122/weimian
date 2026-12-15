"""HTML 小工具：转义、页面外框（顶部标签）、正文的简单 Markdown、时间显示、名字。

所有从库里来的文字都经过 esc()；拼 HTML 只用这里的函数，不用模板引擎（不装新依赖）。
"""
from __future__ import annotations

import hashlib
import html
import os
import re
from dataclasses import dataclass
from datetime import date as calendar_date
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

TZ = timezone(timedelta(hours=8))
WEEKDAYS = "一二三四五六日"
ASSET_VERSION = hashlib.sha256(b"".join((Path(__file__).parent / "assets" / n).read_bytes()
                                         for n in ("page.css", "page.js"))).hexdigest()[:10]   # 改了就换，免得手机用旧缓存
# 11-22 精简：标签合并成几组，组里用第二排小标签切换（各页地址不变）
TABS = [("", "记忆", (("", "记忆"), ("timeline", "日期线"), ("growth", "成长"), ("backup", "导出导入"), ("backups", "备份"))),
        ("carry", "随身", ()), ("threads", "线索", ()), ("portraits", "认知", ()),
        ("drafts", "待处理", (("drafts", "记忆稿"), ("organize", "整理"))),
        ("recall", "召回检查", (("recall", "召回"), ("unused", "没想起"), ("reflect", "回头想"))),
        ("duplicates", "重复", ()), ("models", "模型", ())]
STATUS = {"active": "", "outdated": "已过时", "archived": "已归档", "superseded": "已被新版替代"}


@dataclass(frozen=True)
class Names:
    ai: str
    user: str

    @classmethod
    def from_env(cls, env=None) -> "Names":
        env = os.environ if env is None else env
        return cls(env.get("WEIMIAN_AI_NAME", "").strip() or "AI", env.get("WEIMIAN_USER_NAME", "").strip() or "她")

    def speaker(self, role: str) -> str:
        return self.user if role == "user" else self.ai if role == "assistant" else role or "原文"

    def actor(self, actor: str) -> str:
        return {"assistant": self.ai, "page": f"{self.user}（记忆页）", "user": self.user, "organize": "自动整理", "reflect": "回头想一遍", "simplify-20261122": "精简迁移",
                "legacy": "旧系统时期", "": "旧系统时期"}.get(actor, actor)


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def url(path: str, **params) -> str:
    query = urlencode({k: v for k, v in params.items() if v not in (None, "", False)})
    return "/memory/" + path + ("?" + query if query else "")


def page(title: str, active: str, body: str, *, badges: dict | None = None, script: bool = True) -> str:
    badges = badges or {}
    tabs, sub = [], ""
    for key, label, members in TABS:
        keys = [m[0] for m in members] or [key]
        here = active in keys
        on = (' class="tab is-on"' + ('' if members else ' aria-current="page"')) if here else ' class="tab"'
        count = sum(int(badges.get(k) or 0) for k in keys)
        badge = f"<b>{esc(count)}</b>" if count else ""
        tabs.append(f'<a href="{url(key)}"{on}>{esc(label)}{badge}</a>')
        if here and members:
            sub = "".join(f'<a href="{url(k)}" class="subtab{" is-on" if k == active else ""}"'
                          f'{" aria-current=\"page\"" if k == active else ""}>{esc(n)}'
                          f'{f"<b>{esc(badges[k])}</b>" if badges.get(k) else ""}</a>' for k, n in members)
            sub = f'<nav class="subtabs" aria-label="{esc(label)}里切换">{sub}</nav>'
    tabs = "".join(tabs)
    js = f'<script src="/memory/assets/page.js?v={ASSET_VERSION}" defer></script>' if script else ""
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="referrer" content="no-referrer"><title>{esc(title)} · 记忆</title>'
            f'<link rel="stylesheet" href="/memory/assets/page.css?v={ASSET_VERSION}">{js}</head>'
            f'<body{" class=has-sub" if sub else ""}><header class="topbar"><nav class="tabs" aria-label="记忆页" data-scroll-on>{tabs}</nav>{sub}</header><main class="wrap">{body}</main>'
            f'<div class="toast" role="status" aria-live="polite"></div></body></html>')


def head(title: str, note: str = "", eyebrow: str = "") -> str:
    eb = f'<p class="eyebrow">{esc(eyebrow)}</p>' if eyebrow else ""
    return f'<header class="head">{eb}<h1>{esc(title)}</h1>{f"<p>{esc(note)}</p>" if note else ""}</header>'


def empty(text: str, sub: str = "") -> str:
    return f'<div class="empty"><p>{esc(text)}</p>{f"<small>{esc(sub)}</small>" if sub else ""}</div>'


def chips(values, cls: str = "chip") -> str:
    return "".join(f'<span class="{cls}">{esc(v)}</span>' for v in values if v)


INLINE = re.compile(r"\*\*(.+?)\*\*")


def _inline(text: str) -> str:
    return INLINE.sub(r"<strong>\1</strong>", esc(text))


def markdown(text: str) -> str:
    """正文里常见的：## 小标题、- 列表、空行分段、**粗体**。其他原样显示（先转义）。"""
    out, para, items = [], [], []

    def flush():
        if para:
            out.append("<p>" + "<br>".join(_inline(x) for x in para) + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>")
            items.clear()
    for line in (text or "").splitlines():
        s = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", s)
        if not s:
            flush()
        elif heading:
            flush()
            out.append(f"<h3>{_inline(heading[2].strip('# '))}</h3>")
        elif re.match(r"^[-*•]\s+", s):
            if para:
                flush()
            items.append(re.sub(r"^[-*•]\s+", "", s))
        else:
            if items:
                flush()
            para.append(s)
    flush()
    return "".join(out)


def preview(text: str, n: int = 90) -> str:
    if n <= 0:
        return ""
    plain = re.sub(r"^#{1,6}\s+", "", text or "", flags=re.M)
    plain = re.sub(r"\s+", " ", plain.replace("**", "")).strip()
    return plain[:n] + ("…" if len(plain) > n else "")


def local(value) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        when = datetime.fromtimestamp(value, timezone.utc) if isinstance(value, (int, float)) else \
            datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return (when if when.tzinfo else when.replace(tzinfo=TZ)).astimezone(TZ)


def when(value, *, year: bool = False) -> str:
    """10月30日 21:05（北京时间）；不是今年的带年份。"""
    t = local(value)
    if t is None:
        return esc(value or "")
    show_year = year or t.year != datetime.now(TZ).year
    return f"{t.year}年{t.month}月{t.day}日 {t:%H:%M}" if show_year else f"{t.month}月{t.day}日 {t:%H:%M}"


def day_label(day: str) -> str:
    """2026-10-30 → 10月30日 周五"""
    try:
        d = calendar_date.fromisoformat(day[:10])
    except (TypeError, ValueError):
        return esc(day or "日期不明")
    prefix = f"{d.year}年" if d.year != datetime.now(TZ).year else ""
    return f"{prefix}{d.month}月{d.day}日 周{WEEKDAYS[d.weekday()]}"
