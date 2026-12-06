from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass, field

SW_RESTORE = 9
SW_SHOW = 5
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
ASFW_ANY = -1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _user32():
    return ctypes.windll.user32


def _kernel32():
    return ctypes.windll.kernel32


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    left: int
    top: int
    width: int
    height: int
    process_name: str = ""
    class_name: str = ""

    @property
    def isMinimized(self) -> bool:
        return bool(_user32().IsIconic(int(self.hwnd)))

    @property
    def is_maximized(self) -> bool:
        return bool(_user32().IsZoomed(int(self.hwnd)))

    def refresh(self) -> None:
        rect = window_rect(self.hwnd)
        if rect is None:
            return
        left, top, right, bottom = rect
        self.left = left
        self.top = top
        self.width = max(right - left, 0)
        self.height = max(bottom - top, 0)

    def restore(self) -> None:
        user32 = _user32()
        user32.ShowWindow(int(self.hwnd), SW_RESTORE)
        user32.ShowWindow(int(self.hwnd), SW_SHOW)
        self.refresh()

    def maximize(self) -> None:
        _user32().ShowWindow(int(self.hwnd), SW_MAXIMIZE)
        self.refresh()

    def minimize(self) -> None:
        _user32().ShowWindow(int(self.hwnd), SW_MINIMIZE)

    def moveTo(self, left: int, top: int) -> None:
        set_window_pos(int(self.hwnd), left, top)
        self.left = int(left)
        self.top = int(top)


def screen_size() -> tuple[int, int]:
    user32 = _user32()
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def cursor_pos() -> tuple[int, int]:
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = POINT()
    _user32().GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


def set_cursor_pos(x: int, y: int) -> None:
    _user32().SetCursorPos(int(x), int(y))


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not hwnd:
        return None
    rect = wintypes.RECT()
    ok = _user32().GetWindowRect(int(hwnd), ctypes.byref(rect))
    if not ok:
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def set_window_pos(hwnd: int, left: int, top: int) -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    return bool(
        _user32().SetWindowPos(
            int(hwnd),
            0,
            int(left),
            int(top),
            0,
            0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_SHOWWINDOW,
        )
    )


def set_window_rect(hwnd: int, left: int, top: int, width: int, height: int) -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    return bool(
        _user32().SetWindowPos(
            int(hwnd),
            0,
            int(left),
            int(top),
            int(width),
            int(height),
            SWP_NOZORDER | SWP_SHOWWINDOW,
        )
    )


def prepare_window_for_move(hwnd: int) -> None:
    if not hwnd:
        return
    user32 = _user32()
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.ShowWindow(hwnd, SW_SHOW)


def force_foreground(hwnd: int) -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    user32 = _user32()
    kernel32 = _kernel32()
    prepare_window_for_move(hwnd)
    if user32.GetForegroundWindow() == hwnd:
        return True

    fg = user32.GetForegroundWindow()
    current = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None)
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    user32.AttachThreadInput(current, fg_tid, True)
    user32.AttachThreadInput(current, target_tid, True)
    try:
        user32.AllowSetForegroundWindow(ASFW_ANY)
    except Exception:
        pass
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(current, fg_tid, False)
    user32.AttachThreadInput(current, target_tid, False)
    return user32.GetForegroundWindow() == hwnd


def get_foreground_hwnd() -> int | None:
    if sys.platform != "win32":
        return None
    hwnd = int(_user32().GetForegroundWindow() or 0)
    return hwnd or None


def get_window_title(hwnd: int) -> str:
    if not hwnd or sys.platform != "win32":
        return ""
    user32 = _user32()
    length = user32.GetWindowTextLengthW(int(hwnd))
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(int(hwnd), buf, length + 1)
    return buf.value or ""


def _process_name_for_hwnd(hwnd: int) -> str:
    if sys.platform != "win32":
        return ""
    user32 = _user32()
    kernel32 = _kernel32()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if hasattr(kernel32, "QueryFullProcessImageNameW"):
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            if ok:
                return os.path.basename(buf.value)
        if hasattr(kernel32, "GetModuleFileNameExW"):
            ok = kernel32.GetModuleFileNameExW(handle, None, buf, size.value)
            if ok:
                return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _class_name_for_hwnd(hwnd: int) -> str:
    if sys.platform != "win32":
        return ""
    buf = ctypes.create_unicode_buffer(256)
    _user32().GetClassNameW(int(hwnd), buf, 256)
    return buf.value


def is_agent_window(title: str, process_name: str) -> bool:
    return _is_agent_window(title, process_name)


def _is_agent_window(title: str, process_name: str) -> bool:
    lowered = (title or "").strip().lower()
    if lowered in {"cast", "aspin"} or lowered.startswith("cast "):
        return True
    return process_name.lower() in {"aspin.exe", "aspin.desktop.exe"}


def _window_info_from_hwnd(hwnd: int, *, for_close: bool = False) -> WindowInfo | None:
    user32 = _user32()
    visible = bool(user32.IsWindowVisible(hwnd))
    iconic = bool(user32.IsIconic(hwnd))
    if not visible and not (for_close and iconic):
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    title = ""
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
    rect = window_rect(hwnd)
    if rect is None:
        return None
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if (width < 80 or height < 80) and not (for_close and iconic):
        return None
    process_name = _process_name_for_hwnd(hwnd)
    class_name = _class_name_for_hwnd(hwnd)
    if _is_agent_window(title, process_name):
        return None
    return WindowInfo(
        hwnd=int(hwnd),
        title=title,
        left=left,
        top=top,
        width=width,
        height=height,
        process_name=process_name,
        class_name=class_name,
    )


def enumerate_windows(*, skip_agent: bool = True, for_close: bool = False) -> list[WindowInfo]:
    if sys.platform != "win32":
        return []
    user32 = _user32()
    matches: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd: int, _lparam: int) -> bool:
        info = _window_info_from_hwnd(hwnd, for_close=for_close)
        if info is not None:
            matches.append(info)
        return True

    user32.EnumWindows(_enum, 0)
    return matches


@dataclass(frozen=True)
class WindowMatchSpec:
    title_fragments: tuple[str, ...] = field(default_factory=tuple)
    process_names: tuple[str, ...] = field(default_factory=tuple)
    class_names: tuple[str, ...] = field(default_factory=tuple)


def _norm_exe(name: str) -> str:
    cleaned = name.strip().lower()
    if cleaned.endswith(".exe"):
        cleaned = cleaned[:-4]
    return cleaned


def match_windows(spec: WindowMatchSpec, *, for_close: bool = False) -> list[WindowInfo]:
    title_needles = [fragment.lower() for fragment in spec.title_fragments if fragment]
    process_needles = {_norm_exe(name) for name in spec.process_names if name}
    class_needles = {name.lower() for name in spec.class_names if name}
    matched: list[WindowInfo] = []
    for window in enumerate_windows(for_close=for_close):
        process_key = _norm_exe(window.process_name)
        class_key = (window.class_name or "").lower()
        title_key = (window.title or "").lower()
        by_process = bool(process_needles and process_key in process_needles)
        by_class = bool(class_needles and class_key in class_needles)
        by_title = bool(title_needles and any(needle in title_key for needle in title_needles))
        if by_process or by_class or by_title:
            matched.append(window)
    return matched


def best_window(windows: list[WindowInfo]) -> WindowInfo | None:
    if not windows:
        return None
    return max(windows, key=lambda item: int(item.width) * int(item.height))


def find_hwnd_by_title(fragments: list[str]) -> int | None:
    window = best_window(match_windows(WindowMatchSpec(title_fragments=tuple(fragments))))
    return window.hwnd if window else None


def monitor_work_area_at(x: int, y: int) -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) work area for the monitor under (x, y)."""
    if sys.platform != "win32":
        w, h = screen_size()
        return 0, 0, w, h
    user32 = _user32()

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", RECT),
            ("rcWork", RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    point = POINT(int(x), int(y))
    monitor = user32.MonitorFromPoint(point, 2)
    if not monitor:
        w, h = screen_size()
        return 0, 0, w, h
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        w, h = screen_size()
        return 0, 0, w, h
    work = info.rcWork
    return int(work.left), int(work.top), int(work.right), int(work.bottom)


def press_virtual_key(vk_code: int) -> None:
    if sys.platform != "win32":
        return
    user32 = _user32()
    user32.keybd_event(vk_code, 0, 0, 0)
    user32.keybd_event(vk_code, 0, 2, 0)


def close_window_hwnd(hwnd: int) -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    return bool(_user32().PostMessageW(int(hwnd), 0x0010, 0, 0))


def find_window(spec: WindowMatchSpec, *, for_close: bool = False) -> WindowInfo | None:
    return best_window(match_windows(spec, for_close=for_close))


def hwnd_still_open(hwnd: int) -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    user32 = _user32()
    if not user32.IsWindow(int(hwnd)):
        return False
    return bool(user32.IsWindowVisible(int(hwnd)) or user32.IsIconic(int(hwnd)))
