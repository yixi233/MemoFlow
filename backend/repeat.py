"""本地自然周和自然月按次计数，读时翻新不写库。"""
import calendar
import json
from datetime import date, datetime, timedelta

from .rhythm import valid_due

KINDS = ("daily", "weekdays", "weekly", "monthly")


def normalize(value):
    if not isinstance(value, dict) or value.get("kind") not in KINDS:
        raise ValueError("请选择有效的重复周期")
    kind = value["kind"]
    auto = value.get("auto_focus", kind in ("daily", "weekdays"))
    if type(auto) is not bool:
        raise ValueError("自动专注必须是布尔值")
    rule = dict(kind=kind, auto_focus=auto)
    until = value.get("until")
    if until not in (None, ""):
        if not valid_due(until):
            raise ValueError("请输入有效的结束日期（YYYY-MM-DD）")
        rule["until"] = until
    if kind in LIMITS:
        target = value.get("target")
        if type(target) is not int or not 1 <= target <= LIMITS[kind]:
            raise ValueError(f"目标次数须为 1 至 {LIMITS[kind]} 的整数")
        rule["target"] = target
    return rule


LIMITS = {"weekly": 7, "monthly": 31}


def period(kind, day):
    if kind == "weekly":
        start = day - timedelta(days=day.weekday())
        return start.isoformat(), start, start + timedelta(days=min(6, (date.max-start).days))
    return day.isoformat()[:7], day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])


def period_start(kind, key):
    raw = key if kind == "weekly" else f"{key}-01"
    if not raw or not valid_due(raw):
        raise ValueError("周期日期无效")
    start = date.fromisoformat(raw)
    if period(kind, start)[0] != key:
        raise ValueError("周期起点无效")
    return start


def deadline(rule, end):
    return min(end.isoformat(), rule.get("until", "9999-12-31"))


def read(data, due=None):
    if not isinstance(data, dict) or not isinstance(data.get("repeat"), dict):
        return None
    value = data["repeat"].copy()
    try:
        kind = value.get("kind")
        # 旧快照按所选星期数或每月一次换算，仅在下次排期或打卡时持久化。
        if kind in ("weekly", "monthly") and "target" not in value:
            days, day = value.pop("days", None), value.pop("day", None)
            if kind == "weekly" and isinstance(days, list) and days and all(type(n) is int and 1 <= n <= 7 for n in days):
                value["target"] = len(set(days))
            elif kind == "monthly" and type(day) is int and 1 <= day <= 31:
                value["target"] = 1
            else:
                return None
            value.update(period=None, done=0)
            if due and valid_due(due):
                value["period"] = period(kind, date.fromisoformat(due))[0]
                value["start"] = due
        elif kind in ("weekly", "monthly"):
            period_start(kind, value.get("period"))
        rule = normalize(value)
        if kind in LIMITS:
            done = value.get("done")
            if type(done) is not int or not 0 <= done < rule["target"]:
                return None
        log = value.get("done_log", [])
        if not valid_due(value.get("last_done")) or not isinstance(log, list):
            return None
        for stamp in log[-64:]:
            if not isinstance(stamp, str) or datetime.fromisoformat(stamp.replace("Z", "+00:00")).tzinfo is None:
                return None
        result = {**value, **rule, "done_log": log[-64:]}
        if "until" not in rule:
            result.pop("until", None)
        return result
    except (ValueError, OverflowError):
        return None


def encode(data):
    try:
        return json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("扩展信息异常，已保留原数据") from exc


def label(rule):
    if not rule:
        return ""
    kind = rule["kind"]
    if kind in LIMITS:
        name = "每周" if kind == "weekly" else "每月"
        return name if rule["target"] == 1 else f"{name} {rule['done']}/{rule['target']}"
    return "每天" if kind == "daily" else "工作日"


def align(start, rule, *, strictly_after=False):
    try:
        day = start + timedelta(days=int(strictly_after))
        if rule["kind"] == "weekdays" and day.weekday() >= 5:
            day += timedelta(days=7-day.weekday())
        return day
    except OverflowError as exc:
        if strictly_after and rule.get("until"):
            return None
        raise ValueError("下次执行日超出支持的日期范围") from exc


def schedule(data, due, value):
    if data is None or ("repeat" in data and not read(data)):
        raise ValueError("原有扩展信息或重复规则异常，已保留原数据")
    if not valid_due(due) or (value is not None and not due):
        raise ValueError("请输入有效的截止日期或开始日期（YYYY-MM-DD）")
    if value is None:
        data.pop("repeat", None)
        return due
    rule = normalize(value)
    old = data.get("repeat", {}).copy()
    start = date.fromisoformat(due)
    if rule["kind"] in LIMITS:
        if rule.get("until") and due > rule["until"]:
            raise ValueError("结束日期不能早于开始日期")
        key, _, end = period(rule["kind"], start)
        same = old.get("kind") == rule["kind"] and old.get("period") == key
        rule.update(period=key, start=due, done=min(old["done"], rule["target"]-1) if same else 0)
        aligned = deadline(rule, end)
    else:
        aligned = align(start, rule).isoformat()
        if rule.get("until") and aligned > rule["until"]:
            raise ValueError("结束日期不能早于首次执行日")
    for key in ("kind", "auto_focus", "days", "day", "until", "period", "done", "target", "start"):
        old.pop(key, None)
    data["repeat"] = {**old, **rule}
    return aligned


def effective(rule, due_date, today):
    kind = rule["kind"]
    current, _, end = period(kind, today)
    key = rule["period"]
    if key < current and today.isoformat() <= rule.get("until", "9999-12-31"):
        return current, 0, deadline(rule, end)
    if rule.get("until") and today.isoformat() > rule["until"]:
        return key, rule["done"], due_date
    return key, rule["done"], deadline(rule, period(kind, period_start(kind, key))[2])


def resolve(data, due, today, *, active=True):
    rule = read(data, due)
    if rule and rule["kind"] in LIMITS:
        if not rule["period"] or not due or not valid_due(due):
            return None, due
        if active:
            key, done, due = effective(rule, due, today)
            if key != rule["period"]:
                rule["start"] = period(rule["kind"], today)[1].isoformat()
            rule.update(period=key, done=done)
    return rule, due


def advance(rule, due, today):
    """更新本次打卡的规则副本。返回截止日（None 表示结项）和当期进度。"""
    kind = rule["kind"]
    if kind not in LIMITS:
        nxt = align(max(today, date.fromisoformat(due)), rule, strictly_after=True)
        if nxt is None or (rule.get("until") and nxt.isoformat() > rule["until"]):
            return None, None
        return nxt.isoformat(), None
    progress = (rule["done"]+1, rule["target"])
    if progress[0] < progress[1]:
        rule["done"] += 1
        return due, progress
    end = period(kind, period_start(kind, rule["period"]))[2]
    if end == date.max or (rule.get("until") and end.isoformat() >= rule["until"]):
        return None, progress
    key, start, end = period(kind, end + timedelta(days=1))
    rule.update(period=key, start=start.isoformat(), done=0)
    return deadline(rule, end), progress


def recommended(rule, due, today):
    if not rule or not due or not valid_due(due):
        return False
    if rule["kind"] in LIMITS:
        return rule["period"] <= period(rule["kind"], today)[0]
    return due <= today.isoformat()


def describe(item, data, day):
    active = item["status"] == "active"
    rule, item["due_date"] = resolve(data, item["due_date"], date.fromisoformat(day), active=active)
    if rule and rule["kind"] in LIMITS:
        if not active:
            rule["done"] = rule["target"]
        item["repeat_progress"] = dict(done=rule["done"], target=rule["target"])
    item["repeat"] = rule
    item["repeat_label"] = label(rule)
    item["focus_done"] = not active or bool(rule and rule.get("last_done") == day)
    return item
