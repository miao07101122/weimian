"""记忆页「模型」：自己加渠道的模型（存 custom-models.json，600）、马上能用、只能删自己加的、key 不回显。"""
import json
import stat

import httpx
import pytest

from weimian_memory import models as model_list
from weimian_memory.web import model_admin
from tests.memory_page_demo import TOKEN, client

AUTH = {"Authorization": f"Bearer {TOKEN}"}
HOME = {**AUTH, "Origin": "https://weimian.example", "X-Weimian-Browser-Host": "weimian.example"}
KEY = "sk-test-secret-value"


@pytest.fixture
def demo(tmp_path):
    c, _ = client(tmp_path)
    with c:
        yield c, tmp_path


def add(c, names, **more):
    body = {"base_url": "https://relay.example/v1/", "api_key": KEY, "protocol": "anthropic", "names": names, **more}
    return c.post("/memory/api/models/add", json=body, headers=HOME)


def test_add_shows_up_everywhere_and_key_is_never_shown(demo):
    c, tmp = demo
    assert add(c, ["claude-opus-5-5", "claude-opus-5-5", " "]).json() == {"added": ["claude-opus-5-5"]}
    assert [m["id"] for m in c.get("/v1/models", headers=AUTH).json()["data"]] == ["claude-opus-5-5"]
    listed = c.get("/memory/api/models", headers=AUTH).json()["models"]
    assert listed == [{"name": "claude-opus-5-5", "host": "relay.example", "model": "claude-opus-5-5",
                       "protocol": "anthropic", "cache": True, "custom": True}]
    page = c.get("/memory/models", headers=AUTH).text
    assert "claude-opus-5-5" in page and "自己加的" in page and KEY not in page
    assert KEY not in json.dumps(listed)
    saved = tmp / "custom-models.json"
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert json.loads(saved.read_text())[0]["base_url"] == "https://relay.example/v1"


def test_same_name_from_another_channel_gets_host_suffix_and_survives_restart(demo):
    c, tmp = demo
    add(c, ["m1"])
    again = c.post("/memory/api/models/add", headers=HOME, json={
        "base_url": "https://other.example/v1", "api_key": KEY, "protocol": "openai", "names": ["m1"]}).json()
    assert again == {"added": ["m1@other.example"]}
    assert add(c, ["m1"]).json() == {"added": []}                      # 同一个渠道再加一次：不重复
    loaded: dict = {}
    model_list.load_custom(tmp / "none.json", loaded)                  # 重启后还在
    assert sorted(loaded) == ["m1", "m1@other.example"]
    assert loaded["m1@other.example"].model == "m1" and loaded["m1@other.example"].prompt_cache == ""
    assert loaded["m1"].api_key == KEY and loaded["m1"].custom


def test_remove_only_custom_and_bad_input_is_refused(demo):
    c, tmp = demo
    add(c, ["m1"])
    assert c.post("/memory/api/models/remove", json={"name": "nope"}, headers=HOME).status_code == 400
    for blank in ("", "  "):
        assert c.post("/memory/api/models/remove", json={"name": blank}, headers=HOME).status_code == 400
    assert c.post("/memory/api/models/remove", json={"name": "m1"}, headers=HOME).json() == {"removed": True}
    assert c.get("/v1/models", headers=AUTH).json()["data"] == []
    assert json.loads((tmp / "custom-models.json").read_text()) == []
    assert add(c, []).status_code == 400
    assert add(c, ["m"], base_url="ftp://x").status_code == 400
    assert add(c, ["m"], api_key=" ").status_code == 400
    assert add(c, ["m"], protocol="other").status_code == 400
    assert c.post("/memory/api/models/add", json={"names": ["m"]}, headers={**AUTH, "Origin": "https://evil.example",
                  "X-Weimian-Browser-Host": "weimian.example"}).status_code == 403
    assert c.get("/memory/api/models").status_code == 401


def test_manifest_models_can_be_hidden_and_stay_hidden(tmp_path):
    listed = {"base": model_list.Model("base", "openai", "https://a.example/v1", "base", "k")}
    assert model_list.remove_custom(tmp_path / "models.json", listed, "base") is True
    assert "base" not in listed
    again = {"base": model_list.Model("base", "openai", "https://a.example/v1", "base", "k")}
    model_list.load_custom(tmp_path / "models.json", again)              # 重启后还是删掉的
    assert again == {}
    assert model_list.remove_custom(tmp_path / "models.json", {}, "nope") is False


def fetch(handler, base="https://relay.example/v1", key=KEY):
    import asyncio

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await model_admin.fetch_names(http, base, key)
    return asyncio.run(run())


def test_fetch_names_reads_the_channel_list_and_explains_failures():
    def ok(request):
        assert request.url == "https://relay.example/v1/models" and request.headers["authorization"] == f"Bearer {KEY}"
        return httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}, {"id": ""}, "junk"]})
    assert fetch(ok) == ["a", "b"]
    for handler, word in ((lambda r: httpx.Response(401, json={}), "不认这个 key"),
                          (lambda r: httpx.Response(200, text="<html>"), "不是模型列表"),
                          (lambda r: httpx.Response(200, json={"data": []}), "没有返回任何模型"),
                          (lambda r: httpx.Response(500), "500")):
        with pytest.raises(ValueError, match=word):
            fetch(handler)
    with pytest.raises(ValueError, match="加上 /v1"):
        fetch(lambda r: httpx.Response(404), base="https://relay.example")
    with pytest.raises(ValueError, match="http"):
        fetch(ok, base="relay.example/v1")


def test_custom_name_lets_the_same_model_be_added_again(demo):
    c, tmp = demo
    add(c, ["m1"])
    assert add(c, ["m1"]).json() == {"added": []}                              # 不填名称：同渠道同模型跳过
    assert add(c, ["m1"], alias=" m1-备用 ").json() == {"added": ["m1-备用"]}     # 填了就能再加一份
    assert add(c, ["m1", "m2"], alias="b").json() == {"added": ["m1-b", "m2-b"]}
    taken = add(c, ["m2"], alias="m1-备用")
    assert taken.status_code == 400 and "已经有了" in taken.json()["detail"]
    assert add(c, ["m2"], alias="x" * 61).status_code == 400
    listed = {m["name"]: m["model"] for m in c.get("/memory/api/models", headers=AUTH).json()["models"]}
    assert listed == {"m1": "m1", "m1-备用": "m1", "m1-b": "m1", "m2-b": "m2"}
    page = c.get("/memory/models", headers=AUTH).text
    assert 'name="alias"' in page and "实际模型 m1" in page
