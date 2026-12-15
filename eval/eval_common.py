"""评测脚本共用：评测缓存（重排分数、模型回复）、名字、重排服务、闲聊误召回判断。

只依赖本仓库和环境变量，不绑定任何服务商：
- 重排服务走 weimian_memory.config.model_services()（WEIMIAN_RERANK_* / WEIMIAN_EMBED_*），和线上同一个 HttpReranker。
- 名字走 WEIMIAN_AI_NAME / WEIMIAN_USER_NAME（重排时把"你的/我的"换成名字，和线上一致）。
- 缓存在 eval/cache_private/cache.sqlite3（不进 git），只存哈希后的 key 和分数/回复，不存密钥。
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from weimian_memory.config import model_services  # noqa: E402

CACHE = HERE / "cache_private" / "cache.sqlite3"


@lru_cache(maxsize=1)
def cache_db() -> sqlite3.Connection:
    """评测缓存（第一次用时建表）。"""
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE)
    conn.execute("CREATE TABLE IF NOT EXISTS score (k TEXT PRIMARY KEY, v REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS llm (k TEXT PRIMARY KEY, v TEXT)")
    conn.commit()
    return conn


def key(*parts: str) -> str:
    """缓存 key：各部分用 \\0 连起来取 sha256（模型名要放进去，换模型不会串）。"""
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def score_get(k: str) -> float | None:
    row = cache_db().execute("SELECT v FROM score WHERE k=?", (k,)).fetchone()
    return None if row is None else float(row[0])


def score_put(k: str, v: float) -> None:
    cache_db().execute("INSERT OR REPLACE INTO score VALUES (?,?)", (k, float(v)))


def llm_get(k: str) -> str | None:
    row = cache_db().execute("SELECT v FROM llm WHERE k=?", (k,)).fetchone()
    return None if row is None else row[0]


def llm_put(k: str, text: str) -> None:
    cache_db().execute("INSERT OR REPLACE INTO llm VALUES (?,?)", (k, text))
    cache_db().commit()


def names(env: dict[str, str] | None = None) -> dict:
    """提示词和重排里用的名字，从环境变量来，不写死；没设就是空（各模块自己有默认）。"""
    env = os.environ if env is None else env
    return {"ai_name": env.get("WEIMIAN_AI_NAME", "").strip(),
            "user_name": env.get("WEIMIAN_USER_NAME", "").strip()}


def reranker(offline: bool):
    """线上同款重排（HttpReranker）。offline 时返回 None：只用缓存，缺分数就报错。"""
    if offline:
        return None
    got = model_services()[1]
    if got is None:
        raise SystemExit("没配置重排服务：设 WEIMIAN_RERANK_MODEL、WEIMIAN_RERANK_URL（或 WEIMIAN_EMBED_URL）"
                         "和对应的 API key；或者加 --offline 只用缓存")
    return got


def rerank_model_name(inner) -> str:
    """缓存 key 里用的重排模型名：有服务用服务的；离线时用环境变量，默认开发评测时用的模型。"""
    if inner is not None:
        return inner.model
    return os.environ.get("WEIMIAN_RERANK_MODEL", "").strip() or "Qwen/Qwen3-Reranker-8B"


def wrong(query: str, selected) -> list:
    """闲聊题（没有答案）带了任何记忆都算误召回；返回带了的那些（空列表 = 没误召回）。"""
    return list(selected or [])
