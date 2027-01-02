"""从项目根目录运行 python -m unittest discover -s tests -v。所有数据均为临时数据。"""
import json
import sqlite3
import sys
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
from backend.onboarding import read_onboarding, mark, seed_starters


class SkyTests(unittest.TestCase):
    frontend = Path(__file__).resolve().parents[1] / "frontend"

    def test_landscape_occlusion_order_and_offline_resources(self):
        from xml.etree import ElementTree
        source = (self.frontend / "index.html").read_text(encoding="utf8")
        start = source.index('<svg class="landscape"')
        sky = ElementTree.fromstring(source[start:source.index("</svg>",start)+6])
        layers = [el.get("class") for el in sky]
        order = ["night-sky","twilight","constellation","orbit sun","orbit moon","cloud","flock"]
        self.assertEqual([x for x in layers if x in order],order)
        scenes = [i for i,el in enumerate(sky) if el.get("data-scene")]
        self.assertEqual(len(scenes),6)
        self.assertGreater(min(scenes),layers.index("flock"))
        stars = sky.find("g[@class='constellation']")
        self.assertTrue(6 <= len(stars) <= 10)
        self.assertIn(len(stars.findall("use")),(2,3))
        self.assertIsNotNone(sky.find("g[@class='orbit moon']/use[@href='#crescent']"))
        self.assertFalse(any(el.tag=="feGaussianBlur" or not el.get("href","#").startswith("#")
                             for el in sky.iter()))
        for i in scenes:
            self.assertIsNotNone(sky[i].find(".//path[@fill='var(--far)']") if sky[i].get("data-scene")!="sky"
                                 else sky[i].find(".//g[@fill='var(--far)']"))

    def test_sky_timeline_budget(self):
        import re
        css = (self.frontend / "sky-switch.css").read_text(encoding="utf8")
        js = (self.frontend / "appearance.js").read_text(encoding="utf8")
        end = int(re.search(r"setTimeout\(settle,(\d+)\)",js)[1])
        self.assertEqual(end,1180)
        duration = int(re.search(r"transition-duration:(\d+)ms",css)[1])
        self.assertTrue(750<=duration<=850)
        for name,delay in (("sun",320),("moon",340)):
            pattern = r"transform (\d+)ms var\(--rise\) var\(--"+name+r"-wait,(\d+)ms\)"
            travel,wait = map(int,re.search(pattern,css).groups())
            self.assertEqual(wait,delay)
            self.assertEqual(travel+wait,1050)
            self.assertLess(travel+wait,end)
        self.assertNotIn("prefers-reduced-motion",css)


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

    def test_onboarding_isolated_atomic_and_corrupt(self):
        flags = self.folder / "onboarding.json"
        defaults = dict(starter_seeded=False, tray_hint_shown=False)
        self.assertEqual(read_onboarding(self.folder), defaults)
        for bad in [b"{", b"[]", b"\xff", b'{"starter_seeded":1,"tray_hint_shown":"false"}']:
            flags.write_bytes(bad)
            self.assertEqual(read_onboarding(self.folder), defaults)
        prefs = [self.folder / name for name in ("desktop.json", "appearance.json")]
        for path in prefs:
            path.write_bytes(b'{"test":true}')
        mark(self.folder, "starter_seeded")
        with patch("backend.onboarding.os.replace", side_effect=OSError), self.assertRaises(OSError):
            mark(self.folder, "tray_hint_shown")
        self.assertEqual(read_onboarding(self.folder), dict(defaults, starter_seeded=True))
        self.assertFalse(list(self.folder.glob("onboarding-*")))
        mark(self.folder, "tray_hint_shown")
        self.assertEqual(read_onboarding(self.folder), dict.fromkeys(defaults, True))
        self.assertTrue(all(path.read_bytes() == b'{"test":true}' for path in prefs))
        self.assertEqual(snapshot(self.db)["schema_version"], 3)
        self.assertEqual(snapshot(self.db)["items"], [])

    def test_starters_first_run_only_and_empty_restore(self):
        from backend.restore import validate, replace_snapshot
        empty = validate(snapshot(self.db))
        with patch("backend.onboarding.local_day", return_value=date(2028, 2, 29)):
            self.assertTrue(seed_starters(self.db, is_new_db=True))
        self.assertTrue(read_onboarding(self.folder)["starter_seeded"])
        self.assertEqual(self.counts(), [3, 0, 0, 0])
        items = validate(snapshot(self.db))[1]
        self.assertEqual([r["sort_order"] for r in items], [0, 1, 2])
        self.assertTrue(all(r["icon"] and not r["is_pinned"] for r in items))
        self.assertEqual([bool(r["note"]) for r in items], [True, False, False])
        self.assertEqual([r["due_date"] for r in items], [None, None, "2028-02-29"])
        self.assertFalse(seed_starters(self.db, is_new_db=True))
        self.assertEqual(len(snapshot(self.db)["items"]), 3)
        replace_snapshot(self.db, empty)
        self.assertFalse(seed_starters(self.db, is_new_db=True))
        self.assertEqual(snapshot(self.db)["items"], [])

    def test_starters_skip_empty_upgrade_and_existing_items(self):
        self.assertFalse(seed_starters(self.db, is_new_db=False))
        self.assertEqual(snapshot(self.db)["items"], [])
        self.api.add_item(3, "原记录")
        self.assertFalse(seed_starters(self.db, is_new_db=True))
        self.assertEqual(self.counts(), [0, 0, 1, 0])
        self.assertFalse(read_onboarding(self.folder)["starter_seeded"])

    def test_starters_transaction_rollback(self):
        with self.db.connect(write=True) as db:
            db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON items
                          WHEN NEW.sort_order=1 BEGIN SELECT RAISE(ABORT,'stop'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            seed_starters(self.db, is_new_db=True)
        self.assertEqual(snapshot(self.db)["items"], [])
        self.assertFalse(read_onboarding(self.folder)["starter_seeded"])

    def _tray(self, key="", registered="", silent=False):
        d, _ = self._edge_desktop(start_hidden=silent)
        d.cfg.update(hotkey=key, edge_hide=False, close_to_tray=True)
        d.form.Hide = Mock()
        d.tray, d.keys = Mock(), Mock(key=registered)
        return d

    def test_tray_balloon_once_even_after_restart(self):
        mark(self.folder, "starter_seeded")
        d = self._tray("Ctrl+Shift+K", "Ctrl+Shift+K")
        d.finish("close")
        d.form.Hide.assert_called_once()
        d.finish("hide")
        d.tray.ShowBalloonTip.assert_called_once()
        self.assertIn("Ctrl + Shift + K", d.tray.BalloonTipText)
        self.assertIn("托盘", d.tray.BalloonTipTitle)
        self.assertEqual(read_onboarding(self.folder), dict(starter_seeded=True, tray_hint_shown=True))
        again = self._tray()
        again.finish("hide")
        again.tray.ShowBalloonTip.assert_not_called()

    def test_tray_silent_launch_minimize_and_disabled(self):
        d = self._tray(silent=True)
        d.finish("hide")
        d.tray.ShowBalloonTip.assert_not_called()
        d = self._tray()
        d.finish("minimize")
        d.cfg["close_to_tray"] = False
        d.form.WindowState = 0
        d.finish("hide")
        d.tray.ShowBalloonTip.assert_not_called()
        self.assertFalse(read_onboarding(self.folder)["tray_hint_shown"])

    def test_tray_conflict_and_disabled_hotkey(self):
        for key in ("", "Ctrl+Alt+M"):
            with self.subTest(key=key):
                d = self._tray(key)
                d.finish("hide")
                d.tray.ShowBalloonTip.assert_called_once()
                self.assertNotIn("Ctrl", d.tray.BalloonTipText)
                self.assertIn("托盘图标", d.tray.BalloonTipText)
                (self.folder / "onboarding.json").unlink()

    def test_appearance_roundtrip_merge_and_independence(self):
        from backend.preferences import read_appearance, write_appearance, read_theme, write_theme, DEFAULTS
        path = self.folder / "appearance.json"
        path.write_text('{"theme":"dark","other":{"keep":7}}',encoding="utf8")
        self.assertEqual(read_appearance(self.folder),dict(DEFAULTS,theme="dark"))
        for name in ("desktop.json","onboarding.json"):
            (self.folder / name).write_bytes(b'{"old":1}')
        before = self.path.read_bytes()
        custom = dict(theme="dark",palette="moonlight",opacity=76,density="compact",font_size="large",
                      show_landscape=False,show_time=False,show_gestures=False,animations=False)
        write_appearance(self.folder,custom)
        self.assertEqual(self.api.get_appearance(),custom)
        self.assertEqual(write_theme(self.folder,"light"),"light")
        self.assertEqual(read_theme(self.folder),"light")
        self.assertEqual(read_appearance(self.folder),dict(custom,theme="light"))
        self.assertEqual(json.loads(path.read_text())["other"],{"keep":7})
        for name in ("desktop.json","onboarding.json"):
            self.assertEqual((self.folder/name).read_bytes(),b'{"old":1}')
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(snapshot(self.db)["schema_version"],3)

    def test_appearance_invalid_fallback(self):
        from backend.preferences import DEFAULTS, read_appearance
        file = self.folder / "appearance.json"
        self.assertEqual(read_appearance(self.folder),DEFAULTS)
        for data in [b"{",b"[]",b"null",b"\xff"]:
            file.write_bytes(data)
            self.assertEqual(read_appearance(self.folder),DEFAULTS)
        for opacity in [10,200,64,101,False,True,"77",77.8,None]:
            bad = dict(theme="auto",palette=["bad"],opacity=opacity,density=None,font_size=22,
                       show_landscape=1,show_time="false",show_gestures=[],animations=None)
            file.write_text(json.dumps(bad))
            self.assertEqual(read_appearance(self.folder),DEFAULTS)
            with self.assertRaises(ValueError):
                self.api.set_appearance("opacity",opacity)
        file.write_text('{"theme":"dark","palette":"missing","opacity":65}')
        self.assertEqual(read_appearance(self.folder),dict(DEFAULTS,theme="dark",opacity=65))

    def test_appearance_atomic_failure_and_recovery(self):
        from backend.preferences import read_appearance
        self.api.set_appearance("palette","sunset")
        before = (self.folder/"appearance.json").read_bytes()
        for operation in ("os.replace","os.fsync"):
            with patch("backend.preferences."+operation,side_effect=OSError), self.assertRaises(OSError):
                self.api.set_theme("dark")
            self.assertEqual((self.folder/"appearance.json").read_bytes(),before)
            self.assertFalse(list(self.folder.glob("appearance-*.tmp")))
        self.assertIsNone(self.api.preview_opacity(78))
        self.api.set_appearance("opacity",78)
        self.assertEqual(read_appearance(self.folder)["palette"],"sunset")

    def test_palette_startup_colors(self):
        from backend.preferences import window_color
        palettes = ("mist","jade","sky","sunset","moonlight","graphite")
        colors = set()
        css = (Path(__file__).resolve().parents[1]/"frontend")
        styles = (css/"style.css").read_text(encoding="utf8")+(css/"appearance.css").read_text(encoding="utf8")
        for p in palettes:
            for mode in ("light","dark"):
                color = window_color(mode,p)
                self.assertRegex(color,r"^#[0-9A-Fa-f]{6}$")
                self.assertIn(color.lower(),styles.lower())
                colors.add(color)
        self.assertEqual(len(colors),12)
        self.assertEqual(window_color("dark","invalid"),window_color("dark"))

    def test_desktop_opacity_and_trigger_strip(self):
        from backend.preferences import write_appearance,read_appearance
        write_appearance(self.folder,{"opacity":82})
        d,pos = self._edge_desktop()
        self.assertEqual(d.opacity,82)
        for requested,expected in [(45,.65),(160,1.0),(True,1.0),("67",1.0),(71,.71)]:
            self.api.preview_opacity(requested)
            self.assertAlmostEqual(d.form.Opacity,expected)
        self.assertEqual(read_appearance(self.folder)["opacity"],82)
        for side in (-1,1):
            d.edge = side
            d.slide(side*(d.normal[2]-6))
            self.assertEqual(d.form.Opacity,1.0)
            self.api.set_appearance("opacity",73)
            self.assertEqual(d.form.Opacity,1.0)
            d.expand()
            self.assertEqual(d.form.Opacity,.73)
        self.assertEqual(read_appearance(self.folder)["opacity"],73)

    def test_tray_wake_applies_opacity_before_show(self):
        from backend.preferences import write_appearance
        write_appearance(self.folder, {"opacity": 77})
        d, _ = self._edge_desktop(start_hidden=True)
        f = d.form
        f.Visible, f.Opacity = False, 1.0
        f.Show = Mock(side_effect=lambda: self.assertAlmostEqual(f.Opacity, .77))
        f.BringToFront, f.Activate, f.Handle, f.webview = Mock(), Mock(), Mock(), Mock()
        with patch.dict(sys.modules, {"backend.windows": Mock()}):
            d.show()
        f.Show.assert_called_once()
        self.assertFalse(d._silent_start)
        self.assertAlmostEqual(f.Opacity, .77)

    def unordered_database(self, version):
        path = self.folder / f"unordered-{version}.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA.replace(",\n    sort_order INTEGER NOT NULL DEFAULT 0", "", 1))
            db.execute(f"PRAGMA user_version={version}")
            db.executemany("INSERT INTO categories(id,system_key,name) VALUES (?,?,?)",
                           [(8,"idea","闪念"), (12,"work","正事"), (4,"life","生活"),
                            (18,"later","以后再说"), (6,None,"旧分类")])
            db.execute("INSERT INTO items(category_id,content,created_at,updated_at) VALUES(6,'旧记录',?,?)",
                       (utc_now(),utc_now()))
        return path

    def test_missing_category_order_migrates_once(self):
        for version in (1,3):
            path = self.unordered_database(version)
            db = Database(path)
            data = snapshot(db)
            self.assertEqual(data["schema_version"],3)
            self.assertEqual([c["id"] for c in data["categories"]],[4,6,8,12,18])
            self.assertEqual([c["sort_order"] for c in data["categories"]],list(range(5)))
            self.assertEqual(data["items"][0]["category_id"],6)
            ids = [18,6,12,8,4]
            MemoAPI(db).reorder_categories(category_ids=ids)
            self.assertEqual([c["id"] for c in snapshot(Database(path))["categories"]],ids)
        backups = list(self.folder.glob("memo_flow-before-*.db"))
        self.assertEqual(len(backups),2)
        for path in backups:
            with closing(sqlite3.connect(path)) as old:
                self.assertEqual(old.execute("PRAGMA quick_check").fetchone()[0],"ok")
                self.assertNotIn("sort_order",[r[1] for r in old.execute("PRAGMA table_info(categories)")])

    def test_missing_category_order_failure_is_atomic(self):
        path = self.unordered_database(3)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TRIGGER fail_order BEFORE UPDATE ON categories WHEN NEW.id=8
                         BEGIN SELECT RAISE(ABORT,'stop'); END""")
        before = path.read_bytes()
        with patch.object(Database,"_backup",return_value=None),self.assertRaises(RuntimeError):
            Database(path)
        self.assertEqual(path.read_bytes(),before)
        with self.assertRaises(sqlite3.IntegrityError):
            Database(path)
        self.assertEqual(path.read_bytes(),before)

    def test_legacy_json_category_array_order(self):
        self.api.add_category("保留分类")
        self.api.add_item(5,"旧备份内容")
        for version in (1,2,3):
            data = snapshot(self.db)
            data["schema_version"] = version
            data["categories"].reverse()
            ids = [c["id"] for c in data["categories"]]
            for cat in data["categories"]:
                del cat["sort_order"]
            self.api.confirm_import(self.select_json(data)["token"],False)
            saved = snapshot(self.db)
            self.assertEqual([c["id"] for c in saved["categories"]],ids)
            self.assertEqual([c["sort_order"] for c in saved["categories"]],list(range(5)))
            self.assertEqual(saved["items"],data["items"])

    def test_v091_cold_start_no_schema_or_preference_write(self):
        # 沿用 0.9.1 实际字段与 v3 快照，不存在独立的分类配置项。
        self.api.add_item(2,"读书",repeat=dict(kind="weekly",target=3))
        self.api.reorder_categories([3,2,4,1])
        config = self.folder / "appearance.json"
        config.write_bytes(b'{"theme":"system","palette":"jade"}')
        before = self.path.read_bytes(), config.read_bytes()
        again = MemoAPI(Database(self.path))
        self.assertEqual(again.get_appearance()["theme"],"system")
        self.assertEqual([c["id"] for c in again.get_view()["categories"]],[3,2,4,1])
        self.assertEqual(again.get_view(2)["items"][0]["repeat"]["target"],3)
        self.assertEqual((self.path.read_bytes(),config.read_bytes()),before)
        self.assertFalse(list(self.folder.glob("memo_flow-before-*.db")))

    def test_category_order_lifecycle_and_reset(self):
        study = self.api.add_category("学习")
        self.api.reorder_categories([3,study,1,4,2])
        later = self.api.add_category("出行")
        self.api.delete_category(study)
        expected = [3,1,4,2,later]
        data = snapshot(self.db)
        self.assertEqual([c["id"] for c in data["categories"]],expected)
        self.api.confirm_reset(self.api.prepare_reset()["token"],False)
        self.assertEqual([c["system_key"] for c in self.api.get_view()["categories"]],[k for k,_ in DEFAULTS])
        self.api.confirm_import(self.select_json(data)["token"],False)
        self.assertEqual(snapshot(self.db)["categories"],data["categories"])
        self.assertEqual([c["id"] for c in MemoAPI(Database(self.path)).get_view()["categories"]],expected)

    def test_category_order_persistent_and_snapshot(self):
        from backend.restore import validate,replace_snapshot
        extra = self.api.add_category("读书")
        i = self.api.add_item(1,"不改归属")
        self.api.add_step(i,"笔记")
        self.api.set_focus(i,True)
        before = snapshot(self.db)
        order = [extra,3,1,4,2]
        self.api.reorder_categories(order)
        again = MemoAPI(Database(self.path))
        rows = again.get_view()["categories"]
        self.assertEqual([r["id"] for r in rows],order)
        self.assertEqual([r["sort_order"] for r in rows],list(range(5)))
        data = snapshot(self.db)
        self.assertEqual(before["items"],data["items"])
        self.assertEqual({c["id"]:c["system_key"] for c in before["categories"]},
                         {c["id"]:c["system_key"] for c in data["categories"]})
        self.api.reorder_categories([1,2,3,4,extra])
        replace_snapshot(self.db,validate(json.loads(json.dumps(data))))
        new = again.add_category("末尾")
        self.assertEqual([r["id"] for r in again.get_view()["categories"]],order+[new])
        self.assertEqual(again.get_view(today=True)["groups"]["focus"][0]["category_id"],1)

    def test_category_order_stale_or_invalid_no_write(self):
        self.api.add_item(4,"保留")
        self.api.add_category("新分类")
        before=snapshot(self.db)
        for ids in (None,[],(),{},[1,2,3,4],[1,2,3,4,4],[1,2,3,4,90],
                    [True,2,3,4,5],[1,2,3,4,5.0],[1,2,3,4,"5"],[1,2,3,4,[]]):
            with self.subTest(ids=ids),self.assertRaises(ValueError):
                self.api.reorder_categories(ids)
            after=snapshot(self.db)
            for field in ("items","categories"):
                self.assertEqual(after[field],before[field])
        with self.db.connect(write=True) as db:
            db.execute("""CREATE TRIGGER stop_order BEFORE UPDATE OF sort_order ON categories
                          WHEN NEW.id=3 BEGIN SELECT RAISE(ABORT,'stop'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.api.reorder_categories([5,4,3,2,1])
        self.assertEqual(snapshot(self.db)["categories"],before["categories"])

    def test_steps_crud_and_order_timestamp(self):
        i = self.api.add_item(1, "准备面试")
        a = self.api.add_step(i, " 改 PPT ")["steps"][0]["id"]
        b = self.api.add_step(i, "练口语")["steps"][1]["id"]
        self.assertNotEqual(a, b)
        self.assertEqual(self.api.edit_step(i, a, " 修改 PPT ")["steps"][0]["text"], "修改 PPT")
        before = self.api.toggle_step(i, a)
        with patch("backend.steps.utc_now", side_effect=AssertionError("不能改变编辑时间")):
            self.api.reorder_steps(i, [b, a])
        row = self.api.get_view()["items"][0]
        self.assertEqual(row["steps"], list(reversed(before["steps"])))
        self.assertEqual(row["updated_at"], before["updated_at"])
        self.assertTrue(row["steps"][1]["done"])
        self.assertFalse(self.api.toggle_step(i, a)["steps"][1]["done"])
        self.api.delete_step(i, b)
        self.api.delete_step(i, a)
        self.assertNotIn("steps", json.loads(snapshot(self.db)["items"][0]["extra_meta"]))

    def test_steps_reject_invalid_zero_writes(self):
        i = self.api.add_item(1, "原子校验")
        key = self.api.add_step(i, "第一步")["steps"][0]["id"]
        second = self.api.add_step(i, "第二步")["steps"][1]["id"]
        before = snapshot(self.db)["items"]
        for ids in ([key], [key, key], [key, "未知"], [key, second, key], [[], second], None, "ab"):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.api.reorder_steps(i, ids)
        for method, args in [
            ("toggle_step", (i, "无效")), ("delete_step", (i, None)),
            ("edit_step", (i, key, " \n")), ("edit_step", (i, "不存在", "新内容")),
            ("add_step", (i, 0)), ("add_step", (i, "  ")), ("add_step", (True, "a")),
            ("add_step", (999, "a")), ("add_step", (i, "\x00"))
        ]:
            with self.subTest(method=method), self.assertRaises(ValueError):
                getattr(self.api, method)(*args)
        self.assertEqual(snapshot(self.db)["items"], before)

    def test_steps_limit_50(self):
        i = self.api.add_item(1, "上限")
        for n in range(50):
            self.api.add_step(i, str(n))
        before = snapshot(self.db)["items"]
        with self.assertRaisesRegex(ValueError, "50"):
            self.api.add_step(i, "超出上限")
        self.assertEqual(snapshot(self.db)["items"], before)
        self.assertEqual(len(self.api.get_view()["items"][0]["steps"]), 50)

    def test_steps_readonly_and_restore(self):
        i = self.api.add_item(1, "只读")
        steps = self.api.add_step(i, "步骤")["steps"]
        key = steps[0]["id"]
        for action in ("complete", "delete"):
            token = self.api.act(i, action)
            rows = self.api.list_trash() if action == "delete" else self.api.get_view(done=True)["items"]
            self.assertEqual(rows[0]["steps"], steps)
            before = snapshot(self.db)["items"]
            for method, args in [("add_step", ("添加",)), ("toggle_step", (key,)),
                                 ("edit_step", (key, "改写")), ("delete_step", (key,)),
                                 ("reorder_steps", ([key],))]:
                with self.subTest(action=action, method=method), self.assertRaises(ValueError):
                    getattr(self.api, method)(i, *args)
            self.assertEqual(snapshot(self.db)["items"], before)
            if action == "complete":
                self.api.undo(token)
            else:
                self.api.restore_trash(i)
            self.assertEqual(self.api.get_view()["items"][0]["steps"], steps)

    def test_steps_focus_and_move_undo_preserve_extensions(self):
        i = self.api.add_item(1, "预算")
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET extra_meta=? WHERE id=?", ('{"budget":{"limit":123}}', i))
        key = self.api.add_step(i, "检查")["steps"][0]["id"]
        self.api.set_focus(i, True)
        token = self.api.move_item(i, 2)
        steps = self.api.toggle_step(i, key)["steps"]
        self.api.undo(token)
        row = self.api.get_view(today=True)["groups"]["focus"][0]
        self.assertEqual(row["steps"], steps)
        self.assertEqual(json.loads(row["extra_meta"])["focus_order"], 1)
        self.api.set_focus(i, False)
        self.assertEqual(json.loads(self.api.get_view()["items"][0]["extra_meta"]),
                         {"budget":{"limit":123}, "steps":steps})
        self.api.set_focus(i, True)
        token = self.api.act(i, "delete")
        for n in range(3):
            self.api.set_focus(self.api.add_item(2, str(n)), True)
        self.api.undo(token)
        self.assertEqual(json.loads(self.api.get_view()["items"][0]["extra_meta"]),
                         {"budget":{"limit":123}, "steps":steps})

    def test_steps_invalid_extensions_preserved(self):
        i = self.api.add_item(1, "历史卡片")
        for raw in ['[1,2,3]', 'null', '{"steps":5}', '{"steps":[{}]}', '{"steps":null}', '{']:
            with self.db.connect(write=True) as db:
                db.execute("UPDATE items SET extra_meta=? WHERE id=?", (raw,i))
            self.assertEqual(self.api.get_view()["items"][0]["steps"], [])
            with self.assertRaisesRegex(ValueError, "保留原数据"):
                self.api.add_step(i, "不应写入")
            self.assertEqual(snapshot(self.db)["items"][0]["extra_meta"], raw)

    def test_steps_markdown_and_v3_roundtrip(self):
        from backend.exports import markdown
        from backend.restore import validate, replace_snapshot
        i = self.api.add_item(1, "准备面试")
        self.api.save_note(i, "下周复盘")
        a = self.api.add_step(i, "核对 [PPT] *终稿*")["steps"][0]["id"]
        self.api.toggle_step(i, a)
        self.api.add_step(i, "演练 <开场>")
        data = json.loads(json.dumps(snapshot(self.db)))
        self.assertEqual(data["schema_version"], 3)
        self.assertIn("- [ ] 准备面试\n  - [x] 核对 \\[PPT\\] \\*终稿\\*\n  - [ ] 演练 \\<开场\\>\n  > 下周复盘",
                      markdown(data))
        self.api.delete_step(i, a)
        replace_snapshot(self.db, validate(data))
        self.assertEqual(snapshot(self.db)["items"], data["items"])
        self.assertTrue(self.api.get_view()["items"][0]["steps"][0]["done"])

    def test_steps_concurrent_additions(self):
        from concurrent.futures import ThreadPoolExecutor
        i = self.api.add_item(1, "并发")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda n: self.api.add_step(i, str(n)), range(10)))
        entries = self.api.get_view()["items"][0]["steps"]
        self.assertEqual({e["text"] for e in entries}, set(map(str, range(10))))
        self.assertEqual(len({e["id"] for e in entries}), 10)

    def test_add_item_due_atomic_and_first_unpinned(self):
        pinned = self.api.add_item(2, "置顶")
        self.api.act(pinned, "pin")
        older = self.api.add_item(2, "原普通卡")
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET sort_order=-25 WHERE id=?", (older,))
            # 禁止事后 UPDATE，确保截止日随 INSERT 一并落盘。
            db.execute("""CREATE TRIGGER no_second_write BEFORE UPDATE ON items
                          BEGIN SELECT RAISE(ABORT,'unexpected second write'); END""")
        uid = self.api.add_item(2, " 修改代码 ", "code", due_date="2028-02-29")
        rows = self.api.get_view(2)["items"]
        self.assertEqual([row["id"] for row in rows], [pinned, uid, older])
        row = rows[1]
        self.assertEqual((row["content"], row["icon"], row["due_date"], row["sort_order"]),
                         ("修改代码", "code", "2028-02-29", -25))
        self.assertIsNone(rows[2]["due_date"])
        self.assertEqual(self.counts(), [0, 3, 0, 0])
        with self.db.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)

    def test_add_invalid_date_keeps_database(self):
        before = snapshot(self.db)
        for bad in ["", "2027-02-29", "2027-13-01", "2027-02-30", "2028-2-9", "明天", 1, False, []]:
            with self.subTest(due=bad), self.assertRaisesRegex(ValueError, "截止日期"):
                self.api.add_item(2, "无效日期", "pen", bad)
            self.assertEqual(snapshot(self.db)["items"], before["items"])

    def test_add_missing_category_keeps_database(self):
        removed = self.api.add_category("临时")
        self.api.delete_category(removed)
        before = self.counts()
        for bad in [removed, None, True, 0, -1, 2**64, "2"]:
            with self.subTest(category=bad), self.assertRaisesRegex(ValueError, "分类不存在"):
                self.api.add_item(bad, "无效分类", "pen", "2028-02-29")
        self.assertEqual(self.counts(), before)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM items").fetchone()[0], 0)

    def counts(self):
        return [c["count"] for c in self.api.get_view()["categories"]]

    def test_desktop_preferences(self):
        from backend.desktop import read_desktop, write_desktop, DEFAULTS
        from backend.preferences import read_theme
        self.api.set_theme("dark")
        previous = self.path.read_bytes()
        theme = (self.folder/"appearance.json").read_bytes()
        self.assertEqual(read_desktop(self.folder), DEFAULTS)
        cfg = dict(DEFAULTS, x=-900, y=200, width=410, height=728, on_top=True,
                   close_to_tray=False, hotkey="", edge_hide=True)
        write_desktop(self.folder, cfg)
        self.assertEqual(read_desktop(self.folder), cfg)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual((self.folder/"appearance.json").read_bytes(), theme)
        self.assertEqual(read_theme(self.folder), "dark")
        self.assertEqual(snapshot(self.db)["schema_version"], 3)
        for bad in ("[", "[]", '{"hotkey":"R","width":false,"on_top":"false"}'):
            (self.folder/"desktop.json").write_text(bad, encoding="utf-8")
            self.assertEqual(read_desktop(self.folder), DEFAULTS)

    def test_clamp_geometry(self):
        from backend.desktop import clamp
        primary = (0, 0, 1920, 1040)
        second = (-1600, 20, 1600, 880)
        normal = (-1050, 45, 410, 690)
        self.assertEqual(clamp(normal, [primary, second]), normal)
        self.assertEqual(clamp(normal, [primary]), (0, 45, 410, 690))
        self.assertEqual(clamp((0, 0, 2200, 1200), [primary]), primary)
        self.assertEqual(clamp((1900, 980, 1, -5), [primary]), (1600, 620, 320, 420))
        self.assertEqual(clamp((None, None, 396, 652), [primary]), (762, 194, 396, 652))

    def test_global_hotkey(self):
        from backend.desktop import parse_hotkey
        self.assertEqual(parse_hotkey("alt + ctrl + m"), ("Ctrl+Alt+M", 3, 77))
        self.assertEqual(parse_hotkey("Ctrl+Shift+Space"), ("Ctrl+Shift+Space", 6, 32))
        self.assertEqual(parse_hotkey("Win+F8"), ("Win+F8", 8, 119))
        self.assertEqual(parse_hotkey(""), ("", 0, 0))
        for value in ("Ctrl", "J", "Ctrl+F20", "Alt+Alt+X", None, True, "Alt++N"):
            with self.assertRaises(ValueError):
                parse_hotkey(value)

    def test_autostart_value(self):
        from backend.desktop import RUN, autostart, run_command
        import sys
        from unittest.mock import MagicMock
        reg = MagicMock()
        command = run_command(r"C:\Program Files\Memo Flow\MemoFlow.exe")
        self.assertEqual(command, r'"C:\Program Files\Memo Flow\MemoFlow.exe" --tray')
        self.assertEqual(run_command("pythonw.exe", r"C:\My App\main.py"),
                         r'pythonw.exe "C:\My App\main.py" --tray')
        reg.QueryValueEx.side_effect = [FileNotFoundError(), (command,reg.REG_SZ), FileNotFoundError()]
        with patch.dict(sys.modules, {"winreg": reg}):
            self.assertFalse(autostart(command))
            self.assertTrue(autostart(command, True))
            reg.CreateKeyEx.assert_called_once_with(reg.HKEY_CURRENT_USER, RUN, 0, reg.KEY_SET_VALUE)
            reg.SetValueEx.assert_called_once_with(reg.CreateKeyEx().__enter__(),
                                                   "MemoFlow", 0, reg.REG_SZ, command)
            self.assertFalse(autostart(command, False))
            reg.DeleteValue.assert_called_once_with(reg.OpenKey().__enter__(), "MemoFlow")

    def test_instance_identity(self):
        from backend.desktop import instance_name
        self.assertEqual(instance_name(self.folder), instance_name(self.folder/"child"/".."))
        self.assertNotEqual(instance_name(self.folder), instance_name(self.folder/"sandbox"))

    @unittest.skipUnless(__import__("os").name == "nt", "仅 Windows")
    def test_instance_event(self):
        from backend.windows import Instance
        a = Instance(self.folder)
        b = Instance(self.folder)
        other = Instance(self.folder/"isolated")
        try:
            self.assertTrue(a.acquire())
            self.assertFalse(b.acquire())
            self.assertTrue(other.acquire())
            self.assertTrue(a.requested())
            self.assertFalse(a.requested())
            self.assertFalse(other.requested())
            a.close()
            self.assertTrue(b.acquire())
        finally:
            a.close()
            b.close()
            other.close()

    def _edge_desktop(self, *, start_hidden=False):
        from types import SimpleNamespace as NS
        from backend.desktop import DEFAULTS
        from backend.shell import Desktop
        inst = Mock()
        inst.requested.return_value = False
        d = Desktop(self.window, inst, self.folder, dict(DEFAULTS, edge_hide=True), None, start_hidden=start_hidden)
        d.ui = lambda call: call()
        self.api._desktop = d
        area = NS(Left=0, Right=1280, Top=0, Width=1280, Height=900)
        pos = NS(X=400, Y=300)
        d.F = NS(FormWindowState=NS(Normal=0, Minimized=1), Control=NS(MouseButtons=0),
                 MouseButtons=NS(**{"None":0}), Cursor=NS(Position=pos), Screen=NS(FromControl=lambda f: NS(WorkingArea=area)))
        d.Rect = lambda *args: args
        d.Region = lambda r: r
        class Form(NS):
            @property
            def Bounds(self):
                return self.Left, self.Top, self.Width, self.Height

            @Bounds.setter
            def Bounds(self, value):
                self.Left, self.Top, self.Width, self.Height = value
                d.moved(self, None)  # WinForms 同步派发 LocationChanged

        d.form = Form(Visible=True, Enabled=True, TopMost=False, WindowState=0,
                      Left=880, Top=54, Width=396, Height=652)
        d.timer = NS(Interval=100)
        d.menu = NS(Visible=False)
        d.minimum = (320, 420)
        d.ready = d.reduced = True
        d.normal = d.form.Bounds
        return d, pos

    def test_mini_config(self):
        from backend.desktop import read_desktop, write_desktop, DEFAULTS as settings
        path = self.folder / "desktop.json"
        path.write_text('{"x":72,"edge_hide":true}')
        self.assertEqual(read_desktop(self.folder), dict(settings, x=72, edge_hide=True))
        cfg = dict(settings, mini_x=-540, mini_y=32, mini_mode=True, mini_opacity=65, mini_hover_clear=False)
        write_desktop(self.folder, cfg)
        self.assertEqual(read_desktop(self.folder), cfg)
        for bad in (10, 200, True, 88.5, "95", None):
            path.write_text(json.dumps(dict(mini_opacity=bad, mini_x=False, mini_hover_clear=0, mini_mode=1)))
            self.assertEqual(read_desktop(self.folder), settings)

    def _mini_desktop(self):
        from types import SimpleNamespace
        d, pos = self._edge_desktop()
        d.F.FormStartPosition = SimpleNamespace(Manual=0)
        d.Size = lambda *args: args
        d.areas = lambda: [(0, 0, 1280, 900), (-1600, 30, 1600, 1000)]
        d.full_minimum = d.minimum
        d.scale = 1
        return d, pos

    def test_mini_geometry(self):
        d, _ = self._mini_desktop()
        full = d.normal = d.form.Bounds = (-920, 120, 470, 701)
        d.switch_mode(True)
        self.assertEqual(d.normal, (-300, 50, 280, 136))
        self.assertEqual(d.form.MinimumSize, (280, 136))
        d.form.Bounds = (-740, 800, 280, 136)
        self.api.mini_height(900, 1.5)
        self.assertEqual(d.normal, (-740, 340, 420, 690))
        d.switch_mode(False)
        self.assertEqual(d.normal, full)
        self.assertEqual(d.form.MinimumSize, (320, 420))
        d.switch_mode(True)
        self.assertEqual(d.normal[:2], (-740, 340))
        d.areas = lambda: [(0, 0, 850, 480)]
        d.fit_mini(460, 1.5)
        self.assertEqual(d.normal, (0, 0, 420, 480))
        d.switch_mode(False)
        self.assertEqual(d.normal, (0, 0, 470, 480))

    def test_mini_opacity(self):
        d, pos = self._mini_desktop()
        d.set_opacity(71)
        d.preview_mini(67)
        self.assertEqual(d.form.Opacity, .67)
        d.preview_mini(None)
        d.switch_mode(True)
        d.cfg["edge_hide"] = False
        self.assertEqual(d.form.Opacity, .85)
        pos.X, pos.Y = 1200, 45
        d.tick()
        self.assertEqual(d.form.Opacity, 1)
        d.cfg["mini_hover_clear"] = False
        d.tick()
        self.assertEqual(d.form.Opacity, .85)
        for obj, name in [(d, "guard"), (d.menu, "Visible"), (d, "dialogs")]:
            setattr(obj, name, True)
            d.tick()
            self.assertEqual(d.form.Opacity, 1)
            setattr(obj, name, False)
        d.slide(274)
        self.assertEqual(d.form.Opacity, 1)
        d.expand()
        self.assertEqual(d.form.Opacity, .85)
        d.switch_mode(False)
        self.assertEqual(d.form.Opacity, .71)

    def test_mini_edge_anchor(self):
        from backend.desktop import read_desktop
        for x, side, anchor in [(-34, -1, 0), (1040, 1, 1000)]:
            d, _ = self._mini_desktop()
            d.switch_mode(True)
            d.form.Bounds = (x, 650, 280, 136)
            d.snap()
            d.fit_mini(340, 1)
            d.persist()
            self.assertEqual(d.edge, side)
            self.assertEqual(d.normal, (anchor, 560, 280, 340))
            self.assertEqual(d.form.Left, anchor + side*274)
            self.assertEqual(read_desktop(self.folder)["mini_x"], anchor)
            d.expand()
            d.fit_mini(190, 1)
            self.assertEqual((d.form.Left, d.edge, d.form.Height), (anchor, side, 190))

    def test_mini_selection(self):
        today = date.today()
        self.assertFalse(self.api.mini_view()["items"])
        a = self.api.add_item(1, "今日", "", today.isoformat())
        b = self.api.add_item(2, "逾期", "", (today-timedelta(days=1)).isoformat())
        c = self.api.add_item(3, "置顶")
        self.api.act(a, "pin")
        self.api.act(c, "pin")
        self.api.add_item(2, "明天", "", (today+timedelta(days=1)).isoformat())
        self.assertEqual([i["id"] for i in self.api.mini_view()["items"]], [b,a,c])
        self.api.set_focus(c, True)
        self.api.act(c, "complete")
        view = self.api.mini_view()
        self.assertTrue(view["focused"])
        self.assertEqual([(i["id"], i["status"]) for i in view["items"]], [(c, "done")])

    def test_mini_atomic_add(self):
        with patch("backend.focus.change", side_effect=ValueError), self.assertRaises(ValueError):
            self.api.add_item(1, "回滚", mini=True)
        self.assertFalse(self.api.get_view()["items"])
        for i in range(4):
            item = self.api.add_item(1, str(i), mini=True)
            self.assertEqual(item["focused"], i < 3)
        self.assertEqual(len(self.api.mini_view()["items"]), 3)
        self.assertEqual(len(self.api.get_view()["items"]), 4)

    def test_snap_past_edges_and_bounds_reentry(self):
        from backend.desktop import read_desktop
        for x, side, anchor, cursor in [(-80, -1, 0, 110), (960, 1, 884, 1100),
                                         (1014, 1, 884, 1170)]:
            with self.subTest(x=x):
                d, pos = self._edge_desktop()
                pos.X, pos.Y = cursor, 68  # 松手点仍在原窗口及展开后标题栏内
                d.form.Bounds = (x, 54, 396, 652)
                d.until = float("inf")
                with patch.object(d, "remember", wraps=d.remember) as remember:
                    d.tick()  # 越界必须在首次松手检查完成，不等待 moved 防抖
                    remember.assert_called_once()
                self.assertIsNone(d.changed)
                self.assertFalse(d._sliding)
                self.assertEqual(d.normal, (anchor, 54, 396, 652))
                self.assertEqual((d.edge, d.offset, d.form.Left), (side, side*390, anchor+side*390))
                self.assertEqual(d.form.Region[2], 6)
                d.moved()
                d.tick()
                self.assertEqual(d.offset, side*390)
                cfg = read_desktop(self.folder)
                self.assertEqual(tuple(cfg[k] for k in ("x","y","width","height")), d.normal)
                pos.X = 1 if side < 0 else 1278
                d.tick()
                self.assertEqual((d.form.Left, d.offset), (anchor, 0))
                d.form.Bounds = (17 if side < 0 else 867, 54, 396, 652)
                d.snap()
                self.assertIsNone(d.edge)

    def test_push_protections_and_strip_reentry(self):
        for name in ("guard", "dialogs", "menu", "disabled", "startup"):
            with self.subTest(protection=name):
                d, pos = self._edge_desktop()
                d.guard = name == "guard"
                d.dialogs = int(name == "dialogs")
                d.menu.Visible = name == "menu"
                d.form.Enabled = name != "disabled"
                d.ready = name != "startup"
                d.form.Bounds = (1014, 54, 396, 652)
                d.tick()
                self.assertEqual((d.edge, d.form.Left, d.offset, d.cfg["x"]), (1, 884, 0, 884))
        d, pos = self._edge_desktop()
        pos.X, pos.Y = 1274, 66
        d.form.Bounds = (1014, 54, 396, 652)
        d.tick()
        d.tick()
        self.assertEqual(d.offset, 390)  # 直接在触发边松手不能立即弹开
        pos.X = 1273
        d.tick()
        self.assertEqual(d.offset, 390)
        d.reduced = False
        pos.X = 1274
        d.tick()
        self.assertTrue(0 < d.offset < 390)
        for _ in range(25):
            d.tick()
        self.assertEqual((d.offset, d.form.Left, d.cfg["x"]), (0, 884, 884))

    def test_light_snap_waits_for_pointer_exit(self):
        for x, side, anchor in [(0,-1,0), (12,-1,0), (16,-1,0),
                                 (884,1,884), (872,1,884), (868,1,884)]:
            with self.subTest(x=x), patch("backend.shell.monotonic", return_value=100) as clock:
                d, pos = self._edge_desktop()
                pos.X, pos.Y = anchor+120, 64
                d.form.Bounds = (x, 54, 396, 652)
                clock.return_value += 0.2
                d.tick()
                self.assertEqual((d.edge, d.form.Left, d.offset), (side, anchor, 0))
                clock.return_value += 2
                d.tick()
                self.assertEqual(d.offset, 0)
                pos.X = 600
                d.tick()
                clock.return_value += 0.51
                d.tick()
                self.assertEqual(d.offset, 0)
                clock.return_value += 0.02
                d.tick()
                self.assertEqual(d.offset, side*390)

    def test_edge_live_recovery_without_moved(self):
        for stale in (True, False):
            with self.subTest(stale=stale):
                d, pos = self._edge_desktop()
                d.form.Left = 1014  # 故意不触发 LocationChanged
                if not stale:
                    d.normal = d.form.Bounds
                self.assertIsNone(d.changed)
                for obj, attr, value in [(d.F.Control, "MouseButtons", 1), (d.form, "Visible", False),
                                         (d.form, "WindowState", 1), (d, "_sliding", True)]:
                    with patch.object(obj, attr, value):
                        d.tick()
                        self.assertEqual((d.form.Left, d.offset), (1014, 0))
                with patch.dict(d.cfg, edge_hide=False):
                    d.tick()
                    self.assertEqual(d.form.Left, 1014)
                d.tick()
                self.assertEqual((d.edge, d.offset, d.normal[0]), (1, 390, 884))
                # 半隐位置不能被下一帧当成新的越界位置。
                with patch.object(d, "_geometry", side_effect=AssertionError("读取了半隐坐标")):
                    d.tick()
                d.expand()
                d.form.Left = 420
                d.tick()
                self.assertIsNone(d.edge)
                self.assertEqual(d.normal[0], 420)

    def test_edge_minimize_saves_only_expanded_position(self):
        from backend.desktop import read_desktop
        for x, folded, expected in [(325, False, 325), (1014, False, 884),
                                     (1014, True, 884), (-80, True, 0)]:
            with self.subTest(x=x, folded=folded):
                d, _ = self._edge_desktop()
                d.form.Bounds = (x, 54, 396, 652)
                if folded:
                    d.tick()
                    self.assertEqual(abs(d.offset), 390)
                d.finish("minimize")
                self.assertEqual(read_desktop(self.folder)["x"], expected)
                self.assertEqual(d.form.WindowState, d.F.FormWindowState.Minimized)

    @unittest.skipUnless(sys.platform == "win32", "Win32")
    def test_edge_native_geometry_and_hardware_buttons(self):
        from backend import windows
        d, _ = self._edge_desktop()
        d.form.Handle = Mock()
        d.form.Handle.ToInt64.return_value = 123
        # 模拟负坐标副屏，WinForms 的缓存仍指向主屏。
        def monitor_info(handle, pointer):
            info = pointer._obj
            self.assertEqual(info.cbSize, windows.C.sizeof(windows.MonitorInfo))
            info.rcWork = windows.W.RECT(-1600, 30, 0, 1000)
            return True

        def window_rect(handle, pointer):
            r = pointer._obj
            r.left, r.top, r.right, r.bottom = -266, 60, 130, 712
            return True

        with patch.object(windows, "_monitor", return_value=7) as monitor, \
             patch.object(windows, "_monitor_info", side_effect=monitor_info), \
             patch.object(windows, "_window_rect", side_effect=window_rect), \
             patch.object(windows, "_key_state") as key:
            for code in (1, 2):
                key.side_effect = lambda k: -32768 if k == code else 0
                d.tick()
                self.assertEqual(d.offset, 0)
                monitor.assert_not_called()
            key.side_effect = lambda k: 1  # 低位表示曾经按过
            d.tick()
            monitor.assert_called_once_with(123, 2)
            self.assertEqual((d.normal, d.offset), ((-396, 60, 396, 652), 390))
            d.expand()
            monitor.return_value = 0
            self.assertEqual(d._geometry(), (d.form.Bounds, (0, 0, 1280, 900)))

    def test_edge_safety_and_geometry(self):
        from backend.desktop import read_desktop
        d, pos = self._edge_desktop()
        d.snap()
        self.assertEqual(d.normal, (884, 54, 396, 652))

        def idle():
            d.left, d.until = -1, 0
            d.tick()

        self.api.desktop_guard(4, True, True)
        self.api.desktop_guard(3, False, True)
        idle()
        self.assertEqual(d.offset, 0)
        self.api.desktop_guard(5, False, True)
        def cancel_dialog():
            idle()
            self.assertEqual(d.offset, 0)
            raise OSError("cancel")
        with self.assertRaises(OSError):
            self.api._file_dialog(cancel_dialog)
        self.assertEqual(d.dialogs, 0)
        for obj, name, value in [(d.form,"Enabled",False), (d.menu,"Visible",True),
                                 (d.F.Control,"MouseButtons",1)]:
            with patch.object(obj, name, value):
                idle()
                self.assertEqual(d.offset, 0)
        idle()
        self.assertEqual((d.form.Left, d.form.Region), (1274, (0,0,6,652)))
        d.moved()
        d.persist()
        self.assertEqual(read_desktop(self.folder)["x"], 884)
        pos.X = 1278
        d.tick()
        self.assertEqual((d.form.Left,d.offset,d.form.TopMost), (884,0,False))
        d.form.Bounds = (6, 54, 396, 652)
        d.snap()
        idle()
        self.assertEqual((d.form.Left, d.form.Region), (-390, (390,0,6,652)))
        self.api.desktop_guard(6, True, False)
        self.assertEqual((d.form.Left,d.offset), (0,0))
        self.api.desktop_resize(2560, 123)
        self.assertEqual(d.form.Bounds, (0,54,1280,420))
        d.form.Bounds = (40, 54, 396, 652)
        d.snap()
        self.assertIsNone(d.edge)

    def test_key_conflict_preserves_previous_registration(self):
        import ctypes
        import importlib.util
        from unittest.mock import MagicMock
        spec = importlib.util.spec_from_file_location("backend._test_win",
                    Path(__file__).resolve().parents[1]/"backend"/"windows.py")
        win = importlib.util.module_from_spec(spec)
        with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **k: MagicMock()), \
             patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True):
            spec.loader.exec_module(win)
        key = win.Hotkey.__new__(win.Hotkey)
        key.key, key.slot, key.hwnd = "Ctrl+Alt+M", 1, 123
        win.register.return_value = False
        with self.assertRaisesRegex(ValueError, "占用"):
            key.change("Ctrl+Alt+N")
        self.assertEqual(key.key, "Ctrl+Alt+M")
        win.unregister.assert_not_called()
        win.register.return_value = True
        self.assertEqual(key.change("Ctrl+Alt+N"), "Ctrl+Alt+N")
        win.unregister.assert_called_once_with(123, 1)
        self.assertEqual(key.change(""), "")
        win.unregister.assert_called_with(123, 2)

    def test_compat_unlock_before_restart(self):
        import main
        import sys
        from types import SimpleNamespace as NS
        calls = []
        instance = Mock()
        instance.close.side_effect = lambda: calls.append("unlock")
        def spawn(args, **options):
            self.assertEqual(args[-2:], ["--compat", "--tray"])
            self.assertEqual(options["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
            calls.append("spawn")
        native = NS(Instance=lambda path: instance)
        fake_os = NS(name="nt", getenv=lambda key: str(self.folder), environ={})
        with patch.dict(sys.modules, {"backend.windows": native}), \
             patch.object(main, "os", fake_os), patch.object(main, "run", return_value=True), \
             patch.object(sys, "argv", ["main.py","--tray"]), \
             patch.object(main, "subprocess", NS(Popen=spawn, CREATE_NO_WINDOW=0)):
            main.main()
            instance.acquire.return_value = False
            main.main()
        self.assertEqual(calls, ["unlock", "spawn"])

    def test_hotkey_foreground_logic(self):
        import sys
        from types import SimpleNamespace as NS
        from backend.desktop import DEFAULTS
        from backend.shell import Desktop
        d = Desktop(self.window, Mock(), self.folder, DEFAULTS.copy(), None)
        d.F = NS(FormWindowState=NS(Minimized=1))
        d.form = NS(Enabled=True, WindowState=0, Visible=True, Handle=NS(ToInt64=lambda:42))
        d.send, d.show = Mock(), Mock()
        win = NS(foreground=lambda:42)
        with patch.dict(sys.modules, {"backend.windows":win}):
            d.hotkey()
            d.send.assert_called_once_with("hide")
            d.cfg["close_to_tray"] = False
            d.hotkey()
            d.send.assert_called_with("minimize")
            for field, value in (("Visible",False), ("WindowState",1)):
                with patch.object(d.form, field, value):
                    d.hotkey()
            win.foreground = lambda:123
            d.hotkey()
            self.assertEqual(d.show.call_count, 3)
            d.show.assert_called_with("quick")
            d.form.Enabled = False
            d.hotkey()
            self.assertEqual(d.show.call_count, 3)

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

    def test_direct_import(self):
        self.api.add_item(1,"快照中的记录")
        data = snapshot(self.db)
        old = self.api.act(self.api.add_item(2,"本地记录"),"delete")
        key = self.select_json(data)["token"]
        with patch.object(Database,"_backup") as backup:
            self.assertIsNone(self.api.confirm_import(key,False))
            backup.assert_not_called()
        self.assertFalse(list(self.folder.glob("*before-import*")))
        self.assertEqual(snapshot(self.db)["items"],data["items"])
        with self.assertRaises(ValueError):
            self.api.undo(old)
        with self.assertRaises(ValueError):
            self.api.confirm_import(key,False)

    def test_direct_reset(self):
        cid = self.api.add_category("自定义分类")
        old = self.api.act(self.api.add_item(cid,"临时记录"),"complete")
        key = self.api.prepare_reset()["token"]
        with patch.object(Database,"_backup") as backup:
            self.assertIsNone(self.api.confirm_reset(key,False))
            backup.assert_not_called()
        self.assertFalse(list(self.folder.glob("*before-reset*")))
        after = snapshot(self.db)
        self.assertEqual(after["schema_version"],3)
        self.assertEqual([(c["system_key"],c["name"]) for c in after["categories"]],list(DEFAULTS))
        self.assertEqual([i["id"] for i in after["items"]],[1,2,3])
        self.assertTrue(read_onboarding(self.folder)["starter_seeded"])
        with self.assertRaises(ValueError):
            self.api.undo(old)
        with self.assertRaises(ValueError):
            self.api.confirm_reset(key,False)

    def test_direct_failure_rolls_back(self):
        data = snapshot(self.db)
        undo = self.api.act(self.api.add_item(1,"保留记录"),"complete")
        before = self.path.read_bytes()
        for method, key, target in (
                (self.api.confirm_import,self.select_json(data)["token"],"insert_rows"),
                (self.api.confirm_reset,self.api.prepare_reset()["token"],"insert_starters")):
            with patch("backend.restore."+target,side_effect=sqlite3.IntegrityError), self.assertRaises(ValueError):
                method(key,False)
            self.assertEqual(self.path.read_bytes(),before)
            self.assertFalse(list(self.folder.glob("*before-*")))
        self.api.undo(undo)
        self.assertEqual(self.api.get_view()["items"][0]["content"],"保留记录")

    def test_backup_requires_bool_before_consuming_tokens(self):
        from backend.restore import _replace, replace_snapshot, reset_database, validate
        data = snapshot(self.db)
        rows = validate(data)
        for method in (self.api.confirm_import,self.api.confirm_reset):
            before = self.path.read_bytes()
            key = (self.select_json(data) if method==self.api.confirm_import else self.api.prepare_reset())["token"]
            for bad in (0,1,"",None,[],{},0.0,"false"):
                for fn,args in ((method,(key,)), (_replace,(self.db,"reset",Mock())),
                                (replace_snapshot,(self.db,rows)), (reset_database,(self.db,))):
                    with self.assertRaisesRegex(ValueError,"布尔值"):
                        fn(*args,backup=bad)
            self.assertEqual(before,self.path.read_bytes())
            self.assertIsNone(method(key,False))
        self.assertFalse(list(self.folder.glob("*before-*")))

    def test_reset_restores_installation_and_preserves_backup(self):
        from backend.desktop import write_desktop, DEFAULTS as desktop
        self.api.set_theme("dark")
        write_desktop(self.folder, dict(desktop, mini_mode=True, mini_x=377))
        mark(self.folder, "tray_hint_shown")
        mark(self.folder, "starter_seeded")
        prefs = {p: p.read_bytes() for p in self.folder.glob("*.json")}
        cid = self.api.add_category("出行", "trip", "rose")
        item = self.api.add_item(cid, "查车次", "calendar")
        self.api.add_step(item, "查周末票")
        self.api.set_focus(item, True)
        self.api.save_note(item, "靠窗")
        self.api.act(self.api.add_item(1, "已完成"), "complete")
        undo = self.api.act(self.api.add_item(2, "删除"), "delete")
        before = snapshot(self.db)
        imported = self.select_json(before)["token"]
        plan = self.api.prepare_reset()
        self.assertEqual((plan["categories"], plan["items"], plan["deleted"]), (5, 3, 1))
        name = self.api.confirm_reset(plan["token"])
        self.assertRegex(name, r"^memo_flow-before-reset-\d{8}-\d{6}-\d{6}\.db$")
        with closing(sqlite3.connect(self.folder / name)) as db:
            db.row_factory = sqlite3.Row
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            for table in ("categories", "items"):
                self.assertEqual([dict(r) for r in db.execute("SELECT * FROM "+table+" ORDER BY id")],
                                 sorted(before[table], key=lambda r:r["id"]))
        after = snapshot(self.db)
        self.assertEqual(after["schema_version"], 3)
        self.assertEqual([(c["id"], c["system_key"], c["name"], c["sort_order"], c["icon"], c["theme"])
                          for c in after["categories"]], [
            (1,"idea","闪念",0,"bulb","iris"), (2,"work","正事",1,"case","blue"),
            (3,"life","生活",2,"home","mint"), (4,"later","以后再说",3,"clock","slate")])
        self.assertEqual([i["id"] for i in after["items"]], [1,2,3])
        self.assertEqual(after["items"][2]["due_date"], date.today().isoformat())
        cold = Database(self.folder/"fresh"/"memo_flow.db")
        self.assertTrue(seed_starters(cold, is_new_db=True))
        def cards(rows):
            return [{k:v for k,v in row.items() if k not in ("created_at","updated_at")} for row in rows]
        self.assertEqual(cards(after["items"]), cards(snapshot(cold)["items"]))
        for p, data in prefs.items():
            self.assertEqual(p.read_bytes(), data)
        unchanged = self.path.read_bytes()
        for method, token in [(self.api.undo,undo), (self.api.confirm_import,imported),
                              (self.api.confirm_reset,plan["token"])]:
            with self.assertRaises(ValueError):
                method(token)
        self.assertEqual(self.path.read_bytes(), unchanged)

    def test_reset_token_cancel_invalid_and_superseded(self):
        self.api.add_item(1,"原备忘")
        before = self.path.read_bytes()
        old = self.api.prepare_reset()["token"]
        key = self.api.prepare_reset()["token"]
        for bad in (old, None, "", False, "not-a-token"):
            with self.assertRaisesRegex(ValueError,"初始化确认已失效"):
                self.api.confirm_reset(bad)
        self.api.cancel_reset(key)
        with self.assertRaises(ValueError):
            self.api.confirm_reset(key)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(list(self.folder.glob("*before-reset*")))

    def test_reset_rejects_failed_or_corrupt_backups(self):
        token = self.api.act(self.api.add_item(1, "可撤回"), "complete")
        before = self.path.read_bytes()
        bad = self.folder/"bad.db"
        for payload in (None, b"", b"corrupt database"):
            if payload is not None:
                bad.write_bytes(payload)
            key = self.api.prepare_reset()["token"]
            with patch.object(Database,"_backup",return_value=bad), self.assertRaisesRegex(ValueError,"备份"):
                self.api.confirm_reset(key)
            self.assertEqual(before, self.path.read_bytes())
        key = self.api.prepare_reset()["token"]
        with patch.object(Database,"_backup",side_effect=OSError), self.assertRaisesRegex(ValueError,"备份"):
            self.api.confirm_reset(key)
        with self.assertRaises(ValueError):
            self.api.confirm_reset(key)
        self.assertEqual(before, self.path.read_bytes())
        self.api.undo(token)

    def test_reset_write_failure_rolls_back(self):
        token = self.api.act(self.api.add_item(1, "保留"), "delete")
        before = self.path.read_bytes()
        key = self.api.prepare_reset()["token"]
        with patch("backend.restore.insert_starters",side_effect=sqlite3.IntegrityError), self.assertRaises(ValueError):
            self.api.confirm_reset(key)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(list(self.folder.glob("*before-reset*"))),1)
        self.assertFalse(read_onboarding(self.folder)["starter_seeded"])
        self.api.undo(token)
        self.assertEqual(self.api.get_view()["items"][0]["content"], "保留")

    def test_reset_marks_unseeded_upgrade(self):
        mark(self.folder, "tray_hint_shown")
        self.api.confirm_reset(self.api.prepare_reset()["token"])
        self.assertEqual(read_onboarding(self.folder), dict(starter_seeded=True, tray_hint_shown=True))
        self.assertFalse(seed_starters(self.db, is_new_db=True))
        self.assertEqual(len(self.api.get_view()["items"]), 3)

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

    def test_repeat_until_align_and_clear(self):
        uid = self.api.add_item(1,"计划")
        for rule, start, end in [
            (dict(kind="daily"),"2027-01-01","2027-01-01"),
            (dict(kind="weekly",target=3),"2027-01-02","2027-01-03"),
            (dict(kind="monthly",target=2),"2028-02-01","2028-02-29")]:
            before = snapshot(self.db)["items"]
            with self.assertRaisesRegex(ValueError,"结束日期不能早于"):
                self.api.set_schedule(uid,start,dict(rule,until=(date.fromisoformat(start)-timedelta(days=1)).isoformat()))
            self.assertEqual(snapshot(self.db)["items"],before)
            for cleared in (rule,dict(rule,until=None),dict(rule,until="")):
                self.api.set_schedule(uid,start,dict(rule,until=end))
                row, = self.api.get_view()["items"]
                self.assertEqual(json.loads(snapshot(self.db)["items"][0]["extra_meta"])["repeat"]["until"],end)
                self.assertEqual(snapshot(self.db)["items"][0]["due_date"],end)
                self.api.set_schedule(uid,start,cleared)
                self.assertNotIn("until",json.loads(snapshot(self.db)["items"][0]["extra_meta"])["repeat"])

    def test_repeat_until_invalid_metadata(self):
        from backend.repeat import normalize, read
        for bad in (0,False,[],{}," ","2027-02-29","2027-1-1","0000-01-01"):
            rule = dict(kind="daily",until=bad)
            with self.assertRaisesRegex(ValueError,"结束日期"):
                normalize(rule)
            self.assertIsNone(read({"repeat":rule}))

    def test_repeat_until_archive_stats_and_undo(self):
        today = date.today()
        end = (today+timedelta(days=1)).isoformat()
        uid = self.api.add_item(1,"晨读",due_date=today.isoformat(),repeat=dict(kind="daily",until=end))
        result = self.api.act(uid,"complete",True)
        self.assertFalse(result["archived"])
        step = self.api.add_step(uid,"摘录")["steps"][0]
        self.api.toggle_step(uid,step["id"])
        before, = snapshot(self.db)["items"]
        self.assertEqual((before["status"],before["due_date"],before["completed_at"]),("active",end,None))
        token = self.api.act(uid,"complete")
        self.assertIsInstance(token,str)
        row, = self.api.get_view(done=True)["items"]
        self.assertEqual((row["status"],row["due_date"],row["extra_meta"]),("done",end,before["extra_meta"]))
        self.assertTrue(row["completed_at"])
        self.assertEqual(len(row["repeat"]["done_log"]),1)
        self.assertEqual(self.api.completion_stats(),dict(today=2,week=2))
        self.api.undo(token)
        self.assertEqual(snapshot(self.db)["items"],[before])
        self.assertEqual(self.api.completion_stats(),dict(today=1,week=1))

    def test_repeat_until_overdue_and_calendar_limit(self):
        for start,end in [("2001-01-01","2001-01-31"),("9999-12-31","9999-12-31")]:
            uid = self.api.add_item(1,"计划",due_date=start,repeat=dict(kind="daily",until=end))
            self.assertTrue(self.api.act(uid,"complete",True)["archived"])
            self.assertFalse(self.api.get_view()["items"])

    def test_repeat_until_exports(self):
        from backend.exports import markdown
        uid = self.api.add_item(1,"阅读",due_date="2027-01-02",repeat=dict(kind="daily",until="2027-01-31"))
        data = snapshot(self.db)
        self.assertIn("（每天 · 至 2027-01-31 · 截止 2027-01-02）",markdown(data))
        self.api.set_due_date(uid,None)
        self.api.confirm_import(self.select_json(data)["token"],False)
        self.assertEqual(snapshot(self.db)["items"],data["items"])
        self.assertEqual(data["schema_version"],3)

    def test_repeat_validation_and_corrupt_metadata(self):
        uid = self.api.add_item(1,"晨读")
        for bad in ([], False, {}, {"kind":"yearly"}, {"kind":"daily","auto_focus":1},
                    {"kind":"weekly","days":[]}, {"kind":"weekly","days":[0,8]},
                    {"kind":"weekly","days":[True]}, {"kind":"monthly","day":32},
                    {"kind":"monthly","day":False}, {"kind":"monthly","day":0}):
            with self.assertRaises(ValueError):
                self.api.set_schedule(uid,"2027-01-01",bad)
            with self.assertRaises(ValueError):
                self.api.add_item(1,"无效",due_date="2027-01-01",repeat=bad)
        self.assertEqual(len(snapshot(self.db)["items"]),1)
        for raw in ("[]","null","{", '{"repeat":{"kind":"weekly","days":[]}}'):
            with self.db.connect(write=True) as db:
                db.execute("UPDATE items SET extra_meta=?", (raw,))
            self.assertIsNone(self.api.get_view()["items"][0]["repeat"])
            with self.assertRaises(ValueError):
                self.api.set_schedule(uid,"2027-01-02",{"kind":"daily"})
            self.assertEqual(snapshot(self.db)["items"][0]["extra_meta"],raw)

    def test_repeat_calendar(self):
        from backend.repeat import align
        for rule, start, expected in [
            (dict(kind="daily"),"2027-12-31","2028-01-01"),
            (dict(kind="weekdays"),"2027-01-01","2027-01-04")]:
            self.assertEqual(align(date.fromisoformat(start),rule,strictly_after=True).isoformat(),expected)
        uid = self.api.add_item(1,"计划")
        self.api.set_schedule(uid,"2027-01-02",dict(kind="weekly",target=3))
        self.api.set_due_date(uid,"2027-01-04")
        self.assertIsNone(self.api.get_view()["items"][0]["repeat"])

    def test_repeat_overdue_early_and_log_limit(self):
        with patch("backend.focus.local_day",return_value=date(2027,1,5)):
            uid = self.api.add_item(1,"复盘",due_date="2026-12-01",repeat={"kind":"daily"})
            self.api.act(uid,"complete")
            self.assertEqual(self.api.get_view()["items"][0]["due_date"],"2027-01-06")
            self.api.act(uid,"complete")
            self.assertEqual(self.api.get_view()["items"][0]["due_date"],"2027-01-07")
            for _ in range(63):
                self.api.act(uid,"complete")
            self.assertEqual(len(self.api.get_view()["items"][0]["repeat"]["done_log"]),64)

    def test_repeat_checkin_and_full_undo(self):
        today = date.today()
        uid = self.api.add_item(1,"读书")
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET extra_meta=?", ('{"custom":{"x":1}}',))
        self.api.set_focus(uid,True)
        self.api.set_schedule(uid,today.isoformat(),dict(kind="daily"))
        step = self.api.add_step(uid,"摘录")["steps"][0]
        self.api.toggle_step(uid,step["id"])
        before = snapshot(self.db)["items"]
        token = self.api.act(uid,"complete")
        self.assertIsInstance(token,str)
        row, = self.api.get_view()["items"]
        self.assertEqual((row["id"],row["status"],row["due_date"]),(uid,"active",(today+timedelta(days=1)).isoformat()))
        self.assertEqual(row["steps"],[step])
        self.assertEqual(json.loads(row["extra_meta"])["custom"],{"x":1})
        self.assertEqual(row["repeat"]["last_done"],today.isoformat())
        self.assertEqual(self.api.completion_stats(),dict(today=1,week=1))
        self.assertEqual(self.api.get_view(done=True)["stats"],dict(today=1,week=1))
        self.assertFalse(self.api.get_view(done=True)["items"])
        self.api.undo(token)
        self.assertEqual(snapshot(self.db)["items"],before)
        self.assertEqual(self.api.completion_stats(),dict(today=0,week=0))

    def test_repeat_focus_read_only_dismiss_and_rollover(self):
        with patch("backend.focus.local_day",return_value=date(2027,1,4)) as clock:
            manual = self.api.add_item(1,"手动")
            self.api.set_focus(manual,True)
            ids = [self.api.add_item(2,k,due_date="2027-01-04",repeat=dict(kind=k))
                   for k in ("daily","weekdays","daily")]
            self.api.act(ids[0],"pin")
            before = self.path.read_bytes()
            self.assertEqual([i["id"] for i in self.api.mini_view()["items"]],[manual,ids[0],ids[2]])
            view = self.api.get_view(today=True)
            self.assertFalse(view["recommendations"])
            self.assertEqual([r["id"] for r in self.api.focus_candidates() if r["recommended"]],[ids[1]])
            self.assertEqual(self.path.read_bytes(),before)
            self.api.set_focus(ids[0],False)
            self.assertNotIn(ids[0],self.api.get_view()["focus_ids"])
            self.assertEqual(json.loads(self.api.get_view(2)["items"][0]["extra_meta"])["focus_dismissed_date"],"2027-01-04")
            clock.return_value=date(2027,1,5)
            self.assertIn(ids[0],self.api.get_view()["focus_ids"])
            self.api.set_focus(ids[0],True)
            self.assertNotIn("focus_dismissed_date",json.loads(self.api.get_view(2)["items"][0]["extra_meta"]))

    def test_repeat_default_start_and_opt_out(self):
        with patch("backend.focus.local_day",return_value=date(2027,1,2)):
            self.api.add_item(1,"通勤",repeat={"kind":"weekdays"})
            self.assertEqual(self.api.get_view()["items"][0]["due_date"],"2027-01-04")
            uid = self.api.add_item(1,"走路",repeat={"kind":"daily","auto_focus":False})
            self.assertFalse(self.api.get_view()["focus_ids"])
            self.assertEqual([r["id"] for r in self.api.get_view(today=True)["recommendations"]],[uid])

    def test_repeat_manual_priority_over_full_automatic_slots(self):
        day = date.today().isoformat()
        for text in ("甲","乙","丙"):
            self.api.add_item(1,text,due_date=day,repeat={"kind":"daily"})
        manual = self.api.add_item(1,"手动优先")
        self.api.set_focus(manual,True)
        self.assertEqual([r["id"] for r in self.api.mini_view()["items"]],[manual,3,2])
        self.api.set_focus(manual,False)
        self.assertEqual(self.api.get_view()["focus_ids"],[3,2,1])

    def test_repeat_auto_done_views(self):
        with patch("backend.focus.local_day",return_value=date(2027,1,4)) as clock:
            uid = self.api.add_item(1,"晨读",due_date="2027-01-04",repeat=dict(kind="daily"))
            self.api.set_focus(uid,False)
            self.assertFalse(self.api.mini_view()["focused"])
            self.api.set_focus(uid,True)
            self.assertNotIn("focus_dismissed_date",json.loads(snapshot(self.db)["items"][0]["extra_meta"]))
            clock.return_value=date(2027,1,5)
            self.api.act(uid,"complete")
            view=self.api.get_view(today=True)
            self.assertEqual((view["completed"],view["count"]),(1,0))
            self.assertTrue(view["groups"]["focus"][0]["focus_done"])
            self.assertTrue(self.api.mini_view()["items"][0]["focus_done"])
            clock.return_value=date(2027,1,6)
            self.assertFalse(self.api.mini_view()["items"][0]["focus_done"])

    def test_goal_bounds_and_invalid_progress(self):
        from backend.repeat import normalize, read
        for kind,limit,key in [("weekly",7,"2026-12-28"),("monthly",31,"2027-01")]:
            for n in range(1,limit+1):
                self.assertEqual(normalize(dict(kind=kind,target=n)),dict(kind=kind,target=n,auto_focus=False))
            for n in (0,-1,True,None,"2",1.5,limit+1):
                with self.assertRaises(ValueError):
                    self.api.add_item(1,"错误",repeat=dict(kind=kind,target=n))
            for n in (-1,False,2,1.0):
                self.assertIsNone(read(dict(repeat=dict(kind=kind,target=2,period=key,done=n))))
            self.assertIsNone(read(dict(repeat=dict(kind=kind,target=2,period="2027-01-01",done=0))))

    @patch("backend.focus.local_day", return_value=date(2027,1,1))
    def test_goal_each_checkin_and_undo(self,_):
        uid = self.api.add_item(1,"健身",repeat=dict(kind="weekly",target=3))
        step = self.api.add_step(uid,"拉伸")["steps"][0]
        for n in (1,2,3):
            self.api.toggle_step(uid,step["id"])
            before = snapshot(self.db)["items"]
            result = self.api.act(uid,"complete",True)
            self.assertEqual(result["progress"],(n,3))
            self.assertEqual(result["period_done"],n==3)
            self.assertFalse(result["archived"])
            row, = self.api.get_view()["items"]
            self.assertFalse(row["steps"][0]["done"])
            self.assertEqual(row["repeat_label"],f"每周 {n%3}/3")
            self.assertEqual(row["repeat"]["period"],"2027-01-04" if n==3 else "2026-12-28")
            self.assertEqual(row["due_date"],"2027-01-10" if n==3 else "2027-01-03")
            self.assertEqual(self.api.completion_stats()["today"],n)
            self.assertEqual(bool(self.api.get_view(today=True)["recommendations"]),n<3)
            self.api.undo(result["token"])
            self.assertEqual(snapshot(self.db)["items"],before)
            self.assertEqual(self.api.completion_stats()["today"],n-1)
            self.api.act(uid,"complete")

    @patch("backend.focus.local_day", return_value=date(2028,2,1))
    def test_goal_month_until_archive_and_undo(self,_):
        uid = self.api.add_item(1,"整理",repeat=dict(kind="monthly",target=2,until="2028-03-05"))
        for _ in range(3):
            self.api.act(uid,"complete")
        step = self.api.add_step(uid,"整理")["steps"][0]
        self.api.toggle_step(uid,step["id"])
        before = snapshot(self.db)["items"]
        self.assertEqual(before[0]["due_date"],"2028-03-05")
        result = self.api.act(uid,"complete",True)
        self.assertTrue(result["archived"])
        row, = self.api.get_view(done=True)["items"]
        self.assertEqual(row["repeat_label"],"每月 2/2")
        self.assertFalse(row["steps"][0]["done"])
        self.assertEqual(len(row["repeat"]["done_log"]),3)
        self.assertEqual(self.api.completion_stats()["today"],4)
        self.api.undo(result["token"])
        self.assertEqual(snapshot(self.db)["items"],before)
        self.assertEqual(self.api.completion_stats()["today"],3)

    def test_goal_read_rollover_no_writes(self):
        with patch("backend.focus.local_day",return_value=date(2026,12,2)):
            for kind in ("weekly","monthly"):
                uid = self.api.add_item(1,kind,repeat=dict(kind=kind,target=2))
                self.api.act(uid,"complete")
            late = self.api.add_item(1,"过期",repeat=dict(kind="weekly",target=2,until="2026-12-04"))
            self.api.act(late,"complete")
        before = self.db.path.read_bytes()
        with patch("backend.focus.local_day",return_value=date(2027,1,4)):
            rows = self.api.get_view()["items"]
            self.assertEqual([r["due_date"] for r in rows],["2026-12-04","2027-01-31","2027-01-10"])
            self.assertEqual([r["repeat"]["done"] for r in rows],[1,0,0])
            self.assertEqual([r["id"] for r in self.api.mini_view()["items"]],[late])
            self.assertEqual([r["id"] for r in self.api.get_view(today=True)["groups"]["overdue"]],[late])
            self.assertEqual(self.db.path.read_bytes(),before)
            self.api.act(uid,"complete")
            self.assertEqual(json.loads(snapshot(self.db)["items"][1]["extra_meta"])["repeat"]["period"],"2027-01")

    def test_goal_auto_focus_and_dismiss(self):
        with patch("backend.focus.local_day",return_value=date(2027,1,4)):
            uid = self.api.add_item(1,"健身",repeat=dict(kind="weekly",target=2,auto_focus=True))
            self.assertEqual(self.api.get_view()["focus_ids"],[uid])
            self.api.act(uid,"complete")
            row, = self.api.mini_view()["items"]
            self.assertTrue(row["focus_done"])
            self.assertEqual(row["repeat_progress"],dict(done=1,target=2))
            self.api.set_focus(uid,False)
            self.assertFalse(self.api.get_view()["focus_ids"])
        with patch("backend.focus.local_day",return_value=date(2027,1,5)):
            self.assertFalse(self.api.mini_view()["items"][0]["focus_done"])
            self.api.act(uid,"complete")
            self.assertTrue(self.api.mini_view()["items"][0]["focus_done"])
        with patch("backend.focus.local_day",return_value=date(2027,1,6)):
            self.assertFalse(self.api.get_view()["focus_ids"])

    @patch("backend.focus.local_day", return_value=date(2027,1,1))
    def test_goal_edit_progress_and_export(self,_):
        from backend.exports import markdown
        uid = self.api.add_item(1,"健身",repeat=dict(kind="weekly",target=3,until="2027-01-31"))
        self.api.act(uid,"complete")
        data = snapshot(self.db)
        self.assertIn("（每周 1/3 · 至 2027-01-31 · 截止 2027-01-03）",markdown(data))
        self.api.act(uid,"complete")
        for kind,start,target,n in [("weekly","2027-01-02",4,2),("weekly","2027-01-01",2,1),
                                    ("weekly","2027-01-04",2,0),("monthly","2027-01-04",3,0)]:
            self.api.set_schedule(uid,start,dict(kind=kind,target=target))
            self.assertEqual(self.api.get_view()["items"][0]["repeat"]["done"],n)
        self.api.confirm_import(self.select_json(data)["token"],False)
        self.assertEqual(data["schema_version"],3)
        self.assertEqual(snapshot(self.db)["items"],data["items"])

    def test_goal_legacy_snapshot(self):
        from backend.repeat import resolve
        for old,n,end in [(dict(kind="weekly",days=[1,3,5]),3,"2027-01-03"),
                          (dict(kind="monthly",day=1),1,"2027-01-31")]:
            rule,due = resolve(dict(repeat=old),"2027-01-01",date(2027,1,1))
            self.assertEqual((rule["target"],due),(n,end))
            self.assertNotIn("target",old)

    def test_repeat_week_month_recommendations(self):
        with patch("backend.focus.local_day",return_value=date(2027,1,4)):
            week=self.api.add_item(1,"周报",due_date="2027-01-04",repeat=dict(kind="weekly",target=1))
            month=self.api.add_item(1,"房租",due_date="2027-01-04",repeat=dict(kind="monthly",target=1))
            self.api.add_item(1,"下月",due_date="2027-02-01",repeat=dict(kind="monthly",target=1))
            def suggestions():
                return [r["id"] for r in self.api.focus_candidates() if r["recommended"]]
            self.assertEqual(suggestions(),[week,month])
            self.api.act(week,"complete")
            self.api.act(month,"complete")
            self.assertEqual(suggestions(),[])
            self.assertFalse(self.api.get_view(today=True)["recommendations"])
            row=next(r for r in self.api.get_view()["items"] if r["id"]==month)
            self.assertEqual((row["due_date"],row["repeat"]["period"]),("2027-02-28","2027-02"))

    def test_repeat_markdown_and_json(self):
        from backend.exports import markdown
        uid = self.api.add_item(1,"跑步",due_date="2027-01-01",repeat=dict(kind="daily"))
        self.api.act(uid,"complete")
        data = snapshot(self.db)
        self.assertIn("（每天 · 截止 ",markdown(data))
        self.api.set_due_date(uid,None)
        self.api.confirm_import(self.select_json(data)["token"],False)
        self.assertEqual(snapshot(self.db)["items"],data["items"])
        self.assertEqual(data["schema_version"],3)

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


    def test_focus_meta_merge_remove(self):
        i = self.api.add_item(1, "计划采购")
        original = {"budget": 42, "prefs": {"note": "继续保留", "flags": [True, None]}}
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET extra_meta=? WHERE id=?", (json.dumps(original), i))
        before = snapshot(self.db)["items"][0]
        self.api.set_focus(i, True)
        self.api.set_focus(i, True)
        item = snapshot(self.db)["items"][0]
        meta = json.loads(item["extra_meta"])
        self.assertEqual(meta, dict(original, focus_date=date.today().isoformat(), focus_order=1))
        self.assertEqual(item["updated_at"], before["updated_at"])
        self.api.set_focus(i, False)
        self.assertEqual(json.loads(snapshot(self.db)["items"][0]["extra_meta"]),original)

    def test_focus_limit_completion_and_release(self):
        a,b,c,d = [self.api.add_item(n,"备忘"+str(n)) for n in range(1,5)]
        for i in (c,a,b):
            self.api.set_focus(i, True)
        with self.assertRaisesRegex(ValueError,"选满"):
            self.api.set_focus(d, True)
        token = self.api.act(c,"complete")
        with self.assertRaisesRegex(ValueError,"选满"):
            self.api.set_focus(d, True)
        view = self.api.get_view(today=True)
        self.assertEqual((view["completed"],view["count"]), (1,2))
        self.assertEqual([r["id"] for r in view["groups"]["focus"]],[c,a,b])
        self.api.undo(token)
        self.assertEqual(self.api.get_view(today=True)["completed"],0)
        self.api.act(c,"complete")
        self.api.act(c,"restore")
        self.assertEqual(self.api.get_view(today=True)["count"],3)
        for i in (a,b,c):
            self.api.act(i,"complete")
        self.assertEqual(self.api.get_view(today=True)["completed"],3)
        self.api.set_focus(c,False)
        with self.assertRaisesRegex(ValueError,"未完成"):
            self.api.set_focus(c,True)
        self.api.set_focus(d,True)
        self.assertEqual(set(self.api.get_view()["focus_ids"]),{a,b,d})
        self.assertEqual(self.api.focus_candidates(),[])

    def test_focus_deleted_restore_conflicts(self):
        a,b,c,d = [self.api.add_item(n,"事项") for n in range(1,5)]
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET extra_meta=? WHERE id=?", ('{"budget":42}',a))
        for i in (a,b,c):
            self.api.set_focus(i,True)
        for restore in (self.api.undo,self.api.restore_trash):
            token = self.api.act(a,"delete")
            self.assertEqual(self.api.get_view(today=True)["count"],2)
            self.assertEqual([r["id"] for r in self.api.focus_candidates()],[d])
            self.api.set_focus(d,True)
            restore(token if restore == self.api.undo else a)
            self.assertEqual(set(self.api.get_view()["focus_ids"]),{b,c,d})
            self.assertEqual(json.loads(self.api.get_view(1)["items"][0]["extra_meta"]),{"budget":42})
            self.api.set_focus(d,False)
            self.api.set_focus(a,True)
        self.api.act(a,"delete")
        self.api.restore_trash(a)
        self.assertIn(a,self.api.get_view()["focus_ids"])

    def test_today_groups_rollover_and_persistence(self):
        start = date(2026,12,31)
        with patch("backend.focus.local_day",return_value=start) as clock:
            for i,offset in enumerate([0,-3,1,0,-2,1,None,0,0,3],1):
                uid = self.api.add_item((i-1)%4+1, "任务"+str(i))
                if offset is not None:
                    self.api.set_due_date(uid,(start+timedelta(days=offset)).isoformat())
                if i <= 3:
                    self.api.set_focus(uid,True)
            self.api.act(8,"complete")
            self.api.act(9,"delete")
            saved = snapshot(self.db)["items"]
            def groups():
                view = self.api.get_view(today=True)
                return view["count"], {k:[r["id"] for r in v] for k,v in view["groups"].items()}
            self.assertEqual(groups(), (5,dict(focus=[1,2,3],due=[4],overdue=[5],tomorrow=[6])))
            clock.return_value = date(2027,1,1)
            total, sections = groups()
            self.assertEqual(total,6)
            self.assertEqual(sections["focus"],[])
            self.assertEqual(set(sections["due"]),{3,6})
            self.assertEqual(set(sections["overdue"]),{1,2,4,5})
            self.assertEqual(snapshot(self.db)["items"],saved)
            self.api.set_focus(7,True)
            self.assertEqual(self.api.get_view()["focus_ids"],[7])

    def test_focus_restore_json_v3(self):
        from backend.restore import validate, replace_snapshot
        i = self.api.add_item(2,"准备演示")
        self.api.set_focus(i,True)
        self.api.act(i,"complete")
        data = json.loads(json.dumps(snapshot(self.db)))
        self.assertEqual(data["schema_version"],3)
        self.api.set_focus(i,False)
        replace_snapshot(self.db,validate(data))
        self.assertEqual(snapshot(self.db)["items"],data["items"])
        self.assertEqual(self.api.get_view(today=True)["completed"],1)

    def test_focus_unexpected_metadata(self):
        i = self.api.add_item(1, "旧数据")
        with self.db.connect(write=True) as db:
            db.execute("UPDATE items SET extra_meta='[1,2,3]' WHERE id=?", (i,))
        with self.assertRaisesRegex(ValueError, "保留原数据"):
            self.api.set_focus(i, True)
        self.assertEqual(snapshot(self.db)["items"][0]["extra_meta"], "[1,2,3]")
        for n in range(4):
            item_id = self.api.add_item(1, "外部快照")
            data = {"focus_date": date.today().isoformat(), "focus_order": n+1}
            with self.db.connect(write=True) as db:
                db.execute("UPDATE items SET extra_meta=? WHERE id=?", (json.dumps(data),item_id))
        self.assertEqual(len(self.api.get_view(today=True)["groups"]["focus"]), 3)
        self.assertEqual(len(snapshot(self.db)["items"]), 5)

    def test_focus_limit_concurrent(self):
        from concurrent.futures import ThreadPoolExecutor
        ids = [self.api.add_item(1,"任务") for _ in range(6)]
        def pick(i):
            try:
                self.api.set_focus(i,True)
                return True
            except ValueError as exc:
                self.assertIn("选满",str(exc))
                return False
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(pick,ids)),3)
        self.assertEqual(self.api.get_view(today=True)["count"],3)


if __name__ == "__main__":
    unittest.main()
