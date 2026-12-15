from weimian_memory import drafts, home_archive, organize, store


def test_home_archive_deduplicates_and_revokes_drafts(tmp_path):
    path = tmp_path / "test.sqlite3"
    store.init(path)
    messages = [dict(id="question", role="user", content="原问题", ts=1),
                dict(id="old", role="assistant", content="重抽前", ts=2)]
    assert home_archive.record(path, "home", messages) == 2
    assert home_archive.record(path, "home", messages) == 0
    with store.transaction(path) as conn:
        draft_id = drafts.insert(conn, title="旧稿", body="重抽前", date="1970-01-01", raw_ids=[1, 2])
    result = home_archive.forget(path, ["old", "late"])
    assert result == {"raw_ids": [2], "draft_ids": [draft_id], "formal_references": []}
    assert home_archive.record(path, "home", [dict(id="late", role="assistant", content="过期", ts=3)]) == 0
    assert home_archive.record(path, "home", [dict(id="new", role="assistant", content="最终回复", ts=4)]) == 1
    with store.reading(path) as conn:
        assert [item.text for item in organize.load(conn, ["home"], 0, 5)] == ["原问题", "最终回复"]
        row = drafts.get(conn, draft_id)
        assert (row["status"], row["body"], row["raw_ids"]) == ("rejected", "", "[1]")
