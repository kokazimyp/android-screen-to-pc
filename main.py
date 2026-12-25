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

        self.status_label = ctk.CTkLabel(bar, textvariable=self.status_var, font=self.f_body_bold,
                                         text_color=MUTED, height=24)
        self.status_label.pack(side="right", padx=(0, 4))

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
        self.audio_codec_var.set(AUDIO_CODEC_LABELS.get(s.get("audio_codec", "raw"), "PCM (raw)"))
        self.audio_buffer_var.set(str(s.get("audio_buffer", "100")))
        self.audio_output_buffer_var.set(str(s.get("audio_output_buffer", "30")))
        source = s.get("audio_source", "playback" if s.get("dup_audio") else "output")
        self.audio_source_var.set(AUDIO_SOURCE_LABELS.get(source, AUDIO_SOURCE_LABELS["output"]))
        self.control_var.set(CONTROL_LABELS.get(s.get("control_mode", "sdk"), "Обычное (SDK)"))
        self._on_audio_source_change()
        self._on_profile_change()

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
