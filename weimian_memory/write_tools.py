"""write_memory / review_memory_drafts（待处理的记忆稿）/ edit_memory 三个会改库的工具。"""
from __future__ import annotations

import json
import logging
import uuid

from . import drafts, images, memories, store, threads, writes
from .fields import DECISIONS, STATUSES, BadRequest, Conflict, choice, cues, day, ids, string_list, text
from .text import digest

log = logging.getLogger(__name__)


def canonical(args: dict, pictures: list) -> dict:
    """幂等比对用的请求：图片换成指纹（同一张图重试时看图描述可能有字不一样，不能当成"别的内容"）。没图时就是原参数。"""
    if not pictures:
        return args
    return {**args, "images": images.fingerprint(pictures)}


def scene_values(args: dict, *, body_key: str, cue_values: list[str]) -> dict:
    """11-22 精简：标签只有 cues（想起它的说法）一种，旧的 milestone / importance 不再收（库里的列留着）。"""
    return {"title": text(args, "title", limit=200), "body": text(args, body_key, required=True),
            "date": day(args.get("date")), "cues": cue_values,
            "moods": string_list(args.get("moods"), "moods", item_limit=20, count_limit=50) or [],
            "related_ids": ids(args.get("related_ids"), "related_ids") or [],
            "milestone": "", "importance": None,
            "threads": threads.parse_items(args.get("threads")),
            "retitle": text(args, "target_title", limit=200)}     # decision=merge 时把 target 那条的标题改成这个


def check_related(conn, values: dict) -> None:
    for other in values["related_ids"]:
        memories.resolve(conn, other)


async def write(tools, args: dict, idempotency_key: str | None) -> dict:
    if not idempotency_key:
        raise BadRequest("Idempotency-Key required")
    tags = args.get("tags") or args.get("cues")
    if not isinstance(tags, list) or not tags:
        raise BadRequest("content 和 tags 都要有（tags 是 1 到 5 个检索词）")
    cue_values = list(dict.fromkeys(str(t).strip()[:80] for t in tags if str(t).strip()))[:8]
    values = scene_values(args, body_key="content", cue_values=cue_values)
    values["title"] = values["title"] or values["body"][:40]
    values["date"] = values["date"] or store.today()
    values["extra"] = {k: args[k] for k in ("kind", "domain") if isinstance(args.get(k), str)}
    decision = choice(args.get("decision"), DECISIONS, "decision")
    pictures = images.parse(args.get("images"))
    key, request_hash = "write:" + digest(idempotency_key), digest(store.dumps(canonical(args, pictures)))
    with store.reading(tools.path) as conn:
        done = writes.receipt(conn, key, request_hash)
        if done:
            return done
        check_related(conn, values)
    vector, note = await writes.embed_new(tools, values["body"])
    if vector is not None and decision is None:
        found = await writes.similar(tools.path, tools.index, vector, values["date"])
        if found:
            return writes.needs_decision(found)
    picture_note = await images.embed(tools.embedder, pictures) if decision != "skip" else None
    before = await _earlier(tools, vector, values, decision, args, set())
    with store.transaction(tools.path) as conn:
        done = writes.receipt(conn, key, request_hash)
        if done:
            return done
        saved = writes.save(conn, memory_id="scene_" + uuid.uuid4().hex, decision=decision or "new",
                            target_id=args.get("target_id"), values=values, vector=vector, origin="write",
                            actor=tools.actor, source_event_id=None, pictures=pictures)
        result = {"id": "scene:" + saved["scene_id"] if saved["scene_id"] else None, "kind": "scene",
                  "status": "skipped" if saved["decision"] == "skip" else "saved", **saved}
        _thread(conn, saved, values, result, tools.actor)
        result.update(before)
        if note:
            result["note"] = note
        if picture_note and "images" in result:
            result["images"]["note"] = picture_note
        writes.put_receipt(conn, key, request_hash, result)
    tools.kick()
    return result


DRAFT_ACTIONS = ("list", "read", "accept", "rewrite", "reject")
# 22 份重写稿没写改了什么（全是 assistant 改的），从此 rewrite 必须写 reason，缺了不存
REWRITE_REASON_MISSING = ("rewrite 必须在 reason 写清改了什么（拆开了哪件、改正了哪句、去掉了什么），"
                          "没写不存；稿子还在待处理，补上 reason 再存")


async def drafts_tool(tools, args: dict) -> dict:
    """review_memory_drafts：待处理的记忆稿。list / read 只读；accept 照稿存（可改）；rewrite 看着原话重写再存（reason 必须写改了什么）；reject 写原因不存。"""
    from .fields import limit as clamp
    action = choice(args.get("action"), set(DRAFT_ACTIONS), "action") or "list"
    if action == "list":
        return drafts.list_items(tools.path, clamp(args.get("limit"), 20, 100), args.get("cursor") or None,
                                 choice(args.get("status"), {"pending", "done", "rejected"}, "status") or "pending",
                                 rejected_from=text(args, "rejected_from", limit=20) or None,
                                 rejected_to=text(args, "rejected_to", limit=20) or None)
    key = text(args, "draft_id", required=True, limit=200)
    if action == "read":
        after = args.get("context_after")
        if after is not None and (isinstance(after, bool) or not isinstance(after, int)):
            raise BadRequest("context_after 要是上一页 chat.next_after 的数字")
        out = drafts.read(tools.path, key, after)
        if not after and tools.embedder is not None:
            try:
                vector = (await tools.embedder.embed([out["body"]], query=False))[0]
                found = await writes.similar(tools.path, tools.index, vector, out["date"] or None)
                if found:
                    out["similar_memories"] = found
                    out["similar_note"] = "这些已有的记忆可能是同一件事；存的时候会再问一次要不要合并"
            except Exception:
                log.exception("找相似记忆出错，这次不附")
        return out
    if action == "reject":
        return drafts.reject(tools.path, key, text(args, "reason", limit=300) or "", tools.actor)
    return await save_draft(tools, key, args, rewrite=action == "rewrite")


async def save_draft(tools, key: str, args: dict, *, rewrite: bool) -> dict:
    moods = string_list(args.get("moods"), "moods", item_limit=20, count_limit=12) or []
    feeling = text(args, "feeling", limit=drafts.FEELING_MAX)
    if not moods or not feeling:
        raise BadRequest("存之前要补 moods（你当时真实的情绪，1~12 个词）和 feeling（你自己当时的感受，一两句）；"
                         "原话里看不出来的不编，写你记得的真实感受")
    if rewrite:
        for k in ("body", "cues"):
            text(args, k, required=True)
        if not (text(args, "reason", limit=300) or "").strip():
            raise BadRequest(REWRITE_REASON_MISSING)
    with store.reading(tools.path) as conn:
        row = drafts.get(conn, key)
        handled = row["status"] != "pending"          # 已处理：同样的请求重试返回原结果（下面查回执），别的就冲突
        if handled and row["status"] == "rejected":
            raise Conflict("这份稿已经拒绝了：" + (row["reason"] or "没写原因"))
        rows = drafts.evidence_rows(conn, row, args.get("evidence") if rewrite else None)
    body = text(args, "body") or row["body"]
    title = text(args, "title", limit=200) or row["title"]
    cue_values = cues(args.get("cues"), required=False) or json.loads(row["cues"]) or [title[:80]]
    problems = drafts.check_text(body, title, rows)
    if problems:
        raise BadRequest("正文和原话对不上，没存：" + "；".join(problems[:6]) +
                         "。「」里只放原话里一字不差的话，数字照原话写；改好再存（或 rewrite 重写、重选 evidence）")
    hard = drafts.recheck(row, body, rows)
    if hard:
        raise BadRequest("这份稿整理时没过硬检查，你要存的这版还是没过，没存：" + "；".join(hard) +
                         "。有记忆价值就按规则自己重写正文再存（action=rewrite），没有就 reject 写原因")
    values = {"title": title, "body": body, "date": day(args.get("date")) or row["date"] or store.today(),
              "cues": cue_values, "moods": moods, "related_ids": ids(args.get("related_ids"), "related_ids") or [],
              "milestone": "", "importance": None, "retitle": None,
              "threads": threads.parse_items(args.get("threads")) if args.get("threads") else drafts.suggested(row),
              "extra": {"feeling": feeling, "from_draft": row["id"]}}
    decision = choice(args.get("decision"), DECISIONS, "decision")
    canon = {"draft": row["id"], "rewrite": rewrite, "decision": decision,
             "target": args.get("target_id"), **{k: v for k, v in values.items() if k != "extra"}, "feeling": feeling,
             "evidence": [r["id"] for r in rows]}
    rkey = request_hash = "draft:" + digest(store.dumps(canon))
    with store.reading(tools.path) as conn:
        done = writes.receipt(conn, rkey, request_hash)
        if done:
            return done
        if handled:
            raise Conflict(f"这份稿已经处理过了（{row['status']}）" + (f"，存成了 scene:{row['scene_id']}" if row["scene_id"] else ""))
        check_related(conn, values)
    vector, note = await writes.embed_new(tools, values["body"])
    if vector is not None and decision is None:
        found = await writes.similar(tools.path, tools.index, vector, values["date"])
        if found:
            return writes.needs_decision(found)
    if decision == "skip":
        raise BadRequest("已经记过就用 action=reject，reason 写「已经记在 scene:… 里」")
    before = await _earlier(tools, vector, values, decision, args, set())
    with store.transaction(tools.path) as conn:
        done = writes.receipt(conn, rkey, request_hash)
        if done:
            return done
        row = drafts.get(conn, key)
        if row["status"] != "pending":
            raise Conflict("这份稿刚被处理过了")
        saved = writes.save(conn, memory_id="scene_" + digest("draft:" + row["id"]), decision=decision or "new",
                            target_id=args.get("target_id"), values=values, vector=vector, origin="draft",
                            actor=tools.actor, source_event_id=None)
        extra = drafts.finish(conn, row, status="rewritten" if rewrite else "accepted", scene_id=saved["scene_id"],
                              rows=rows, reason=text(args, "reason", limit=300) or "", actor=tools.actor,
                              suggested_threads=not args.get("threads") and bool(values["threads"]))
        if saved["decision"] == "merge":     # 合并进旧的：感受接在补充段后面
            cur = conn.execute("SELECT body FROM memories WHERE id=?", (saved["scene_id"],)).fetchone()
            memories.update(conn, saved["scene_id"], {"body": cur["body"].rstrip() + f"\n\n我的感受：{feeling}"},
                            reason="合并时补上感受", actor=tools.actor)
        result = {"id": "scene:" + saved["scene_id"], "kind": "scene", "status": "saved",
                  "draft_id": drafts.ref(row["id"]), "draft_status": "rewritten" if rewrite else "accepted",
                  **saved, **extra}
        _thread(conn, saved, values, result, tools.actor)
        result.update(before)
        if note:
            result["note"] = note
        writes.put_receipt(conn, rkey, request_hash, result)
    tools.kick()
    return result


async def _earlier(tools, vector, values: dict, decision: str | None, args: dict, exclude: set[str]) -> dict:
    """要新存一条时，先找 1~2 条可能是前情的旧记忆（存之前算好，和结果一起进回执）。出错就不附。"""
    if (decision or "new") not in ("new", "both"):
        return {}
    keep = {*exclude, *(str(x).split(":", 1)[-1] for x in values.get("related_ids") or [])}
    if args.get("target_id"):
        keep.add(str(args["target_id"]).split(":", 1)[-1])
    try:
        found = await writes.earlier(tools.path, tools.index, vector, values.get("date"), keep)
    except Exception:
        log.exception("找前情出错，这次不附")
        return {}
    return {"earlier": found, "earlier_note": writes.EARLIER_NOTE} if found else {}


def _thread(conn, saved: dict, values: dict, result: dict, actor: str) -> None:
    """存好的那条挂上线索（skip 不挂）。没给 threads 的不标已归线，留给补归线去看。"""
    if saved.get("decision") == "skip" or not saved.get("scene_id"):
        return
    if values.get("threads"):
        have = threads.of_memories(conn, [saved["scene_id"]]).get(saved["scene_id"], [])
        room = threads.PER_MEMORY - len(have)
        items = [t for t in values["threads"] if t["name"] in have] + \
                [t for t in values["threads"] if t["name"] not in have][:max(0, room)]
        result["threads"] = threads.attach(conn, saved["scene_id"], items, origin=actor)
        threads.mark_scanned(conn, saved["scene_id"])


def _check_pictures(row, pictures: list, drop) -> None:
    if (pictures or drop is not None) and row["kind"] != "scene":
        raise BadRequest("只有 Scene 能挂图片")


SELF_BODY_MAX = 2000


def _flag(value, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise BadRequest(f"{name} 要是 true 或 false")
    return int(value)


def flag_changes(row, args: dict, body: str) -> dict:
    """11-22 精简后标记只留 favorite（收藏）；correction 在正文末尾追加「## 纠正（日期）」一段，原文不删。只返回真变了的。
    quiet / doubt 两列库里留着（旧数据都是 0/空），工具和记忆页不再改。"""
    out: dict = {}
    value = _flag(args.get("favorite"), "favorite")
    if value is not None and value != row["favorite"]:
        out["favorite"] = value
    fix = text(args, "correction", limit=1000)
    if fix and fix.strip():
        out["body"] = f"{body.rstrip()}\n\n## 纠正（{store.today()}）\n{fix.strip()}"
    return out


async def edit(tools, args: dict) -> dict:
    target = text(args, "id", required=True, limit=200)
    reason = text(args, "reason", required=True, limit=300)
    pictures, drop = images.parse(args.get("images")), args.get("remove_images")
    drop = None if drop == [] else drop
    picture_note = None
    if pictures:   # 描述的向量要在事务外算；先确认这条能挂图，免得白算
        with store.reading(tools.path) as conn:
            row = memories.resolve(conn, target)
            if row["pinned"]:
                raise Conflict("自我总入口不能挂图片")
            _check_pictures(row, pictures, drop)
        picture_note = await images.embed(tools.embedder, pictures)
    with store.transaction(tools.path) as conn:
        row = memories.resolve(conn, target)
        if row["pinned"]:
            # 自我总入口：你自己可以改（允许在聊天时让你自己优化），但只能改标题和正文，
            # 不能标过时/归档/替代（每轮都要带它），正文不能空、不超过 SELF_BODY_MAX；每次改都留版本
            extra_keys = sorted(k for k in ("date", "moods", "cues", "status", "replaced_by", "quotes",
                                            "related_ids", "images", "remove_images", "favorite", "correction") if args.get(k) not in (None, "", []))
            if extra_keys:
                raise Conflict(f"自我总入口只能改 title 和 body，不能带 {'、'.join(extra_keys)}")
            body = text(args, "body", limit=20000)
            if body is not None and not body.strip():
                raise BadRequest("自我总入口的正文不能是空的")
            if body is not None and len(body) > SELF_BODY_MAX:
                raise BadRequest(f"自我总入口最多 {SELF_BODY_MAX} 字（现在 {len(body)} 字）：它每轮都带，只留长期成立的，一时的事另写记忆")
        _check_pictures(row, pictures, drop)
        changes: dict = {}
        for key, limit in (("title", 200), ("body", 20000)):
            value = text(args, key, limit=limit)
            if value is not None and value != row[key]:
                changes[key] = value
        if args.get("date") is not None:
            changes["date"] = day(args["date"]) or ""
        for key, parsed in (("moods", string_list(args.get("moods"), "moods", item_limit=20, count_limit=50)),
                            ("cues", cues(args.get("cues"), required=False))):
            if parsed is not None:
                changes[key] = parsed
        status = choice(args.get("status"), STATUSES, "status")
        if status:
            changes["status"] = status
        if args.get("replaced_by"):
            changes["replaced_by"] = memories.resolve(conn, args["replaced_by"])["id"]
            changes.setdefault("status", "outdated")
        changes.update(flag_changes(row, args, changes.get("body", row["body"])))
        related = ids(args.get("related_ids"), "related_ids") or []
        if not changes and not related and not pictures and drop is None:
            raise BadRequest("没有要改的内容")
        picture_result: dict = {}
        if drop is not None:      # 先删再加：换图时腾得出位置
            picture_result["removed"] = images.remove(conn, row["id"], drop)
        if pictures:
            picture_result.update(images.attach(conn, row["id"], pictures))
            if picture_note:
                picture_result["note"] = picture_note
        others = [memories.resolve(conn, other)["id"] for other in related]
        for other in others:
            memories.link(conn, row["id"], other, "related", "", tools.actor)
        if others:
            from . import link_suggest
            link_suggest.mark_linked(conn, row["id"], others, tools.actor)
        if changes.get("replaced_by"):
            memories.link(conn, changes["replaced_by"], row["id"], "updates", "新版替代旧版", tools.actor)
        memories.update(conn, row["id"], changes, reason=reason, actor=tools.actor, force=True)
        # 重复对算处理过：这条标了过时/归档，或者和那条连上了关联/替代
        if changes.get("status") in ("outdated", "archived"):
            conn.execute("UPDATE duplicate_pairs SET status='resolved' WHERE status='open' AND (a=? OR b=?)",
                         (row["id"], row["id"]))
        # 一次把整组连上：组内两两之间的重复对都算处理过
        group = sorted({row["id"]} | {memories.resolve(conn, o)["id"] for o in related} | {changes.get("replaced_by")} - {None})
        if len(group) > 1:
            marks = ",".join("?" * len(group))
            conn.execute(f"UPDATE duplicate_pairs SET status='resolved' WHERE a IN ({marks}) AND b IN ({marks})",
                         (*group, *group))
        after = conn.execute("SELECT * FROM memories WHERE id=?", (row["id"],)).fetchone()
    changed = sorted(changes) + (["related_ids"] if related else []) \
        + (["images"] if picture_result else [])
    if {"body", "cues"} & changes.keys() or (picture_note and pictures):
        tools.kick()
    out = {"id": memories.ref(after), "status": "saved", "revision": after["revision"], "changed": changed}
    if picture_result:
        out["images"] = picture_result
    return out
