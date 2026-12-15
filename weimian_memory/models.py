"""模型清单：公开名 → 中转站地址、真实模型名、协议。

清单文件是 JSON 数组，每项：
  {"name": "claude-relay-a", "protocol": "anthropic",
   "base_url": "https://…/v1", "model": "claude-opus-5-5",
   "api_key_env": "KEY_RELAY_A", "prompt_cache": "explicit", "cache_ttl": "5m",
   "timeout_seconds": 120}
密钥只写环境变量名，真正的值放 .env（root 600）。
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Model:
    name: str
    protocol: str            # "anthropic" | "openai"
    base_url: str            # 含 /v1，不带结尾斜杠
    model: str               # 发给中转站的真实模型名
    api_key: str
    prompt_cache: str = ""   # "explicit"（Anthropic 显式缓存断点）或空
    cache_ttl: str = ""      # "1h" 才写 ttl，其余用默认 5 分钟
    timeout_seconds: float = 120
    custom: bool = False     # 记忆页「模型」里自己加的（存在 custom-models.json，key 直接写在里面，文件 600）

    @property
    def host(self) -> str:
        return urlparse(self.base_url).hostname or ""


def load_models(path: Path, env: dict[str, str] | None = None) -> dict[str, Model]:
    env = os.environ if env is None else env
    if not path.exists():
        log.warning("模型清单 %s 不存在，/v1/models 为空", path)
        return {}
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("模型清单必须是 JSON 数组")
    models: dict[str, Model] = {}
    for item in items:
        name = str(item.get("name") or "").strip()
        protocol = str(item.get("protocol") or "").strip()
        base_url = str(item.get("base_url") or "").strip().rstrip("/")
        if not name or name in models:
            raise ValueError(f"模型名为空或重复：{name!r}")
        if protocol not in {"anthropic", "openai"}:
            raise ValueError(f"{name}: protocol 只能是 anthropic 或 openai")
        if urlparse(base_url).scheme not in {"http", "https"}:
            raise ValueError(f"{name}: base_url 不是 http(s) 地址")
        key_env = str(item.get("api_key_env") or "").strip()
        api_key = env.get(key_env, "").strip() if key_env else ""
        if not api_key:
            # 缺一个 key 不拖垮整个服务，只是这个模型不可用
            log.warning("%s: 环境变量 %s 没有值，跳过", name, key_env or "(未写)")
            continue
        models[name] = Model(
            name=name,
            protocol=protocol,
            base_url=base_url,
            model=str(item.get("model") or name),
            api_key=api_key,
            prompt_cache=str(item.get("prompt_cache") or "").strip().lower(),
            cache_ttl=str(item.get("cache_ttl") or "").strip(),
            timeout_seconds=float(item.get("timeout_seconds") or 120),
        )
    return models


# ---------- 记忆页「模型」里自己加的 ----------

def custom_path(models_file: Path) -> Path:
    return models_file.with_name("custom-models.json")


def _read_custom(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        log.error("%s 读不了，自己加的模型这次不加载", path)
        return []
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _write_custom(path: Path, items: list[dict]) -> None:
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _custom_model(item: dict) -> Model | None:
    name, base_url, key = (str(item.get(k) or "").strip() for k in ("name", "base_url", "api_key"))
    protocol = str(item.get("protocol") or "")
    if not name or not key or protocol not in {"anthropic", "openai"} or urlparse(base_url).scheme not in {"http", "https"}:
        return None
    return Model(name=name, protocol=protocol, base_url=base_url.rstrip("/"), model=str(item.get("model") or name), api_key=key,
                 prompt_cache=str(item.get("prompt_cache") or ""), timeout_seconds=float(item.get("timeout_seconds") or 120),
                 custom=True)


def load_custom(models_file: Path, models: dict[str, Model]) -> None:
    """把自己加的并进 models（和清单重名的不覆盖清单）；页面上删掉的清单模型去掉。"""
    drop_hidden(models_file, models)
    for item in _read_custom(custom_path(models_file)):
        model = _custom_model(item)
        if model and model.name not in models:
            models[model.name] = model


def add_custom(models_file: Path, models: dict[str, Model], *, base_url: str, api_key: str, protocol: str,
               names: list[str], prompt_cache: bool = True, alias: str = "") -> list[str]:
    """加几个模型，马上能用。返回加进去的公开名。

    alias（自定义名称）：只选一个模型时就用它当名字；选了多个时接在每个模型名后面（模型名-alias）。
    填了 alias 时名字被占用会报错说清楚；没填时公开名就是模型名，重名在后面加 @域名，这个渠道的这个模型已经有了就跳过。
    """
    base_url = base_url.strip().rstrip("/")
    host = urlparse(base_url).hostname or ""
    alias = alias.strip()
    if urlparse(base_url).scheme not in {"http", "https"} or not host:
        raise ValueError("地址要以 http:// 或 https:// 开头")
    if protocol not in {"anthropic", "openai"}:
        raise ValueError("协议只能是 anthropic 或 openai")
    if not api_key.strip():
        raise ValueError("key 没填")
    if len(alias) > 60:
        raise ValueError("自定义名称太长（最多 60 个字）")
    wanted = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
    items, added = _read_custom(custom_path(models_file)), []
    for raw in wanted:
        if alias:
            name = alias if len(wanted) == 1 else f"{raw}-{alias}"
            if name in models:
                raise ValueError(f"名称「{name}」已经有了，换一个自定义名称")
        else:
            if any(m.base_url == base_url and m.model == raw for m in models.values()):
                continue                       # 这个渠道的这个模型已经有了
            name = raw if raw not in models else f"{raw}@{host}"
            if name in models:
                continue
        item = {"name": name, "protocol": protocol, "base_url": base_url, "model": raw, "api_key": api_key.strip(),
                "prompt_cache": "explicit" if prompt_cache and protocol == "anthropic" else ""}
        items.append(item)
        models[name] = _custom_model(item)
        added.append(name)
    if added:
        _write_custom(custom_path(models_file), items)
    return added


def hidden_path(models_file: Path) -> Path:
    return models_file.with_name("hidden-models.json")


def hidden(models_file: Path) -> set[str]:
    """清单里原有、但在记忆页删掉的模型名（清单文件不动，加载时跳过）。"""
    try:
        items = json.loads(hidden_path(models_file).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return set()
    return {i for i in items if isinstance(i, str)} if isinstance(items, list) else set()


def drop_hidden(models_file: Path, models: dict[str, Model]) -> None:
    for name in hidden(models_file):
        models.pop(name, None)


def remove_custom(models_file: Path, models: dict[str, Model], name: str) -> bool:
    """自己加的从 custom-models.json 删掉；清单里原有的记进 hidden-models.json（清单和 key 不动，想恢复删那一行）。"""
    model = models.get(name)
    if model is None:
        return False
    if model.custom:
        _write_custom(custom_path(models_file), [i for i in _read_custom(custom_path(models_file)) if i.get("name") != name])
    else:
        names = sorted(hidden(models_file) | {name})
        _write_custom(hidden_path(models_file), names)
    del models[name]
    return True
