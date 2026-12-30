"""日历日按 Windows 本地时区计算，截止日不带时区。"""
import re
from datetime import date, datetime, timedelta


def valid_due(value):
    if value is None:
        return True
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def completion_stats(rows):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    counts = {"today": 0, "week": 0}
    for row in rows:
        value = row["completed_at"]
        try:
            local = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().date()
        except (ValueError, OverflowError, OSError):
            # 旧库中的异常时间不能阻止归档列表打开。
            continue
        if monday <= local <= today:
            counts["week"] += 1
            if local == today:
                counts["today"] += 1
    return counts
