"""记忆库：一个 SQLite（WAL）。表结构见 docs/design.md"结构""数据迁移"。

ID 沿用旧系统（scene_…、event_…），阿澈记忆里引用的旧 ID 照样能读。
时间一律存 UTC ISO 字符串；date 是记忆发生的日期（北京时间 YYYY-MM-DD）。
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('scene','event')),
  -- active 正常；outdated 已过时（自动召回不带，搜得到）；archived 归档；superseded 被新版 Event 替代
  status TEXT NOT NULL CHECK (status IN ('active','outdated','archived','superseded')),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  date TEXT NOT NULL DEFAULT '',
  moods TEXT NOT NULL DEFAULT '[]',          -- JSON 字符串数组，阿澈自己写，不限种类
  cues TEXT NOT NULL DEFAULT '[]',           -- JSON 字符串数组，"想起它的说法"
  milestone TEXT NOT NULL DEFAULT '',
  importance INTEGER,
  pinned INTEGER NOT NULL DEFAULT 0,         -- 自我身份入口这类，后台模型调用会带
  source_event_id TEXT,                      -- Scene 由哪个 Event 写成
  replaced_by TEXT,                          -- 过时/被替代时指向新版本
  revision INTEGER NOT NULL DEFAULT 1,
  origin TEXT NOT NULL,                      -- legacy-import / write / promote / organize
  extra TEXT NOT NULL DEFAULT '{}',          -- 导入时保留的旧系统元数据，不参与逻辑
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  quiet INTEGER NOT NULL DEFAULT 0,          -- 1=留着但别主动想起：自动召回不带，搜索、按 ID 读照常
  favorite INTEGER NOT NULL DEFAULT 0,       -- 1=舍不得丢的（收藏），只是个标记，不影响召回
  doubt TEXT NOT NULL DEFAULT ''             -- 非空=她说这条不准确（写着哪里不准）；不删，用的时候带着这句提醒
);
CREATE INDEX IF NOT EXISTS memories_kind_status ON memories(kind, status);
CREATE INDEX IF NOT EXISTS memories_date ON memories(date);
CREATE INDEX IF NOT EXISTS memories_source_event ON memories(source_event_id);

-- 旧 ID 别名（更早一代系统的 legacy_id），read 时能认
CREATE TABLE IF NOT EXISTS aliases (alias TEXT PRIMARY KEY, memory_id TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS revisions (
  memory_id TEXT NOT NULL,
  number INTEGER NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  fields TEXT NOT NULL DEFAULT '{}',         -- 当时的 date/moods/cues/milestone/status 等
  reason TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL,
  PRIMARY KEY (memory_id, number)
);

CREATE TABLE IF NOT EXISTS quotes (
  id INTEGER PRIMARY KEY,
  memory_id TEXT NOT NULL,
  speaker TEXT NOT NULL CHECK (speaker IN ('user','assistant')),   -- user=小满 assistant=阿澈
  text TEXT NOT NULL,
  verified_raw_id INTEGER,                   -- 在原话库里对上的那条
  ordinal INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS quotes_memory ON quotes(memory_id);

CREATE TABLE IF NOT EXISTS relations (
  a TEXT NOT NULL,
  b TEXT NOT NULL,
  type TEXT NOT NULL DEFAULT 'related',      -- related/continues/echoes/contrasts_with/resolves/evidenced_by/conflicts
  note TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (a, b, type)
);
CREATE INDEX IF NOT EXISTS relations_b ON relations(b);

-- 原话库：每轮只存最后一条用户话和最终回复
CREATE TABLE IF NOT EXISTS raw_messages (
  id INTEGER PRIMARY KEY,
  session TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL,
  text TEXT NOT NULL,
  at TEXT NOT NULL,                          -- 原样保留
  ts REAL NOT NULL,                          -- UTC 秒，比较和排序只用它
  source TEXT NOT NULL DEFAULT '',
  message_id TEXT NOT NULL DEFAULT '',
  extra TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS raw_messages_ts ON raw_messages(ts);
CREATE INDEX IF NOT EXISTS raw_messages_session_ts ON raw_messages(session, ts);
CREATE INDEX IF NOT EXISTS raw_messages_home_id ON raw_messages(source, message_id) WHERE message_id LIKE 'home:%';
CREATE TABLE IF NOT EXISTS home_raw_tombstones (id TEXT PRIMARY KEY);

-- Event/Scene 绑定的原话证据
CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY,
  memory_id TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT '',
  ts REAL,
  session TEXT NOT NULL DEFAULT '',
  message_id TEXT NOT NULL DEFAULT '',
  raw_id INTEGER,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS evidence_memory ON evidence(memory_id);
CREATE TABLE IF NOT EXISTS said_scan (scene_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, position INTEGER NOT NULL);

-- 沉淀选择：approved 已选入待写 / completed 已写成 Scene / removed 不要。
-- actor 谁定的：'assistant' 是 AI 自己审的（11-12 起），其他（'page'、空）都算她定的
CREATE TABLE IF NOT EXISTS mailbox (
  event_id TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('approved','completed','removed')),
  scene_id TEXT,
  revision INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT ''
);

-- 向量：整篇（part=0）、分段（part=1..）、cue（part=-1..）；过不过期看 vector_state 的指纹
CREATE TABLE IF NOT EXISTS vectors (
  memory_id TEXT NOT NULL,
  part INTEGER NOT NULL,
  text TEXT NOT NULL,
  text_hash TEXT NOT NULL,
  vector BLOB NOT NULL,                      -- float32，已归一化
  PRIMARY KEY (memory_id, part)
);
CREATE TABLE IF NOT EXISTS vector_state (     -- 现有向量对应的内容指纹（vectors.source_hash）
  memory_id TEXT PRIMARY KEY,
  source_hash TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vector_pending (
  memory_id TEXT PRIMARY KEY,
  queued_at TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT ''        -- 只记错误类型，不记内容和密钥
);

-- 关键词：中文两字一组，预先切好再交给 FTS5
CREATE VIRTUAL TABLE IF NOT EXISTS memory_terms USING fts5(memory_id UNINDEXED, title, body, extra);

-- 命中统计：自动召回 / 搜索命中 / 按 ID 读
CREATE TABLE IF NOT EXISTS hits (
  id INTEGER PRIMARY KEY,
  memory_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('recall','search','read')),
  session TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS hits_memory ON hits(memory_id, at);

-- 自动整理 Event：每段一行（organize.py）
CREATE TABLE IF NOT EXISTS organize_segments (
  id TEXT PRIMARY KEY, session TEXT NOT NULL, first_raw INTEGER NOT NULL, last_raw INTEGER NOT NULL,
  first_ts REAL NOT NULL, last_ts REAL NOT NULL, messages INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('done','skipped','failed')),
  events TEXT NOT NULL DEFAULT '[]', error TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0,
  model TEXT NOT NULL DEFAULT '', at TEXT NOT NULL
);

-- 自动召回每轮带了什么（冷却按它算；影子运行时和旧系统对比也用它）
CREATE TABLE IF NOT EXISTS deliveries (
  id INTEGER PRIMARY KEY,
  session TEXT NOT NULL,
  turn TEXT NOT NULL,                        -- 哪一句话（turns.turn_key），重 roll 同一句话相同
  query TEXT NOT NULL DEFAULT '',
  selected TEXT NOT NULL DEFAULT '[]',       -- JSON：scene:… / event:…
  detail TEXT NOT NULL DEFAULT '{}',         -- 状态、过门槛的、冷却挡掉的、候选前几名的分数
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS deliveries_session ON deliveries(session, id);

-- write/promote 的幂等回执
CREATE TABLE IF NOT EXISTS receipts (
  key TEXT PRIMARY KEY,
  request_hash TEXT NOT NULL,
  result TEXT NOT NULL,
  at TEXT NOT NULL
);

-- 暂不参与召回的旧数据原样存档（叙事卷、日记……），以后的步骤再用
CREATE TABLE IF NOT EXISTS archive (
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (source, source_id)
);

-- 现有重复：离线扫一遍存这里，阿澈有空时一组组处理（不自动删）
CREATE TABLE IF NOT EXISTS duplicate_pairs (
  a TEXT NOT NULL,
  b TEXT NOT NULL,
  score REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
  found_at TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',             -- 非空=像但说法冲突（duplicates.conflicts），不只是重复
  PRIMARY KEY (a, b)
);

-- 图片记忆（需求 12）：Scene 挂的图，只存缩略图和写入时的文字描述（images.py）。
-- 缩略图和描述由 Home 生成后传过来；description 的向量单独放在这里（不进 vectors 表，免得和整篇/分段/cue 的 part 规则混）
CREATE TABLE IF NOT EXISTS memory_images (
  memory_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL,                  -- 第几张，从 1 起，删图后重新连续编号
  mime TEXT NOT NULL CHECK (mime IN ('image/jpeg','image/png')),
  width INTEGER NOT NULL,
  height INTEGER NOT NULL,
  bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  data BLOB NOT NULL,                        -- 缩略图本身（长边 ≤1024，一般 512，几十 KB）
  description TEXT NOT NULL,                 -- 写入时看图模型的描述，图打不开也能靠它认
  note TEXT NOT NULL DEFAULT '',             -- 阿澈自己的一句话（"我和她的第一张合照"）
  attachment_id TEXT NOT NULL DEFAULT '',    -- 来自 Home 的哪个附件
  vector BLOB,                               -- description 的向量（float32 已归一化）；NULL=还没算
  vector_error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (memory_id, ordinal),
  UNIQUE (memory_id, sha256)
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today() -> str:
    """北京时间的今天。"""
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def epoch(value: str | None) -> float | None:
    """ISO 时间转 UTC 秒；没时区的当北京时间（更早导入的旧数据）；解析不了返回 None。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone(timedelta(hours=8)))
    return parsed.timestamp()


REROLL = re.compile(r"-reroll-[0-9a-fA-F-]{8,}$")


def base_session(session: str) -> str:
    """重 roll 的会话当作原会话（interfaces.md 2.1）。"""
    return REROLL.sub("", session or "")


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def connect(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    if read_only:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    else:
        conn = sqlite3.connect(path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as conn, conn:
        conn.executescript(SCHEMA)
        if "actor" not in {r[1] for r in conn.execute("PRAGMA table_info(mailbox)")}:   # 11-12 前建的库
            conn.execute("ALTER TABLE mailbox ADD COLUMN actor TEXT NOT NULL DEFAULT ''")
        have = {r[1] for r in conn.execute("PRAGMA table_info(memories)")}              # 11-13 前建的库
        for column, kind in (("quiet", "INTEGER NOT NULL DEFAULT 0"), ("favorite", "INTEGER NOT NULL DEFAULT 0"),
                             ("doubt", "TEXT NOT NULL DEFAULT ''")):
            if column not in have:
                conn.execute(f"ALTER TABLE memories ADD COLUMN {column} {kind}")
        if "note" not in {r[1] for r in conn.execute("PRAGMA table_info(duplicate_pairs)")}:   # 11-22 前建的库
            conn.execute("ALTER TABLE duplicate_pairs ADD COLUMN note TEXT NOT NULL DEFAULT ''")
        from .carry import SCHEMA as CARRY          # 随身的事：便利贴、挂念、说到做到（carry.py）
        conn.executescript(CARRY)
        from .rawindex import SCHEMA as RAW         # 原话关键词索引（rawindex.py）
        conn.executescript(RAW)
        from .organize import DROPS                 # 整理时没收的（organize.py）
        conn.executescript(DROPS)
        from .drafts import SCHEMA as DRAFTS        # 待处理的记忆稿（drafts.py，11-22 去掉事件层）
        conn.executescript(DRAFTS)
        from .threads import SCHEMA as THREADS      # 线索（threads.py）
        from .portraits import SCHEMA as PORTRAITS  # 三份认知（portraits.py）
        conn.executescript(THREADS)
        conn.executescript(PORTRAITS)
        from .reflect import SCHEMA as REFLECT      # 回头想一遍的日志（reflect.py）
        conn.executescript(REFLECT)
        from .link_suggest import SCHEMA as LINKS   # 系统提议的关联（link_suggest.py）
        conn.executescript(LINKS)
        conn.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))


@contextmanager
def transaction(path: Path) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE：写操作一开始就拿写锁，免得读完再写时被别人插队。"""
    with closing(connect(path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        conn.commit()


@contextmanager
def reading(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(path)) as conn:
        yield conn
