"""后台各项活用哪个模型：记忆页「模型」里能切换，存 task-models.json（和 models.json 同目录），改了下一次调用就生效。

每项的值：空 = 跟服务默认（环境变量 WEIMIAN_MODEL_<任务> / WEIMIAN_MODEL_BACKGROUND）；"off" = 停用（不调模型、不花钱）；
其它 = 模型公开名。备用模型 "fallback" 同理（空 = WEIMIAN_MODEL_BACKGROUND_FALLBACK，"off" = 不用备用）。
页面上选的模型后来被删了：当成没选，回到默认。
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from . import llm as llm_mod
from .models import Model

log = logging.getLogger(__name__)

# 页面上能切的（顺序就是显示顺序）；threads 默认不开，不放
TASKS = [("organize", "整理（脱水）", "每天凌晨把聊天切段写成事件，沉淀里的待选都从这来"),
         ("scene_evidence", "旧记忆原话回填", "默认用配置的整理模型定位原话，不用备用模型"),
         ("portrait", "认知", "每天按新记忆更新三份认知"),
         ("anti_retreat", "防撤退提醒", "每轮回复后判断要不要提醒他别往后缩"),
         ("reflect", "回头想一遍", "每天看几条很久没碰的旧记忆还成不成立，只改状态、留日志（默认停用）")]
DEFAULT_OFF = {"reflect"}     # 这些没在页面上选过模型就不跑（不跟后台默认模型），要开得明确选一个
OFF = "off"
EVIDENCE_DEFAULT = "[relay]claude-opus-5-5"
_lock = threading.Lock()


def path_for(models_file: Path) -> Path:
    return models_file.with_name("task-models.json")


def read(file: Path) -> dict[str, str]:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        log.error("%s 读不了，按默认", file)
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}


def save(file: Path, models: dict[str, Model], changes: dict) -> dict[str, str]:
    allowed = {t for t, _, _ in TASKS} | {"fallback"}
    with _lock:
        current = read(file)
        for key, value in changes.items():
            if key not in allowed:
                raise ValueError(f"没有这一项：{key}")
            value = str(value or "").strip()
            if value and value != OFF and value not in models:
                raise ValueError(f"没有这个模型：{value}")
            if value:
                current[key] = value
            else:
                current.pop(key, None)
        tmp = file.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, file)
    return current


class TaskLLM:
    """每次调用前看一眼设置，按当时选的模型走（主模型失败换备用）。停用或没配时为假（bool），调用方据此不跑。"""

    def __init__(self, task: str, database: Path, models: dict[str, Model], file: Path, env: dict | None = None):
        self.task, self.database, self.models, self.file = task, database, models, file
        self.env = os.environ if env is None else env

    def names(self) -> tuple[str, str]:
        """(主, 备)：选的值；空字符串表示没有。"""
        chosen = read(self.file)
        main = chosen.get(self.task, "")
        if main == OFF or (self.task in DEFAULT_OFF and main not in self.models):
            return "", ""
        if self.task == "scene_evidence":
            selected = main or self.env.get("WEIMIAN_MODEL_SCENE_EVIDENCE", "").strip() or EVIDENCE_DEFAULT
            return (selected if selected in self.models else ""), ""
        if main not in self.models:
            main = (self.env.get(f"WEIMIAN_MODEL_{self.task.upper()}", "").strip()
                    or self.env.get("WEIMIAN_MODEL_BACKGROUND", "").strip())
        back = chosen.get("fallback", "")
        if back != OFF and back not in self.models:
            back = self.env.get("WEIMIAN_MODEL_BACKGROUND_FALLBACK", "").strip()
        main = main if main in self.models else ""
        back = back if back in self.models and back != main else ""
        return main, back

    def resolve(self):
        main, back = self.names()
        if not main:
            return None
        primary = llm_mod.GatewayLLM(self.database, self.models[main])
        return llm_mod.FallbackLLM(primary, llm_mod.GatewayLLM(self.database, self.models[back])) if back else primary

    def __bool__(self) -> bool:
        return bool(self.names()[0])

    @property
    def model(self) -> str:
        return self.names()[0]

    async def complete(self, purpose, system, user, **kwargs):
        target = self.resolve()
        if target is None:
            raise llm_mod.LLMError("这项已停用或没配模型")
        return await target.complete(purpose, system, user, **kwargs)


def view(file: Path, models: dict[str, Model], env: dict | None = None) -> dict:
    env = os.environ if env is None else env
    chosen = read(file)
    default_bg = env.get("WEIMIAN_MODEL_BACKGROUND", "").strip()
    rows = []
    for task, label, note in TASKS:
        default = env.get(f"WEIMIAN_MODEL_{task.upper()}", "").strip() or (EVIDENCE_DEFAULT if task == "scene_evidence" else default_bg)
        if task in DEFAULT_OFF:
            default = ""
        value = chosen.get(task, "")
        rows.append({"task": task, "label": label, "note": note, "value": value if value == OFF or value in models else "",
                     "default": default if default in models else ""})
    back = chosen.get("fallback", "")
    fb_default = env.get("WEIMIAN_MODEL_BACKGROUND_FALLBACK", "").strip()
    return {"tasks": rows, "fallback": {"value": back if back == OFF or back in models else "",
                                        "default": fb_default if fb_default in models else ""},
            "models": sorted(models)}


def users(file: Path, models: dict[str, Model], name: str, env: dict | None = None) -> list[str]:
    """谁真正在用这个模型（删模型前拦截用）：选了就看选的，没选才看默认；停用的、选了别的模型的都不算。空名字没人用。"""
    name = (name or "").strip()
    if not name:
        return []
    v = view(file, models, env)

    def effective(row: dict) -> str:
        return "" if row["value"] == OFF else (row["value"] or row["default"])

    out = [r["label"] for r in v["tasks"] if effective(r) == name]
    if effective(v["fallback"]) == name:
        out.append("备用模型")
    return out
