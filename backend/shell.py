"""所有 WinForms 控件、消息窗口及定时器只在 pywebview 的 STA 线程操作。"""

import json
import sys
from pathlib import Path
from time import monotonic

from .desktop import autostart, clamp, monitor, run_command, write_desktop
from .preferences import read_appearance
from .onboarding import mark, read_onboarding, tray_tip


TRIGGER = 6
SNAP_DISTANCE = 16


class Desktop:
    def __init__(self, window, instance, folder, cfg, icon, *, start_hidden=False, appearance=None):
        self._silent_start = start_hidden
        self._hint_shown = read_onboarding(folder)["tray_hint_shown"]
        self.window, self.instance = window, instance
        self.folder, self.cfg, self.icon = folder, cfg, icon
        script = (
            None
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[1] / "main.py"
        )
        program = Path(sys.executable)
        if script and program.with_name("pythonw.exe").exists():
            program = program.with_name("pythonw.exe")
        self.command = run_command(program, script)
        self.ready = self.exiting = self.guard = self.reduced = False
        self.dialogs = 0
        self.edge = self.normal = self.dirty = self.left = self.changed = None
        self.offset = 0
        self.opacity = (appearance or read_appearance(folder))["opacity"]
        self._preview = None
        self._wait_strip_exit = False
        self._sliding = False
        self.error = ""
        self.waiting = None
        self.until = 0
        self.tray = self.keys = self.timer = None

    def ui(self, fn):
        from System import Action

        result = []

        def call():
            try:
                result.append(fn())
            except Exception as exc:
                result.append(exc)

        if self.form.InvokeRequired:
            self.form.Invoke(Action(call))
        else:
            call()
        if isinstance(result[0], Exception):
            raise result[0]
        return result[0]

    def setup(self):
        self.form = self.window.native
        try:
            self._setup()
        except Exception as exc:
            self.error = "桌面服务初始化失败：" + str(exc)
            self.window.hidden = False
            self.cfg["close_to_tray"] = False
            self.dispose()
            self.exiting = False

    def _setup(self):
        from .windows import Hotkey
        import System.Windows.Forms as Forms
        from System.Drawing import Icon, Rectangle, Region, Size

        self.F = Forms
        self.Rect, self.Region = Rectangle, Region
        f = self.form
        self.Size = Size
        self.full_minimum = self.minimum = f.MinimumSize.Width, f.MinimumSize.Height
        self.scale = self.minimum[0] / 320
        self.initial_size = f.Width, f.Height
        self.restore_bounds()
        f.TopMost = self.cfg["on_top"]
        self.menu = Forms.ContextMenuStrip()
        self.set_opacity(self.opacity)
        self.mini_item = self.menu.Items.Add("极简模式")
        self.mini_item.Click += self.toggle_mini
        self.toggle_item = self.menu.Items.Add("显示 / 隐藏窗口")
        self.toggle_item.Click += self.toggle
        self.idea_item = self.menu.Items.Add("新建闪念")
        self.idea_item.Click += self.idea
        self.menu.Items.Add(Forms.ToolStripSeparator())
        self.start_item = self.menu.Items.Add("开机自启")
        self.start_item.Click += self.toggle_start
        self.menu.Items.Add(Forms.ToolStripSeparator())
        self.quit_item = self.menu.Items.Add("彻底退出")
        self.quit_item.Click += self.quit
        self.menu.Opening += self.update_start
        self.tray = Forms.NotifyIcon()
        self.image = Icon(str(self.icon), 32, 32)
        self.tray.Icon = self.image
        self.tray.Text = "MemoFlow"
        self.tray.ContextMenuStrip = self.menu
        self.tray.MouseClick += self.tray_click
        self.tray.Visible = True
        self.keys = Hotkey(self.instance.name, self.hotkey)
        try:
            self.keys.change(self.cfg["hotkey"])
        except ValueError as exc:
            self.error = str(exc)
        f.LocationChanged += self.moved
        f.SizeChanged += self.moved
        f.FormClosed += self.dispose
        f.FormClosing += self.closing
        self.timer = Forms.Timer()
        self.timer.Interval = 100
        self.timer.Tick += self.tick
        self.timer.Start()
        self.changed = monotonic()
        self.until = self.changed + 1.3

    def areas(self):
        screens = sorted(self.F.Screen.AllScreens, key=lambda s: not s.Primary)
        return [(r.X, r.Y, r.Width, r.Height) for r in (s.WorkingArea for s in screens)]

    def restore_bounds(self):
        c, f = self.cfg, self.form
        w, h = getattr(self, "initial_size", (f.Width, f.Height))
        rect = (c["x"], c["y"], c["width"] or w, c["height"] or h)
        f.StartPosition = self.F.FormStartPosition.Manual
        self.normal = clamp(rect, self.areas(), self.full_minimum)
        if c["mini_mode"]:
            self.place_mini()
        else:
            f.Bounds = self.Rect(*self.normal)
            self.remember()

    def place_mini(self):
        areas = self.areas()
        x, y = self.cfg["mini_x"], self.cfg["mini_y"]
        w, h = round(280*self.scale), round(136*self.scale)
        if x is None or y is None:
            # 用完整窗口与各工作区的相交面积决定首次落点。
            a, b, width, _ = monitor(self.normal, areas)
            gap = round(20*self.scale)
            x, y = a + width - w - gap, b + gap
        area = monitor((x, y, w, h), areas)
        self.normal = (x, y, w, h)
        self.fit_mini(136, self.scale, area)

    def fit_mini(self, height, scale, area=None):
        if not self.cfg["mini_mode"]:
            return
        self.scale = scale
        area = area or monitor(self.normal, self.areas())
        x, y, old_w, _ = self.normal
        w = min(round(280*scale), area[2])
        h = round(max(136, min(460, height))*scale)
        if self.edge:
            x = area[0] if self.edge < 0 else area[0]+area[2]-w
        self.minimum = (w, min(round(136*scale), area[3]))
        rect = clamp((x, y, w, h), [area], self.minimum)
        self._sliding = True
        try:
            self.form.MinimumSize = self.Size(*self.minimum)
            if self.offset:
                self.offset = self.edge * min(w-TRIGGER, round(abs(self.offset)*(w-TRIGGER)/(old_w-TRIGGER)))
                self.form.Region = self.Region(self.Rect(max(0,-self.offset), 0, w-abs(self.offset), rect[3]))
            self.normal = rect
            self.form.Bounds = self.Rect(rect[0]+self.offset, *rect[1:])
        finally:
            self._sliding = False
        self.remember()

    def switch_mode(self, mini):
        if mini == self.cfg["mini_mode"]:
            return
        self.expand()
        self.normal = clamp(self.normal, self.areas(), self.minimum)
        self.remember()
        self.edge = None
        self.cfg["mini_mode"] = mini
        if mini:
            self.place_mini()
        else:
            self.minimum = self.full_minimum
            self.restore_full()
        self.changed = monotonic()
        self._preview = None
        self.apply_opacity()
        self._flush_position(self.changed)

    def restore_full(self):
        self._sliding = True
        try:
            self.form.MinimumSize = self.Size(*self.minimum)
            self.restore_bounds()
        finally:
            self._sliding = False

    def toggle_mini(self, *_):
        self.show("mini")

    def remember(self):
        if self.cfg["mini_mode"]:
            self.cfg["mini_x"], self.cfg["mini_y"] = self.normal[:2]
        else:
            self.cfg.update(zip(("x", "y", "width", "height"), self.normal))
        self.dirty = monotonic() + 0.42

    def _hwnd(self):
        f = self.form
        if not getattr(f, "IsHandleCreated", True):
            return None
        handle = getattr(f, "Handle", None)
        return handle.ToInt64() if handle else None

    def _geometry(self):
        hwnd = self._hwnd()
        if hwnd:
            from .windows import work_area
            pair = work_area(hwnd)
            if pair is not None:
                return pair
        # HWND 还不可用或窗口正在重建时，两个矩形一起回退，避免混用比例。
        f = self.form
        a = self.F.Screen.FromControl(f).WorkingArea
        return (f.Left, f.Top, f.Width, f.Height), (a.Left, a.Top, a.Width, a.Height)

    def _pressed(self):
        if self.F.Control.MouseButtons != getattr(self.F.MouseButtons, "None"):
            return True
        if self._hwnd():
            from .windows import mouse_down
            return mouse_down()
        return False

    def _can_fold(self):
        return (self.ready and not self.guard and not self.dialogs
                and not self.menu.Visible and self.form.Enabled)

    def resize(self, width, height):
        if self.cfg["mini_mode"] or self.offset or not self.visible():
            return
        (x, y, _, _), area = self._geometry()
        self.form.Bounds = self.Rect(*clamp((x, y, width, height), [area], self.minimum))

    def persist(self):
        write_desktop(self.folder, self.cfg)
        self.dirty = None

    def _flush_position(self, now):
        try:
            self.persist()
        except OSError:
            self.dirty = now + 5
            self.error = "桌面配置暂时无法写入，请检查数据目录"

    def moved(self, *_):
        f = self.form
        if (self.offset or self.exiting or self._sliding
                or f.WindowState != self.F.FormWindowState.Normal):
            return
        self.normal = (f.Left, f.Top, f.Width, f.Height)
        self.edge = None
        self.changed = monotonic()
        # 开启贴边时，拖动过程中的越界坐标不能进入待写配置。
        if not self.cfg["edge_hide"]:
            self.remember()

    @staticmethod
    def _distances(rect, area):
        x, _, w, _ = rect
        left, _, width, _ = area
        return x - left, left + width - (x + w)

    def _over_strip(self):
        x, y, w, h = self.normal
        pos = self.F.Cursor.Position
        start = x if self.edge < 0 else x + w - TRIGGER
        return start <= pos.X < start + TRIGGER and y <= pos.Y < y + h

    def snap(self, geometry=None):
        if not self.cfg["edge_hide"] or self.offset:
            return
        rect, area = geometry or self._geometry()
        left_dist, right_dist = self._distances(rect, area)
        self.changed = self.left = None
        if min(left_dist, right_dist) > SNAP_DISTANCE:
            self.normal, self.edge = rect, None
            self.remember()
            return
        pushed = min(left_dist, right_dist) < 0
        side = -1 if left_dist <= right_dist else 1
        _, y, w, h = rect
        anchor = area[0] if side < 0 else area[0] + area[2] - w
        rect = clamp((anchor, y, w, h), [area], self.minimum)
        # Bounds 会同步触发 moved()，吸附时不能重新开始计时。
        self._sliding = True
        try:
            self.form.Bounds = self.Rect(*rect)
        finally:
            self._sliding = False
        self.normal, self.edge = rect, side
        self.remember()
        now = monotonic()
        self.until = now + 0.65
        if pushed:
            # 真实坐标只用于判断推入方向。落盘与下一次展开始终使用靠边矩形。
            if self._can_fold():
                self.until = 0
                self._wait_strip_exit = self._over_strip()
                self.slide(side * (rect[2] - TRIGGER))
            self._flush_position(now)

    def _check_position(self, now):
        # 移动事件可丢失，甚至 changed 可能已清空。每次松手后按实时矩形判断。
        rect, area = self._geometry()
        left, right = self._distances(rect, area)
        if rect != self.normal:
            self.normal, self.edge = rect, None
            self.changed = now
        # 显示器工作区可能在窗口不动时变化，例如任务栏换边。
        detached = self.edge and (left if self.edge < 0 else right) != 0
        if (min(left, right) < 0 or detached
                or (self.changed is not None and now - self.changed >= 0.12)):
            self.snap((rect, area))

    def set_opacity(self, percent):
        """只在窗体线程调用。半隐时仍记住拖动中的新值，展开时恢复。"""
        self.opacity = max(65, min(100, percent)) if type(percent) is int else 100
        self.apply_opacity()
        return self.opacity

    def preview_mini(self, percent):
        self._preview = percent
        self.apply_opacity()

    def apply_opacity(self):
        value = self.opacity
        if self.offset:
            value = 100
        elif self.cfg["mini_mode"]:
            x, y, w, h = self.normal
            pos = self.F.Cursor.Position
            hover = self.cfg["mini_hover_clear"] and x <= pos.X < x+w and y <= pos.Y < y+h
            active = hover or self.guard or self.dialogs or self.menu.Visible or not self.form.Enabled
            value = 100 if active else self.cfg["mini_opacity"]
        elif self._preview is not None:
            value = self._preview
        if getattr(self.form, "Opacity", None) != value / 100:
            self.form.Opacity = value / 100

    def slide(self, offset):
        if self.offset == offset:
            return
        f = self.form
        x, y, w, h = self.normal
        # 在相邻显示器交界处裁剪滑出的部分，避免跑到另一块屏幕。
        self._sliding = True
        try:
            crossed = bool(self.offset) != bool(offset)
            self.offset = offset
            if crossed:
                self.set_opacity(self.opacity)
            f.Left = x + offset
            f.Region = (
                self.Region(self.Rect(max(0, -offset), 0, w - abs(offset), h)) if offset else None
            )
            # 收起时让触发边始终可达，展开后还原用户的置顶选择。
            if f.TopMost != bool(offset or self.cfg["on_top"]):
                f.TopMost = bool(offset or self.cfg["on_top"])
        finally:
            self._sliding = False

    def expand(self):
        self._wait_strip_exit = False
        self.slide(0)
        self.left = None
        self.until = monotonic() + 1.2

    def native_dialog(self, opening):
        self.dialogs = max(0, self.dialogs + (1 if opening else -1))
        if opening:
            self.expand()
        else:
            self.until = monotonic() + 0.65

    def tick(self, *_):
        if self.exiting:
            return
        now, f = monotonic(), self.form
        if self.instance.requested():
            self.show()
        if self.dirty and now >= self.dirty:
            self._flush_position(now)
        if self.timer.Interval != 100:
            self.timer.Interval = 100
        if self.cfg["mini_mode"] and f.Visible:
            self.apply_opacity()
        if (not self.cfg["edge_hide"] or self._sliding or not f.Visible
                or f.WindowState != self.F.FormWindowState.Normal):
            return
        pressed = self._pressed()
        if not self.offset and not pressed:
            self._check_position(now)
        if not self.edge:
            return
        x, y, w, h = self.normal
        if abs(self.offset) == w - TRIGGER:
            inside = self._over_strip()
            # 松手恰落在触发边时，离开再移入才展开。原窗口内其他位置不触发。
            if not inside:
                self._wait_strip_exit = False
            if not self.guard and (not inside or self._wait_strip_exit):
                return
        else:
            pos = self.F.Cursor.Position
            inside = (x + max(0, self.offset) <= pos.X < x + w + min(0, self.offset)
                      and y <= pos.Y < y + h)
        safe = self._can_fold() and not pressed and now >= self.until
        if inside or not safe:
            self.left = None
            if inside and self.offset:
                self.until = now + 0.4
        elif self.left is None:
            self.left = now
        target = self.edge * (w - TRIGGER) if self.left is not None and now - self.left > 0.52 else 0
        if target != self.offset:
            self.timer.Interval = 16
            delta = target - self.offset
            step = delta if self.reduced or abs(delta) < 5 else round(delta * 0.34)
            self.slide(self.offset + step)

    def send(self, command):
        if not self.ready:
            self.waiting = command
            return
        self.form.webview.CoreWebView2.ExecuteScriptAsync(
            "window.memoDesktop(" + json.dumps(command) + ")"
        )

    def show(self, command=None):
        from .windows import activate

        f = self.form
        self.expand()
        if not f.Visible:
            # pywebview 静默启动在 before_show 之后将 Opacity 复位为 1。
            # 在第一次及后续托盘唤醒时，先恢复用户值再显示窗口。
            self.set_opacity(self.opacity)
            f.Show()
        if f.WindowState == self.F.FormWindowState.Minimized:
            f.WindowState = self.F.FormWindowState.Normal
        self._silent_start = False
        f.BringToFront()
        f.Activate()
        activate(f.Handle.ToInt64())
        f.webview.Focus()
        if command:
            self.send(command)

    def visible(self):
        return self.form.Visible and self.form.WindowState != self.F.FormWindowState.Minimized

    def tray_click(self, _, args):
        if args.Button == self.F.MouseButtons.Left:
            self.toggle()

    def toggle(self, *_):
        if self.visible() and not self.offset:
            self.send("hide")
        else:
            self.show()

    def hotkey(self):
        from .windows import foreground

        if self.exiting or self.dialogs or not self.form.Enabled:
            return
        if self.visible() and not self.offset and foreground() == self.form.Handle.ToInt64():
            self.send("hide" if self.cfg["close_to_tray"] else "minimize")
        else:
            self.show("quick")

    def idea(self, *_):
        self.show("idea")

    def quit(self, *_):
        if self.ready:
            self.send("quit")
        else:
            self.finish("quit")

    def closing(self, sender, args):
        if self.exiting or not self.ready or args.CloseReason != self.F.CloseReason.UserClosing:
            return
        args.Cancel = True
        self.send("close")

    def finish(self, command):
        if command not in ("close", "hide", "quit", "minimize"):
            raise ValueError("未知窗口操作")
        if self.exiting:
            return
        if command == "close":
            command = "hide" if self.cfg["close_to_tray"] and self.tray else "quit"
        # 拖动后立即最小化或退出时，可能还没到下一次定时检查。
        # 已经缩进的窗口只能用原来的展开矩形，不能反读当前的半隐坐标。
        if (self.cfg["edge_hide"] and not self.offset and self.form.Visible
                and self.form.WindowState == self.F.FormWindowState.Normal):
            rect, area = self._geometry()
            self.normal = clamp(rect, [area], self.minimum)
            self.remember()
        self.expand()
        try:
            self.persist()
        except OSError:
            self.error = "无法写入桌面配置，已保存备忘"
        if command == "quit":
            self.dispose()
            from System import Action

            self.form.BeginInvoke(Action(lambda: self.form.Close()))
        elif command == "minimize" or not self.tray:
            self.form.WindowState = self.F.FormWindowState.Minimized
        else:
            manual_hide = self.visible() and not self._silent_start and self.cfg["close_to_tray"]
            self.form.Hide()
            if manual_hide and not self._hint_shown:
                self._show_tray_hint()

    def _show_tray_hint(self):
        # 仅在实际隐藏后通知。Windows 可能通过专注助手屏蔽气泡。
        self._hint_shown = True
        try:
            self.tray.BalloonTipTitle = "MemoFlow 已驻留系统托盘"
            self.tray.BalloonTipText = tray_tip(self.cfg["hotkey"], self.keys.key if self.keys else "")
            self.tray.ShowBalloonTip(4000)
        except Exception:
            # 通知服务不可用不能中断正常隐藏或退出。
            return
        try:
            mark(self.folder, "tray_hint_shown")
        except OSError:
            self.error = "无法保存托盘提醒状态，本次运行不再提醒"

    def update_start(self, *_):
        self.mini_item.Checked = self.cfg["mini_mode"]
        try:
            self.start_item.Checked = autostart(self.command)
        except OSError:
            self.error = "无法读取开机自启设置"

    def toggle_start(self, *_):
        try:
            self.option("autostart", not autostart(self.command))
            self.send("refresh")
        except (OSError, ValueError):
            self.error = "无法更改开机自启，请检查当前用户的注册表权限"
            self.show("settings")

    def state(self):
        if not self.ready:
            self._guard_id = -1
        self.ready = True
        if self.waiting:
            command, self.waiting = self.waiting, None
            self.send(command)
        try:
            startup = autostart(self.command)
        except OSError:
            startup = False
            self.error = "无法读取开机自启设置"
        return {
            **self.cfg,
            "autostart": startup,
            "error": self.error,
            "registered": self.keys.key if self.keys else "",
        }

    def option(self, name, value):
        if not self.keys or not self.tray:
            raise ValueError(self.error or "桌面服务尚未就绪，请重启程序")
        if name == "autostart":
            if type(value) is not bool or autostart(self.command, value) != value:
                raise ValueError("开机自启未能保存，请检查当前用户权限")
            self.update_start()
        elif name == "mini_mode" and type(value) is bool:
            self.switch_mode(value)
            return self.state()
        elif name in ("edge_hide", "close_to_tray", "on_top", "hotkey", "mini_opacity", "mini_hover_clear"):
            old = self.cfg[name]
            if name == "hotkey":
                value = self.keys.change(value)
            elif name == "mini_opacity":
                if type(value) is not int or not 65 <= value <= 100:
                    raise ValueError("透明度无效")
            elif type(value) is not bool:
                raise ValueError("设置值无效")
            self.cfg[name] = value
            try:
                self.persist()
            except OSError:
                self.cfg[name] = old
                if name == "hotkey":
                    self.keys.change(old)
                raise
            if name == "edge_hide":
                self.expand()
                self.edge = None
                if value:
                    self.snap()
            if name == "on_top":
                self.form.TopMost = value
        else:
            raise ValueError("未知桌面设置")
        self.error = (
            ""
            if self.keys and self.keys.key == self.cfg["hotkey"]
            else "快捷键已被其他程序占用，请换一组"
        )
        return self.state()

    def dispose(self, *_):
        self.exiting = True
        if self.timer:
            self.timer.Stop()
            self.timer.Dispose()
        if self.tray:
            self.tray.Visible = False
            self.tray.Dispose()
            self.menu.Dispose()
            if hasattr(self, "image"):
                self.image.Dispose()
        if self.keys:
            self.keys.dispose()
        self.tray = self.keys = self.timer = None
