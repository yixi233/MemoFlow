"""本机外观偏好。只向界面传递已验证字段，原子合并保存。"""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

MODES = ("system", "light", "dark")
# 与前端每种调色板的 --base 同步，在 WebView 首帧前填充原生窗口。
BACKGROUNDS = {
    "mist": ("#F1F1FA", "#1B1B2C"),
    "jade": ("#EAF4EF", "#142622"),
    "sky": ("#EBF4FC", "#142336"),
    "sunset": ("#FCF2EA", "#2C201F"),
    "moonlight": ("#EFF0FC", "#111A33"),
    "graphite": ("#F0F1F3", "#1B1D21"),
}
DEFAULTS = dict(theme="system", palette="mist", opacity=100, density="comfortable",
                font_size="standard", show_landscape=True, show_time=True,
                show_gestures=True, animations=True)
CHOICES = dict(theme=MODES, palette=tuple(BACKGROUNDS),
               density=("comfortable", "compact"), font_size=("small", "standard", "large"))
_lock = Lock()


def _load(folder):
    try:
        data = json.loads((Path(folder) / "appearance.json").read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            return data
    except (ValueError, OSError, RecursionError):
        pass
    return {}


def _valid(key, value):
    if key in CHOICES:
        return value in CHOICES[key]
    if key == "opacity":
        return type(value) is int and 65 <= value <= 100
    return key in DEFAULTS and type(value) is bool


def _normalize(data):
    return {k: data[k] if _valid(k, data.get(k)) else default for k, default in DEFAULTS.items()}


def read_appearance(folder):
    return _normalize(_load(folder))


def write_appearance(folder, changes):
    if not isinstance(changes, dict) or not all(_valid(k, v) for k, v in changes.items()):
        raise ValueError("外观设置无效，请重新选择")
    folder = Path(folder)
    with _lock:
        raw = _load(folder)
        state = {**_normalize(raw), **changes}
        folder.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with NamedTemporaryFile(dir=folder, prefix="appearance-", suffix=".tmp",
                                    delete=False, mode="w", encoding="utf-8") as f:
                temp = Path(f.name)
                json.dump({**raw, **state}, f, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, folder / "appearance.json")
        finally:
            if temp:
                temp.unlink(missing_ok=True)
        return state


def read_theme(folder):
    return read_appearance(folder)["theme"]


def write_theme(folder, theme):
    if theme not in MODES:
        raise ValueError("不支持的主题模式")
    return write_appearance(folder, {"theme": theme})["theme"]


def window_color(theme, palette="mist"):
    if theme == "system":
        try:
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as preferences:
                if not winreg.QueryValueEx(preferences, "AppsUseLightTheme")[0]:
                    theme = "dark"
        except (OSError, ImportError):
            pass
    colors = BACKGROUNDS[palette] if isinstance(palette, str) and palette in BACKGROUNDS else BACKGROUNDS["mist"]
    return colors[int(theme == "dark")]
