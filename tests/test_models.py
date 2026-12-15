import json

import pytest

from weimian_memory.config import load_settings
from weimian_memory.models import load_models


def write(tmp_path, items):
    path = tmp_path / "models.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def test_loads_models_and_skips_missing_keys(tmp_path):
    path = write(tmp_path, [
        {"name": "a", "protocol": "anthropic", "base_url": "https://x.example/v1/", "model": "real-a",
         "api_key_env": "KEY_A", "prompt_cache": "explicit", "cache_ttl": "1h"},
        {"name": "b", "protocol": "openai", "base_url": "https://y.example/v1", "api_key_env": "KEY_MISSING"},
    ])
    models = load_models(path, env={"KEY_A": "sk-aaa"})
    assert list(models) == ["a"]
    a = models["a"]
    assert a.base_url == "https://x.example/v1" and a.model == "real-a" and a.host == "x.example"
    assert a.api_key == "sk-aaa" and a.prompt_cache == "explicit" and a.cache_ttl == "1h"


@pytest.mark.parametrize("item", [
    {"name": "a", "protocol": "grpc", "base_url": "https://x/v1", "api_key_env": "K"},
    {"name": "a", "protocol": "openai", "base_url": "file:///etc/passwd", "api_key_env": "K"},
    {"name": "", "protocol": "openai", "base_url": "https://x/v1", "api_key_env": "K"},
])
def test_rejects_bad_entries(tmp_path, item):
    with pytest.raises(ValueError):
        load_models(write(tmp_path, [item]), env={"K": "v"})


def test_rejects_duplicates(tmp_path):
    item = {"name": "a", "protocol": "openai", "base_url": "https://x/v1", "api_key_env": "K"}
    with pytest.raises(ValueError):
        load_models(write(tmp_path, [item, item]), env={"K": "v"})


def test_settings_require_token():
    with pytest.raises(RuntimeError):
        load_settings({"WEIMIAN_MEMORY_TOKEN": "short"})
    s = load_settings({"WEIMIAN_MEMORY_TOKEN": "x" * 20, "WEIMIAN_MEMORY_DATA": "/tmp/wm"})
    assert str(s.database) == "/tmp/wm/weimian-memory.sqlite3" and s.anthropic_max_tokens == 1024
