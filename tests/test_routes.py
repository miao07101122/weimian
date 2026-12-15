"""要不要查（routes.py）：按例句向量判断；例句文件有问题时不让服务起不来。"""
import asyncio
import json

import pytest

from weimian_memory import vectors
from weimian_memory.recall import recall
from weimian_memory.routes import Routes
from weimian_memory.turns import RecallHooks, load_routes
from tests.tool_helpers import make

POLICY = {"min_score": 0.72, "min_margin": 0.06, "aggregation_top_k": 1, "boundary_veto_min_score": 0.62,
          "boundary_veto_max_deficit": 0.03, "boundary_veto_enabled": True}


def write(tmp_path, *, model="fake", fmt="legacy-query-routes-v1", chit=(1, 0, 0, 0), boundaries=()):
    data = {"format": fmt, "dimension": 4, "generation": "test-gen",
            "profile": {"model": model, "query_instruction": vectors.QUERY_INSTRUCTION},
            "policy": POLICY,
            "routes": [{"name": "chitchat", "action": "skip", "threshold": 0.6, "vectors": [list(chit)]},
                       {"name": "recall_needed", "action": "recall", "threshold": None, "vectors": [[0, 1, 0, 0]]}],
            "boundaries": [{"action": a, "vector": list(v)} for a, v in boundaries]}
    path = tmp_path / "routes.json"
    path.write_text(json.dumps(data))
    return path


def unit(*v):
    return vectors.normalize(v)


def test_decide_like_legacy(tmp_path):
    r = Routes.load(write(tmp_path, boundaries=[("recall", (0.8, 0.6, 0, 0)), ("skip", (1, 0, 0, 0))]))
    assert r.decide(unit(1, 0, 0, 0))["action"] == "skip"
    assert r.decide(unit(0, 1, 0, 0))["reason"] == "recall_route"
    close = r.decide(unit(1, 0.95, 0, 0))                    # 闲聊赢了但只赢一点点：不跳过
    assert close["action"] == "recall" and close["reason"] == "uncertain_route"
    near = r.decide(unit(0.85, 0.5, 0, 0))                   # 离"要查"的边界例句太近：不跳过
    assert near["action"] == "recall" and near["reason"] == "recall_boundary"
    assert r.decide([1.0, 0.0, 0.0])["reason"] == "dimension_mismatch"


def test_bad_files_do_not_stop_service(tmp_path):
    assert load_routes(tmp_path / "nope.json", None) == (None, "没有例句文件")
    with pytest.raises(ValueError):
        Routes.load(write(tmp_path, fmt="other"))
    assert load_routes(write(tmp_path, fmt="other"), None)[0] is None
    assert load_routes(write(tmp_path, model="别的模型"), type("E", (), {"model": "fake"})())[1] == "例句是别的向量模型算的"
    routes, note = load_routes(write(tmp_path), type("E", (), {"model": "fake"})())
    assert routes is not None and note == "test-gen"


def test_skip_means_no_index_no_rerank(tmp_path):
    tools = make(tmp_path)
    routes = Routes.load(write(tmp_path, chit=(1, 1, 1, 1), boundaries=[]))   # 假向量里"晚安"四个方向一样大
    out = asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, "晚安", set(), routes=routes))
    assert out.status == "skipped" and out.detail["route"]["route"] == "chitchat" and tools.reranker.calls == []
    hit = asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, "下雨那天", set(), routes=routes))
    assert hit.status == "matched" and hit.detail["route"]["action"] == "recall"
    assert RecallHooks(tools.path, tools, routes=routes).health()["recall_routes"] == "test-gen"
    assert RecallHooks(tools.path, tools, routes_note="没有例句文件").health()["recall_routes"] == "没有例句文件"
