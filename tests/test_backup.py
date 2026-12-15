"""库备份：sqlite .backup → zstd、只留 N 份、恢复要二次确认并先备份当前库；页面和接口。不联网。"""
import asyncio
import sqlite3
from datetime import datetime, timedelta

import pytest

from weimian_memory import backup, store
from weimian_memory.fields import BadRequest

T0 = datetime(2026, 11, 23, 3, 0, tzinfo=backup.BEIJING)


def _db(tmp_path):
    db = tmp_path / "weimian-memory.sqlite3"
    store.init(db)
    with store.transaction(db) as conn:
        conn.execute("INSERT INTO meta VALUES ('mark','one')")
    return db


def _mark(db):
    with store.reading(db) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='mark'").fetchone()
    return row[0] if row else None


def test_make_and_prune(tmp_path):
    db = _db(tmp_path)
    cfg = backup.Config(tmp_path / "bk", keep=2)
    names = [backup.make(db, cfg, "auto", now=T0 + timedelta(days=i))["name"] for i in range(3)]
    left = [b["name"] for b in backup.listing(cfg)]
    assert left == [names[2], names[1]] and names[0] not in left
    assert (cfg.folder / names[2]).read_bytes()[:4] == b"\x28\xb5\x2f\xfd"   # zstd 魔数
    again = backup.make(db, cfg, "manual", now=T0 + timedelta(days=2))
    assert again["name"] != names[2] and len(backup.listing(cfg)) == 2


def test_restore_needs_confirm_and_backs_up_first(tmp_path):
    db = _db(tmp_path)
    cfg = backup.Config(tmp_path / "bk", keep=1)
    name = backup.make(db, cfg, now=T0)["name"]
    with store.transaction(db) as conn:
        conn.execute("UPDATE meta SET value='two' WHERE key='mark'")
    with pytest.raises(BadRequest):
        backup.restore(db, cfg, name)
    with pytest.raises(BadRequest):
        backup.restore(db, cfg, "../weimian-memory.sqlite3", "../weimian-memory.sqlite3")
    assert _mark(db) == "two"
    got = backup.restore(db, cfg, name, name)
    assert _mark(db) == "one" and "before-restore" in got["before"]
    kinds = sorted(b["kind"] for b in backup.listing(cfg))
    assert kinds == ["before-restore", "manual"]          # 恢复前那份不被 keep=1 清掉
    backup.restore(db, cfg, got["before"], got["before"])  # 能退回去
    assert _mark(db) == "two"


def test_broken_backup_not_restored(tmp_path):
    db = _db(tmp_path)
    cfg = backup.Config(tmp_path / "bk")
    name = backup.make(db, cfg, now=T0)["name"]
    import subprocess
    junk = tmp_path / "junk"
    junk.write_bytes(b"not a db" * 100)
    subprocess.run(["zstd", "-q", "-f", str(junk), "-o", str(cfg.folder / name)], check=True)
    with pytest.raises(BadRequest):
        backup.restore(db, cfg, name, name)
    assert _mark(db) == "one" and len(backup.listing(cfg)) == 1


def test_config_and_job(tmp_path):
    cfg = backup.Config.from_env(tmp_path, {"WEIMIAN_BACKUP_KEEP": "3", "WEIMIAN_BACKUP_HOUR": "4"})
    assert cfg.folder == tmp_path / "backups" and cfg.keep == 3 and cfg.hour == 4 and cfg.auto
    assert backup.Config.from_env(tmp_path, {"WEIMIAN_BACKUP_DIR": "/x", "WEIMIAN_BACKUP_AUTO": "0"}).folder.as_posix() == "/x"
    db = _db(tmp_path)
    job = backup.job(db, cfg)
    assert job.name == "backup" and job.hour == 4
    out = asyncio.run(job.run())
    assert out["name"].endswith("-auto.sqlite3.zst")


def test_backup_routes(tmp_path, monkeypatch):
    from tests.memory_page_demo import TOKEN, client
    monkeypatch.setenv("WEIMIAN_BACKUP_DIR", str(tmp_path / "bk"))
    c, _ = client(tmp_path)
    h = {"Authorization": f"Bearer {TOKEN}", "Origin": "https://w.example", "X-Weimian-Browser-Host": "w.example"}
    with c:
        page = c.get("/memory/backups", headers=h).text
        assert "还没有备份" in page and "现在备份一份" in page
        name = c.post("/memory/api/backups", json={}, headers=h).json()["name"]
        assert name in c.get("/memory/backups", headers=h).text
        assert c.post("/memory/api/backups/restore", json={"name": name}, headers=h).status_code == 400
        got = c.post("/memory/api/backups/restore", json={"name": name, "confirm": name}, headers=h).json()
        assert got["restored"] == name and got["before"]
        assert c.post("/memory/api/backups", json={}).status_code == 401
