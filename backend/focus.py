"""本地日历日决定专注归属。读取旧日数据时无需清理或写库。"""
import json
from datetime import date, timedelta

from . import repeat

LIMIT = 3


def local_day():
    return date.today()


def metadata(raw):
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def selected(db, day, *, manual_only=False):
    today = date.fromisoformat(day)
    slots = {}
    automatic = []
    for row in db.execute("""SELECT id,extra_meta,status,due_date,is_pinned,sort_order FROM items
            WHERE deleted_at IS NULL AND extra_meta!='{}'
            ORDER BY is_pinned DESC,due_date,sort_order,id DESC"""):
        data = metadata(row["extra_meta"]) or {}
        if data.get("focus_date") == day:
            order = data.get("focus_order")
            slots[row["id"]] = order if type(order) is int and order > 0 else 1
        elif (not manual_only and row["status"] == "active" and data.get("focus_dismissed_date") != day
              and data.get("repeat")):
            rule, due = repeat.resolve(data, row["due_date"], today)
            if rule and rule["auto_focus"] and due and (repeat.recommended(rule, due, today) or rule.get("last_done") == day):
                automatic.append((-row["is_pinned"], due, row["sort_order"], -row["id"]))
    automatic = [-entry[-1] for entry in sorted(automatic)]
    # 手工编辑的旧快照可能携带多余标记。按选择顺序展示前三条，
    # 保留其余原始数据，不让异常快照把 Today 的查询放大到无限个参数。
    slots = dict(sorted(slots.items(), key=lambda pair: (pair[1], pair[0]))[:LIMIT])
    for item_id in automatic[:LIMIT-len(slots)]:
        slots[item_id] = max(slots.values(), default=0) + 1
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
    rule = repeat.read(data)
    if not enabled:
        if rule and rule["auto_focus"]:
            data["focus_dismissed_date"] = day
        if data.get("focus_date") == day or (rule and rule["auto_focus"]):
            clear(db, item_id, data)
    elif data.get("focus_date") != day:
        # 手动选择可替换自动补位，不能挤掉已手选的三件事。
        slots = selected(db, day, manual_only=True)
        if len(slots) >= LIMIT:
            raise ValueError("今天已选满 3 件专注事项，请先移出一项")
        data.pop("focus_dismissed_date", None)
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
    slots = selected(db, day, manual_only=True)
    if len(slots) >= LIMIT:
        clear(db, item_id, data)
    elif data.get("focus_order") in slots.values():
        data["focus_order"] = max(slots.values()) + 1
        write(db, item_id, data)


def candidates(db, today=None, picked=None, *, recommendations_only=False):
    today = today or local_day()
    if picked is None:
        picked = selected(db, today.isoformat())
    rows = db.execute("""SELECT i.id,i.category_id,i.content,i.note,i.icon,i.due_date,i.extra_meta,
                               c.name AS category,c.theme,c.icon AS category_icon
                        FROM items i JOIN categories c ON c.id=i.category_id
                        WHERE i.deleted_at IS NULL AND i.status='active'
                        ORDER BY i.due_date IS NULL,i.due_date,i.is_pinned DESC,i.sort_order,i.id DESC""")
    result = []
    for row in rows:
        if row["id"] in picked:
            continue
        item = dict(row)
        rule, item["due_date"] = repeat.resolve(metadata(item.pop("extra_meta")), item["due_date"], today)
        suggested = repeat.recommended(rule, item["due_date"], today)
        if recommendations_only and not suggested:
            continue
        item.update(recommended=suggested, repeat_label=repeat.label(rule),
                    repeat_until=rule.get("until") if rule else None)
        result.append(item)
    result.sort(key=lambda r: (not r["recommended"], r["due_date"] or "z"))
    return result[:LIMIT] if recommendations_only else result


def aggregate(db, day, slots):
    tomorrow = (day + timedelta(days=1)).isoformat()
    today = day.isoformat()
    groups = {"focus": [], "due": [], "overdue": [], "tomorrow": []}
    ids = ",".join("?" for _ in slots) or "NULL"
    rows = db.execute(f"""SELECT * FROM items WHERE deleted_at IS NULL AND
                           (id IN ({ids}) OR (status='active' AND due_date<=?))
                           ORDER BY due_date, is_pinned DESC, sort_order,id DESC""", (*slots, tomorrow))
    for row in rows:
        row = repeat.describe(dict(row), metadata(row["extra_meta"]), today)
        if row["id"] in slots:
            group = "focus"
        elif not row["due_date"] or row["due_date"] > tomorrow:
            continue
        elif row["due_date"] == tomorrow:
            group = "tomorrow"
        elif row["due_date"] == today:
            group = "due"
        else:
            group = "overdue"
        groups[group].append(row)
    groups["focus"].sort(key=lambda r: (slots[r["id"]], r["id"]))
    completed = sum(r["focus_done"] for r in groups["focus"])
    count = len(slots) - completed + len(groups["due"]) + len(groups["overdue"])
    suggestions = candidates(db, day, slots, recommendations_only=True) if len(slots) < LIMIT else []
    return {"groups": groups, "completed": completed, "count": count, "recommendations": suggestions}

