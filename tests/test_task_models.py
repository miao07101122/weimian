"""记忆页「模型」：后台各项（整理/认知/防撤退）用哪个模型能切换、能停用，改了下一次调用就生效。"""
import asyncio
import dataclasses

import pytest

from weimian_memory import task_models
from weimian_memory.llm import FallbackLLM, GatewayLLM, LLMError
from weimian_memory.models import Model
from tests.memory_page_demo import TOKEN, client

A = Model("a", "anthropic", "https://relay.example/v1", "a", "sk-x")
B = dataclasses.replace(A, name="b")
MODELS = {"a": A, "b": B}
ENV = {"WEIMIAN_MODEL_BACKGROUND": "a", "WEIMIAN_MODEL_BACKGROUND_FALLBACK": "b"}


def test_default_switch_and_off(tmp_path):
    f = tmp_path / "task-models.json"
    t = task_models.TaskLLM("organize", tmp_path / "m.db", MODELS, f, ENV)
    assert bool(t) and t.model == "a" and isinstance(t.resolve(), FallbackLLM)
    task_models.save(f, MODELS, {"organize": "b"})
    assert t.model == "b" and isinstance(t.resolve(), GatewayLLM)        # 主=备用时不再套备用
    task_models.save(f, MODELS, {"fallback": "off", "organize": "a"})
    assert isinstance(t.resolve(), GatewayLLM)
    task_models.save(f, MODELS, {"organize": "off"})
    assert not t and t.resolve() is None
    with pytest.raises(LLMError):
        asyncio.run(t.complete("p", "s", "u"))
    task_models.save(f, MODELS, {"organize": ""})                       # 清空 = 回到默认
    assert t.model == "a"
    with pytest.raises(ValueError):
        task_models.save(f, MODELS, {"organize": "nope"})
    with pytest.raises(ValueError):
        task_models.save(f, MODELS, {"chat": "a"})


def test_removed_model_falls_back_to_default(tmp_path):
    f = tmp_path / "task-models.json"
    task_models.save(f, MODELS, {"portrait": "b"})
    t = task_models.TaskLLM("portrait", tmp_path / "m.db", {"a": A}, f, ENV)
    assert t.model == "a"


def test_evidence_uses_only_explicit_model(tmp_path):
    settings = tmp_path / "task-models.json"
    locator = task_models.TaskLLM("scene_evidence", tmp_path / "db", MODELS, settings, ENV)
    assert not locator
    with_relay = {**MODELS, "[relay]claude-opus-5-5": dataclasses.replace(A, name="[relay]claude-opus-5-5")}
    configured = task_models.TaskLLM("scene_evidence", tmp_path / "db", with_relay, settings, ENV)
    assert configured.names() == ("[relay]claude-opus-5-5", "")
    rows = task_models.view(settings, with_relay, ENV)["tasks"]
    assert next(row["default"] for row in rows if row["task"] == "scene_evidence") == configured.model
    task_models.save(settings, MODELS, {"scene_evidence": "a", "fallback": "b"})
    assert locator.names() == ("a", "")
    assert isinstance(locator.resolve(), GatewayLLM)


def test_page_shows_selects_and_saves(tmp_path):
    c, _ = client(tmp_path)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    home = {**auth, "Origin": "https://w.example", "X-Weimian-Browser-Host": "w.example"}
    with c:
        page = c.get("/memory/models", headers=auth).text
        assert "后台各项用哪个模型" in page and 'data-task-model="organize"' in page and "停用" in page
        r = c.post("/memory/api/models/tasks", json={"organize": "off"}, headers=home)
        assert r.json() == {"saved": {"organize": "off"}}
        assert c.post("/memory/api/models/tasks", json={"organize": "nope"}, headers=home).status_code == 400
        assert (tmp_path / "task-models.json").exists()


def test_users_only_counts_models_really_in_use(tmp_path):
    """删模型的拦截：没人用的（含停用、换成别的后的默认模型、空名字）能删，真正在用的拦住。"""
    from weimian_memory import task_models as tm
    from weimian_memory.models import Model
    ms = {n: Model(n, "openai", "https://a.example/v1", n, "k") for n in ("a", "b", "c")}
    f = tmp_path / "task-models.json"
    env = {"WEIMIAN_MODEL_BACKGROUND": "a", "WEIMIAN_MODEL_BACKGROUND_FALLBACK": "b"}
    assert "整理（脱水）" in tm.users(f, ms, "a", env)          # 没选 = 跟默认，默认确实在用
    assert tm.users(f, ms, "b", env) == ["备用模型"]
    assert tm.users(f, ms, "c", env) == []                       # 什么都没配：可删
    assert tm.users(f, ms, "", env) == [] and tm.users(f, ms, "  ", env) == []
    tm.save(f, ms, {**{t: "off" for t, _, _ in tm.TASKS}, "fallback": "off"})
    assert tm.users(f, ms, "a", env) == [] and tm.users(f, ms, "b", env) == []   # 全停用：默认模型没人用
    tm.save(f, ms, {"organize": "c"})
    assert tm.users(f, ms, "c", env) == ["整理（脱水）"]           # 选了它：拦
    assert tm.users(f, ms, "a", env) == []                       # 换成别的后默认不算在用
