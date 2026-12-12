#!/usr/bin/env python3
"""
VNC AutoTyper v2 — gõ nội dung vào TigerVNC (hoặc cửa sổ bất kỳ) bằng bàn phím giả lập,
dùng khi clipboard không đồng bộ được với server.

Tính năng:
  • Engine SendInput (Win32) — không phụ thuộc pyautogui, tự xử lý Shift.
  • Tự TẠM TẮT bộ gõ tiếng Việt (UniKey / EVKey / OpenKey / GoTiengViet…) khi gõ, xong tự bật lại.
  • Chọn cửa sổ đích (tự nhận TigerVNC) hoặc chế độ đếm ngược.
  • Phím tắt toàn cục: đứng trong VNC bấm Ctrl+Alt+V để gõ nội dung trong editor.
  • An toàn: Esc để dừng, rê chuột góc trên-trái, tự dừng nếu cửa sổ đích mất focus, gõ tiếp từ chỗ dừng.
  • Đánh dấu ký tự không gõ được (đỏ) / sẽ tự chuyển sang ASCII (vàng), lịch sử, giao diện Dark/Light.

Cài đặt:  pip install customtkinter psutil
Chạy:     pythonw vnc_autotyper.py
"""

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import datetime
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

try:
    import customtkinter as ctk
except ImportError:
    raise SystemExit("Thiếu thư viện. Chạy: pip install customtkinter psutil")

try:
    import psutil
except ImportError:
    psutil = None

APP_NAME = "VNC AutoTyper"
VERSION = "2.2"
IS_WIN = sys.platform == "win32"

# ----------------------------------------------------------------------------- paths
if IS_WIN:
    DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "VNCAutoTyper")
else:
    DATA_DIR = os.path.join(os.path.expanduser("~"), ".vnc_autotyper")
os.makedirs(DATA_DIR, exist_ok=True)
CFG_FILE = os.path.join(DATA_DIR, "config.json")
HIST_FILE = os.path.join(DATA_DIR, "history.json")
IME_STATE_FILE = os.path.join(DATA_DIR, "ime_state.json")


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ----------------------------------------------------------------------------- text rules
TYPABLE = set(chr(c) for c in range(32, 127)) | {"\n", "\t"}
SMART_MAP = {
    "“": '"', "”": '"', "„": '"', "″": '"',
    "‘": "'", "’": "'", "‚": "'", "′": "'",
    "–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-",
    "…": "...", " ": " ", " ": " ", " ": " ", "　": " ",
    "​": "", "﻿": "", "•": "*", "×": "x",
}


def prepare_text(src, opt):
    """Chuẩn hoá text theo tuỳ chọn. Trả về (text_sẽ_gõ, số_ký_tự_bị_bỏ)."""
    s = src.replace("\r\n", "\n").replace("\r", "\n")
    if opt["smart_ascii"]:
        s = "".join(SMART_MAP.get(c, c) for c in s)
    if opt["tab_spaces"]:
        s = s.replace("\t", "    ")
    if opt["strip_indent"]:
        s = "\n".join(line.lstrip(" \t") for line in s.split("\n"))
    if opt["trailing_enter"] and s and not s.endswith("\n"):
        s += "\n"
    kept = "".join(c for c in s if c in TYPABLE)
    return kept, len(s) - len(kept)


# ----------------------------------------------------------------------------- Win32 layer
VK_RETURN, VK_TAB, VK_SHIFT, VK_CONTROL, VK_MENU = 0x0D, 0x09, 0x10, 0x11, 0x12
VK_CAPITAL, VK_ESCAPE, VK_LWIN, VK_RWIN = 0x14, 0x1B, 0x5B, 0x5C
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
HK_MAIN, HK_ESC = 1, 2
HOTKEY_PRESETS = {
    "Ctrl+Alt+V": (MOD_CONTROL | MOD_ALT, 0x56),
    "Ctrl+Shift+F9": (MOD_CONTROL | MOD_SHIFT, 0x78),
    "Ctrl+Alt+Insert": (MOD_CONTROL | MOD_ALT, 0x2D),
    "F9": (0, 0x78),
    "Pause/Break": (0, 0x13),
}


class Win:
    """Bọc các API Windows cần dùng. Trên OS khác chỉ là stub (để mở được giao diện)."""
    ok = IS_WIN

    def __init__(self):
        if not IS_WIN:
            return
        from ctypes import wintypes as wt
        self.wt = wt
        u = self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.shell32 = ctypes.WinDLL("shell32")
        try:
            self.dwm = ctypes.WinDLL("dwmapi")
        except OSError:
            self.dwm = None
        try:
            self.winmm = ctypes.WinDLL("winmm")
        except OSError:
            self.winmm = None

        ULONG_PTR = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                        ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                        ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wt.DWORD), ("u", _U)]

        self.KEYBDINPUT, self.INPUT = KEYBDINPUT, INPUT
        HWND = ctypes.c_void_p
        self.WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, HWND, wt.LPARAM)

        u.SendInput.argtypes = (wt.UINT, ctypes.c_void_p, ctypes.c_int)
        u.VkKeyScanW.argtypes = (wt.WCHAR,)
        u.VkKeyScanW.restype = ctypes.c_short
        u.VkKeyScanExW.argtypes = (wt.WCHAR, ctypes.c_void_p)
        u.VkKeyScanExW.restype = ctypes.c_short
        u.MapVirtualKeyW.argtypes = (wt.UINT, wt.UINT)
        u.MapVirtualKeyExW.argtypes = (wt.UINT, wt.UINT, ctypes.c_void_p)
        u.LoadKeyboardLayoutW.argtypes = (wt.LPCWSTR, wt.UINT)
        u.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        u.GetKeyboardLayout.argtypes = (wt.DWORD,)
        u.GetKeyboardLayout.restype = ctypes.c_void_p
        u.ActivateKeyboardLayout.argtypes = (ctypes.c_void_p, wt.UINT)
        u.ActivateKeyboardLayout.restype = ctypes.c_void_p
        u.PostMessageW.argtypes = (ctypes.c_void_p, wt.UINT, wt.WPARAM, ctypes.c_void_p)
        u.GetForegroundWindow.restype = HWND
        for fn in ("SetForegroundWindow", "IsIconic", "IsWindow", "IsWindowVisible",
                   "GetWindowTextLengthW", "BringWindowToTop"):
            getattr(u, fn).argtypes = (HWND,)
        u.ShowWindow.argtypes = (HWND, ctypes.c_int)
        u.GetWindowTextW.argtypes = (HWND, wt.LPWSTR, ctypes.c_int)
        u.GetWindowThreadProcessId.argtypes = (HWND, ctypes.c_void_p)
        u.GetWindow.argtypes = (HWND, wt.UINT)
        u.GetWindow.restype = HWND
        u.EnumWindows.argtypes = (self.WNDENUMPROC, wt.LPARAM)
        u.GetAsyncKeyState.restype = ctypes.c_short
        u.GetKeyState.restype = ctypes.c_short
        u.RegisterHotKey.argtypes = (HWND, ctypes.c_int, wt.UINT, wt.UINT)
        u.UnregisterHotKey.argtypes = (HWND, ctypes.c_int)
        u.GetMessageW.argtypes = (ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT)
        u.PeekMessageW.argtypes = (ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT, wt.UINT)
        u.PostThreadMessageW.argtypes = (wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.shell32.ShellExecuteW.argtypes = (HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int)
        self.shell32.ShellExecuteW.restype = ctypes.c_void_p
        self.pid = os.getpid()
        try:
            self.us_hkl = u.LoadKeyboardLayoutW("00000409", 0)   # English (US)
        except Exception:
            self.us_hkl = None

    # ---- keyboard
    def _ki(self, vk, up):
        i = self.INPUT()
        i.type = 1
        scan = (self.user32.MapVirtualKeyExW(vk, 0, self.us_hkl) if self.us_hkl
                else self.user32.MapVirtualKeyW(vk, 0))
        i.ki = self.KEYBDINPUT(vk, scan, 0x2 if up else 0, 0, 0)
        return i

    def send(self, seq):
        arr = (self.INPUT * len(seq))(*[self._ki(v, up) for v, up in seq])
        self.user32.SendInput(len(seq), arr, ctypes.sizeof(self.INPUT))

    def char_seq(self, ch):
        if ch == "\n":
            return [(VK_RETURN, False), (VK_RETURN, True)]
        if ch == "\t":
            return [(VK_TAB, False), (VK_TAB, True)]
        r = self.user32.VkKeyScanExW(ch, self.us_hkl) if self.us_hkl else self.user32.VkKeyScanW(ch)
        if r == -1:
            return None
        vk, sh = r & 0xFF, (r >> 8) & 0xFF
        if vk == 0xFF or sh & 0x38:
            return None
        mods = [m for bit, m in ((1, VK_SHIFT), (2, VK_CONTROL), (4, VK_MENU)) if sh & bit]
        return [(m, False) for m in mods] + [(vk, False), (vk, True)] + [(m, True) for m in reversed(mods)]

    # ---- keyboard layout (chặn bộ gõ Telex có sẵn của Windows / layout Vietnamese)
    def get_layout(self, h):
        return self.user32.GetKeyboardLayout(self.user32.GetWindowThreadProcessId(h, None)) or 0

    def set_layout(self, h, hkl):
        if h and hkl:
            self.user32.PostMessageW(h, 0x0050, 0, hkl)          # WM_INPUTLANGCHANGEREQUEST

    def own_layout(self, hkl=None):
        """Đổi layout của thread hiện tại (thread giao diện). Trả về layout cũ."""
        old = self.user32.GetKeyboardLayout(0)
        if hkl:
            self.user32.ActivateKeyboardLayout(hkl, 0)
        return old

    def tap(self, vk):
        self.send([(vk, False), (vk, True)])

    def modifiers_down(self):
        return any(self.user32.GetAsyncKeyState(k) & 0x8000
                   for k in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN))

    def caps_on(self):
        return bool(self.user32.GetKeyState(VK_CAPITAL) & 1)

    def cursor_in_corner(self):
        pt = self.wt.POINT()
        self.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x <= 2 and pt.y <= 2

    def hi_res_timer(self, on):
        if self.winmm:
            (self.winmm.timeBeginPeriod if on else self.winmm.timeEndPeriod)(1)

    # ---- windows
    def foreground(self):
        return self.user32.GetForegroundWindow() or 0

    def is_window(self, h):
        return bool(h) and bool(self.user32.IsWindow(h))

    def window_pid(self, h):
        pid = self.wt.DWORD()
        self.user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return pid.value

    def is_own(self, h):
        return bool(h) and self.window_pid(h) == self.pid

    def title(self, h):
        n = self.user32.GetWindowTextLengthW(h)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        self.user32.GetWindowTextW(h, buf, n + 1)
        return buf.value.strip()

    def list_windows(self):
        res = []

        def cb(h, _):
            if not h or not self.user32.IsWindowVisible(h) or self.user32.GetWindow(h, 4):
                return True
            if self.dwm:
                cloaked = ctypes.c_int(0)
                self.dwm.DwmGetWindowAttribute(ctypes.c_void_p(h), 14, ctypes.byref(cloaked), 4)
                if cloaked.value:
                    return True
            t = self.title(h)
            if t and t != "Program Manager" and not self.is_own(h):
                res.append((h, t))
            return True

        self.user32.EnumWindows(self.WNDENUMPROC(cb), 0)
        return res

    def activate(self, h):
        u = self.user32
        if u.IsIconic(h):
            u.ShowWindow(h, 9)
        if not u.SetForegroundWindow(h):
            self.tap(VK_MENU)              # mẹo mở khoá foreground
            u.SetForegroundWindow(h)
        u.BringWindowToTop(h)
        for _ in range(40):
            if self.foreground() == h:
                return True
            time.sleep(0.025)
        return False

    # ---- process / elevation
    def is_admin(self):
        try:
            return bool(self.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def shell_run(self, exe, params="", cwd=None, verb="open"):
        r = self.shell32.ShellExecuteW(None, verb, exe, params, cwd, 1)
        return (r or 0) > 32

    def relaunch_as_admin(self):
        if getattr(sys, "frozen", False):
            exe, params = sys.executable, subprocess.list2cmdline(sys.argv[1:])
        else:
            exe = sys.executable.replace("python.exe", "pythonw.exe")
            params = subprocess.list2cmdline([os.path.abspath(__file__)] + sys.argv[1:])
        return self.shell_run(exe, params, verb="runas")


win = Win()


# ----------------------------------------------------------------------------- Hotkeys
class HotkeyManager(threading.Thread):
    """RegisterHotKey chạy trong thread riêng có message loop."""
    WM_HOTKEY, WM_CMD, WM_QUIT = 0x0312, 0x8001, 0x0012

    def __init__(self, callback):
        super().__init__(daemon=True)
        self.cb, self.tid, self.q, self.ready = callback, 0, queue.Queue(), threading.Event()

    def run(self):
        u, wt = win.user32, win.wt
        self.tid = win.kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self.ready.set()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == self.WM_HOTKEY:
                try:
                    self.cb(int(msg.wParam))
                except Exception:
                    pass
            elif msg.message == self.WM_CMD:
                while True:
                    try:
                        op, hid, mods, vk, evt, box = self.q.get_nowait()
                    except queue.Empty:
                        break
                    u.UnregisterHotKey(None, hid)
                    box.append(bool(u.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk)) if op == "reg" else True)
                    evt.set()

    def _cmd(self, op, hid, mods=0, vk=0):
        if not self.ready.wait(2):
            return False
        evt, box = threading.Event(), []
        self.q.put((op, hid, mods, vk, evt, box))
        win.user32.PostThreadMessageW(self.tid, self.WM_CMD, 0, 0)
        evt.wait(1.5)
        return box[0] if box else False

    def register(self, hid, mods, vk):
        return self._cmd("reg", hid, mods, vk)

    def unregister(self, hid):
        self._cmd("unreg", hid)

    def stop(self):
        if self.tid:
            win.user32.PostThreadMessageW(self.tid, self.WM_QUIT, 0, 0)


# ----------------------------------------------------------------------------- IME manager
IME_PREFIXES = (("unikey", "UniKey"), ("evkey", "EVKey"), ("openkey", "OpenKey"),
                ("gotiengviet", "GoTiengViet"), ("vietkey", "Vietkey"))


def ime_label(proc_name):
    """'UniKeyNT.exe', 'unikey43RC5-win64.exe', 'EVKey64.exe'… -> tên bộ gõ, hoặc None."""
    n = (proc_name or "").lower()
    if not n.endswith(".exe"):
        return None
    for pre, label in IME_PREFIXES:
        if n.startswith(pre):
            return label
    return None


class ImeManager:
    """Tạm đóng bộ gõ tiếng Việt rồi mở lại đúng đường dẫn/tham số cũ.

    • Bật lại TRỄ (mặc định 2.5 s) và huỷ nếu có lượt gõ mới -> không còn cảnh
      bộ gõ vừa được mở lại thì lượt gõ kế tiếp đã bắt đầu (UniKey bật lên giữa chừng).
    • Thread-safe: worker, watchdog và timer cùng gọi được.
    """

    def __init__(self):
        self.available = IS_WIN and psutil is not None
        self.suspended = []
        self.lock = threading.RLock()
        self._timer = None
        self.manual_hold = False        # người dùng bấm "Tắt bộ gõ" -> giữ tắt tới khi bấm "Bật lại"

    def running(self):
        if not self.available:
            return []
        out = []
        for p in psutil.process_iter(["name"]):
            if ime_label(p.info.get("name")) and p.pid != os.getpid():
                out.append(p)
        return out

    def running_names(self):
        return sorted({ime_label(p.info.get("name")) for p in self.running()})

    def cancel_restore(self):
        with self.lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None

    def schedule_restore(self, delay=2.5):
        with self.lock:
            self.cancel_restore()
            if self.suspended:
                self._timer = threading.Timer(delay, self.restore)
                self._timer.daemon = True
                self._timer.start()

    def suspend(self):
        """Đóng mọi bộ gõ đang chạy. Trả về danh sách tên không tắt được (do quyền)."""
        with self.lock:
            self.cancel_restore()
            denied = []
            for p in self.running():
                try:
                    exe = p.exe()
                except Exception:
                    exe = None
                try:
                    cmd = p.cmdline() or ([exe] if exe else [])
                except Exception:
                    cmd = [exe] if exe else []
                try:
                    cwd = p.cwd()
                except Exception:
                    cwd = os.path.dirname(exe) if exe else None
                name = ime_label(p.info.get("name")) or "bộ gõ"
                try:
                    p.kill()
                    try:
                        p.wait(2)
                    except psutil.TimeoutExpired:
                        pass
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied:
                    denied.append(name)
                    continue
                if exe and not any(it["exe"].lower() == exe.lower() for it in self.suspended):
                    self.suspended.append({"name": name, "exe": exe, "cmd": cmd, "cwd": cwd})
            save_json(IME_STATE_FILE, self.suspended)
            return denied

    def restore(self):
        with self.lock:
            self._timer = None
            self.manual_hold = False
            names = []
            running = {(p.info.get("name") or "").lower() for p in self.running()}
            for it in self.suspended:
                if os.path.basename(it["exe"]).lower() in running:
                    continue
                try:
                    subprocess.Popen(it["cmd"] or [it["exe"]], cwd=it["cwd"] or None,
                                     creationflags=0x00000008 | 0x00000200, close_fds=True)
                except OSError as e:
                    if getattr(e, "winerror", None) == 740:      # cần quyền admin -> UAC
                        win.shell_run(it["exe"], subprocess.list2cmdline(it["cmd"][1:]), it["cwd"], "runas")
                    else:
                        win.shell_run(it["exe"], "", it["cwd"])
                names.append(it["name"])
            self.suspended = []
            try:
                os.remove(IME_STATE_FILE)
            except OSError:
                pass
            return names

    def recover_after_crash(self):
        data = load_json(IME_STATE_FILE, [])
        if data and self.available:
            self.suspended = data
            return self.restore()
        return []


# ----------------------------------------------------------------------------- App
DEFAULTS = {
    "char_ms": 8, "line_ms": 80, "countdown": 3, "preset": "Vừa",
    "smart_ascii": True, "strip_indent": False, "tab_spaces": False, "trailing_enter": False,
    "auto_ime": True, "ime_mode": "auto", "auto_caps": True, "focus_guard": True,
    "hotkey_enabled": True, "hotkey": "Ctrl+Alt+V",
    "theme": "Dark", "last_target": "", "geometry": "1220x740", "pinned": False,
}
PRESETS = {"Nhanh": (3, 40), "Vừa": (8, 80), "An toàn": (20, 250)}
IME_MODES = {"Tự động": "auto", "Thủ công": "manual", "Bỏ qua": "off"}
IME_MODE_HELP = {
    "auto": "Tự tắt bộ gõ khi gõ, gõ xong tự bật lại.",
    "manual": "Bạn tự bấm Tắt / Bật lại. App chỉ kiểm tra,\nphím còn bị đổi thì không gõ.",
    "off": "Không đụng tới bộ gõ, không kiểm tra.\n(Chỉ dùng khi chắc chắn bộ gõ đang ở chế độ E.)",
}
COUNTDOWN_LABEL = "⏱  Đếm ngược — tự click vào cửa sổ"

ACCENT = ("#2563eb", "#3b82f6")
OK, WARN, ERR, MUTED = "#22a06b", "#d99a1e", "#e5534b", ("gray45", "gray60")
CARD = ("#ffffff", "#232427")
PANEL = ("#f3f4f6", "#1a1b1e")
SIDEBAR = ("#e9ebef", "#141518")


class App(ctk.CTk):
    def __init__(self):
        cfg = load_json(CFG_FILE, {})
        cfg = cfg if isinstance(cfg, dict) else {}
        self.cfg = {**DEFAULTS, **cfg}
        if "ime_mode" not in cfg:                               # cấu hình từ bản cũ
            self.cfg["ime_mode"] = "auto" if cfg.get("auto_ime", True) else "off"
        if self.cfg["ime_mode"] not in IME_MODES.values():
            self.cfg["ime_mode"] = "auto"
        ctk.set_appearance_mode(self.cfg["theme"])
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=PANEL)
        self.title(f"{APP_NAME}")
        self.geometry(self.cfg["geometry"])
        self.minsize(1040, 640)
        try:
            self.iconbitmap(resource_path("icon.ico"))
        except Exception:
            pass

        self.ui_q = queue.Queue()
        self.stop_evt = threading.Event()
        self.stop_reason = None
        self.worker = None
        self.resume = None             # (text_còn_lại, hwnd)
        self.win_map = {}
        self.history = load_json(HIST_FILE, [])
        if not isinstance(self.history, list):
            self.history = []
        self.ime = ImeManager()
        self.hotkeys = None
        self._hl_job = None
        self.gutter_fg = "#5c6370"

        fams = set(tkfont.families())
        mono = next((f for f in ("Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono")
                     if f in fams), "Courier")
        self.f_mono = tkfont.Font(family=mono, size=11)
        self.f_gutter = tkfont.Font(family=mono, size=10)
        self.f_title = ctk.CTkFont(size=17, weight="bold")
        self.f_h = ctk.CTkFont(size=12, weight="bold")
        self.f_s = ctk.CTkFont(size=11)
        self.f_b = ctk.CTkFont(size=13)

        self._build()
        self._apply_editor_theme()
        self._render_history()
        self._refresh_windows(initial=True)

        if win.ok:
            self.hotkeys = HotkeyManager(self._on_hotkey_thread)
            self.hotkeys.start()
            self._apply_hotkey()
        restored = self.ime.recover_after_crash()
        if restored:
            self._status(f"Đã bật lại {', '.join(restored)} sau lần thoát bất thường.", "ok")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind_all("<Control-o>", lambda e: self._open_file())
        self.bind_all("<Control-p>", lambda e: self._toggle_pin())
        if self.cfg["pinned"]:
            self.after(200, lambda: self._toggle_pin(True))
        self.after(50, self._pump)
        self.after(500, self._poll)

    # ================================================================== UI build
    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_main()
        self._build_settings()
        self._build_actionbar()

    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, width=230, corner_radius=0, fg_color=SIDEBAR)
        sb.grid(row=0, column=0, rowspan=2, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_rowconfigure(3, weight=1)
        sb.grid_columnconfigure(0, weight=1)

        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.grid(row=0, column=0, sticky="ew", padx=16, pady=(18, 4))
        badge = ctk.CTkLabel(logo, text="⌨", width=38, height=38, corner_radius=10,
                             fg_color=ACCENT, text_color="white", font=ctk.CTkFont(size=20))
        badge.pack(side="left")
        tbox = ctk.CTkFrame(logo, fg_color="transparent")
        tbox.pack(side="left", padx=10)
        ctk.CTkLabel(tbox, text=APP_NAME, font=self.f_title, anchor="w").pack(anchor="w")
        ctk.CTkLabel(tbox, text=f"v{VERSION} · gõ thay clipboard", font=self.f_s,
                     text_color=MUTED, anchor="w").pack(anchor="w")

        hdr = ctk.CTkFrame(sb, fg_color="transparent")
        hdr.grid(row=2, column=0, sticky="ew", padx=16, pady=(18, 4))
        ctk.CTkLabel(hdr, text="LỊCH SỬ", font=self.f_h, text_color=MUTED).pack(side="left")
        ctk.CTkButton(hdr, text="Xoá hết", width=60, height=22, font=self.f_s,
                      fg_color="transparent", hover_color=("gray80", "gray25"), text_color=MUTED,
                      command=self._clear_history).pack(side="right")

        self.hist_frame = ctk.CTkScrollableFrame(sb, fg_color="transparent")
        self.hist_frame.grid(row=3, column=0, sticky="nsew", padx=8)

        foot = ctk.CTkFrame(sb, fg_color="transparent")
        foot.grid(row=4, column=0, sticky="ew", padx=16, pady=14)
        self.ime_chip = ctk.CTkLabel(foot, text="● Bộ gõ: …", font=self.f_s, anchor="w")
        self.ime_chip.pack(fill="x")
        self.hk_chip = ctk.CTkLabel(foot, text="● Phím tắt: …", font=self.f_s, anchor="w")
        self.hk_chip.pack(fill="x")
        if win.ok and win.is_admin():
            ctk.CTkLabel(foot, text="🛡 Đang chạy quyền Admin", font=self.f_s,
                         text_color=OK, anchor="w").pack(fill="x")
        elif win.ok:
            ctk.CTkButton(foot, text="🛡 Chạy lại với quyền Admin", height=28, font=self.f_s,
                          fg_color="transparent", border_width=1, border_color=("gray70", "gray30"),
                          text_color=("gray20", "gray85"), hover_color=("gray85", "gray22"),
                          command=self._relaunch_admin).pack(fill="x", pady=(8, 0))
        row = ctk.CTkFrame(foot, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(row, text="Giao diện", font=self.f_s, text_color=MUTED).pack(side="left")
        self.theme_menu = ctk.CTkSegmentedButton(row, values=["Dark", "Light"], font=self.f_s,
                                                 command=self._set_theme)
        self.theme_menu.set(self.cfg["theme"] if self.cfg["theme"] in ("Dark", "Light") else "Dark")
        self.theme_menu.pack(side="right")

    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=(16, 8), pady=(16, 8))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=1)

        tb = ctk.CTkFrame(main, fg_color="transparent")
        tb.grid(row=0, column=0, sticky="ew")
        btn = dict(height=32, font=self.f_b, corner_radius=8, fg_color=CARD,
                   text_color=("gray15", "gray90"), hover_color=("gray88", "gray25"),
                   border_width=1, border_color=("gray80", "gray28"))
        ctk.CTkButton(tb, text="📂  Mở file", width=104, command=self._open_file, **btn).pack(side="left")
        ctk.CTkButton(tb, text="📋  Dán", width=84, command=self._paste, **btn).pack(side="left", padx=6)
        ctk.CTkButton(tb, text="🗑  Xoá", width=84, command=self._clear_text, **btn).pack(side="left")
        self.btn_pin_style = btn
        self.btn_pin = ctk.CTkButton(tb, text="📌  Ghim", width=96, command=self._toggle_pin, **btn)
        self.btn_pin.pack(side="right")

        tg = ctk.CTkFrame(main, fg_color=CARD, corner_radius=10, border_width=1,
                          border_color=("gray85", "gray25"))
        tg.grid(row=1, column=0, sticky="ew", pady=10)
        ctk.CTkLabel(tg, text="🎯  Cửa sổ đích", font=self.f_h).pack(side="left", padx=(12, 8), pady=8)
        self.target_menu = ctk.CTkOptionMenu(tg, values=[COUNTDOWN_LABEL], font=self.f_b,
                                             dynamic_resizing=False, height=30,
                                             command=lambda v: self.cfg.__setitem__("last_target", v))
        self.target_menu.pack(side="left", fill="x", expand=True, pady=8)
        ctk.CTkButton(tg, text="⟳", width=34, height=30, font=self.f_b, fg_color="transparent",
                      hover_color=("gray85", "gray25"), text_color=("gray20", "gray85"),
                      command=self._refresh_windows).pack(side="left", padx=8)

        ed = ctk.CTkFrame(main, fg_color=CARD, corner_radius=10, border_width=1,
                          border_color=("gray85", "gray25"))
        ed.grid(row=2, column=0, sticky="nsew")
        ed.grid_rowconfigure(0, weight=1)
        ed.grid_columnconfigure(1, weight=1)
        self.gutter = tk.Canvas(ed, width=46, highlightthickness=0, bd=0)
        self.gutter.grid(row=0, column=0, sticky="ns", padx=(6, 0), pady=6)
        self.text = tk.Text(ed, wrap="none", undo=True, font=self.f_mono, bd=0, highlightthickness=0,
                            padx=10, pady=6, relief="flat", tabs=(self.f_mono.measure("    "),))
        self.text.grid(row=0, column=1, sticky="nsew", pady=6)
        self.vbar = ctk.CTkScrollbar(ed, command=self._yview)
        self.vbar.grid(row=0, column=2, sticky="ns", padx=(0, 4), pady=6)
        hbar = ctk.CTkScrollbar(ed, orientation="horizontal", command=self.text.xview)
        hbar.grid(row=1, column=1, sticky="ew", padx=(0, 4), pady=(0, 4))
        self.text.configure(yscrollcommand=self._on_yscroll, xscrollcommand=hbar.set)
        self.text.bind("<<Modified>>", self._on_modified)
        self.text.bind("<Configure>", lambda e: self._redraw_gutter())
        self.text.bind("<Control-Return>", lambda e: (self.start(), "break")[1])
        self.text.bind("<Control-a>", lambda e: (self.text.tag_add("sel", "1.0", "end-1c"), "break")[1])

        lg = ctk.CTkFrame(main, fg_color="transparent")
        lg.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        for color, txt in (((ERR), "không gõ được – sẽ bỏ qua"), ((WARN), "sẽ tự đổi sang ASCII")):
            ctk.CTkLabel(lg, text="■", text_color=color, font=self.f_s).pack(side="left")
            ctk.CTkLabel(lg, text=txt, text_color=MUTED, font=self.f_s).pack(side="left", padx=(3, 14))
        self.info = ctk.CTkLabel(lg, text="", font=self.f_s, text_color=MUTED)
        self.info.pack(side="right")

    def _build_settings(self):
        sp = ctk.CTkScrollableFrame(self, width=300, fg_color="transparent")
        sp.grid(row=0, column=2, sticky="nsew", padx=(0, 12), pady=(10, 8))
        sp.grid_columnconfigure(0, weight=1)

        def card(title):
            c = ctk.CTkFrame(sp, fg_color=CARD, corner_radius=10, border_width=1,
                             border_color=("gray85", "gray25"))
            c.pack(fill="x", pady=6, padx=2)
            ctk.CTkLabel(c, text=title, font=self.f_h, anchor="w").pack(fill="x", padx=14, pady=(12, 6))
            return c

        c = card("⌨  Bộ gõ tiếng Việt (UniKey/EVKey…)")
        self.ime_mode = ctk.CTkSegmentedButton(c, values=list(IME_MODES), font=self.f_s,
                                               command=self._set_ime_mode)
        self.ime_mode.set(next(k for k, v in IME_MODES.items() if v == self.cfg["ime_mode"]))
        self.ime_mode.pack(fill="x", padx=14, pady=(0, 4))
        self.ime_help = ctk.CTkLabel(c, text=IME_MODE_HELP[self.cfg["ime_mode"]], font=self.f_s,
                                     text_color=MUTED, justify="left", anchor="w")
        self.ime_help.pack(fill="x", padx=14, pady=(0, 6))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 4))
        row.grid_columnconfigure((0, 1), weight=1)
        ob = dict(height=30, font=self.f_s, corner_radius=8)
        self.btn_ime_off = ctk.CTkButton(row, text="⏻  Tắt bộ gõ", fg_color="#c0392b", hover_color="#a93226",
                                         command=self._manual_ime_off, **ob)
        self.btn_ime_off.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.btn_ime_on = ctk.CTkButton(row, text="↺  Bật lại", fg_color=OK, hover_color="#1b8458",
                                        state="disabled", command=self._manual_ime_on, **ob)
        self.btn_ime_on.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ctk.CTkButton(c, text="🔍  Kiểm tra bộ gõ", height=30, font=self.f_s, fg_color="transparent",
                      border_width=1, border_color=("gray70", "gray30"), text_color=("gray15", "gray90"),
                      hover_color=("gray88", "gray25"), command=self._check_ime).pack(fill="x", padx=14, pady=(4, 14))

        c = card("⚡  Tốc độ gõ")
        self.preset = ctk.CTkSegmentedButton(c, values=list(PRESETS) + ["Tuỳ chỉnh"],
                                             font=self.f_s, command=self._set_preset)
        self.preset.set(self.cfg["preset"])
        self.preset.pack(fill="x", padx=14, pady=(0, 6))
        self.sl = {}
        self._slider(c, "Delay mỗi ký tự", "char_ms", 0, 60, "{} ms")
        self._slider(c, "Delay mỗi dòng", "line_ms", 0, 1000, "{} ms")
        self._slider(c, "Đếm ngược", "countdown", 0, 10, "{} s")
        ctk.CTkLabel(c, text="Server chậm / mất ký tự → chọn “An toàn”.\nDán lệnh vào shell ICC2/Innovus → tăng delay dòng.",
                     font=self.f_s, text_color=MUTED, justify="left", anchor="w").pack(fill="x", padx=14, pady=(0, 12))

        c = card("📝  Xử lý văn bản")
        self.sw = {}
        self._switch(c, "Đổi “ ” ‘ ’ – … sang ASCII", "smart_ascii")
        self._switch(c, "Bỏ thụt đầu dòng (editor auto-indent)", "strip_indent")
        self._switch(c, "Tab → 4 dấu cách", "tab_spaces")
        self._switch(c, "Nhấn Enter ở cuối", "trailing_enter", last=True)

        c = card("🛡  An toàn & hệ thống")
        self._switch(c, "Tự tắt Caps Lock khi gõ", "auto_caps")
        self._switch(c, "Dừng nếu cửa sổ đích mất focus", "focus_guard")
        self._switch(c, "Phím tắt toàn cục", "hotkey_enabled", cmd=self._apply_hotkey)
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(2, 6))
        ctk.CTkLabel(row, text="Tổ hợp", font=self.f_s).pack(side="left")
        self.hk_menu = ctk.CTkOptionMenu(row, values=list(HOTKEY_PRESETS), width=150, font=self.f_s,
                                         command=self._set_hotkey)
        self.hk_menu.set(self.cfg["hotkey"] if self.cfg["hotkey"] in HOTKEY_PRESETS else "Ctrl+Alt+V")
        self.hk_menu.pack(side="right")
        ctk.CTkLabel(c, text="Đứng trong cửa sổ VNC, bấm tổ hợp phím\nđể gõ ngay nội dung trong editor.",
                     font=self.f_s, text_color=MUTED, justify="left", anchor="w").pack(fill="x", padx=14, pady=(0, 14))

    def _build_actionbar(self):
        bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=86, border_width=0)
        bar.grid(row=1, column=1, columnspan=2, sticky="ew")
        bar.grid_columnconfigure(4, weight=1)
        self.btn_go = ctk.CTkButton(bar, text="▶   Gõ vào VNC", width=180, height=44, corner_radius=10,
                                    font=ctk.CTkFont(size=14, weight="bold"), fg_color=ACCENT,
                                    command=self.start)
        self.btn_go.grid(row=0, column=0, rowspan=2, padx=(16, 6), pady=18)
        sec = dict(height=44, corner_radius=10, font=self.f_b, fg_color="transparent", border_width=1,
                   border_color=("gray70", "gray30"), text_color=("gray15", "gray90"),
                   hover_color=("gray88", "gray25"))
        self.btn_sel = ctk.CTkButton(bar, text="Gõ phần chọn", width=120,
                                     command=lambda: self.start(selection=True), **sec)
        self.btn_sel.grid(row=0, column=1, rowspan=2, padx=6)
        self.btn_resume = ctk.CTkButton(bar, text="⏯  Gõ tiếp", width=110, state="disabled",
                                        command=self._resume, **sec)
        self.btn_resume.grid(row=0, column=2, rowspan=2, padx=6)
        self.btn_stop = ctk.CTkButton(bar, text="■  Dừng", width=96, height=44, corner_radius=10,
                                      font=self.f_b, fg_color="#c0392b", hover_color="#a93226",
                                      state="disabled", command=lambda: self.stop("user"))
        self.btn_stop.grid(row=0, column=3, rowspan=2, padx=(6, 16))
        st = ctk.CTkFrame(bar, fg_color="transparent")
        st.grid(row=0, column=4, sticky="sew", padx=(4, 18), pady=(16, 4))
        st.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(st, text="Sẵn sàng  ·  Ctrl+Enter: gõ  ·  Esc: dừng  ·  Ctrl+P: ghim",
                                   font=self.f_b, anchor="w")
        self.status.grid(row=0, column=0, sticky="w")
        self.stats = ctk.CTkLabel(st, text="", font=self.f_s, text_color=MUTED, anchor="e")
        self.stats.grid(row=0, column=1, sticky="e", padx=(12, 0))
        self.progress = ctk.CTkProgressBar(bar, height=8, corner_radius=4, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=1, column=4, sticky="new", padx=(4, 18), pady=(2, 16))

    def _slider(self, parent, label, key, lo, hi, fmt):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(4, 0))
        ctk.CTkLabel(row, text=label, font=self.f_s).pack(side="left")
        val = ctk.CTkLabel(row, text=fmt.format(self.cfg[key]), font=self.f_s, text_color=MUTED)
        val.pack(side="right")

        def changed(v, key=key, val=val, fmt=fmt):
            self.cfg[key] = int(round(float(v)))
            val.configure(text=fmt.format(self.cfg[key]))
            if key != "countdown":
                self._sync_preset()

        s = ctk.CTkSlider(parent, from_=lo, to=hi, number_of_steps=hi - lo, command=changed,
                          button_color=ACCENT, progress_color=ACCENT)
        s.set(self.cfg[key])
        s.pack(fill="x", padx=10, pady=(2, 8))
        self.sl[key] = (s, val, fmt)

    def _switch(self, parent, label, key, last=False, cmd=None):
        var = tk.BooleanVar(value=bool(self.cfg[key]))

        def changed():
            self.cfg[key] = var.get()
            if key == "smart_ascii":
                self._schedule_highlight()
            if cmd:
                cmd()

        sw = ctk.CTkSwitch(parent, text=label, variable=var, font=self.f_s, command=changed,
                           progress_color=ACCENT)
        sw.pack(fill="x", padx=14, pady=(3, 12 if last else 3))
        self.sw[key] = var

    # ================================================================== editor
    def _apply_editor_theme(self):
        dark = ctk.get_appearance_mode() == "Dark"
        bg = "#232427" if dark else "#ffffff"
        self.text.configure(bg=bg, fg="#e6e6e6" if dark else "#1f2328",
                            insertbackground="#ffffff" if dark else "#000000",
                            selectbackground="#264f78" if dark else "#b6d4fe",
                            selectforeground="#ffffff" if dark else "#000000")
        self.gutter.configure(bg=bg)
        self.gutter_fg = "#5c6370" if dark else "#9aa1a9"
        self.text.tag_configure("bad", background="#7a2626" if dark else "#ffd2cf")
        self.text.tag_configure("conv", background="#5e4a12" if dark else "#fff0bf")
        self._redraw_gutter()

    def _set_theme(self, v):
        self.cfg["theme"] = v
        ctk.set_appearance_mode(v)
        self.after(30, self._apply_editor_theme)

    def _yview(self, *a):
        self.text.yview(*a)
        self._redraw_gutter()

    def _on_yscroll(self, *a):
        self.vbar.set(*a)
        self._redraw_gutter()

    def _redraw_gutter(self):
        c = self.gutter
        c.delete("all")
        last = int(self.text.index("end-1c").split(".")[0])
        w = max(36, self.f_gutter.measure(str(last)) + 16)
        if int(c.cget("width")) != w:
            c.configure(width=w)
        i = self.text.index("@0,0")
        while True:
            d = self.text.dlineinfo(i)
            if d is None:
                break
            c.create_text(w - 6, d[1] + 1, anchor="ne", text=i.split(".")[0],
                          fill=self.gutter_fg, font=self.f_gutter)
            nxt = self.text.index(f"{i}+1line")
            if nxt == i:
                break
            i = nxt

    def _on_modified(self, _=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self._redraw_gutter()
            self._schedule_highlight()

    def _schedule_highlight(self):
        if self._hl_job:
            self.after_cancel(self._hl_job)
        self._hl_job = self.after(200, self._highlight)

    def _highlight(self):
        self._hl_job = None
        t = self.text
        t.tag_remove("bad", "1.0", "end")
        t.tag_remove("conv", "1.0", "end")
        s = t.get("1.0", "end-1c")
        smart = self.cfg["smart_ascii"]
        bad = conv = 0
        line, col = 1, 0
        for ch in s:
            if ch == "\n":
                line, col = line + 1, 0
                continue
            if ch not in TYPABLE:
                if smart and ch in SMART_MAP:
                    t.tag_add("conv", f"{line}.{col}")
                    conv += 1
                else:
                    t.tag_add("bad", f"{line}.{col}")
                    bad += 1
            col += 1
        lines = s.count("\n") + 1 if s else 0
        parts = [f"{len(s):,} ký tự", f"{lines:,} dòng"]
        if conv:
            parts.append(f"{conv} sẽ đổi")
        if bad:
            parts.append(f"⚠ {bad} không gõ được")
        self.info.configure(text="  ·  ".join(parts), text_color=ERR if bad else MUTED)

    def _load_text(self, s):
        self.text.delete("1.0", "end")
        self.text.insert("1.0", s)
        self.text.edit_reset()
        self.text.focus_set()

    def _open_file(self):
        p = filedialog.askopenfilename(filetypes=[
            ("Script / text", "*.tcl *.sdc *.txt *.sh *.csh *.py *.v *.sv *.cfg *.mmmc *.tcsh"),
            ("Tất cả", "*.*")])
        if p:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                self._load_text(f.read())
            self._status(f"Đã mở {os.path.basename(p)}", "info")

    def _paste(self):
        try:
            self.text.insert("insert", self.clipboard_get())
        except tk.TclError:
            pass

    def _clear_text(self):
        self.text.delete("1.0", "end")

    # ================================================================== history
    def _add_history(self, s):
        s = s.rstrip("\n")
        if not s.strip():
            return
        self.history = [h for h in self.history if h.get("text") != s]
        self.history.insert(0, {"text": s, "ts": datetime.datetime.now().strftime("%d/%m %H:%M")})
        self.history = self.history[:40]
        save_json(HIST_FILE, self.history)
        self._render_history()

    def _render_history(self):
        for w in self.hist_frame.winfo_children():
            w.destroy()
        if not self.history:
            ctk.CTkLabel(self.hist_frame, text="Chưa có lịch sử.\nNội dung đã gõ sẽ hiện ở đây.",
                         font=self.f_s, text_color=MUTED, justify="left").pack(anchor="w", padx=8, pady=6)
            return
        normal, hover = ("#dfe2e7", "#1e1f23"), ("#d2d6dc", "#2a2c31")
        for i, it in enumerate(self.history):
            txt = it.get("text", "")
            first = next((l.strip() for l in txt.splitlines() if l.strip()), "(trống)")
            prev = first[:28] + ("…" if len(first) > 28 else "")
            row = ctk.CTkFrame(self.hist_frame, fg_color=normal, corner_radius=8)
            row.pack(fill="x", pady=3, padx=2)
            l1 = ctk.CTkLabel(row, text=prev, font=self.f_s, anchor="w")
            l1.pack(fill="x", padx=(10, 26), pady=(6, 0))
            l2 = ctk.CTkLabel(row, text=f"{it.get('ts', '')}  ·  {len(txt):,} ký tự", font=ctk.CTkFont(size=10),
                              text_color=MUTED, anchor="w")
            l2.pack(fill="x", padx=10, pady=(0, 6))
            x = ctk.CTkButton(row, text="✕", width=20, height=20, font=self.f_s, fg_color="transparent",
                              hover_color=("gray75", "gray30"), text_color=MUTED,
                              command=lambda i=i: self._del_history(i))
            x.place(relx=1.0, x=-4, y=4, anchor="ne")
            for w in (row, l1, l2):
                w.bind("<Button-1>", lambda e, t=txt: self._load_text(t))
                w.bind("<Enter>", lambda e, r=row: r.configure(fg_color=hover))
                w.bind("<Leave>", lambda e, r=row: r.configure(fg_color=normal))

    def _del_history(self, i):
        if 0 <= i < len(self.history):
            del self.history[i]
            save_json(HIST_FILE, self.history)
            self._render_history()

    def _clear_history(self):
        if self.history and messagebox.askyesno(APP_NAME, "Xoá toàn bộ lịch sử?"):
            self.history = []
            save_json(HIST_FILE, self.history)
            self._render_history()

    # ================================================================== settings handlers
    def _set_preset(self, name):
        self.cfg["preset"] = name
        if name in PRESETS:
            for key, v in zip(("char_ms", "line_ms"), PRESETS[name]):
                s, lab, fmt = self.sl[key]
                s.set(v)
                lab.configure(text=fmt.format(v))
                self.cfg[key] = v

    def _sync_preset(self):
        cur = (self.cfg["char_ms"], self.cfg["line_ms"])
        name = next((k for k, v in PRESETS.items() if v == cur), "Tuỳ chỉnh")
        self.cfg["preset"] = name
        self.preset.set(name)

    def _set_hotkey(self, v):
        self.cfg["hotkey"] = v
        self._apply_hotkey()

    def _apply_hotkey(self):
        if not self.hotkeys:
            self.hk_chip.configure(text="● Phím tắt: chỉ hỗ trợ Windows", text_color=MUTED)
            return
        self.hotkeys.unregister(HK_MAIN)
        if not self.cfg["hotkey_enabled"]:
            self.hk_chip.configure(text="● Phím tắt: tắt", text_color=MUTED)
            return
        mods, vk = HOTKEY_PRESETS.get(self.cfg["hotkey"], HOTKEY_PRESETS["Ctrl+Alt+V"])
        if self.hotkeys.register(HK_MAIN, mods, vk):
            self.hk_chip.configure(text=f"● Phím tắt: {self.cfg['hotkey']}", text_color=OK)
        else:
            self.hk_chip.configure(text=f"● {self.cfg['hotkey']} bị app khác chiếm", text_color=ERR)

    def _toggle_pin(self, state=None):
        on = (not self.cfg["pinned"]) if state is None else bool(state)
        self.cfg["pinned"] = on
        self.attributes("-topmost", on)
        if on:
            self.btn_pin.configure(text="📌  Đã ghim", fg_color=ACCENT, text_color="white",
                                   hover_color=("#1d4ed8", "#2563eb"), border_color=ACCENT)
        else:
            s = self.btn_pin_style
            self.btn_pin.configure(text="📌  Ghim", fg_color=s["fg_color"], text_color=s["text_color"],
                                   hover_color=s["hover_color"], border_color=s["border_color"])
        if state is None:
            self._status("Đã ghim cửa sổ luôn ở trên cùng." if on else "Đã bỏ ghim.", "info")

    def _relaunch_admin(self):
        if win.relaunch_as_admin():
            self._on_close()

    # ================================================================== windows list
    def _refresh_windows(self, initial=False):
        if not win.ok:
            return
        try:
            wins = win.list_windows()
        except Exception:
            return
        wins.sort(key=lambda w: (0 if "vnc" in w[1].lower() else 1, w[1].lower()))
        self.win_map, labels = {}, [COUNTDOWN_LABEL]
        for h, t in wins:
            lab = t if len(t) <= 70 else t[:67] + "…"
            if lab in self.win_map:
                lab = f"{lab}  #{h}"
            self.win_map[lab] = h
            labels.append(lab)
        self.target_menu.configure(values=labels)
        cur = self.target_menu.get()
        if cur not in labels or initial:
            pref = self.cfg.get("last_target", "")
            vnc = next((l for l in labels[1:] if "vnc" in l.lower()), None)
            pick = pref if pref in labels else (vnc or COUNTDOWN_LABEL)
            self.target_menu.set(pick)

    # ================================================================== status / pump
    def _status(self, msg, level="info"):
        color = {"info": ("gray20", "gray85"), "ok": OK, "warn": WARN, "err": ERR, "run": ACCENT}[level]
        self.status.configure(text=msg, text_color=color)

    def post(self, fn, *a):
        self.ui_q.put((fn, a))

    def _pump(self):
        try:
            while True:
                fn, a = self.ui_q.get_nowait()
                fn(*a)
        except queue.Empty:
            pass
        self.after(40, self._pump)

    def _poll(self):
        if not (self.worker and self.worker.is_alive()):
            if self.ime.available:
                names = self.ime.running_names()
                self.btn_ime_on.configure(state="normal" if self.ime.suspended else "disabled")
                if self.ime.manual_hold and not names:
                    sn = ", ".join(sorted({it["name"] for it in self.ime.suspended}))
                    self.ime_chip.configure(text=f"● {sn}: đang tắt (thủ công)", text_color=ACCENT)
                elif self.ime.suspended and not names:
                    sn = ", ".join(sorted({it["name"] for it in self.ime.suspended}))
                    self.ime_chip.configure(text=f"● {sn}: sẽ bật lại sau giây lát", text_color=WARN)
                elif names and self.cfg["ime_mode"] == "auto":
                    self.ime_chip.configure(text=f"● {', '.join(names)}: tự tắt khi gõ", text_color=WARN)
                elif names and self.cfg["ime_mode"] == "manual":
                    self.ime_chip.configure(text=f"● {', '.join(names)} đang chạy — nhớ để chế độ E", text_color=WARN)
                elif names:
                    self.ime_chip.configure(text=f"● {', '.join(names)} đang bật!", text_color=ERR)
                else:
                    self.ime_chip.configure(text="● Không có bộ gõ tiếng Việt", text_color=OK)
            elif not IS_WIN:
                self.ime_chip.configure(text="● Bộ gõ: chỉ hỗ trợ Windows", text_color=MUTED)
            else:
                self.ime_chip.configure(text="● Thiếu psutil (pip install psutil)", text_color=ERR)
            self._refresh_windows()
        self.after(3000, self._poll)

    # ================================================================== IME probe
    def _probe(self, done):
        """Gõ thử “aa a6” vào ô ẩn của chính app. done(chuỗi_nhận_được) — “aa a6” nghĩa là sạch.
        Phải gọi khi app đang được focus (thread giao diện)."""
        old = win.own_layout(win.us_hkl)          # tránh báo nhầm do layout Telex của Windows
        top = tk.Toplevel(self)
        top.overrideredirect(True)
        top.attributes("-alpha", 0.02)
        top.geometry(f"80x24+{self.winfo_rootx() + 40}+{self.winfo_rooty() + 40}")
        e = tk.Entry(top)
        e.pack(fill="both", expand=True)
        top.lift()
        e.focus_force()

        skipped = []

        def send():
            if not win.is_own(win.foreground()):       # không có focus -> không gõ thử (tránh gõ nhầm vào VNC)
                skipped.append(1)
                return
            for ch in "aa a6 ":
                win.send(win.char_seq(ch) or [])
                time.sleep(0.02)

        def read():
            v = e.get().strip()
            top.destroy()
            win.own_layout(old)
            done(None if skipped else v)

        self.after(200, lambda: (threading.Thread(target=send, daemon=True).start(), self.after(550, read)))

    def _probe_sync(self, timeout=4):
        """Gọi từ worker thread: chờ kết quả _probe. None nếu quá thời gian."""
        evt, box = threading.Event(), []
        self.post(self._probe, lambda v: (box.append(v), evt.set()))
        evt.wait(timeout)
        return box[0] if box else None

    def _check_ime(self):
        if not win.ok:
            messagebox.showinfo(APP_NAME, "Tính năng này chỉ chạy trên Windows.")
            return
        self._status("Đang kiểm tra bộ gõ…", "run")

        def done(v):
            names = self.ime.running_names()
            mode = self.cfg["ime_mode"]
            if v is None:
                self._status("Không kiểm tra được — hãy để cửa sổ AutoTyper ở trên cùng rồi thử lại.", "warn")
                return
            if v == "aa a6":
                self._status("Bộ gõ không can thiệp ✓", "ok")
                messagebox.showinfo(APP_NAME, "✓ Phím giả lập không bị bộ gõ đổi.\n\n"
                                    + (f"Đang chạy: {', '.join(names)} (đang ở chế độ E)." if names else ""))
                return
            self._status("Bộ gõ đang can thiệp!", "warn")
            tip = {"auto": "Chế độ Tự động sẽ tắt nó khi gõ ✓",
                   "manual": "Bấm “⏻ Tắt bộ gõ” hoặc chuyển sang chế độ E trước khi gõ.",
                   "off": "Hãy chọn chế độ Tự động hoặc Thủ công."}[mode]
            if names:
                messagebox.showwarning(APP_NAME, f"⚠ Bộ gõ đang đổi phím: “aa a6” → “{v}”.\n\n"
                                       f"Phát hiện: {', '.join(names)}.\n{tip}")
            else:
                messagebox.showwarning(APP_NAME, f"⚠ Bộ gõ đang đổi phím: “aa a6” → “{v}”,\n"
                                       "nhưng không nhận diện được tên bộ gõ.\n"
                                       "Hãy chuyển nó sang chế độ E (hoặc thoát hẳn) rồi gõ lại.")

        self._probe(done)

    # ================================================================== manual IME
    def _set_ime_mode(self, label):
        mode = IME_MODES[label]
        self.cfg["ime_mode"] = mode
        self.cfg["auto_ime"] = mode == "auto"
        self.ime_help.configure(text=IME_MODE_HELP[mode])

    def _manual_ime_off(self):
        if not self.ime.available:
            messagebox.showinfo(APP_NAME, "Tính năng này chỉ chạy trên Windows (cần psutil).")
            return
        if self.worker and self.worker.is_alive():
            return
        self._status("Đang tắt bộ gõ…", "run")

        def job():
            names = self.ime.running_names()
            self.ime.cancel_restore()
            denied = self.ime.suspend()
            if not denied and self.ime.suspended:
                self.ime.manual_hold = True
            self.post(self._after_manual_off, names, denied)

        threading.Thread(target=job, daemon=True).start()

    def _after_manual_off(self, names, denied):
        if denied:
            self._status("Không tắt được bộ gõ.", "err")
            self._ime_denied(denied)
        elif names:
            self._status(f"Đã tắt {', '.join(names)} — giữ tắt đến khi bấm “Bật lại”.", "ok")
        elif self.ime.suspended:
            self._status("Bộ gõ đang được tắt sẵn — giữ tắt đến khi bấm “Bật lại”.", "ok")
        else:
            self._status("Không có bộ gõ nào (UniKey/EVKey/OpenKey…) đang chạy.", "info")
        self.btn_ime_on.configure(state="normal" if self.ime.suspended else "disabled")

    def _manual_ime_on(self):
        if self.worker and self.worker.is_alive():
            return
        self.ime.cancel_restore()
        names = self.ime.restore()
        self._status(f"Đã bật lại {', '.join(names)}." if names else "Bộ gõ đã chạy sẵn.", "ok")
        self.btn_ime_on.configure(state="disabled")

    # ================================================================== typing control
    def _opts(self):
        return {k: self.cfg[k] for k in DEFAULTS}

    def start(self, selection=False, text=None, target=None, from_hotkey=False):
        if self.worker and self.worker.is_alive():
            return
        if not win.ok:
            messagebox.showerror(APP_NAME, "Engine gõ phím chỉ hỗ trợ Windows.")
            return
        opt = self._opts()
        if text is None:
            try:
                src = self.text.get("sel.first", "sel.last") if selection else self.text.get("1.0", "end-1c")
            except tk.TclError:
                messagebox.showinfo(APP_NAME, "Chưa bôi đen đoạn nào.")
                return
            text, dropped = prepare_text(src, opt)
            if not text:
                self._status("Không có nội dung để gõ.", "warn")
                return
            if dropped and not from_hotkey:
                if not messagebox.askyesno(APP_NAME, f"Có {dropped} ký tự không gõ được qua VNC "
                                           "(chữ có dấu, emoji…) — chúng sẽ bị bỏ qua.\n\nTiếp tục?"):
                    return
            self._add_history(src)
            if target is None and not from_hotkey:
                sel = self.target_menu.get()
                target = self.win_map.get(sel, 0) if sel != COUNTDOWN_LABEL else 0
                if target and not win.is_window(target):
                    self._refresh_windows()
                    messagebox.showwarning(APP_NAME, "Cửa sổ đích đã đóng. Hãy chọn lại.")
                    return
        self.resume = None
        self.stop_evt.clear()
        self.stop_reason = None
        self._set_running(True)
        self.progress.set(0)
        self.stats.configure(text="")
        self.worker = threading.Thread(target=self._worker, args=(text, target or 0, opt, from_hotkey),
                                       daemon=True)
        self.worker.start()

    def _resume(self):
        if not self.resume:
            return
        text, target = self.resume
        if target and not win.is_window(target):
            target = 0
        self.start(text=text, target=target)

    def stop(self, reason="user"):
        self.stop_reason = reason
        self.stop_evt.set()

    def _on_hotkey_thread(self, hid):
        if hid == HK_ESC:
            self.stop("esc")
        elif hid == HK_MAIN:
            fg = win.foreground()
            self.post(self._on_hotkey_main, fg)

    def _on_hotkey_main(self, fg):
        if self.worker and self.worker.is_alive():
            return
        if win.is_own(fg):
            self.start()
        else:
            self.start(target=fg, from_hotkey=True)

    def _set_running(self, on):
        self.btn_go.configure(state="disabled" if on else "normal")
        self.btn_sel.configure(state="disabled" if on else "normal")
        self.btn_stop.configure(state="normal" if on else "disabled")
        self.btn_resume.configure(state="disabled" if (on or not self.resume) else "normal")

    def _worker(self, text, target, opt, from_hotkey):
        total, typed, reason, err = len(text), 0, "done", ""
        ime_off = caps_off = esc_reg = timer = use_ime = False
        ime_lines, ime_fail = [], []
        layout_changed = None
        w_stop, w_busy = threading.Event(), threading.Event()
        watcher = None
        st = lambda m, lv="run": self.post(self._status, m, lv)
        try:
            # 1) tạm tắt bộ gõ
            mode = opt["ime_mode"]
            if mode == "auto" and self.ime.available:
                self.ime.cancel_restore()          # lượt trước chưa kịp bật lại -> giữ tắt luôn
                if self.ime.running():
                    st("Đang tạm tắt bộ gõ tiếng Việt…")
                    denied = self.ime.suspend()
                    if denied:
                        self.post(self._ime_denied, denied)
                        reason = "silent"
                        return
                    time.sleep(0.3)
                ime_off = bool(self.ime.suspended)
            elif mode == "manual":
                self.ime.cancel_restore()
            # watchdog: chế độ Tự động, hoặc Thủ công khi người dùng đã bấm "Tắt bộ gõ"
            use_ime = self.ime.available and (mode == "auto" or (mode == "manual" and self.ime.manual_hold))
            # 1b) gõ thử vào chính app: phím còn bị đổi thì KHÔNG gõ (chỉ khi bấm nút trong app)
            if mode != "off" and not from_hotkey:
                st("Đang kiểm tra bộ gõ…")
                v = self._probe_sync()
                if v is not None and v != "aa a6":
                    reason, err = "ime_active", v
                    return
            # 2) xác định cửa sổ đích
            if target:
                if not win.is_window(target):
                    raise RuntimeError("Cửa sổ đích không còn tồn tại.")
                if not from_hotkey and not win.activate(target):
                    raise RuntimeError("Không đưa được cửa sổ đích lên trước.\n"
                                       "Hãy click vào cửa sổ VNC rồi dùng phím tắt, hoặc chọn chế độ đếm ngược.")
                time.sleep(0.25)
            else:
                for i in range(int(opt["countdown"]), 0, -1):
                    if self.stop_evt.is_set():
                        reason = self.stop_reason or "user"
                        return
                    st(f"Click vào cửa sổ TigerVNC… bắt đầu sau {i}s", "warn")
                    time.sleep(1)
                target = win.foreground()
                if win.is_own(target):
                    raise RuntimeError("Cửa sổ đang được chọn là chính AutoTyper.\n"
                                       "Trong lúc đếm ngược, hãy click vào cửa sổ VNC.")
            # 2b) ép cửa sổ đích dùng bàn phím English (US) -> chặn Telex của Windows
            if mode != "off" and win.us_hkl:
                old_hkl = win.get_layout(target)
                if old_hkl and old_hkl != win.us_hkl:
                    win.set_layout(target, win.us_hkl)
                    layout_changed = (target, old_hkl)
                    time.sleep(0.12)
            # 3) chờ nhả phím bổ trợ, xử lý Caps Lock, đăng ký Esc
            t_end = time.time() + 5
            while win.modifiers_down() and time.time() < t_end:
                time.sleep(0.02)
            if opt["auto_caps"] and win.caps_on():
                win.tap(VK_CAPITAL)
                caps_off = True
                time.sleep(0.05)
            if self.hotkeys:
                esc_reg = self.hotkeys.register(HK_ESC, 0, VK_ESCAPE)
            win.hi_res_timer(True)
            timer = True
            # 4) gõ
            tt = win.title(target) or "cửa sổ đích"
            st(f"Đang gõ vào: {tt if len(tt) <= 34 else tt[:33] + '…'}")
            cd, ld = opt["char_ms"] / 1000, opt["line_ms"] / 1000
            cache, t0, last_ui = {}, time.time(), 0
            if use_ime:
                watcher = threading.Thread(target=self._ime_watchdog, args=(w_stop, w_busy, ime_fail),
                                           daemon=True)
                watcher.start()
            for i, ch in enumerate(text):
                if self.stop_evt.is_set():
                    reason = self.stop_reason or "user"
                    break
                if w_busy.is_set() or ime_fail:
                    # Bộ gõ vừa bật lại giữa chừng -> dừng gõ ngay, chờ watchdog tắt nó
                    line = text.count("\n", 0, i) + 1
                    if line not in ime_lines:
                        ime_lines.append(line)
                    st(f"Bộ gõ tự bật lại (dòng {line}) — đang tắt lại…", "warn")
                    t_wait = time.time() + 5
                    while (w_busy.is_set() and not ime_fail and not self.stop_evt.is_set()
                           and time.time() < t_wait):
                        time.sleep(0.02)
                    if ime_fail:
                        reason = "ime"
                        break
                    if win.foreground() != target:      # hộp thoại UniKey có thể đã giành focus
                        win.activate(target)
                        time.sleep(0.15)
                    st(f"Đang gõ vào: {tt if len(tt) <= 34 else tt[:33] + '…'}")
                if win.cursor_in_corner():
                    reason = "corner"
                    break
                if opt["focus_guard"] and win.foreground() != target:
                    reason = "focus"
                    break
                seq = cache.get(ch)
                if seq is None:
                    seq = cache[ch] = win.char_seq(ch) or []
                if seq:
                    win.send(seq)
                typed = i + 1
                time.sleep(cd + (ld if ch == "\n" else 0))
                now = time.time()
                if now - last_ui > 0.08 or typed == total:
                    last_ui = now
                    self.post(self._on_progress, typed, total, now - t0)
        except Exception as e:
            reason, err = "error", str(e)
        finally:
            w_stop.set()
            if watcher:
                watcher.join(timeout=1)
            if timer:
                win.hi_res_timer(False)
            if caps_off:
                win.tap(VK_CAPITAL)
            if esc_reg:
                self.hotkeys.unregister(HK_ESC)
            if layout_changed:
                time.sleep(0.3)                    # chờ VNC xử lý hết phím đã gửi rồi mới trả layout
                win.set_layout(*layout_changed)
            if (ime_off or self.ime.suspended) and not self.ime.manual_hold and opt["ime_mode"] == "auto":
                self.ime.schedule_restore(2.5)     # bật lại trễ; lượt gõ mới sẽ huỷ
            self.post(self._on_finish, reason, text, typed, target, err, ime_lines, ime_fail)

    def _ime_watchdog(self, stop, busy, fail):
        """Chạy song song khi đang gõ: thấy bộ gõ xuất hiện lại là báo dừng & tắt ngay."""
        while not stop.wait(0.025):
            try:
                if self.ime.running():
                    busy.set()
                    denied = self.ime.suspend()
                    if denied:
                        fail.extend(denied)
                        return
                    time.sleep(0.35)               # chờ hook bàn phím của nó gỡ hẳn
                    busy.clear()
            except Exception:
                busy.clear()

    def _on_progress(self, typed, total, elapsed):
        self.progress.set(typed / total if total else 0)
        cps = typed / elapsed if elapsed > 0 else 0
        eta = (total - typed) / cps if cps else 0
        self.stats.configure(text=f"{typed:,}/{total:,}  ·  {cps:,.0f} ký tự/s  ·  còn ~{eta:,.0f}s")

    def _on_finish(self, reason, text, typed, target, err, ime_lines=(), ime_fail=()):
        total = len(text)
        if reason == "done":
            self.resume = None
            self.progress.set(1)
            self._status(f"✓ Đã gõ xong {total:,} ký tự.", "ok")
        elif reason == "error":
            self.resume = None
            self._status("Lỗi — đã dừng.", "err")
            messagebox.showerror(APP_NAME, err)
        elif reason == "ime_active":
            self.resume = None
            names = self.ime.running_names()
            self._status("Chưa gõ: bộ gõ vẫn đang đổi phím.", "err")
            tip = ("Bấm “⏻ Tắt bộ gõ” (khung Bộ gõ tiếng Việt), hoặc chuyển bộ gõ sang chế độ E\n"
                   "(UniKey: Ctrl+Shift / Alt+Z), rồi bấm Gõ lại.")
            self.after(100, lambda: messagebox.showwarning(
                APP_NAME, f"Chưa gõ gì cả, để tránh ra ký tự sai.\n\n"
                          f"Gõ thử “aa a6” → nhận được “{err}”: bộ gõ vẫn đang can thiệp.\n"
                          + (f"Đang chạy: {', '.join(names)}\n\n" if names
                             else "Không nhận diện được tên bộ gõ (có thể là bộ gõ khác hoặc Telex của Windows).\n\n")
                          + tip))
        elif reason == "ime":
            self.resume = (text[typed:], target) if typed < total else None
            self._status(f"Đã dừng tại {typed:,}/{total:,}: {', '.join(ime_fail)} bật lại với quyền Admin.", "err")
            self.after(100, lambda: self._ime_denied(list(ime_fail)))
        elif reason == "silent":
            self.resume = None
            self._status("Đã huỷ.", "warn")
        else:
            why = {"user": "bạn bấm Dừng", "esc": "bạn bấm Esc", "corner": "chuột ở góc màn hình",
                   "focus": "cửa sổ đích mất focus"}.get(reason, reason)
            if typed < total:
                self.resume = (text[typed:], target)
                self._status(f"Đã dừng ({why}) tại {typed:,}/{total:,} — bấm “Gõ tiếp” để tiếp tục.", "warn")
            else:
                self.resume = None
                self._status(f"Đã dừng ({why}).", "warn")
        self._set_running(False)
        if ime_lines and reason != "ime":
            ls = ", ".join(str(l) for l in ime_lines[:10])
            self.after(150, lambda: messagebox.showwarning(
                APP_NAME, f"Bộ gõ tiếng Việt đã tự bật lại khi đang gõ (dòng {ls}).\n\n"
                          "App đã dừng ngay, tắt nó lại rồi gõ tiếp, nhưng vài ký tự ở dòng này "
                          "có thể đã bị đổi — hãy kiểm tra lại trên server."))

    def _ime_denied(self, names):
        if messagebox.askyesno(APP_NAME, f"Không tạm tắt được {', '.join(names)} vì nó đang chạy với quyền Admin.\n\n"
                               "Chạy lại VNC AutoTyper với quyền Admin?\n"
                               "(Hoặc chuyển bộ gõ sang chế độ E thủ công rồi gõ lại.)"):
            self._relaunch_admin()

    # ================================================================== close
    def _on_close(self):
        if self.worker and self.worker.is_alive():
            self.stop("user")
            self.worker.join(timeout=3)
        self.ime.cancel_restore()
        if self.ime.suspended:
            self.ime.restore()
        if self.hotkeys:
            self.hotkeys.stop()
        try:
            self.cfg["geometry"] = self.geometry().split("+")[0]
        except Exception:
            pass
        save_json(CFG_FILE, self.cfg)
        self.destroy()


def single_instance():
    """Chỉ cho chạy 1 bản: mở bản thứ 2 sẽ đưa cửa sổ cũ lên trước rồi thoát.
    (2 bản cùng chạy có thể bật lại bộ gõ giữa lúc bản kia đang gõ.)"""
    if not IS_WIN:
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    single_instance.handle = k32.CreateMutexW(None, False, "Local\\VNCAutoTyper_SingleInstance")
    if ctypes.get_last_error() != 183:          # ERROR_ALREADY_EXISTS
        return True
    u = ctypes.WinDLL("user32")
    u.FindWindowW.restype = ctypes.c_void_p
    u.FindWindowW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
    h = u.FindWindowW(None, APP_NAME)
    if h:
        u.ShowWindow(ctypes.c_void_p(h), 9)
        u.SetForegroundWindow(ctypes.c_void_p(h))
    return False


if __name__ == "__main__":
    if single_instance():
        App().mainloop()
