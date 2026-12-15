"""续接被拦下、改成新写时原话太少：不再悄悄丢，记进 dropped（organize_drops），记忆页能看到。"""
from weimian_memory import organize as org
from tests.test_organize import _phone_case


def test_refused_continue_with_too_little_said_is_recorded_not_silently_lost():
    seg, cands, data = _phone_case(4.4)
    data["events"][0]["evidence"] = [1, 2]      # 只剩她那两句，不到 40 字
    dropped = []
    assert org.validate(data, seg, cands, strict=False, dropped=dropped) == []
    assert [d["reason"] for d in dropped] == ["原话太少"]
    assert dropped[0]["raw_ids"] == [seg.messages[0].id, seg.messages[1].id]
