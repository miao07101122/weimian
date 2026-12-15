"""库备份：sqlite 在线备份（.backup）→ zstd 压缩，只留最近 N 份；页面可以手动备份、从某一份恢复。

- 目录 WEIMIAN_BACKUP_DIR（默认 数据目录/backups），份数 WEIMIAN_BACKUP_KEEP（默认 7，手动和自动一起算），
  每天北京时间 WEIMIAN_BACKUP_HOUR 点后自动备份一次（默认 3 点），WEIMIAN_BACKUP_AUTO=0 关掉自动的。
- 压缩用系统的 zstd 命令（不加 Python 依赖）。文件名 weimian-memory-YYYYMMDD-HHMMSS-<auto|manual|before-restore>.sqlite3.zst。
- 恢复：先解压到临时文件并 integrity_check，再把当前库备份一份（before-restore，不算进清理），
  最后用 sqlite backup 接口把内容整个拷进正在用的库（服务不用停，别的连接拿到的是一致的新内容）。
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .fields import BadRequest

BEIJING = timezone(timedelta(hours=8))
NAME = re.compile(r"^weimian-memory-(\d{8})-(\d{6})(?:-(\d+))?-(auto|manual|before-restore)\.sqlite3\.zst$")
KINDS = {"auto": "自动", "manual": "手动", "before-restore": "恢复前"}


@dataclass(frozen=True)
class Config:
    folder: Path
    keep: int = 7
    hour: int = 3
    auto: bool = True

    @classmethod
    def from_env(cls, data_dir: Path, env=None) -> "Config":
        env = os.environ if env is None else env
        folder = Path(env.get("WEIMIAN_BACKUP_DIR", "").strip() or Path(data_dir) / "backups")
        return cls(folder, keep=max(1, int(env.get("WEIMIAN_BACKUP_KEEP", "7") or 7)),
                   hour=int(env.get("WEIMIAN_BACKUP_HOUR", "3") or 3), auto=env.get("WEIMIAN_BACKUP_AUTO", "1") != "0")


def _zstd() -> str:
    exe = shutil.which("zstd")
    if not exe:
        raise RuntimeError("系统没有 zstd 命令")
    return exe


def make(db: Path, cfg: Config, kind: str = "manual", now: datetime | None = None) -> dict:
    """备份一份；成功后按 keep 清掉旧的（before-restore 不清）。返回这份的信息。"""
    if kind not in KINDS:
        raise BadRequest("备份类型不对")
    cfg.folder.mkdir(parents=True, exist_ok=True)
    os.chmod(cfg.folder, 0o700)
    stamp = (now or datetime.now(BEIJING)).astimezone(BEIJING).strftime("%Y%m%d-%H%M%S")
    target, n = cfg.folder / f"weimian-memory-{stamp}-{kind}.sqlite3.zst", 1
    while target.exists():           # 同一秒点两次
        n += 1
        target = cfg.folder / f"weimian-memory-{stamp}-{n}-{kind}.sqlite3.zst"
    with tempfile.TemporaryDirectory(dir=cfg.folder, prefix=".tmp-") as tmp:
        raw = Path(tmp) / "db.sqlite3"
        with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)) as src, \
             closing(sqlite3.connect(raw)) as dst:
            src.backup(dst)
        part = Path(tmp) / "db.zst"
        subprocess.run([_zstd(), "-q", "-3", "-T0", str(raw), "-o", str(part)], check=True, capture_output=True)
        os.chmod(part, 0o600)
        os.replace(part, target)     # 写完才出现，列表里不会看到半截文件
    removed = prune(cfg)
    return {**_info(target), "removed": removed}


def prune(cfg: Config) -> list[str]:
    olds = [b for b in listing(cfg) if b["kind"] != "before-restore"][cfg.keep:]
    for b in olds:
        (cfg.folder / b["name"]).unlink(missing_ok=True)
    return [b["name"] for b in olds]


def _info(p: Path) -> dict:
    m = NAME.match(p.name)
    at = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    return {"name": p.name, "kind": m.group(4), "kind_label": KINDS[m.group(4)],
            "at": at.strftime("%Y-%m-%d %H:%M:%S"), "size": p.stat().st_size}


def listing(cfg: Config) -> list[dict]:
    """新的在前。"""
    if not cfg.folder.is_dir():
        return []
    got = [_info(p) for p in cfg.folder.iterdir() if p.is_file() and NAME.match(p.name)]
    return sorted(got, key=lambda b: b["name"][15:30] + b["name"], reverse=True)


def _pick(cfg: Config, name: str) -> Path:
    name = str(name or "")
    if not NAME.match(name):          # 只认自己起的名字，挡掉 ../ 之类
        raise BadRequest("没有这份备份")
    p = cfg.folder / name
    if not p.is_file():
        raise BadRequest("没有这份备份")
    return p


def restore(db: Path, cfg: Config, name: str, confirm: str = "") -> dict:
    """confirm 要和 name 一样（页面上点两次确认后才带上）。先检查备份能用，再备份当前库，再覆盖。"""
    src = _pick(cfg, name)
    if confirm != name:
        raise BadRequest("恢复要二次确认")
    with tempfile.TemporaryDirectory(dir=cfg.folder, prefix=".tmp-") as tmp:
        raw = Path(tmp) / "db.sqlite3"
        subprocess.run([_zstd(), "-q", "-d", str(src), "-o", str(raw)], check=True, capture_output=True)
        with closing(sqlite3.connect(f"file:{raw}?mode=ro", uri=True)) as conn:
            try:
                ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            except sqlite3.DatabaseError:
                ok = "不是数据库"
        if ok != "ok":
            raise BadRequest(f"这份备份坏了（{ok}），没动现在的库")
        before = make(db, cfg, "before-restore")
        with closing(sqlite3.connect(raw)) as s, closing(sqlite3.connect(db, timeout=30)) as d:
            s.backup(d)
    return {"restored": name, "before": before["name"]}


def job(db: Path, cfg: Config):
    """给 scheduler 用：每天 cfg.hour 点后一次。"""
    import asyncio
    from .scheduler import Job

    async def run() -> dict:
        got = await asyncio.to_thread(make, db, cfg, "auto")
        return {"name": got["name"], "size": got["size"], "removed": len(got["removed"])}
    return Job("backup", cfg.hour, run)
