"""要不要查记忆：拿这句话的向量和几组现成例句的向量比（不调模型），像闲聊/眼前的事就跳过。

例句向量文件是一组公开的合成例句（generation=public-synthetic-v2，按所用向量模型算好），
路径见 WEIMIAN_MEMORY_ROUTES（默认数据目录下的 routes.json）。
文件没有或对不上向量模型时不跳过（召回照常，只是少一道闲聊过滤），/health 会显示。
"""
from __future__ import annotations

import json
import math
import operator
from array import array
from dataclasses import dataclass
from pathlib import Path

FORMAT = "legacy-query-routes-v1"


def _unit(values: list, dimension: int) -> array:
    if not isinstance(values, list) or len(values) != dimension or any(
            type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise ValueError("例句向量维度不对或含非法数")
    length = math.hypot(*values)
    if not length:
        raise ValueError("例句向量长度为 0")
    return array("f", (v / length for v in values))


def _dot(a, b) -> float:
    return sum(map(operator.mul, a, b))


@dataclass
class Routes:
    generation: str
    model: str
    query_instruction: str
    dimension: int
    policy: dict
    routes: list[tuple[str, str, float | None, list[array]]]   # (名字, recall/skip, 门槛, 例句向量)
    boundaries: list[tuple[str, array]]

    @classmethod
    def load(cls, path: Path) -> "Routes":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise ValueError("例句文件格式不对")
        dim, policy = int(data["dimension"]), data["policy"]
        if type(policy["aggregation_top_k"]) is not int or policy["aggregation_top_k"] < 1:
            raise ValueError("aggregation_top_k 要是正整数")
        for key in ("min_score", "min_margin", "boundary_veto_min_score", "boundary_veto_max_deficit"):
            if type(policy[key]) not in (int, float) or not 0 <= policy[key] <= 1:
                raise ValueError("例句策略不对：" + key)
        routes = []
        for r in data["routes"]:
            if not r["name"] or r["action"] not in ("recall", "skip") or not r["vectors"]:
                raise ValueError("例句路由不对")
            if r["threshold"] is not None and not 0 <= r["threshold"] <= 1:
                raise ValueError("例句门槛不对")
            routes.append((r["name"], r["action"], r["threshold"], [_unit(v, dim) for v in r["vectors"]]))
        if not routes or not data.get("generation"):
            raise ValueError("例句文件是空的")
        boundaries = [(b["action"], _unit(b["vector"], dim)) for b in data.get("boundaries") or []]
        profile = data.get("profile") or {}
        return cls(data["generation"], profile.get("model", ""), profile.get("query_instruction", ""), dim,
                   policy, routes, boundaries)

    def decide(self, vector) -> dict:
        """返回 {"action": "recall"/"skip", "reason", "route", "score", "margin"}。"""
        if len(vector) != self.dimension:
            return {"action": "recall", "reason": "dimension_mismatch"}
        length = math.sqrt(_dot(vector, vector)) or 1.0
        q = [v / length for v in vector]
        p = self.policy
        scores = []
        for name, action, threshold, vectors in self.routes:
            values = sorted((_dot(q, v) for v in vectors), reverse=True)[:p["aggregation_top_k"]]
            scores.append((sum(values) / len(values), name, action, p["min_score"] if threshold is None else threshold))
        scores.sort(key=lambda s: (-s[0], s[1]))
        score, name, action, threshold = scores[0]
        opposite = max((s[0] for s in scores if s[2] != action), default=0)
        out = {"action": "recall", "route": name, "score": round(score, 4), "margin": round(score - opposite, 4)}
        if action != "skip":
            return {**out, "reason": "recall_route"}
        if score < threshold or score - opposite < p["min_margin"]:
            return {**out, "reason": "uncertain_route"}
        if p["boundary_veto_enabled"]:
            near = [_dot(q, v) for a, v in self.boundaries if a != "skip"]
            if near and max(near) >= p["boundary_veto_min_score"] and \
                    max(0, score - max(near)) <= p["boundary_veto_max_deficit"]:
                return {**out, "reason": "recall_boundary"}
        return {**out, "action": "skip", "reason": "skip_route"}


def render_example(text: str, names: dict) -> str:
    """例句里的 {ai_name}/{user_name} 换成现在的名字（只换一次）。"""
    import re
    return re.sub(r"\{(user_name|ai_name)\}", lambda m: names.get(m[1], ""), text)


async def build(examples_path: Path, embedder, names: dict) -> dict:
    """换向量模型后重算例句：读公开例句原文（route-examples.json），按问题方式算向量。"""
    from .vectors import QUERY_INSTRUCTION
    source = json.loads(Path(examples_path).read_text(encoding="utf-8"))
    routes = []
    for row in source["routes"]:
        if row.get("enabled") is False:
            continue
        if row["action"] not in ("recall", "skip") or not row["examples"]:
            raise ValueError("例句路由不对")
        vecs = await embedder.embed([render_example(t, names) for t in row["examples"]], query=True)
        routes.append({"name": row["name"], "action": row["action"], "threshold": row.get("threshold"),
                       "vectors": [list(v) for v in vecs]})
    bounds = source.get("boundaries") or []
    bvecs = await embedder.embed([render_example(b["text"], names) for b in bounds], query=True) if bounds else []
    dim = len(routes[0]["vectors"][0])
    return {"format": FORMAT, "dimension": dim, "generation": f"{source.get('generation', 1)}@{embedder.model}",
            "profile": {"model": embedder.model, "query_instruction": QUERY_INSTRUCTION},
            "policy": source["policy"], "routes": routes,
            "boundaries": [{"action": b["action"], "vector": list(v)} for b, v in zip(bounds, bvecs)]}


if __name__ == "__main__":  # pragma: no cover
    # sudo bash -c 'set -a; . <deploy-dir> set +a; PYTHONPATH=. .venv/bin/python -m weimian_memory.routes 例句.json 输出.json'
    import asyncio
    import os
    import sys
    from .config import model_services
    embedder, _ = model_services()
    names = {"ai_name": os.environ.get("WEIMIAN_AI_NAME", ""), "user_name": os.environ.get("WEIMIAN_USER_NAME", "")}
    out = asyncio.run(build(Path(sys.argv[1]), embedder, names))
    tmp = Path(sys.argv[2]).with_suffix(".pending")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    os.replace(tmp, sys.argv[2])
    print("例句", len(out["routes"]), "组", sum(len(r["vectors"]) for r in out["routes"]), "句，边界", len(out["boundaries"]),
          "维度", out["dimension"])
