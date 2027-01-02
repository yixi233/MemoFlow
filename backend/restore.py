"""只接受系统选择的文件。验证和预览均不打开目标数据库。"""
import json
from contextlib import closing
import sqlite3
import re
from datetime import datetime
from pathlib import Path

import webview

from .db import DEFAULTS as SYSTEM_CATEGORIES
from .onboarding import insert_starters, mark
from .rhythm import valid_due

ICONS = set("bulb pen book photo star case code calendar alert receipt cart parcel home tools meal chat coffee gift game trip tag clock".split())
THEMES = {"iris", "blue", "mint", "slate", "rose", "amber"}

CATEGORY = ('id', 'name', 'system_key', 'sort_order', 'icon', 'theme')
ITEM = ('id', 'category_id', 'content', 'note', 'status', 'is_pinned', 'sort_order',
        'created_at', 'updated_at', 'completed_at', 'extra_meta', 'icon', 'deleted_at', 'due_date')
DEFAULTS = {'idea': ('bulb', 'iris'), 'work': ('case', 'blue'),
            'life': ('home', 'mint'), 'later': ('clock', 'slate')}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "JSON 存在重复字段")
    return obj


def reject_number(value):
    raise ValueError("JSON 数值无效")


def parse(text):
    return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_number)


def text_ok(value):
    if not isinstance(value, str) or '\x00' in value:
        return False
    try:
        value.encode('utf-8')
        return True
    except UnicodeError:
        return False


def timestamp(s):
    if not text_ok(s) or not re.fullmatch(
            r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?', s):
        return False
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def check_row(row, fields, ids, label):
    require(set(row) == set(fields), label + "字段缺失或包含不兼容字段")
    key = row["id"]
    require(type(key) is int and 0 < key < 2**53 and key not in ids, label + "编号无效或重复")
    ids.add(key)
    order = row["sort_order"]
    require(type(order) is int and -2**63 <= order < 2**63, label + "排序值无效")


def validate(data):
    require(isinstance(data, dict), "备份应为 JSON 对象")
    version = data.get("schema_version")
    require(type(version) is int and version in (1, 2, 3), "备份版本缺失或不兼容，请使用版本 1、2 或 3")
    if "exported_at" in data:
        require(timestamp(data["exported_at"]), "导出时间格式错误")
    categories, items = data.get("categories"), data.get("items")
    require(isinstance(categories, list) and isinstance(items, list),
            "备份必须包含 categories 和 items 两个数组")
    ids, names, systems, item_ids = set(), set(), set(), set()
    for index, cat in enumerate(categories, 1):
        label = f"第 {index} 个分类的"
        require(isinstance(cat, dict), label + "数据格式错误")
        key = cat.get("system_key")
        require(key is None or (isinstance(key, str) and key in DEFAULTS and key not in systems),
                label + "系统标识未知或重复")
        if key is not None:
            systems.add(key)
        if version == 1:
            icon, theme = DEFAULTS.get(key, ("tag", "iris"))
            cat.setdefault("icon", icon)
            cat.setdefault("theme", theme)
        # 老备份未记录分类位置时，保留导出数组的顺序。显式非法值仍由 check_row 拒绝。
        cat.setdefault("sort_order", index - 1)
        check_row(cat, CATEGORY, ids, label)
        name = cat["name"]
        require(text_ok(name) and name.strip(), label + "名称不能为空")
        norm = name.strip().casefold()
        require(norm not in names, label + "名称与其他分类重复")
        names.add(norm)
        require(text_ok(cat["icon"]) and cat["icon"] in ICONS, label + "图标无效")
        require(text_ok(cat["theme"]) and cat["theme"] in THEMES, label + "主题无效")
    require(systems == set(DEFAULTS), "缺少系统分类，请检查闪念、正事、生活和以后再说")
    for index, row in enumerate(items, 1):
        label = f"第 {index} 条备忘的"
        require(isinstance(row, dict), label + "数据格式错误")
        if version == 1:
            row.setdefault("icon", "")
            row.setdefault("deleted_at", None)
        if version < 3:
            row.setdefault("due_date", None)
        check_row(row, ITEM, item_ids, label)
        require(valid_due(row["due_date"]), label + "截止日期无效，应为 YYYY-MM-DD 或空值")
        require(type(row["category_id"]) is int and row["category_id"] in ids, label + "分类不存在")
        require(text_ok(row["content"]) and row["content"].strip(), label + "标题不能为空")
        require(text_ok(row["note"]), label + "备注格式错误")
        require(text_ok(row["icon"]) and (not row["icon"] or row["icon"] in ICONS), label + "图标无效")
        require(type(row["is_pinned"]) is int and row["is_pinned"] in (0, 1), label + "置顶状态无效")
        require(row["status"] in ("active", "done") and
                (row["status"] == "done") == (row["completed_at"] is not None),
                label + "状态与完成时间不一致")
        for field in ("created_at", "updated_at", "completed_at", "deleted_at"):
            if row[field] is None and field in ("completed_at", "deleted_at"):
                continue
            require(timestamp(row[field]), label + "时间格式错误：" + field)
        require(text_ok(row["extra_meta"]), label + "扩展字段必须是 JSON 字符串")
        try:
            parse(row["extra_meta"])
        except (ValueError, RecursionError) as exc:
            raise ValueError(label + "扩展字段不是有效 JSON") from exc
    return categories, items


def choose_snapshot(window):
    selected = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                         file_types=("JSON (*.json)",))
    if not selected:
        return None
    path = Path(selected if isinstance(selected, str) else selected[0])
    require(path.suffix.lower() == ".json", "仅支持 .json 备份文件")
    try:
        data = parse(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ValueError("无法读取备份，请检查文件和访问权限") from exc
    except (ValueError, RecursionError) as exc:
        raise ValueError("无法解析 JSON，请使用完整的 UTF-8 备份文件") from exc
    return path.name, validate(data)


def insert_rows(db, table, fields, rows):
    # 表名与字段列表仅取自本模块常量，备份数据全部绑定参数。
    keys = ",".join(fields)
    values = ",".join(":" + key for key in fields)
    db.executemany(f"INSERT INTO {table} ({keys}) VALUES ({values})", rows)


def _verified_backup(database, reason):
    # 写连接已持有 BEGIN IMMEDIATE。单独打开只读连接，避免对写事务本身执行 backup。
    def readonly(path):
        return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))

    try:
        with readonly(database.path) as source:
            backup = database._backup(source, reason)
        if not backup or not backup.is_file() or not backup.stat().st_size:
            raise RuntimeError("未生成有效备份")
        with readonly(backup) as saved:
            if saved.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("备份校验失败")
        return backup.name
    except Exception as exc:
        action = "初始化" if reason == "reset" else "恢复"
        raise ValueError(f"自动备份或校验失败，已取消{action}。请检查磁盘空间和权限。") from exc


def validate_backup(backup):
    if type(backup) is not bool:
        raise ValueError("自动备份选项必须是布尔值")


def _replace(database, reason, populate, *, backup=True):
    validate_backup(backup)
    action = "初始化" if reason == "reset" else "恢复"
    try:
        with database.connect(write=True) as db:
            name = _verified_backup(database, reason) if backup else None
            db.execute("DELETE FROM items")
            db.execute("DELETE FROM categories")
            db.execute("DELETE FROM sqlite_sequence WHERE name IN ('items','categories')")
            populate(db)
            if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute(
                    "PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.IntegrityError("写入校验失败")
            if reason == "reset":
                mark(database.path.parent, "starter_seeded")
        return name
    except (sqlite3.Error, OSError, RuntimeError) as exc:
        raise ValueError(f"无法{action}数据，原有记录已保留。请检查数据目录后重试。") from exc


def replace_snapshot(database, snapshot, *, backup=True):
    def populate(db):
        categories, items = snapshot
        insert_rows(db, "categories", CATEGORY, categories)
        insert_rows(db, "items", ITEM, items)

    return _replace(database, "import", populate, backup=backup)


def reset_database(database, *, backup=True):
    def populate(db):
        db.executemany("""INSERT INTO categories(system_key,name,sort_order,icon,theme)
                          VALUES (?,?,?,?,?)""",
                       [(key, name, order, *DEFAULTS[key])
                        for order, (key, name) in enumerate(SYSTEM_CATEGORIES)])
        if not insert_starters(db):
            raise sqlite3.IntegrityError("未能创建初始卡片")

    return _replace(database, "reset", populate, backup=backup)
