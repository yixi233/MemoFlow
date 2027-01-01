"""首次运行的本机状态独立于备份、外观与桌面偏好。"""
import json
import os
import tempfile
from pathlib import Path

from .db import utc_now
from .focus import local_day


FLAGS = ("starter_seeded", "tray_hint_shown")


def read_onboarding(folder):
    try:
        data = json.loads((Path(folder) / "onboarding.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        data = {}
    return {key: isinstance(data, dict) and data.get(key) is True for key in FLAGS}


def mark(folder, key):
    """只置位，保留另一个标记。临时文件与目标在同一目录。"""
    if key not in FLAGS:
        raise ValueError("未知的引导状态")
    folder = Path(folder)
    state = read_onboarding(folder)
    if state[key]:
        return
    state[key] = True
    folder.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=folder, prefix="onboarding-", delete=False
        ) as f:
            tmp = Path(f.name)
            json.dump(state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, folder / "onboarding.json")
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def insert_starters(db):
    idea = db.execute("SELECT id FROM categories WHERE system_key='idea'").fetchone()
    if not idea:
        return False
    cards = [
        ("右滑完成，左滑置顶、移动或删除", "bulb",
         "轻点卡片展开，改标题、写备注或设置截止日。点空白处即可保存并收起。", None),
        ("按住 0.2 秒，上下拖动排序", "trip", "", None),
        ("在上方输入 #正事 明天取快递", "parcel", "", local_day().isoformat()),
    ]
    now = utc_now()
    db.executemany(
        """INSERT INTO items
           (category_id,content,icon,note,due_date,sort_order,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        [(idea[0], title, icon, note, due, order, now, now)
         for order, (title, icon, note, due) in enumerate(cards)],
    )
    return True


def seed_starters(database, *, is_new_db):
    """只有启动入口知道打开数据库前文件是否存在。普通建库和恢复均不调用。"""
    folder = database.path.parent
    if not is_new_db or read_onboarding(folder)["starter_seeded"]:
        return False
    with database.connect(write=True) as db:
        # 已完成和回收站中的记录也算已有数据。
        if db.execute("SELECT 1 FROM items LIMIT 1").fetchone():
            return False
        if not insert_starters(db):
            return False
    try:
        mark(folder, "starter_seeded")
    except OSError:
        # 卡片已提交。状态文件暂不可写也不能阻止打开备忘，下次已有数据库。
        pass
    return True


def tray_tip(hotkey, registered):
    if hotkey and hotkey == registered:
        keys = hotkey.replace("+", " + ")
        return f"按 {keys} 随时呼出，或点击右下角的托盘图标打开。"
    return "点击右下角的托盘图标，即可重新打开 MemoFlow。"
