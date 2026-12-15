"""t5w：自动召回查询带前文（5912712）后重跑 47 题、扫门槛。不改线上库：在线上库的快照副本上跑，跑完删副本。

  sudo bash -c 'set -a; . <deploy-dir> set +a; PYTHONPATH=. .venv/bin/python eval/eval_context_t5w.py [--dry]'

两组：A 单句（没前文，查询和改前一字不差 = 改前效果）；B 每题前面加一轮真实聊天（原话表随机抽，种子固定 = 改后效果）。
--dry：只算向量（短句，花钱很少），重排不调，打印正式跑要送重排的字数后退出。
重排分按（模型,问题,文字）存 eval/cache_private/t5w_scores.json，扫门槛、重跑都不再花钱。只打印问题前 14 字。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from cases_private import NEG_OK  # noqa: E402
from weimian_memory import vectors  # noqa: E402
from weimian_memory.config import model_services  # noqa: E402
from weimian_memory.recall import Policy, context_query, recall  # noqa: E402
from weimian_memory.routes import Routes  # noqa: E402

LIVE = Path("<deploy-dir>")
ROUTES = Path("<deploy-dir>")
WORK = Path("/tmp/t5w-eval.sqlite3")
RUN = HERE / "cache_private" / "last_run.json"
SCORES = HERE / "cache_private" / "t5w_scores.json"
DRY = "--dry" in sys.argv
THRESHOLDS = [0.95, 0.92, 0.90, 0.88, 0.85, 0.82, 0.80, 0.75]
LIVE_T = 0.85
USED = dict(embed_calls=0, embed_chars=0, rerank_calls=0, rerank_docs=0, rerank_doc_chars=0,
            rerank_query_chars=0, cached_docs=0)


class Emb:
    def __init__(self, inner):
        self.inner, self.model, self.cache = inner, inner.model, dict()

    async def embed(self, texts, *, query):
        todo = [t for t in dict.fromkeys(texts) if (t, query) not in self.cache]
        if todo:
            USED["embed_calls"] += 1
            USED["embed_chars"] += sum(map(len, todo))
            for t, v in zip(todo, await self.inner.embed(todo, query=query)):
                self.cache[(t, query)] = v
        return [self.cache[(t, query)] for t in texts]


def key(model, q, d):
    return hashlib.sha256(f"{model}|{q}|{d}".encode()).hexdigest()


class Rer:
    def __init__(self, inner):
        self.inner, self.model = inner, inner.model
        self.cache = json.loads(SCORES.read_text()) if SCORES.exists() else dict()

    async def score(self, query, documents):
        keys = [key(self.model, query, d) for d in documents]
        todo = [i for i, k in enumerate(keys) if k not in self.cache]
        USED["cached_docs"] += len(documents) - len(todo)
        if todo:
            USED["rerank_calls"] += 1
            USED["rerank_docs"] += len(todo)
            USED["rerank_doc_chars"] += sum(len(documents[i]) for i in todo)
            USED["rerank_query_chars"] += len(query)
            if DRY:
                return [0.0 for _ in keys]
            got = await self.inner.score(query, [documents[i] for i in todo])
            for i, s in zip(todo, got):
                self.cache[keys[i]] = float(s)
            SCORES.write_text(json.dumps(self.cache))
            os.chmod(SCORES, 0o600)
        return [self.cache[k] for k in keys]


def snapshot():
    if WORK.exists():
        WORK.unlink()
    src = sqlite3.connect(f"file:{LIVE}?mode=ro", uri=True)
    dst = sqlite3.connect(WORK)
    src.backup(dst)
    dst.close()
    src.close()
    os.chmod(WORK, 0o600)


def rounds(n, seed=5):
    """真实聊天里的一轮（她一句 + 阿澈紧接着回的一句），同一会话、不取自由活动，长度适中。"""
    conn = sqlite3.connect(f"file:{WORK}?mode=ro", uri=True)
    print("原话表角色：", conn.execute("SELECT role, count(*) FROM raw_messages GROUP BY role").fetchall())
    rows = conn.execute("SELECT session, role, text FROM raw_messages WHERE session NOT LIKE '%autonomy%' "
                        "ORDER BY session, ts, id").fetchall()
    conn.close()
    out = []
    for (s1, r1, t1), (s2, r2, t2) in zip(rows, rows[1:]):
        t1, t2 = (t1 or "").strip(), (t2 or "").strip()
        if s1 == s2 and r1 == "user" and r2 == "assistant" and 4 <= len(t1) <= 80 and 10 <= len(t2) <= 300:
            out.append((t1, t2))
    random.Random(seed).shuffle(out)
    return out[:n], len(out)


async def main():
    cases = json.loads(RUN.read_text())
    snapshot()
    raw_e, raw_r = model_services()
    print("向量", raw_e.model, "重排", raw_r.model, "（dry）" if DRY else "")
    emb, rer = Emb(raw_e), Rer(raw_r)
    routes = Routes.load(ROUTES)
    names = dict(ai_name=os.environ.get("WEIMIAN_AI_NAME", ""), user_name=os.environ.get("WEIMIAN_USER_NAME", ""))
    index = vectors.Index(WORK)
    conn = sqlite3.connect(f"file:{WORK}?mode=ro", uri=True)
    active = set(r[0] for r in conn.execute("SELECT id FROM memories WHERE status='active'"))
    conn.close()
    pos = dict((q, set(v["gold"])) for q, v in cases.items() if v["gold"])
    neg = [q for q, v in cases.items() if v["gold"] is None]
    alive = [q for q, gs in pos.items() if any(g.split(":", 1)[1] in active for g in gs)]
    print(f"带答案 {len(pos)} 题（答案仍在库且有效的 {len(alive)} 题）、闲聊 {len(neg)} 题")

    picked, total = rounds(len(cases))
    print(f"可用的真实对话轮 {total} 个，抽 {len(picked)} 个")
    if len(picked) < len(cases):
        raise SystemExit("真实对话轮不够")
    groups = dict()
    groups["A 单句(改前)"] = dict((q, "") for q in cases)
    b = dict()
    for (u, a), q in zip(picked, cases):
        msgs = [dict(role="user", content=u), dict(role="assistant", content=a), dict(role="user", content=q)]
        b[q] = context_query(msgs, 2)
    groups["B 加一轮前文(改后)"] = b
    print("B 组查询长度：", sorted(len(s) for s in b.values()))

    ths = [LIVE_T] if DRY else THRESHOLDS
    results = dict()
    for g, searches in groups.items():
        for t in ths:
            p = Policy(floor_all=False, threshold=t)
            results[(g, t)] = dict()
            for q in cases:
                results[(g, t)][q] = await recall(WORK, index, emb, rer, q, set(), p, routes, names, search=searches[q])
        print(f"{g} 跑完，累计用量 {USED}")

    rerank_total = USED["rerank_doc_chars"] + USED["rerank_query_chars"]
    print(f"\n向量 {USED['embed_chars']} 字；重排 文档 {USED['rerank_doc_chars']} 字 + 问题 {USED['rerank_query_chars']} 字"
          f"（{USED['rerank_calls']} 次、{USED['rerank_docs']} 条，缓存命中 {USED['cached_docs']} 条）；合计 {USED['embed_chars'] + rerank_total} 字")
    if DRY:
        WORK.unlink()
        return

    def wrong(q, sel):
        return set(sel) - set(NEG_OK.get(q, ()))

    for (g, t), per in results.items():
        hits = sum(bool(set(per[q].selected) & gs) for q, gs in pos.items())
        hits_alive = sum(bool(set(per[q].selected) & pos[q]) for q in alive)
        false = sum(bool(wrong(q, per[q].selected)) for q in neg)
        skipped = sum(per[q].status == "skipped" for q in cases)
        print(f"【{g} 门槛 {t}】命中 {hits}/{len(pos)}（答案还在库的 {hits_alive}/{len(alive)}），"
              f"闲聊误召回 {false}/{len(neg)}，跳过 {skipped}")

    for g in groups:
        per = results[(g, LIVE_T)]
        gold_s, neg_s = [], []
        print(f"\n{g} 门槛 {LIVE_T} 明细：")
        for q, gs in pos.items():
            pool = dict((x["id"], x) for x in per[q].detail.get("pool", []))
            got = [pool[x.split(":", 1)[1]] for x in gs if x.split(":", 1)[1] in pool]
            best = max((x.get("rerank", 0) for x in got), default=None)
            if best is not None:
                gold_s.append(best)
            if not set(per[q].selected) & gs:
                why = f"进了候选、重排最高 {best:.2f}" if best is not None else ("跳过" if per[q].status == "skipped" else "没进候选")
                print(f"    没中：{q[:14]:<14} {why}")
        for q in neg:
            pool = per[q].detail.get("pool", [])
            if pool:
                neg_s.append(max(x.get("rerank", 0) for x in pool))
            if wrong(q, per[q].selected):
                print(f"    误召回：{q[:14]}")
        print("  答案重排分（每题最高）：", sorted(round(s, 2) for s in gold_s))
        print("  闲聊候选里最高重排分：", sorted(round(s, 2) for s in neg_s))
    WORK.unlink()
    print("\n快照副本已删")


if __name__ == "__main__":
    asyncio.run(main())
