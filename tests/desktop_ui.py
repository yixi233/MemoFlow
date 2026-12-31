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
    # 独立中文演示库。桥接函数只替代 Windows 桌面，卡片操作直达 SQLite。
    api = MemoAPI(Database(Path(tmp.name)/"today.db"))
    for cat, text, icon, offset in [
        (1,"画一组冬日明信片","pen",1),
        (2,"整理本周的会议纪要","case",0),
        (3,"去书店取预订的书","book",-2),
        (3,"预约周末的羽毛球场","calendar",1),
        (1,"试试新的咖啡配方","coffee",None),
        (2,"给项目组发一封邮件","chat",None),
        (3,"给窗台的绿植浇水","home",None),
    ]:
        uid = api.add_item(cat,text,icon)
        if offset is not None:
            api.set_due_date(uid,(date.today()+timedelta(days=offset)).isoformat())
    api.save_note(6,"附上新版本的设计稿")
    page.set_viewport_size({"width":396,"height":652})
    page.goto(root.joinpath("index.html").as_uri()+"#light")
    page.reload()
    loc("#quick-input:enabled").wait_for()
    preview = os.environ.get("MEMOFLOW_TODAY_SHOTS")
    def demo(file):
        if preview:
            Path(preview).mkdir(exist_ok=True,parents=True)
            mouse.move(1,1)
            wait(350)
            page.screenshot(path=str(Path(preview)/(file+".png")))
    def check_width():
        assert ev("""[...document.querySelectorAll('.day-tabs,.heading,#day-intro,#feed,#items,.edit-tools,.focus-head,#focus-picker,#focus-options,.candidate')].every(el=>el.scrollWidth<=el.clientWidth+1)""")
    def progress(value):
        page.wait_for_function("v=>document.querySelector('.focus-progress')?.textContent.endsWith(v)",arg=value)
    click("#today-tab")
    progress("可选 3 件")
    click(".choose-focus")
    assert guards[-1][1]
    click("#focus-query")
    page.keyboard.insert_text("明信片")
    click(".candidate")
    progress("0/1")
    assert loc(".card").count()==3
    assert loc(".tomorrow button").get_attribute("aria-expanded")=="false"
    assert loc("#day-total").inner_text()=="今日待办 3 件"
    demo("01-today-view")
    click(".tomorrow button")
    assert loc(".card").count()==4 and loc("#day-total").inner_text()=="今日待办 3 件"
    click(".tomorrow button")
    click(".choose-focus")
    demo("02-focus-picker")
    page.keyboard.insert_text("设计稿")
    click(".candidate")
    click(".choose-focus")
    page.keyboard.insert_text("咖啡")
    click(".candidate")
    progress("0/3")
    assert not loc(".choose-focus").count()
    assert not loc(".grip:visible").count()
    r=loc(".priority .content").first.bounding_box()
    x,y=r["x"]+6,r["y"]+7
    mouse.move(x,y)
    mouse.down()
    wait(280)
    assert not loc(".sorting").count()
    mouse.move(x+118,y,steps=7)
    mouse.up()
    progress("1/3")
    assert api.get_view()["categories"][0]["count"]==1
    click("#undo")
    progress("0/3")
    for n in (1,2,3):
        click(".priority .circle")
        progress(str(n)+"/3")
    assert loc(".praise").is_visible()
    assert loc("#day-total").inner_text()=="今日待办 2 件"
    assert loc(".focus-finished").count()==3
    demo("03-focus-complete")
    click(".remove-finished")
    progress("2/2")
    click(".card .content")
    click(".card .focus-action")
    progress("2/3")
    click(".priority .focus-action")
    progress("2/2")
    summon()
    assert not loc("#day-intro").is_visible()
    click("#today-tab")
    click(".choose-focus")
    summon("idea")
    assert not loc("dialog[open]").count()
    for mode in ("dark","light"):
        page.set_viewport_size({"width":320,"height":420})
        page.goto(root.joinpath("index.html").as_uri()+"#"+mode)
        page.reload()
        loc("#quick-input:enabled").wait_for()
        click("#today-tab")
        check_width()
        click(".choose-focus")
        check_width()
        key("Escape")
        wait(160)
        assert loc("#day-intro").is_visible()
        click(".card .content")
        check_width()
        click(".collapse")
        key("Escape")
        wait(200)
        assert loc("#quick-input").is_visible()
    assert not errors,errors
    print("PASS today, picker, three focus slots, swipe, undo, progress, desktop recall, 320x420 dark/light")

    # 从其他分类的「今天」卡片移动时排除该卡原分类，避免错误使用后台选中分类。
    page.set_viewport_size({"width":396,"height":652})
    click("#today-tab")
    click('.card[data-id="2"] .more')
    click('.card[data-id="2"] [data-action=move]')
    assert not loc('#destinations [data-id="2"]').count()
    click('#destinations [data-id="1"]')
    assert loc('.card[data-id="2"] .origin').inner_text()=="闪念"
    click("#undo")
    assert loc('.card[data-id="2"] .origin').inner_text()=="正事"
    click('.card[data-id="2"] .content')
    click('.card[data-id="2"] .title-input')
    key('End')
    page.keyboard.insert_text("初稿")
    click('.card[data-id="2"] .editor')
    page.keyboard.insert_text("重点标记结论")
    click('.card[data-id="2"] .due-button')
    click('#due-presets button:nth-child(2)')
    assert not loc('.card[data-id="2"]').count()
    click('.tomorrow button')
    assert "初稿" in loc('.card[data-id="2"] .content').inner_text()
    assert loc('.card[data-id="2"] .editor').input_value()=="重点标记结论"
    assert not loc('.card[data-id="2"] details[open]').count()
    click('#memo-tab')
    click('.chip[data-id="3"]')
    click('.card[data-id="7"] .content')
    click('.card[data-id="7"] .focus-action')
    click('#today-tab')
    progress("2/3")
    # 推进浏览器和后端各自的本地日历，模拟窗口在午夜后重新获取焦点。
    from unittest.mock import patch
    with patch("backend.focus.local_day",return_value=date.today()+timedelta(days=1)):
        ev("""() => {
          const OriginalDate=Date;
          window.Date=class extends OriginalDate {
            constructor(...args){super(...args); if(!args.length) this.setDate(this.getDate()+1);}
          };
          window.dispatchEvent(new Event('focus'));
        }""")
        progress("可选 3 件")
        assert not loc(".priority").count()
        assert loc(".day-group.due small").inner_text()=="2"
        assert loc("#day-total").inner_text()=="今日待办 3 件"
    print("PASS today move + undo, title + note + regroup, category focus, midnight")

    b.close()
tmp.cleanup()
