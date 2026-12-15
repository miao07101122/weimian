"""详情页「返回」要回到来源子标签（随身/备份/日期线…），不能一律落回页首「记忆」。

用 node 真跑 page.js（vm + 极简假页面，不依赖 jsdom）：先在来源页跑一遍记下地址，再在详情页跑一遍看返回链接。
没有 node 的机器上跳过。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PAGE_JS = Path(__file__).resolve().parents[1] / "weimian_memory" / "web" / "assets" / "page.js"

SCRIPT = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const cases = JSON.parse(process.argv[2]);

function run(path, store, opts) {
  const u = new URL('http://h' + path);
  const back = { attrs: { href: '/memory/' }, getAttribute(k) { return this.attrs[k]; },
                 set href(v) { this.attrs.href = v; }, get href() { return this.attrs.href; },
                 dataset: {}, addEventListener() {} };
  const list = { dataset: {}, addEventListener() {} };
  const document = {
    querySelector(s) { if (s === '#list') return opts.list ? list : null; if (s === '[data-back]') return opts.back ? back : null; return null; },
    querySelectorAll(s) { return s === '[data-back]' && opts.back ? [back] : []; },
    addEventListener() {}, createElement() { return { classList: { add() {} }, addEventListener() {} }; },
    body: { classList: { add() {}, remove() {}, contains() { return false; } }, dataset: {} },
  };
  const sessionStorage = { getItem(k) { return k in store ? store[k] : null; },
                           setItem(k, v) { store[k] = String(v); }, removeItem(k) { delete store[k]; } };
  const location = { pathname: u.pathname, search: u.search, href: u.href, reload() {} };
  const window = { addEventListener() {}, location, sessionStorage };
  const ctx = { document, window, location, sessionStorage, fetch: async () => ({ ok: false, json: async () => ({}) }),
                setTimeout() {}, clearTimeout() {}, console, URL, URLSearchParams, history: { back() {} } };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  return back.attrs.href;
}

const out = [];
for (const c of cases) {
  const store = c.stored ? { 'wm-list': c.stored } : {};
  if (c.from) run(c.from, store, { list: !!c.fromList, back: c.from.startsWith('/memory/m/') });
  out.push(run(c.to, store, { back: true }));
}
console.log(JSON.stringify(out));
"""


def run_cases(cases):
    node = shutil.which("node")
    if not node:
        pytest.skip("没有 node")
    r = subprocess.run([node, "-e", SCRIPT, str(PAGE_JS), json.dumps(cases)], capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_back_returns_to_source_subtab():
    got = run_cases([
        {"from": "/memory/carry", "to": "/memory/m/abc"},
        {"from": "/memory/backups", "to": "/memory/m/abc"},
        {"from": "/memory/timeline?month=2026-11", "to": "/memory/m/abc"},
    ])
    assert got == ["/memory/carry", "/memory/backups", "/memory/timeline?month=2026-11"]


def test_top_list_still_keeps_search():
    got = run_cases([{"from": "/memory/?q=x&fav=1", "fromList": True, "to": "/memory/m/abc"}])
    assert got == ["/memory/?q=x&fav=1"]


def test_detail_to_detail_keeps_original_source():
    # 随身 → 详情 A → 点链接到详情 B / 改页回详情，返回仍回随身，不回到详情 A
    got = run_cases([{"stored": "/memory/carry", "from": "/memory/m/a", "to": "/memory/m/b"},
                     {"stored": "/memory/carry", "from": "/memory/m/a/edit", "to": "/memory/m/a"}])
    assert got == ["/memory/carry", "/memory/carry"]


def test_no_saved_source_falls_back_to_top():
    assert run_cases([{"to": "/memory/m/abc"}]) == ["/memory/"]
