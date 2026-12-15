"""重排：调用户自己配置的重排接口，给召回候选按相关度打分。接口格式见 STYLES。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

from .text import evidence_text

# 重排指令：只看这条记忆对回她这句话有没有具体用处（换过指令，0.75 门槛要用 eval/eval_recall.py 重新校准）
INSTRUCTION = (
    "Decide whether this memory would really help in replying to the user's latest message. "
    "Give a high score only when the memory holds specific facts the reply needs: what happened, who was involved, "
    "when and where, what someone said, liked or decided. "
    "Read the full message first; greetings, pet names, affection and filler are not what it is about. "
    "Sharing a name, a keyword, a mood or a general theme is not enough on its own. "
    "Only connect the memory to the message if the people, things and time plausibly match; "
    "a similar experience is not the same event. "
    "Reworded or indirect mentions count. Judge what the memory says, not its title or tone. "
    "If it adds nothing concrete, score it low."
)
MAX_CHARS = 4000
# 重排接口格式：rerank = POST /rerank，指令字段 instruction；reranks = POST /reranks，指令字段 instruct
STYLES = ("rerank", "reranks")


def document(kind: str, title: str, body: str, passage: str | None = None, pictures: list[str] | None = None) -> str:
    """短正文整篇送；太长时只送命中的那一段。

    pictures：挂了图的记忆，每张图一行描述（images.summary），放在正文前面，截断时不会被截掉。没图时格式不变。
    """
    prefix = f"title: {title.strip()}\n" + ("images:\n" + "\n".join(pictures) + "\n" if pictures else "") + "body: "
    text = evidence_text(body) if kind == "scene" else body
    if len(prefix) + len(text) <= MAX_CHARS or not passage:
        return (prefix + text)[:MAX_CHARS]
    return (prefix + "[...]\n" + passage + "\n[...]")[:MAX_CHARS]


class Reranker(Protocol):
    model: str

    async def score(self, query: str, documents: list[str]) -> list[float]:
        ...


class RerankError(RuntimeError):
    pass


@dataclass
class HttpReranker:
    base_url: str
    model: str
    api_key: str
    client: httpx.AsyncClient | None = None
    batch: int = 20
    style: str = "rerank"        # 接口格式，见 STYLES

    async def score(self, query: str, documents: list[str]) -> list[float]:
        out: list[float] = []
        client = self.client or httpx.AsyncClient()
        try:
            for start in range(0, len(documents), self.batch):
                chunk = documents[start:start + self.batch]
                try:
                    if self.style == "reranks":
                        url, body = "/reranks", {"model": self.model, "query": query, "documents": chunk,
                                                 "instruct": INSTRUCTION, "top_n": len(chunk)}
                    else:
                        url, body = "/rerank", {"model": self.model, "query": query, "documents": chunk,
                                                "instruction": INSTRUCTION, "top_n": len(chunk), "return_documents": False}
                    response = await client.post(self.base_url.rstrip("/") + url, timeout=60,
                                                 headers={"Authorization": f"Bearer {self.api_key}"}, json=body)
                except httpx.HTTPError as exc:
                    raise RerankError(f"重排模型连不上（{type(exc).__name__}）") from None
                if response.status_code != 200:
                    raise RerankError(f"重排模型返回 HTTP {response.status_code}")
                scores = [0.0] * len(chunk)
                results = response.json().get("results") or []
                if len(results) != len(chunk):
                    raise RerankError("重排模型返回条数不对")
                for item in results:
                    scores[item["index"]] = float(item["relevance_score"])
                out.extend(scores)
        finally:
            if self.client is None:
                await client.aclose()
        return out
