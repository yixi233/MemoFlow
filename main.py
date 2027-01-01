import os
import json
from urllib.parse import quote
import subprocess
import sys
from threading import Event, Timer
from pathlib import Path

import webview

from backend.api import MemoAPI
from backend.db import Database
from backend.onboarding import seed_starters
from backend.preferences import read_appearance, window_color


def run(instance, data):
    compat = "--compat" in sys.argv[1:]
    flags = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    if compat:
        os.environ[flags] = "--disable-gpu --in-process-gpu --single-process"

    # __file__ 指向源码或打包资源目录，用户数据始终单独保存。
    frontend = Path(__file__).resolve().parent / "frontend"

    try:
        path = data / "memo_flow.db"
        is_new_db = not path.exists()
        db = Database(path)
        seed_starters(db, is_new_db=is_new_db)
        api = MemoAPI(db)
    except Exception as exc:
        # --windowed 没有控制台，必须在创建 WebView 前报告失败。
        if os.name != "nt":
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, f"无法安全打开数据库，已停止启动。\n{exc}\n\n数据目录：{data}", "MemoFlow", 0x10)
        return

    appearance = read_appearance(data)
    fragment = quote(json.dumps(appearance, separators=(",", ":")))
    index = frontend / "index.html"
    # 用 file URI 直接读取本地文件，避免启动回环 HTTP 服务。
    start_hidden = bool(instance and "--tray" in sys.argv[1:])
    window = webview.create_window(
        hidden=start_hidden,
        title="Memo Flow",
        url=index.as_uri() + "#" + fragment,
        js_api=api,
        width=396,
        height=652,
        min_size=(320, 420),
        frameless=True,
        easy_drag=False,  # 仅 .pywebview-drag-region 可拖动窗口
        background_color=window_color(appearance["theme"], appearance["palette"]),
    )
    api._bind_window(window)
    if instance:
        from backend.desktop import read_desktop
        from backend.shell import Desktop
        service = Desktop(window, instance, data, read_desktop(data), frontend / "memo.ico",
                          start_hidden=start_hidden, appearance=appearance)
        api._desktop = service
        window.events.before_show += service.setup
    # 某些受限桌面无法启动 WebView2 的子进程。只在首次连接超时时
    # 重试一次，正常使用、用户主动关窗或自设 WebView 参数时均不重启。
    retry = Event()

    def check_startup():
        if not api._connected.is_set() and not window.events.closed.is_set():
            retry.set()
            if instance:
                service.exiting = True
            window.destroy()

    timer = Timer(8, check_startup)
    timer.daemon = True
    if not compat and not os.getenv(flags):
        window.events.shown += timer.start
    try:
        webview.start(gui="edgechromium", icon=str(frontend / "memo.ico"))
    finally:
        timer.cancel()

    return retry.is_set()


def main():
    data = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "MemoFlow"
    instance = None
    if os.name == "nt":
        from backend.windows import Instance
        instance = Instance(data)
        if not instance.acquire():
            return
    try:
        retry = run(instance, data)
    finally:
        if instance:
            instance.close()

    if retry:
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve()))
        # 单文件程序的子进程须拥有独立的临时资源目录。
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        command += ["--compat"] + (["--tray"] if "--tray" in sys.argv else [])
        subprocess.Popen(command, env=env, creationflags=subprocess.CREATE_NO_WINDOW)


if __name__ == "__main__":
    main()
