"""可选的 Chromium 集成测试。SQLite 和应用页面真实运行，桌面系统调用以测试替身替代。"""

import base64
import json
import os
from urllib.parse import quote
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.db import Database
from backend.api import MemoAPI
from backend.desktop import DEFAULTS
from backend.preferences import window_color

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
previews = []
has_desktop = True
sizes = []
heights = []
mini_previews = []
errors = []


def bridge(k, args):
    if k == "mini_height":
        heights.append(args)
        return
    if k == "preview_mini":
        mini_previews.append(args[0])
        return
    if k == "preview_opacity":
        previews.append(args[0])
        return args[0]
    if k == "desktop_state":
        return state.copy() if has_desktop else None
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
        if name == "hotkey":
            state["registered"] = v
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
    # 不派发 pointerup，模拟原生移动循环吞掉抬起事件。
    def pointer(selector, event, buttons):
        loc(selector).dispatch_event(event, {"buttons": buttons, "pointerId": 7, "isPrimary": True})
        wait(80)

    pointer(".pywebview-drag-region .logo", "pointerdown", 1)
    assert not guards[-1][1], "标题栏拖动应交给 WinForms 保护"
    for selector, event in [("#composer", "pointermove"), ("html", "pointerleave")]:
        pointer("#composer", "pointerdown", 1)
        assert guards[-1][1]
        pointer(selector, event, 1)
        assert guards[-1][1], "按住鼠标时不能提前解锁"
        pointer(selector, event, 0)
        assert not guards[-1][1], "缺少 pointerup 后应自愈"
    loc("#quick-input").fill("未提交")
    pointer("#composer", "pointerdown", 1)
    pointer("html", "pointerleave", 0)
    assert guards[-1][1], "自愈不能清除输入保护"
    loc("#quick-input").fill("")
    wait(100)
    assert not guards[-1][1]
    print("PASS native drag region, lost pointerup, recovery on move/leave and draft protection")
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

    # v0.7.1 · 在新的真实 SQLite 库中复跑，不复用上面的模拟跨日时钟。
    api = MemoAPI(Database(Path(tmp.name) / "natural.db"))
    today = date.today()
    def iso(delta):
        return (today + timedelta(days=delta)).isoformat()

    for cat, title, icon, days in [
        (1, "整理年度阅读笔记", "book", None),
        (1, "试试柚子手冲咖啡", "coffee", None),
        (1, "拍一组冬日街景", "photo", None),
        (1, "记录新年的三个愿望", "star", None),
        (2, "整理实验结果图", "photo", None),
        (2, "给导师回复邮件", "chat", None),
        (2, "提交本周进展报告", "pen", 0),
        (3, "去花店买一束郁金香", "cart", None),
    ]:
        api.add_item(cat, title, icon, None if days is None else iso(days))
    def load_memo(mode="light"):
        page.goto(root.joinpath("index.html").as_uri() + "#" + mode)
        page.reload()
        loc("#quick-input:enabled").wait_for()
        assert ev("document.documentElement.dataset.appearance") == mode

    load_memo()
    field = loc("#quick-input")
    bar = loc("#natural-preview")
    cat_hint, date_hint = "[data-ignore=category]", "[data-ignore=date]"
    preview = os.environ.get("MEMOFLOW_NATURAL_SHOTS")
    def submit(cat, title, icon="", due=None, button=False):
        count = api.get_view()["categories"]
        expected = next(c["count"] for c in count if c["id"] == cat) + 1
        if button:
            click("#composer button[type=submit]")
        else:
            field.press("Enter")
        page.wait_for_function("() => !document.querySelector('#quick-input').value")
        badge = '.chip[data-id="' + str(cat) + '"] b'
        page.wait_for_function("([s,n])=>document.querySelector(s)?.textContent===String(n)",
                               arg=[badge, expected])
        row = api.get_view(cat)["items"][0]
        assert (row["content"], row["icon"], row["due_date"]) == (title, icon, due), row
        assert bar.is_hidden()
        return row["id"]

    assert bar.is_hidden()
    top = loc("#feed").bounding_box()["y"]
    field.fill("牛奶")
    assert bar.is_hidden() and loc("#feed").bounding_box()["y"] == top
    assert loc("#pick.suggested").count() and "采购" in loc("#pick").get_attribute("title")
    field.fill("#正事 明天修改代码")
    assert loc(cat_hint).inner_text() == "分类：正事"
    assert "明天截止" in loc(date_hint).inner_text()
    assert "代码" in loc("#pick.suggested").get_attribute("title")
    demo("01-natural-preview")
    tomorrow_id = submit(2, "修改代码", "code", iso(1))
    assert loc(".chip[aria-pressed=true]").get_attribute("data-id") == "1"
    assert loc("#toast").inner_text() == "已记入「正事」 · 明天截止"
    click('.chip[data-id="2"]')
    card = '.card[data-id="' + str(tomorrow_id) + '"]'
    assert loc(card + " .due-badge").inner_text() == "明天截止"
    assert loc(card).get_attribute("data-icon") == "code"
    demo("02-natural-result")
    field.fill("今天提交文档")
    today_id = submit(2, "提交文档", "pen", iso(0), True)
    click("#today-tab")
    assert loc('.day-group.due ~ .card[data-id="' + str(today_id) + '"]').count()
    assert loc(".tomorrow button").get_attribute("aria-expanded") == "false"
    assert not loc(card).count()
    click(".tomorrow button")
    assert loc(".tomorrow ~ " + card).count() == 1
    summon()
    field.fill("明天取快递")
    submit(2, "取快递", "parcel", iso(1))
    field.fill("周五之前交论文")
    submit(2, "交论文", "pen", iso((4-today.weekday()) % 7))
    field.fill("3天后买车票")
    submit(2, "买车票", "trip", iso(3))
    field.fill("#生活 买牛奶")
    submit(3, "买牛奶", "cart")
    field.fill("下周一给导师发邮件")
    submit(2, "给导师发邮件", "chat", iso(7-today.weekday()))
    print("PASS six capture examples, atomic due, badge, toast, today and tomorrow")

    field.fill("#生活 明天取快递")
    click(date_hint)
    assert field.input_value() == "#生活 明天取快递" and loc(cat_hint).is_visible()
    field.fill("#生活 明天取两个快递")
    assert loc(date_hint).is_hidden()
    submit(3, "明天取两个快递", "parcel")
    field.fill("#生活 明天买牛奶")
    click(cat_hint)
    assert loc(date_hint).is_visible() and loc(cat_hint).is_hidden()
    field.fill("#闪念 后天买牛奶")
    submit(2, "#闪念 买牛奶", "cart", iso(2))
    field.fill("《明天之后》观影笔记 #生活")
    click(date_hint)
    click(cat_hint)
    submit(2, "《明天之后》观影笔记 #生活")
    field.fill("准备周五之前要交的论文")
    submit(2, "准备周五之前要交的论文", "pen", iso((4-today.weekday()) % 7))
    field.fill("明天")
    submit(2, "明天", "", iso(1))
    for raw in ("#不存在的分类 记录", "#123", "#TODO", "#C++", "随记 #生活 电影"):
        field.fill(raw)
        assert bar.is_hidden()
        submit(2, raw)
    before = api.get_view()["categories"]
    field.fill("#生活 ")
    field.press("Enter")
    click("#composer button[type=submit]")
    assert api.get_view()["categories"] == before and field.input_value() == "#生活 "
    click(cat_hint)
    field.fill("")
    field.fill("取快递 明天前 #生活")
    click(date_hint)
    field.fill("")
    field.fill("取快递 明天前 #生活")
    assert loc(cat_hint).is_visible() and loc(date_hint).is_visible()
    submit(3, "取快递", "parcel", iso(1))
    print("PASS independent ignores, raw tags, empty title, middle date, reset on clear/submit")

    # 候选期间的 input 和表单默认提交，均不得提前解析或入库。
    field.fill("")
    ev("""() => {
      const f = document.querySelector('#quick-input');
      f.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
    }""")
    wait(100)
    assert guards[-1][1]
    before = api.get_view()["categories"]
    ev("""() => {
      const f = document.querySelector('#quick-input');
      f.value='明天取快递';
      f.dispatchEvent(new InputEvent('input',{isComposing:true,bubbles:true}));
      f.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}));
      f.form.requestSubmit();
    }""")
    wait(120)
    assert bar.is_hidden() and api.get_view()["categories"] == before
    ev("document.querySelector('#quick-input').dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}))")
    assert loc(date_hint).is_visible()
    ev("document.querySelector('#quick-input').blur()")
    wait(120)
    assert guards[-1][1]
    click("#pick")
    assert loc("#scenes .choices").count() == 4 and loc("#scenes button").count() == 20
    click('#scenes button[data-icon="gift"]')
    field.fill("明天买车票")
    submit(2, "买车票", "gift", iso(1))
    field.fill("明天取快递")
    click("#pick")
    click("#clear-icon")
    assert not loc("#pick.suggested").count()
    submit(2, "取快递", "", iso(1))
    field.fill("明天取快递")
    assert loc("#pick.suggested").count()
    click("#today-tab")
    assert bar.is_hidden()
    summon()
    assert bar.is_visible()
    print("PASS composition, unfocused draft guard, picker, opt-out, quick summon")

    # 固定本地日历日，避免测试只在某个星期或年份通过。
    samples = [
        ("今天",0), ("明天前",1), ("后天",2), ("大后天",3), ("3 天后",3),
        ("365天后",365), ("本周一",-3), ("这周三",-1), ("周四",0), ("周一",4),
        ("星期三",6), ("周五之前",1), ("周五前",1), ("下周一截止",4),
        ("周日",3), ("周天",3), ("星期天",3), ("下星期日",10), ("下周天",10),
        ("12月31日",0), ("1月1号",1), ("1月15日",15), ("3月8号",67),
    ] + [(n+"天后",i) for i,n in enumerate("一二三四五六七",1)]
    for word, days in samples:
        expected = (date(2026,12,31) + timedelta(days=days)).isoformat()
        for raw in (word+"任务", "任务 "+word):
            result = ev("s=>Natural.parse(s,[],{},new Date(2026,11,31,23,59))",raw)
            assert result["due"]["iso"] == expected and result["title"] == "任务", (word,result)
    for word in ("0天后", "366天后", "10001天后", "十三天后", "八天后", "-1天后",
                 "1.5天后", "2月30日", "13月1日", "0月1号", "4月31号", "2月29日", "#明天"):
        result = ev("s=>Natural.parse(s,[],{},new Date(2026,0,1))",word+" 任务")
        assert not result["due"] and result["title"] == word+" 任务", result
    assert ev("Natural.parse('2月29日测试',[],{},new Date(2027,11,31)).due.iso") == "2028-02-29"
    assert ev("Natural.parse('周日休息',[],{},new Date(2027,0,3)).due.iso") == "2027-01-03"
    assert ev("Natural.parse('下周一出发',[],{},new Date(2027,0,3)).due.iso") == "2027-01-04"
    for icon, words in {
        "pen":"论文 文档 报告 周报 纪要 PPT ppt 方案 写作 会议纪要",
        "chat":"邮件 发信 email EMAIL 导师 回电 联系 回复",
        "cart":"牛奶 买菜 超市 采购 购物",
        "receipt":"话费 水电 房租 账单 报销 缴费 还款",
        "code":"代码", "trip":"买车票", "parcel":"取快递",
    }.items():
        for word in words.split():
            assert ev("s=>Icons.suggest(s)",word) == icon,word
    print("PASS local date matrix, Monday weeks, rollover, leap day, rejected numbers and keywords")

    for name in ("闪念", "生活", "正事", "以后再说"):
        draft = ev("name=>Natural.parse('#'+name+' 写周报',[{name}])",name)
        assert draft["category"]["name"] == name and draft["title"] == "写周报"
    assert ev("Natural.parse('9'.repeat(50000)+'天后出行',[]).due") is None
    assert ev("Natural.parse('明天前往车站',[]).title") == "前往车站"
    custom = api.add_category("Lab Notes")
    long_name = "研究生申请材料与项目会议记录"
    api.add_category(long_name, "pen", "mint")
    load_memo()
    field.fill("明天写周报 #lAb nOtEs")
    submit(custom, "写周报", "pen", iso(1))
    for mode in ("dark","light"):
        page.set_viewport_size({"width":320,"height":420})
        load_memo(mode)
        for label in ("生活",long_name):
            field.fill("#"+label+" 下星期日给导师发邮件")
            assert loc(cat_hint).is_visible() and loc(date_hint).is_visible()
            assert ev("""() => {
              const bar=document.querySelector('#natural-preview'), feed=document.querySelector('#feed');
              const rect=bar.getBoundingClientRect();
              return [bar,feed,document.querySelector('#composer'),document.documentElement]
                .every(el=>el.scrollWidth<=el.clientWidth+1) &&
                rect.bottom<=feed.getBoundingClientRect().top && feed.clientHeight>100 &&
                [...bar.querySelectorAll('button')].every(btn=>{
                  const r=btn.getBoundingClientRect();
                  return r.left>=rect.left-1 && r.right<=rect.right+1 && r.width>35;
                });
            }""")
        click(cat_hint)
        click(date_hint)
        assert bar.is_hidden()
    assert not errors, errors
    print("PASS custom categories, case and spaces, 320x420 dark/light and long names")


    # 用真实的首次启动逻辑生成演示数据，不继承前面的演练内容。
    from backend.onboarding import seed_starters
    from backend.exports import snapshot
    starter_db = Database(Path(tmp.name) / "first" / "memo_flow.db")
    assert seed_starters(starter_db, is_new_db=True)
    original = snapshot(starter_db)["items"]
    api = MemoAPI(starter_db)
    state.update(DEFAULTS, registered=DEFAULTS["hotkey"], autostart=False, error="")
    preview = os.environ.get("MEMOFLOW_GUIDE_SHOTS")
    page.set_viewport_size({"width":438, "height":652})
    load_memo()
    assert loc("#items .card").count() == 3
    assert "#正事 明天取快递" in field.get_attribute("placeholder")
    demo("01-starter-cards")
    click("#today-tab")
    assert loc(".day-group.due small").inner_text() == "1"
    click("#memo-tab")
    page.set_viewport_size({"width":438, "height":800})
    click("#data-menu")
    click("#guide-open")
    guide = loc("#guide-dialog")
    hotkey = loc("#guide-hotkey")
    assert guide.is_visible() and guards[-1][1] and loc(".guide-card").count() == 4
    assert hotkey.inner_text() == "Ctrl + Alt + M"
    assert ev("()=>{const b=document.querySelector('#guide-body');return b.scrollHeight<=b.clientHeight+1}")
    demo("02-guide-dialog")
    key("Escape")
    wait(140)
    assert not guide.is_visible() and not guards[-1][1]
    field.focus()
    field.dispatch_event("compositionstart")
    key("F1")
    key("Control+/")
    assert guide.is_hidden()
    field.dispatch_event("compositionend")

    def help_key(combo="F1"):
        key(combo)
        wait(180)
        assert guide.is_visible() and guards[-1][1]

    for choice, expected in [("Ctrl+Shift+Space", "Ctrl + Shift + Space"), ("", "已关闭")]:
        help_key()
        click("#guide-edit")
        assert guide.is_hidden() and loc("#desktop-dialog").is_visible()
        key("F1")
        key("Control+/")
        assert guide.is_hidden()
        loc("#key-choice").select_option(choice)
        wait(120)
        click("#desktop-close")
        help_key("Control+/")
        assert hotkey.inner_text() == expected, hotkey.inner_text()
        click("#guide-close")
    state.update(hotkey="Ctrl+Alt+M", registered="", error="注册冲突")
    help_key()
    assert "冲突" in hotkey.inner_text()
    key("Escape")
    state.update(registered=state["hotkey"], error="")
    print("PASS starter cards, Today, menu/F1/Ctrl+/, IME, Esc, guard, shortcut edit/disable/conflict")

    for idx, view in enumerate(("today-tab", "history-toggle", "search-open", "trash-open")):
        if view == "trash-open":
            click("#data-menu")
        click("#" + view)
        help_key()
        second = idx % 2
        click("[data-example]:nth-child(%d)" % (second + 1))
        assert guide.is_hidden() and loc("#app[data-view=active]:not(.today):not(.browsing)").count()
        assert field.is_visible() and ev("document.activeElement.id") == "quick-input"
        assert field.input_value() == ("周五之前交论文" if second else "#正事 明天修改代码")
        assert loc(date_hint).is_visible() and loc(cat_hint).is_visible() == (not second)
        assert ("写作" if second else "代码") in loc("#pick.suggested").get_attribute("title")
        assert snapshot(starter_db)["items"] == original
        field.fill("")
    field.fill("#生活 明天买牛奶")
    click(date_hint)
    help_key()
    click("[data-example]")
    assert loc(date_hint).is_visible()
    key("Escape")
    assert field.input_value() == "#生活 明天买牛奶" and loc(date_hint).is_hidden()
    assert "采购" in loc("#pick.suggested").get_attribute("title")
    field.fill("")
    key("Control+f")
    wait(130)
    key("Control+n")
    wait(150)
    assert ev("document.activeElement.id") == "quick-input"
    field.fill("我的草稿")
    help_key()
    click("[data-example]")
    field.press("Enter")
    page.wait_for_function("document.querySelector('#quick-input').value === '我的草稿'")
    assert api.get_view(2)["items"][0]["content"] == "修改代码"
    field.fill("")
    print("PASS four return paths, two live examples, no writes, draft/ignored token recovery, Ctrl+N")

    for mode in ("light", "dark"):
        page.set_viewport_size({"width":320, "height":420})
        load_memo(mode)
        assert field.get_attribute("placeholder") == "试试 #正事 明天取快递"
        click("#data-menu")
        click("#guide-open")
        assert guide.is_visible()
        assert ev("""() => {
          const input = document.querySelector('#quick-input');
          const ctx = document.createElement('canvas').getContext('2d');
          const style = getComputedStyle(input);
          ctx.font = style.fontSize + ' ' + style.fontFamily;
          return ctx.measureText(input.placeholder).width <= input.clientWidth &&
            [...document.querySelectorAll('html,#quick-input,#composer,#guide-dialog,#guide-body,.guide-card,.guide-keys,.guide-examples')]
            .every(el=>el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().right<=innerWidth+1);
        }""")
        loc("#guide-edit").scroll_into_view_if_needed()
        assert loc("#guide-close").bounding_box()["y"] >= 0
        key("Escape")
        wait(120)
    assert not errors, errors
    print("PASS 320x420 light/dark guide, input, menu and shortcut scrolling")

    # 0.8.0 清单使用隔离库，主视图和今天共享实际 SQLite 数据。
    from backend.exports import snapshot
    step_db = Database(Path(tmp.name)/"steps.db")
    api = MemoAPI(step_db)
    state.update(DEFAULTS, registered=DEFAULTS["hotkey"], autostart=False, error="")
    preview = os.environ.get("MEMOFLOW_STEPS_SHOTS")
    api.add_item(1,"周末去公园拍照","photo")
    api.add_item(1,"整理本周读书笔记","book")
    parent = api.add_item(1,"准备博士面试","case",date.today().isoformat())
    api.save_note(parent,"演讲控制在 15 分钟内，给提问留出时间。")
    page.set_viewport_size({"width":420,"height":738})
    load_memo()
    card = '.card[data-id="' + str(parent) + '"]'
    def part(selector):
        return loc(card + " " + selector).first

    def step_data():
        return next(r for r in api.get_view()["items"] if r["id"] == parent)["steps"]

    def fraction(value):
        page.wait_for_function("""([card,value])=>{
            const root=document.querySelector(card), progress=root.querySelector('progress');
            return root.querySelector('.step-badge b').textContent===value &&
              progress && progress.value+'/'+progress.max===value;
        }""",arg=[card,value])

    def tick(index):
        loc(card+" .step-check").nth(index).click()
        wait(120)

    assert not part(".step-badge").is_visible() and not loc(".checklist").count()
    click(card+" summary")
    assert not part(".checklist").is_visible()
    click(card+" .steps-open")
    new_step = part(".step-new")
    assert new_step.evaluate("(el)=>document.activeElement===el") and guards[-1][1]
    assert part(".step-progress").is_hidden()
    texts = ["整理研究经历与项目亮点","精简演示文稿","准备常见问题的回答","计时演练一遍"]
    new_step.fill(texts[0])
    new_step.dispatch_event("compositionstart")
    key("Enter")
    new_step.dispatch_event("compositionend")
    assert not step_data()
    for text in texts[:3]:
        new_step.fill(text)
        key("Enter")
    fraction("0/3")
    assert new_step.evaluate("(el)=>document.activeElement===el")
    tick(0)
    tick(1)
    fraction("2/3")
    new_step.fill(texts[-1])
    key("Enter")
    tick(2)
    fraction("3/4")
    assert [s["text"] for s in step_data()] == texts
    ev("document.activeElement.blur();document.querySelector('#feed').scrollTop=0")
    demo("01-checklist-expanded")
    click(card+" .collapse")
    assert part(".step-badge").is_visible() and part(".step-badge").inner_text()=="3/4"
    demo("02-checklist-collapsed")
    click(card+" summary")
    tick(3)
    fraction("4/4")
    assert part(".step-prompt").is_visible() and not loc("dialog[open]").count()
    ev("document.activeElement.blur();document.querySelector('#feed').scrollTop=0")
    demo("03-checklist-complete-prompt")
    click(card+" .step-stay")
    assert part(".step-prompt").is_hidden()
    tick(3)
    tick(3)
    assert part(".step-prompt").is_visible()
    tick(3)
    assert part(".step-prompt").is_hidden()
    print("PASS checklist opt-in, add/IME, 0/3 to 2/3, badge, progress, prompt dismissal and uncheck")

    def editor(n=0):
        return loc(card+" .step-text").nth(n)

    editor().fill("取消这次改写")
    wait(90)
    assert guards[-1][1]
    key("Escape")
    assert editor().input_value() == texts[0] and part(".checklist").is_visible()
    editor().fill("   ")
    key("Enter")
    wait(100)
    assert editor().input_value()==texts[0] and "不能为空" in loc("#toast").inner_text()
    editor().fill("准备中文自我介绍")
    editor().dispatch_event("compositionstart")
    key("Enter")
    assert step_data()[0]["text"] == texts[0] and editor().evaluate("el=>el===document.activeElement")
    assert editor().input_value()=="准备中文自我介绍"
    editor().dispatch_event("compositionend")
    editor().fill("修改项目介绍")
    key("Enter")
    wait(130)
    assert step_data()[0]["text"] == "修改项目介绍"
    editor().fill("收起时保存")
    part(".meta").click()
    wait(200)
    assert part(".checklist").is_hidden() and step_data()[0]["text"] == "收起时保存"
    click(card+" summary")
    for action in ("close","hide","quit"):
        editor().fill("退出前保存 "+action)
        if action=="close":
            click("#window-close")
        else:
            ev("window.memoDesktop('"+action+"')")
        wait(180)
        assert actions[-1][0]==action and actions[-1][1]["steps"][0]["text"]=="退出前保存 "+action
    new_step.fill("临时文字")
    action_count = len(actions)
    key("Escape")
    key("Escape")
    assert not new_step.input_value() and len(actions)==action_count and part(".checklist").is_visible()
    print("PASS step editing, Escape, IME, blanks, collapse and close/hide/quit commit")

    handles=loc(card+" .step-grip")
    def drag_step(cancel=None):
        start=handles.nth(0).bounding_box()
        end=handles.nth(2).bounding_box()
        mouse.move(start["x"]+9,start["y"]+12)
        mouse.down()
        mouse.move(end["x"]+9,end["y"]+20,steps=9)
        wait(120)
        assert guards[-1][1] and part(".step-dragging").is_visible()
        assert not loc(".reordering,.is-revealed,.is-dragging").count()
        if cancel=="Escape":
            key("Escape")
        elif cancel=="blur":
            ev("window.dispatchEvent(new Event('blur'))")
        mouse.up()
        wait(180)
        assert not loc(".step-dragging").count() and part(".checklist").is_visible()
    before=step_data()
    drag_step("Escape")
    drag_step("blur")
    assert step_data()==before
    drag_step()
    assert [s["id"] for s in step_data()]==[before[n]["id"] for n in (1,2,0,3)]
    handles.nth(2).focus()
    key("Alt+ArrowUp")
    wait(150)
    assert step_data()[1]==before[0]
    key("Alt+ArrowDown")
    wait(150)
    assert step_data()[2]==before[0]
    assert not guards[-1][1]
    print("PASS pointer and keyboard step order, guard, Escape and focus loss without parent gestures")

    click(card+" .focus-action")
    click(card+" .collapse")
    click("#today-tab")
    assert part(".step-badge").inner_text()=="3/4"
    click(card+" summary")
    tick(3)
    assert part(".step-prompt").is_visible()
    new_step.fill("补充一步")
    key("Enter")
    fraction("4/5")
    assert part(".step-prompt").is_hidden()
    tick(4)
    fraction("5/5")
    click(card+" .step-complete")
    wait(360)
    assert "1/1" in loc(".focus-progress").inner_text() and loc("#undo-bar").is_visible()
    assert api.get_view()["categories"][0]["count"]==2
    click("#undo")
    wait(160)
    assert "0/1" in loc(".focus-progress").inner_text() and part(".checklist").is_visible()
    assert api.get_view()["categories"][0]["count"]==3
    fraction("5/5")
    assert part(".step-prompt").is_hidden()
    tick(4)
    tick(4)
    click(card+" .step-complete")
    wait(380)
    click("#history-toggle")
    click(card+" summary")
    fraction("5/5")
    assert loc(card+" .step-check:disabled").count()==5
    assert loc(card+" .step-text[readonly]").count()==5
    assert not loc(card+" :is(.step-new,.step-grip,.step-delete,.steps-open,.step-prompt)").count()
    click(card+" .restore")
    wait(220)
    click("#memo-tab")
    if not part(".checklist").is_visible():
        click(card+" summary")
    assert not part(".step-check").is_disabled()
    print("PASS Today badge, focus completion, inline confirm, undo, archive read-only and restore")

    click(card+" .collapse")
    click(card+" .more")
    click(card+' [data-action="delete"]')
    wait(300)
    click("#data-menu")
    click("#trash-open")
    click(".trash-note summary")
    assert loc(".trash-step").count()==5 and loc(".trash-step").first.is_visible()
    click(".recover")
    wait(220)
    if loc("#app.browsing").count():
        key("Escape")
        wait(150)
    assert len(step_data())==5
    print("PASS trash preview, recovery and preserved step order")

    def step_width():
        overflow = ev("""() => [...document.querySelectorAll(
            'html,#feed,#items,.face,.edit-tools,.step-badge,.checklist,.step-row,.step-add,.step-prompt,.step-text,.meta'
          )].filter(el=>el.clientWidth && (el.scrollWidth>el.clientWidth+1 ||
            el.getBoundingClientRect().right>innerWidth+1 || el.getBoundingClientRect().left < -1))
          .map(el=>[el.className,el.clientWidth,el.scrollWidth])""")
        assert not overflow,overflow
    for theme in ("light","dark"):
        page.set_viewport_size({"width":320,"height":420})
        load_memo(theme)
        step_width()
        click(card+" summary")
        step_width()
        tick(0)
        tick(0)
        assert part(".step-prompt").is_visible()
        step_width()
        click(card+" .step-stay")
        click(card+" .collapse")
        click("#today-tab")
        step_width()
        click(card+" summary")
        step_width()
    print("PASS checklist 320x420 light and dark, category/Today, expanded/collapsed and prompt")
    for remaining in reversed(range(5)):
        row=part(".step-row")
        row.hover()
        click(card+" .step-delete")
        assert len(step_data()) == remaining
        if remaining==1:
            assert part(".step-grip").is_hidden()
    assert part(".checklist").is_hidden() and part(".step-badge").is_hidden()
    click(card+" .collapse")
    assert part(".step-badge").is_hidden()
    assert not errors, errors
    print("PASS delete through last step and return to ordinary card")

    for n in range(49):
        api.add_step(parent, "长步骤"*18 if not n else "步骤 "+str(n))
    load_memo("dark")
    click(card+" summary")
    fraction("0/49")
    step_width()
    new_step.fill("第 50 步")
    key("Enter")
    new_step.fill("第 51 步")
    key("Enter")
    fraction("0/50")
    assert "50" in loc("#toast").inner_text() and new_step.input_value()=="第 51 步"
    assert len(step_data())==50
    step_width()
    assert not errors,errors
    print("PASS 50-step cap, preserved overflow input and long text at 320px")

    # 0.8.5 · 从桌面入口同样的 URL 片段冷启动，不借用上一页的 DOM 状态。
    preview = os.environ.get("MEMOFLOW_APPEARANCE_SHOTS")
    api = MemoAPI(Database(Path(tmp.name) / "looks" / "memo_flow.db"))
    api.add_item(1, "周末去湖边骑行", "trip")
    api.add_item(1, "试试新到的咖啡豆", "coffee")
    reading = api.add_item(1, "整理本周的读书笔记", "book")
    api.save_note(reading, "把喜欢的段落抄进手账")
    api.add_item(1, "去花店买一束郁金香", "cart", (date.today()+timedelta(days=1)).isoformat())
    task = api.add_item(1, "准备博士面试", "pen", date.today().isoformat())
    for text in ["整理研究经历", "精简演示文稿", "计时演练"]:
        api.add_step(task,text)
    for step in api.get_view()["items"][0]["steps"][:2]:
        api.toggle_step(task,step["id"])
    api.add_item(2,"提交项目周报","case")
    api.add_item(2,"给导师回邮件","chat")
    api.add_item(3,"去超市买牛奶","cart")
    api.add_item(4,"整理旅行照片","photo")
    palettes = dict(mist="晨雾紫",jade="青屿绿",sky="晴空蓝",sunset="落日橙",
                    moonlight="月夜蓝",graphite="墨石灰")

    def cold_load():
        fragment = quote(json.dumps(api.get_appearance(), separators=(",",":")))
        page.goto("about:blank")
        page.goto((root/"index.html").as_uri()+"#"+fragment)
        loc("#mini" if state["mini_mode"] else "#quick-input:enabled").wait_for()
        wait(260)
        assert ev("document.documentElement.dataset.palette")==api.get_appearance()["palette"]

    def settings():
        click("#data-menu")
        click("#appearance-open")
        assert loc("#appearance-dialog").is_visible() and (not has_desktop or guards[-1][1])

    def track_colors():
        return ev("""() => ['day-sky','night-sky','switch-dusk'].map(id=>
          [...document.querySelectorAll('#theme-toggle #'+id+' stop')].map(s=>getComputedStyle(s).stopColor).join('/'))""")

    def fits(selector):
        bad = ev("""s=>[...document.querySelectorAll(s)].filter(el=>el.scrollWidth>el.clientWidth+1)
            .map(el=>[el.id||el.className,el.scrollWidth,el.clientWidth])""",selector)
        assert not bad,bad

    page.set_viewport_size({"width":420,"height":700})
    api.set_theme("light")
    cold_load()
    card_height = loc("#items .card").first.bounding_box()["height"]
    settings()
    assert loc("#palette-options button").count()==6 and loc("#opacity-note").is_hidden()
    assert loc(".appearance-body").evaluate("e=>e.scrollHeight===e.clientHeight")
    demo("01-appearance-dialog")
    tracks = {}
    for mode in ["dark","light"]:
        assert not loc("#modes,#appearance-modes,[data-mode]").count()
        key("Escape")
        click("#theme-toggle")
        wait(430)
        assert api.get_appearance()["theme"]==mode
        settings()
        for palette in palettes:
            click("[data-swatch="+palette+"]")
            assert ev("document.documentElement.dataset.palette")==palette
            colors = track_colors()
            assert len(set(colors))==3 and "rgb(0, 0, 0)" not in str(colors)
            assert tracks.setdefault(palette,colors)==colors
            assert ev("""[...document.querySelectorAll('.landscape [data-scene]')]
                .filter(el=>getComputedStyle(el).display!=='none').map(el=>el.dataset.scene)""")==[palette]
            assert ev("getComputedStyle(document.querySelector('.landscape')).pointerEvents")== "none"
            assert api.get_appearance()["palette"]==palette
            assert ev("getComputedStyle(document.documentElement).getPropertyValue('--base').trim().toUpperCase()")==window_color(mode,palette)
    assert all(len({colors[i] for colors in tracks.values()})==6 for i in range(3))
    key("Escape")
    api.set_theme("system")
    cold_load()
    page.emulate_media(color_scheme="dark")
    wait(270)
    assert ev("document.documentElement.dataset.appearance")=="dark"
    assert api.get_appearance()["theme"]=="system"
    page.emulate_media(color_scheme="light")
    wait(270)
    assert ev("document.documentElement.dataset.appearance")=="light"
    if not loc("#data-panel").is_visible():
        click("#data-menu")
    click("#appearance-open")
    assert guards[-1][1]
    print("PASS six SVG landscapes in both modes, dialog guard, removed mode controls and legacy OS updates")

    slider = loc("#opacity-range")
    slider.evaluate("e=>{for(const n of [88,80,78]){e.value=n;e.dispatchEvent(new Event('input'))}}")
    wait(110)
    assert previews[-1]==78 and api.get_appearance()["opacity"]==100
    assert loc("#opacity-value").inner_text()=="78%"
    slider.dispatch_event("change")
    wait(150)
    assert api.get_appearance()["opacity"]==78
    slider.focus()
    key("ArrowRight")
    wait(140)
    assert api.get_appearance()["opacity"]==79
    click("[data-swatch=jade]")
    click("#appearance-dialog [data-density=compact]")
    sizes_px = []
    for size in ["small","standard","large"]:
        click("#appearance-dialog [data-font-size="+size+"]")
        sizes_px.append(loc("#items .content").first.evaluate("e=>parseFloat(getComputedStyle(e).fontSize)"))
    assert sizes_px[0]<sizes_px[1]<sizes_px[2],sizes_px
    for pref in ["show_landscape","show_time","show_gestures","animations"]:
        click("[data-pref="+pref+"]")
    assert guards[-1][2] and ev("Appearance.reduced()")
    click("#appearance-close")
    page.reload()
    loc("#quick-input:enabled").wait_for()
    assert ev("document.documentElement.dataset.palette")=="jade"
    assert loc("#items .card").first.bounding_box()["height"]<card_height
    assert loc(".landscape").is_hidden() and loc("#items time:visible").count()==0
    assert loc(".due-badge:visible").count()==2 and loc(".step-badge:visible b").inner_text()=="2/3"
    assert loc(".has-note:visible").count()==1 and loc("#gesture-hint").is_hidden()
    assert ev("Appearance.reduced() && getComputedStyle(document.querySelector('.face')).transitionDuration==='0s'")
    click("#items .circle")
    loc("#undo").wait_for()
    click("#undo")
    page.wait_for_function("document.querySelectorAll('#items .card').length===5")
    assert loc("#gesture-hint").is_hidden()
    print("PASS opacity preview vs commit, keyboard range, compact cards, type, switches and undo")

    page.set_viewport_size({"width":320,"height":420})
    for theme in ["dark","light"]:
        click("#theme-toggle")
        assert ev("document.documentElement.dataset.appearance")==theme
        settings()
        fits("html,#app,#appearance-dialog,.appearance-body,#palette-options,.segments,.opacity-row")
        key("Escape")
        click("#items .card summary")
        fits("html,#app,#items,.face,.edit-tools,.checklist,.step-row,.categories,#feed")
        for field_class,px in [(".step-text",15),(".title-input",17),(".editor",15)]:
            assert loc(field_class).first.evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")==px
        click(".collapse")
        click("#manage-categories")
        fits("html,#categories-dialog,#new-category,#custom-categories,#category-icons,.order-caption")
        key("Escape")
    settings()
    for pref in ["show_landscape","show_time","show_gestures","animations"]:
        click("[data-pref="+pref+"]")
    page.emulate_media(reduced_motion="reduce")
    wait(100)
    assert not ev("Appearance.reduced()") and not guards[-1][2]
    page.emulate_media(reduced_motion="no-preference")
    wait(100)
    assert not ev("Appearance.reduced()")
    click("#appearance-close")
    has_desktop = False
    cold_load()
    settings()
    assert loc("#opacity-note").is_visible()
    before = len(previews)
    slider.focus()
    key("ArrowLeft")
    wait(160)
    assert len(previews)==before and api.get_appearance()["opacity"]==78
    click("#appearance-close")
    has_desktop = True
    print("PASS 320x420 large type in both modes, reduced motion and desktop-free fallback")

    api.set_appearance("density","comfortable")
    api.set_appearance("font_size","standard")
    api.set_appearance("opacity",100)
    if preview:
        # 用六张真实浏览器截屏组成一张对照图。
        page.set_viewport_size({"width":384,"height":648})
        captures = []
        for palette,label in palettes.items():
            dark = palette in ("moonlight","graphite")
            api.set_theme("dark" if dark else "light")
            api.set_appearance("palette",palette)
            cold_load()
            mouse.move(1,1)
            ev("document.activeElement.blur()")
            wait(220)
            png = base64.b64encode(page.screenshot()).decode("ascii")
            captures.append('<article><h2>'+label+' <span>'+("深色" if dark else "浅色")+
                '</span></h2><img width="384" height="648" src="data:image/png;base64,'+png+'"></article>')
        sheet = b.new_page(viewport={"width":1260,"height":1460},device_scale_factor=1.5)
        sheet.set_content("""<!doctype html><meta charset=utf-8><style>
            body{margin:0;background:#edf0f6;display:grid;grid-template-columns:repeat(3,384px);
                padding:28px 34px;gap:27px 20px;font-family:'Microsoft YaHei UI',sans-serif}
            h2{font-size:17px;color:#323955;margin:0 0 12px 5px;line-height:26px;font-weight:600}
            span{font-weight:400;font-size:13px;color:#68718b;margin-left:6px}
            img{display:block;border-radius:19px;box-shadow:0 5px 17px #25345618}
            </style>"""+"".join(captures))
        sheet.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
        sheet.screenshot(path=str(Path(preview)/"02-themes-showcase.png"))
        sheet.close()

    api.set_appearance("palette","sky")
    api.set_theme("light")
    extra = api.add_category("科研","book","mint")
    page.set_viewport_size({"width":418,"height":826})
    cold_load()
    def order(ids):
        for selector in ["#category-list .chip","#custom-categories li"]:
            assert loc(selector).evaluate_all("els=>els.map(e=>+e.dataset.id)")==ids,selector
        assert [r["id"] for r in api.get_view()["categories"]]==ids
    click("#items .card summary")
    loc(".step-new").first.fill("准备面试后的提问")
    click("#manage-categories")
    grips = loc("#custom-categories .category-grip")
    assert grips.count()==5 and loc("#custom-categories li small").count()==4
    assert loc("#custom-categories .edit-category").count()==1
    assert loc("#custom-categories [data-action=delete-category]").count()==1
    order([1,2,3,4,extra])
    grips.nth(1).focus()
    key("Alt+ArrowUp")
    wait(260)
    order([2,1,3,4,extra])
    assert grips.first.evaluate("e=>e===document.activeElement")
    key("Alt+ArrowDown")
    wait(260)
    order([1,2,3,4,extra])
    grips.nth(2).focus()
    key("Alt+ArrowUp")
    wait(260)
    order([1,3,2,4,extra])
    key("Escape")
    assert loc(".step-new").first.input_value()=="准备面试后的提问"
    click(".collapse")
    click("#manage-categories")
    def drag_category(first,last):
        a,z = [grips.nth(i).bounding_box() for i in (first,last)]
        mouse.move(a["x"]+10,a["y"]+16)
        mouse.down()
        mouse.move(z["x"]+10,z["y"]+(9 if last<first else 23),steps=10)
        wait(180)
        assert loc("#custom-categories.category-dragging .category-floating").count()==1
    drag_category(0,2)
    key("Escape")
    mouse.up()
    assert loc("#categories-dialog").is_visible()
    order([1,3,2,4,extra])
    drag_category(4,1)
    if preview:
        page.screenshot(path=str(Path(preview)/"03-category-reorder.png"))
    mouse.up()
    wait(280)
    order([1,extra,3,2,4])
    key("Escape")
    cold_load()
    click("#manage-categories")
    order([1,extra,3,2,4])
    page.set_viewport_size({"width":320,"height":420})
    fits("#categories-dialog,#custom-categories,#custom-categories li")
    click("#custom-categories .edit-category")
    assert loc("#custom-categories").is_hidden()
    click("#cancel-edit")
    assert loc("#custom-categories").is_visible()
    assert not errors,errors
    print("PASS built-in and custom category drag, Esc cancel, keyboard order, chips and reload")

    api = MemoAPI(Database(Path(tmp.name)/"mini"/"memo_flow.db"))
    state.update(DEFAULTS, registered=DEFAULTS["hotkey"], error="")
    api.set_theme("light")
    study = api.add_item(2,"整理访谈记录与研究笔记","pen")
    topic = api.add_item(1,"画出春季旅行的路线图","trip")
    book = api.add_item(1,"读完《山茶文具店》","book")
    for label in ("整理录音","标记重点","补充引用"):
        api.add_step(study,label)
    for step in api.get_view(2)["items"][0]["steps"][:2]:
        api.toggle_step(study,step["id"])
    for item in (study,topic,book):
        api.set_focus(item,True)
    api.act(topic,"complete")
    api.act(study,"pin")
    preview = os.environ.get("MEMOFLOW_MINI_SHOTS")

    def mini_shot(name):
        if preview:
            mouse.move(1,1)
            wait(300)
            page.screenshot(path=str(Path(preview)/(name+".png")))

    def fit_mini():
        wait(230)
        assert heights and heights[-1][1]==1.5
        page.set_viewport_size({"width":280,"height":min(460,max(136,heights[-1][0]))})
        wait(120)
        fits("html,#app,#mini,#mini-list,.mini-row,#mini-head,#mini-compose")

    page.set_viewport_size({"width":396,"height":652})
    cold_load()
    click("#data-menu")
    click("#desktop-open")
    mini_shot("03-mini-settings-entry")
    key("Control+m")
    assert not state["mini_mode"]
    loc("#mini-opacity").focus()
    key("ArrowLeft")
    wait(180)
    assert 84 in mini_previews and state["mini_opacity"]==84
    click("[data-setting=mini_hover_clear]")
    assert not state["mini_hover_clear"]
    click("#desktop-close")
    click("#mini-toggle")
    fit_mini()
    assert state["mini_mode"] and loc("#resize-corner").is_hidden() and loc(".titlebar").is_hidden()
    assert loc("#mini-count").inner_text()=="1/3" and loc(".mini-steps").inner_text()=="2/3"
    assert loc(".mini-check:disabled").count()==1
    mini_shot("01-mini-mode")
    loc("#mini-drag").dblclick()
    wait(230)
    assert not state["mini_mode"] and loc(".titlebar").is_visible()
    key("Control+m")
    fit_mini()
    print("PASS mini desktop settings, title button, double click, Ctrl+M, focus and steps")

    click(".mini-check")
    fit_mini()
    assert loc("#mini-count").inner_text()=="2/3" and loc("#undo-bar").is_visible()
    click("#undo")
    assert loc("#mini-count").inner_text()=="1/3"
    click(".mini-check")
    mouse.move(0,0)
    wait(8250)
    assert loc("#undo-bar").is_hidden()
    api.act(study,"restore")
    for item in (study,topic,book):
        api.set_focus(item,False)
    api.set_due_date(study,date.today().isoformat())
    api.save_title(study,"整理访谈记录与研究笔记，并把整理好的材料发给小组成员")
    key("Control+m")
    wait(220)
    key("Control+m")
    fit_mini()
    assert loc("#mini-title").inner_text()=="置顶与今日" and loc(".mini-row").count()==1
    assert loc(".mini-text").evaluate("e=>e.title===e.textContent && e.scrollWidth>e.clientWidth && getComputedStyle(e).textOverflow==='ellipsis'")
    print("PASS mini completion, shared undo, eight-second timeout, fallback and ellipsis")

    before = heights[-1][0]
    ev("window.memoDesktop('quick')")
    fit_mini()
    assert heights[-1][0]>before and ev("document.activeElement.id==='mini-input'")
    loc("#mini-input").fill("#生活 明天取快递")
    loc("#mini-input").dispatch_event("compositionstart")
    key("Enter")
    key("Control+m")
    assert state["mini_mode"] and not api.get_view(3)["items"]
    loc("#mini-input").dispatch_event("compositionend")
    key("Enter")
    wait(240)
    item = api.get_view(3)["items"][0]
    assert item["icon"]=="parcel" and item["due_date"]==(date.today()+timedelta(days=1)).isoformat()
    assert loc("#mini-title").inner_text()=="今日专注" and loc(".mini-text").inner_text()=="取快递"
    click("#mini-add")
    key("Escape")
    assert loc("#mini-input").is_hidden()
    click(".mini-text")
    assert loc(f'#items [data-id="{item["id"]}"] details[open]').count()==1
    print("PASS mini summon, IME, parsed atomic add, Escape and locate")

    api.save_title(study,"整理访谈记录与研究笔记")
    api.set_focus(study,True)
    api.set_focus(book,True)
    key("Control+m")
    fit_mini()
    click("#mini-add")
    loc("#mini-input").fill("#正事 明天提交项目周报")
    key("Enter")
    wait(200)
    assert loc("#toast").inner_text()=="已记入「正事」" and loc(".mini-row").count()==3
    for theme in ("light","dark"):
        api.set_theme(theme)
        for palette in palettes:
            api.set_appearance("palette",palette)
            cold_load()
            fit_mini()
            assert loc("#mini").is_visible()
            click("#mini-add")
            loc("#mini-input").fill("#正事 明天整理会议纪要")
            fit_mini()
            if theme=="dark" and palette=="jade":
                mini_shot("02-mini-quick-add")
    ev("window.memoDesktop('idea')")
    wait(250)
    assert not state["mini_mode"] and ev("document.activeElement.id==='quick-input'")
    for i in (item["id"], study, book):
        api.set_focus(i,False)
    for i in range(16):
        api.act(api.add_item(2,"归档第"+str(i+1)+"份纪要"),"pin")
    ev("window.memoDesktop('mini')")
    fit_mini()
    assert heights[-1][0]>460 and loc("#mini-scroll").evaluate("e=>e.scrollHeight>e.clientHeight")
    click("#mini-add")
    loc("#mini-input").fill("")
    click("#mini-drag")
    assert loc("#mini-add").is_visible()
    click("#mini-back")
    assert not state["mini_mode"]
    assert not errors,errors
    print("PASS mini full quota, startup, 12 theme variants, DPI callback and tray idea")

    reset_db = Database(Path(tmp.name)/"reset"/"memo_flow.db")
    api = MemoAPI(reset_db)
    extra = api.add_category("旅行计划","trip","mint")
    api.add_item(extra,"预订民宿")
    api.add_item(1,"整理照片")
    api.add_step(api.add_item(1,"准备行李"),"带上相机")
    api.act(api.add_item(2,"旧清单"),"delete")
    page.set_viewport_size({"width":320,"height":420})
    cold_load()
    click("#items .circle")
    loc("#undo-bar").wait_for()
    loc("#quick-input").fill("#生活 明天去公园")
    before = reset_db.path.read_bytes()
    click("#data-menu")
    click("#reset-open")
    assert loc("#import-info strong").inner_text()=="当前本地数据"
    assert loc("#import-info span").inner_text()=="5 个分类 · 4 条备忘（含最近删除 1 条）"
    assert ev("document.activeElement.value==='cancel'") and guards[-1][1]
    assert loc("#confirm-dialog .danger").inner_text()=="备份并初始化"
    fits("html,#data-panel,#confirm-dialog,#import-info")
    click("#confirm-dialog [value=cancel]")
    assert reset_db.path.read_bytes()==before and api._reset_token is None
    assert not list(reset_db.path.parent.glob("*before-reset*"))
    assert loc("#quick-input").input_value()=="#生活 明天去公园" and loc("#undo-bar").is_visible()
    print("PASS reset summary, default cancel, guard and byte-identical database")

    click("#data-menu")
    click("#trash-open")
    click("#data-menu")
    click("#reset-open")
    click("#confirm-dialog .danger")
    loc("#toast").wait_for()
    assert loc("#toast").inner_text()=="数据库已初始化，原数据库已备份"
    backup = loc("#toast").get_attribute("title")
    assert backup.startswith("memo_flow-before-reset-") and (reset_db.path.parent/backup).is_file()
    assert loc("#library").is_hidden() and loc("#undo-bar").is_hidden()
    assert loc("#category-list .chip").count()==4 and loc(".chip.idea[aria-pressed=true]").count()==1
    assert loc("#items .card").count()==3 and len(api.get_view(1)["items"])==3
    assert ev("document.activeElement.id==='quick-input'") and loc("#quick-input").input_value()==""
    fits("html,#app,#composer,#feed")
    key("Control+m")
    fit_mini()
    assert loc(".mini-row").count()==1 and "取快递" in loc(".mini-text").inner_text()
    click("#mini-back")
    page.set_viewport_size({"width":320,"height":420})
    fits("html,#app,#feed")
    assert not errors,errors
    print("PASS reset backup, fresh cards, cleared drafts and history, mini and 320x420")

    from backend.exports import snapshot
    from unittest.mock import Mock
    optional = Database(Path(tmp.name)/"optional"/"memo_flow.db")
    api = MemoAPI(optional)
    window = Mock()
    api._bind_window(window)
    api.add_item(1,"导入的备忘")
    source = optional.path.with_name("旅行计划.json")
    source.write_text(json.dumps(snapshot(optional)),encoding="utf8")
    window.create_file_dialog.return_value = (str(source),)
    api.add_item(1,"替换前的备忘")
    api.act(api.add_item(2,"待清理"),"delete")
    confirm_button = "#confirm-dialog [value=delete]"

    def choose_direct(kind, action):
        click("#data-menu")
        click("#"+kind+"-open")
        assert loc("#backup-check").is_visible() and loc("#backup-check").is_checked(), (
            kind, errors, loc("#toast").text_content(), loc("#confirm-dialog").inner_html())
        assert ev("document.activeElement.value==='cancel'")
        assert loc(confirm_button).inner_text()=="备份并"+action
        assert loc(confirm_button).get_attribute("class")==("primary" if kind=="import" else "danger")
        fits("html,#confirm-dialog,#backup-option,#confirm-message,#confirm-dialog form")
        click("#backup-option")
        assert not loc("#backup-check").is_checked()
        assert loc(confirm_button).inner_text()=="直接"+action
        assert loc(confirm_button).get_attribute("class")=="danger"
        detail = loc("#confirm-message").inner_text()
        assert "不生成本地备份" in detail and "无法撤回" in detail
        fits("html,#confirm-dialog,#backup-option,#confirm-message,#confirm-dialog form")

    for theme in ("light","dark"):
        api.set_theme(theme)
        cold_load()
        for kind, action in (("reset","初始化"),("import","恢复")):
            choose_direct(kind,action)
            key("Escape")
            wait(140)
    click("#data-menu")
    click("#trash-open")
    click("#empty-trash")
    assert loc("#backup-option").is_hidden() and "不生成" not in loc("#confirm-message").inner_text()
    click("#confirm-dialog [value=cancel]")
    click("#library-back")
    print("PASS optional backup defaults, warning, cancel, ordinary delete and narrow light/dark")

    for kind, action, expected in (("reset","初始化","数据库已初始化"),("import","恢复","已恢复 1 条备忘")):
        choose_direct(kind,action)
        click(confirm_button)
        loc("#toast").wait_for()
        assert loc("#toast").inner_text()==loc("#toast").get_attribute("title")==expected
        assert not list(optional.path.parent.glob("memo_flow-before-*.db"))
        assert loc("#items .card").count()==(3 if kind=="reset" else 1)
        choose_direct(kind,action)
        click("#backup-check")
        assert loc(confirm_button).inner_text()=="备份并"+action
        assert "无法撤回" not in loc("#confirm-message").inner_text()
        if kind=="import":
            click(confirm_button)
            loc("#toast").wait_for()
            assert loc("#toast").inner_text()=="已恢复 1 条备忘，原数据库已备份"
            assert (optional.path.parent/loc("#toast").get_attribute("title")).is_file()
        else:
            click("#confirm-dialog [value=cancel]")
    assert api.get_view(1)["items"][0]["content"]=="导入的备忘"
    assert not errors,errors
    print("PASS direct reset and import, accurate toast, no files, recheck and backed-up import")

    repeat_db = Database(Path(tmp.name)/"repeat"/"memo_flow.db")
    api = MemoAPI(repeat_db)
    state.update(DEFAULTS, registered=DEFAULTS["hotkey"], autostart=False, error="")
    api.set_theme("light")
    preview = os.environ.get("MEMOFLOW_REPEAT_SHOTS")
    today = date.today()
    def repeat_shot(name):
        if preview:
            mouse.move(1,1)
            wait(320)
            page.screenshot(path=str(Path(preview)/(name+".png")))
    def schedule_open():
        if not loc("#items details[open]").count():
            click("#items .content")
        click("#items .due-button")
        loc("#due-dialog").wait_for()
    def choose_kind(kind):
        click(f'#repeat-kinds [data-kind="{kind}"]')
    def save_rule():
        click("#repeat-panel .primary")
        loc("#due-dialog").wait_for(state="hidden")

    uid = api.add_item(1,"晨间阅读 20 分钟","book")
    page.set_viewport_size({"width":396,"height":652})
    cold_load()
    schedule_open()
    assert loc("#single-panel").is_visible() and loc("#clear-due").is_disabled()
    click("#repeat-mode")
    assert loc("#repeat-auto").is_checked()
    save_rule()
    assert loc(".repeat-badge").inner_text()=="每天" and loc(".due-badge").inner_text()=="今天截止"
    schedule_open()
    assert loc("#repeat-panel").is_visible()
    choose_kind("weekdays")
    assert loc("#repeat-auto").is_checked()
    choose_kind("weekly")
    assert not loc("#repeat-auto").is_checked()
    assert loc("#goal-less").is_disabled()
    click('#goal-presets [data-target="3"]')
    loc("#repeat-until").fill((today+timedelta(days=28)).isoformat())
    loc("#repeat-until").blur()
    assert "每周 3 次" in loc("#repeat-preview").inner_text()
    repeat_shot("01-repeat-dialog")
    save_rule()
    assert api.get_view()["items"][0]["repeat"]["target"]==3
    schedule_open()
    assert loc("#repeat-target").inner_text()=="3 次"
    click("#clear-until")
    choose_kind("monthly")
    click('#goal-presets [data-target="4"]')
    click("#goal-less")
    click("#goal-more")
    loc("#repeat-start").fill("2028-02-01")
    assert "2月29日" in loc("#repeat-preview").inner_text()
    save_rule()
    assert loc(".repeat-badge").inner_text()=="每月 0/4"
    schedule_open()
    click("#single-mode")
    click("#due-presets button:first-child")
    assert not loc(".repeat-badge").count() and loc(".due-badge").is_visible()
    schedule_open()
    click("#clear-due")
    assert loc(".due-badge").is_hidden()
    print("PASS repeat daily, weekdays, weekly and monthly goals, leap month, single and clear")

    api.set_schedule(uid,today.isoformat(),{"kind":"daily"})
    step=api.add_step(uid,"读完一章")["steps"][0]
    api.toggle_step(uid,step["id"])
    api.add_step(uid,"记下一个观点")
    walk=api.add_item(3,"午后散步","trip",today.isoformat(),repeat={"kind":"daily"})
    week=api.add_item(2,"整理本周工作笔记","pen",today.isoformat(),repeat={"kind":"weekly","target":3})
    month=api.add_item(3,"核对本月家庭账单","receipt",today.isoformat(),repeat={"kind":"monthly","target":2})
    api.add_item(1,"去花市挑一盆绿植","cart")
    cold_load()
    click("#today-tab")
    assert "0/2" in loc(".focus-progress").inner_text()
    daily_card = f'.priority[data-id="{uid}"]'
    rect=loc(daily_card+" .content").bounding_box()
    x,y=rect["x"]+6,rect["y"]+7
    mouse.move(x,y)
    mouse.down()
    mouse.move(x+118,y,steps=7)
    mouse.up()
    loc(".focus-finished").wait_for()
    click("#undo")
    click(daily_card+" .content")
    click(daily_card+" .step-check:not(:checked)")
    click(daily_card+" .step-complete")
    loc(".focus-finished").wait_for()
    click("#undo")
    assert loc(daily_card+" .step-check:checked").count()==2
    loc(daily_card+" .step-check").last.click()
    wait(240)
    cold_load()
    click("#today-tab")
    print("PASS recurring swipe, inline checklist completion and undo")
    click(f'.priority[data-id="{walk}"] .circle')
    loc(".focus-finished").wait_for()
    assert "1/2" in loc(".focus-progress").inner_text() and "已完成本次" in loc("#undo-title").inner_text()
    key("Control+m")
    fit_mini()
    assert loc("#mini-count").inner_text()=="1/2" and loc(".mini-check:disabled").count()==1
    assert loc(".mini-row .repeat-badge").count()==2
    click(".mini-check:enabled")
    assert loc("#mini-count").inner_text()=="2/2" and loc(".mini-steps").inner_text()=="0/2"
    assert api.get_view()["items"][-1]["due_date"]==(today+timedelta(days=1)).isoformat()
    click("#undo")
    assert loc(".mini-steps").inner_text()=="1/2"
    click("#mini-back")
    page.set_viewport_size({"width":396,"height":652})
    assert loc(".priority .step-badge b").inner_text()=="1/2"
    cold_load()
    click("#today-tab")
    repeat_shot("02-repeat-focus")
    assert loc(".suggestion").count()==2
    print("PASS repeat focus progress, mini check-in, steps reset and undo")

    click(".choose-focus")
    assert loc(".choice-heading").all_inner_texts()==["推荐专注","其他未完成"]
    loc("#focus-query").fill("账单")
    assert loc(".candidate").count()==1 and loc(".candidate mark").inner_text()=="账单"
    click(".candidate")
    assert loc(f'.priority[data-id="{month}"]').count()==1 and not loc(".recommendations").count()
    click(".remove-finished")
    assert loc(".suggestion").count()==1
    click(".add-suggestion")
    assert loc(f'.priority[data-id="{week}"]').count()==1
    click(f'.priority[data-id="{uid}"] .content')
    click(f'.priority[data-id="{uid}"] .focus-action')
    assert uid not in api.get_view()["focus_ids"] and loc(f'.priority[data-id="{uid}"]').count()==0
    print("PASS repeat picker groups and search highlight, quick recommendation, dismissal")

    click("#memo-tab")
    plan=api.add_item(1,"给窗台的绿植浇水","home",today.isoformat(),repeat={"kind":"weekly","target":3})
    api.act(plan,"complete")
    api.add_item(1,"整理读书摘录","pen",today.isoformat(),repeat={"kind":"monthly","target":2})
    cold_load()
    field = loc("#quick-input")
    hint = loc("#natural-preview [data-ignore=repeat]")
    field.fill("#生活 每周3次 健身")
    assert "每周 3 次 · 本周日截止" in hint.inner_text()
    assert "每周 1/3" in loc("#items").inner_text()
    repeat_shot("03-repeat-natural")
    click("#natural-preview [data-ignore=repeat]")
    assert hint.is_hidden() and loc("#natural-preview [data-ignore=category]").is_visible()
    key("Enter")
    wait(240)
    assert api.get_view(3)["items"][0]["content"]=="每周3次 健身"
    for word,title,kind in [("每天","背单词","daily"),("每周3次","健身","weekly"),("每月2次","整理房间","monthly")]:
        field.fill(word+" "+title)
        assert "重复：" in hint.inner_text()
        key("Enter")
        wait(220)
        row=api.get_view(1)["items"][0]
        assert row["content"]==title and row["repeat"]["kind"]==kind
    assert ev("Natural.parse('周末每天散步',[]).repeat") is None
    assert ev("Natural.parse('每月32号 任务',[]).repeat") is None
    assert ev("Natural.parse('写日记 每日',[]).title")=="写日记"
    for phrase,n in [("每周三次",3),("每周两次",2),("每月十次",10),("每周 2 次",2),("每月",1),("每周",1)]:
        assert ev(f"Natural.parse('{phrase} 复盘',[]).repeat.target")==n
    for phrase in ("每周8次","每月32次","每周五","每月15号","每周0次"):
        assert ev(f"Natural.parse('{phrase} 复盘',[]).repeat") is None
    for phrase in ("周五","15号"):
        assert ev(f"!!Natural.parse('{phrase} 复盘',[]).due")
    assert ev("Natural.parse('每个工作日 通勤',[],{},new Date(2027,0,2)).due.iso")=="2027-01-04"
    print("PASS repeat natural preview, ignores, title, category, dates and submission")

    for theme in ("light","dark"):
        api.set_theme(theme)
        page.set_viewport_size({"width":320,"height":420})
        cold_load()
        field.fill("#生活 每周3次 健身")
        fits("html,#app,#feed,#natural-preview,.meta")
        schedule_open()
        choose_kind("weekly")
        fits("#due-dialog,#repeat-panel,#repeat-kinds,#repeat-goal,.repeat-footer")
        choose_kind("monthly")
        click('#goal-presets [data-target="4"]')
        fits("#due-dialog,#repeat-goal,#repeat-panel")
        click("#cancel-due")
        click("#today-tab")
        fits("html,#app,.meta,.priority,.recommendations,.suggestion")
        key("Control+m")
        fit_mini()
        click("#mini-add")
        loc("#mini-input").fill("每日 散步十分钟")
        key("Enter")
        wait(250)
        assert any(r["content"]=="散步十分钟" and r["repeat"]["kind"]=="daily" for r in api.get_view()["items"])
        click("#mini-back")
    assert not errors,errors
    print("PASS repeat 320x420 and 280px light/dark, mini natural add")

    api = MemoAPI(Database(Path(tmp.name)/"until"/"memo_flow.db"))
    uid = api.add_item(1,"阅读计划","book")
    end = loc("#repeat-until")
    page.set_viewport_size({"width":320,"height":420})
    for theme in ("light","dark"):
        api.set_theme(theme)
        cold_load()
        schedule_open()
        click("#repeat-mode")
        choose_kind("monthly")
        click('#goal-presets [data-target="2"]')
        loc("#repeat-start").fill("2028-02-01")
        end.fill("2028-01-31")
        assert "不能早于" in loc("#repeat-preview").inner_text()
        assert loc("#repeat-panel .primary").is_disabled()
        fits("#due-dialog,#repeat-panel,.until-row,.repeat-footer")
        end.fill("2028-02-29")
        assert "本周期截止 · 2月29日" in loc("#repeat-preview").inner_text()
        fits("#due-dialog,#repeat-panel,.until-row,.repeat-footer")
        save_rule()
        for selector in (".repeat-badge",".due-button"):
            assert "至 2028-02-29" in loc("#items "+selector).get_attribute("title")
        schedule_open()
        assert end.input_value()=="2028-02-29"
        click("#clear-until")
        assert loc("#until-hint").is_visible()
        save_rule()
        assert "until" not in api.get_view()["items"][0]["repeat"]
        schedule_open()
        click("#clear-due")
    print("PASS repeat until validation, preview, tooltip, clear and 320x420 light/dark")

    schedule_open()
    click("#repeat-mode")
    end.fill(today.isoformat())
    save_rule()
    click("#items .circle")
    loc("#undo-bar").wait_for()
    assert "已完成全部周期" in loc("#undo-title").inner_text()
    click("#history-toggle")
    assert "阅读计划" in loc("#items").inner_text()
    click("#undo")
    assert api.get_view()["items"][0]["repeat"]["until"]==today.isoformat()
    key("Control+m")
    fit_mini()
    assert today.isoformat() in loc(".mini-row .repeat-badge").get_attribute("title")
    click(".mini-check")
    assert "已完成全部周期" in loc("#undo-title").inner_text()
    assert not api.get_view()["items"]
    click("#undo")
    assert loc(".mini-check").is_enabled()
    assert not errors,errors
    print("PASS repeat last check-in archives and undo restores in main and mini")

    click("#mini-back")
    api = MemoAPI(Database(Path(tmp.name)/"goals"/"memo_flow.db"))
    uid = api.add_item(1,"健身",repeat=dict(kind="weekly",target=3,auto_focus=True))
    page.set_viewport_size({"width":320,"height":420})
    cold_load()
    def check_goal(label):
        click("#items .circle")
        loc("#undo-bar").wait_for()
        wait(260)
        assert label in loc("#undo-title").inner_text()
    check_goal("已完成 1/3")
    assert loc("#items .repeat-badge").inner_text()=="每周 1/3"
    click("#undo")
    assert loc("#items .repeat-badge").inner_text()=="每周 0/3"
    check_goal("已完成 1/3")
    click("#today-tab")
    assert "每周 1/3" in loc(".focus-finished").inner_text()
    key("Control+m")
    fit_mini()
    assert loc(".mini-check").is_disabled() and "1/3" in loc(".mini-row").inner_text()
    click("#mini-back")
    click("#memo-tab")
    check_goal("已完成 2/3")
    check_goal("已完成本周目标")
    assert loc("#items .repeat-badge").inner_text()=="每周 0/3"
    click("#undo")
    assert loc("#items .repeat-badge").inner_text()=="每周 2/3"
    assert not errors,errors
    print("PASS weekly progress, focused mini, period advance and undo")

    patch_db = Database(Path(tmp.name)/"day-night"/"memo_flow.db")
    api = MemoAPI(patch_db)
    state.update(DEFAULTS, registered=DEFAULTS["hotkey"], error="")
    api.set_theme("light")
    api.add_item(1,"分类归属不变")
    custom = api.add_category("学习")
    page.set_viewport_size({"width":320,"height":420})
    cold_load()
    def nav_drag(start,end):
        a,z = [loc(".chip").nth(i).bounding_box() for i in (start,end)]
        mouse.move(a["x"]+a["width"]/2,a["y"]+18)
        mouse.down()
        mouse.move(z["x"]+z["width"]/2,z["y"]+18,steps=10)
        loc(".chip-insertion").wait_for()
    nav_drag(1,2)
    mouse.move(149,61)
    mouse.up()
    wait(220)
    order([1,2,3,4,custom])
    assert loc("#memo-tab").get_attribute("aria-pressed")=="true"
    nav_drag(1,2)
    key("Escape")
    mouse.up()
    order([1,2,3,4,custom])
    assert loc(".chip[aria-pressed=true]").get_attribute("data-id")=="1"
    nav_drag(1,2)
    mouse.up()
    wait(350)
    order([1,3,2,4,custom])
    assert loc(".chip[aria-pressed=true]").get_attribute("data-id")=="1"
    click("#items .more")
    click("#items [data-action=move]")
    assert loc("#destinations button").evaluate_all("els=>els.map(e=>+e.dataset.id)")==[3,2,4,custom]
    key("Escape")
    loc(".chip").last.scroll_into_view_if_needed()
    nav_drag(4,2)
    mouse.up()
    wait(350)
    order([1,3,custom,2,4])
    cold_load()
    order([1,3,custom,2,4])
    loc(".chip").nth(2).focus()
    key("Alt+ArrowLeft")
    wait(260)
    order([1,custom,3,2,4])
    click(".chip:nth-child(2)")
    assert loc(".chip[aria-pressed=true]").get_attribute("data-id")==str(custom)
    print("PASS navigation drag, cancel, active chip, move destinations, reload and keyboard")

    def check_mode(mode):
        ev("Appearance.flush()")
        page.wait_for_function("!document.documentElement.classList.contains('theme-transitioning')")
        assert api.get_appearance()["theme"]==mode
        assert ev("document.documentElement.dataset.appearance")==mode
        assert not loc("#modes,#appearance-modes,[data-mode],.theme-transitioning").count()
        assert loc(".day-night").count()==1
        assert loc("#theme-toggle").get_attribute("aria-pressed")==str(mode=="dark").lower()
    fits("html,#app,.titlebar")
    click("#theme-toggle")
    check_mode("dark")
    ev("for(let i=0;i<15;i++) document.querySelector('#theme-toggle').click()")
    check_mode("light")
    cold_load()
    check_mode("light")
    key("Control+m")
    fit_mini()
    click("#mini-head #theme-toggle")
    check_mode("dark")
    fits("#mini-head")
    click("#mini-back")
    page.set_viewport_size({"width":320,"height":420})
    page.emulate_media(reduced_motion="reduce")
    click("#theme-toggle")
    assert loc(".theme-transitioning").count()==1
    check_mode("light")
    assert ev("document.querySelector('.day-night').getAnimations({subtree:true}).length")==0
    page.emulate_media(reduced_motion="no-preference")
    assert not loc(".theme-transitioning").count()
    click("#theme-toggle")
    check_mode("dark")
    cold_load()
    check_mode("dark")
    assert not errors,errors
    print("PASS day/night rapid clicks, persistence, single entry, mini sync and reduced motion")

    # 0.9.2 · 真实拖动、切换与界面截图共用一套数据。
    api = MemoAPI(Database(Path(tmp.name)/"sky"/"memo_flow.db"))
    api.set_theme("light")
    today = date.today()
    api.add_item(1,"去河边骑一圈","trip")
    api.add_item(1,"试试新到的咖啡豆","coffee")
    api.add_item(1,"给窗台的薄荷浇水","home",repeat=dict(kind="weekly",target=2))
    book = api.add_item(1,"整理本周的读书笔记","book",today.isoformat())
    step = api.add_step(book,"摘录喜欢的段落")["steps"][0]
    api.add_step(book,"写下阅读感想")
    api.toggle_step(book,step["id"])
    api.add_item(2,"提交项目周报","case")
    api.add_item(3,"去花店买一束郁金香","cart")
    api.add_item(3,"预约周末的展览","pen")
    page.set_viewport_size({"width":416,"height":620})
    cold_load()
    def sky_shot(name):
        folder = os.environ.get("MEMOFLOW_SKY_SHOTS")
        if folder:
            page.screenshot(path=str(Path(folder)/(name+".png")))
    nav_drag(2,1)
    assert guards[-1][1]
    wait(230)
    mouse.up()
    wait(340)
    order([1,3,2,4])
    mouse.move(1,1)
    ev("document.activeElement.blur()")
    wait(200)
    sky_shot("01-day")
    box = loc("#theme-toggle").bounding_box()
    def frame():
        return ev("""() => {
            const el = s=>document.querySelector(s);
            const y = s=>el(s).getBoundingClientRect().top;
            const opacity = s=>Number(getComputedStyle(el(s)).opacity);
            return {sun:y('.orbit.sun circle'),moon:y('.orbit.moon use'),
                    smallSun:y('#theme-toggle .sun'),smallMoon:y('#theme-toggle .moon'),
                    dusk:opacity('.landscape .twilight'),stars:[...document.querySelectorAll('.constellation .star')]
                      .map(e=>Number(getComputedStyle(e).opacity)),birds:opacity('.flock')};
        }""")
    day = frame()
    assert not any(day["stars"]) and day["birds"]>.8
    ev("document.querySelector('#theme-toggle').click()")
    assert loc("html.theme-transitioning").count()==1
    assert ev("getComputedStyle(document.querySelector('.face')).transitionDuration")=="0.8s"
    wait(200)
    sinking = frame()
    assert day["sun"]+3<sinking["sun"]<day["sun"]+60 and abs(day["moon"]-sinking["moon"])<1, sinking
    assert sinking["smallSun"]>day["smallSun"]+2
    # 按真实过渡时间暂驻合成帧，避免截图编码耗时改变月牙露出高度。
    stamp = ev("""async () => {
      const sky = document.querySelector('.landscape .twilight').getAnimations()[0];
      while (sky.currentTime < 505) await new Promise(requestAnimationFrame);
      window.skyFrame = document.getAnimations().filter(a=>a.playState==='running');
      window.skyFrame.forEach(a=>a.pause());
      return sky.currentTime;
    }""")
    mid = frame()
    print("SKY",stamp,mid)
    sky_shot("02-transition-mid")
    ev("window.skyFrame.forEach(a=>a.play());delete window.skyFrame")
    check_mode("dark")
    page.wait_for_function("document.querySelector('.landscape .twilight').getAnimations().length===0")
    night = frame()
    print("NIGHT",night)
    sky_shot("03-night")
    assert 480<=stamp<=620 and mid["dusk"]>.7 and mid["birds"]<.01
    assert night["sun"]-day["sun"]>50 and night["moon"]+8<mid["moon"]<day["moon"]-5
    assert night["smallMoon"]<mid["smallMoon"]<day["smallMoon"]
    assert mid["stars"][0]>0 and mid["stars"][-1]==0
    assert all(v>.6 for v in night["stars"]) and night["birds"]==0 and night["dusk"]==0
    assert box==loc("#theme-toggle").bounding_box()
    api.set_focus(book,True)
    api.set_focus(api.get_view()["items"][1]["id"],True)
    key("Control+m")
    fit_mini()
    wait(250)
    sky_shot("04-mini-night")
    click("#mini-back")
    page.set_viewport_size({"width":416,"height":620})
    wait(210)
    ev("document.querySelector('#theme-toggle').click()")
    wait(200)
    assert frame()["moon"]>night["moon"]+3
    loc("#quick-input").fill("切换期间仍可编辑")
    assert loc("#quick-input").input_value()=="切换期间仍可编辑"
    loc("#quick-input").fill("")
    check_mode("light")
    assert abs(frame()["sun"]-day["sun"])<1
    ev("document.querySelector('#theme-toggle').click()")
    wait(525)
    before = frame()
    ev("document.querySelector('#theme-toggle').click()")
    assert abs(frame()["moon"]-before["moon"])<10
    check_mode("light")
    ev("document.querySelector('#theme-toggle').click()")
    check_mode("dark")
    for i in range(6):
        ev("document.querySelector('#theme-toggle').click()")
        wait(56)
    check_mode("dark")
    settings()
    assert not loc("[data-mode],#modes,#appearance-modes").count()
    assert loc("#palette-options button").count()==6
    key("Escape")
    assert not errors,errors
    print("PASS sky switch intermediate frame, cleanup, rapid reversal, settings and navigation guard")
    for palette in ("mist","jade","sky","sunset","moonlight","graphite"):
        api.set_appearance("palette",palette)
        cold_load()
        assert frame()["moon"]<frame()["sun"]-45
        colors = track_colors()
        key("Control+m")
        fit_mini()
        assert loc("#mini-head #theme-toggle").count()==1 and track_colors()==colors
        click("#mini-back")
        page.set_viewport_size({"width":416,"height":620})
        wait(250)
        ev("document.querySelector('#theme-toggle').click()")
        wait(250)
        page.emulate_media(reduced_motion="reduce")
        assert loc(".theme-transitioning").count()==1
        check_mode("light")
        assert frame()["sun"]<frame()["moon"]-45 and frame()["dusk"]==0
        ev("document.querySelector('#theme-toggle').click()")
        check_mode("dark")
        page.emulate_media(reduced_motion="no-preference")
    assert not errors,errors
    print("PASS six palettes, independent animation during handoff and steady sky")

    b.close()
tmp.cleanup()
