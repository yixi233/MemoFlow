"""可选的 Chromium 集成测试。SQLite 和应用页面真实运行，桌面系统调用以测试替身替代。"""

import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.db import Database
from backend.api import MemoAPI
from backend.desktop import DEFAULTS

tmp = tempfile.TemporaryDirectory()
root = Path(__file__).resolve().parents[1] / "frontend"
db = Path(tmp.name) / "memo_flow.db"
api = MemoAPI(Database(db))
for i, text, icon in [
    (1, "找一条周末骑行路线", "trip"),
    (1, "整理上周的读书笔记", "book"),
    (1, "试试手冲咖啡的新配方", "coffee"),
    (1, "给窗台的绿植拍张照", "photo"),
    (1, "画一组山景明信片", "pen"),
    (2, "提交项目周报", "case"),
    (2, "整理会议纪要", "calendar"),
    (3, "取快递", "parcel"),
]:
    item = api.add_item(i, text, icon)
api.save_note(5, "从清晨的第一缕光开始，试试淡紫色和薄荷绿。")
api.act(5, "pin")
api.set_due_date(4, (date.today() + timedelta(days=1)).isoformat())
state = dict(DEFAULTS, registered=DEFAULTS["hotkey"], autostart=False, error="")
actions = []
guards = []
sizes = []
errors = []


def bridge(k, args):
    if k == "desktop_state":
        return state.copy()
    if k == "desktop_guard":
        guards.append(args)
        return
    if k == "desktop_resize":
        sizes.append(args)
        return
    if k == "desktop_finish":
        actions.append((args[0], api.get_view()["items"][0]))
        return
    if k == "desktop_option":
        name, v = args
        if v == "Ctrl+Alt+N":
            return dict(state, error="快捷键已被其他程序占用或系统保留，请换一组")
        state[name] = v
        return state.copy()
    if k == "toggle_on_top":
        state["on_top"] = not state["on_top"]
        return state["on_top"]
    try:
        return getattr(api, k)(*args)
    except Exception as e:
        errors.append((k, str(e)))
        raise


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("MEMOFLOW_TEST_CHROMIUM"))
    page = b.new_page(
        viewport={"width": 396, "height": 652}, device_scale_factor=1.5, locale="zh-CN"
    )
    page.set_default_timeout(5000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.expose_function("callBridge", bridge)
    page.add_init_script(
        "window.pywebview={api:new Proxy({},{get:(obj,k)=>(...args)=>window.callBridge(k,args)})}"
    )
    page.goto((root / "index.html").as_uri() + "#light")
    wait = page.wait_for_timeout
    loc = page.locator
    ev = page.evaluate
    key = page.keyboard.press
    mouse = page.mouse

    def click(sel):
        loc(sel).first.click()
        wait(140)

    def shot(s):
        if target := os.environ.get("MEMOFLOW_TEST_SHOTS"):
            wait(260)
            page.screenshot(path=str(Path(target) / (s + ".png")))

    def summon(action="quick"):
        ev(f"window.memoDesktop('{action}')")
        wait(230)
        assert ev(
            "document.activeElement.id==='quick-input' && !document.querySelector('#quick-input').disabled"
        ), errors

    wait(450)
    loc("#quick-input:enabled").wait_for()
    shot("home")
    click("#data-menu")
    shot("menu")
    click("#desktop-open")
    click("[data-setting=edge_hide]")
    assert guards[-1][1] and state["edge_hide"]
    shot("settings")
    loc("#key-choice").select_option("Ctrl+Alt+N")
    wait(80)
    assert "占用" in loc("#desktop-error").inner_text() and state["hotkey"] == "Ctrl+Alt+M"
    loc("#key-choice").select_option("custom")
    key("Control+Shift+K")
    click("#apply-key")
    assert state["hotkey"] == "Ctrl+Shift+K", state
    loc("#key-choice").select_option("")
    wait(100)
    assert not state["hotkey"]
    click("#desktop-close")
    assert not guards[-1][1], guards
    print("PASS switches/guard/shortcut rollback, custom and disable")
    click("#window-pin")
    assert state["on_top"]
    mouse.move(391, 648)
    mouse.down()
    mouse.move(357, 610, steps=6)
    mouse.up()
    wait(100)
    assert sizes and sizes[-1] == [543, 921], sizes
    print("PASS resize and pin")
    click(".card .content")
    click(".title-input")
    key("End")
    key("Space")
    page.keyboard.insert_text("初稿")
    assert loc("details[open]").count() == 1
    click(".editor")
    key("End")
    page.keyboard.insert_text("保留草稿")
    assert guards[-1][1]
    click("#window-close")
    wait(100)
    assert (
        actions[-1][0] == "close"
        and actions[-1][1]["note"].endswith("保留草稿")
        and actions[-1][1]["content"].endswith(" 初稿")
    ), actions
    print("PASS title/space/note committed to SQLite before close")
    page.reload()
    wait(400)
    key("Control+f")
    wait(100)
    page.keyboard.insert_text("保留草稿")
    wait(350)
    assert (
        guards[-1][1] and loc("#query").is_visible() and "保留草稿" in loc("#library").inner_text()
    )
    summon()
    assert not loc("#library").is_visible()
    click("#history-toggle")
    summon()
    click("#data-menu")
    click("#trash-open")
    summon()
    page.get_by_text("正事", exact=True).first.click()
    wait(150)
    summon("idea")
    assert "明信片" in loc(".content").first.text_content()
    print("PASS quick focus search/history/trash, tray idea category")
    page.keyboard.insert_text("快递")
    key("Escape")
    wait(100)
    assert len(actions) == 1 and guards[-1][1]
    click("#composer button[type=submit]")
    wait(180)
    assert api.get_view()["items"][1]["icon"] == "parcel"
    key("Escape")
    wait(150)
    assert actions[-1][0] == "hide", actions
    print("PASS Esc, suggested icon and click submit")
    field = loc(".card .content").nth(1)
    r = field.bounding_box()
    x, y = r["x"] + 20, r["y"] + 8
    mouse.move(x, y)
    mouse.down()
    wait(260)
    assert loc(".sorting").count() == 1 and guards[-1][1]
    mouse.move(x + 25, y + 93, steps=5)
    mouse.up()
    wait(360)
    assert not loc("details[open]").count() and not guards[-1][1]
    assert api.get_view()["items"][1]["content"] != "快递"
    mouse.move(x + 115, y)
    mouse.down()
    mouse.move(x - 20, y, steps=5)
    mouse.up()
    wait(240)
    assert loc(".is-revealed").count() and guards[-1][1]
    key("Escape")
    wait(300)
    assert not guards[-1][1]
    print("PASS drag/sort/swipe and edge guard")
    click("#data-menu")
    click("#quit-app")
    assert actions[-1][0] == "quit"
    assert not errors, errors
    print("PASS quit")
    page.set_viewport_size({"width": 320, "height": 420})
    page.goto(root.joinpath("index.html").as_uri() + "#dark")
    page.reload()
    loc("#quick-input:enabled").wait_for()
    click("#data-menu")
    click("#desktop-open")
    assert ev(
        "document.querySelector('#desktop-dialog').scrollWidth <= document.querySelector('#desktop-dialog').clientWidth"
    )
    key("Escape")
    wait(200)
    assert actions[-1][0] == "quit" and not errors, errors
    print("PASS minimum size and dialog Esc")
    b.close()
tmp.cleanup()
