"""本地日历日决定专注归属。读取旧日数据时无需清理或写库。"""
import json
from datetime import date, timedelta

LIMIT = 3


def local_day():
    return date.today()


def metadata(raw):
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def selected(db, day):
    slots = {}
    for row in db.execute("SELECT id,extra_meta FROM items WHERE deleted_at IS NULL AND extra_meta!='{}'"):
        data = metadata(row["extra_meta"]) or {}
        if data.get("focus_date") == day:
            order = data.get("focus_order")
            slots[row["id"]] = order if type(order) is int and order > 0 else 1
    # 手工编辑的旧快照可能携带多余标记。按选择顺序展示前三条，
    # 保留其余原始数据，不让异常快照把 Today 的查询放大到无限个参数。
    if len(slots) > LIMIT:
        return dict(sorted(slots.items(), key=lambda pair: (pair[1],pair[0]))[:LIMIT])
    return slots


def write(db, item_id, data):
    # 仅写入扩展字段，不干扰各分类排序、编辑时间与操作撤回。
    raw = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    db.execute("UPDATE items SET extra_meta=? WHERE id=?", (raw, item_id))


def clear(db, item_id, data):
    data.pop("focus_date", None)
    data.pop("focus_order", None)
    write(db, item_id, data)


def change(db, item_id, enabled):
    if type(item_id) is not int or type(enabled) is not bool:
        raise ValueError("专注操作无效")
    row = db.execute("SELECT status,extra_meta FROM items WHERE id=? AND deleted_at IS NULL",
                     (item_id,)).fetchone()
    if not row or (enabled and row["status"] != "active"):
        raise ValueError("请选择未完成的备忘")
    day = local_day().isoformat()
    data = metadata(row["extra_meta"])
    if data is None:
        raise ValueError("这条备忘的扩展信息不是 JSON 对象，已保留原数据")
    if data.get("focus_date") == day:
        if not enabled:
            clear(db, item_id, data)
    elif enabled:
        slots = selected(db, day)
        if len(slots) >= LIMIT:
            raise ValueError("今天已选满 3 件专注事项，请先移出一项")
        data.update(focus_date=day, focus_order=max(slots.values(), default=0) + 1)
        write(db, item_id, data)


def before_restore(db, item_id):
    """在恢复软删除的同一写事务内处理名额冲突。"""
    row = db.execute("SELECT extra_meta FROM items WHERE id=? AND deleted_at IS NOT NULL",
                     (item_id,)).fetchone()
    if not row:
        return
    data = metadata(row["extra_meta"]) or {}
    day = local_day().isoformat()
    if data.get("focus_date") != day:
        return
    slots = selected(db, day)
    if len(slots) >= LIMIT:
        clear(db, item_id, data)
    elif data.get("focus_order") in slots.values():
        data["focus_order"] = max(slots.values()) + 1
        write(db, item_id, data)


def candidates(db):
    picked = selected(db, local_day().isoformat())
    rows = db.execute("""SELECT i.id,i.category_id,i.content,i.note,i.icon,i.due_date,
                               c.name AS category,c.theme,c.icon AS category_icon
                        FROM items i JOIN categories c ON c.id=i.category_id
                        WHERE i.deleted_at IS NULL AND i.status='active'
                        ORDER BY i.due_date IS NULL,i.due_date,i.is_pinned DESC,i.sort_order,i.id DESC""")
    return [dict(r) for r in rows if r["id"] not in picked]


def aggregate(db, day, slots):
    tomorrow = (day + timedelta(days=1)).isoformat()
    today = day.isoformat()
    groups = {"focus": [], "due": [], "overdue": [], "tomorrow": []}
    ids = ",".join("?" for _ in slots) or "NULL"
    rows = db.execute(f"""SELECT * FROM items WHERE deleted_at IS NULL AND
                           (id IN ({ids}) OR (status='active' AND due_date<=?))
                           ORDER BY due_date, is_pinned DESC, sort_order,id DESC""", (*slots, tomorrow))
    for row in rows:
        if row["id"] in slots:
            group = "focus"
        elif row["due_date"] == tomorrow:
            group = "tomorrow"
        elif row["due_date"] == today:
            group = "due"
        else:
            group = "overdue"
        groups[group].append(dict(row))
    groups["focus"].sort(key=lambda r: (slots[r["id"]], r["id"]))
    completed = sum(r["status"] == "done" for r in groups["focus"])
    count = len(slots) - completed + len(groups["due"]) + len(groups["overdue"])
    return {"groups": groups, "completed": completed, "count": count}

