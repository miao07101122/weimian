"""向量/重排全靠配置：dimensions、批量上限，两种重排接口格式，缺配置就不启用，新旧维度混着不出错。"""
import asyncio
import json

import httpx
import pytest

from weimian_memory import rerank, store, vectors
from weimian_memory.config import model_services


def test_env_configures_services():
    e, r = model_services({"WEIMIAN_EMBED_API_KEY": "k", "WEIMIAN_EMBED_URL": "https://a/compatible-mode/v1",
                           "WEIMIAN_EMBED_MODEL": "qwen3.7-text-embedding", "WEIMIAN_EMBED_DIM": "2560",
                           "WEIMIAN_EMBED_BATCH": "10", "WEIMIAN_RERANK_URL": "https://a/compatible-api/v1",
                           "WEIMIAN_RERANK_MODEL": "qwen3.7-text-rerank", "WEIMIAN_RERANK_STYLE": "reranks"})
    assert (e.base_url, e.model, e.dimensions, e.batch) == ("https://a/compatible-mode/v1", "qwen3.7-text-embedding", 2560, 10)
    assert (r.base_url, r.model, r.style) == ("https://a/compatible-api/v1", "qwen3.7-text-rerank", "reranks")
    e, r = model_services({"WEIMIAN_EMBED_API_KEY": "k", "WEIMIAN_EMBED_URL": "https://x/v1",
                           "WEIMIAN_EMBED_MODEL": "emb", "WEIMIAN_RERANK_MODEL": "rr"})
    assert e.dimensions is None and e.batch == 32 and r.style == "rerank" and r.base_url == "https://x/v1"


def test_missing_url_or_model_means_no_service():
    assert model_services({"WEIMIAN_EMBED_API_KEY": "k"}) == (None, None)       # 不写死任何服务商
    e, r = model_services({"WEIMIAN_EMBED_API_KEY": "k", "WEIMIAN_EMBED_URL": "https://x/v1", "WEIMIAN_EMBED_MODEL": "emb"})
    assert e is not None and r is None                                          # 没配重排模型：只是不重排
    with pytest.raises(RuntimeError):
        model_services({"WEIMIAN_EMBED_API_KEY": "k", "WEIMIAN_RERANK_STYLE": "vendor-x"})


def test_embedder_sends_dimensions_and_batches():
    seen = []

    def reply(request):
        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [1.0, 0.0]} for i in range(len(body["input"]))]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            e = vectors.HttpEmbedder("https://x/v1", "m", "k", client=client, batch=10, dimensions=2560)
            return await e.embed([str(i) for i in range(23)], query=False)
    out = asyncio.run(go())
    assert len(out) == 23 and [len(b["input"]) for b in seen] == [10, 10, 3] and all(b["dimensions"] == 2560 for b in seen)


def test_reranks_style_request():
    seen = []

    def reply(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"results": [{"index": 1, "relevance_score": 0.2}, {"index": 0, "relevance_score": 0.9}]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            r = rerank.HttpReranker("https://a/compatible-api/v1", "qwen3.7-text-rerank", "k", client=client, style="reranks")
            return await r.score("问", ["甲", "乙"])
    assert asyncio.run(go()) == [0.9, 0.2]
    path, body = seen[0]
    assert path == "/compatible-api/v1/reranks" and body["instruct"] == rerank.INSTRUCTION and "instruction" not in body


def test_index_ignores_other_dimension(tmp_path):
    db = tmp_path / "m.sqlite3"
    store.init(db)
    with store.transaction(db) as conn:
        for mid, v in (("a", [1.0, 0.0, 0.0]), ("b", [0.0, 1.0, 0.0]), ("old", [1.0, 0.0])):
            conn.execute("INSERT INTO vectors VALUES (?,?,?,?,?)", (mid, 0, "", "", vectors.to_blob(vectors.normalize(v))))
        vectors.bump(conn)
    index = vectors.Index(db)
    assert set(index.scores(vectors.normalize([1.0, 0.0, 0.0]))) == {"a", "b"}   # 少数的旧维度当没有
    assert index.scores(vectors.normalize([1.0, 0.0])) == {}                      # 问题维度对不上：不比
