import sqlite3

from weimian_memory import repair_raw, store


def test_repairs_verified_reply_and_filters_tool_artifact(tmp_path):
    path = tmp_path / 'memory.sqlite3'
    store.init(path)
    home = sqlite3.connect(':memory:')
    home.executescript('''
        CREATE TABLE conversations(early_session_id,id);
        INSERT INTO conversations VALUES ('home','conv');
        CREATE TABLE messages(id,role,content,created_at,updated_at,conversation_id,status);
        INSERT INTO messages VALUES ('saved','assistant','正文',99,100,'conv','complete');
    ''')
    with store.transaction(path) as conn:
        conn.executemany("INSERT INTO raw_messages(session,role,text,ts,source,at) VALUES (?,?,?,?,?,'')", [
            ('home','assistant','{"content":"正文"}\n{"content":"正文"}',100.5,'weimian_chat'),
            ('main','assistant','<thinking>内部内容</thinking><tool_call>{}</tool_call>',105,'gateway'),
            ('home','user','{"content":"用户原样发送的 JSON"}',110,'weimian_chat'),
            ('home','assistant','{"content":"没有对应聊天"}',120,'weimian_chat'),
        ])
        actions, unresolved, stats = repair_raw.audit(conn, home)
        assert actions == {1: ('format', '正文'), 2: ('tool-only', None)}
        assert list(unresolved) == [4] and stats['scanned'] == 4
        repair_raw.apply(conn, actions)
        assert conn.execute('SELECT text FROM raw_messages WHERE id=1').fetchone()[0] == '正文'
        assert conn.execute("SELECT json_extract(extra,'$.superseded') FROM raw_messages WHERE id=2").fetchone()[0] == 1
        assert repair_raw.audit(conn, home)[0] == {}
