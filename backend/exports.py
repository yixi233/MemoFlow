"""只向用户在原生对话框中选择的目标写入，不允许前端提供任意路径。"""
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import os
import re

import webview

from .db import utc_now
from . import steps, focus, repeat


def snapshot(database):
    with database.connect() as db:
        db.execute("BEGIN")
        return {
            "schema_version": db.execute("PRAGMA user_version").fetchone()[0],
            "exported_at": utc_now(),
            "categories": [dict(c) for c in db.execute("SELECT * FROM categories ORDER BY sort_order ASC,id ASC")],
            "items": [dict(r) for r in db.execute("""SELECT * FROM items
                ORDER BY category_id,status,is_pinned DESC,sort_order,id DESC""")],
        }


def _plain(text):
    return re.sub(r"([\\`*_[\]<>#|~])", r"\\\1", text)


def markdown(data):
    today = focus.local_day().isoformat()
    lines = ["# Memo Flow", ""]
    for category in data["categories"]:
        lines.extend(["## " + _plain(category["name"].replace("\n", " ")), ""])
        for item in data["items"]:
            if item["category_id"] != category["id"] or item["deleted_at"] is not None:
                continue
            mark = "x" if item["status"] == "done" else " "
            title = _plain(item["content"]).replace("\n", "\n  ")
            if item.get("due_date"):
                item = repeat.describe(item.copy(), focus.metadata(item.get("extra_meta")), today)
                rule = item["repeat"]
                prefix = repeat.label(rule) + " · " if rule else ""
                if rule and rule.get("until"):
                    prefix += f"至 {rule['until']} · "
                title += f"  （{prefix}截止 {item['due_date']}）"
            lines.append(f"- [{mark}] {title}")
            for step in steps.read(item.get("extra_meta")):
                check = "x" if step["done"] else " "
                text = _plain(" ".join(step["text"].splitlines()))
                lines.append(f"  - [{check}] {text}")
            if item["note"]:
                lines.extend("  > " + _plain(line) for line in item["note"].splitlines())
        lines.append("")
    return "\n".join(lines) + "\n"


def export_data(database, window, kind):
    if kind not in ("json", "md"):
        raise ValueError("未知的导出类型")
    label = "JSON" if kind == "json" else "Markdown"
    name = f"MemoFlow-{datetime.now():%Y-%m-%d}.{kind}"
    result = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name,
                                       file_types=(f"{label} (*.{kind})",))
    if not result:
        return None
    path = Path(result if isinstance(result, str) else result[0])
    if not path.suffix:
        path = path.with_suffix("." + kind)
        if path.exists():
            raise ValueError("目标已存在，请另选文件名")
    if path.suffix.lower() != "." + kind:
        raise ValueError("扩展名应为 ." + kind)
    data = snapshot(database)
    body = json.dumps(data, ensure_ascii=False, indent=2) if kind == "json" else markdown(data)
    # 在目标目录完成临时写入，成功后再原子替换。
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp = Path(file.name)
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return path.name
