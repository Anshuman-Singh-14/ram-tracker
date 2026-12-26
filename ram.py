"""Measures which apps use the RAM of this PC, and frees it. Windows only, no other packages.

Run it on its own to print a table:  python ram.py
"""

import ctypes
import os
import struct
import time
from ctypes import wintypes as w

MB, GB = 2**20, 2**30
WINDOWS, KERNEL = "Windows", "Windows kernel and drivers"
COMPRESSED, SHARED = "Compressed memory", "Shared files and graphics"
SYSTEM_ROWS = {WINDOWS, KERNEL, COMPRESSED, SHARED}

NAMES = {
    "chrome": "Chrome", "claude": "Claude", "steam": "Steam", "steamwebhelper": "Steam",
    "steamservice": "Steam", "whatsapp.root": "WhatsApp", "ollama": "Ollama",
    "ollama app": "Ollama", "msedge": "Edge", "msedgewebview2": "Edge WebView",
    "code": "VS Code", "discord": "Discord", "spotify": "Spotify", "ms-teams": "Teams",
    "msmpeng": "Windows Defender", "nvcontainer": "NVIDIA", "nvdisplay.container": "NVIDIA",
    "omencommandcenterbackground": "OMEN Gaming Hub", "officeclicktorun": "Office updater",
    "epicgameslauncher": "Epic Games", "epicwebhelper": "Epic Games", "igcctray": "Intel Graphics",
    "oneapp.igcc.winservice": "Intel Graphics", "python": "Python", "pythonw": "Python",
    "memory compression": COMPRESSED,
}  # fmt: skip
HELPERS = {"msedgewebview2", "conhost", "crashpad_handler"}  # belong to the app that started them
NOT_WINDOWS = {"powershell", "cmd", "wsl", "notepad"}  # in its folder, but started by people
# Closed by the button unless unticked, and only while they have no window open.
CLOSE_AT_FIRST = {"Steam", "WhatsApp", "Ollama", "Discord", "Spotify", "Teams", "Epic Games"}
NEVER_CLOSE = {*SYSTEM_ROWS, "Claude", "Windows Defender", "NVIDIA", "Python", "powershell", "cmd"}
BUSY = 3.0  # % of the whole CPU. A background app above this is doing something: leave it alone
IDLE = 200_000  # a process that used less CPU than this (20 ms) since the last look is idle

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
user = ctypes.WinDLL("user32")
psapi = ctypes.WinDLL("psapi")
ntdll = ctypes.WinDLL("ntdll")
dwm = ctypes.WinDLL("dwmapi")
kernel.GetCurrentProcess.restype = kernel.CreateMutexW.restype = w.HANDLE
kernel.CreateMutexW.argtypes = (ctypes.c_void_p, w.BOOL, w.LPCWSTR)
kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = (w.DWORD, w.BOOL, w.DWORD), w.HANDLE
kernel.CloseHandle.argtypes = (w.HANDLE,)
kernel.TerminateProcess.argtypes = (w.HANDLE, w.UINT)
kernel.SetPriorityClass.argtypes = (w.HANDLE, w.DWORD)
kernel.SetProcessInformation.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
kernel.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, w.LPDWORD)
kernel.GetProcessTimes.argtypes = (w.HANDLE, *[ctypes.POINTER(ctypes.c_ulonglong)] * 4)
psapi.EmptyWorkingSet.argtypes = (w.HANDLE,)
WindowCallback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user.EnumWindows.argtypes = (WindowCallback, w.LPARAM)
user.EnumChildWindows.argtypes = (w.HWND, WindowCallback, w.LPARAM)
user.GetWindowThreadProcessId.argtypes = (w.HWND, w.LPDWORD)
user.IsWindowVisible.argtypes = user.GetWindowTextLengthW.argtypes = (w.HWND,)
user.GetForegroundWindow.restype = user.FindWindowW.restype = w.HWND
user.FindWindowW.argtypes = (w.LPCWSTR, w.LPCWSTR)
user.IsIconic.argtypes = user.SetForegroundWindow.argtypes = (w.HWND,)
user.ShowWindow.argtypes = (w.HWND, ctypes.c_int)
dwm.DwmGetWindowAttribute.argtypes = (w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD)

TERMINATE, SET_QUOTA, QUERY = 0x0001, 0x0100, 0x1000
WINDOWS_FOLDER = os.environ.get("SystemRoot", r"C:\Windows").lower() + "\\"

# What Windows says about one process: next, private, started, user and kernel time,
# length and place of the name, number, parent, session, working set.
RECORD = struct.Struct("<I4xq16xqqqH6xQ8xQQ4xI40xQ")


class _Ram(ctypes.Structure):
    _fields_ = [("length", w.DWORD), ("load", w.DWORD)] + [
        (name, ctypes.c_ulonglong) for name in ("total", "free", "a", "b", "c", "d", "e")
    ]


class _Performance(ctypes.Structure):
    _fields_ = [("length", w.DWORD)] + [
        (name, ctypes.c_size_t)
        for name in ("commit", "limit", "peak", "total", "available", "cache", "kernel", "paged",
                     "nonpaged", "page")
    ] + [("handles", w.DWORD), ("processes", w.DWORD), ("threads", w.DWORD)]  # fmt: skip


class Process:
    __slots__ = ("pid", "parent", "name", "started", "session", "path", "app", "can_end",
                 "private", "working", "cpu", "recent")  # fmt: skip


class App:
    __slots__ = ("name", "bytes", "processes", "open", "cpu", "can_close")

    def __init__(self, name: str, size: int = 0):
        self.name, self.bytes = name, size
        self.processes: list[Process] = []
        self.open = self.can_close = False  # open = has a window people can get to
        self.cpu = 0.0


def ram() -> tuple[int, int]:
    """Total and used bytes. File cache counts as free, because Windows gives it back at once."""
    status = _Ram(length=ctypes.sizeof(_Ram))
    kernel.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total, status.total - status.free


def kernel_bytes() -> int:
    info = _Performance(length=ctypes.sizeof(_Performance))
    psapi.GetPerformanceInfo(ctypes.byref(info), info.length)
    return info.kernel * info.page


def owner(window) -> int:
    pid = w.DWORD()
    user.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def windows() -> set[int]:
    """Processes with a window people can get to."""
    owners: set[int] = set()

    @WindowCallback
    def child(window, _):
        owners.add(owner(window))
        return True

    @WindowCallback
    def top(window, _):
        if user.IsWindowVisible(window) and user.GetWindowTextLengthW(window):
            cloaked = w.DWORD()
            dwm.DwmGetWindowAttribute(window, 14, ctypes.byref(cloaked), 4)
            if cloaked.value in (0, 2):  # 2 = on another virtual desktop
                owners.add(owner(window))
                user.EnumChildWindows(window, child, 0)  # Store apps live in a frame's child
        return True

    user.EnumWindows(top, 0)
    return owners


def with_process(process: Process, access: int, action) -> bool:
    """Runs action(handle), if this is still the process we measured and not a new one that got
    its number."""
    handle = kernel.OpenProcess(access | QUERY, False, process.pid)
    if not handle:
        return False
    try:
        times = [ctypes.c_ulonglong() for _ in range(4)]
        known = kernel.GetProcessTimes(handle, *map(ctypes.byref, times))
        return bool(known and times[0].value == process.started and action(handle))
    finally:
        kernel.CloseHandle(handle)


def only_one(title: str) -> bool:
    """False if this program already runs. Then its window comes to the front instead."""
    # Windows drops this name when the program ends, also after a crash.
    kernel.CreateMutexW(None, False, "Local\\ram-tracker")
    if ctypes.get_last_error() != 183:  # already exists
        return True
    for _ in range(20):  # it may still be starting
        if window := user.FindWindowW("TkTopLevel", title):
            if user.IsIconic(window):
                user.ShowWindow(window, 9)  # restore
            user.SetForegroundWindow(window)
            break
        time.sleep(0.1)
    return False


def be_gentle() -> None:
    """Windows' efficiency mode for this program: slow, on the small cores, after everything else."""
    this = kernel.GetCurrentProcess()
    kernel.SetPriorityClass(this, 0x4000)  # below normal
    on = (w.DWORD * 3)(1, 1, 1)
    kernel.SetProcessInformation(this, 4, on, ctypes.sizeof(on))


class Meter:
    """Remembers each process, so only new ones have to be looked up."""

    def __init__(self):
        self.processes: dict[int, Process] = {}
        self._buffer = ctypes.create_string_buffer(MB // 2)
        self._time = time.perf_counter()
        self.refresh()
        self._session = self.processes[os.getpid()].session

    def _ask(self) -> None:
        """Fills the buffer with everything that runs. Needs no administrator rights."""
        size = w.ULONG()
        while answer := ntdll.NtQuerySystemInformation(
            5, self._buffer, len(self._buffer), ctypes.byref(size)
        ):
            if answer & 0xFFFFFFFF != 0xC0000004:  # anything but "buffer too small"
                raise OSError(f"Windows refused the process list: {answer & 0xFFFFFFFF:#x}")
            self._buffer = ctypes.create_string_buffer(size.value + MB // 8)

    def refresh(self) -> None:
        """Updates self.processes."""
        self._ask()
        before, now, new, at = self.processes, {}, [], 0
        while True:
            (following, private, started, user_time, kernel_time, length, text, pid, parent,
             session, working) = RECORD.unpack_from(self._buffer, at)  # fmt: skip
            if pid:
                cpu = user_time + kernel_time
                process = before.get(pid)
                if process is None or process.started != started:
                    process = Process()
                    process.pid, process.parent, process.started = pid, parent, started
                    process.session, process.cpu = session, cpu
                    process.name = ctypes.wstring_at(text, length // 2).lower().removesuffix(".exe")
                    new.append(process)
                process.recent, process.cpu = cpu - process.cpu, cpu
                process.private, process.working = private, working
                now[pid] = process
            if not following:
                break
            at += following
        self.processes = now
        for process in new:
            self._look_up(process)
        for process in new:  # after all paths are known, because it may need its parent's
            process.app = self._app_of(process)

    @staticmethod
    def _look_up(process: Process) -> None:
        """Its file, and whether we are allowed to end it."""
        process.path = ""
        if handle := kernel.OpenProcess(QUERY, False, process.pid):
            text, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size)):
                process.path = text.value
            kernel.CloseHandle(handle)
        handle = kernel.OpenProcess(TERMINATE, False, process.pid)
        process.can_end = bool(handle)
        if handle:
            kernel.CloseHandle(handle)

    def _app_of(self, process: Process) -> str:
        for _ in range(10):
            parent = self.processes.get(process.parent)
            # Process numbers are used again, so a "parent" that is younger is a stranger.
            if process.name not in HELPERS or not parent or parent.started > process.started:
                break
            process = parent
        if process.name in NAMES:
            return NAMES[process.name]
        in_windows = not process.path or process.path.lower().startswith(WINDOWS_FOLDER)
        if in_windows and process.name not in NOT_WINDOWS:
            return WINDOWS
        return os.path.basename(process.path).removesuffix(".exe") or process.name

    def measure(self) -> dict[str, App]:
        """Every app by name. Together they are all the RAM in use."""
        self.refresh()
        now = time.perf_counter()
        share = 100 / ((now - self._time) * 1e7 * (os.cpu_count() or 1))
        self._time = now
        opened = windows()
        apps: dict[str, App] = {}
        for process in self.processes.values():
            app = apps.get(process.app)
            if app is None:
                app = apps[process.app] = App(process.app)
            app.bytes += process.working if process.app == COMPRESSED else process.private
            app.processes.append(process)
            app.cpu += process.recent * share
            app.open |= process.pid in opened
            app.can_close |= process.can_end and process.session == self._session
        for app in apps.values():
            app.can_close &= not app.open and app.name not in NEVER_CLOSE
        apps[KERNEL] = App(KERNEL, kernel_bytes())
        apps[SHARED] = App(SHARED, max(0, ram()[1] - sum(app.bytes for app in apps.values())))
        return apps

    def close(self, app: App) -> bool:
        steam = next((p for p in app.processes if p.name == "steam"), None)
        if not steam:
            end = lambda handle: kernel.TerminateProcess(handle, 0)
            return any([with_process(process, TERMINATE, end) for process in app.processes])
        import subprocess

        subprocess.Popen([steam.path, "-shutdown"])  # Steam has its own way to stop tidily
        for _ in range(12):
            time.sleep(1)
            self.refresh()
            if steam.pid not in self.processes:
                return True
        return False  # it may be asking something, so don't force it


def free(close: set[str]) -> dict:
    """Closes the background apps in `close`, then trims every idle process, which keeps running.

    Apps with a window and busy apps are never closed. What is in use or in front isn't trimmed:
    that only makes it slow, and it takes the RAM back at once.
    """
    before = ram()[1]
    meter = Meter()
    time.sleep(1)  # to see who is busy
    apps = meter.measure()
    chosen = [app for app in apps.values() if app.name in close and app.can_close]
    busy = [app.name for app in chosen if app.cpu > BUSY]
    closed = [app.name for app in chosen if app.cpu <= BUSY and meter.close(app)]
    if closed:
        meter.refresh()
        time.sleep(1)
        meter.refresh()
    front = meter.processes.get(owner(user.GetForegroundWindow() or 0))
    trimmed = 0
    for process in meter.processes.values():
        in_use = process.recent >= IDLE or (front and process.app == front.app)
        if not in_use and process.working > 5 * MB and process.pid != os.getpid():
            trimmed += with_process(process, SET_QUOTA, psapi.EmptyWorkingSet)
    return {"before": before, "closed": closed, "busy": busy, "trimmed": trimmed}


if __name__ == "__main__":
    meter = Meter()
    time.sleep(1)
    found = meter.measure()
    total, used = ram()
    print(f"{used / GB:.1f} of {total / GB:.1f} GB used\n")
    for app in sorted(found.values(), key=lambda a: -a.bytes)[:25]:
        note = "open" if app.open else "can close" if app.can_close else ""
        print(f"{app.name:32}{app.bytes / GB:6.2f} GB {app.cpu:5.1f}% CPU  {note}")
