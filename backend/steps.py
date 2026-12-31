"""卡片内的一层清单。只在持有写锁时读取和合并扩展字段。"""
import json
from secrets import token_hex

from .db import utc_now
from .focus import metadata
from .restore import text_ok

LIMIT = 50


def _valid(entries):
    if not isinstance(entries, list) or len(entries) > LIMIT:
        return False
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return False
        key, text = entry.get("id"), entry.get("text")
        if (not text_ok(key) or not key.strip() or key in seen or
                not text_ok(text) or not text.strip() or type(entry.get("done")) is not bool):
            return False
        seen.add(key)
    return True


def _public(entries):
    return [{k: entry[k] for k in ("id", "text", "done")} for entry in entries]


def read(raw):
    entries = (metadata(raw) or {}).get("steps", [])
    return _public(entries) if _valid(entries) else []


def card(row):
    return dict(row, steps=read(row["extra_meta"]))


def _text(value):
    if not text_ok(value) or not value.strip():
        raise ValueError("步骤内容不能为空或包含无效字符")
    return value.strip()


def change(database, item_id, action, step_id=None, value=None):
    with database.connect(write=True) as db:
        if type(item_id) is not int or not 0 < item_id < 2**63:
            raise ValueError("备忘编号无效")
        row = db.execute("""SELECT extra_meta,updated_at FROM items WHERE id=?
                         AND status='active' AND deleted_at IS NULL""", (item_id,)).fetchone()
        if row is None:
            raise ValueError("只能修改未完成且未删除的备忘")
        data = metadata(row["extra_meta"])
        if data is None:
            raise ValueError("这条备忘的扩展信息不是 JSON 对象，已保留原数据")
        entries = data.get("steps", [])
        if not _valid(entries):
            raise ValueError("原有步骤格式异常，已保留原数据")
        by_id = {s["id"]: s for s in entries}
        stamp = row["updated_at"]
        if action == "add":
            if len(entries) >= LIMIT:
                raise ValueError("这条备忘已有 50 个步骤，可以拆成另一条备忘")
            key = token_hex(4)
            while key in by_id:
                key = token_hex(4)
            entries.append({"id": key, "text": _text(value), "done": False})
        elif action == "reorder":
            if (not isinstance(value, list) or len(value) != len(entries)
                    or not all(isinstance(k, str) for k in value) or set(value) != by_id.keys()):
                raise ValueError("步骤顺序无效，请检查重复或遗漏的步骤")
            entries = [by_id[k] for k in value]
        else:
            if not isinstance(step_id, str) or step_id not in by_id:
                raise ValueError("找不到这一步，请刷新后重试")
            entry = by_id[step_id]
            if action == "edit":
                text = _text(value)
                if entry["text"] == text:
                    return {"steps": _public(entries), "updated_at": stamp}
                entry["text"] = text
            elif action == "toggle":
                entry["done"] = not entry["done"]
            elif action == "delete":
                entries.remove(entry)
            else:
                raise ValueError("未知的步骤操作")

        if entries:
            data["steps"] = entries
        else:
            data.pop("steps", None)
        raw = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        if action == "reorder":
            db.execute("UPDATE items SET extra_meta=? WHERE id=?", (raw, item_id))
        else:
            stamp = utc_now()
            db.execute("UPDATE items SET extra_meta=?,updated_at=? WHERE id=?", (raw, stamp, item_id))
        return {"steps": _public(entries), "updated_at": stamp}
