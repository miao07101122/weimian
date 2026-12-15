"""HTTP 入口：Home 只认这几个地址（interfaces.md 第 4 节）。

记忆路径上调模型前后由 MemoryHooks 接：线上（get_app）用 turns.RecallHooks 自动召回；
create_app 不传就是空实现（测试用）。存原话在 archive.py（turns.RecallHooks.after 里调）。
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from dataclasses import replace
from contextlib import asynccontextmanager
from typing import Any, Protocol

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from . import home_archive, images, memories, persona, portraits, scheduler, store, upstream, usage, vectors, voices
from .config import Settings, load_settings, model_services
from .fields import BadRequest, Conflict
from .tools import NAMES, MemoryTools
from .models import Model, load_custom, load_models
from .sessions import CallContext, context_from_headers

log = logging.getLogger(__name__)


class HomeMessage(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,100}$")
    role: str = Field(pattern=r"^(user|assistant)$")
    content: str
    ts: float = Field(ge=0, le=253402300799)


class HomeArchive(BaseModel):
    session: str = Field(min_length=1, max_length=200)
    messages: list[HomeMessage] = Field(max_length=500)


class HomeForget(BaseModel):
    home_ids: list[str] = Field(max_length=500)


class MemoryHooks(Protocol):
    async def before(self, ctx: CallContext, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """召回并注入，返回要发给模型的消息。"""

    async def after(self, ctx: CallContext, messages: list[dict[str, Any]], reply: dict[str, Any]) -> None:
        """回复成功后存原话。"""


class NoMemory:
    async def before(self, ctx, messages):
        return messages

    async def after(self, ctx, messages, reply):
        return None


def error(status: int, message: str, kind: str = "gateway_error") -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": kind}}, status_code=status)


def create_app(settings: Settings | None = None, *, models: dict[str, Model] | None = None,
               transport: httpx.AsyncBaseTransport | None = None, memory: MemoryHooks | None = None,
               tools: MemoryTools | None = None, fill_every: float = 60, jobs: list | None = None,
               organizer=None, names: dict | None = None, self_context: bool = False) -> FastAPI:
    """organizer：整理用的模型（记忆页"重试整理失败的段"用，没有就不能重试）；names：页面上显示的名字，不给就读环境变量。"""
    settings = settings or load_settings()
    models = load_models(settings.models_file) if models is None else models
    load_custom(settings.models_file, models)          # 记忆页「模型」里自己加的
    memory = memory or NoMemory()
    usage.init(settings.database)
    store.init(settings.database)
    tools = tools or MemoryTools(settings.database, *model_services())

    async def fill_loop():
        """定时补算排队的向量；失败只记日志，状态在 /health 能看到。"""
        while True:
            await asyncio.sleep(fill_every)
            try:
                await vectors.fill_pending(settings.database, tools.embedder)
            except Exception:
                log.exception("补算向量出错")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        filler = asyncio.create_task(fill_loop()) if tools.embedder is not None and fill_every else None
        timer = asyncio.create_task(scheduler.loop(settings.database, jobs)) if jobs else None
        async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
            app.state.client = client
            try:
                yield
            finally:
                for task in (filler, timer):
                    if task:
                        task.cancel()

    app = FastAPI(title="未眠记忆", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    expected = f"Bearer {settings.api_token}".encode()

    def authorized(request: Request) -> bool:
        return hmac.compare_digest(request.headers.get("authorization", "").encode(), expected)

    @app.post("/weimian/raw/home")
    async def archive_home(payload: HomeArchive, request: Request):
        if not authorized(request):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        count = await asyncio.to_thread(home_archive.record, settings.database, payload.session,
                                        [item.model_dump() for item in payload.messages])
        return {"archived": count}

    @app.post("/weimian/raw/forget")
    async def forget_home(payload: HomeForget, request: Request):
        if not authorized(request):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        return await asyncio.to_thread(home_archive.forget, settings.database, payload.home_ids)

    @app.get("/health")
    async def health():
        with store.reading(settings.database) as conn:
            pending, failing, error = conn.execute(
                "SELECT count(*), sum(attempts>0), max(last_error) FROM vector_pending").fetchone()
        out = {"status": "ok", "models": len(models), "vectors_pending": pending,
               "embedding": "on" if tools.embedder else "off", "rerank": "on" if tools.reranker else "off"}
        if failing:
            out["vectors_failing"] = {"count": failing, "last_error": (error or "")[:80]}
        with store.reading(settings.database) as conn:
            waiting, image_error = conn.execute(
                "SELECT count(*), max(vector_error) FROM memory_images WHERE vector IS NULL").fetchone()
        if waiting:   # 图片描述还没向量：自动召回认不出这几张图
            out["images_vectors_pending"] = {"count": waiting, "last_error": (image_error or "")[:80]}
        if hasattr(memory, "health"):
            out.update(memory.health())
        with store.reading(settings.database) as conn:
            failed = conn.execute("SELECT count(*) FROM organize_segments WHERE status='failed'").fetchone()[0]
        out["jobs"] = {j.name: {k: v for k, v in scheduler.last(settings.database, j.name).items()
                                if k in ("day", "status", "error", "result")} for j in jobs or []}
        if failed:
            out["organize_failed_segments"] = failed
        return out

    @app.get("/weimian/voice/{message_id}")
    async def inner_voice(message_id: str, request: Request):
        """前端消息上的爱心：按消息 id 取这一轮的心声；还没评估完或被重 roll 掉了就是 404。"""
        if not authorized(request):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        voices.init(settings.database)
        found = await asyncio.to_thread(voices.get, settings.database, message_id[:100])
        if found is None:
            return JSONResponse({"detail": "没有这条心声"}, status_code=404)
        return found

    @app.post("/weimian/tools/{name}")
    async def memory_tool(name: str, request: Request):
        if not authorized(request):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        if name not in NAMES:
            return JSONResponse({"detail": "Unknown memory tool"}, status_code=404)
        try:
            args = await request.json()
        except ValueError:
            return JSONResponse({"detail": "请求体不是 JSON"}, status_code=400)
        try:
            result = await tools.call(name, args, idempotency_key=request.headers.get("idempotency-key"))
        except BadRequest as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        except Conflict as exc:
            return JSONResponse({"detail": str(exc)}, status_code=409)
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "isError": False}

    @app.get("/memory/api/images/{memory_id}/{ordinal}")
    async def memory_image(memory_id: str, ordinal: int, request: Request):
        """记忆页看缩略图（Home 的 /memory/… 转发时会带 Bearer）。不给模型用。"""
        if not authorized(request):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        with store.reading(settings.database) as conn:
            try:
                row = memories.resolve(conn, memory_id)
            except BadRequest:
                row = None
            found = images.thumbnail(conn, row["id"], ordinal) if row is not None else None
        if found is None:
            return JSONResponse({"detail": "没有这张图"}, status_code=404)
        etag = f'"{found["sha256"][:32]}"'
        headers = {"ETag": etag, "Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(found["data"], media_type=found["mime"], headers=headers)

    @app.get("/v1/models")
    async def list_models(request: Request):
        if not authorized(request):
            return error(401, "未授权", "auth_error")
        return {"object": "list", "data": [{"id": name, "object": "model", "owned_by": "weimian"} for name in models]}

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        if not authorized(request):
            return error(401, "未授权", "auth_error")
        try:
            payload = await request.json()
        except ValueError:
            return error(400, "请求体不是 JSON", "invalid_request_error")
        if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list) or not payload["messages"]:
            return error(400, "messages 必须是非空数组", "invalid_request_error")
        if payload.get("stream"):
            return error(400, "暂不支持 stream=true", "invalid_request_error")
        model = models.get(str(payload.get("model") or ""))
        if model is None:
            return error(404, f"没有这个模型：{payload.get('model')}", "invalid_request_error")
        ctx = context_from_headers(request.headers.get("x-weimian-session-id"),
                                   request.headers.get("x-weimian-internal-caller"))
        if request.headers.get("x-weimian-archive") == "home-commit":
            ctx = replace(ctx, home_archive=True)
        messages = payload["messages"]
        if ctx.memory:
            messages = await memory.before(ctx, messages)
            if self_context:
                try:      # 自我总入口 + 三份认知（portraits.py），出错这轮不带，聊天照常
                    messages = await asyncio.to_thread(portraits.add_to_messages, settings.database, messages, names or {})
                except Exception:
                    log.exception("带自我认知出错 session=%s", ctx.session)
        started = time.monotonic()
        status, result = 200, None
        try:
            result = await run_unless_disconnected(request, upstream.complete(
                request.app.state.client, model, {**payload, "messages": messages},
                default_max_tokens=settings.anthropic_max_tokens))
        except upstream.UpstreamError as exc:
            status = exc.status
            log.warning("上游失败 model=%s purpose=%s: %s", model.name, ctx.purpose, exc.message)
            return error(exc.status, exc.message, "upstream_error")
        except ClientGone:
            status = 499
            log.warning("Home 已断开，取消上游 model=%s purpose=%s session=%s", model.name, ctx.purpose, ctx.session)
            return error(499, "Home 已断开，已取消上游请求", "client_disconnected")
        finally:
            usage.record(settings.database, purpose=ctx.purpose, session=ctx.session, model=model.name,
                         host=model.host, usage=result.usage if result else None,
                         ms=int((time.monotonic() - started) * 1000), status=status)
        message_id = (request.headers.get("x-weimian-message-id") or "").strip()[:100]
        if ctx.memory and message_id:                      # 心声：记下这条消息对应哪个窗口、哪一句话（重 roll 会清掉旧心声）
            try:
                await asyncio.to_thread(voices.link, settings.database, message_id, ctx.session,
                                        persona.last_turn_key(payload["messages"]))
            except Exception:
                log.warning("记心声对应失败 session=%s", ctx.session, exc_info=True)
        if ctx.memory:
            try:
                await memory.after(ctx, payload["messages"], result.body["choices"][0]["message"])
            except Exception:  # 存原话失败不能让这条回复丢掉
                log.exception("存原话失败 session=%s", ctx.session)
        return result.body

    from .web import mount as mount_memory_page      # 记忆页 /memory/… 和用量 /weimian/usage（web/）
    mount_memory_page(app, settings, tools, organizer=organizer, names=names, models=models,
        recaller=memory if hasattr(memory, "policy") else None)
    return app


def get_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    import dataclasses
    import os
    from pathlib import Path
    from .recall import Policy
    from .turns import RecallHooks, load_routes
    from . import llm
    settings = load_settings()
    models = load_models(settings.models_file)
    tools = MemoryTools(settings.database, *model_services())
    routes, note = load_routes(Path(os.environ.get("WEIMIAN_MEMORY_ROUTES", str(settings.data_dir / "routes.json"))), tools.embedder)
    policy = dataclasses.replace(Policy(), floor_all=routes is None)   # 有例句文件时闲聊由例句挡，见 recall.py 第 2、3 点
    names = {"ai_name": os.environ.get("WEIMIAN_AI_NAME", ""), "user_name": os.environ.get("WEIMIAN_USER_NAME", "")}
    from . import persona, portraits
    store.init(settings.database)
    legacy_portrait = Path(os.environ.get("WEIMIAN_LEGACY_PORTRAIT", str(settings.data_dir / "portrait_state.json")))
    if legacy_portrait.exists():                          # 三份认知的起点（旧画像），已有内容不覆盖
        try:
            portraits.seed_from_legacy(settings.database, legacy_portrait)
        except Exception:
            log.exception("导入旧画像失败")
    persona.init(settings.database)
    from . import task_models
    load_custom(settings.models_file, models)       # 自己加的模型也能选（create_app 里再并一次不会重复）
    choices = task_models.path_for(settings.models_file)

    def switchable(task):                       # 记忆页「模型」里能切换、能停用；停用时为假，各处不调模型
        return portraits.AnchoredLLM(task_models.TaskLLM(task, settings.database, models, choices), settings.database, names)
    retreat_llm = task_models.TaskLLM("anti_retreat", settings.database, models, choices)
    from .carry import CarryFeature             # 随身的事（便利贴/挂念/说到做到）每轮带给他，不调模型
    features: list = [CarryFeature(settings.database),
                      persona.AntiRetreatFeature(settings.database, retreat_llm, **names)]
    hooks = RecallHooks(settings.database, tools, policy, routes=routes, routes_note=note, names=names,
                        features=features)
    # 整理 Event：要配 WEIMIAN_MODEL_ORGANIZE（或 _BACKGROUND）和主私聊会话 WEIMIAN_MAIN_SESSIONS（逗号分隔）
    sessions = [x.strip() for x in os.environ.get("WEIMIAN_MAIN_SESSIONS", "").split(",") if x.strip()]
    # 脱水不带自我总入口：只照规则和原话记事，不被他的自我认知带偏
    organizer = task_models.TaskLLM("organize", settings.database, models, choices)
    jobs = [scheduler.organize_job(settings.database, organizer, sessions, embedder=tools.embedder, names=names,
                                   lookback_days=int(os.environ.get("WEIMIAN_ORGANIZE_LOOKBACK_DAYS", "3")))] \
        if sessions else []
    if sessions:
        from . import said
        locator = task_models.TaskLLM("scene_evidence", settings.database, models, choices)
        jobs.append(scheduler.Job("scene_evidence", 0, lambda: said.backfill(settings.database, locator, sessions), hourly=True))
    # 旧记忆自动补归线默认不开（11-11 起出来一堆乱的），要明确设 WEIMIAN_MODEL_THREADS 才跑
    threader = llm.for_task("threads", settings.database, models,
                            {"WEIMIAN_MODEL_THREADS": os.environ.get("WEIMIAN_MODEL_THREADS", "")}) \
        if os.environ.get("WEIMIAN_MODEL_THREADS", "").strip() else None
    if threader:   # 旧记忆补归线：每小时跑几批，做完就只剩查一下"还有没有"
        from . import threads

        async def thread_backfill() -> dict:
            if threads.backfill_left(settings.database) == 0:
                return {"status": "done"}
            return await threads.backfill(settings.database, threader, names=names,
                                          batches=int(os.environ.get("WEIMIAN_THREAD_BATCHES", "6")))
        jobs.append(scheduler.Job("thread_backfill", 0, thread_backfill, hourly=True))
    async def link_scan() -> dict:          # 系统提议关联：只比库里已有的向量，不调模型；每天一次
        from . import link_suggest
        return await asyncio.to_thread(link_suggest.scan, settings.database)
    from . import duplicates as dup_scan     # 现有重复：每天扫一次，不调模型；排在关联提议前
    jobs.append(dup_scan.job(settings.database))
    jobs.append(scheduler.Job("link_suggest", 6, link_scan))
    from . import backup
    backup_cfg = backup.Config.from_env(settings.data_dir)
    if backup_cfg.auto:                 # 库备份：每天一次，留最近 N 份（WEIMIAN_BACKUP_*）
        jobs.append(backup.job(settings.database, backup_cfg))
    reflector = task_models.TaskLLM("reflect", settings.database, models, choices)

    async def reflect_job() -> dict:      # 回头想一遍：默认停用，页面上选了模型才跑；北京时间 6 点后每天一次
        from . import reflect
        return await reflect.run(settings.database, reflector, tools.index, names=names)
    jobs.append(scheduler.Job("reflect", 6, reflect_job))
    painter = switchable("portrait")
    if True:      # 三份认知：每天整理跑完以后（北京时间 5 点后）更新一次；页面上停用就不跑
        async def portrait_update() -> dict:
            if not painter:
                return {"status": "off"}
            return await portraits.update(settings.database, painter, names)
        jobs.append(scheduler.Job("portrait", 5, portrait_update))
    return create_app(settings, models=models, tools=tools, memory=hooks, jobs=jobs, organizer=organizer, names=names,
                      self_context=os.environ.get("WEIMIAN_SELF_CONTEXT", "1") != "0")

from .disconnect import ClientGone, run_unless_disconnected  # noqa: E402  修复2：Home 断开取消上游
