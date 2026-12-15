"""Home 请求头的约定（见工作区 docs/weimian/interfaces.md 2.1）。"""
from __future__ import annotations

import re
from dataclasses import dataclass

REROLL = re.compile(r"^(?P<base>.+)-reroll-[0-9a-f]{8,64}$")
AUTONOMY = "ayu-home-autonomy"
# 这些调用方不召回、不存原话，只转发
PASSTHROUGH = frozenset({
    "memory-generation", "code-assistant", "code-task-review",
    "ayu-home-vision", "ayu-home-xhs-vision", "ayu-home-video-vision",
    "ayu-home-vision-test", "ayu-home-chat-test",
})
PURPOSES = {
    "ayu-home-autonomy": "autonomy", "code-assistant": "code_assistant", "code-task-review": "code_assistant",
    "ayu-home-vision": "vision", "ayu-home-xhs-vision": "vision", "ayu-home-video-vision": "vision",
    "ayu-home-vision-test": "test", "ayu-home-chat-test": "test", "ayu-home-group-chat": "group_chat",
    "memory-generation": "memory_generation",
}


@dataclass(frozen=True)
class CallContext:
    session: str      # 去掉 -reroll- 后缀的窗口 ID
    reroll: bool
    caller: str       # X-Weimian-Internal-Caller，没有就是空
    memory: bool      # 走记忆路径（召回 + 存原话）
    purpose: str      # 用量分类
    home_archive: bool = False

    @property
    def autonomy(self) -> bool:
        return self.session == AUTONOMY


def context_from_headers(session_header: str | None, caller_header: str | None) -> CallContext:
    raw = (session_header or "").strip()
    caller = (caller_header or "").strip()
    match = REROLL.match(raw)
    session = match.group("base") if match else raw
    if session.startswith("ayu-home-plan"):
        purpose = "plan"
    elif caller:
        purpose = PURPOSES.get(caller, "other")
    else:
        purpose = "chat"
    return CallContext(session=session, reroll=bool(match), caller=caller,
                       memory=caller not in PASSTHROUGH, purpose=purpose)
