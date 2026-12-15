"""整理也核对“”弯引号（和存稿核对一致）：原话里没有的去掉引号，不让改写的话冒充原话。"""
from weimian_memory import drafts
from weimian_memory import organize as org


def test_unverified_curly_quotes_lose_marks_like_corner_quotes():
    said = "我等到三点也没抢到"
    body = "她说“我等到三点也没抢到”，又说“我不买了”，还说「再也不信了」。"
    got = org.unquote_unverified(body, org._loose(said))
    assert got == "她说“我等到三点也没抢到”，又说我不买了，还说再也不信了。"
    assert drafts.check_text(got, "", [{"text": said, "ts": None}]) == []     # 整理放过的，存稿也放过
