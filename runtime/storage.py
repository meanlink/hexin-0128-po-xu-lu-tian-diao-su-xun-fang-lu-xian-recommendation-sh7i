"""Open the small SQLite store and apply local migrations atomically."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading

from runtime.errors import BusinessError

BASE = Path(__file__).resolve().parents[1]
DOMAIN = BASE / "domain"

# 领域模块注册的“写事务已提交”回调（例如清掉进程内的派生缓存）。
_COMMIT_HOOKS = []
# 连接关闭回调（清理以连接 id 键控的连接级状态）。
_CLOSE_HOOKS = []
# 线程级只读连接复用，避免每条读命令都重付连接初始化与迁移检查的开销（毫秒级 SLA）。
_READ_LOCAL = threading.local()


def on_commit(hook):
    if hook not in _COMMIT_HOOKS:
        _COMMIT_HOOKS.append(hook)


def on_close(hook):
    if hook not in _CLOSE_HOOKS:
        _CLOSE_HOOKS.append(hook)


def _read_pool():
    pool = getattr(_READ_LOCAL, "pool", None)
    if pool is None:
        pool = {}
        _READ_LOCAL.pool = pool
    return pool


def reset_read_pool():
    """丢弃当前线程缓存的只读连接（主要给测试和库路径切换使用）。"""
    for conn in _read_pool().values():
        conn.close()
    _READ_LOCAL.pool = {}


def location():
    return Path(os.environ.get("SERVICE_DATABASE", "./data/service.sqlite3"))


def statements(path):
    buffer = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer.append(line)
        value = "".join(buffer)
        if sqlite3.complete_statement(value):
            yield value.strip()
            buffer.clear()
    if any(line.strip() and not line.lstrip().startswith("--") for line in buffer):
        raise RuntimeError(f"Incomplete SQL in {path.name}")


def initialize(conn):
    schema = DOMAIN / "schema.sql"
    migrations = sorted((DOMAIN / "migrations").glob("*.sql"))
    known = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='service_metadata'"
    ).fetchone()
    if known and not migrations and conn.execute(
        "SELECT 1 FROM service_metadata WHERE name='schema:domain'"
    ).fetchone():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        for sql in statements(BASE / "runtime" / "schema.sql"):
            conn.execute(sql)
        for key, path in [("schema:domain", schema), *((f"schema:{p.name}", p) for p in migrations)]:
            if not path.is_file() or conn.execute(
                "SELECT 1 FROM service_metadata WHERE name=?", (key,),
            ).fetchone():
                continue
            for sql in statements(path):
                conn.execute(sql)
            conn.execute("INSERT INTO service_metadata VALUES (?, 'applied')", (key,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def connect(path=None):
    path = Path(path) if path is not None else location()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=8)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        initialize(conn)
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def transaction(path=None, *, write=True):
    # 只读事务复用线程级的自动提交连接（isolation_level=None）：单条 SELECT 不开显式
    # 事务、不持读快照，既不会阻塞同线程写连接的 BEGIN IMMEDIATE，也省去事务系统调用与
    # 尾延迟，满足毫秒级查询 SLA。
    if not write and str(path) != ":memory:":
        target = str(Path(path) if path is not None else location())
        conn = _read_pool().get(target)
        if conn is None:
            conn = connect(path)
            conn.isolation_level = None  # 自动提交：读语句不遗留事务/锁
            _read_pool()[target] = conn
        yield conn
        return

    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
        if write:
            for hook in _COMMIT_HOOKS:
                hook(conn)
    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
    except BaseException:
        conn.rollback()
        raise
    finally:
        for hook in _CLOSE_HOOKS:
            hook(conn)
        conn.close()
