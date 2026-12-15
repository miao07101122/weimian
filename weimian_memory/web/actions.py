"""记忆页上会改库的：改记忆、标过时/归档/恢复、待处理的记忆稿拒绝、处理重复的、整理失败的段重试。

改记忆都走 memories.update（revision+1、留一版修订、重建关键词、正文/说法变了排队重算向量），actor 记 "page"
（历史里显示"她（记忆页）"）。受保护的自我身份入口工具不能改，记忆页可以（tools.md：要改请她在记忆页改）。
"""
from __future__ import annotations

import asyncio
import json
import logging

from .. import memories, organize, scheduler, store, vectors
from ..fields import BadRequest, Conflict, choice, cues, day, string_list, text
from .data import NotFound, find
from .views import segment_messages

log = logging.getLogger(__name__)
ACTOR = "page"


def _resolve_dupes(conn, *ids: str) -> None:
    group = sorted(set(ids))
    if len(group) == 1:
        conn.execute("UPDATE duplicate_pairs SET status='resolved' WHERE status='open' AND (a=? OR b=?)", (*group, *group))
    elif group:
        m = ",".join("?" * len(group))
        conn.execute(f"UPDATE duplicate_pairs SET status='resolved' WHERE a IN ({m}) AND b IN ({m})", (*group, *group))


def edit(path, key: str, args: dict) -> dict:
    """改标题/正文/日期（Scene 还有情绪、里程碑、想起它的说法）。必须写原因；revision 对不上就 409。"""
    if not isinstance(args, dict):
        raise BadRequest("参数要是 JSON 对象")
    reason = text(args, "reason", required=True, limit=300)
    with store.transaction(path) as conn:
        row = find(conn, key)
        if row["status"] == "superseded":
            raise Conflict("这条 Event 已经被新版替代，不能再改")
        if args.get("revision") is not None and args.get("revision") != row["revision"]:
            raise Conflict("这条刚有了新版本（可能是 AI 或整理改的），刷新看看再改")
        changes: dict = {}
        if "title" in args:
            value = text(args, "title", required=True, limit=200)
            if value != row["title"]:
                changes["title"] = value
        if "body" in args:
            value = text(args, "body", required=True)
            if value != row["body"]:
                changes["body"] = value
        if "date" in args:
            value = day(args.get("date")) or ""
            if value != row["date"]:
                changes["date"] = value
        if row["kind"] == "scene":
            if "moods" in args:
                value = string_list(args.get("moods") or [], "moods", item_limit=20, count_limit=50)
                if value != json.loads(row["moods"]):
                    changes["moods"] = value
            if "cues" in args:
                old = json.loads(row["cues"])
                value = cues(args.get("cues"), required=bool(old)) or []
                if value != old:
                    changes["cues"] = value
            if "quotes" in args:
                raise BadRequest("原话只从聊天记录读取，不能手填")
        if not changes:
            raise BadRequest("没有改动")
        memories.update(conn, row["id"], changes, reason=reason, actor=ACTOR, force=True)
        after = conn.execute("SELECT revision FROM memories WHERE id=?", (row["id"],)).fetchone()
    changed = sorted(changes)
    return {"id": row["id"], "revision": after[0], "changed": changed, "reindex": bool({"body", "cues"} & changes.keys())}


DEFAULT_REASON = {"outdated": "在记忆页标成已过时", "archived": "在记忆页归档", "active": "在记忆页恢复"}


def set_status(path, key: str, args: dict) -> dict:
    """active（恢复）/ outdated（已过时，可指向新版）/ archived（归档）。都不删正文，随时能恢复。"""
    if not isinstance(args, dict):
        raise BadRequest("参数要是 JSON 对象")
    status = choice(args.get("status"), {"active", "outdated", "archived"}, "status")
    if not status:
        raise BadRequest("status 只能是 active / outdated / archived")
    reason = text(args, "reason", limit=300) or DEFAULT_REASON[status]
    with store.transaction(path) as conn:
        row = find(conn, key)
        if row["status"] == "superseded":
            raise Conflict("这条 Event 已经被新版替代，状态由整理决定，不能在这里改")
        changes: dict = {"status": status} if status != row["status"] else {}
        target = None
        if status == "outdated" and args.get("replaced_by"):
            try:
                target = memories.resolve(conn, str(args["replaced_by"]))
            except BadRequest:
                raise BadRequest("指向的新版找不到，换一条试试") from None
            if target["id"] == row["id"]:
                raise BadRequest("不能指向自己")
            if target["id"] != row["replaced_by"]:
                changes["replaced_by"] = target["id"]
        if status == "active" and row["replaced_by"]:
            changes["replaced_by"] = None
        if not changes:
            return {"id": row["id"], "status": status, "revision": row["revision"], "changed": []}
        memories.update(conn, row["id"], changes, reason=reason, actor=ACTOR)
        if target is not None:
            memories.link(conn, target["id"], row["id"], "updates", "新版替代旧版", ACTOR)
            _resolve_dupes(conn, row["id"], target["id"])
        if status in ("outdated", "archived"):
            _resolve_dupes(conn, row["id"])
        after = conn.execute("SELECT revision FROM memories WHERE id=?", (row["id"],)).fetchone()
    return {"id": row["id"], "status": status, "revision": after[0], "changed": sorted(changes)}


def draft_action(path, key: str, args: dict) -> dict:
    """记忆页「待处理」：她替他拒绝一份稿（要写原因）。存成正式记忆只由他检查后做（要补情绪和感受）。"""
    from .. import drafts
    if not isinstance(args, dict) or args.get("action") != "reject":
        raise BadRequest("记忆页只能拒绝（action=reject）；存成记忆要等他检查、补上情绪和感受")
    return drafts.reject(path, key, text(args, "reason", limit=300) or "", ACTOR)


def edit_portrait(path, scope: str, args: dict) -> dict:
    """记忆页改三份认知之一：stable / recent / reason（必填），留一版。"""
    from .. import portraits
    reason = text(args, "reason", required=True, limit=300)
    with store.transaction(path) as conn:
        cur = portraits.get(conn).get(scope)
        if cur is None:
            raise BadRequest("scope 只能是 self / user / relationship")
        stable = args.get("stable") if isinstance(args.get("stable"), str) else cur["stable"]
        recent = args.get("recent") if isinstance(args.get("recent"), str) else cur["recent"]
        if len(stable) > portraits.STABLE_MAX or len(recent) > portraits.RECENT_MAX:
            raise BadRequest(f"长期最多 {portraits.STABLE_MAX} 字，近期最多 {portraits.RECENT_MAX} 字")
        changed = portraits.put(conn, scope, stable, recent, reason=reason, actor="page")
    return {"scope": scope, "changed": changed}


def keep_one(path, keep: str, ids: list) -> dict:
    """重复的一组：留 keep 这条，组里其他有效的标"已过时"并指向它（原文都留着，能恢复）。"""
    if not isinstance(keep, str) or not keep:
        raise BadRequest("keep 要是留下那条的 ID")
    if not isinstance(ids, list) or not ids or len(ids) > 20 or not all(isinstance(i, str) for i in ids):
        raise BadRequest("ids 要是这一组的 ID")
    with store.transaction(path) as conn:
        kept = find(conn, keep)
        if kept["status"] != "active":
            raise Conflict("要留下的这条已经不是有效状态了，刷新看看")
        done = []
        for key in ids:
            row = find(conn, key)
            if row["id"] == kept["id"] or row["status"] != "active":
                continue
            memories.update(conn, row["id"], {"status": "outdated", "replaced_by": kept["id"]},
                            reason=f"重复，留「{kept['title'][:30]}」", actor=ACTOR)
            memories.link(conn, kept["id"], row["id"], "updates", "重复，留新这条", ACTOR)
            _resolve_dupes(conn, row["id"])
            done.append(row["id"])
    return {"kept": kept["id"], "outdated": done}


def keep_all(path, ids: list, center: str | None = None) -> dict:
    """不是重复，是几件事：互相关联（中心那条和其他每条），这组的重复对都算处理过。"""
    if not isinstance(ids, list) or not 2 <= len(ids) <= 20 or not all(isinstance(i, str) for i in ids):
        raise BadRequest("ids 要是这一组的 ID（至少两条）")
    with store.transaction(path) as conn:
        rows = [find(conn, k) for k in ids]
        hub = find(conn, center) if center else rows[0]
        for row in rows:
            memories.link(conn, hub["id"], row["id"], "related", "记忆页：不是重复，是几件事", ACTOR)
        _resolve_dupes(conn, *(r["id"] for r in rows))
    return {"linked": sorted({r["id"] for r in rows})}


class Retrier:
    """整理失败的段重试：在后台跑（一次模型调用可能要一两分钟），页面每几秒问一次跑完没有。

    同一段同时只跑一个；定时整理正在跑的时候不让重试（免得同一段写两遍）。没配整理模型就不能重试。
    """

    def __init__(self, path, llm, *, embedder=None, names: dict | None = None, kick=None):
        self.path, self.llm, self.embedder, self.names, self.kick = path, llm, embedder, names or {}, kick
        self.running: dict[str, asyncio.Task] = {}
        self.last: dict[str, dict] = {}

    def busy(self) -> set[str]:
        return {k for k, t in self.running.items() if not t.done()}

    def start(self, segment_id: str) -> dict:
        if not self.llm:
            raise Conflict("整理现在停用或没配模型（到「模型」页选），不能重试")
        if not isinstance(segment_id, str) or not segment_id:
            raise BadRequest("id 要是失败那段的 ID")
        if segment_id in self.busy():
            return {"id": segment_id, "status": "running"}
        if scheduler.last(self.path, "organize").get("status") == "running":
            raise Conflict("每天的自动整理正在跑，等它跑完再重试")
        with store.reading(self.path) as conn:
            row = conn.execute("SELECT * FROM organize_segments WHERE id=?", (segment_id,)).fetchone()
            if row is None:
                raise BadRequest("没有这一段")
            if row["status"] != "failed":
                raise Conflict("这一段已经不是失败状态了，刷新看看")
            msgs = segment_messages(conn, row)
        if not msgs:
            raise Conflict("这一段的原话对不上了（可能被重 roll 替换），不能重试")
        seg = organize.Segment(row["session"], msgs)
        self.running[segment_id] = asyncio.get_running_loop().create_task(self._run(seg, segment_id))
        return {"id": segment_id, "status": "running"}

    async def _run(self, seg, segment_id: str) -> None:
        try:
            index = vectors.Index(self.path) if self.embedder is not None else None
            got = await organize.organize(self.path, seg, self.llm, embedder=self.embedder, index=index,
                                          names=self.names, retry=True)
            self.last[segment_id] = {"status": got.status, "events": got.events, "error": got.error}
            if got.events and self.kick:
                self.kick()
        except Exception as exc:          # 写库出错这类：页面上看得到，聊天不受影响
            log.exception("重试整理 %s 出错", segment_id)
            self.last[segment_id] = {"status": "failed", "events": [], "error": type(exc).__name__}


def set_flags(path, key: str, args: dict) -> dict:
    """记忆页上的标记：11-22 精简后只留 favorite 收藏（另一个是「随身」，在随身页）。"""
    if not isinstance(args, dict):
        raise BadRequest("参数要是 JSON 对象")
    from ..write_tools import flag_changes
    with store.transaction(path) as conn:
        row = find(conn, key)
        if row["pinned"]:
            raise Conflict("自我身份入口每轮都带，不能标这些")
        if row["status"] == "superseded":
            raise Conflict("这条 Event 已经被新版替代，不能标")
        changes = flag_changes(row, {k: args[k] for k in ("favorite",) if k in args}, row["body"])
        if not changes:
            raise BadRequest("没有改动")
        labels = {"favorite": ("收藏", "取消收藏")}
        reason = "记忆页：" + "、".join(labels[k][0 if v else 1] for k, v in changes.items())
        memories.update(conn, row["id"], changes, reason=reason, actor=ACTOR, force=True)
    return {"id": row["id"], "changed": sorted(changes)}


def carry_action(path, args: dict) -> dict:
    """记忆页「随身」：她加一条、了结、恢复（和他的 keep_in_mind 同一套，记成记忆页加的）。"""
    from .. import carry
    if not isinstance(args, dict):
        raise BadRequest("参数要是 JSON 对象")
    if args.get("action") not in ("add", "close", "reopen", "update"):
        raise BadRequest("action 只能是 add / close / reopen / update")
    return carry.tool(path, args, actor="page")
