'''心声：阿澈每轮回复后没说出口的一句话，前端每条消息的爱心点开看。

存法：按「窗口 + 这一句话（turns.turn_key）」存。Home 请求头 X-Weimian-Message-Id 带来 assistant_message_id，
记一条「消息 id -> 窗口 + 这一句话」的对应；一轮里工具循环会调好几次，同一个 id 重复记没有影响。
重 roll：同一句话换了新的消息 id，旧对应删掉，这句话的旧心声一起清掉，等新的评估完再写，所以被 roll 掉的心声不会被查到。
'''
from __future__ import annotations

from pathlib import Path

from . import store

SCHEMA = '''
CREATE TABLE IF NOT EXISTS inner_voices (
  session TEXT NOT NULL,
  turn TEXT NOT NULL,
  text TEXT NOT NULL,
  mood_label TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (session, turn)
);
CREATE TABLE IF NOT EXISTS voice_links (
  message_id TEXT PRIMARY KEY,
  session TEXT NOT NULL,
  turn TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS voice_links_turn ON voice_links(session, turn);
'''


_ready: set[str] = set()


def init(path: Path) -> None:
    path = Path(path)
    store.init(path)
    with store.reading(path) as conn:
        conn.executescript(SCHEMA)
    _ready.add(str(path))


def _ensure(path: Path) -> None:
    '''读写前保证表在（建表是 IF NOT EXISTS，每个库每次进程只建一次）。'''
    if str(path) not in _ready:
        init(path)


def link(path: Path, message_id: str, session: str, turn: str) -> None:
    '''记下这条消息对应哪个窗口、哪一句话。同一句话换了新消息（重 roll）就清掉旧对应和旧心声。'''
    if not (message_id and session and turn):
        return
    _ensure(path)
    with store.transaction(path) as conn:
        dropped = conn.execute('DELETE FROM voice_links WHERE session=? AND turn=? AND message_id<>?',
                               (session, turn, message_id)).rowcount
        if dropped:
            conn.execute('DELETE FROM inner_voices WHERE session=? AND turn=?', (session, turn))
        conn.execute('INSERT INTO voice_links (message_id, session, turn, created_at) VALUES (?,?,?,?) '
                     'ON CONFLICT(message_id) DO UPDATE SET session=excluded.session, turn=excluded.turn',
                     (message_id, session, turn, store.now()))


def save(path: Path, session: str, turn: str, text: str, mood_label: str = '') -> bool:
    '''存这一句话的心声，已有就覆盖。空的不存，返回有没有存。'''
    text = str(text or '').strip()
    if not (session and turn and text):
        return False
    _ensure(path)
    with store.transaction(path) as conn:
        conn.execute('INSERT INTO inner_voices (session, turn, text, mood_label, created_at) VALUES (?,?,?,?,?) '
                     'ON CONFLICT(session, turn) DO UPDATE SET text=excluded.text, mood_label=excluded.mood_label, '
                     'created_at=excluded.created_at',
                     (session, turn, text, str(mood_label or '')[:60], store.now()))
    return True


def get(path: Path, message_id: str) -> dict | None:
    '''按消息 id 取心声；没有对应或还没评估完返回 None。'''
    if not message_id:
        return None
    _ensure(path)
    with store.reading(path) as conn:
        row = conn.execute('SELECT v.text, v.mood_label, v.created_at FROM voice_links l '
                           'JOIN inner_voices v ON v.session=l.session AND v.turn=l.turn WHERE l.message_id=?',
                           (message_id,)).fetchone()
    return None if row is None else {'text': row[0], 'mood_label': row[1], 'created_at': row[2]}
