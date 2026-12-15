"""/weimian/tools/{name} 的 HTTP 外壳：认证、状态码、返回格式（interfaces.md 2.2）。"""
import json

from fastapi.testclient import TestClient

from weimian_memory import store
from weimian_memory.app import create_app
from weimian_memory.config import Settings
from tests.tool_helpers import make

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def client_for(tmp_path):
    tools = make(tmp_path)
    data = tools.path.parent
    tools.path.rename(data / "weimian-memory.sqlite3")
    tools.path = tools.index.path = data / "weimian-memory.sqlite3"
    app = create_app(Settings(api_token=TOKEN, data_dir=data, models_file=data / "none.json"),
                     models={}, tools=tools, fill_every=0)
    return TestClient(app), tools


def test_auth_and_unknown_tool(tmp_path):
    client, _ = client_for(tmp_path)
    with client:
        assert client.post("/weimian/tools/search", json={"query": "x"}).status_code == 401
        assert client.post("/weimian/tools/search", json={"query": "x"},
                           headers={"Authorization": "Bearer nope"}).status_code == 401
        assert client.post("/weimian/tools/drop_everything", json={}, headers=AUTH).status_code == 404


def test_mcp_style_wrapper_and_errors(tmp_path):
    client, _ = client_for(tmp_path)
    with client:
        ok = client.post("/weimian/tools/search", json={"query": "躲雨"}, headers=AUTH)
        assert ok.status_code == 200 and ok.json()["isError"] is False
        payload = json.loads(ok.json()["content"][0]["text"])
        assert payload["items"][0]["id"] == "scene:scene_a"
        bad = client.post("/weimian/tools/read", json={"bucket_id": "scene:nope"}, headers=AUTH)
        assert bad.status_code == 400 and "没有这条记忆" in bad.json()["detail"]
        conflict = client.post("/weimian/tools/edit_memory", json={"id": "scene_self", "status": "archived", "reason": "x"},
                               headers=AUTH)
        assert conflict.status_code == 409 and "只能改 title 和 body" in conflict.json()["detail"]
        no_key = client.post("/weimian/tools/write", json={"content": "x", "tags": ["y"]}, headers=AUTH)
        assert no_key.status_code == 400 and no_key.json()["detail"] == "Idempotency-Key required"
        written = client.post("/weimian/tools/write", json={"content": "今天吃了火锅", "tags": ["火锅"]},
                              headers={**AUTH, "Idempotency-Key": "tool-call-1"})
        assert json.loads(written.json()["content"][0]["text"])["status"] == "saved"
        assert client.post("/weimian/tools/search", content=b"not json", headers=AUTH).status_code == 400


def test_health_reports_vector_queue(tmp_path):
    client, tools = client_for(tmp_path)
    with client:
        health = client.get("/health").json()
        assert health["embedding"] == "on" and health["vectors_pending"] == 4
        with store.transaction(tools.path) as conn:
            conn.execute("UPDATE vector_pending SET attempts=2, last_error='向量模型返回 HTTP 503' WHERE memory_id='scene_a'")
        assert client.get("/health").json()["vectors_failing"] == {"count": 1, "last_error": "向量模型返回 HTTP 503"}
