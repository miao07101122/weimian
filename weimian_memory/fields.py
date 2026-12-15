"""工具参数检查。错误信息是中文，Home 会把前 200 字给阿澈看。"""
from __future__ import annotations

import re
from datetime import date as calendar_date
from typing import Any


class BadRequest(ValueError):
    """参数不对 → HTTP 400。"""


class Conflict(ValueError):
    """状态不允许（比如事件没被选入、已经写过）→ HTTP 409。"""


SPEAKERS = {"user", "assistant"}       # user=她说的，assistant=你（AI）说的
STATUSES = {"active", "outdated", "archived"}
DECISIONS = {"new", "merge", "replace", "both", "skip"}


def text(args: dict, key: str, *, required: bool = False, limit: int = 20000) -> str | None:
    value = args.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise BadRequest(f"{key} 不能为空")
        return None
    if not isinstance(value, str):
        raise BadRequest(f"{key} 要是文字")
    value = value.strip()
    if len(value) > limit:
        raise BadRequest(f"{key} 太长（最多 {limit} 字）")
    return value


def day(value: Any, key: str = "date") -> str | None:
    if value in (None, ""):
        return None
    try:
        if not isinstance(value, str) or calendar_date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise BadRequest(f"{key} 格式是 YYYY-MM-DD") from None
    return value


def cues(value: Any, *, required: bool) -> list[str] | None:
    """逗号/顿号/分号/换行分开，或者直接给数组；1～8 个，每个不超过 80 字。"""
    if value in (None, "", []):
        if required:
            raise BadRequest("cues 要 1 到 8 个")
        return None
    parts = re.split(r"[,|\n，;；]", value) if isinstance(value, str) else value
    if not isinstance(parts, list):
        raise BadRequest("cues 要是逗号分隔的文字或数组")
    out = list(dict.fromkeys(str(p).strip() for p in parts if str(p).strip()))
    if not 1 <= len(out) <= 8 or any(len(c) > 80 for c in out):
        raise BadRequest("cues 要 1 到 8 个，每个不超过 80 字")
    return out


def string_list(value: Any, key: str, *, item_limit: int, count_limit: int) -> list[str] | None:
    """moods 这类：不限种类，只防异常长度。"""
    if value is None:
        return None
    parts = re.split(r"[,，、]", value) if isinstance(value, str) else value
    if not isinstance(parts, list):
        raise BadRequest(f"{key} 要是数组或逗号分隔的文字")
    out = list(dict.fromkeys(str(p).strip() for p in parts if str(p).strip()))
    if len(out) > count_limit or any(len(p) > item_limit for p in out):
        raise BadRequest(f"{key} 最多 {count_limit} 个，每个不超过 {item_limit} 字")
    return out


def quotes(value: Any) -> list[dict] | None:
    """[{speaker: user|assistant, text}]，最多 20 条，每条不超过 500 字。"""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 20:
        raise BadRequest("quotes 要是数组，最多 20 条")
    out = []
    for item in value:
        if not isinstance(item, dict) or item.get("speaker") not in SPEAKERS:
            raise BadRequest("quotes 每条要有 speaker（user 是她说的，assistant 是你说的）和 text")
        said = str(item.get("text") or "").strip()
        if not said or len(said) > 500:
            raise BadRequest("quotes 每条 text 不能为空，不超过 500 字")
        out.append({"speaker": item["speaker"], "text": said})
    return out


def ids(value: Any, key: str) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = [v for v in re.split(r"[,，\s]+", value) if v]
    if not isinstance(value, list) or len(value) > 20 or not all(isinstance(v, str) and v for v in value):
        raise BadRequest(f"{key} 要是 ID 数组，最多 20 个")
    return list(dict.fromkeys(value))


def limit(value: Any, default: int, maximum: int, key: str = "limit") -> int:
    if value in (None, ""):
        return default
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdigit():
        raise BadRequest(f"{key} 要是 1 到 {maximum} 的整数")
    number = int(value)
    if not 1 <= number <= maximum:
        raise BadRequest(f"{key} 要是 1 到 {maximum} 的整数")
    return number


def choice(value: Any, allowed: set[str], key: str) -> str | None:
    if value in (None, ""):
        return None
    if value not in allowed:
        raise BadRequest(f"{key} 只能是 {'/'.join(sorted(allowed))}")
    return value
