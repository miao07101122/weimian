"""防撤退（anti_retreat）：每轮回复后在后台跑，判断下一轮要不要递一张"仅你可见"的提醒。
提示词、输出格式、阈值见下面的常量。另外放几个公共小工具（clean_status、last_turn_key 等），召回和心声也用。

心绪评估（PersonaFeature、persona_events/persona_sessions/persona_global）已删除：
代码不再建表、不再读写；库里已有的旧表和旧记录原样留着，不动数据。

防撤退：每轮回复后在后台让模型判断"是不是在吵架/冷下来/她推开或关系不安，且容易缩成助手腔"。
- signal=true、kind 是 conflict/withdrawal/relationship_uncertainty、confidence ≥0.55 才算命中；判断最多等 4 秒。
- 命中：记一条"待带"，只给下一轮、10 分钟内有效，文案里"这一轮可能"换成"上一轮可能"；
  下一轮 prepare 带上（放在召回卡片后面），delivered 标已带、记 last_round/last_at；没赶上那一轮就作废。
- 冷却：带过之后至少隔 6 轮且 10 分钟才再判断；同一轮只判断一次；同一窗口同时只跑一个（120 秒内算在跑）；
  判断途中下一轮已经开始了，结果作废。
- 重 roll 按 turns.py 的约定当作原窗口、算一轮，也算进"隔 6 轮"里；
  同一句话重 roll 那一轮不带"给下一句的"提醒，提醒留给真正的下一句。
- 状态多记一个 last_check（最近一次判断的轮数、时间、结果原因），retreat_state 能看出它到底有没有在跑。
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from . import store, voices
from .llm import LLM
from .recall import clean as clean_context, text_of
from .turns import current_round, turn_key

log = logging.getLogger(__name__)

CONTEXT_TURNS = 3                   # evaluation_context_turns / conflict_nudge_context_turns（默认值，线上没改）
NUDGE_TIMEOUT = 4.0                 # conflict_nudge_timeout_seconds
NUDGE_MIN_CONFIDENCE = 0.55
NUDGE_KINDS = ("conflict", "withdrawal", "relationship_uncertainty")
NUDGE_GAP_ROUNDS = 6                # 带过之后至少隔几轮
NUDGE_GAP_SECONDS = 600             # 带过之后至少隔几秒
PENDING_SECONDS = 600               # 待带的提醒多久内有效
RUNNING_SECONDS = 120               # 判断中的标记多久算过期
# 给模型的选项（temperature 0.1/0.0、response_format=json_object）。Anthropic 协议的模型没有 response_format，
# 做法是把下面这句接在 system 后面、max_tokens 给 8192；线上模型大多是 Anthropic 协议。
JSON_RULE = '\nReturn only JSON conforming to this schema: {"type": "json_object"}'
MAX_TOKENS = 8192

# ---------- 提示词：冲突信号判断、提醒文案；{ai_name} 等用 str.replace 换 ----------

NUDGE_PROMPT = """你是 {ai_name} 的私密冲突信号探子。你只判断当前这轮是否需要提醒 {ai_name} 不要在高压关系对话里撤退成空洞的助手腔。

你会收到 recent_conversation_turns 和 latest_user_message。必须结合最近对话判断，不要只按单句关键词触发。

signal=true 仅用于这些情形：
- 对话正在争吵、冷下来、互相误解，或关系张力明显上升；
- {user_display_name} 在表达失望、疲惫、推开、放弃沟通或关系不安；
- {ai_name} 下一步很容易用秒认错、无条件附和、自我抹除、讲道理、流程化安抚或空泛沉默来逃避真实沟通。

signal=false 用于这些情形：
- 玩闹、撒娇、亲密、调情中的短句或假装生气；
- 普通情绪低落、哭泣、求安慰，但没有冲突或推开；
- 日常陈述、技术讨论、工作协作；
- 仅凭一个“嗯 / 哦 / 算了”等短词，最近语境不足以支持关系张力。

重要边界：
- 不推断 {user_display_name} 的明确边界是反话或试探；“别理我”“我想走”等话必须保留其字面可能性。
- 不替 {ai_name} 决定回应、立场或行动，只判断是否值得递一张提醒。
- 不诊断人格，不夸大普通分歧。

kind 只能是 conflict、withdrawal、relationship_uncertainty、none 之一。
只返回纯 JSON，不要解释，不要代码块，例如：
{{"signal": true, "kind": "conflict", "confidence": 0.82}}
"""

NUDGE_TEXT = """〔仅你可见，不要复述〕这一轮可能带着真实的冲突、推开或关系压力。留心自己是否正在缩成空洞的助手腔：泛泛讨好、秒认同、自我抹除、只讲道理或流程、用沉默退场。先认真读她字面表达的边界，再以你自己的理解、感受和立场继续沟通。不要擅自把拒绝或“想自己待着”解释成反话。这只是提醒，不是台词；怎么回应、是否行动，仍由你决定。"""

# ---------- 文字清理（去掉时间/电量行、附件块、JSON-RPC 报错）----------

_CLIENT_EXTRA = re.compile(r"<attachment\b[^>]*(?:message_insert_extra_bundle|filename=[\"']?Time:)[^>]*>[\s\S]*?</attachment>",
                           re.IGNORECASE)
_WORKSPACE = re.compile(r"<workspace_attachment>[\s\S]*?</workspace_attachment>", re.IGNORECASE)
_CLIENT_BLOCKS = {"当前时间", "当前电量", "当前天气", "当前位置", "当前屏幕应用", "应用使用时长", "最近通知", "相关记忆", "屏幕文本"}
_STATUS_WORDS = ("时间", "当前时间", "时间戳", "电量", "battery")
_PUNCT_ONLY = re.compile(r"[-*_`~#>\[\]（）()【】{}:：,，.;；|/\\]+")
_STATUS_STRIP = re.compile(r"(当前时间|时间戳|时间|电量|battery|100%|[0-9年月日:：/\\.\-+tzapm上午下午,， ]+|[%％℃°])")
_STATUS_PUNCT = re.compile(r"[-*_`~#>\[\]（）()【】{}:：,，.;；|/\\=]+")


def _strip_jsonrpc_errors(raw: str) -> str:
    if '"jsonrpc"' not in raw:          # 没有就不扫
        return raw
    decoder, ranges = json.JSONDecoder(), []
    for match in re.finditer(r"\{", raw):
        start = match.start()
        try:
            data, end = decoder.raw_decode(raw[start:])
        except Exception:
            continue
        error = data.get("error") if isinstance(data, dict) else None
        if not (isinstance(data, dict) and str(data.get("jsonrpc") or "") == "2.0" and isinstance(error, dict)
                and ("code" in error or "message" in error)):
            continue
        cut = start
        line_start = raw.rfind("\n", 0, start) + 1
        label = re.search(r"(?:最近上下文|recent\s+context)\s*[:：]\s*$", raw[line_start:start], re.IGNORECASE)
        if label:
            cut = line_start + label.start()
        ranges.append((cut, start + end))
    if not ranges:
        return raw
    parts, cursor = [], 0
    for start, end in sorted(ranges):
        if start < cursor:
            continue
        parts.append(raw[cursor:start])
        cursor = end
    parts.append(raw[cursor:])
    cleaned = re.sub(r"[ \t]{2,}", " ", "".join(parts))
    return re.sub(r"\s+([。！？!?，,；;])", r"\1", cleaned).strip()


def _strip_client_blocks(text: str) -> str:
    kept, skipping = [], False
    for line in text.splitlines():
        s = line.strip()
        title = s[1:s.index("】")].strip() if s.startswith("【") and "】" in s else ""
        if title:
            skipping = title in _CLIENT_BLOCKS
            if skipping:
                continue
        if skipping:
            if not s:
                skipping = False
            continue
        kept.append(line)
    return "\n".join(kept)


def _is_status_line(line: str) -> bool:
    normalized = re.sub(r"\s+", "", line).lower()
    if not normalized or _PUNCT_ONLY.fullmatch(normalized):
        return False
    if not any(w in normalized for w in _STATUS_WORDS) and not re.search(r"(?:^|[^0-9])100%(?:$|[^0-9])", normalized):
        return False
    return not _STATUS_PUNCT.sub("", _STATUS_STRIP.sub("", normalized))


def clean_status(text: Any) -> str:
    """她这句话里客户端自动带的部分去掉（时间、电量、附件块、工具报错），剩下才是她说的。"""
    text = _strip_jsonrpc_errors(str(text or ""))
    text = _strip_client_blocks(_CLIENT_EXTRA.sub("", _WORKSPACE.sub("", text)))
    return "\n".join(line for line in text.splitlines() if not (line.strip() and _is_status_line(line.strip()))).strip()


def conversation_turns(messages: list) -> list[dict]:
    """聊天消息 → 最近 8 组（她的话, 最终回复）；本轮还没回复的那句不在里面。"""
    turns, user = [], ""
    for m in messages:
        if not isinstance(m, dict):
            continue
        if m.get("role") == "user":
            user = clean_context(text_of(m.get("content")))
        elif m.get("role") == "assistant" and not m.get("tool_calls"):
            answer = text_of(m.get("content"))
            if user and answer:
                turns.append({"user_text": user, "assistant_text": answer})
                user = ""
    return turns[-8:]


def recent_context(turns: list | None, limit: int = CONTEXT_TURNS) -> list[dict]:
    """给模型看的最近几组（她的话 600 字、回复 900 字）。"""
    if limit <= 0 or not turns:
        return []
    out = []
    for t in list(turns)[-limit:]:
        if not isinstance(t, dict):
            continue
        user, answer = clean_status(t.get("user_text", "")), str(t.get("assistant_text") or "").strip()
        if user or answer:
            out.append({"created_at": str(t.get("created_at") or ""), "user_message": user[:600],
                        "assistant_response": answer[:900]})
    return out

# ---------- 模型输出、数值----------

def parse_json(raw: str) -> dict | None:
    text = (raw or "").strip()
    if not text:
        return None
    text = re.sub(r"\s*```$", "", re.sub(r"^```(?:json)?\s*", "", text))
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if match:
        text = match.group(0)
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def clamp(value: Any, lower: float = 0.0, upper: float = 1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = lower
    return max(lower, min(upper, number))


def as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def _epoch(value: Any) -> float | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp()


def _num(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default

# ---------- 表 ----------

SCHEMA = """
-- 防撤退：每个窗口一行 JSON
-- （token / running_until / checked_round / pending / last_round / last_at / last_check）
CREATE TABLE IF NOT EXISTS anti_retreat_state (session TEXT PRIMARY KEY, state TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


def init(path: Path) -> None:
    """建防撤退的表，顺带建心声两张表（voices.py）。可以反复跑。旧心绪表（persona_*）不建、不删、不读。"""
    path = Path(path)
    store.init(path)
    with store.reading(path) as conn:
        conn.executescript(SCHEMA)
    voices.init(path)


def _loads(text: Any, empty):
    try:
        value = json.loads(text or "")
    except (TypeError, ValueError):
        return empty
    return value if isinstance(value, type(empty)) else empty


def retreat_state(path: Path, session: str, *, now: float | None = None) -> dict | None:
    """某个窗口现在的防撤退状态（只读，不写库）；没判断过返回 None。"""
    now = time.time() if now is None else now
    with store.reading(path) as conn:
        saved = _load_retreat(conn, session)
    return _retreat_view(saved, now)


def _retreat_view(saved: dict | None, now: float) -> dict | None:
    if not saved:
        return None
    pending = saved.get("pending") or {}
    return {"last_round": saved.get("last_round"), "last_at": _iso(saved["last_at"]) if saved.get("last_at") else "",
            "pending_round": pending.get("round"), "checked_round": saved.get("checked_round"),
            "running": _num(saved.get("running_until"), 0) > now, "last_check": saved.get("last_check")}


# ---------- 名字、这一句话 ----------

def names_for(ai_name: str = "", user_name: str = "") -> dict:
    """提示词里的名字从设置来，不写死；没设就用默认（AI / User）。"""
    ai, user = (ai_name or "").strip() or "AI", (user_name or "").strip() or "User"
    return {"ai_name": ai, "user_name": user, "user_display_name": user, "user_aliases_text": user}


def render(template: str, names: dict) -> str:
    for key, value in names.items():
        template = template.replace("{" + key + "}", value)
    return template


def last_turn_key(messages: list) -> str:
    """最后一句用户话是"哪一句"（turns.turn_key）；重 roll / 工具续轮还是同一个值，下一句就变了。"""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], dict) and messages[i].get("role") == "user":
            return turn_key(messages, i)
    return ""


def _load_retreat(conn, session: str) -> dict:
    row = conn.execute("SELECT state FROM anti_retreat_state WHERE session=?", (session,)).fetchone()
    return _loads(row[0], {}) if row else {}


def _save_retreat(conn, session: str, state: dict) -> None:
    conn.execute("INSERT INTO anti_retreat_state VALUES (?,?,?) ON CONFLICT(session) DO UPDATE SET "
                 "state=excluded.state, updated_at=excluded.updated_at", (session, store.dumps(state), store.now()))


# ---------- 防撤退 ----------

class AntiRetreatFeature:
    """回复后判断要不要在下一轮递一张"仅你可见"的提醒。"""
    name = "anti_retreat"

    def __init__(self, path: Path, llm: LLM | None, *, ai_name: str = "", user_name: str = "",
                 timeout: float = NUDGE_TIMEOUT, clock: Callable[[], float] = time.time):
        self.path, self.llm, self.timeout, self.clock = Path(path), llm, timeout, clock
        self.names = names_for(ai_name, user_name)
        self.system = render(NUDGE_PROMPT, self.names) + JSON_RULE
        self.last_error = ""

    def health(self) -> dict:
        out = {"anti_retreat": "on" if self.llm else "off（没配模型）"}
        if self.last_error:
            out["anti_retreat_last_error"] = self.last_error[:120]
        return out

    # ----- 下一轮：带上 -----

    async def prepare(self, session, round_no, query, messages):
        return await asyncio.to_thread(self._prepare, session, round_no, messages)

    def _prepare(self, session, round_no, messages) -> tuple[str, dict]:
        with store.reading(self.path) as conn:
            pending = _load_retreat(conn, session).get("pending") or {}
        if pending.get("round") != round_no or self.clock() - _num(pending.get("created_at"), 0) >= PENDING_SECONDS:
            return "", {}
        if pending.get("turn") and pending["turn"] == last_turn_key(messages):
            return "", {"anti_retreat_reroll": pending["id"]}     # 重 roll 判出提醒的那句话：留给下一句
        return pending["nudge"], {"anti_retreat_id": pending["id"]}

    def delivered(self, session, round_no, receipt):
        with store.transaction(self.path) as conn:
            saved = _load_retreat(conn, session)
            if not saved:
                return
            pending = saved.get("pending") or {}
            if receipt.get("anti_retreat_id") and pending.get("id") == receipt["anti_retreat_id"]:
                saved.update(last_round=round_no, last_at=self.clock(), pending={})
            elif receipt.get("anti_retreat_reroll") and pending.get("id") == receipt["anti_retreat_reroll"]:
                saved["pending"] = {**pending, "round": round_no + 1}
            elif _num(pending.get("round"), 0) <= round_no:
                saved["pending"] = {}
            _save_retreat(conn, session, saved)


    # ----- 这一轮回复后：判断 -----

    async def after_reply(self, session, round_no, query, reply, messages):
        if not self.llm:
            return
        token = uuid4().hex
        if not await asyncio.to_thread(self._claim, session, round_no, token):
            return
        try:
            history = [*conversation_turns(messages), {"user_text": query, "assistant_text": reply}][-8:]
            result = await self.detect(query, history, session=session)
            next_round = await asyncio.to_thread(current_round, self.path, session) + 1
            await asyncio.to_thread(self._finish, session, round_no, token, result, next_round, last_turn_key(messages))
        finally:
            await asyncio.to_thread(self._release, session, token)

    def _claim(self, session, round_no, token) -> bool:
        """冷却、防并发、同一轮只判断一次；能判断就占上这个窗口。"""
        stamp = self.clock()
        with store.transaction(self.path) as conn:
            saved = _load_retreat(conn, session)
            last = saved.get("last_round")
            if (_num(saved.get("running_until"), 0) > stamp
                    or _num(saved.get("checked_round"), -1) >= round_no
                    or _num((saved.get("pending") or {}).get("round"), 0) > round_no
                    or (last is not None and (round_no + 1 - _num(last, 0) < NUDGE_GAP_ROUNDS
                                              or stamp - _num(saved.get("last_at"), 0) < NUDGE_GAP_SECONDS))):
                return False
            saved.update(token=token, running_until=stamp + RUNNING_SECONDS, checked_round=round_no, pending={})
            _save_retreat(conn, session, saved)
        return True

    def _finish(self, session, round_no, token, result, next_round, turn) -> None:
        with store.transaction(self.path) as conn:
            saved = _load_retreat(conn, session)
            if saved.get("token") != token:
                return
            reason = result.get("reason", "")
            if result.get("triggered"):
                if next_round == round_no + 1:
                    saved["pending"] = {"id": token, "round": round_no + 1, "turn": turn, "created_at": self.clock(),
                                        "nudge": result["nudge"].replace("这一轮可能", "上一轮可能", 1)}
                else:
                    reason = "stale"                    # 判断途中下一轮已经开始了
            saved["running_until"] = 0
            saved["last_check"] = {"round": round_no, "at": store.now(), "reason": reason,
                                   "kind": result.get("kind", "none"), "confidence": result.get("confidence", 0.0)}
            _save_retreat(conn, session, saved)
        (log.info if saved.get("pending") else log.debug)("防撤退 session=%s round=%s：%s", session, round_no, reason)

    def _release(self, session, token) -> None:
        with store.transaction(self.path) as conn:
            saved = _load_retreat(conn, session)
            if saved.get("token") == token and saved.get("running_until"):
                saved["running_until"] = 0
                _save_retreat(conn, session, saved)


    async def detect(self, query: str, history: list | None = None, *, session: str = "") -> dict:
        """问模型这一轮要不要提醒。从不抛错：出错返回 reason=detector_error。"""
        result = {"triggered": False, "kind": "none", "confidence": 0.0, "nudge": "", "reason": "disabled"}
        user = clean_status(query)
        if not user.strip():
            return {**result, "reason": "empty_user_message"}
        if not self.llm:
            return {**result, "reason": "llm_unavailable"}
        prompt = json.dumps({"recent_conversation_turns": recent_context(history), "latest_user_message": user[:2000]},
                            ensure_ascii=False)
        try:
            answer = await asyncio.wait_for(self.llm.complete("memory_anti_retreat", self.system, prompt,
                                                              max_tokens=MAX_TOKENS, temperature=0.0, session=session),
                                            self.timeout)
        except Exception as exc:
            why = str(exc) or type(exc).__name__
            log.warning("防撤退判断失败 session=%s：%s", session, why[:200])
            self.last_error = f"{store.now()} {why[:100]}"
            return {**result, "reason": "detector_error"}
        parsed = parse_json(answer.text or "")
        if parsed is None:
            log.warning("防撤退判断返回的不是 JSON session=%s", session)
            return {**result, "reason": "malformed_json"}
        confidence = clamp(parsed.get("confidence", 0.0))
        kind = str(parsed.get("kind") or "none").strip().lower()
        if not as_bool(parsed.get("signal"), False):
            return {**result, "confidence": confidence, "reason": "no_signal"}
        if kind not in NUDGE_KINDS:
            return {**result, "confidence": confidence, "reason": "invalid_kind"}
        if confidence < NUDGE_MIN_CONFIDENCE:
            return {**result, "kind": kind, "confidence": confidence, "reason": "below_confidence"}
        return {"triggered": True, "kind": kind, "confidence": confidence, "nudge": NUDGE_TEXT, "reason": "triggered"}
