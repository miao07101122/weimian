"""离线演示：用虚构数据把记忆管理页渲染成静态 HTML，浏览器直接打开就能看。

不起服务、不联网、不需要任何密钥。数据全部来自 tests/memory_page_demo.py（演示名 阿澈 / 小满）。

  python scripts/demo.py [OUT_DIR]      # 默认 ./demo-out，完成后打开 OUT_DIR/demo-index.html
"""
from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.memory_page_demo import AI, USER, dump  # noqa: E402

INDEX = "demo-index.html"


def write_index(out: Path) -> list[Path]:
    pages = sorted(p for p in out.rglob("*.html") if p.name != INDEX)
    items = "\n".join(
        f'    <li><a href="{html.escape(p.relative_to(out).as_posix())}">'
        f"{html.escape(p.relative_to(out).as_posix())}</a></li>"
        for p in pages
    )
    (out / INDEX).write_text(
        "<!doctype html>\n<meta charset=\"utf-8\">\n<title>未眠记忆 · 离线演示</title>\n"
        "<h1>未眠记忆 · 离线演示</h1>\n"
        f"<p>以下页面由虚构数据生成（AI：{html.escape(AI)}，用户：{html.escape(USER)}），"
        "不含任何真实聊天内容。</p>\n"
        f"<ul>\n{items}\n</ul>\n",
        encoding="utf-8",
    )
    return pages


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="用虚构数据离线渲染记忆管理页")
    ap.add_argument("out", nargs="?", default="demo-out", help="输出目录（默认 ./demo-out）")
    out = Path(ap.parse_args(argv).out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    dump(out)
    pages = write_index(out)
    if not pages:
        print("没有生成任何页面", file=sys.stderr)
        return 1
    print(f"生成 {len(pages)} 个页面 → {out / INDEX}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
