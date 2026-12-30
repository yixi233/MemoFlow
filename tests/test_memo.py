"""从项目根目录运行 python -m unittest discover -s tests -v。所有数据均为临时数据。"""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import webview
from backend.api import MemoAPI
from backend.db import Database, DEFAULTS, SCHEMA, utc_now
from backend.exports import snapshot


class MemoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "memo_flow.db"
        self.db = Database(self.path)
        self.api = MemoAPI(self.db)
        self.window = Mock()
        self.api._bind_window(self.window)

    def counts(self):
        return [c["count"] for c in self.api.get_view()["categories"]]

    def test_existing_v1(self):
        path = self.folder / "v1.db"
        with closing(sqlite3.connect(path)) as c, c:
            c.executescript(SCHEMA)
            c.executemany("INSERT INTO categories(system_key,name) VALUES (?,?)", DEFAULTS)
            c.execute("INSERT INTO categories(name) VALUES ('旅行')")
            c.execute("""INSERT INTO items(category_id, content, note, is_pinned, sort_order,
                created_at, updated_at, extra_meta) VALUES (5, '行程','杭州',1,8,?,?,?)""",
                      (utc_now(), utc_now(), '{"budget":42}'))
            c.row_factory = sqlite3.Row
            legacy = dict(c.execute("SELECT * FROM items").fetchone())
        Database(path)
        db = Database(path)
        row = MemoAPI(db).get_view(5)["items"][0]
        self.assertEqual(legacy, {k: row[k] for k in legacy})
        self.assertEqual(row["icon"], "")
        self.assertIsNone(row["deleted_at"])
        self.assertEqual(snapshot(db)["schema_version"], 3)
        backups = list(self.folder.glob("memo_flow-before-v3-*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as c:
            c.row_factory = sqlite3.Row
            self.assertEqual(dict(c.execute("SELECT * FROM items").fetchone()), legacy)
            self.assertEqual(c.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_backup_failure_prevents_migration(self):
        path = self.folder / "old.db"
        with closing(sqlite3.connect(path)) as c:
            c.executescript(SCHEMA)
        with patch.object(Database, "_backup", side_effect=OSError), self.assertRaises(OSError):
            Database(path)
        with closing(sqlite3.connect(path)) as c:
            self.assertNotIn("deleted_at", [r[1] for r in c.execute("PRAGMA table_info(items)")])

    def test_undo_and_history(self):
        a, b, c = [self.api.add_item(1, name) for name in ("甲", "乙", "丙")]
        self.api.act(a, "pin")
        before = self.api.get_view()
        tokens = [self.api.act(a, "complete"), self.api.act(b, "delete"), self.api.act(c, "later")]
        self.assertEqual(self.counts(), [0, 0, 0, 1])
        self.assertTrue(self.api.get_view(done=True)["items"][0]["completed_at"])
        self.assertEqual(len(snapshot(self.db)["items"]), 3)
        for token in reversed(tokens):
            self.api.undo(token)
        self.assertEqual(self.api.get_view(), before)
        with self.assertRaises(ValueError):
            self.api.undo(tokens[0])
        self.api.act(b, "complete")
        self.api.act(b, "restore")
        self.assertEqual(self.api.get_view(done=True)["items"], [])
        self.assertEqual(self.counts(), [3, 0, 0, 0])

    def test_preserve_edits_and_restart(self):
        item = self.api.add_item(3, "买咖啡", "cart")
        token = self.api.act(item, "later")
        self.api.save_note(item, "冷萃")
        self.api.set_icon(item, "coffee")
        self.api.undo(token)
        row = MemoAPI(Database(self.path)).get_view(3)["items"][0]
        self.assertEqual((row["note"], row["icon"]), ("冷萃", "coffee"))

    def test_categories(self):
        cid = self.api.add_category("自定义", "book", "mint")
        with self.assertRaises(ValueError):
            self.api.add_category("自定义")
        with self.assertRaises(ValueError):
            self.api.delete_category(1)
        token = self.api.act(self.api.add_item(cid, "读书"), "delete")
        self.api.delete_category(cid)
        self.api.undo(token)
        self.assertEqual(self.counts(), [0, 0, 0, 1])
        self.assertEqual(self.api.get_view(4)["items"][0]["content"], "读书")

    def test_save_title(self):
        item = self.api.add_item(1, "原标题", "photo")
        self.api.save_note(item, "保留")
        self.api.save_title(item, "  中文新标题  ")
        for text in ("", "　 \t", None):
            with self.assertRaises(ValueError):
                self.api.save_title(item, text)
        row = MemoAPI(Database(self.path)).get_view()["items"][0]
        self.assertEqual((row["content"], row["note"], row["icon"]), ("中文新标题", "保留", "photo"))
        self.api.act(item, "complete")
        with self.assertRaises(ValueError):
            self.api.save_title(item, "误改")

    def test_move_undo(self):
        cid = self.api.add_category("阅读")
        item = self.api.add_item(1, "书单", "book")
        self.api.act(item, "pin")
        self.api.add_item(1, "另一条")
        original = self.api.get_view(1)
        first = self.api.move_item(item, cid)
        self.assertEqual(self.counts(), [1, 0, 0, 0, 1])
        second = self.api.move_item(item, 2)
        self.assertEqual(self.counts(), [1, 1, 0, 0, 0])
        self.assertEqual(self.api.undo(second)["category"], cid)
        self.assertEqual(self.api.undo(first)["category"], 1)
        self.assertEqual(self.api.get_view(1), original)
        for target in (1, 400, None):
            with self.assertRaises(ValueError):
                self.api.move_item(item, target)
        self.api.act(item, "complete")
        with self.assertRaises(ValueError):
            self.api.move_item(item, 3)

    def test_edit_category(self):
        cid = self.api.add_category("Book")
        self.api.add_item(cid, "阅读")
        self.api.add_category("Office")
        self.api.edit_category(cid, "Book", "book", "blue")
        self.api.edit_category(cid, "书架", "pen", "amber")
        for name in (" office ", "生活", "　"):
            with self.assertRaises(ValueError):
                self.api.edit_category(cid, name, "case", "blue")
        for system in range(1, 5):
            with self.assertRaises(ValueError):
                self.api.edit_category(system, "改名", "case", "blue")
        view = self.api.get_view(cid)
        cat = view["categories"][4]
        self.assertEqual((cat["name"], cat["icon"], cat["theme"], cat["count"]),
                         ("书架", "pen", "amber", 1))
        self.assertEqual(view["items"][0]["content"], "阅读")
        self.assertEqual([r["system_key"] for r in view["categories"][:4]],
                         [key for key, _ in DEFAULTS])

    def test_theme_independent_of_schema(self):
        from backend.preferences import read_theme
        self.assertEqual(read_theme(self.folder), "system")
        for mode in ("light", "system", "dark"):
            self.api.set_theme(mode)
            self.assertEqual(read_theme(self.folder), mode)
        with self.assertRaises(ValueError):
            self.api.set_theme("unknown")
        self.assertEqual(read_theme(self.folder), "dark")
        self.assertEqual(snapshot(self.db)["schema_version"], 3)
        self.assertEqual(list(self.folder.glob("*before-v3*")), [])

    def test_list_and_restore_trash(self):
        cid = self.api.add_category("临时")
        first = self.api.add_item(cid, "第一条", "star")
        second = self.api.add_item(2, "第二条")
        self.api.save_note(first, "原备注")
        self.api.act(first, "pin")
        self.api.act(first, "delete")
        self.api.act(second, "delete")
        self.assertEqual([r["id"] for r in self.api.list_trash()], [second, first])
        self.assertEqual(self.counts(), [0] * 5)
        self.api.restore_trash(second)
        self.assertEqual(self.counts()[1], 1)
        self.api.delete_category(cid)
        self.api.restore_trash(first)
        row = self.api.get_view(4)["items"][0]
        self.assertEqual((row["note"], row["is_pinned"], row["icon"]), ("原备注", 1, "star"))
        self.assertEqual(self.counts(), [0, 1, 0, 1])
        self.assertEqual(self.api.list_trash(), [])

    def test_purge_and_empty_invalidate_only_related_tokens(self):
        a, b, c = [self.api.add_item(1, x) for x in "甲乙丙"]
        other = self.api.act(c, "complete")
        ta, tb = self.api.act(a, "delete"), self.api.act(b, "delete")
        with self.assertRaises(ValueError):
            self.api.purge_item(c)
        self.assertEqual(self.api.purge_item(a), [a])
        self.assertEqual(len(snapshot(self.db)["items"]), 2)
        with self.assertRaises(ValueError):
            self.api.undo(ta)
        self.assertEqual(self.api.empty_trash(), [b])
        with self.assertRaises(ValueError):
            self.api.undo(tb)
        self.api.undo(other)
        self.assertEqual([i["id"] for i in snapshot(self.db)["items"]], [c])

    def test_search(self):
        custom = self.api.add_category("旅行")
        a = self.api.add_item(custom, "Meet 花店")
        b = self.api.add_item(3, "回访")
        self.api.save_note(b, "下周 mEET 花店 100%_")
        self.api.act(b, "complete")
        self.api.act(self.api.add_item(1, "MEET"), "delete")
        results = self.api.search(" meet ")
        self.assertEqual([x["id"] for x in results], [a, b])
        self.assertEqual(results[0]["category"], "旅行")
        self.assertTrue(results[0]["title_hit"])
        self.assertEqual(results[1]["status"], "done")
        self.assertIn("花店", results[1]["note"])
        self.assertTrue(results[1]["note_hit"])
        self.assertEqual(len(self.api.search("花店")), 2)
        self.assertEqual(len(self.api.search("%_")), 1)
        self.assertEqual(self.api.search(" "), [])

    def select_json(self, data):
        path = self.folder / "换机.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        self.window.create_file_dialog.return_value = (str(path),)
        return self.api.prepare_import()

    def test_import_roundtrip_and_online_backup(self):
        cid = self.api.add_category("出行", "trip", "rose")
        a = self.api.add_item(cid, "查车次", "calendar")
        self.api.save_note(a, "靠窗")
        self.api.set_due_date(a, "2028-02-29")
        self.api.act(a, "pin")
        self.api.act(self.api.add_item(1, "完成"), "complete")
        self.api.act(self.api.add_item(2, "删除"), "delete")
        expected = snapshot(self.db)
        path = self.folder / "导出.json"
        self.window.create_file_dialog.return_value = str(path)
        self.api.export("json")
        old = self.api.act(self.api.add_item(1, "本机记录"), "delete")
        before = snapshot(self.db)
        plan = self.api.prepare_import()
        self.assertEqual(self.window.create_file_dialog.call_args.args[0], webview.FileDialog.OPEN)
        self.assertEqual((plan["items"], plan["deleted"]), (3, 1))
        path.write_text("{}", encoding="utf-8")  # 确认时不能再读未经校验的新内容
        self.api.set_theme("dark")
        name = self.api.confirm_import(plan["token"])
        self.assertRegex(name, r"^memo_flow-before-import-\d{8}-\d{6}-\d{6}\.db$")
        with closing(sqlite3.connect(self.folder / name)) as db:
            db.row_factory = sqlite3.Row
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            for table in ("items", "categories"):
                rows = [dict(r) for r in db.execute("SELECT * FROM " + table + " ORDER BY id")]
                self.assertEqual(rows, sorted(before[table], key=lambda r: r["id"]))
        for key in ("items", "categories", "schema_version"):
            self.assertEqual(snapshot(self.db)[key], expected[key])
        with self.assertRaises(ValueError):
            self.api.undo(old)
        with self.assertRaises(ValueError):
            self.api.confirm_import(plan["token"])
        self.assertIn("dark", (self.folder / "appearance.json").read_text())
        self.assertEqual(self.counts(), [0, 0, 0, 0, 1])

    def test_invalid_import_preserves_exact_bytes(self):
        self.api.add_item(1, "数据不能丢")
        self.api.add_category("Worklist")
        original = self.path.read_bytes()
        for bad in ("{", "[]", "null", '{"items":[],"items":[]}', {"schema_version": 2}):
            with self.assertRaises(ValueError):
                self.select_json(bad)
            self.assertEqual(self.path.read_bytes(), original)
        for change in [
            lambda d: d.update(schema_version=4), lambda d: d.update(schema_version=True),
            lambda d: d["categories"].pop(1), lambda d: d.update(items={}),
            lambda d: d["categories"][0].update(name=" "),
            lambda d: d["categories"][1].update(name="wORKlist"),
            lambda d: d["categories"][1].update(system_key="idea"),
            lambda d: d["categories"][1].update(theme="invalid"),
            lambda d: d["categories"][1].update(icon="invalid"),
            lambda d: d["items"].append(d["items"][0]),
            lambda d: d["items"][0].update(category_id=888),
            lambda d: d["items"][0].update(content="　 "),
            lambda d: d["items"][0].update(status="done"),
            lambda d: d["items"][0].update(completed_at=utc_now()),
            lambda d: d["items"][0].update(icon="unknown"),
            lambda d: d["items"][0].update(created_at="not-a-date"),
            lambda d: d["items"][0].update(extra_meta="{"),
            lambda d: d["items"][0].update(is_pinned=True),
            lambda d: d["items"][0].pop("note"),
            lambda d: d["items"][0].pop("due_date"),
            lambda d: d["items"][0].update(due_date="2026-02-29"),
            lambda d: d["items"][0].update(due_date="20260101"),
        ]:
            data = snapshot(self.db)
            change(data)
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                self.select_json(data)
            self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.folder.glob("*before-import*")))

    def test_cancel_or_failed_import(self):
        initial = snapshot(self.db)
        token = self.api.act(self.api.add_item(1, "本机卡片"), "complete")
        before = self.path.read_bytes()
        self.window.create_file_dialog.return_value = None
        self.assertIsNone(self.api.prepare_import())
        self.window.create_file_dialog.return_value = str(self.path)
        with self.assertRaises(ValueError):
            self.api.prepare_import()
        key = self.select_json(initial)["token"]
        self.api.cancel_import(key)
        with self.assertRaises(ValueError):
            self.api.confirm_import(key)
        key = self.select_json(initial)["token"]
        with patch.object(Database, "_backup", side_effect=OSError), self.assertRaises(ValueError):
            self.api.confirm_import(key)
        self.assertEqual(self.path.read_bytes(), before)
        key = self.select_json(initial)["token"]
        with patch("backend.restore.insert_rows", side_effect=sqlite3.IntegrityError), self.assertRaises(ValueError):
            self.api.confirm_import(key)
        self.assertEqual(self.path.read_bytes(), before)
        self.api.undo(token)
        self.assertEqual(self.counts()[0], 1)

    def test_import_legacy_snapshot_and_deleted_history(self):
        i = self.api.add_item(1, "历史")
        self.api.act(i, "complete")
        data = snapshot(self.db)
        data["schema_version"] = 1
        for cat in data["categories"]:
            del cat["icon"], cat["theme"]
        del data["items"][0]["icon"], data["items"][0]["due_date"]
        data["items"][0]["deleted_at"] = utc_now()
        self.api.confirm_import(self.select_json(data)["token"])
        self.assertEqual(self.api.get_view(done=True)["items"], [])
        self.api.restore_trash(i)
        self.assertEqual(self.api.get_view(done=True)["items"][0]["id"], i)
        self.assertEqual(snapshot(self.db)["schema_version"], 3)

    def v2_database(self):
        path = self.folder / "old-v2.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA + """
                ALTER TABLE categories ADD COLUMN icon TEXT NOT NULL DEFAULT 'tag';
                ALTER TABLE categories ADD COLUMN theme TEXT NOT NULL DEFAULT 'iris';
                ALTER TABLE items ADD COLUMN icon TEXT NOT NULL DEFAULT '';
                ALTER TABLE items ADD COLUMN deleted_at TEXT;
                PRAGMA user_version=2;""")
            db.executemany("INSERT INTO categories(system_key,name) VALUES (?,?)", DEFAULTS)
            db.execute("""INSERT INTO items(category_id,content,note,created_at,updated_at,
                sort_order,icon,is_pinned) VALUES (2,'归档','明细',?,?,-8,'book',1)""",
                       (utc_now(), utc_now()))
        return path

    def test_v2_migration_verified_and_once(self):
        path = self.v2_database()
        for _ in range(2):
            data = snapshot(Database(path))
        self.assertEqual(data["schema_version"], 3)
        self.assertIsNone(data["items"][0].pop("due_date"))
        backup, = self.folder.glob("memo_flow-before-v3-*.db")
        self.assertRegex(backup.name, r"before-v3-\d{8}-\d{6}-\d{6}\.db$")
        with closing(sqlite3.connect(backup)) as db:
            db.row_factory = sqlite3.Row
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(dict(db.execute("SELECT * FROM items").fetchone()), data["items"][0])

    def test_v2_backup_failure_and_future_db(self):
        path = self.v2_database()
        before = path.read_bytes()
        with patch("backend.db.os.replace", side_effect=OSError), self.assertRaises(OSError):
            Database(path)
        self.assertEqual(path.read_bytes(), before)
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA user_version=4")
        before = path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "更新版"):
            Database(path)
        self.assertEqual(path.read_bytes(), before)

    def test_v2_quick_check_blocks_bad_copy(self):
        path = self.v2_database()
        before = path.read_bytes()
        connect = sqlite3.connect

        class BadBackup(sqlite3.Connection):
            def execute(self, sql, *args):
                if sql == "PRAGMA quick_check":
                    return super().execute("SELECT 'corrupt'")
                return super().execute(sql, *args)

        def open_db(name, **kwargs):
            if str(name).endswith(".tmp"):
                kwargs["factory"] = BadBackup
            return connect(name, **kwargs)

        with patch("backend.db.sqlite3.connect", side_effect=open_db):
            with self.assertRaisesRegex(RuntimeError, "校验失败"):
                Database(path)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(list(self.folder.glob("*before-v3*")))
        self.assertFalse(list(self.folder.glob("*.tmp")))

    def test_reorder_write_is_atomic(self):
        a, b, c = [self.api.add_item(1, label) for label in "甲乙丙"]
        with self.db.connect(write=True) as db:
            db.execute("""CREATE TRIGGER stop_last BEFORE UPDATE OF sort_order ON items
                       WHEN OLD.content='丙' BEGIN SELECT RAISE(ABORT,'中断末次写入'); END""")
        before = self.path.read_bytes()
        with self.assertRaises(sqlite3.IntegrityError):
            self.api.reorder_items(1, [a, b, c])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([i["id"] for i in self.api.get_view()["items"]], [c, b, a])

    def test_due_date_and_export(self):
        from backend.exports import markdown
        i = self.api.add_item(1, "行程")
        for value in ("2028-02-29", "2026-03-01", None):
            self.api.set_due_date(i, value)
            self.assertEqual(snapshot(self.db)["items"][0]["due_date"], value)
        for bad in ("2026-02-29", "", "2026-1-01", "2026-01-04T09:00", 1, [], True):
            with self.assertRaises(ValueError):
                self.api.set_due_date(i, bad)
        self.api.set_due_date(i, "2026-03-20")
        self.api.act(i, "complete")
        with self.assertRaises(ValueError):
            self.api.set_due_date(i, None)
        self.assertIn("截止 2026-03-20", markdown(snapshot(self.db)))
        self.api.act(i, "restore")
        self.api.act(i, "delete")
        with self.assertRaises(ValueError):
            self.api.set_due_date(i, None)
        self.assertNotIn("截止", markdown(snapshot(self.db)))

    def test_local_completion_counts(self):
        today = date.today()
        monday = today - timedelta(days=today.weekday())
        for n, day in enumerate((today, monday, monday - timedelta(days=1), today)):
            stamp = datetime.combine(day, time(0, 2)).astimezone(timezone.utc).isoformat()
            i = self.api.add_item(n+1, "复盘")
            with self.db.connect(write=True) as db:
                db.execute("UPDATE items SET status='done',completed_at=?,deleted_at=? WHERE id=?",
                           (stamp, stamp if n == 3 else None, i))
        expected = {"today": 1 + int(today == monday), "week": 2}
        self.assertEqual(self.api.completion_stats(), expected)
        self.assertEqual(self.api.get_view(done=True)["stats"], expected)

    def test_reorder_persistent_groups_and_add(self):
        p, q, a, b = [self.api.add_item(1, name) for name in "甲乙丙丁"]
        for i in (p, q):
            self.api.act(i, "pin")
        def order():
            return [r["id"] for r in MemoAPI(Database(self.path)).get_view()["items"]]
        self.assertEqual(order(), [q, p, b, a])
        stamps = {r["id"]: r["updated_at"] for r in snapshot(self.db)["items"]}
        self.api.reorder_items(1, [p, q, a, b])
        self.assertEqual(order(), [p, q, a, b])
        self.assertEqual(stamps, {r["id"]: r["updated_at"] for r in snapshot(self.db)["items"]})
        c = self.api.add_item(1, "最新")
        self.assertEqual(order(), [p, q, c, a, b])
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET sort_order=-80 WHERE id=?", (c,))
        d = self.api.add_item(1, "再加")
        self.assertEqual(order(), [p, q, d, c, a, b])

    def test_reorder_rejects_invalid_or_stale(self):
        p, a, b, done, trash = [self.api.add_item(1, name) for name in "甲乙丙丁戊"]
        self.api.act(p, "pin")
        self.api.act(done, "complete")
        self.api.act(trash, "delete")
        other = self.api.add_item(2, "跨分类")
        before = self.path.read_bytes()
        for ids in ([a, p, b], [], None, [p, a], [p, a, b, 9], [p, a, a], [True, a, b],
                    [p, a, other], [p, a, done], [p, a, trash], [p, a, str(b)]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.api.reorder_items(1, ids)
            self.assertEqual(self.path.read_bytes(), before)

    def test_import_v2_snapshot(self):
        i = self.api.add_item(2, "旧版", "calendar")
        data = snapshot(self.db)
        data["schema_version"] = 2
        del data["items"][0]["due_date"]
        self.api.set_due_date(i, "2028-08-01")
        self.api.confirm_import(self.select_json(data)["token"])
        row = snapshot(self.db)["items"][0]
        self.assertIsNone(row["due_date"])
        self.assertEqual(row["icon"], "calendar")

    def test_exports(self):
        item = self.api.add_item(2, "提交", "code")
        self.api.save_note(item, "第一行\n第二行")
        self.api.act(item, "complete")
        self.api.add_item(3, "取快递")
        self.api.act(self.api.add_item(3, "旧卡片"), "delete")
        dialog = self.window.create_file_dialog
        dialog.return_value = (str(self.folder / "复盘.md"),)
        self.assertEqual(self.api.export("md"), "复盘.md")
        self.assertEqual(dialog.call_args.args[0], webview.FileDialog.SAVE)
        self.assertEqual(dialog.call_args.kwargs["save_filename"], f"MemoFlow-{datetime.now():%Y-%m-%d}.md")
        md = (self.folder / "复盘.md").read_text(encoding="utf-8")
        self.assertIn("## 正事\n\n- [x] 提交\n  > 第一行\n  > 第二行", md)
        self.assertIn("- [ ] 取快递", md)
        self.assertNotIn("旧卡片", md)
        dialog.return_value = str(self.folder / "备份")
        self.assertEqual(self.api.export("json"), "备份.json")
        data = json.loads((self.folder / "备份.json").read_text(encoding="utf-8"))
        self.assertEqual(data["items"], snapshot(self.db)["items"])
        self.assertTrue(any(row["deleted_at"] for row in data["items"]))

    def test_cancel_and_invalid_extension(self):
        self.window.create_file_dialog.return_value = None
        self.assertIsNone(self.api.export("md"))
        self.window.create_file_dialog.return_value = str(self.path)
        with self.assertRaises(ValueError):
            self.api.export("json")
        self.assertEqual(self.counts(), [0, 0, 0, 0])
        with patch("backend.api.os.startfile", create=True) as start:
            self.api.open_folder()
            start.assert_called_once_with(str(self.folder))


if __name__ == "__main__":
    unittest.main()
