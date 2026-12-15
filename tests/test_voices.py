'''心声（voices.py）：按消息 id 取、重 roll 后旧的消失、工具循环重复记不丢、空的不存。不联网、不花钱。'''
from weimian_memory import voices


def db(tmp_path):
    path = tmp_path / 'm.sqlite3'
    voices.init(path)
    return path


def test_voice_found_by_message_id(tmp_path):
    path = db(tmp_path)
    voices.link(path, 'm1', 'main', 't1')
    assert voices.get(path, 'm1') is None          # 还没评估完
    assert voices.save(path, 'main', 't1', '想抱抱她', 'tender')
    got = voices.get(path, 'm1')
    assert got['text'] == '想抱抱她' and got['mood_label'] == 'tender'


def test_reroll_clears_the_old_voice(tmp_path):
    path = db(tmp_path)
    voices.link(path, 'm1', 'main', 't1')
    voices.save(path, 'main', 't1', '旧的念头')
    voices.link(path, 'm2', 'main', 't1')           # 同一句话重 roll，换了新消息 id
    assert voices.get(path, 'm1') is None
    assert voices.get(path, 'm2') is None           # 旧心声已清，等新的
    voices.save(path, 'main', 't1', '新的念头')
    assert voices.get(path, 'm2')['text'] == '新的念头'
    assert voices.get(path, 'm1') is None


def test_tool_loop_links_same_message_again(tmp_path):
    path = db(tmp_path)
    voices.link(path, 'm1', 'main', 't1')
    voices.save(path, 'main', 't1', '念头')
    voices.link(path, 'm1', 'main', 't1')           # 工具循环里同一个 id 又来一次
    assert voices.get(path, 'm1')['text'] == '念头'


def test_other_turns_are_untouched(tmp_path):
    path = db(tmp_path)
    voices.link(path, 'm1', 'main', 't1')
    voices.save(path, 'main', 't1', '第一句')
    voices.link(path, 'm2', 'main', 't2')
    voices.save(path, 'main', 't2', '第二句')
    voices.link(path, 'm3', 'main', 't2')           # 只重 roll 第二句
    assert voices.get(path, 'm1')['text'] == '第一句'
    assert voices.get(path, 'm2') is None


def test_same_turn_in_another_session_is_separate(tmp_path):
    path = db(tmp_path)
    voices.link(path, 'a', 'w1', 't')
    voices.save(path, 'w1', 't', '甲')
    voices.link(path, 'b', 'w2', 't')
    voices.save(path, 'w2', 't', '乙')
    assert voices.get(path, 'a')['text'] == '甲' and voices.get(path, 'b')['text'] == '乙'


def test_empty_or_missing_is_not_saved(tmp_path):
    path = db(tmp_path)
    assert not voices.save(path, 'main', 't1', '   ')
    assert not voices.save(path, '', 't1', '念头')
    voices.link(path, '', 'main', 't1')
    assert voices.get(path, '') is None
    assert voices.get(path, 'nope') is None


def test_init_twice_keeps_data(tmp_path):
    path = db(tmp_path)
    voices.link(path, 'm1', 'main', 't1')
    voices.save(path, 'main', 't1', '念头')
    voices.init(path)
    assert voices.get(path, 'm1')['text'] == '念头'
