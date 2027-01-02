import os
import sqlite3
from collections import OrderedDict
from datetime import date
from secrets import token_hex
from threading import Event, Lock

from . import focus, steps, repeat as recurrence
from .db import utc_now
from .rhythm import valid_due, completion_stats
from .exports import export_data
from .preferences import read_appearance, write_appearance, write_theme

from .restore import ICONS, THEMES, choose_snapshot, replace_snapshot, reset_database, validate_backup


def _icon(value):
    if value and value not in ICONS:
        raise ValueError("不支持的图标")
    return value or ""


def _required(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("内容不能为空")
    return value.strip()


def _check_change(cursor):
    if cursor.rowcount != 1:
        raise ValueError("卡片不存在或状态已改变，请刷新列表")


class MemoAPI:
    def __init__(self, database):
        self._db = database
        self._window = None
        self._desktop = None
        self._connected = Event()
        self._window_lock = Lock()
        self._history_lock = Lock()
        self._undo = OrderedDict()
        self._prepared = None
        self._reset_token = None

    def _bind_window(self, window):
        self._window = window

    def desktop_state(self):
        d = self._desktop
        return d.ui(d.state) if d else None

    def desktop_option(self, name, value):
        d = self._desktop
        if d is None:
            raise ValueError("此选项仅适用于 Windows 桌面版")
        try:
            return d.ui(lambda: d.option(name, value))
        except (ValueError, OSError) as exc:
            error = str(exc) if isinstance(exc, ValueError) else "无法保存桌面设置，请检查写入权限"
            return {**d.ui(d.state), "error": error}

    def desktop_guard(self, serial, protected, reduced):
        d = self._desktop
        if d:
            def apply():
                if serial > getattr(d, "_guard_id", -1):
                    d._guard_id = serial
                    d.guard, d.reduced = bool(protected), bool(reduced)
                    if protected and d.offset:
                        d.expand()
            d.ui(apply)

    def mini_height(self, height, scale):
        d = self._desktop
        if d and type(height) is int and type(scale) in (float, int) and 0.5 <= scale <= 8:
            d.ui(lambda: d.fit_mini(height, scale))

    def preview_mini(self, percent):
        d = self._desktop
        if d and (percent is None or type(percent) is int and 65 <= percent <= 100):
            d.ui(lambda: d.preview_mini(percent))

    def desktop_resize(self, width, height):
        d = self._desktop
        if d and all(type(n) is int and 0 < n < 100000 for n in (width, height)):
            d.ui(lambda: d.resize(width, height))

    def desktop_finish(self, command):
        d = self._desktop
        if d:
            d.ui(lambda: d.finish(command))
        elif command == "minimize":
            self.minimize_window()
        else:
            self.close_window()

    def toggle_on_top(self):
        if self._desktop:
            d = self._desktop
            return d.ui(lambda: d.option("on_top", not d.cfg["on_top"])["on_top"])
        with self._window_lock:
            def toggle():
                self._window.on_top = not self._window.on_top

            # pywebview 的 JS 回调在工作线程，WinForms 的 TopMost 要在 UI 线程设置。
            form = getattr(self._window, "native", None)
            if form is not None and getattr(form, "InvokeRequired", False):
                from System import Action  # pywebview 的 Windows 运行时已加载 .NET
                form.Invoke(Action(toggle))
            else:
                toggle()
            return self._window.on_top

    def minimize_window(self):
        self._window.minimize()

    def close_window(self):
        self._window.destroy()

    def add_step(self, item_id, text):
        return steps.change(self._db, item_id, "add", value=text)

    def toggle_step(self, item_id, step_id):
        return steps.change(self._db, item_id, "toggle", step_id)

    def edit_step(self, item_id, step_id, text):
        return steps.change(self._db, item_id, "edit", step_id, text)

    def delete_step(self, item_id, step_id):
        return steps.change(self._db, item_id, "delete", step_id)

    def reorder_steps(self, item_id, ordered_ids):
        return steps.change(self._db, item_id, "reorder", value=ordered_ids)

    def set_focus(self, item_id, enabled):
        with self._db.connect(write=True) as db:
            focus.change(db, item_id, enabled)

    def focus_candidates(self):
        with self._db.connect() as db:
            db.execute("BEGIN")
            return focus.candidates(db)

    def get_view(self, category_id=None, done=False, today=False):
        self._connected.set()
        # 计数与列表共用一个读事务，避免界面读到两次提交的混合状态。
        with self._db.connect() as db:
            db.execute("BEGIN")
            categories = [dict(r) for r in db.execute("""
                SELECT c.*, (SELECT count(*) FROM items i WHERE i.category_id=c.id
                   AND i.status='active' AND i.deleted_at IS NULL) AS count
                FROM categories c ORDER BY c.sort_order ASC,c.id ASC""")]
            if category_id not in {c["id"] for c in categories}:
                category_id = categories[0]["id"]
            day = focus.local_day()
            slots = focus.selected(db, day.isoformat())
            view = {"categories": categories, "category": category_id,
                    "day": day.isoformat(), "focus_ids": list(slots)}
            if today and not done:
                view.update(focus.aggregate(db, day, slots))
                for group in view["groups"].values():
                    for item in group:
                        item["steps"] = steps.read(item["extra_meta"])
                return view
            sql = "SELECT * FROM items WHERE deleted_at IS NULL AND "
            if done:
                rows = db.execute(sql + "status='done' ORDER BY completed_at DESC,id DESC")
            else:
                rows = db.execute(sql + """status='active' AND category_id=?
                    ORDER BY is_pinned DESC,sort_order,id DESC""", (category_id,))
            items = [recurrence.describe(steps.card(row), focus.metadata(row["extra_meta"]), view["day"])
                     for row in rows]
            if done:
                view["stats"] = self._stats(db)
        view["items"] = items
        return view

    def mini_view(self):
        with self._db.connect() as db:
            db.execute("BEGIN")
            day = focus.local_day().isoformat()
            slots = focus.selected(db, day)
            if slots:
                ids = ",".join("?" for _ in slots)
                rows = db.execute(f"SELECT * FROM items WHERE id IN ({ids})", tuple(slots))
                items = sorted(map(steps.card, rows), key=lambda r: (slots[r["id"]], r["id"]))
            else:
                rows = db.execute("""SELECT * FROM items WHERE status='active' AND deleted_at IS NULL
                    AND (is_pinned=1 OR due_date<=?)
                    ORDER BY CASE WHEN due_date<? THEN 0 WHEN due_date=? THEN 1 ELSE 2 END,
                             is_pinned DESC, due_date, sort_order, id DESC""", (day, day, day))
                items = list(map(steps.card, rows))
            for item in items:
                recurrence.describe(item, focus.metadata(item["extra_meta"]), day)
            if not slots:
                items = [i for i in items if i["is_pinned"] or (i["due_date"] and i["due_date"] <= day)]
                items.sort(key=lambda i: (0 if (i["due_date"] or "z") < day else 1 if i["due_date"] == day else 2,
                                          -i["is_pinned"], i["due_date"] or ""))
            return dict(day=day, focused=bool(slots), items=items)

    @staticmethod
    def _stats(db):
        def events():
            for row in db.execute("""SELECT completed_at,extra_meta FROM items
                    WHERE deleted_at IS NULL AND (status='done' OR extra_meta!='{}')"""):
                if row["completed_at"]:
                    yield row
                rule = recurrence.read(focus.metadata(row["extra_meta"]))
                if rule:
                    for stamp in rule["done_log"]:
                        yield {"completed_at": stamp}
        return completion_stats(events())

    def completion_stats(self):
        with self._db.connect() as db:
            return self._stats(db)

    def set_theme(self, theme):
        return write_theme(self._db.path.parent, theme)

    def get_appearance(self):
        return read_appearance(self._db.path.parent)

    def preview_opacity(self, percent):
        d = self._desktop
        return d.ui(lambda: d.set_opacity(percent)) if d else None

    def set_appearance(self, name, value):
        if not isinstance(name, str):
            raise ValueError("外观设置无效")
        state = write_appearance(self._db.path.parent, {name: value})
        if name == "opacity":
            self.preview_opacity(state["opacity"])
        return state

    def reorder_categories(self, category_ids):
        with self._db.connect(write=True) as db:
            current = {row[0] for row in db.execute("SELECT id FROM categories")}
            if (not isinstance(category_ids, list) or not category_ids
                    or not all(type(i) is int for i in category_ids)
                    or len(category_ids) != len(current) or set(category_ids) != current):
                raise ValueError("分类列表已变化或顺序无效，请刷新后重试")
            db.executemany("UPDATE categories SET sort_order=? WHERE id=?", enumerate(category_ids))

    @staticmethod
    def _unique_name(db, name, exclude=None):
        for row in db.execute("SELECT id,name FROM categories"):
            if row["id"] != exclude and row["name"].casefold() == name.casefold():
                raise ValueError("分类名称已存在")

    def edit_category(self, category_id, name, icon, theme):
        name = _required(name)
        if theme not in THEMES:
            raise ValueError("不支持的主题")
        with self._db.connect(write=True) as db:
            self._unique_name(db, name, category_id)
            result = db.execute("""UPDATE categories SET name=?,icon=?,theme=?
                WHERE id=? AND system_key IS NULL""",
                (name, _icon(icon) or "tag", theme, category_id))
            if result.rowcount != 1:
                raise ValueError("只能修改自定义分类")
        return category_id

    def add_category(self, name, icon="tag", theme="iris"):
        name = _required(name)
        if theme not in THEMES:
            raise ValueError("不支持的主题")
        with self._db.connect(write=True) as db:
            self._unique_name(db, name)
            try:
                return db.execute("""INSERT INTO categories(name,icon,theme,sort_order)
                    SELECT ?,?,?,COALESCE(MAX(sort_order),-1)+1 FROM categories""",
                    (name, _icon(icon) or "tag", theme)).lastrowid
            except sqlite3.IntegrityError as exc:
                raise ValueError("分类名称已存在") from exc

    def delete_category(self, category_id):
        with self._db.connect(write=True) as db:
            if not db.execute("SELECT 1 FROM categories WHERE id=? AND system_key IS NULL",
                              (category_id,)).fetchone():
                raise ValueError("不能删除此分类")
            db.execute("""UPDATE items SET category_id=
                (SELECT id FROM categories WHERE system_key='later') WHERE category_id=?""",
                (category_id,))
            db.execute("DELETE FROM categories WHERE id=?", (category_id,))

    def add_item(self, category_id, content, icon="", due_date=None, mini=False, repeat=None):
        now = utc_now()
        with self._db.connect(write=True) as db:
            if (type(category_id) is not int or not 0 < category_id <= 2**63-1
                    or not db.execute("SELECT 1 FROM categories WHERE id=?", (category_id,)).fetchone()):
                raise ValueError("分类不存在，请刷新重试")
            data = {}
            if repeat is not None and due_date is None:
                due_date = focus.local_day().isoformat()
            due_date = recurrence.schedule(data, due_date, repeat)
            # 手排后首位可能不为 0。与普通区最小值同序，新增 ID 最大，
            # ORDER BY sort_order, id DESC 保证新卡在普通区首位且不会整数下溢。
            item_id = db.execute("""INSERT INTO items(category_id,content,icon,due_date,created_at,updated_at,sort_order)
                SELECT ?,?,?,?,?,?,COALESCE(MIN(sort_order),0) FROM items
                WHERE category_id=? AND status='active' AND deleted_at IS NULL AND is_pinned=0""",
                (category_id, _required(content), _icon(icon), due_date, now, now, category_id)).lastrowid

            if data:
                focus.write(db, item_id, data)
            if mini is True:
                slots = focus.selected(db, focus.local_day().isoformat())
                if item_id in slots:
                    return dict(id=item_id, focused=True)
                join = len(slots) < focus.LIMIT
                if join:
                    focus.change(db, item_id, True)
                return dict(id=item_id, focused=join)
            return item_id

    def reorder_items(self, category_id, ordered_ids):
        """接收当前分类的完整可见顺序。禁止缺项、重复、跨分类或穿越置顶边界。"""
        if (type(category_id) is not int or not isinstance(ordered_ids, list) or not ordered_ids
                or any(type(i) is not int for i in ordered_ids)
                or len(ordered_ids) != len(set(ordered_ids))):
            raise ValueError("排序列表无效，请刷新重试")
        with self._db.connect(write=True) as db:
            rows = db.execute("""SELECT id,is_pinned FROM items
                WHERE category_id=? AND status='active' AND deleted_at IS NULL
                ORDER BY is_pinned DESC,sort_order,id DESC""", (category_id,)).fetchall()
            pins = {r["id"]: r["is_pinned"] for r in rows}
            if set(ordered_ids) != pins.keys():
                raise ValueError("卡片已变化，请刷新后重新排序")
            if [pins[i] for i in ordered_ids] != list(pins.values()):
                raise ValueError("只能在置顶区或普通区内部排序")
            # 只重编号发生变化的组，不刷新编辑时间或重置久置提醒。
            cut = sum(pins.values())
            original = list(pins)
            for group in (slice(0, cut), slice(cut, None)):
                if original[group] != ordered_ids[group]:
                    db.executemany("UPDATE items SET sort_order=? WHERE id=?",
                                   enumerate(ordered_ids[group]))

    def set_due_date(self, item_id, due_date):
        return self.set_schedule(item_id, due_date)

    def set_schedule(self, item_id, due_date, repeat=None):
        with self._db.connect(write=True) as db:
            row = db.execute("""SELECT due_date,extra_meta,updated_at FROM items
                WHERE id=? AND status='active' AND deleted_at IS NULL""", (item_id,)).fetchone()
            if not row:
                raise ValueError("只能修改未完成且未删除的备忘")
            data = focus.metadata(row["extra_meta"])
            due = recurrence.schedule(data, due_date, repeat)
            if due == row["due_date"] and data == focus.metadata(row["extra_meta"]):
                return row["updated_at"]
            stamp = utc_now()
            self._update(db, item_id, dict(due_date=due, extra_meta=recurrence.encode(data), updated_at=stamp))
            return stamp

    def _edit(self, item_id, field, value):
        with self._db.connect(write=True) as db:
            # field 只取下方方法指定的常量。
            _check_change(db.execute(f"""UPDATE items SET
                updated_at=CASE WHEN {field} IS NOT ? THEN ? ELSE updated_at END, {field}=?
                WHERE id=? AND status='active' AND deleted_at IS NULL""", (value, utc_now(), value, item_id)))
            return db.execute("SELECT updated_at FROM items WHERE id=?", (item_id,)).fetchone()[0]

    def save_title(self, item_id, title):
        return self._edit(item_id, "content", _required(title))

    def save_note(self, item_id, note):
        if not isinstance(note, str):
            raise ValueError("备注必须是文本")
        return self._edit(item_id, "note", note)

    def set_icon(self, item_id, icon):
        return self._edit(item_id, "icon", _icon(icon))

    def move_item(self, item_id, category_id):
        return self._act(item_id, "move", category_id)

    def act(self, item_id, action, with_result=False):
        return self._act(item_id, action, with_result=with_result)

    def _act(self, item_id, action, target=None, *, with_result=False):
        with self._history_lock:
            with self._db.connect(write=True) as db:
                row = db.execute("SELECT * FROM items WHERE id=? AND deleted_at IS NULL",
                                 (item_id,)).fetchone()
                if not row or (row["status"] == "done") != (action == "restore"):
                    raise ValueError("卡片已变化，请刷新")
                now = utc_now()
                if action == "pin":
                    db.execute("UPDATE items SET is_pinned=1-is_pinned,updated_at=? WHERE id=?",
                               (now, item_id))
                    return None
                if action == "complete":
                    data = focus.metadata(row["extra_meta"])
                    today = focus.local_day()
                    rule, due = recurrence.resolve(data, row["due_date"], today)
                    progress = None
                    changes = {"status": "done", "completed_at": now}
                    if rule:
                        if not due or not valid_due(due):
                            raise ValueError("重复备忘缺少有效的截止日")
                        next_due, progress = recurrence.advance(rule, due, today)
                        if next_due or progress:
                            if not steps.valid(data.get("steps", [])):
                                raise ValueError("步骤格式异常，已保留原数据")
                            for step in data.get("steps", []):
                                step["done"] = False
                            if next_due:
                                rule.update(last_done=today.isoformat(), done_log=(rule["done_log"] + [now])[-64:])
                                changes = dict(due_date=next_due)
                            else:
                                # 末次由 completed_at 计数，不写入 done_log。
                                changes["due_date"] = due
                            data["repeat"] = rule
                            changes["extra_meta"] = recurrence.encode(data)
                elif action == "restore":
                    changes = {"status": "active", "completed_at": None}
                elif action == "delete":
                    changes = {"deleted_at": now}
                elif action in ("later", "move"):
                    if action == "later":
                        target = db.execute("SELECT id FROM categories WHERE system_key='later'").fetchone()[0]
                    if type(target) is not int or not db.execute(
                            "SELECT 1 FROM categories WHERE id=?", (target,)).fetchone():
                        raise ValueError("目标分类不存在")
                    if row["category_id"] == target:
                        raise ValueError("已在该分类")
                    changes = {"category_id": target}
                else:
                    raise ValueError("不支持的操作")
                changes["updated_at"] = now
                self._update(db, item_id, changes)
            # 仅保留本次改动的字段，撤回移入暂存时不会覆盖之后写入的备注。
            token = token_hex(16)
            self._undo[token] = (item_id, {k: row[k] for k in changes}, changes, row["category_id"])
            if len(self._undo) > 64:
                self._undo.popitem(last=False)
            if with_result:
                result = {"token": token, "archived": changes.get("status") == "done"}
                if action == "complete" and progress:
                    result.update(progress=progress, period_done=progress[0] == progress[1])
                return result
            return token

    @staticmethod
    def _update(db, item_id, changes):
        fields = ", ".join(key + "=?" for key in changes)
        _check_change(db.execute(f"UPDATE items SET {fields} WHERE id=?",
                                 (*changes.values(), item_id)))

    def undo(self, token):
        with self._history_lock:
            if token not in self._undo:
                raise ValueError("已超过撤回范围")
            item_id, before, after, original = self._undo[token]
            with self._db.connect(write=True) as db:
                row = db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                if not row or any(row[k] != v for k, v in after.items() if k != "updated_at"):
                    raise ValueError("卡片状态已变化")
                if "deleted_at" in after:
                    focus.before_restore(db, item_id)
                delta = before.copy()
                if row["updated_at"] != after["updated_at"]:
                    delta.pop("updated_at")
                if not db.execute("SELECT 1 FROM categories WHERE id=?", (original,)).fetchone():
                    original = db.execute("SELECT id FROM categories WHERE system_key='later'").fetchone()[0]
                    delta["category_id"] = original
                self._update(db, item_id, delta)
            del self._undo[token]
            return {"id": item_id, "category": original}

    def search(self, query):
        if not isinstance(query, str) or not query.strip():
            return []
        query = query.strip()
        with self._db.connect() as db:
            # instr 按字面匹配，百分号和下划线不作为通配符。
            return [dict(row) for row in db.execute("""
                SELECT i.id,i.category_id,i.content,i.status,i.icon,c.name AS category,
                       c.theme,c.icon AS category_icon,
                       instr(lower(i.content),lower(:q)) AS title_hit,
                       instr(lower(i.note),lower(:q)) AS note_hit,
                       CASE WHEN instr(lower(i.note),lower(:q))>0 THEN i.note ELSE '' END AS note
                  FROM items i JOIN categories c ON c.id=i.category_id
                 WHERE i.deleted_at IS NULL AND (title_hit>0 OR note_hit>0)
                 ORDER BY (i.status='active') DESC,(title_hit>0) DESC,i.updated_at DESC,i.id DESC
                """, {"q": query})]

    def list_trash(self):
        with self._db.connect() as db:
            return [steps.card(row) for row in db.execute("""
                SELECT i.id,i.category_id,i.content,i.note,i.status,i.deleted_at,i.extra_meta,
                       COALESCE(c.name,'以后再说') AS category,c.theme,c.icon AS category_icon
                FROM items i LEFT JOIN categories c ON c.id=i.category_id
                WHERE i.deleted_at IS NOT NULL ORDER BY i.deleted_at DESC,i.id DESC""")]

    def _invalidate(self, ids):
        for token, entry in list(self._undo.items()):
            if entry[0] in ids:
                del self._undo[token]
        return sorted(ids)

    def restore_trash(self, item_id):
        with self._history_lock:
            with self._db.connect(write=True) as db:
                focus.before_restore(db, item_id)
                _check_change(db.execute("""UPDATE items SET deleted_at=NULL,
                    category_id=COALESCE((SELECT id FROM categories WHERE id=items.category_id),
                                         (SELECT id FROM categories WHERE system_key='later'))
                    WHERE id=? AND deleted_at IS NOT NULL""", (item_id,)))
            return self._invalidate({item_id})

    def purge_item(self, item_id):
        with self._history_lock:
            with self._db.connect(write=True) as db:
                _check_change(db.execute("DELETE FROM items WHERE id=? AND deleted_at IS NOT NULL",
                                         (item_id,)))
            return self._invalidate({item_id})

    def empty_trash(self):
        with self._history_lock:
            with self._db.connect(write=True) as db:
                ids = {r[0] for r in db.execute("SELECT id FROM items WHERE deleted_at IS NOT NULL")}
                db.execute("DELETE FROM items WHERE deleted_at IS NOT NULL")
            return self._invalidate(ids)

    def _file_dialog(self, operation):
        desktop = self._desktop
        if not desktop:
            return operation()
        desktop.ui(lambda: desktop.native_dialog(True))
        try:
            return operation()
        finally:
            desktop.ui(lambda: desktop.native_dialog(False))

    def prepare_import(self):
        # 前端只能发起选择和提交一次性确认码，不能提供文件路径或替换数据。
        with self._history_lock:
            self._prepared = None
            selected = self._file_dialog(lambda: choose_snapshot(self._window))
            if not selected:
                return None
            name, data = selected
            categories, items = data
            token = token_hex(24)
            self._prepared = (token, data)
            return {"token": token, "name": name, "categories": len(categories),
                    "items": len(items), "deleted": sum(i["deleted_at"] is not None for i in items)}

    def cancel_import(self, token):
        with self._history_lock:
            if self._prepared and token == self._prepared[0]:
                self._prepared = None

    def confirm_import(self, token, backup=True):
        validate_backup(backup)
        with self._history_lock:
            if not self._prepared or self._prepared[0] != token:
                raise ValueError("恢复确认已失效，请重新选择备份文件")
            _, data = self._prepared
            self._prepared = None
            name = replace_snapshot(self._db, data, backup=backup)
            self._reset_token = None
            self._undo.clear()
            return name

    def prepare_reset(self):
        with self._history_lock:
            with self._db.connect() as db:
                counts = db.execute("""SELECT (SELECT COUNT(*) FROM categories) AS categories,
                    COUNT(*) AS items, COUNT(deleted_at) AS deleted FROM items""").fetchone()
            self._reset_token = token_hex(24)
            return dict(counts, token=self._reset_token)

    def cancel_reset(self, token):
        with self._history_lock:
            if self._reset_token and token == self._reset_token:
                self._reset_token = None

    def confirm_reset(self, token, backup=True):
        validate_backup(backup)
        with self._history_lock:
            if not self._reset_token or token != self._reset_token:
                raise ValueError("初始化确认已失效，请重新打开初始化数据库")
            self._reset_token = None
            name = reset_database(self._db, backup=backup)
            self._undo.clear()
            self._prepared = None
            return name

    def export(self, kind):
        return self._file_dialog(lambda: export_data(self._db, self._window, kind))

    def open_folder(self):
        os.startfile(str(self._db.path.parent))
