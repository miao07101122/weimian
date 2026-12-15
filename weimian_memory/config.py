"""运行配置：全部从环境变量读，密钥不进代码、不进日志。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    api_token: str          # Home 调用时带的 Bearer
    data_dir: Path          # 数据库所在目录
    models_file: Path       # 模型清单（不含密钥，密钥用环境变量名引用）
    anthropic_max_tokens: int = 1024  # 调用方没给 max_tokens 时的默认值

    @property
    def database(self) -> Path:
        return self.data_dir / "weimian-memory.sqlite3"


def load_settings(env: dict[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    token = env.get("WEIMIAN_MEMORY_TOKEN", "").strip()
    if len(token) < 16:
        raise RuntimeError("WEIMIAN_MEMORY_TOKEN 没设置或太短（至少 16 位）")
    data_dir = Path(env.get("WEIMIAN_MEMORY_DATA", "/data"))
    return Settings(
        api_token=token,
        data_dir=data_dir,
        models_file=Path(env.get("WEIMIAN_MEMORY_MODELS", str(data_dir / "models.json"))),
        anthropic_max_tokens=int(env.get("WEIMIAN_MEMORY_ANTHROPIC_MAX_TOKENS", "1024")),
    )


def model_services(env: dict[str, str] | None = None):
    """向量和重排：地址、模型名、key 全部从环境变量读，不写死任何服务商。
    向量（OpenAI 兼容的 POST /embeddings）：WEIMIAN_EMBED_URL / WEIMIAN_EMBED_MODEL / WEIMIAN_EMBED_API_KEY，
      可选 WEIMIAN_EMBED_DIM（传 dimensions）/ WEIMIAN_EMBED_BATCH（一次最多几条，默认 32）。
    重排：WEIMIAN_RERANK_MODEL，可选 WEIMIAN_RERANK_URL（不填用向量的地址）/ WEIMIAN_RERANK_API_KEY（不填用向量的 key）/
      WEIMIAN_RERANK_STYLE（接口格式：rerank=POST /rerank 带 instruction，默认；reranks=POST /reranks 带 instruct）。
    缺地址、模型名或 key 就返回 None：搜索只按关键词，写入不查重，向量排队等以后算。"""
    from .rerank import STYLES, HttpReranker
    from .vectors import HttpEmbedder
    env = os.environ if env is None else env
    embed_url = env.get("WEIMIAN_EMBED_URL", "").strip()
    embed_model = env.get("WEIMIAN_EMBED_MODEL", "").strip()
    embed_key = env.get("WEIMIAN_EMBED_API_KEY", "").strip()
    rerank_url = env.get("WEIMIAN_RERANK_URL", "").strip() or embed_url
    rerank_model = env.get("WEIMIAN_RERANK_MODEL", "").strip()
    rerank_key = env.get("WEIMIAN_RERANK_API_KEY", "").strip() or embed_key
    style = env.get("WEIMIAN_RERANK_STYLE", "").strip() or "rerank"
    if style not in STYLES:
        raise RuntimeError(f"WEIMIAN_RERANK_STYLE 只能是 {' / '.join(STYLES)}")
    dim = int(env.get("WEIMIAN_EMBED_DIM", "0") or 0) or None
    embedder = HttpEmbedder(embed_url, embed_model, embed_key, batch=int(env.get("WEIMIAN_EMBED_BATCH", "32")),
                            dimensions=dim) if embed_url and embed_model and embed_key else None
    reranker = HttpReranker(rerank_url, rerank_model, rerank_key,
                            style=style) if rerank_url and rerank_model and rerank_key else None
    return embedder, reranker
