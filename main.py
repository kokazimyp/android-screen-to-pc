#!/usr/bin/env python3
"""Стриминг экрана Android на ПК по локальной сети — GUI-обёртка над scrcpy."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

try:
    import comtypes as _comtypes
    from pycaw.pycaw import AudioUtilities as _AudioUtilities
    HAS_AUDIO_API = True
except Exception:  # библиотека не установлена — приложение продолжает работать без регулировки громкости
    _comtypes = None
    _AudioUtilities = None
    HAS_AUDIO_API = False

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.GetParent.argtypes = [wintypes.HWND]
    _user32.GetParent.restype = wintypes.HWND
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.ClientToScreen.restype = wintypes.BOOL
else:
    ctypes = None  # type: ignore[assignment]
    wintypes = None  # type: ignore[assignment]
    _user32 = None
    _dwmapi = None

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

SCRCPY_DIR = BASE_DIR / "tools" / "scrcpy"
ADB = SCRCPY_DIR / "adb.exe"
SCRCPY = SCRCPY_DIR / "scrcpy.exe"
ICON_ICO = BASE_DIR / "app.ico"
ICON_PNG = SCRCPY_DIR / "scrcpy.png"
SETTINGS_FILE = BASE_DIR / "settings.json"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# ---------- палитра Discord ----------
BG = "#1e1f22"
PANEL = "#2b2d31"
PANEL_ALT = "#313338"
ROW_SELECTED = "#35373c"
ROW_HOVER = "#2f3136"
INPUT = "#1e1f22"
INPUT_BORDER = "#3f4147"
TEXT = "#f2f3f5"
TEXT2 = "#b5bac1"
MUTED = "#949ba4"
ACCENT = "#5865f2"
ACCENT_HOVER = "#4752c4"
SECONDARY = "#4e5058"
SECONDARY_HOVER = "#6d6f78"
GREEN = "#23a55a"
GREEN_HOVER = "#1e8e4f"
RED = "#da373c"
RED_HOVER = "#a12828"
RED_DISABLED = "#3a2b2d"
AMBER = "#f0b232"
AMBER_HOVER = "#d49a24"
LOG_BG = "#1e1f22"

FONT = "Segoe UI"
MONO = "Consolas"

DEFAULT_SETTINGS = {
    "ip": "",
    "pair_port": "",
    "connect_port": "",
    "profile": "low",
    "bitrate": "16",
    "fps": "60",
    "max_size": "1920",
    "dup_audio": False,
    "serial": "",
    "audio_codec": "raw",
    "audio_buffer": "100",
    "audio_output_buffer": "30",
    "audio_source": "output",
    "control_mode": "sdk",
    "auto_reconnect": True,
    "volume": 100,
    "always_on_top": False,
}

AUDIO_CODECS = {"PCM (raw)": "raw", "Opus": "opus"}
AUDIO_CODEC_LABELS = {v: k for k, v in AUDIO_CODECS.items()}

AUDIO_SOURCES = {
    "output — весь звук (телефон молчит)": "output",
    "playback — захват воспроизведения": "playback",
}
AUDIO_SOURCE_LABELS = {v: k for k, v in AUDIO_SOURCES.items()}

CONTROL_MODES = {
    "Обычное (SDK)": "sdk",
    "UHID (обход Xiaomi)": "uhid",
    "Выкл — только просмотр": "off",
}
CONTROL_LABELS = {v: k for k, v in CONTROL_MODES.items()}

PROFILES = {
    "low": dict(
        label="Минимальная задержка",
        desc="1080p60 · 16 Мбит/с · аудио-буфер 100 мс",
        fps=60, bitrate="16M", max_size=1920, audio_buffer=100, video_buffer=0,
    ),
    "balanced": dict(
        label="Баланс",
        desc="1080p60 · 8 Мбит/с · аудио-буфер 120 мс",
        fps=60, bitrate="8M", max_size=1920, audio_buffer=120, video_buffer=0,
    ),
    "quality": dict(
        label="Качество",
        desc="1080p60 · 30 Мбит/с · аудио-буфер 150 мс",
        fps=60, bitrate="30M", max_size=1920, audio_buffer=150, video_buffer=0,
    ),
    "custom": dict(
        label="Свои параметры",
        desc="битрейт, FPS и максимальная сторона вручную",
        fps=60, bitrate="16M", max_size=1920, audio_buffer=100, video_buffer=0,
    ),
}

MAX_RECONNECT_ATTEMPTS = 10


def run_cmd(exe: Path, args: list[str], timeout: float = 20) -> tuple[int, str]:
    """Запустить консольную команду без мелькающего окна и вернуть (код, вывод)."""
    try:
        p = subprocess.run(
            [str(exe), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, cwd=str(SCRCPY_DIR), creationflags=CREATE_NO_WINDOW,
        )
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, f"Не найден файл: {exe}"
    except subprocess.TimeoutExpired:
        return 124, f"Команда не ответила за {timeout:.0f} с"


def parse_devices(output: str) -> list[tuple[str, str, str]]:
    devices = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith(("List of devices", "*")):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = ""
        for p in parts[2:]:
            if p.startswith("model:"):
                model = p.split(":", 1)[1]
        devices.append((serial, state, model))
    return devices


def parse_mdns(output: str) -> list[tuple[str, str]]:
    """Вернуть список ('pair'|'connect', 'ip:port') из вывода `adb mdns services`."""
    found = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        svc, addr = parts[1], parts[-1]
        if ":" not in addr:
            continue
        if "_adb-tls-pairing._tcp" in svc:
            found.append(("pair", addr))
        elif "_adb-tls-connect._tcp" in svc:
            found.append(("connect", addr))
    return found


def is_ip_port(value: str | None) -> bool:
    if not value or ":" not in value:
        return False
    host, _, port = value.rpartition(":")
    return bool(host) and host.replace(".", "").isdigit() and port.isdigit()


# ---------- громкость звука стрима (Windows Core Audio) ----------

def _set_session_volume(pid: int, percent: float) -> bool:
    """Выставить громкость аудио-сессии процесса pid (0–100). True — сессия найдена."""
    if not HAS_AUDIO_API:
        return False
    try:
        sessions = [s for s in _AudioUtilities.GetAllSessions() if s.ProcessId == pid]
    except Exception:
        return False
    level = max(0.0, min(1.0, float(percent) / 100.0))
    applied = False
    for session in sessions:
        try:
            session.SimpleAudioVolume.SetMasterVolume(level, None)
            applied = True
        except Exception:
            pass
    return applied


class VolumeWorker:
    """Фоновый поток: применяет громкость к аудио-сессии scrcpy, дожидаясь её появления."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._pid: int | None = None
        self._level = 100.0
        self._retry_until = 0.0
        self._thread: threading.Thread | None = None

    def set(self, pid: int, level: float, retry_for: float = 0.0) -> None:
        if not HAS_AUDIO_API:
            return
        with self._cond:
            self._pid = pid
            self._level = float(level)
            self._retry_until = time.monotonic() + retry_for
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()
            self._cond.notify()

    def reset(self) -> None:
        with self._cond:
            self._pid = None
            self._cond.notify()

    def _run(self) -> None:
        try:
            _comtypes.CoInitialize()
        except Exception:
            return
        try:
            while True:
                with self._cond:
                    while self._pid is None:
                        self._cond.wait()
                    pid, level, retry_until = self._pid, self._level, self._retry_until
                applied = _set_session_volume(pid, level)
                with self._cond:
                    if self._pid != pid or self._level != level:
                        continue  # пришёл новый запрос — применяем его сразу
                    if applied:
                        self._pid = None
                        continue
                    if time.monotonic() >= retry_until:
                        self._pid = None  # аудио-сессия так и не появилась
                        continue
                    self._cond.wait(timeout=0.2)
        finally:
            try:
                _comtypes.CoUninitialize()
            except Exception:
                pass


# ---------- Win32: поиск окна scrcpy и его координаты ----------

def find_stream_window(pid: int) -> int | None:
    """HWND видимого окна, принадлежащего процессу pid."""
    if os.name != "nt":
        return None
    found: list[int] = []

    def callback(hwnd, _lparam):
        hwnd = int(hwnd or 0)
        if not hwnd or not _user32.IsWindowVisible(hwnd):
            return True
        wpid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value != pid:
            return True
        rect = window_rect(hwnd)
        if rect and (rect[2] - rect[0]) > 40 and (rect[3] - rect[1]) > 40:
            found.append(hwnd)
            return False
        return True

    try:
        _user32.EnumWindows(_WNDENUMPROC(callback), 0)
    except Exception:
        return None
    return found[0] if found else None


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Видимые границы окна (без невидимой рамки-тени) в экранных пикселях."""
    if os.name != "nt":
        return None
    rect = wintypes.RECT()
    hr = _dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect))
    if hr != 0 and not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def cursor_pos() -> tuple[int, int]:
    if os.name != "nt":
        return 0, 0
    pt = wintypes.POINT()
    if not _user32.GetCursorPos(ctypes.byref(pt)):
        return 0, 0
    return int(pt.x), int(pt.y)


def foreground_window() -> int:
    if os.name != "nt":
        return 0
    return int(_user32.GetForegroundWindow() or 0)


def client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Область окна без рамки и заголовка в экранных пикселях."""
    if os.name != "nt":
        return None
    rc = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    pt = wintypes.POINT(0, 0)
    if not _user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return int(pt.x), int(pt.y), int(pt.x + rc.right), int(pt.y + rc.bottom)


def window_is_topmost(hwnd: int) -> bool:
    if os.name != "nt":
        return False
    style = _user32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
    return bool(style & _WS_EX_TOPMOST)


def set_window_topmost(hwnd: int, flag: bool) -> bool:
    """Закрепить/открепить окно поверх всех. True, если состояние изменилось."""
    if os.name != "nt" or not hwnd:
        return False
    if window_is_topmost(hwnd) == flag:
        return False
    flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_NOOWNERZORDER
    return bool(_user32.SetWindowPos(hwnd, _HWND_TOPMOST if flag else _HWND_NOTOPMOST, 0, 0, 0, 0, flags))


def window_above(hwnd: int, other_hwnd: int) -> bool:
    """True, если окно other_hwnd находится выше окна hwnd в z-порядке."""
    if os.name != "nt" or not hwnd or not other_hwnd:
        return False
    h = hwnd
    for _ in range(256):
        h = int(_user32.GetWindow(h, _GW_HWNDPREV) or 0)
        if not h:
            return False
        if h == other_hwnd:
            return True
    return False


def raise_topmost_overlay(overlay_hwnd: int, stream_hwnd: int) -> None:
    """Не дать закреплённому окну стрима перекрыть нашу topmost-панель."""
    if os.name != "nt" or not overlay_hwnd or not stream_hwnd:
        return
    if not window_above(stream_hwnd, overlay_hwnd):
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_NOOWNERZORDER
        _user32.SetWindowPos(overlay_hwnd, _HWND_TOPMOST, 0, 0, 0, 0, flags)


class ProfileRow(ctk.CTkFrame):
    """Строка-«пилюля» выбора профиля со скруглением и подсветкой."""

    def __init__(self, master, label: str, desc: str, value: str, variable: tk.StringVar,
                 command, f_label, f_desc) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=10, height=42)
        self.value = value
        self.variable = variable
        self.command = command
        self._hover = False
        self.pack_propagate(False)

        self.indicator = ctk.CTkRadioButton(
            self, text="", variable=variable, value=value, width=26, height=26,
            radiobutton_width=20, radiobutton_height=20, corner_radius=10,
            border_width_unchecked=2, border_width_checked=6,
            fg_color=ACCENT, hover_color="#7c88ff", border_color="#6d6f78",
            command=self._on_radio,
        )
        self.indicator.pack(side="left", padx=(12, 8))

        self.text_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.text_frame.pack(side="left", fill="x", expand=True, pady=5)
        self.lbl = ctk.CTkLabel(self.text_frame, text=label, font=f_label, text_color=TEXT2,
                                anchor="w", height=20)
        self.lbl.pack(anchor="w")
        self.desc_lbl = ctk.CTkLabel(self.text_frame, text=desc, font=f_desc, text_color=MUTED,
                                     anchor="w", height=16)
        self.desc_lbl.pack(anchor="w")

        for w in (self, self.text_frame, self.lbl, self.desc_lbl):
            w.bind("<Button-1>", self._on_row_click)
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

        variable.trace_add("write", self._on_var_change)
        self._refresh()

    def _on_radio(self) -> None:
        if self.command:
            self.command()

    def _on_row_click(self, _event=None) -> None:
        if self.variable.get() != self.value:
            self.variable.set(self.value)
            if self.command:
                self.command()

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._refresh()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._refresh()

    def _on_var_change(self, *_args) -> None:
        self._refresh()

    def _refresh(self) -> None:
        selected = self.variable.get() == self.value
        if selected:
            self.configure(fg_color=ROW_SELECTED)
        elif self._hover:
            self.configure(fg_color=ROW_HOVER)
        else:
            self.configure(fg_color="transparent")
        self.lbl.configure(text_color=TEXT if selected else TEXT2)


OVERLAY_KEY = "#010203"  # цвет-ключ прозрачности для скруглённых углов оверлея
_GWL_EXSTYLE = -20
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_TOPMOST = 0x00000008
_GW_HWNDPREV = 3
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_NOOWNERZORDER = 0x0200
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2


class VolumeOverlay(tk.Toplevel):
    """Плавающая панель громкости, прилипающая к низу окна scrcpy.

    Появляется при наведении курсора на нижнюю часть окна стрима и сама
    скрывается через HIDE_DELAY секунд. Не забирает фокус у окна scrcpy.
    """

    SHOW_ZONE = 64      # высота «горячей» зоны у нижнего края окна стрима, px
    HIDE_DELAY = 1.3    # секунд без наведения до скрытия
    TICK_MS = 40

    def __init__(self, app: "App") -> None:
        super().__init__(app)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=OVERLAY_KEY)
        for option, value in (("-transparentcolor", OVERLAY_KEY), ("-topmost", True), ("-alpha", 0.96)):
            try:
                self.wm_attributes(option, value)
            except tk.TclError:
                pass

        self._stream_hwnd = 0
        self._stream_pid = 0
        self._overlay_hwnd = 0
        self._visible = False
        self._dragging = False
        self._last_hover = 0.0
        self._geom = ""

        panel = ctk.CTkFrame(self, fg_color=PANEL, bg_color=OVERLAY_KEY, corner_radius=18, border_width=0)
        panel.pack(padx=2, pady=2)
        icon = ctk.CTkLabel(
            panel, text="🔊", font=ctk.CTkFont(family="Segoe UI Emoji", size=13), width=22, height=22,
            text_color=TEXT2, bg_color=PANEL,
        )
        icon.pack(side="left", padx=(12, 6))
        self.slider = ctk.CTkSlider(
            panel, from_=0, to=100, number_of_steps=100, variable=app.volume_var,
            command=app._on_volume_slider, width=180, height=18, corner_radius=9,
            button_corner_radius=9, button_length=10, border_width=0,
            fg_color=INPUT, progress_color=ACCENT, button_color=TEXT, button_hover_color="#ffffff",
            bg_color=PANEL, scroll_step=0.05, hover=True,
        )
        self.slider.pack(side="left", padx=(0, 8), pady=10)
        self.pct = ctk.CTkLabel(
            panel, textvariable=app.volume_label_var, width=44, height=22,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            text_color=TEXT, bg_color=PANEL, anchor="e",
        )
        self.pct.pack(side="left", padx=(0, 12))

        for w in (panel, icon, self.pct):
            w.bind("<Enter>", self._on_hover)
            w.bind("<MouseWheel>", self._on_wheel)
        self.slider.bind("<Enter>", self._on_hover)
        self.slider.bind("<ButtonPress-1>", self._on_press, add="+")
        self.slider.bind("<ButtonRelease-1>", self._on_release, add="+")

        self.update_idletasks()
        self._panel_w = max(1, self.winfo_reqwidth())
        self._panel_h = max(1, self.winfo_reqheight())
        self._apply_no_activate()
        self.after(self.TICK_MS, self._tick)

    # --- события панели ---

    def _on_hover(self, _event=None) -> None:
        self._last_hover = time.monotonic()

    def _on_press(self, _event=None) -> None:
        self._dragging = True
        self._last_hover = time.monotonic()

    def _on_release(self, _event=None) -> None:
        self._dragging = False
        self._last_hover = time.monotonic()

    def _on_wheel(self, event):
        self.app.step_volume(5 if event.delta > 0 else -5)
        return "break"

    # --- Win32 ---

    def _apply_no_activate(self) -> None:
        if os.name != "nt":
            return
        try:
            child = int(self.winfo_id())
            hwnd = int(_user32.GetParent(child) or 0) or child
            style = _user32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
            _user32.SetWindowLongPtrW(hwnd, _GWL_EXSTYLE, style | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW)
            self._overlay_hwnd = hwnd
        except Exception:
            pass

    def _show(self, x: int, y: int, force_geom: bool = False) -> None:
        geom = f"{self._panel_w}x{self._panel_h}+{x}+{y}"
        if not self._visible:
            self.geometry(geom)
            self._geom = geom
            self.wm_deiconify()
            try:
                self.wm_attributes("-topmost", True)
            except tk.TclError:
                pass
            self._apply_no_activate()
            self._visible = True
        elif force_geom or geom != self._geom:
            self.geometry(geom)
            self._geom = geom

    def _hide(self) -> None:
        if self._visible:
            self.withdraw()
            self._visible = False

    # --- слежение за окном стрима ---

    def _tick(self) -> None:
        try:
            self._update()
        except Exception:
            pass
        try:
            self.after(self.TICK_MS, self._tick)
        except tk.TclError:
            pass

    def _update(self) -> None:
        if os.name != "nt":
            return
        proc = self.app.proc
        if proc is None or proc.poll() is not None:
            self._stream_pid = 0
            self._stream_hwnd = 0
            self._hide()
            return

        pid = proc.pid
        if pid != self._stream_pid:
            self._stream_pid = pid
            self._stream_hwnd = 0
        hwnd = self._stream_hwnd
        if hwnd and (not _user32.IsWindow(hwnd) or not _user32.IsWindowVisible(hwnd)):
            hwnd = 0
        if not hwnd:
            hwnd = find_stream_window(pid) or 0
            self._stream_hwnd = hwnd
        if not hwnd:
            self._hide()
            return

        fg = foreground_window()
        if _user32.IsIconic(hwnd) or (fg != hwnd and fg != self._overlay_hwnd):
            self._hide()
            return
        rect = window_rect(hwnd)
        if rect is None:
            self._hide()
            return
        left, top, right, bottom = rect
        x = left + (right - left - self._panel_w) // 2
        y = bottom - self._panel_h - 16
        if y < top + 4:
            y = top + 4
        if x < left + 4:
            x = left + 4

        cx, cy = cursor_pos()
        in_zone = (left <= cx < right) and (max(top, bottom - self.SHOW_ZONE) <= cy <= bottom)
        over_panel = (x - 6) <= cx < (x + self._panel_w + 6) and (y - 6) <= cy < (y + self._panel_h + 6)
        now = time.monotonic()
        if in_zone or over_panel:
            self._last_hover = now
        if self._dragging or (now - self._last_hover) < self.HIDE_DELAY:
            self._show(x, y)
            raise_topmost_overlay(self._overlay_hwnd, hwnd)
        else:
            self._hide()


class PinOverlay(tk.Toplevel):
    """Кнопка-булавка в правом верхнем углу окна scrcpy: закрепить поверх всех окон.

    Когда окно не закреплено — появляется при наведении на верхнюю часть окна
    стрима и прячется после ухода курсора. Когда закреплено — видна постоянно
    и подсвечена. Фокус у scrcpy не забирает.
    """

    SHOW_ZONE = 64      # высота «горячей» зоны у верхнего края окна стрима, px
    HIDE_DELAY = 1.3    # секунд без наведения до скрытия
    TICK_MS = 40

    def __init__(self, app: "App") -> None:
        super().__init__(app)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=OVERLAY_KEY)
        for option, value in (("-transparentcolor", OVERLAY_KEY), ("-topmost", True), ("-alpha", 0.96)):
            try:
                self.wm_attributes(option, value)
            except tk.TclError:
                pass

        self._stream_hwnd = 0
        self._stream_pid = 0
        self._overlay_hwnd = 0
        self._visible = False
        self._last_hover = 0.0
        self._geom = ""

        self.btn = ctk.CTkButton(
            self, text="📌  Поверх всех окон", command=app.toggle_topmost,
            width=190, height=34, corner_radius=17, border_width=0,
            fg_color=PANEL, hover_color=ROW_SELECTED, text_color=TEXT2,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"), bg_color=OVERLAY_KEY,
        )
        self.btn.pack(padx=2, pady=2)
        self.btn.bind("<Enter>", self._on_hover)

        self.update_idletasks()
        self._panel_w = max(1, self.winfo_reqwidth())
        self._panel_h = max(1, self.winfo_reqheight())
        self._apply_no_activate()
        self._refresh()
        self.after(self.TICK_MS, self._tick)

    # --- состояние ---

    def _refresh(self) -> None:
        pinned = bool(self.app.always_on_top_var.get())
        if pinned:
            self.btn.configure(text="📌  Закреплено", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                               text_color="#ffffff")
        else:
            self.btn.configure(text="📌  Поверх всех окон", fg_color=PANEL, hover_color=ROW_SELECTED,
                               text_color=TEXT2)

    def _on_hover(self, _event=None) -> None:
        self._last_hover = time.monotonic()

    # --- Win32 ---

    def _apply_no_activate(self) -> None:
        if os.name != "nt":
            return
        try:
            child = int(self.winfo_id())
            hwnd = int(_user32.GetParent(child) or 0) or child
            style = _user32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
            _user32.SetWindowLongPtrW(hwnd, _GWL_EXSTYLE, style | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW)
            self._overlay_hwnd = hwnd
        except Exception:
            pass

    def _show(self, x: int, y: int) -> None:
        geom = f"{self._panel_w}x{self._panel_h}+{x}+{y}"
        if not self._visible:
            self.geometry(geom)
            self._geom = geom
            self.wm_deiconify()
            try:
                self.wm_attributes("-topmost", True)
            except tk.TclError:
                pass
            self._apply_no_activate()
            self._visible = True
        elif geom != self._geom:
            self.geometry(geom)
            self._geom = geom

    def _hide(self) -> None:
        if self._visible:
            self.withdraw()
            self._visible = False

    # --- слежение за окном стрима ---

    def _tick(self) -> None:
        try:
            self._update()
        except Exception:
            pass
        try:
            self.after(self.TICK_MS, self._tick)
        except tk.TclError:
            pass

    def _update(self) -> None:
        if os.name != "nt":
            return
        proc = self.app.proc
        if proc is None or proc.poll() is not None:
            self._stream_pid = 0
            self._stream_hwnd = 0
            self._hide()
            return

        pid = proc.pid
        if pid != self._stream_pid:
            self._stream_pid = pid
            self._stream_hwnd = 0
        hwnd = self._stream_hwnd
        if hwnd and (not _user32.IsWindow(hwnd) or not _user32.IsWindowVisible(hwnd)):
            hwnd = 0
        if not hwnd:
            hwnd = find_stream_window(pid) or 0
            self._stream_hwnd = hwnd
        if not hwnd:
            self._hide()
            return

        # закрепление: применяем/снимаем, в том числе к новому окну после переподключения
        pinned = bool(self.app.always_on_top_var.get())
        try:
            changed = set_window_topmost(hwnd, pinned)
        except Exception:
            changed = False
        if changed and self.app.proc is not None:
            self.app.q.put(("log", "Окно стрима закреплено поверх всех окон." if pinned
                            else "Окно стрима откреплено.", "dim"))

        fg = foreground_window()
        if _user32.IsIconic(hwnd) or (fg != hwnd and fg != self._overlay_hwnd):
            self._hide()
            return
        crect = client_rect(hwnd)
        if crect is None:
            self._hide()
            return
        cl, ct, cr, cb = crect
        x = max(cl + 8, cr - self._panel_w - 10)
        y = ct + 10
        wrect = window_rect(hwnd)
        if wrect is not None:
            x = max(wrect[0] + 4, min(x, wrect[2] - self._panel_w - 4))
            y = max(wrect[1] + 4, y)

        cx, cy = cursor_pos()
        in_zone = (cl <= cx < cr) and (ct <= cy < ct + self.SHOW_ZONE)
        over_panel = (x - 6) <= cx < (x + self._panel_w + 6) and (y - 6) <= cy < (y + self._panel_h + 6)
        now = time.monotonic()
        if in_zone or over_panel:
            self._last_hover = now
        if pinned or (now - self._last_hover) < self.HIDE_DELAY:
            self._show(x, y)
            raise_topmost_overlay(self._overlay_hwnd, hwnd)
        else:
            self._hide()


class App(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        super().__init__(fg_color=BG)
        self.title("Экран телефона на ПК")
        self.q: queue.Queue = queue.Queue()
        self.proc: subprocess.Popen | None = None
        self.devices: list[tuple[str, str, str]] = []
        self._display_to_serial: dict[str, str] = {}
        self.settings = self._load_settings()

        # громкость звука стрима на ПК
        self._volume_worker = VolumeWorker()
        self._volume_target = 100.0
        self._volume_apply_after_id: str | None = None
        self._volume_save_after_id: str | None = None
        self.volume_overlay: VolumeOverlay | None = None
        self.pin_overlay: PinOverlay | None = None

        # автопереподключение
        self._stopping = False
        self._reconnecting = False
        self._reconnect_attempt = 0
        self._reconnect_after_id: str | None = None
        self._last_serial: str | None = None
        self._fatal_config_error = False

        # шрифты
        self.f_title = ctk.CTkFont(family=FONT, size=22, weight="bold")
        self.f_h2 = ctk.CTkFont(family=FONT, size=14, weight="bold")
        self.f_body = ctk.CTkFont(family=FONT, size=13)
        self.f_body_bold = ctk.CTkFont(family=FONT, size=13, weight="bold")
        self.f_small = ctk.CTkFont(family=FONT, size=11)
        self.f_small_bold = ctk.CTkFont(family=FONT, size=11, weight="bold")
        self.f_mono = ctk.CTkFont(family=MONO, size=11)

        self._set_window_icon()
        self._build_ui()
        self._apply_settings()
        self._center(940, 985)
        self.minsize(900, 920)
        self.volume_overlay = VolumeOverlay(self)
        self.pin_overlay = PinOverlay(self)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll)

        if not SCRCPY.exists() or not ADB.exists():
            self.log(f"Не найден scrcpy/adb в {SCRCPY_DIR}", "error")
            self.log("Положите официальный Windows-релиз scrcpy в tools\\scrcpy", "error")
        else:
            threading.Thread(target=self._probe_versions, daemon=True).start()
            self.refresh_devices()

    def _set_window_icon(self) -> None:
        for path in (ICON_ICO, ICON_PNG):
            if not path.exists():
                continue
            try:
                if path.suffix == ".ico":
                    self.after(200, lambda p=str(path): self._safe_icon(p))
                break
            except Exception:
                pass

    def _safe_icon(self, path: str) -> None:
        try:
            self.iconbitmap(path)
        except Exception:
            pass

    def _center(self, w: int, h: int) -> None:
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 24)
        self.geometry(f"{w}x{h}+{x}+{y}")

    # ---------- настройки ----------

    def _load_settings(self) -> dict:
        data = dict(DEFAULT_SETTINGS)
        try:
            data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
        return data

    def _save_settings(self) -> None:
        self.settings = {
            "ip": self.ip_var.get().strip(),
            "pair_port": self.pair_port_var.get().strip(),
            "connect_port": self.connect_port_var.get().strip(),
            "profile": self.profile_var.get(),
            "bitrate": self.bitrate_var.get().strip(),
            "fps": self.fps_var.get().strip(),
            "max_size": self.max_size_var.get().strip(),
            "dup_audio": bool(self.dup_var.get()),
            "serial": self._current_serial() or self.settings.get("serial", ""),
            "audio_codec": AUDIO_CODECS.get(self.audio_codec_var.get(), "raw"),
            "audio_buffer": self.audio_buffer_var.get().strip(),
            "audio_output_buffer": self.audio_output_buffer_var.get().strip(),
            "audio_source": AUDIO_SOURCES.get(self.audio_source_var.get(), "output"),
            "control_mode": CONTROL_MODES.get(self.control_var.get(), "sdk"),
            "auto_reconnect": bool(self.auto_reconnect_var.get()),
            "volume": int(round(self.volume_var.get())),
            "always_on_top": bool(self.always_on_top_var.get()),
        }
        try:
            SETTINGS_FILE.write_text(
                json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception as e:
            self.log(f"Не удалось сохранить настройки: {e}", "error")

    # ---------- виджеты ----------

    def _make_card(self, parent, title: str, subtitle: str = "", expand: bool = False):
        card = ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=14, border_width=0)
        card.pack(fill="both" if expand else "x", expand=expand, pady=(0, 10))

        head = ctk.CTkFrame(card, fg_color="transparent", height=24)
        head.pack(fill="x", padx=16, pady=(12, 4))
        bar = ctk.CTkFrame(head, fg_color=ACCENT, width=4, height=16, corner_radius=2)
        bar.pack(side="left", padx=(0, 9))
        bar.pack_propagate(False)
        ctk.CTkLabel(head, text=title, font=self.f_h2, text_color=TEXT, height=22).pack(side="left")
        if subtitle:
            ctk.CTkLabel(head, text=subtitle, font=self.f_small, text_color=MUTED,
                         height=20).pack(side="left", padx=(8, 0), pady=(2, 0))

        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(2, 14))
        return body

    def _make_entry(self, parent, var, width: int = 140, height: int = 36, placeholder: str = ""):
        entry = ctk.CTkEntry(
            parent, textvariable=var, width=width, height=height, corner_radius=8,
            border_width=1, fg_color=INPUT, border_color=INPUT_BORDER,
            text_color=TEXT,
            placeholder_text=placeholder, placeholder_text_color="#6d7480",
            font=self.f_body,
        )
        entry.bind("<FocusIn>", lambda e, w=entry: w.configure(border_color=ACCENT))
        entry.bind("<FocusOut>", lambda e, w=entry: w.configure(border_color=INPUT_BORDER))
        return entry

    def _make_button(self, parent, text: str, command, kind: str = "secondary",
                     width: int = 120, height: int = 36):
        if kind == "primary":
            fg, hover, tcol = ACCENT, ACCENT_HOVER, "#ffffff"
        elif kind == "danger":
            fg, hover, tcol = RED, RED_HOVER, "#ffffff"
        elif kind == "success":
            fg, hover, tcol = GREEN, GREEN_HOVER, "#ffffff"
        elif kind == "amber":
            fg, hover, tcol = AMBER, AMBER_HOVER, "#1e1f22"
        else:
            fg, hover, tcol = SECONDARY, SECONDARY_HOVER, TEXT
        return ctk.CTkButton(
            parent, text=text, command=command, width=width, height=height, corner_radius=8,
            fg_color=fg, hover_color=hover, text_color=tcol, text_color_disabled="#72767d",
            font=self.f_body_bold if kind != "secondary" else self.f_body, border_width=0,
        )

    def _make_combobox(self, parent, var, values, width: int = 140, height: int = 34,
                       state: str = "readonly"):
        return ctk.CTkComboBox(
            parent, variable=var, values=values, width=width, height=height, corner_radius=8,
            border_width=1, fg_color=INPUT, border_color=INPUT_BORDER,
            button_color=PANEL_ALT, button_hover_color=ROW_SELECTED,
            text_color=TEXT, text_color_disabled="#6d7480", state=state,
            dropdown_fg_color="#111214", dropdown_hover_color=ACCENT,
            dropdown_text_color=TEXT, font=self.f_body, dropdown_font=self.f_body,
        )

    def _field_label(self, parent, text: str, **grid):
        lbl = ctk.CTkLabel(parent, text=text, font=self.f_small, text_color=MUTED,
                           anchor="w", height=18)
        lbl.grid(sticky="w", **grid)
        return lbl

    # ---------- интерфейс ----------

    def _build_ui(self) -> None:
        root = ctk.CTkFrame(self, fg_color="transparent")
        root.pack(fill="both", expand=True, padx=18, pady=14)

        # --- шапка ---
        header = ctk.CTkFrame(root, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left")
        ctk.CTkLabel(left, text="Экран телефона на ПК", font=self.f_title, text_color=TEXT,
                     anchor="w", height=32).pack(anchor="w")
        ctk.CTkLabel(
            left, text="Беспроводной стриминг Android → Windows  ·  scrcpy  ·  1080p60  ·  звук системы",
            font=self.f_small, text_color=MUTED, anchor="w", height=18,
        ).pack(anchor="w", pady=(1, 0))

        self.conn_var = tk.StringVar(value="●  Нет подключения")
        self.conn_pill = ctk.CTkFrame(header, fg_color="#2b2d31", corner_radius=14, height=32)
        self.conn_pill.pack(side="right", anchor="n", pady=(6, 0))
        self.conn_label = ctk.CTkLabel(self.conn_pill, textvariable=self.conn_var,
                                       font=self.f_small_bold, text_color=MUTED, height=24)
        self.conn_label.pack(padx=14, pady=4)

        # --- переменные ---
        self.ip_var = tk.StringVar()
        self.pair_port_var = tk.StringVar()
        self.code_var = tk.StringVar()
        self.connect_port_var = tk.StringVar()
        self.device_var = tk.StringVar()
        self.profile_var = tk.StringVar(value="low")
        self.bitrate_var = tk.StringVar()
        self.fps_var = tk.StringVar()
        self.max_size_var = tk.StringVar()
        self.dup_var = tk.BooleanVar()
        self.auto_reconnect_var = tk.BooleanVar(value=True)
        self.audio_codec_var = tk.StringVar(value="PCM (raw)")
        self.audio_buffer_var = tk.StringVar(value="100")
        self.audio_output_buffer_var = tk.StringVar(value="30")
        self.audio_source_var = tk.StringVar(value="output — весь звук (телефон молчит)")
        self.control_var = tk.StringVar(value="Обычное (SDK)")
        self.status_var = tk.StringVar(value="Остановлен")
        self.volume_var = tk.DoubleVar(value=100.0)
        self.volume_label_var = tk.StringVar(value="100 %")
        self.always_on_top_var = tk.BooleanVar(value=False)
        self.volume_var.trace_add("write", self._on_volume_var_change)

        # ===== 1. Подключение =====
        conn = self._make_card(root, "Подключение", "беспроводная отладка по Wi-Fi")
        conn.grid_columnconfigure(0, weight=3)
        conn.grid_columnconfigure(1, weight=1)
        conn.grid_columnconfigure(2, weight=1)
        conn.grid_columnconfigure(3, weight=0)

        self._field_label(conn, "IP телефона", row=0, column=0, padx=(0, 10))
        self._field_label(conn, "Порт сопряжения", row=0, column=1, padx=(0, 10))
        self._field_label(conn, "Код", row=0, column=2, padx=(0, 10))

        self._make_entry(conn, self.ip_var).grid(row=1, column=0, sticky="ew", padx=(0, 10), pady=(2, 8))
        self._make_entry(conn, self.pair_port_var).grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=(2, 8))
        self._make_entry(conn, self.code_var).grid(row=1, column=2, sticky="ew", padx=(0, 10), pady=(2, 8))
        self._make_button(conn, "Сопрячь", self.do_pair, width=104).grid(row=1, column=3, sticky="e", pady=(2, 8))

        self._field_label(conn, "Порт подключения", row=2, column=0, padx=(0, 10))
        self._make_entry(conn, self.connect_port_var, width=120).grid(
            row=3, column=0, sticky="w", padx=(0, 10), pady=(2, 8)
        )
        btn_row = ctk.CTkFrame(conn, fg_color="transparent")
        btn_row.grid(row=3, column=1, columnspan=3, sticky="w", pady=(2, 8))
        self._make_button(btn_row, "Подключить", self.do_connect, width=118).pack(side="left")
        self._make_button(btn_row, "Отключить", self.do_disconnect, width=104).pack(side="left", padx=8)
        self._make_button(btn_row, "Найти в сети", self.do_discover, width=122).pack(side="left")

        self._field_label(conn, "Устройство", row=4, column=0, columnspan=3, padx=(0, 10))
        self.device_box = ctk.CTkComboBox(
            conn, variable=self.device_var, values=[""], state="readonly", height=36,
            corner_radius=8, border_width=1, fg_color=INPUT, border_color=INPUT_BORDER,
            button_color=PANEL_ALT, button_hover_color=ROW_SELECTED,
            text_color=TEXT, dropdown_fg_color="#111214", dropdown_hover_color=ACCENT,
            dropdown_text_color=TEXT, font=self.f_body, dropdown_font=self.f_body,
            command=lambda _v=None: None,
        )
        self.device_box.grid(row=5, column=0, columnspan=3, sticky="ew", padx=(0, 10), pady=(2, 2))
        self._make_button(conn, "Обновить", self.refresh_devices, width=104).grid(
            row=5, column=3, sticky="e", pady=(2, 2)
        )

        ctk.CTkLabel(
            conn,
            text=(
                "На Android 15: Настройки → О телефоне → 7 раз по «Номер сборки» → Для разработчиков → "
                "Беспроводная отладка. «Сопряжение по коду» на телефоне → введите IP, порт и код → «Сопрячь». "
                "Затем введите порт с главного экрана «Беспроводной отладки» → «Подключить»."
            ),
            font=self.f_small, text_color=MUTED, wraplength=810, justify="left", anchor="w",
        ).grid(row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))

        # ===== 2. Качество, звук и управление =====
        qual = self._make_card(root, "Качество, звук и управление")

        self.profile_rows: dict[str, ProfileRow] = {}
        for i, key in enumerate(("low", "balanced", "quality", "custom")):
            p = PROFILES[key]
            row = ProfileRow(
                qual, p["label"], p["desc"], key, self.profile_var, self._on_profile_select,
                self.f_body_bold, self.f_small,
            )
            row.pack(fill="x", pady=1)
            self.profile_rows[key] = row

        custom = ctk.CTkFrame(qual, fg_color="transparent")
        custom.pack(fill="x", padx=(50, 0), pady=(3, 0))
        self._custom_entries = []
        ctk.CTkLabel(custom, text="Битрейт", font=self.f_small, text_color=MUTED, height=18).pack(side="left")
        e = self._make_entry(custom, self.bitrate_var, width=58, height=32)
        e.pack(side="left", padx=(5, 3)); self._custom_entries.append(e)
        ctk.CTkLabel(custom, text="Мбит/с", font=self.f_small, text_color=MUTED).pack(side="left", padx=(0, 14))
        ctk.CTkLabel(custom, text="FPS", font=self.f_small, text_color=MUTED).pack(side="left")
        e = self._make_entry(custom, self.fps_var, width=52, height=32)
        e.pack(side="left", padx=(5, 14)); self._custom_entries.append(e)
        ctk.CTkLabel(custom, text="Макс. сторона", font=self.f_small, text_color=MUTED).pack(side="left")
        e = self._make_entry(custom, self.max_size_var, width=64, height=32)
        e.pack(side="left", padx=(5, 3)); self._custom_entries.append(e)
        ctk.CTkLabel(custom, text="px", font=self.f_small, text_color=MUTED).pack(side="left")

        audio = ctk.CTkFrame(qual, fg_color="transparent")
        audio.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(audio, text="Звук", font=self.f_body_bold, text_color=TEXT, height=24).pack(side="left", padx=(0, 12))
        ctk.CTkLabel(audio, text="кодек", font=self.f_small, text_color=MUTED).pack(side="left")
        self._make_combobox(audio, self.audio_codec_var, list(AUDIO_CODECS.keys()), width=112, height=32).pack(
            side="left", padx=(5, 14)
        )
        ctk.CTkLabel(audio, text="буфер", font=self.f_small, text_color=MUTED).pack(side="left")
        self._make_combobox(audio, self.audio_buffer_var,
                            ["50", "60", "80", "100", "120", "150", "200"],
                            width=72, height=32, state="normal").pack(side="left", padx=(5, 4))
        ctk.CTkLabel(audio, text="мс", font=self.f_small, text_color=MUTED).pack(side="left", padx=(0, 14))
        ctk.CTkLabel(audio, text="выход", font=self.f_small, text_color=MUTED).pack(side="left")
        self._make_combobox(audio, self.audio_output_buffer_var, ["10", "20", "30", "40", "50", "60", "80"],
                            width=72, height=32, state="normal").pack(side="left", padx=(5, 4))
        ctk.CTkLabel(audio, text="мс", font=self.f_small, text_color=MUTED).pack(side="left", padx=(0, 14))
        ctk.CTkLabel(audio, text="треск? поднимите буфер до 150–200 мс",
                     font=self.f_small, text_color=MUTED).pack(side="left")
        source_row = ctk.CTkFrame(qual, fg_color="transparent")
        source_row.pack(fill="x", pady=(6, 0))
        ctk.CTkLabel(source_row, text="Источник", font=self.f_small, text_color=MUTED).pack(side="left", padx=(0, 8))
        self._make_combobox(source_row, self.audio_source_var, list(AUDIO_SOURCES.keys()),
                            width=292, height=32).pack(side="left", padx=(0, 14))
        self.dup_check = ctk.CTkCheckBox(
            source_row,
            text="Дублировать звук на телефоне  (работает только с playback)",
            variable=self.dup_var, onvalue=True, offvalue=False, height=26,
            checkbox_width=20, checkbox_height=20, corner_radius=6, border_width=2,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color="#6d6f78",
            checkmark_color="#ffffff", text_color=TEXT2, font=self.f_small,
        )
        self.dup_check.pack(side="left")
        self.audio_source_var.trace_add("write", lambda *_: self._on_audio_source_change())

        control = ctk.CTkFrame(qual, fg_color="transparent")
        control.pack(fill="x", pady=(6, 0))
        ctk.CTkLabel(control, text="Управление с ПК", font=self.f_body_bold, text_color=TEXT,
                     height=24).pack(side="left", padx=(0, 12))
        self._make_combobox(control, self.control_var, list(CONTROL_MODES.keys()), width=190, height=32).pack(
            side="left", padx=(0, 12)
        )
        ctk.CTkLabel(control, text="UHID: мышь захватывается, LAlt — вернуть курсор; без ошибок INJECT_EVENTS на Xiaomi",
                     font=self.f_small, text_color=MUTED).pack(side="left")

        # ===== 3. Стрим =====
        stream = self._make_card(root, "Стрим", expand=True)
        bar = ctk.CTkFrame(stream, fg_color="transparent")
        bar.pack(fill="x")

        self.start_btn = self._make_button(bar, "▶   Запустить", self.start_stream, kind="primary",
                                           width=152, height=40)
        self.start_btn.pack(side="left")
        self.stop_btn = self._make_button(bar, "■   Остановить", self.stop_stream, kind="danger",
                                          width=152, height=40)
        self.stop_btn.configure(state="disabled", fg_color=RED_DISABLED, hover_color=RED_DISABLED)
        self.stop_btn.pack(side="left", padx=8)

        self.auto_check = ctk.CTkCheckBox(
            bar, text="Автопереподключение при обрыве", variable=self.auto_reconnect_var,
            onvalue=True, offvalue=False, height=26, checkbox_width=20, checkbox_height=20,
            corner_radius=6, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            border_color="#6d6f78", checkmark_color="#ffffff", text_color=TEXT2,
            font=self.f_small,
        )
        self.auto_check.pack(side="left", padx=(10, 0))

        self.topmost_check = ctk.CTkCheckBox(
            bar, text="Поверх всех окон", variable=self.always_on_top_var,
            onvalue=True, offvalue=False, height=26, checkbox_width=20, checkbox_height=20,
            corner_radius=6, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            border_color="#6d6f78", checkmark_color="#ffffff", text_color=TEXT2,
            font=self.f_small, command=self._on_topmost_toggle,
        )
        self.topmost_check.pack(side="left", padx=(10, 0))

        self.status_label = ctk.CTkLabel(bar, textvariable=self.status_var, font=self.f_body_bold,
                                         text_color=MUTED, height=24)
        self.status_label.pack(side="right", padx=(0, 4))

        vol = ctk.CTkFrame(stream, fg_color="transparent")
        vol.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(vol, text="Громкость", font=self.f_body_bold, text_color=TEXT,
                     height=24).pack(side="left")
        self.volume_slider = ctk.CTkSlider(
            vol, from_=0, to=100, number_of_steps=100, variable=self.volume_var,
            command=self._on_volume_slider, width=230, height=18, corner_radius=9,
            button_corner_radius=9, button_length=10, border_width=0,
            fg_color=INPUT, progress_color=ACCENT, button_color=TEXT, button_hover_color="#ffffff",
            bg_color=PANEL, scroll_step=0.05, hover=True,
        )
        self.volume_slider.pack(side="left", padx=(12, 10))
        ctk.CTkLabel(vol, textvariable=self.volume_label_var, font=self.f_body_bold, text_color=TEXT,
                     width=50, anchor="w", height=24).pack(side="left")
        ctk.CTkLabel(vol, text="звук стрима на ПК  ·  также внизу окна стрима при наведении",
                     font=self.f_small, text_color=MUTED, height=24).pack(side="left", padx=(10, 0))

        self.log_text = ctk.CTkTextbox(
            stream, height=80, corner_radius=10, border_width=1, border_color=INPUT_BORDER,
            fg_color=INPUT, text_color="#dbdee1", font=self.f_mono, wrap="word",
            scrollbar_button_color="#3f4147", scrollbar_button_hover_color="#5c5f66",
            border_spacing=4,
        )
        self.log_text.pack(fill="both", expand=True, pady=(10, 0))
        for tag, color in (("info", "#dbdee1"), ("cmd", "#8ea1ff"), ("ok", "#57f287"),
                           ("error", "#ff7b7b"), ("dim", "#949ba4"), ("time", "#6d6f78")):
            self.log_text.tag_config(tag, foreground=color)
        self.log_text.configure(state="disabled")

        # --- подвал ---
        footer = ctk.CTkFrame(root, fg_color="transparent")
        footer.pack(fill="x")
        self.version_var = tk.StringVar(value="")
        ctk.CTkLabel(footer, textvariable=self.version_var, font=self.f_small,
                     text_color=MUTED, height=18).pack(side="left")
        ctk.CTkLabel(footer, text="Настройки сохраняются автоматически", font=self.f_small,
                     text_color="#6d7480", height=18).pack(side="right")

    def _apply_settings(self) -> None:
        s = self.settings
        self.ip_var.set(s.get("ip", ""))
        self.pair_port_var.set(s.get("pair_port", ""))
        self.connect_port_var.set(s.get("connect_port", ""))
        if s.get("profile") in PROFILES:
            self.profile_var.set(s["profile"])
        self.bitrate_var.set(s.get("bitrate", "16"))
        self.fps_var.set(s.get("fps", "60"))
        self.max_size_var.set(s.get("max_size", "1920"))
        self.dup_var.set(bool(s.get("dup_audio", False)))
        self.auto_reconnect_var.set(bool(s.get("auto_reconnect", True)))
        self.always_on_top_var.set(bool(s.get("always_on_top", False)))
        self.audio_codec_var.set(AUDIO_CODEC_LABELS.get(s.get("audio_codec", "raw"), "PCM (raw)"))
        self.audio_buffer_var.set(str(s.get("audio_buffer", "100")))
        self.audio_output_buffer_var.set(str(s.get("audio_output_buffer", "30")))
        source = s.get("audio_source", "playback" if s.get("dup_audio") else "output")
        self.audio_source_var.set(AUDIO_SOURCE_LABELS.get(source, AUDIO_SOURCE_LABELS["output"]))
        self.control_var.set(CONTROL_LABELS.get(s.get("control_mode", "sdk"), "Обычное (SDK)"))
        try:
            volume = float(s.get("volume", 100))
        except (TypeError, ValueError):
            volume = 100.0
        volume = max(0.0, min(100.0, volume))
        self.volume_var.set(volume)
        self._volume_target = float(round(volume))
        self._on_audio_source_change()
        self._on_profile_change()

    # ---------- громкость ----------

    def _on_volume_var_change(self, *_args) -> None:
        try:
            value = int(round(float(self.volume_var.get())))
        except Exception:
            value = 100
        self.volume_label_var.set(f"{max(0, min(100, value))} %")

    def _on_volume_slider(self, value: float) -> None:
        """Пользователь подвинул ползунок (в главном окне или в оверлее)."""
        level = float(max(0.0, min(100.0, round(float(value)))))
        try:
            if abs(float(self.volume_var.get()) - level) > 1e-9:
                self.volume_var.set(level)
        except Exception:
            pass
        self._volume_target = level
        self._schedule_volume_apply()
        self._schedule_volume_save()

    def step_volume(self, delta: float) -> None:
        current = float(round(self.volume_var.get()))
        new = max(0.0, min(100.0, current + delta))
        if new != current:
            self.volume_var.set(new)
            self._on_volume_slider(new)

    def _schedule_volume_apply(self, delay_ms: int = 60) -> None:
        p = self.proc
        if not p or p.poll() is not None:
            return
        if self._volume_apply_after_id is not None:
            return
        self._volume_apply_after_id = self.after(delay_ms, self._flush_volume_apply)

    def _flush_volume_apply(self) -> None:
        self._volume_apply_after_id = None
        p = self.proc
        if not p or p.poll() is not None:
            return
        self._volume_worker.set(p.pid, self._volume_target)

    def _schedule_volume_save(self, delay_ms: int = 500) -> None:
        if self._volume_save_after_id is not None:
            return
        self._volume_save_after_id = self.after(delay_ms, self._flush_volume_save)

    def _flush_volume_save(self) -> None:
        self._volume_save_after_id = None
        self._save_settings()

    def _cancel_volume_timers(self) -> None:
        for attr in ("_volume_apply_after_id", "_volume_save_after_id"):
            aid = getattr(self, attr)
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)

    def toggle_topmost(self) -> None:
        """Переключить «поверх всех окон» (вызывается булавкой в окне стрима)."""
        self.always_on_top_var.set(not bool(self.always_on_top_var.get()))
        self._on_topmost_toggle()

    def _on_topmost_toggle(self) -> None:
        pinned = bool(self.always_on_top_var.get())
        if self.pin_overlay is not None:
            self.pin_overlay._refresh()
            hwnd = self.pin_overlay._stream_hwnd
            if hwnd and self.proc is not None and self.proc.poll() is None:
                try:
                    set_window_topmost(hwnd, pinned)
                except Exception:
                    pass
        self._save_settings()

    def _attach_volume(self, pid: int) -> None:
        """После запуска scrcpy дождаться его аудио-сессии и применить громкость."""
        if not HAS_AUDIO_API:
            self.log("Регулировка громкости недоступна: не установлена библиотека pycaw.", "dim")
            return
        self._volume_worker.set(pid, self._volume_target, retry_for=15.0)

    # ---------- логи и очередь событий ----------

    def log(self, text: str, level: str = "info") -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{ts}  ", "time")
        self.log_text.insert("end", f"{text}\n", level)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _log_output(self, output: str, level: str = "dim") -> None:
        for line in output.splitlines():
            if line.strip():
                self.q.put(("log", line.rstrip(), level))

    def _poll(self) -> None:
        try:
            while True:
                ev = self.q.get_nowait()
                kind = ev[0]
                if kind == "log":
                    self.log(ev[1], ev[2] if len(ev) > 2 else "info")
                elif kind == "devices":
                    self._set_devices(ev[1])
                elif kind == "exit":
                    self._on_scrcpy_exit(ev[1])
                elif kind == "mdns":
                    self._on_mdns(ev[1])
                elif kind == "reconnect_result":
                    self._on_reconnect_result(*ev[1:])
                elif kind == "set_status":
                    self._set_status(ev[1])
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _set_status(self, text: str, color: str = MUTED) -> None:
        self.status_var.set(text)
        self.status_label.configure(text_color=color)

    def _set_running_buttons(self, running: bool) -> None:
        """running=True — стрим/переподключение активно: старт недоступен, стоп доступен."""
        if running:
            self.start_btn.configure(state="disabled")
            self.stop_btn.configure(state="normal", fg_color=RED, hover_color=RED_HOVER)
        else:
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled", fg_color=RED_DISABLED, hover_color=RED_DISABLED)

    def _update_conn_pill(self) -> None:
        connected = [s for s, st, _ in self.devices if st == "device"]
        if connected:
            extra = f" +{len(connected) - 1}" if len(connected) > 1 else ""
            text = f"●  Подключено · {connected[0]}{extra}"
            bg, fg = "#1e3a2c", "#57f287"
        elif self.devices:
            text = "●  Требует внимания"
            bg, fg = "#3b2f18", "#f0b232"
        else:
            text = "●  Нет подключения"
            bg, fg = PANEL, MUTED
        self.conn_var.set(text)
        self.conn_pill.configure(fg_color=bg)
        self.conn_label.configure(text_color=fg)

    # ---------- версии и устройства ----------

    def _probe_versions(self) -> None:
        _, out_s = run_cmd(SCRCPY, ["--version"])
        _, out_a = run_cmd(ADB, ["version"])
        s_line = out_s.splitlines()[0].strip() if out_s.strip() else "scrcpy ?"
        a_line = ""
        for line in out_a.splitlines():
            if line.strip().startswith("Android Debug Bridge"):
                a_line = line.strip()
                break
        self.q.put(("log", f"{s_line}  ·  {a_line or 'adb ?'}", "dim"))

    def refresh_devices(self) -> None:
        if not ADB.exists():
            return
        def work() -> None:
            _, out = run_cmd(ADB, ["devices", "-l"])
            self.q.put(("devices", parse_devices(out)))
        threading.Thread(target=work, daemon=True).start()

    def _set_devices(self, devices: list[tuple[str, str, str]]) -> None:
        prev = self._current_serial() or self.settings.get("serial", "")
        self.devices = devices
        self._display_to_serial = {}
        values = []
        for serial, state, model in devices:
            label = f"{serial}  [{state}]" + (f"  {model}" if model else "")
            self._display_to_serial[label] = serial
            values.append(label)
        self.device_box.configure(values=values or [""])
        chosen = ""
        for label, serial in self._display_to_serial.items():
            if serial == prev:
                chosen = label
                break
        if not chosen and values:
            for label, serial in self._display_to_serial.items():
                if "[device]" in label:
                    chosen = label
                    break
            chosen = chosen or values[0]
        self.device_var.set(chosen)
        self._update_conn_pill()
        if devices:
            self.log("Устройства: " + ", ".join(f"{s} [{st}]" for s, st, _ in devices), "dim")
        else:
            self.log("Устройства не найдены — подключите телефон по Wi-Fi (см. подсказку выше).", "dim")

    def _current_serial(self) -> str | None:
        return self._display_to_serial.get(self.device_var.get())

    def _host_ports(self) -> tuple[str, str, str]:
        ip = self.ip_var.get().strip()
        pport = self.pair_port_var.get().strip()
        cport = self.connect_port_var.get().strip()
        # разрешаем вставить "ip:port" в поле IP
        if ":" in ip:
            h, _, p = ip.rpartition(":")
            ip, p = h.strip(), p.strip()
            if not cport:
                cport = p
            elif not pport:
                pport = p
        return ip, pport, cport

    # ---------- сопряжение и подключение ----------

    def do_pair(self) -> None:
        ip, pport, _ = self._host_ports()
        code = self.code_var.get().strip()
        if not ip or not pport or not code:
            messagebox.showwarning("Не хватает данных", "Укажите IP, порт сопряжения и код из окна «Сопряжение по коду».")
            return
        def work() -> None:
            self.q.put(("log", f"Сопряжение с {ip}:{pport} …", "info"))
            rc, out = run_cmd(ADB, ["pair", f"{ip}:{pport}", code], timeout=40)
            self._log_output(out)
            if "Successfully paired" in out or (rc == 0 and "paired" in out.lower()):
                self.q.put(("log", "Сопряжение успешно. Теперь введите порт подключения и нажмите «Подключить».", "ok"))
            else:
                self.q.put(("log", "Сопряжение не удалось — проверьте IP, порт сопряжения и код.", "error"))
        threading.Thread(target=work, daemon=True).start()

    def do_connect(self) -> None:
        ip, _, cport = self._host_ports()
        if not ip or not cport:
            messagebox.showwarning("Не хватает данных", "Укажите IP и порт подключения (главный экран «Беспроводной отладки»).")
            return
        self._save_settings()
        def work() -> None:
            self.q.put(("log", f"Подключение к {ip}:{cport} …", "info"))
            rc, out = run_cmd(ADB, ["connect", f"{ip}:{cport}"], timeout=25)
            self._log_output(out)
            low = out.lower()
            if "connected to" in low:
                self.q.put(("log", "Подключено.", "ok"))
            else:
                self.q.put(("log", "Подключиться не удалось. Порт подключения меняется при каждом включении «Беспроводной отладки» — проверьте его на телефоне.", "error"))
            _, devs = run_cmd(ADB, ["devices", "-l"])
            self.q.put(("devices", parse_devices(devs)))
        threading.Thread(target=work, daemon=True).start()

    def do_disconnect(self) -> None:
        ip, _, cport = self._host_ports()
        def work() -> None:
            args = ["disconnect"]
            if ip and cport:
                args.append(f"{ip}:{cport}")
            rc, out = run_cmd(ADB, args, timeout=15)
            self._log_output(out)
            _, devs = run_cmd(ADB, ["devices", "-l"])
            self.q.put(("devices", parse_devices(devs)))
        threading.Thread(target=work, daemon=True).start()

    def do_discover(self) -> None:
        if not ADB.exists():
            return
        def work() -> None:
            self.q.put(("log", "Поиск устройств в сети (mDNS)…", "info"))
            rc, out = run_cmd(ADB, ["mdns", "services"], timeout=15)
            self._log_output(out)
            found = parse_mdns(out)
            if found:
                self.q.put(("mdns", found))
            else:
                self.q.put(("log", "Службы mDNS не найдены — введите IP и порты вручную.", "dim"))
        threading.Thread(target=work, daemon=True).start()

    def _on_mdns(self, found: list[tuple[str, str]]) -> None:
        for kind, addr in found:
            ip, _, port = addr.rpartition(":")
            if kind == "pair":
                if not self.ip_var.get().strip():
                    self.ip_var.set(ip)
                self.pair_port_var.set(port)
                self.log(f"Найдена служба сопряжения: {addr} — нажмите «Сопряжение по коду» на телефоне и введите код.", "ok")
            else:
                if not self.ip_var.get().strip():
                    self.ip_var.set(ip)
                self.connect_port_var.set(port)
                self.log(f"Найдена служба подключения: {addr}. Нажмите «Подключить».", "ok")

    # ---------- профиль и запуск ----------

    def _on_audio_source_change(self) -> None:
        is_playback = AUDIO_SOURCES.get(self.audio_source_var.get(), "output") == "playback"
        self.dup_check.configure(state="normal" if is_playback else "disabled")

    def _on_profile_change(self) -> None:
        is_custom = self.profile_var.get() == "custom"
        for e in self._custom_entries:
            e.configure(state="normal" if is_custom else "disabled",
                        text_color=TEXT if is_custom else "#6d7480")

    def _on_profile_select(self) -> None:
        self._on_profile_change()
        p = PROFILES.get(self.profile_var.get())
        if p:
            self.audio_buffer_var.set(str(p["audio_buffer"]))

    def build_args(self, serial: str) -> list[str]:
        key = self.profile_var.get()
        p = PROFILES.get(key, PROFILES["low"])
        fps, bitrate, max_size = p["fps"], p["bitrate"], p["max_size"]
        video_buffer = p["video_buffer"]
        audio_codec = AUDIO_CODECS.get(self.audio_codec_var.get(), "raw")

        try:
            audio_buffer = int(self.audio_buffer_var.get().strip())
            if not (5 <= audio_buffer <= 500):
                raise ValueError
        except ValueError:
            raise ValueError("Аудио-буфер: целое число от 5 до 500 мс.")

        try:
            audio_output_buffer = int(self.audio_output_buffer_var.get().strip())
            if not (5 <= audio_output_buffer <= 200):
                raise ValueError
        except ValueError:
            raise ValueError("Выходной аудио-буфер: целое число от 5 до 200 мс.")

        if key == "custom":
            try:
                fps = int(self.fps_var.get())
                bitrate_m = float(self.bitrate_var.get().replace(",", "."))
                max_size = int(self.max_size_var.get())
                if not (1 <= fps <= 240) or not (1 <= max_size <= 4096) or not (0.5 <= bitrate_m <= 200):
                    raise ValueError
            except ValueError:
                raise ValueError("Проверьте свои параметры: FPS 1–240, битрейт 0.5–200 Мбит/с, сторона 1–4096 px.")
            bitrate = f"{bitrate_m:g}M"

        control = CONTROL_MODES.get(self.control_var.get(), "sdk")
        args = [
            "-s", serial,
            "--window-title=Экран телефона",
            "--video-codec=h264",
            f"--max-fps={fps}",
            f"--max-size={max_size}",
            f"--video-bit-rate={bitrate}",
            f"--audio-codec={audio_codec}",
            f"--audio-buffer={audio_buffer}",
            f"--audio-output-buffer={audio_output_buffer}",
            f"--video-buffer={video_buffer}",
        ]
        # --stay-awake несовместим с --no-control (scrcpy завершается с ошибкой)
        if control != "off":
            args.append("--stay-awake")
        audio_source = AUDIO_SOURCES.get(self.audio_source_var.get(), "output")
        if audio_source == "playback":
            args += ["--audio-source=playback"]
            if self.dup_var.get():
                args += ["--audio-dup"]
        else:
            args += ["--audio-source=output"]
        if key == "low":
            args += ["--print-fps"]
        if control == "uhid":
            args += ["--keyboard=uhid", "--mouse=uhid"]
        elif control == "off":
            args += ["--no-control"]
        if self.always_on_top_var.get():
            args.append("--always-on-top")
        return args

    def _launch(self, serial: str, args: list[str]) -> bool:
        """Запустить процесс scrcpy. Возвращает True при успехе."""
        self._save_settings()
        self.log("$ scrcpy " + " ".join(args), "cmd")
        try:
            self.proc = subprocess.Popen(
                [str(SCRCPY), *args],
                cwd=str(SCRCPY_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as e:
            self.log(f"Не удалось запустить scrcpy: {e}", "error")
            self.proc = None
            return False
        self._last_serial = serial
        self._stopping = False
        self._reconnecting = False
        self._reconnect_attempt = 0
        self._fatal_config_error = False
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        self._attach_volume(self.proc.pid)
        self._set_status("●  Работает", "#57f287")
        self._set_running_buttons(True)
        return True

    def start_stream(self) -> None:
        if self.proc and self.proc.poll() is None:
            return
        if not SCRCPY.exists():
            messagebox.showerror("scrcpy не найден", f"Ожидался файл {SCRCPY}.\nСкачайте Windows-релиз scrcpy и распакуйте в tools\\scrcpy.")
            return
        # ручной запуск отменяет отложенное переподключение
        self._cancel_reconnect_timer()
        self._reconnecting = False
        serial = self._current_serial()
        if not serial:
            messagebox.showwarning("Нет устройства", "Сначала подключите телефон по Wi-Fi (раздел 1).")
            return
        state = next((st for sn, st, _ in self.devices if sn == serial), None)
        if state != "device":
            messagebox.showwarning(
                "Устройство не готово",
                f"Устройство {serial} в состоянии «{state or 'неизвестно'}».\n"
                "Если «unauthorized» — подтвердите отладку на телефоне. Если «offline» — переподключитесь.",
            )
            return
        try:
            args = self.build_args(serial)
        except ValueError as e:
            messagebox.showerror("Параметры", str(e))
            return
        self._launch(serial, args)

    _FATAL_MARKERS = (
        "cannot request", "unknown option", "unrecognized option",
        "invalid option", "could not parse", "do not know how",
    )

    def _reader(self, proc: subprocess.Popen) -> None:
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                level = "error" if ("ERROR" in line or "error" in line) else "dim"
                low = line.lower()
                if "error" in low and any(m in low for m in self._FATAL_MARKERS):
                    self._fatal_config_error = True
                self.q.put(("log", line.rstrip(), level))
        except Exception as e:
            self.q.put(("log", f"Ошибка чтения вывода scrcpy: {e}", "error"))
        rc = proc.wait()
        self.q.put(("exit", rc))

    def _on_scrcpy_exit(self, rc: int) -> None:
        self.proc = None
        self._volume_worker.reset()
        fatal = self._fatal_config_error
        self._fatal_config_error = False
        if fatal:
            # ошибка параметров запуска — переподключение не поможет, только зациклит попытки
            self._set_running_buttons(False)
            self._set_status("Остановлен", MUTED)
            self.log("scrcpy не смог запуститься из-за параметров — проверьте настройки в разделе «Качество, звук и управление».", "error")
            return
        if not self._stopping and self.auto_reconnect_var.get() and rc != 0 and self._wifi_addr():
            self.log("Соединение потеряно — запускаю автопереподключение…", "info")
            self._begin_reconnect()
            return
        self._set_running_buttons(False)
        self._set_status("Остановлен", MUTED)
        if rc == 0:
            self.log("scrcpy завершён.", "dim")
        else:
            self.log(f"scrcpy завершился с кодом {rc}.", "error")

    def stop_stream(self) -> None:
        self._stopping = True
        was_reconnecting = self._reconnecting or self._reconnect_after_id is not None
        self._reconnecting = False
        self._cancel_reconnect_timer()
        p = self.proc
        if not p or p.poll() is not None:
            if was_reconnecting:
                self.log("Автопереподключение отменено.", "dim")
                self._set_running_buttons(False)
                self._set_status("Остановлен", MUTED)
            return
        self.log("Остановка scrcpy…", "info")
        try:
            p.terminate()
        except Exception:
            return
        def killer() -> None:
            try:
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        threading.Thread(target=killer, daemon=True).start()

    # ---------- автопереподключение ----------

    def _wifi_addr(self) -> str | None:
        for cand in (self._last_serial, self._current_serial()):
            if is_ip_port(cand):
                return cand
        ip, _, cport = self._host_ports()
        if ip and cport:
            return f"{ip}:{cport}"
        return None

    def _cancel_reconnect_timer(self) -> None:
        if self._reconnect_after_id is not None:
            try:
                self.after_cancel(self._reconnect_after_id)
            except Exception:
                pass
            self._reconnect_after_id = None

    def _begin_reconnect(self) -> None:
        self._reconnecting = True
        self._reconnect_attempt = 0
        self._set_status("●  Переподключение…", AMBER)
        self._set_running_buttons(True)
        self._reconnect_tick()

    def _reconnect_tick(self) -> None:
        self._reconnect_after_id = None
        if not self._reconnecting or self._stopping:
            return
        self._reconnect_attempt += 1
        attempt = self._reconnect_attempt
        if attempt > MAX_RECONNECT_ATTEMPTS:
            self.log("Автопереподключение: попытки исчерпаны.", "error")
            self._reconnecting = False
            self._set_running_buttons(False)
            self._set_status("Остановлен", MUTED)
            return
        addr = self._wifi_addr()
        if not addr:
            self.log("Автопереподключение невозможно: нет Wi-Fi адреса устройства.", "error")
            self._reconnecting = False
            self._set_running_buttons(False)
            self._set_status("Остановлен", MUTED)
            return
        self.log(f"Автопереподключение: попытка {attempt}/{MAX_RECONNECT_ATTEMPTS} — {addr}", "info")
        threading.Thread(target=self._reconnect_work, args=(addr, attempt), daemon=True).start()

    def _reconnect_work(self, addr: str, attempt: int) -> None:
        def try_connect(target: str) -> tuple[bool, list[tuple[str, str, str]]]:
            run_cmd(ADB, ["connect", target], timeout=15)
            _, out = run_cmd(ADB, ["devices", "-l"], timeout=10)
            devs = parse_devices(out)
            return any(s == target and st == "device" for s, st, _ in devs), devs

        ok, devs = try_connect(addr)
        if not ok:
            # порт подключения мог смениться — ищем актуальный через mDNS
            ip = addr.rpartition(":")[0]
            _, mout = run_cmd(ADB, ["mdns", "services"], timeout=10)
            for kind, maddr in parse_mdns(mout):
                if kind == "connect" and maddr.rpartition(":")[0] == ip and maddr != addr:
                    ok, devs = try_connect(maddr)
                    if ok:
                        addr = maddr
                        break
        self.q.put(("reconnect_result", attempt, addr, ok, devs))

    def _on_reconnect_result(self, attempt: int, addr: str, ok: bool,
                             devs: list[tuple[str, str, str]]) -> None:
        if not self._reconnecting or self._stopping:
            return
        # обновляем список устройств без лишней записи в лог
        self.devices = devs
        self._display_to_serial = {}
        values = []
        for serial, state, model in devs:
            label = f"{serial}  [{state}]" + (f"  {model}" if model else "")
            self._display_to_serial[label] = serial
            values.append(label)
        old = self.device_var.get()
        self.device_box.configure(values=values or [""])
        self.device_var.set(old if old in values else (values[0] if values else ""))

        if ok:
            ip, _, port = addr.rpartition(":")
            self.ip_var.set(ip)
            self.connect_port_var.set(port)
            self.log(f"Соединение восстановлено: {addr}", "ok")
            self._reconnecting = False
            self._reconnect_attempt = 0
            try:
                args = self.build_args(addr)
            except ValueError as e:
                self.log(f"Автопереподключение: {e}", "error")
                self._set_running_buttons(False)
                self._set_status("Остановлен", MUTED)
                return
            if not self._launch(addr, args):
                self._set_running_buttons(False)
                self._set_status("Остановлен", MUTED)
        else:
            delay = min(30, 2 ** attempt)
            self.log(f"Переподключиться не удалось. Следующая попытка через {delay} с…", "dim")
            self._update_conn_pill()
            self._reconnect_after_id = self.after(delay * 1000, self._reconnect_tick)

    # ---------- закрытие ----------

    def _on_close(self) -> None:
        self._stopping = True
        self._reconnecting = False
        self._cancel_reconnect_timer()
        self._cancel_volume_timers()
        self._volume_worker.reset()
        self._save_settings()
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=2)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self.destroy()


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
