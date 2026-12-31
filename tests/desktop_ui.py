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

    b.close()
tmp.cleanup()
