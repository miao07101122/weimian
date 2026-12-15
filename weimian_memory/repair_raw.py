"""Audit old raw messages against Home; apply only mechanically verified changes."""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from . import rawindex, store

WRAPPER = re.compile(r'^\s*\{\s*"(?:content|tool_calls)"\s*:')
VOICE = re.compile(r"<inner_voice>[\s\S]*?</inner_voice>", re.I)
REASONING = re.compile(r"^\s*<(think|thinking|reasoning|analysis)>[\s\S]*?</\1>", re.I)
TOOLS = re.compile(r"\s*<tool_call>[\s\S]*?</tool_call>", re.I)
CHAT_SOURCES = {"gateway", "legacy_chat", "weimian_chat", "home_backfill"}


def compact(text):
    return re.sub(r"\s+", "", text)


def payload(text):
    if not WRAPPER.match(text):
        return None
    decoder = json.JSONDecoder()
    remaining, bodies = text.strip(), []
    while remaining:
        try:
            obj, end = decoder.raw_decode(remaining)
        except ValueError:
            return None
        if not isinstance(obj, dict) or not set(obj) <= {"role", "content", "tool_calls", "reasoning_content"}:
            return None
        if isinstance(obj.get("content"), str) and obj["content"].strip():
            value = VOICE.sub("", obj["content"]).strip()
            if value and not any(compact(value) == compact(body) for body in bodies):
                bodies.append(value)
        elif "tool_calls" not in obj and obj.get("content") not in (None, ""):
            return None
        remaining = remaining[end:].strip()
    return "\n\n".join(bodies)


def exact_double(text):
    text = text.strip()
    for middle in range(max(1, len(text)//2 - 3), len(text)//2 + 4):
        first, second = text[:middle].strip(), text[middle:].strip()
        if len(first) >= 24 and first == second:
            return first
    return text


def audit(conn, home):
    sessions = {row[0]: row[1] for row in home.execute("SELECT early_session_id,id FROM conversations")}
    turns, timelines, matches = defaultdict(dict), defaultdict(list), defaultdict(list)
    for session, conversation in sessions.items():
        previous = None
        for row in home.execute("SELECT id,role,content,created_at,updated_at FROM messages WHERE conversation_id=? "
                                "AND status='complete' AND role IN ('user','assistant') ORDER BY rowid", (conversation,)):
            message_id, role, text, created, updated = row
            if role == 'assistant':
                if previous != updated:
                    timelines[session].append(updated)
                    turns[session].setdefault(updated, [])
                turns[session][updated].append((message_id, text))
                previous = updated
            else:
                matches[session, text.strip()].append((created, message_id))
                previous = None
    timelines = {session: sorted(set(times)) for session, times in timelines.items()}
    actions, unresolved, legacy = {}, {}, defaultdict(list)
    stats = Counter()
    for row in conn.execute("SELECT id,session,role,text,ts,source,message_id,extra FROM raw_messages "
                            "WHERE coalesce(json_extract(extra,'$.superseded'),0)!=1 ORDER BY ts,id"):
        rid, session, role, text, ts, source, key, extra = row
        stats['scanned'] += 1
        if session in sessions and role == 'user' and source in CHAT_SOURCES:
            value = re.sub(r'^\[引用:[^\n]*\]\n', '', text).strip()
            hits = [(at, mid) for at, mid in matches.get((session, value), []) if abs(ts-at)<=120]
            if key.startswith('home:'):
                hits = [hit for hit in hits if hit[1] == key[5:]]
            if len(hits) == 1:
                legacy[session, role, hits[0][1]].append(row)
            continue
        if role != 'assistant':
            continue
        parsed = payload(text)
        stripped = VOICE.sub('', text).strip()
        while REASONING.match(stripped):
            stripped = REASONING.sub('', stripped, count=1).strip()
        single = exact_double(stripped)
        format_problem = (WRAPPER.match(text) or stripped != text.strip() or single != stripped)
        if not format_problem:
            continue
        times = timelines.get(session, [])
        candidates = times[bisect.bisect_left(times, ts-2):bisect.bisect_right(times, ts+2)]
        if len(candidates) == 1 and source in CHAT_SOURCES:
            saved = '\n'.join(part for _, part in turns[session][candidates[0]]).strip()
            clean = exact_double(parsed if parsed is not None else stripped)
            verified_turn = (source == 'weimian_chat' and WRAPPER.match(text)
                             and abs(ts - candidates[0]) < 1 and not WRAPPER.match(saved))
            if saved and not WRAPPER.match(saved) and (verified_turn or (clean and compact(saved) == compact(clean))):
                if saved != text:
                    actions[rid] = ('format', saved)
                continue
        if source == 'weimian_chat' and session in sessions:
            if parsed == '' and not candidates:
                actions[rid] = ('tool-only', None)
                continue
            if parsed is not None and not candidates:
                unresolved[rid] = 'wrapped reply without a verified Home message'
                continue
        if source == 'gateway' and REASONING.match(text):
            public = TOOLS.sub('', stripped).strip()
            actions[rid] = ('format', public) if public else ('tool-only', None)
            continue
        if source == 'weimian_chat' and session == 'ayu-home-autonomy' and single != stripped:
            try:
                action = json.loads(single)
            except ValueError:
                action = None
            if isinstance(action, dict) and isinstance(action.get('action'), str):
                actions[rid] = ('format', single)
                continue
        if source in CHAT_SOURCES:
            unresolved[rid] = 'format candidate without exact Home agreement'
    for rows in legacy.values():
        backed = [row for row in rows if row[6].startswith('home:')]
        if len(rows) <= 1 or len(backed) != 1:
            continue
        canonical = backed[0]
        for row in rows:
            if row[0] != canonical[0] and row[3].strip() == canonical[3].strip() and abs(row[4]-canonical[4]) <= 2:
                actions[row[0]] = ('duplicate', canonical[0])
    return actions, unresolved, stats


def apply(conn, actions):
    formatted, removed = [], []
    for rid, (reason, value) in actions.items():
        if reason == 'format':
            original = conn.execute('SELECT text FROM raw_messages WHERE id=?', (rid,)).fetchone()[0]
            conn.execute('UPDATE raw_messages SET text=? WHERE id=?', (value, rid))
            conn.execute('UPDATE evidence SET text=? WHERE raw_id=? AND text=?', (value, rid, original))
            formatted.append(rid)
        elif reason == 'duplicate':
            conn.execute('UPDATE evidence SET raw_id=? WHERE raw_id=?', (value, rid))
            for draft in conn.execute('SELECT id,raw_ids FROM drafts WHERE EXISTS '
                                      '(SELECT 1 FROM json_each(drafts.raw_ids) WHERE value=?)', (rid,)).fetchall():
                ids = list(dict.fromkeys(value if key == rid else key for key in json.loads(draft['raw_ids'])))
                conn.execute('UPDATE drafts SET raw_ids=? WHERE id=?', (store.dumps(ids), draft['id']))
            removed.append(rid)
        else:
            conn.execute('UPDATE evidence SET active=0 WHERE raw_id=?', (rid,))
            for draft in conn.execute('SELECT id,raw_ids FROM drafts WHERE EXISTS '
                                      '(SELECT 1 FROM json_each(drafts.raw_ids) WHERE value=?)', (rid,)).fetchall():
                ids = [key for key in json.loads(draft['raw_ids']) if key != rid]
                conn.execute('UPDATE drafts SET raw_ids=? WHERE id=?', (store.dumps(ids), draft['id']))
            removed.append(rid)
    rawindex.index_ids(conn, formatted)
    conn.executemany("UPDATE raw_messages SET extra=json_set(extra,'$.superseded',json('true')) WHERE id=?",
                     [(rid,) for rid in removed])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('memory', type=Path)
    parser.add_argument('home', type=Path)
    parser.add_argument('--apply-digest')
    args = parser.parse_args()
    home = sqlite3.connect(args.home.resolve().as_uri()+'?mode=ro', uri=True)
    home.execute('BEGIN')
    with (store.transaction(args.memory) if args.apply_digest else store.reading(args.memory)) as conn:
        actions, unresolved, stats = audit(conn, home)
        digest = hashlib.sha256(store.dumps(sorted(actions.items())).encode()).hexdigest()
        counts = Counter(reason for reason, _ in actions.values())
        print('Scanned:', stats['scanned'], 'changes:', dict(counts), 'unresolved:', len(unresolved), 'digest:', digest)
        print('Change ids:', sorted(actions))
        print('Unresolved ids:', sorted(unresolved))
        ids = store.dumps(list(actions))
        print('Linked drafts:', conn.execute('SELECT count(*) FROM drafts WHERE status=\'pending\' AND EXISTS '
                                             '(SELECT 1 FROM json_each(drafts.raw_ids) WHERE value IN '
                                             '(SELECT value FROM json_each(?)))', (ids,)).fetchone()[0])
        noise = store.dumps([rid for rid, (reason, _) in actions.items() if reason == 'tool-only'])
        print('Non-dialogue evidence to hide:', conn.execute('SELECT count(*) FROM evidence WHERE active=1 AND raw_id IN '
                                                            '(SELECT value FROM json_each(?))', (noise,)).fetchone()[0])
        if args.apply_digest:
            if digest != args.apply_digest:
                raise SystemExit('The change plan changed; run a new audit')
            apply(conn, actions)
    home.close()


if __name__ == '__main__':
    main()
