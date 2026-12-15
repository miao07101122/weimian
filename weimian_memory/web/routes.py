"""路由：/memory/…（页面 + JSON）和 /weimian/usage。create_app 里调 mount(app, …)。"""
from __future__ import annotations

import asyncio
import hmac
import logging
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from ..fields import BadRequest, Conflict
from .. import store, task_models
from ..models import add_custom, remove_custom
from . import actions, data, model_admin, pages, pages_more, recall_view, usage, views
from .render import Names

log = logging.getLogger(__name__)
ASSETS = Path(__file__).parent / "assets"
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


def mount(app: FastAPI, settings, tools, *, organizer=None, names: dict | None = None,
   models: dict | None = None, recaller=None) -> None:
    """recaller：自动召回的钩子（turns.RecallHooks），「召回」页的模拟用它的门槛和冷却；没有就只能看记录。"""
    path = settings.database
    models = {} if models is None else models
    expected = f"Bearer {settings.api_token}".encode()
    who = Names(names.get("ai_name") or "AI", names.get("user_name") or "她") if names else Names.from_env()
    retrier = actions.Retrier(path, organizer, embedder=tools.embedder, kick=tools.kick,
                              names={"ai_name": who.ai, "user_name": who.user})
    app.state.memory_page_retrier = retrier

    def auth(request: Request) -> None:
        if not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected):
            raise HTTPException(401, "Authentication required")

    def same_origin(request: Request) -> None:
        """写请求：要 JSON；带 Origin 就要和浏览器地址同源（Home 转发时给 X-Weimian-Browser-Host）。"""
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(403, "Same-origin JSON required")
        origin = request.headers.get("origin")
        if origin:
            host = request.headers.get("x-weimian-browser-host") or request.headers.get("host", "")
            if urlparse(origin).netloc != host:
                raise HTTPException(403, "Same-origin JSON required")

    open_router = APIRouter()
    router = APIRouter(dependencies=[Depends(auth)])

    @open_router.get("/memory")
    @open_router.get("/memory/dashboard")
    @open_router.get("/memory/dashboard/")
    async def old_address():
        return RedirectResponse("/memory/", status_code=307)

    @router.get("/weimian/usage")
    async def usage_summary(day: str = ""):
        day = day or usage.today()
        if not usage.valid_day(day):
            raise HTTPException(400, "day must be YYYY-MM-DD")
        return await asyncio.to_thread(usage.summarize, path, day)

    # ---------- JSON ----------

    async def api(fn, *args, after=None, **kw):
        """fn 在线程里跑（读写 SQLite）；after 回到事件循环里跑（比如开后台补算向量）。"""
        try:
            result = await asyncio.to_thread(fn, *args, **kw)
        except data.NotFound as exc:
            return JSONResponse({"detail": str(exc)}, status_code=404, headers=HEADERS)
        except BadRequest as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400, headers=HEADERS)
        except Conflict as exc:
            return JSONResponse({"detail": str(exc)}, status_code=409, headers=HEADERS)
        if after:
            after(result)
        return JSONResponse(result, headers=HEADERS)

    async def body_of(request: Request):
        try:
            value = await request.json()
        except ValueError:
            raise HTTPException(400, "请求体不是 JSON") from None
        if not isinstance(value, dict):
            raise HTTPException(400, "参数要是 JSON 对象")
        return value

    def kicked(result: dict) -> None:
        if result.pop("reindex", False):
            tools.kick()           # 正文/说法改了：后台补算向量（要在事件循环里开）

    @router.get("/memory/api/overview")
    async def api_overview():
        return await api(data.overview, path)

    @router.get("/memory/api/memories")
    async def api_memories(q: str = "", kind: str = "", status: str = "active", mood: str = "", cursor: str = "",
                           limit: int = 20, fav: str = ""):
        return await api(data.list_memories, path, q=q, kind=kind, status=status, mood=mood, cursor=cursor or None,
                         limit=max(1, min(50, limit)), fav=fav == "1")

    @router.get("/memory/api/memories/{key}")
    async def api_memory(key: str):
        return await api(data.detail, path, key)

    @router.get("/memory/api/memories/{key}/history")
    async def api_history(key: str):
        return await api(data.history, path, key)

    @router.post("/memory/api/memories/{key}/edit", dependencies=[Depends(same_origin)])
    async def api_edit(key: str, request: Request):
        args = await body_of(request)
        return await api(actions.edit, path, key, args, after=kicked)

    @router.post("/memory/api/memories/{key}/flags", dependencies=[Depends(same_origin)])
    async def api_flags(key: str, request: Request):
        args = await body_of(request)
        return await api(actions.set_flags, path, key, args)

    @router.get("/memory/api/carry")
    async def api_carry(status: str = "open"):
        from .. import carry
        return await api(carry.tool, path, {"action": "list", "status": status}, actor="page")

    @router.post("/memory/api/carry", dependencies=[Depends(same_origin)])
    async def api_carry_action(request: Request):
        args = await body_of(request)
        return await api(actions.carry_action, path, args)

    @router.get("/memory/carry")
    async def carry_page():
        from .. import carry
        return await html(lambda ctx: pages_more.carry_page(
            ctx, carry.tool(path, {"action": "list"}, actor="page"),
            carry.tool(path, {"action": "list", "status": "closed"}, actor="page")))

    @router.post("/memory/api/memories/{key}/status", dependencies=[Depends(same_origin)])
    async def api_status(key: str, request: Request):
        args = await body_of(request)
        return await api(actions.set_status, path, key, args)

    @router.get("/memory/api/timeline")
    async def api_timeline(month: str = "", kind: str = ""):
        return await api(views.timeline, path, month or None, kind)

    @router.get("/memory/api/threads")
    async def api_threads(name: str = ""):
        return await api(views.threads_view, path, name)

    @router.get("/memory/api/drafts")
    async def api_drafts(tab: str = "pending", offset: int = 0):
        return await api(views.drafts_view, path, tab, max(0, offset))

    @router.post("/memory/api/drafts/{key}", dependencies=[Depends(same_origin)])
    async def api_draft(key: str, request: Request):
        args = await body_of(request)
        return await api(actions.draft_action, path, key, args)

    @router.get("/memory/api/organize")
    async def api_organize():
        return await api(views.organize_view, path, retrier.busy())

    @router.post("/memory/api/organize/retry", dependencies=[Depends(same_origin)])
    async def api_retry(request: Request):
        args = await body_of(request)
        try:
            return JSONResponse(retrier.start(args.get("id")), status_code=202, headers=HEADERS)
        except BadRequest as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400, headers=HEADERS)
        except Conflict as exc:
            return JSONResponse({"detail": str(exc)}, status_code=409, headers=HEADERS)

    @router.get("/memory/api/duplicates")
    async def api_duplicates():
        return await api(views.duplicate_groups, path)

    @router.post("/memory/api/duplicates/keep", dependencies=[Depends(same_origin)])
    async def api_keep(request: Request):
        args = await body_of(request)
        return await api(actions.keep_one, path, args.get("keep"), args.get("ids"))

    @router.post("/memory/api/duplicates/separate", dependencies=[Depends(same_origin)])
    async def api_separate(request: Request):
        args = await body_of(request)
        return await api(actions.keep_all, path, args.get("ids"), args.get("center"))

    @router.post("/memory/api/links", dependencies=[Depends(same_origin)])
    async def api_links(request: Request):
        from .. import link_suggest
        args = await body_of(request)
        return await api(link_suggest.decide, path, str(args.get("a") or ""), str(args.get("b") or ""),
                         link=args.get("link") is True)

    @router.get("/memory/backup")
    async def backup_page():
        def counts():
            with store.reading(path) as conn:
                return {"total": conn.execute("SELECT count(*) FROM memories WHERE kind='scene'").fetchone()[0]}
        return await html(lambda ctx: pages_more.backup_page(ctx, counts()))

    @router.get("/memory/api/export")
    async def api_export():
        from .. import export
        import json as _json
        got = await asyncio.to_thread(export.dump, path)
        name = f"weimian-memory-{got['exported_at'][:10]}.json"
        return Response(_json.dumps(got, ensure_ascii=False), media_type="application/json",
                        headers={**HEADERS, "Content-Disposition": f'attachment; filename="{name}"'})

    @router.post("/memory/api/import", dependencies=[Depends(same_origin)])
    async def api_import(request: Request):
        from .. import export
        args = await body_of(request)
        return await api(export.load, path, args.get("data"), dry_run=args.get("dry_run") is not False,
                         after=lambda r: tools.kick() if r.get("imported") else None)

    from .. import backup as _backup
    backup_cfg = _backup.Config.from_env(settings.data_dir)

    @router.get("/memory/backups")
    async def backups_page():
        return await html(lambda ctx: pages_more.backups_page(ctx, _backup.listing(backup_cfg), backup_cfg))

    @router.post("/memory/api/backups", dependencies=[Depends(same_origin)])
    async def api_backup_now():
        return await api(_backup.make, path, backup_cfg, "manual")

    @router.post("/memory/api/backups/restore", dependencies=[Depends(same_origin)])
    async def api_backup_restore(request: Request):
        args = await body_of(request)
        return await api(_backup.restore, path, backup_cfg, args.get("name"), str(args.get("confirm") or ""))

    @router.get("/memory/growth")
    async def growth_page():
        from .. import growth
        return await html(lambda ctx: pages_more.growth_page(ctx, growth.months(path, limit=36)))

    @router.get("/memory/reflect")
    async def reflect_page():
        from .. import reflect
        return await html(lambda ctx: pages_more.reflect_page(ctx, reflect.listing(path)))

    @router.post("/memory/api/reflect/undo", dependencies=[Depends(same_origin)])
    async def api_reflect_undo(request: Request):
        from .. import reflect
        args = await body_of(request)
        return await api(reflect.undo, path, args.get("id"))

    @router.get("/memory/api/unused")
    async def api_unused(cursor: str = ""):
        return await api(views.unused, path, cursor or None)
    # ---------- 页面 ----------

    async def html(build):
        """build(ctx) 在线程里读库、拼 HTML；找不到 404、参数不对 400，都给一页能看的。"""
        def run():
            ctx = pages.Ctx(who, data.badges(path))
            try:
                return 200, build(ctx)
            except data.NotFound as exc:
                return 404, pages.not_found(ctx, str(exc))
            except BadRequest as exc:
                return 400, pages.not_found(ctx, str(exc))
        status, text = await asyncio.to_thread(run)
        return HTMLResponse(text, status_code=status, headers=HEADERS)

    @router.get("/memory/")
    async def index_page(q: str = "", kind: str = "", status: str = "active", mood: str = "", cursor: str = "",
                         fav: str = ""):
        return await html(lambda ctx: pages.index(
            ctx, data.overview(path), data.list_memories(path, q=q, kind=kind, status=status, mood=mood,
                                                         cursor=cursor or None, fav=fav == "1"),
            q=q, kind=kind, status=status or "active", mood=mood, cursor=cursor or None, fav=fav == "1"))

    @router.get("/memory/m/{key}")
    async def memory_page(key: str):
        return await html(lambda ctx: pages.detail(ctx, data.detail(path, key)))

    @router.get("/memory/m/{key}/edit")
    async def edit_page(key: str):
        return await html(lambda ctx: pages.edit(ctx, data.detail(path, key)))

    @router.get("/memory/m/{key}/history")
    async def history_page(key: str):
        return await html(lambda ctx: pages.history(ctx, data.history(path, key)))

    @router.get("/memory/timeline")
    async def timeline_page(month: str = "", kind: str = ""):
        return await html(lambda ctx: pages_more.timeline(ctx, views.timeline(path, month or None, kind)))

    @router.get("/memory/api/portraits")
    async def api_portraits():
        return await api(views.portraits_view, path, {"ai_name": who.ai, "user_name": who.user})

    @router.post("/memory/api/portraits/{scope}", dependencies=[Depends(same_origin)])
    async def api_edit_portrait(scope: str, request: Request):
        args = await body_of(request)
        return await api(actions.edit_portrait, path, scope, args)

    @router.get("/memory/portraits")
    async def portraits_page():
        return await html(lambda ctx: pages_more.portraits_page(ctx, views.portraits_view(
            path, {"ai_name": who.ai, "user_name": who.user})))

    @router.get("/memory/threads")
    async def threads_page(name: str = ""):
        return await html(lambda ctx: pages_more.threads_page(ctx, views.threads_view(path, name)))

    @router.get("/memory/drafts")
    async def drafts_page(tab: str = "pending", offset: int = 0):
        return await html(lambda ctx: pages_more.drafts_page(ctx, views.drafts_view(path, tab, max(0, offset))))

    @router.get("/memory/mailbox")
    async def mailbox_page():          # 旧书签：沉淀改成了待处理
        from fastapi.responses import RedirectResponse
        return RedirectResponse("/memory/drafts", status_code=307)

    @router.get("/memory/organize")
    async def organize_page():
        busy = retrier.busy()
        return await html(lambda ctx: pages_more.organize(ctx, views.organize_view(path, busy),
                                                          configured=bool(organizer)))

    @router.get("/memory/duplicates")
    async def duplicates_page():
        return await html(lambda ctx: pages_more.duplicates(ctx, views.duplicate_groups(path)))

    @router.get("/memory/unused")
    async def unused_page(cursor: str = ""):
        return await html(lambda ctx: pages_more.unused(ctx, views.unused(path, cursor or None)))

    # ---------- 召回：每轮带了什么 + 模拟 ----------

    def recall_threshold() -> float:
        from ..recall import Policy
        return (recaller.policy if recaller is not None else Policy()).threshold

    def recall_ready() -> bool:
        return recaller is not None and tools.embedder is not None and tools.reranker is not None

    @router.get("/memory/api/recall")
    async def api_recall(session: str = "", only: str = "", before: int | None = None):
        return await api(recall_view.log, path, threshold=recall_threshold(), session=session, only=only, before=before)

    @router.post("/memory/api/recall/simulate", dependencies=[Depends(same_origin)])
    async def api_recall_simulate(request: Request):
        """拿一句话走一遍真实的召回（同样的门槛、主聊天现在的冷却），不记录、不算被想起。"""
        import os
        from ..recall import Outcome, clean, recall as run_recall
        from ..rerank import RerankError
        from ..vectors import EmbeddingError
        args = await body_of(request)
        query = clean(str(args.get("query") or "")).strip()[:2000]
        if not query:
            return JSONResponse({"detail": "先写一句话"}, status_code=400, headers=HEADERS)
        if not recall_ready():
            return JSONResponse({"detail": "召回没开（向量或重排模型没配好）"}, status_code=409, headers=HEADERS)
        mains = [s.strip() for s in os.environ.get("WEIMIAN_MAIN_SESSIONS", "").split(",") if s.strip()]
        session = str(args.get("session") or (mains[0] if mains else ""))
        cooldown = await asyncio.to_thread(recaller.recent, session, "") if session else set()
        try:
            outcome = await asyncio.wait_for(
                run_recall(path, tools.index, tools.embedder, tools.reranker, query, cooldown, recaller.policy, recaller.routes,
                    recaller.names), recaller.policy.deadline)
        except asyncio.TimeoutError:
            outcome = Outcome("error", detail={"error": f"超过 {recaller.policy.deadline:g} 秒"})
        except (EmbeddingError, RerankError) as exc:
            outcome = Outcome("error", detail={"error": str(exc)})
        result = await asyncio.to_thread(recall_view.simulated, path, query, outcome, recaller.policy.threshold,
            views.session_name(session) if session else "空白窗口")
        result["html"] = recall_view.simulated_html(result)
        return JSONResponse(result, headers=HEADERS)

    @router.get("/memory/recall")
    async def recall_page(session: str = "", only: str = "", before: int | None = None):
        ready = recall_ready()
        return await html(lambda ctx: recall_view.page_html(
            ctx, recall_view.log(path, threshold=recall_threshold(), session=session, only=only, before=before),
            ready=ready))

    assets = {name: (ASSETS / name).read_bytes() for name in ("page.css", "page.js")}

    # ---------- 模型：自己加地址、key、模型 ----------

    choices = task_models.path_for(settings.models_file)

    def models_view() -> dict:
        return {"models": [{"name": m.name, "host": m.host, "model": m.model, "protocol": m.protocol,
                            "cache": m.prompt_cache == "explicit", "custom": m.custom} for m in models.values()]}

    @router.get("/memory/api/models")
    async def api_models():
        return JSONResponse(models_view(), headers=HEADERS)

    @router.post("/memory/api/models/fetch", dependencies=[Depends(same_origin)])
    async def api_models_fetch(request: Request):
        args = await body_of(request)
        try:
            names = await model_admin.fetch_names(request.app.state.client, str(args.get("base_url") or ""),
                                                  str(args.get("api_key") or ""))
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400, headers=HEADERS)
        return JSONResponse({"names": names, "have": [n for n in names if n in models]}, headers=HEADERS)

    @router.post("/memory/api/models/add", dependencies=[Depends(same_origin)])
    async def api_models_add(request: Request):
        args = await body_of(request)
        names = args.get("names")
        if not isinstance(names, list) or not names or len(names) > 30 or not all(isinstance(n, str) for n in names):
            return JSONResponse({"detail": "至少选一个模型（一次最多 30 个）"}, status_code=400, headers=HEADERS)
        try:
            added = await asyncio.to_thread(
                add_custom, settings.models_file, models, base_url=str(args.get("base_url") or ""),
                api_key=str(args.get("api_key") or ""), protocol=str(args.get("protocol") or "openai"), names=names,
                alias=str(args.get("alias") or ""))
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400, headers=HEADERS)
        return JSONResponse({"added": added}, headers=HEADERS)

    @router.post("/memory/api/models/remove", dependencies=[Depends(same_origin)])
    async def api_models_remove(request: Request):
        args = await body_of(request)
        name = str(args.get("name") or "").strip()
        if not name:
            return JSONResponse({"detail": "没有这个模型，刷新看看"}, status_code=400, headers=HEADERS)
        in_use = task_models.users(choices, models, name)
        if in_use:
            return JSONResponse({"detail": f"「{'、'.join(in_use)}」正在用它，先在上面换成别的再删"},
                                status_code=409, headers=HEADERS)
        ok = await asyncio.to_thread(remove_custom, settings.models_file, models, name)
        if not ok:
            return JSONResponse({"detail": "没有这个模型，刷新看看"}, status_code=400, headers=HEADERS)
        return JSONResponse({"removed": True}, headers=HEADERS)

    @router.post("/memory/api/models/tasks", dependencies=[Depends(same_origin)])
    async def api_models_tasks(request: Request):
        args = await body_of(request)
        try:
            saved = await asyncio.to_thread(task_models.save, choices, models, args)
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400, headers=HEADERS)
        return JSONResponse({"saved": saved}, headers=HEADERS)

    @router.get("/memory/models")
    async def models_page():
        return await html(lambda ctx: pages_more.models_page(
            ctx, {**models_view(), "tasks": task_models.view(choices, models)}))

    @router.get("/memory/assets/{name}")
    async def asset(name: str):
        if name not in assets:
            raise HTTPException(404, "Not found")
        kind = "text/css" if name.endswith(".css") else "text/javascript"
        return Response(assets[name], media_type=kind + "; charset=utf-8",
                        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})

    app.include_router(open_router)
    app.include_router(router)
