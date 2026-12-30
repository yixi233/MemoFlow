"""独立于 SQLite 的界面偏好。读不到配置时跟随系统。"""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

MODES = ("system", "light", "dark")


def read_theme(folder):
    try:
        data = json.loads((folder / "appearance.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("theme") in MODES:
            return data["theme"]
    except (ValueError, OSError):
        pass
    return "system"


def write_theme(folder, theme):
    if theme not in MODES:
        raise ValueError("不支持的主题模式")
    with NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as f:
        temp = Path(f.name)
    try:
        temp.write_text(json.dumps({"theme": theme}), encoding="utf-8")
        os.replace(temp, folder / "appearance.json")
    finally:
        temp.unlink(missing_ok=True)
    return theme


def window_color(theme):
    if theme == "system":
        try:
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as preferences:
                if not winreg.QueryValueEx(preferences, "AppsUseLightTheme")[0]:
                    theme = "dark"
        except (OSError, ImportError):
            pass
    return "#232337" if theme == "dark" else "#EEF0FA"
