"""文字处理：关键词切分、要算向量的那段正文、长文分段。

向量用的正文：Scene 去掉"评论/后续/待办…"这些附注小节，Event 用全文。
导入的向量和新算的向量必须用同一种正文，才能放在一起比。
这套正文规则沿用原后端的约定，保证导入的向量能直接复用。
"""
from __future__ import annotations

import hashlib
import re

# Scene 正文里的附注小节（评论、后续、待办…），不算记忆本身：算向量、送重排时去掉。
# 小节清单沿用原后端的约定（导入的向量是按去掉这些小节后的正文算的），改了会让导入的向量和新算的对不上
CONTEXT_SECTIONS = {"comment", "followup", "affect_anchor", "favorite_reason", "评论", "年轮", "后续", "待办", "喜欢它的原因"}
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
WORD = re.compile(r"[㐀-鿿]+|[^\W_㐀-鿿]+")
SENTENCE_END = "。！？!?；;\n"
# 搜索词里的口头语，关键词检索前去掉（不然"还记得""那个"会匹配到一大片）
FILLER = ["还记得吗", "还记得", "记不记得", "记得吗", "来着", "之前", "上次", "那次", "那个", "这个", "是什么", "是啥",
          "是谁", "什么", "怎么", "多少", "吗", "呢", "吧", "啊", "呀", "啥"]
LONG_BODY = 500        # 正文超过这么多字才分段（沿用原后端的阈值）
MAX_EMBED_CHARS = 12000


def tokens(text: str) -> list[str]:
    """关键词切分：连续的中文按相邻两字一组切（不用分词词典），其他按词；去重保序。
    沿用原后端的切分规则，迁移后关键词检索的结果和原来一致。"""
    out = []
    for word in WORD.findall(text.casefold()):
        if "㐀" <= word[0] <= "鿿" and len(word) > 1:
            out.extend(word[i:i + 2] for i in range(len(word) - 1))
        else:
            out.append(word)
    return list(dict.fromkeys(out))


def fts_text(text: str) -> str:
    return " ".join(tokens(text))


def fts_query(text: str) -> str:
    """给 FTS5 MATCH 用：每个词加引号，OR 连起来；没词返回空串。"""
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens(text))


def evidence_text(body: str) -> str:
    kept, excluded = [], None
    for line in body.splitlines():
        heading = HEADING.match(line)
        if heading:
            level, name = len(heading[1]), heading[2].casefold().replace(" ", "_").replace("-", "")
            if excluded is not None and level <= excluded:
                excluded = None
            if name in CONTEXT_SECTIONS and excluded is None:
                excluded = level
        if excluded is None:
            kept.append(line)
    return "\n".join(kept)


def embed_text(kind: str, body: str) -> str:
    return evidence_text(body) if kind == "scene" else body


def passages(text: str, maximum: int = 240, overlap: int = 40) -> list[str]:
    """长文切成约 240 字的段，尽量在句末断，前后重叠 40 字；短文返回空列表。"""
    text = text.strip()
    if len(text) <= LONG_BODY:
        return []
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + maximum)
        if end < len(text):
            cut = max(text.rfind(ch, start + maximum // 2, end) for ch in SENTENCE_END)
            if cut > start:
                end = cut + 1
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return out


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
