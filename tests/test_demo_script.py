"""scripts/demo.py：离线渲染能跑通，有目录页，页面里只有设置里的演示名。"""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo.py"


def load():
    spec = importlib.util.spec_from_file_location("weimian_demo_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_demo_renders_pages_and_index(tmp_path):
    demo = load()
    assert demo.main([str(tmp_path)]) == 0
    index = (tmp_path / demo.INDEX).read_text(encoding="utf-8")
    pages = [p for p in tmp_path.rglob("*.html") if p.name != demo.INDEX]
    assert len(pages) >= 5
    assert index.count("<li>") == len(pages)
    for p in pages:
        text = p.read_text(encoding="utf-8")
        assert "阿沧" not in text and "小舟" not in text, p   # 名字只从设置来
