"""Win32 会话级互斥体、自动复位唤醒事件与 UI 线程消息窗口。"""

import ctypes as C
from ctypes import wintypes as W

from .desktop import instance_name, parse_hotkey

kernel = C.WinDLL("kernel32", use_last_error=True)
user = C.WinDLL("user32", use_last_error=True)
PTR = C.c_ssize_t
PROC = C.WINFUNCTYPE(PTR, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


def bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn


mutex = bind(kernel, "CreateMutexW", W.HANDLE, C.c_void_p, W.BOOL, W.LPCWSTR)
event = bind(kernel, "CreateEventW", W.HANDLE, C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR)
signal = bind(kernel, "SetEvent", W.BOOL, W.HANDLE)
wait = bind(kernel, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
close = bind(kernel, "CloseHandle", W.BOOL, W.HANDLE)
find = bind(user, "FindWindowW", W.HWND, W.LPCWSTR, W.LPCWSTR)
owner = bind(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
foreground = bind(user, "GetForegroundWindow", W.HWND)
activate = bind(user, "SetForegroundWindow", W.BOOL, W.HWND)
allow = bind(user, "AllowSetForegroundWindow", W.BOOL, W.DWORD)
create = bind(
    user,
    "CreateWindowExW",
    W.HWND,
    W.DWORD,
    W.LPCWSTR,
    W.LPCWSTR,
    W.DWORD,
    C.c_int,
    C.c_int,
    C.c_int,
    C.c_int,
    W.HWND,
    W.HMENU,
    W.HINSTANCE,
    C.c_void_p,
)
destroy = bind(user, "DestroyWindow", W.BOOL, W.HWND)
set_proc = bind(user, "SetWindowLongPtrW", PTR, W.HWND, C.c_int, PTR)
call_proc = bind(user, "CallWindowProcW", PTR, PTR, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
register = bind(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
unregister = bind(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)


class MonitorInfo(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD),
        ("rcMonitor", W.RECT),
        ("rcWork", W.RECT),
        ("dwFlags", W.DWORD),
    ]


_key_state = bind(user, "GetAsyncKeyState", W.SHORT, C.c_int)
_monitor = bind(user, "MonitorFromWindow", W.HANDLE, W.HWND, W.DWORD)
_monitor_info = bind(user, "GetMonitorInfoW", W.BOOL, W.HANDLE, C.POINTER(MonitorInfo))
_window_rect = bind(user, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))


def mouse_down():
    # 低位仅表示曾经按过，高位才表示当前仍按住。
    return any(_key_state(key) & 0x8000 for key in (0x01, 0x02))


def work_area(hwnd):
    """在调用线程的 DPI 上下文中成对读取窗口和工作区，均返回 (x, y, w, h)。"""
    if not hwnd:
        return None
    monitor = _monitor(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfo(cbSize=C.sizeof(MonitorInfo))
    window = W.RECT()
    if not monitor or not _monitor_info(monitor, C.byref(info)) or not _window_rect(hwnd, C.byref(window)):
        return None

    def rect(r):
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    return rect(window), rect(info.rcWork)


class Instance:
    def __init__(self, folder):
        self.name = instance_name(folder)
        self.lock = self.wake = None

    def acquire(self):
        # 先建事件，再竞争互斥体。首个窗口尚未创建时，唤醒也不会丢失。
        self.wake = event(None, False, False, "Local\\" + self.name + "-wake")
        if not self.wake:
            raise C.WinError(C.get_last_error())
        C.set_last_error(0)
        self.lock = mutex(None, False, "Local\\" + self.name)
        error = C.get_last_error()
        if not self.lock:
            self.close()
            raise C.WinError(error)
        if error != 183:  # ERROR_ALREADY_EXISTS
            return True
        receiver = find("Static", self.name)
        if receiver:
            pid = W.DWORD()
            if owner(receiver, C.byref(pid)):
                allow(pid.value)
        signal(self.wake)
        self.close()
        return False

    def requested(self):
        return bool(self.wake and wait(self.wake, 0) == 0)

    def close(self):
        for h in (self.wake, self.lock):
            if h:
                close(h)
        self.lock = self.wake = None


class Hotkey:
    """独立的隐藏接收窗口，避免 WinForms 重新创建主窗体句柄时丢失注册。"""

    def __init__(self, name, callback):
        self.key = ""
        self.slot = 1

        @PROC
        def dispatch(hwnd, message, wparam, lparam):
            if message == 0x0312:  # WM_HOTKEY
                if wparam == self.slot and self.key:
                    callback()
                return 0
            return call_proc(self.original, hwnd, message, wparam, lparam)

        self.dispatch = dispatch
        self.hwnd = create(0, "Static", name, 0, 0, 0, 0, 0, None, None, None, None)
        if not self.hwnd:
            raise C.WinError(C.get_last_error())
        self.original = set_proc(self.hwnd, -4, C.cast(dispatch, C.c_void_p).value)
        if not self.original:
            destroy(self.hwnd)
            raise C.WinError(C.get_last_error())

    def change(self, value):
        key, modifiers, code = parse_hotkey(value)
        if key == self.key:
            return key
        slot = 3 - self.slot
        # 先占用新组合再放弃原组合，失败不影响旧热键。MOD_NOREPEAT 禁止连发。
        if key and not register(self.hwnd, slot, modifiers | 0x4000, code):
            raise ValueError("快捷键已被其他程序占用或系统保留，请换一组")
        if self.key:
            unregister(self.hwnd, self.slot)
        self.key, self.slot = key, slot
        return key

    def dispose(self):
        if self.hwnd:
            self.change("")
            set_proc(self.hwnd, -4, self.original)
            destroy(self.hwnd)
            self.hwnd = None
