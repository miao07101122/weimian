"""存稿核对（drafts.check_text）和整理（organize.unknown_numbers）对数字口径一致：原话发送时间里的数字两边都认。"""
from datetime import datetime, timedelta, timezone

from weimian_memory import drafts
from weimian_memory import organize as org

BJ = timezone(timedelta(hours=8))
MAIN = "ayu-home-main"
T = datetime(2026, 11, 30, 8, 36, tzinfo=BJ).timestamp()
SAID = "强制陪我上早八嘿嘿"
BODY = "周一早上 08:36，她说「强制陪我上早八嘿嘿」。"


def test_time_of_message_counts_as_source_for_numbers():
    assert drafts.check_text(BODY, "上早八", [{"text": SAID, "ts": T}]) == []


def test_review_and_organize_agree():
    seg = org.Segment(MAIN, [org.Message(1, "user", SAID, "", T, MAIN, "")])
    assert org.unknown_numbers(BODY, seg) == []
    assert drafts.check_text(BODY, "上早八", [{"text": SAID, "ts": T}]) == []


def test_numbers_not_in_text_or_time_still_flagged():
    got = drafts.check_text("早上 09:15 她出门。", "上早八", [{"text": SAID, "ts": T}])
    assert got == ["数字 09 在原话里找不到", "数字 15 在原话里找不到"]
