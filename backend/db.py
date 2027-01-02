import sqlite3
import os
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path


DEFAULTS = (
    ("idea", "闪念"),
    ("work", "正事"),
    ("life", "生活"),
    ("later", "以后再说"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(name)) > 0),
    system_key TEXT UNIQUE,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    content TEXT NOT NULL CHECK(length(trim(content)) > 0),
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'done')),
    is_pinned INTEGER NOT NULL DEFAULT 0 CHECK(is_pinned IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    extra_meta TEXT NOT NULL DEFAULT '{}',
    CHECK((status = 'done') = (completed_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_cards ON items
    (category_id, status, is_pinned DESC, sort_order, id DESC);
CREATE INDEX IF NOT EXISTS idx_history ON items
    (status, completed_at DESC, id DESC);
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 3:
                raise RuntimeError("数据库版本高于本程序，请使用更新版 MemoFlow")
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'").fetchone()
            columns = {r["name"] for r in db.execute("PRAGMA table_info(categories)")}
            missing_order = columns and "sort_order" not in columns
            if (exists and version < 3) or missing_order:
                path = self._backup(db, "v3" if version < 3 else "category-order")
                if not path or not path.is_file() or not path.stat().st_size:
                    raise RuntimeError("未生成可用的旧库备份，已停止升级")
            # 将建表、补字段、默认分类和版本号放在同一事务中。
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            # 旧库可能已经标记 v3。持锁后再查一次，避免并发启动重复加列。
            if missing_order and "sort_order" not in {r["name"] for r in db.execute("PRAGMA table_info(categories)")}:
                db.execute("ALTER TABLE categories ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
                ids = [r[0] for r in db.execute("SELECT id FROM categories ORDER BY id")]
                db.executemany("UPDATE categories SET sort_order=? WHERE id=?", enumerate(ids))
            db.executemany(
                """INSERT INTO categories(system_key, name, sort_order)
                   SELECT ?1, ?2, ?3 WHERE NOT EXISTS
                   (SELECT 1 FROM categories WHERE system_key = ?1)""",
                [(key, name, i) for i, (key, name) in enumerate(DEFAULTS)],
            )
            additions = {
                "categories": {"icon": "TEXT NOT NULL DEFAULT 'tag'",
                               "theme": "TEXT NOT NULL DEFAULT 'iris'"},
                "items": {"icon": "TEXT NOT NULL DEFAULT ''", "deleted_at": "TEXT", "due_date": "TEXT"},
            }
            for table, fields in additions.items():
                present = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                for field, spec in fields.items():
                    if field not in present:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {field} {spec}")
            if version < 2:
                db.executemany("UPDATE categories SET icon=?, theme=? WHERE system_key=?", [
                    ("bulb", "iris", "idea"), ("case", "blue", "work"),
                    ("home", "mint", "life"), ("clock", "slate", "later")])
            db.execute("""CREATE INDEX IF NOT EXISTS idx_open_category ON items(category_id)
                          WHERE status='active' AND deleted_at IS NULL""")
            if version < 3:
                db.execute("PRAGMA user_version=3")

    def _backup(self, db, reason):
        # SQLite 在线备份也包含 WAL 中尚未合并的事务。失败时不继续迁移。
        fd, temp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        os.close(fd)
        try:
            with closing(sqlite3.connect(temp)) as target:
                db.backup(target)
                if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("旧库备份校验失败")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            target_path = self.path.with_name(f"memo_flow-before-{reason}-{stamp}.db")
            os.replace(temp, target_path)
            return target_path
        finally:
            Path(temp).unlink(missing_ok=True)

    @contextmanager
    def connect(self, *, write=False):
        # pywebview 可能在不同线程调用 API，每次调用独立连接。
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
