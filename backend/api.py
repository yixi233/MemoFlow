import os
import sqlite3
from collections import OrderedDict
from secrets import token_hex
from threading import Event, Lock

from .db import utc_now
from .exports import export_data
from .preferences import write_theme

ICONS = set("bulb pen book photo star case code calendar alert receipt cart parcel home tools meal chat coffee gift game trip tag clock".split())
THEMES = {"iris", "blue", "mint", "slate", "rose", "amber"}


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
        self._connected = Event()
        self._window_lock = Lock()
        self._history_lock = Lock()
        self._undo = OrderedDict()

    def _bind_window(self, window):
        self._window = window

    def toggle_on_top(self):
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

    def get_view(self, category_id=None, done=False):
        self._connected.set()
        # 计数与列表共用一个读事务，避免界面读到两次提交的混合状态。
        with self._db.connect() as db:
            db.execute("BEGIN")
            categories = [dict(r) for r in db.execute("""
                SELECT c.*, (SELECT count(*) FROM items i WHERE i.category_id=c.id
                   AND i.status='active' AND i.deleted_at IS NULL) AS count
                FROM categories c ORDER BY c.sort_order,c.id""")]
            if category_id not in {c["id"] for c in categories}:
                category_id = categories[0]["id"]
            sql = "SELECT * FROM items WHERE deleted_at IS NULL AND "
            if done:
                rows = db.execute(sql + "status='done' ORDER BY completed_at DESC,id DESC")
            else:
                rows = db.execute(sql + """status='active' AND category_id=?
                    ORDER BY is_pinned DESC,sort_order,id DESC""", (category_id,))
            items = [dict(row) for row in rows]
        return {"categories": categories, "items": items, "category": category_id}

    def set_theme(self, theme):
        return write_theme(self._db.path.parent, theme)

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

    def add_item(self, category_id, content, icon=""):
        now = utc_now()
        with self._db.connect(write=True) as db:
            return db.execute("""INSERT INTO items(category_id,content,icon,created_at,updated_at)
                VALUES(?,?,?,?,?)""", (category_id, _required(content), _icon(icon), now, now)).lastrowid

    def _edit(self, item_id, field, value):
        with self._db.connect(write=True) as db:
            # field 只取下方方法指定的常量。
            _check_change(db.execute(f"""UPDATE items SET
                updated_at=CASE WHEN {field}<>? THEN ? ELSE updated_at END, {field}=?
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

    def act(self, item_id, action):
        return self._act(item_id, action)

    def _act(self, item_id, action, target=None):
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
                    changes = {"status": "done", "completed_at": now}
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
                delta = before.copy()
                if row["updated_at"] != after["updated_at"]:
                    delta.pop("updated_at")
                if not db.execute("SELECT 1 FROM categories WHERE id=?", (original,)).fetchone():
                    original = db.execute("SELECT id FROM categories WHERE system_key='later'").fetchone()[0]
                    delta["category_id"] = original
                self._update(db, item_id, delta)
            del self._undo[token]
            return {"id": item_id, "category": original}

    def export(self, kind):
        return export_data(self._db, self._window, kind)

    def open_folder(self):
        os.startfile(str(self._db.path.parent))
