"""/weimian/tools/{name}：8 个记忆工具的入口。参数检查、只读工具在这里，改库的在 write_tools.py。

返回格式包一层 MCP 风格（app.py 里包），这里返回普通 dict。
"""
from __future__ import annotations

import asyncio
import logging
import re

from . import carry, drafts, duplicates, memories, search, store, threads, vectors, write_tools
from .fields import BadRequest, choice, day, limit, string_list, text

log = logging.getLogger(__name__)
# 11-22 精简：会写记忆的只剩 write / review_memory_drafts / edit_memory 三个；沉淀四个工具（事件层）去掉了
NAMES = ("search", "read", "write", "edit_memory", "memory_stats", "review_memory_drafts",
         "memory_threads", "keep_in_mind")
MONTH = re.compile(r"^\d{4}-\d{2}$")


class MemoryTools:
    def __init__(self, path, embedder=None, reranker=None, *, actor: str = "assistant", fill_on_write: bool = True):
        self.path, self.embedder, self.reranker, self.actor = path, embedder, reranker, actor
        self.fill_on_write = fill_on_write
        self.index = vectors.Index(path)
        self._filling: asyncio.Task | None = None

    def kick(self) -> None:
        """写完后在后台补算向量；已经在算就不重复开。"""
        if not self.fill_on_write or self.embedder is None or (self._filling and not self._filling.done()):
            return
        try:
            self._filling = asyncio.get_running_loop().create_task(vectors.fill_pending(self.path, self.embedder))
        except RuntimeError:
            pass

    async def call(self, name: str, args: dict, *, idempotency_key: str | None = None) -> dict:
        if not isinstance(args, dict):
            raise BadRequest("参数要是 JSON 对象")
        if name == "search":
            return await self.search(args)
        if name == "read":
            return self.read(args)
        if name == "write":
            return await write_tools.write(self, args, idempotency_key)
        if name == "edit_memory":
            return await write_tools.edit(self, args)
        if name == "memory_stats":
            return self.stats(args)
        if name == "review_memory_drafts":
            return await write_tools.drafts_tool(self, args)
        if name == "memory_threads":
            return threads.tool(self.path, args, actor=self.actor)
        if name == "keep_in_mind":
            return carry.tool(self.path, args, actor=self.actor)
        raise KeyError(name)

    async def search(self, args: dict) -> dict:
        query = text(args, "query", limit=2000) or ""
        filters = search.Filters(date_from=day(args.get("date_from"), "date_from"),
                                 date_to=day(args.get("date_to"), "date_to"))
        legacy = text(args, "date", limit=50)
        if legacy and (MONTH.match(legacy) or re.match(r"^\d{4}-\d{2}-\d{2}$", legacy)):
            filters.date_from = filters.date_from or legacy
            filters.date_to = filters.date_to or legacy
        elif legacy:
            query += "\n日期：" + legacy        # "十月""上周"这种还是拼进去算向量（和以前一样）
        domain = text(args, "domain", limit=50)
        if domain:
            query += "\n主域：" + domain
        filters.moods = string_list(args.get("moods"), "moods", item_limit=20, count_limit=10) or []
        filters.favorite = bool(args.get("favorite"))
        filters.speaker = choice(args.get("speaker"), {"user", "assistant"}, "speaker")
        kind = None                         # 11-22 起只有一种记忆（旧的 kind 参数照收不报错）
        status = choice(args.get("status"), {"active", "outdated", "archived", "all"}, "status")
        if status:
            filters.statuses = ("active", "outdated", "archived", "superseded") if status == "all" else (status,)
        if not query.strip():
            return search.browse(self.path, filters, limit(args.get("max_results"), 20, 50, "max_results"),
                                 args.get("cursor") or None, args.get("order") == "newest")
        k = limit(args.get("max_results"), 5, 20, "max_results")
        # 原话一路：只在没用「记忆才有的」筛选（心情/里程碑/收藏/种类/状态/谁说的）时搜；said=false 可关
        plain = not (filters.moods or filters.favorite or kind or status or filters.speaker)
        said = limit(args.get("said_results"), 3, 10, "said_results") if plain and args.get("said", True) is not False else 0
        result = await search.search(self.path, self.index, self.embedder, self.reranker, query.strip(), filters, k,
                                     said=said)
        if args.get("include_related") and result["items"]:
            with store.reading(self.path) as conn:
                for item in result["items"]:
                    related = memories.related_of(conn, item["id"].split(":", 1)[1])
                    if related:
                        item["related"] = [{"id": r["id"], "title": r["title"], "relation": r["relation"]}
                                           for r in related[:5]]
        return result

    def read(self, args: dict) -> dict:
        key = text(args, "bucket_id", limit=200) or text(args, "id", required=True, limit=200)
        focus = text(args, "focus", limit=500)
        with store.transaction(self.path) as conn:
            row = memories.resolve(conn, key)
            out = memories.full(conn, row)
            memories.record_hits(conn, [row["id"]], "read")
            if focus:     # 清单 12：追问细节时翻原话——按她问的那点，从这条当时的聊天里多挑几句（不调模型）
                from .recall import DEEP_CHARS, DEEP_LINES, said_lines
                lines = said_lines(conn, row, focus, lines=DEEP_LINES, chars=DEEP_CHARS)
                out["original_words"] = lines
                out["original_words_note"] = ("当时的聊天原话（没改过），按 focus 挑的；数字、日期、原词和正文不一致时以原话为准"
                                              if lines else "这条没绑原话，翻不到；可以用 read_chat_history 按日期找")
        return out

    def stats(self, args: dict) -> dict:
        view = choice(args.get("view"), {"overview", "never_used", "duplicates", "favorites", "growth", "links"}, "view") or "overview"
        k = limit(args.get("limit"), 20, 100)
        if view == "growth":           # 清单 13 成长轨迹（只读、不调模型）
            from . import growth
            return growth.months(self.path, limit=min(k, 24), month_from=text(args, "month_from", limit=7),
                                 month_to=text(args, "month_to", limit=7))
        if view == "links":            # 清单 14 系统提议的关联：只提议，连不连他自己定
            from . import link_suggest
            with store.reading(self.path) as conn:
                items = link_suggest.open_items(conn, k)
            return {"items": items, "note": "系统按内容相近提的几对，可能有关、也可能只是字面像。先 read 两条看看，"
                    "真有关就在其中一条 edit_memory 的 related_ids 填另一条；无关的不用管（她在记忆页也能处理）"}
        with store.reading(self.path) as conn:
            def one(sql, *params):
                return conn.execute(sql, params).fetchone()[0]
            unused = ("m.kind='scene' AND m.status='active' AND NOT EXISTS "
                      "(SELECT 1 FROM hits h WHERE h.memory_id=m.id)")
            open_pairs = ("SELECT p.*, x.title AS ta, y.title AS tb FROM duplicate_pairs p "
                          "JOIN memories x ON x.id=p.a JOIN memories y ON y.id=p.b WHERE p.status='open' "
                          "AND x.status='active' AND y.status='active'")
            if view == "overview":
                counts = {f"{k}_{s}": n for k, s, n in conn.execute(
                    "SELECT kind, status, count(*) FROM memories WHERE kind='scene' GROUP BY 1, 2")}
                return {"counts": counts,
                        "recalled_7d": one("SELECT count(DISTINCT memory_id) FROM hits WHERE at >= ?", _days_ago(7)),
                        "never_used_scenes": one(f"SELECT count(*) FROM memories m WHERE {unused}"),
                        "duplicate_groups_open": one(f"SELECT count(*) FROM ({open_pairs})"),
                        "drafts_pending": one("SELECT count(*) FROM drafts WHERE status='pending'"),
                        "vectors_pending": one("SELECT count(*) FROM vector_pending"),
                        "favorites": one("SELECT count(*) FROM memories WHERE favorite=1 AND status='active'"),
                        "views": "view=never_used 从没被想起过的 / favorites 收藏的 / duplicates 可能重复的 / growth 按月的成长轨迹 / links 系统提议的关联"}
            if view == "never_used":
                rows = conn.execute(f"SELECT m.* FROM memories m WHERE {unused} ORDER BY m.date LIMIT ?", (k,))
                since = (one("SELECT min(at) FROM hits") or "")[:10]
                return {"items": [memories.card(r, preview=60) for r in rows],
                        "total": one(f"SELECT count(*) FROM memories m WHERE {unused}"),
                        "note": f"被想起的记录从 {since} 开始，之前的没有统计" if since else "还没有被想起的记录"}
            if view == "favorites":
                rows = conn.execute("SELECT * FROM memories WHERE favorite=1 AND status='active' "
                                    "ORDER BY date LIMIT ?", (k,))
                return {"items": [memories.card(r, preview=60) for r in rows]}
            scanned = one("SELECT count(*) FROM duplicate_pairs")
            first = duplicates.advised(conn, self.path, k)      # 整理模型先看过的排最前（t5t1）
            shown = {frozenset(m["id"].split(":", 1)[1] for m in g["memories"]) for g in first}
            out = {"groups": first + duplicates.groups(conn, k - len(first), shown)}
            out["note"] = ("还没扫过现有重复" if not scanned else
                           "每组是可能重复的几条。先 read_memory_bucket 读全文再定：同一件事就把旧的 edit_memory "
                           "标 outdated 并填 replaced_by（指向留下的那条）；确实是几件事就在其中一条 edit_memory 的 "
                           "related_ids 里填上组里其他的。处理过的不会再出现，不急，有空时一组组来。")
            if first:
                out["advised_note"] = (f"最前面 {len(first)} 组标了 advised：整理模型已经先看过，附了两条全文、建议（suggestion）"
                                       "和理由（reason）。建议只是参考，你读完自己定，要看原话就 read_memory_bucket；同意就照着用 "
                                       "edit_memory 做，不同意按你的判断来。处理完的不会再出现")
            return out


def _days_ago(n: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat(timespec="seconds")
