"""记忆管理页的本机入口：浏览器打开 http://127.0.0.1:8080/memory/ 即可。

记忆服务的接口都要 Authorization: Bearer <令牌>，浏览器不会自己带，这里代为补上。
只放行 /memory、/memory/* 和 /health；其余路径（比如 /v1/chat/completions）一律 404，
避免「能打开本机 8080 的人」借这个代理调用模型花钱。

和记忆服务用同一个镜像（FastAPI + httpx + uvicorn 都是现成依赖），不需要额外拉镜像。
  uvicorn --app-dir /proxy page_proxy:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import os

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response

UPSTREAM = os.environ.get("MEMORY_URL", "http://memory:8000").rstrip("/")
TOKEN = os.environ.get("WEIMIAN_MEMORY_TOKEN", "").strip()
if len(TOKEN) < 16:
    raise RuntimeError("WEIMIAN_MEMORY_TOKEN 没设置或太短（至少 16 位）")

# 逐跳头不转发；authorization 由代理自己补，不信浏览器传来的
DROP_REQUEST = {"host", "authorization", "connection", "keep-alive", "transfer-encoding", "upgrade", "content-length"}
DROP_RESPONSE = {"connection", "keep-alive", "transfer-encoding", "content-encoding", "content-length"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
client = httpx.AsyncClient(base_url=UPSTREAM, follow_redirects=False, timeout=60)


def allowed(path: str) -> bool:
    return path in ("/health", "/memory") or path.startswith("/memory/")


@app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(path: str, request: Request) -> Response:
    url_path = "/" + path
    if not allowed(url_path):
        return PlainTextResponse("只开放 /memory/ 管理页", status_code=404)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST}
    headers["authorization"] = f"Bearer {TOKEN}"
    # 管理页写操作要求同源：告诉后端浏览器实际访问的地址
    headers["x-weimian-browser-host"] = request.headers.get("host", "")
    upstream = await client.request(
        request.method, url_path, params=request.query_params, headers=headers, content=await request.body(),
    )
    out = {k: v for k, v in upstream.headers.items() if k.lower() not in DROP_RESPONSE}
    return Response(content=upstream.content, status_code=upstream.status_code, headers=out)
