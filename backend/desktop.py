"""桌面偏好、快捷键与几何计算。无 GUI 依赖，坐标使用 WinForms 工作区像素。"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULTS = dict(
    mini_mode=False,
    mini_x=None,
    mini_y=None,
    mini_opacity=85,
    mini_hover_clear=True,
    x=None,
    y=None,
    width=None,
    height=None,
    on_top=False,
    close_to_tray=True,
    edge_hide=False,
    hotkey="Ctrl+Alt+M",
)
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
MODS = {"Ctrl": 2, "Alt": 1, "Shift": 4, "Win": 8}
KEYS = {c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
KEYS.update({f"F{i}": 111 + i for i in range(1, 13)})
KEYS["Space"] = 32


def instance_name(folder):
    path = os.path.normcase(os.path.realpath(os.path.abspath(folder))).casefold()
    return "MemoFlow-" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:32]


def parse_hotkey(value):
    if value == "":
        return "", 0, 0
    if isinstance(value, str):
        parts = [p.strip().title() for p in value.split("+")]
        mods, key = parts[:-1], parts[-1]
        if mods and len(set(mods)) == len(mods) and set(mods) <= MODS.keys() and key in KEYS:
            ordered = [m for m in MODS if m in mods]
            return "+".join(ordered + [key]), sum(MODS[m] for m in mods), KEYS[key]
    raise ValueError("请按住 Ctrl、Alt、Shift 或 Win，再按字母、数字、空格或 F1–F12")


def read_desktop(folder):
    cfg = DEFAULTS.copy()
    try:
        data = json.loads((Path(folder) / "desktop.json").read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return cfg
        for k in ("close_to_tray", "edge_hide", "on_top", "mini_mode", "mini_hover_clear"):
            if type(data.get(k)) is bool:
                cfg[k] = data[k]
        for k in ("x", "y", "width", "height", "mini_x", "mini_y"):
            if type(data.get(k)) is int and abs(data[k]) < 2**31:
                cfg[k] = data[k]
        if type(data.get("mini_opacity")) is int and 65 <= data["mini_opacity"] <= 100:
            cfg["mini_opacity"] = data["mini_opacity"]
        if "hotkey" in data:
            cfg["hotkey"] = parse_hotkey(data["hotkey"])[0]
    except (OSError, ValueError, RecursionError):
        pass
    return cfg


def write_desktop(folder, cfg):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "desktop.json"
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf-8") as f:
            tmp = Path(f.name)
            json.dump({k: cfg[k] for k in DEFAULTS}, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def monitor(rect, areas):
    x, y, w, h = rect

    def overlap(area):
        a, b, width, height = area
        return max(0, min(x + w, a + width) - max(x, a)) * max(
            0, min(y + h, b + height) - max(y, b)
        )

    return max(areas, key=overlap)


def clamp(bounds, areas, minimum=(320, 420)):
    """areas 第一项为主屏，所有矩形均按 x,y,width,height 表示。"""
    x, y, w, h = bounds
    w, h = max(minimum[0], w), max(minimum[1], h)

    if x is None or y is None:
        a, b, width, height = areas[0]
        x, y = a + (width - w) // 2, b + (height - h) // 2
    else:
        a, b, width, height = monitor((x, y, w, h), areas)
    w, h = min(w, width), min(h, height)
    return max(a, min(x, a + width - w)), max(b, min(y, b + height - h)), w, h


def run_command(executable=None, script=None):
    parts = [str(executable or sys.executable)]
    if script is not None:
        parts.append(str(script))
    return subprocess.list2cmdline(parts + ["--tray"])


def autostart(command, enable=None):
    import winreg

    if enable is not None and type(enable) is not bool:
        raise ValueError("开机自启选项无效")
    try:
        if enable:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "MemoFlow", 0, winreg.REG_SZ, command)
        elif enable is False:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, "MemoFlow")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_QUERY_VALUE) as key:
            value, typ = winreg.QueryValueEx(key, "MemoFlow")
        return typ == winreg.REG_SZ and value == command
    except FileNotFoundError:
        if enable:
            raise
        return False
