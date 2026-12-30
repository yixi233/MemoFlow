"""从项目根目录运行 python -m unittest discover -s tests -v。所有数据均为临时数据。"""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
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
        self.assertEqual(snapshot(db)["schema_version"], 2)
        backups = list(self.folder.glob("memo_flow-before-v2-*.db"))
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
