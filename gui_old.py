import os
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import queue
import subprocess
import tempfile
import threading
import time
import traceback
import wave
from datetime import datetime
from pathlib import Path

import customtkinter as ctk

import assistant
import providers
import settings
import tool_defs
import tools
import tts

try:
    import dashboard_ui
    DASH_ERROR = None
except Exception as _e:                      # e.g. psutil not installed
    dashboard_ui = None
    DASH_ERROR = str(_e)

import theme as _theme


def _c(name, default):
    return getattr(_theme, name, default)


BG_DARK = _c("BG_DARK", "#0B0E14")
SIDEBAR = _c("SIDEBAR", "#151826")
PANEL_DARK = _c("PANEL_DARK", "#131722")
ACCENT_BLUE = _c("ACCENT_BLUE", "#3b6cf6")
ACCENT_HOVER = _c("ACCENT_HOVER", "#2f58d0")
TEXT_WHITE = _c("TEXT_WHITE", "#ffffff")
TEXT_GREY = _c("TEXT_GREY", "#8b90a8")
GREEN = _c("GREEN", "#2ecc8f")
RED = _c("RED", "#ff6b6b")
RED_HOVER = _c("RED_HOVER", "#d95555")
FONT = _c("FONT", "Segoe UI")
FONT_TITLE = _c("FONT_TITLE", (FONT, 26, "bold"))
FONT_BOLD = _c("FONT_BOLD", (FONT, 13, "bold"))
CARD = "#232842"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

CONFIRM_TIMEOUT = 120
MAX_RESULTS_SHOWN = 10
ACTIVITY_ROWS = 5
DOWNLOAD_ROWS = 4
ICON_FILE = tools.BASE / "assets" / "icon.ico"
MODE_LABELS = {"auto": "Auto Mode", "online": "Online", "offline": "Offline"}


class App(ctk.CTk):
    def __init__(self):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mueen.ai.desktop.assistant")
        except Exception:
            pass
        super().__init__()
        self.title("NEXUS AI - Desktop Assistant")
        self._set_size()
        self.configure(fg_color=BG_DARK)
        if ICON_FILE.exists():
            self.after(250, self._set_icon)

        self.busy = False
        self.busy_started = 0.0
        self.welcome = None
        self.thinking = None
        self.listen_row = None
        self.recording = False
        self._stop_recording = False
        self._status_running = False
        self._shooting = False
        self._whisper = None
        self._whisper_name = None
        self._whisper_lock = threading.Lock()
        self.wrap_labels = []
        self.transcript = []
        self.cmd_hist = []
        self.hist_idx = 0
        self._resize_job = None
        self.settings_win = None
        self.toast_frame = None
        self.sys_overview = None
        self.pages = {}
        self.nav_buttons = {}
        self.current_page = None

        self.stream_row = None
        self.stream_header = None
        self.stream_lbl = None
        self.stream_text = ""
        self._stream_job = None

        self.q = queue.Queue()
        self.after(40, self._poll)

        tool_defs.set_confirm_handler(self.confirm_from_thread)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.build_sidebar()
        self.build_main()
        self.show_welcome()
        self.restore_history()
        self.show_page("dashboard")
        self.refresh_status(loop=True)

        self.bind("<Control-n>", lambda e: self.new_chat())
        self.bind("<Control-m>", lambda e: self.on_mic())
        self.bind("<Escape>", lambda e: self.on_escape())
        self.bind("<Configure>", self._on_resize)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- window ----------
    def _set_size(self):
        try:
            scale = float(self._get_window_scaling())
        except Exception:
            scale = 1.0
        sw = int(self.winfo_screenwidth() / scale)
        sh = int(self.winfo_screenheight() / scale)
        w, h = min(1350, sw - 60), min(850, sh - 120)
        self.geometry(f"{w}x{h}")
        self.minsize(min(1050, w), min(650, h))

    def _set_icon(self):
        try:
            self.iconbitmap(str(ICON_FILE))
        except Exception:
            pass

    def ui(self, fn, *args):
        """Call from any thread: runs fn(*args) on the main thread."""
        self.q.put((fn, args))

    def _poll(self):
        try:
            while True:
                fn, args = self.q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.after(40, self._poll)

    def on_close(self):
        self._stop_recording = True
        try:
            assistant.stop()
        except Exception:
            pass
        tts.stop()
        try:
            self.sys_overview.running = False     # stops the dashboard monitor loop
        except Exception:
            pass
        self.destroy()

    # ---------- sidebar ----------
    def build_sidebar(self):
        side = ctk.CTkFrame(self, width=240, corner_radius=0, fg_color=SIDEBAR)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)

        ctk.CTkLabel(side, text="NEXUS AI", font=FONT_TITLE,
                     text_color=ACCENT_BLUE).pack(anchor="w", padx=24, pady=(30, 2))
        ctk.CTkLabel(side, text="Desktop Assistant", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(anchor="w", padx=24, pady=(0, 14))

        self.status_badge = ctk.CTkLabel(
            side, text="Checking...", height=40, corner_radius=10,
            fg_color=BG_DARK, text_color=TEXT_GREY, font=(FONT, 12, "bold"))
        self.status_badge.pack(fill="x", padx=20, pady=(0, 18))

        ctk.CTkLabel(side, text="PAGES", font=(FONT, 11, "bold"),
                     text_color=TEXT_GREY).pack(anchor="w", padx=24, pady=(0, 4))
        for key, label in (("dashboard", "Dashboard"), ("assistant", "AI Assistant")):
            btn = ctk.CTkButton(
                side, text=label, height=42, corner_radius=10, anchor="w",
                font=(FONT, 14, "bold"), fg_color="transparent",
                text_color=TEXT_GREY, hover_color=PANEL_DARK,
                command=lambda k=key: self.show_page(k))
            btn.pack(fill="x", padx=14, pady=2)
            self.nav_buttons[key] = btn

        ctk.CTkLabel(side, text="TOOLS", font=(FONT, 11, "bold"),
                     text_color=TEXT_GREY).pack(anchor="w", padx=24, pady=(16, 4))
        for label, cmd in (
            ("Workspace", lambda: self.open_folder(tools.WORKSPACE)),
            ("Downloads", lambda: self.open_folder(tools.DOWNLOADS)),
            ("Action Log", self.open_log),
            ("Settings", self.open_settings),
        ):
            ctk.CTkButton(side, text=label, height=40, corner_radius=10, anchor="w",
                          font=(FONT, 14), fg_color="transparent", text_color=TEXT_WHITE,
                          hover_color=PANEL_DARK, command=cmd).pack(fill="x", padx=14, pady=2)

        self.speak_switch = ctk.CTkSwitch(
            side, text="Speak replies", font=(FONT, 13), text_color=TEXT_WHITE,
            command=self.on_speak_toggle)
        if settings.get("speak_replies"):
            self.speak_switch.select()
        self.speak_switch.pack(side="bottom", anchor="w", padx=24, pady=20)

    # ---------- main area ----------
    def build_main(self):
        main = ctk.CTkFrame(self, fg_color=BG_DARK, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")

        if dashboard_ui is not None:
            self.hero = dashboard_ui.HeroHeader(main, on_mode_change=self.on_pref)
        else:
            self.hero = ctk.CTkFrame(main, fg_color=ACCENT_BLUE, corner_radius=15, height=70)
            self.hero.pack_propagate(False)
            ctk.CTkLabel(self.hero, text="NEXUS AI", font=FONT_TITLE,
                         text_color="white").pack(side="left", padx=20)
            self.hero.mode_menu = ctk.CTkSegmentedButton(
                self.hero, values=list(MODE_LABELS.values()), command=self.on_pref)
            self.hero.mode_menu.pack(side="right", padx=20)
        self.hero.pack(fill="x", padx=20, pady=(10, 0))
        self._sync_mode_menu()

        host = ctk.CTkFrame(main, fg_color="transparent")
        host.pack(fill="both", expand=True, padx=10, pady=10)
        self.pages = {
            "dashboard": ctk.CTkFrame(host, fg_color="transparent"),
            "assistant": ctk.CTkFrame(host, fg_color="transparent"),
        }
        self.build_dashboard(self.pages["dashboard"])
        self.build_assistant(self.pages["assistant"])

    def _sync_mode_menu(self):
        menu = getattr(self.hero, "mode_menu", None)
        if menu is None:
            return
        try:
            menu.set(MODE_LABELS.get(assistant.get_preference(), "Auto Mode"))
        except Exception:
            pass

    def show_page(self, key):
        if key == self.current_page:
            return
        for k, frame in self.pages.items():
            if k != key:
                frame.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.current_page = key
        for k, btn in self.nav_buttons.items():
            active = (k == key)
            btn.configure(fg_color=PANEL_DARK if active else "transparent",
                          text_color=TEXT_WHITE if active else TEXT_GREY)
        if key == "assistant":
            self.after(80, self._page_ready)
        else:
            self.refresh_dashboard()

    def _page_ready(self):
        self._apply_wrap()
        self.scroll_bottom()
        self.entry.focus_set()

    # ---------- dashboard page ----------
    def _greeting(self):
        h = datetime.now().hour
        if h < 12:
            return "Good Morning!"
        if h < 18:
            return "Good Afternoon!"
        return "Good Evening!"

    def build_dashboard(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_columnconfigure(1, weight=0)
        page.grid_rowconfigure(0, weight=1)

        left = ctk.CTkScrollableFrame(page, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        self.greet_lbl = ctk.CTkLabel(left, text=self._greeting(), font=FONT_TITLE,
                                      text_color=TEXT_WHITE)
        self.greet_lbl.pack(anchor="w", pady=(10, 0))
        ctk.CTkLabel(left, text="What would you like me to do today?", font=(FONT, 16),
                     text_color=TEXT_GREY).pack(anchor="w", pady=(0, 14))

        ask = ctk.CTkFrame(left, fg_color=PANEL_DARK, corner_radius=24)
        ask.pack(fill="x", pady=(0, 14))
        ask.grid_columnconfigure(0, weight=1)
        self.dash_entry = ctk.CTkEntry(
            ask, height=44, border_width=0, fg_color="transparent", font=(FONT, 14),
            text_color=TEXT_WHITE, placeholder_text="Ask anything or type a command...")
        self.dash_entry.grid(row=0, column=0, sticky="ew", padx=(18, 8), pady=4)
        self.dash_entry.bind("<Return>", self.dash_send)
        ctk.CTkButton(ask, text="Send", width=80, height=36, corner_radius=18,
                      font=FONT_BOLD, fg_color=ACCENT_BLUE, hover_color=ACCENT_HOVER,
                      command=self.dash_send).grid(row=0, column=1, padx=(4, 8))

        cards = ctk.CTkFrame(left, fg_color="transparent")
        cards.pack(fill="x", pady=(0, 14))
        for title, subtitle, cmd in (
            ("Ask AI", "Chat with me", lambda: self.prefill("")),
            ("Find Files", "Search anything", lambda: self.prefill("find the file ")),
            ("Create File", "New text file", lambda: self.prefill("create a file named ")),
            ("Download", "From the internet", lambda: self.prefill("download ")),
        ):
            ctk.CTkButton(cards, text=f"{title}\n{subtitle}", height=75, corner_radius=12,
                          font=FONT_BOLD, fg_color=PANEL_DARK, hover_color=ACCENT_BLUE,
                          command=cmd).pack(side="left", expand=True, fill="x", padx=5)

        if dashboard_ui is not None:
            dashboard_ui.QuickToolsPanel(
                left,
                on_screenshot=self.take_screenshot,
                on_voice=self.on_mic,
                on_calc=lambda: self.quick_open_app("calculator"),
                on_notepad=lambda: self.quick_open_app("notepad"),
            ).pack(fill="x", pady=(0, 14))

        row = ctk.CTkFrame(left, fg_color="transparent")
        row.pack(fill="x", pady=(0, 10))
        row.grid_columnconfigure((0, 1), weight=1, uniform="cols")
        self.activity_box = self._make_card(row, "Recent Activity", 0, self.open_log)
        self.downloads_box = self._make_card(
            row, "Recent Downloads", 1, lambda: self.open_folder(tools.DOWNLOADS))

        if dashboard_ui is not None:
            self.sys_overview = dashboard_ui.SystemOverviewPanel(page)
            self.sys_overview.grid(row=0, column=1, sticky="nsew")
        else:
            box = ctk.CTkFrame(page, fg_color=PANEL_DARK, corner_radius=15, width=300)
            box.grid(row=0, column=1, sticky="nsew")
            ctk.CTkLabel(box, text="System panel unavailable\n\nRun: pip install psutil\n\n"
                                   f"({DASH_ERROR})", font=(FONT, 12), text_color=TEXT_GREY,
                         wraplength=260, justify="left").pack(padx=20, pady=30)

    def _make_card(self, parent, title, col, view_cmd):
        card = ctk.CTkFrame(parent, fg_color=PANEL_DARK, corner_radius=15)
        card.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(head, text=title, font=(FONT, 14, "bold"),
                     text_color=TEXT_WHITE).pack(side="left")
        ctk.CTkButton(head, text="View all", width=60, height=22, fg_color="transparent",
                      text_color=ACCENT_BLUE, hover_color=CARD, font=(FONT, 11),
                      command=view_cmd).pack(side="right")
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=16, pady=(0, 12))
        return body

    def refresh_dashboard(self):
        self.greet_lbl.configure(text=self._greeting())
        self._fill_activity()
        self._fill_downloads()

    def _read_activity(self, n=ACTIVITY_ROWS):
        try:
            with open(tool_defs.LOG_FILE, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - 20000))
                lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return []
        rows = []
        for line in reversed(lines):
            parts = [p.strip() for p in line.split("|", 3)]
            if len(parts) == 4:
                rows.append(parts)
            if len(rows) >= n:
                break
        return rows

    def _fill_activity(self):
        for w in self.activity_box.winfo_children():
            w.destroy()
        rows = self._read_activity()
        if not rows:
            ctk.CTkLabel(self.activity_box, text="No activity yet.", font=(FONT, 12),
                         text_color=TEXT_GREY).pack(anchor="w", pady=4)
            return
        for ts, tool, status, detail in rows:
            line = ctk.CTkFrame(self.activity_box, fg_color="transparent")
            line.pack(fill="x", pady=3)
            color = GREEN if status == "OK" else (RED if status == "ERROR" else TEXT_GREY)
            ctk.CTkLabel(line, text=tool.replace("_", " ").title(), font=(FONT, 12, "bold"),
                         text_color=color).pack(anchor="w")
            ctk.CTkLabel(line, text=f"{detail[:50]}  |  {ts[11:16]}", font=(FONT, 11),
                         text_color=TEXT_GREY).pack(anchor="w")

    def _fill_downloads(self):
        for w in self.downloads_box.winfo_children():
            w.destroy()
        files = []
        try:
            for p in Path(tools.DOWNLOADS).iterdir():
                if p.is_file() and not p.name.endswith(".part"):
                    files.append((p.stat().st_mtime, p))
        except OSError:
            pass
        files.sort(key=lambda t: -t[0])
        if not files:
            ctk.CTkLabel(self.downloads_box, text="No downloads yet.", font=(FONT, 12),
                         text_color=TEXT_GREY).pack(anchor="w", pady=4)
            return
        for _, p in files[:DOWNLOAD_ROWS]:
            try:
                kb = max(1, p.stat().st_size // 1024)
            except OSError:
                kb = 0
            ctk.CTkButton(
                self.downloads_box, text=f"{p.name[:28]}   ({kb} KB)", height=28,
                anchor="w", font=(FONT, 12), fg_color="transparent", text_color=TEXT_WHITE,
                hover_color=CARD, command=lambda q=str(p): self.show_in_folder(q)).pack(fill="x")

    def dash_send(self, event=None):
        text = self.dash_entry.get().strip()
        if not text or self.busy:
            return
        self.dash_entry.delete(0, "end")
        self.submit(text)

    # ---------- quick tools (no AI needed) ----------
    def _log_action(self, tool, ok, detail):
        try:
            tool_defs._log(tool, "OK" if ok else "ERROR", detail)
        except Exception:
            pass

    def quick_open_app(self, name):
        def work():
            result = tools.open_app(name)
            self.ui(self._quick_done, "open_app", result)
        threading.Thread(target=work, daemon=True).start()

    def _quick_done(self, tool, result):
        ok = not str(result).startswith("Error")
        self._log_action(tool, ok, result)
        self.toast(result, ok)
        self.refresh_dashboard()

    def take_screenshot(self):
        if self._shooting:
            return
        self._shooting = True
        self.withdraw()                       # hide the app so it is not in the picture
        self.after(450, self._grab_screen)

    def _grab_screen(self):
        path, err = None, None
        try:
            from PIL import ImageGrab
            Path(tools.WORKSPACE).mkdir(parents=True, exist_ok=True)
            path = Path(tools.WORKSPACE) / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
            ImageGrab.grab().save(path)
        except Exception as e:
            err = e
        finally:
            self.deiconify()
            self.lift()
            self._shooting = False
        if err is not None:
            self._log_action("screenshot", False, str(err))
            self.toast(f"Screenshot failed: {err}", False)
        else:
            self._log_action("screenshot", True, f"Saved {path}")
            self.toast(f"Screenshot saved: {path.name}")
        self.refresh_dashboard()

    def toast(self, text, ok=True):
        if self.toast_frame is not None:
            try:
                self.toast_frame.destroy()
            except Exception:
                pass
        frame = ctk.CTkFrame(self, fg_color=PANEL_DARK, border_width=1,
                             border_color=GREEN if ok else RED, corner_radius=12)
        ctk.CTkLabel(frame, text=str(text)[:160], font=(FONT, 12), text_color=TEXT_WHITE,
                     wraplength=520, justify="left").pack(padx=16, pady=10)
        frame.place(relx=0.5, rely=0.97, anchor="s")
        frame.lift()
        self.toast_frame = frame
        self.after(3000, lambda fr=frame: self._drop_toast(fr))

    def _drop_toast(self, frame):
        try:
            frame.destroy()
        except Exception:
            pass
        if self.toast_frame is frame:
            self.toast_frame = None

    # ---------- assistant page ----------
    def build_assistant(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(0, 6))
        ctk.CTkLabel(head, text="AI Chat", font=(FONT, 20, "bold"),
                     text_color=TEXT_WHITE).pack(side="left")
        for label, cmd in (("Export", self.export_chat), ("New Chat", self.new_chat)):
            ctk.CTkButton(head, text=label, width=90, height=32, corner_radius=10,
                          font=(FONT, 12, "bold"), fg_color=CARD, hover_color=ACCENT_BLUE,
                          command=cmd).pack(side="right", padx=(6, 0))

        self.chat = ctk.CTkScrollableFrame(page, fg_color="transparent", corner_radius=0)
        self.chat.grid(row=1, column=0, sticky="nsew", pady=(0, 10))

        self.busy_bar = ctk.CTkFrame(page, fg_color="transparent")
        self.busy_bar.grid(row=2, column=0, sticky="ew", padx=32, pady=(6, 0))
        self.busy_text = ctk.CTkLabel(self.busy_bar, text="Processing...", font=(FONT, 11),
                                      text_color=TEXT_GREY)
        self.busy_text.pack(anchor="w")
        self.progress = ctk.CTkProgressBar(self.busy_bar, mode="indeterminate", height=4,
                                           progress_color=ACCENT_BLUE, fg_color=PANEL_DARK)
        self.progress.pack(fill="x", pady=(4, 0))
        self.busy_bar.grid_remove()

        bar = ctk.CTkFrame(page, fg_color=PANEL_DARK, corner_radius=28)
        bar.grid(row=3, column=0, sticky="ew", padx=20, pady=(10, 10))
        bar.grid_columnconfigure(0, weight=1)

        self.entry = ctk.CTkEntry(
            bar, height=48, border_width=0, fg_color="transparent", font=(FONT, 14),
            text_color=TEXT_WHITE, placeholder_text="Type a command or ask a question...")
        self.entry.grid(row=0, column=0, sticky="ew", padx=(20, 8), pady=6)
        self.entry.bind("<Return>", self.send)
        self.entry.bind("<Up>", self.hist_up)
        self.entry.bind("<Down>", self.hist_down)

        self.mic_btn = ctk.CTkButton(bar, text="Voice", width=90, height=40, corner_radius=20,
                                     font=FONT_BOLD, fg_color=CARD, hover_color=ACCENT_BLUE,
                                     command=self.on_mic)
        self.mic_btn.grid(row=0, column=1, padx=4)

        self.send_btn = ctk.CTkButton(bar, text="Send", width=90, height=40, corner_radius=20,
                                      font=FONT_BOLD, fg_color=ACCENT_BLUE,
                                      hover_color=ACCENT_HOVER, command=self.send)
        self.send_btn.grid(row=0, column=2, padx=(4, 10))

    # ---------- helpers ----------
    def on_pref(self, val):
        v = str(val).lower()
        pref = "auto" if v.startswith("auto") else ("online" if v.startswith("online") else "offline")
        assistant.set_preference(pref)
        self.refresh_status()

    def open_path(self, path):
        try:
            os.startfile(str(path))
        except Exception as e:
            self.toast(f"Could not open: {e}", False)

    def open_folder(self, folder):
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self.open_path(folder)

    def show_in_folder(self, path):
        try:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        except Exception as e:
            self.toast(f"Could not open folder: {e}", False)

    def _set_entry(self, text):
        self.entry.delete(0, "end")
        self.entry.insert(0, text)

    def prefill(self, text):
        """Go to the chat and put text in the input box (user finishes and presses Enter)."""
        self.show_page("assistant")
        self._set_entry(text)
        self.entry.focus_set()
        try:
            self.entry.icursor("end")
        except Exception:
            pass

    use_chip = prefill

    def hist_up(self, event=None):
        if self.cmd_hist:
            self.hist_idx = max(0, self.hist_idx - 1)
            self._set_entry(self.cmd_hist[self.hist_idx])
        return "break"

    def hist_down(self, event=None):
        if self.cmd_hist:
            self.hist_idx = min(len(self.cmd_hist), self.hist_idx + 1)
            self._set_entry("" if self.hist_idx == len(self.cmd_hist)
                            else self.cmd_hist[self.hist_idx])
        return "break"

    def on_speak_toggle(self):
        on = bool(self.speak_switch.get())
        settings.set_value("speak_replies", on)
        if not on:
            tts.stop()

    def on_escape(self):
        if self.recording:
            self._stop_recording = True
        elif self.busy:
            self.on_stop()

    # ---------- welcome / restore ----------
    def show_welcome(self):
        self.welcome = ctk.CTkFrame(self.chat, fg_color="transparent")
        self.welcome.pack(fill="x", pady=(40, 10))
        ctk.CTkLabel(self.welcome, text="How can I help you today?", font=FONT_TITLE,
                     text_color=TEXT_WHITE).pack(pady=(6, 4))
        ctk.CTkLabel(self.welcome,
                     text="I can search your whole PC, open files and apps, read text files, "
                          "and download from the internet. I always ask before I act.",
                     font=(FONT, 13), text_color=TEXT_GREY, wraplength=520).pack()

        chips = ctk.CTkFrame(self.welcome, fg_color="transparent")
        chips.pack(pady=22)
        items = (
            ("Find a file", "find the file notes"),
            ("PDFs from last week", "show all PDF files from the last 7 days"),
            ("Open calculator", "open calculator"),
            ("Create a file", "create a file named notes.txt with the text Hello"),
            ("Download a file",
             "download https://www.python.org/static/img/python-logo.png as logo.png"),
            ("System info", "how much RAM and disk space do I have"),
        )
        for i, (label, text) in enumerate(items):
            ctk.CTkButton(chips, text=label, height=38, corner_radius=19, font=FONT_BOLD,
                          fg_color=PANEL_DARK, hover_color=ACCENT_BLUE,
                          command=lambda t=text: self.prefill(t)).grid(
                row=i // 2, column=i % 2, padx=6, pady=5)

    def hide_welcome(self):
        if self.welcome is not None:
            self.welcome.destroy()
            self.welcome = None

    def restore_history(self):
        past = assistant.get_display_history()
        if not past:
            return
        self.hide_welcome()
        self.add_bubble("Previous conversation restored. Click 'New Chat' to start fresh.", "note")
        for role, text in past:
            self.add_bubble(text, "user" if role == "user" else "assistant", label="Earlier")

    # ---------- chat bubbles ----------
    def wrap(self):
        width = self.chat.winfo_width()
        return max(320, int(width * 0.65)) if width > 100 else 560

    def _on_resize(self, event=None):
        if event is not None and event.widget is not self:
            return
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(150, self._apply_wrap)

    def _apply_wrap(self):
        w = self.wrap()
        alive = []
        for lbl in self.wrap_labels:
            try:
                if lbl.winfo_exists():
                    lbl.configure(wraplength=w)
                    alive.append(lbl)
            except Exception:
                pass
        self.wrap_labels = alive

    def _build_assistant_bubble(self, text, label):
        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", pady=6)
        bubble = ctk.CTkFrame(row, corner_radius=18, fg_color=CARD)
        bubble.pack(side="left", padx=(10, 80))
        header = ctk.CTkLabel(bubble, text=label or "Assistant", font=(FONT, 10, "bold"),
                              text_color=TEXT_GREY)
        header.pack(anchor="w", padx=18, pady=(10, 0))
        body = ctk.CTkLabel(bubble, text=text, wraplength=self.wrap(), justify="left",
                            anchor="w", font=(FONT, 14), text_color=TEXT_WHITE)
        body.pack(anchor="w", padx=18, pady=(6, 4))
        self.wrap_labels.append(body)
        btn = ctk.CTkButton(bubble, text="Copy", width=54, height=22, corner_radius=8,
                            font=(FONT, 11), fg_color="transparent", text_color=TEXT_GREY,
                            hover_color=ACCENT_BLUE)
        btn.configure(command=lambda: self.copy_text(body.cget("text"), btn))
        btn.pack(anchor="e", padx=10, pady=(0, 8))
        return row, header, body

    def add_bubble(self, text, kind, label=None):
        if kind == "assistant":
            row, _, _ = self._build_assistant_bubble(text, label)
            self.transcript.append(("Assistant", text))
            self.after(60, self.scroll_bottom)
            return row

        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", pady=6)
        if kind == "note":
            lbl = ctk.CTkLabel(row, text=text, font=(FONT, 12), text_color=TEXT_GREY,
                               wraplength=self.wrap(), justify="left")
            lbl.pack(side="left", padx=(24, 0))
        else:
            bubble = ctk.CTkFrame(row, corner_radius=18, fg_color=ACCENT_BLUE)
            bubble.pack(side="right", padx=(80, 10))
            lbl = ctk.CTkLabel(bubble, text=text, wraplength=self.wrap(), justify="left",
                               anchor="w", font=(FONT, 14), text_color="white")
            lbl.pack(anchor="w", padx=18, pady=14)
            self.transcript.append(("You", text))
        self.wrap_labels.append(lbl)
        self.after(60, self.scroll_bottom)
        return row

    def copy_text(self, text, btn):
        self.clipboard_clear()
        self.clipboard_append(text)
        btn.configure(text="Copied")
        self.after(1500, lambda: btn.winfo_exists() and btn.configure(text="Copy"))

    # ---------- streaming ----------
    def _on_token(self, tok):
        self.ui(self._stream_token, tok)

    def _stream_token(self, tok):
        if self.thinking is not None:
            self.thinking.destroy()
            self.thinking = None
        if tok is None:                       # reset (provider fallback)
            self.stream_text = ""
            self._render_stream()
            return
        if self.stream_lbl is None:
            self.stream_row, self.stream_header, self.stream_lbl = \
                self._build_assistant_bubble("", "Assistant")
        self.stream_text += tok
        if self._stream_job is None:
            self._stream_job = self.after(60, self._render_stream)

    def _render_stream(self):
        self._stream_job = None
        if self.stream_lbl is not None:
            self.stream_lbl.configure(text=self.stream_text or "...")
            self.scroll_bottom()

    # ---------- search results ----------
    def add_search_results(self, paths):
        seen, unique = set(), []
        for p in paths:
            if p not in seen:
                seen.add(p)
                unique.append(p)
        if not unique:
            return
        shown = unique[:MAX_RESULTS_SHOWN]

        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", pady=(2, 6))
        panel = ctk.CTkFrame(row, fg_color=PANEL_DARK, corner_radius=14)
        panel.pack(side="left", padx=(24, 80), fill="x", expand=True)

        title = "Click a result to open it:"
        if len(unique) > len(shown):
            title += f"  (showing {len(shown)} of {len(unique)})"
        ctk.CTkLabel(panel, text=title, font=(FONT, 12, "bold"),
                     text_color=TEXT_GREY).pack(anchor="w", padx=16, pady=(12, 6))

        for i, path in enumerate(shown, start=1):
            line = ctk.CTkFrame(panel, fg_color="transparent")
            line.pack(fill="x", padx=14, pady=3)
            line.grid_columnconfigure(0, weight=1)
            ctk.CTkButton(line, text=f"{i}. {os.path.basename(path)}", height=36,
                          corner_radius=8, anchor="w", font=(FONT, 13), fg_color=CARD,
                          hover_color=ACCENT_BLUE, text_color=TEXT_WHITE,
                          command=lambda p=path: self.click_open(p)).grid(
                row=0, column=0, sticky="ew")
            ctk.CTkButton(line, text="Open Folder", width=100, height=36, corner_radius=8,
                          fg_color=CARD, hover_color=ACCENT_BLUE,
                          command=lambda p=path: self.show_in_folder(p)).grid(
                row=0, column=1, padx=(6, 0))
            lbl = ctk.CTkLabel(panel, text=path, font=(FONT, 10), text_color=TEXT_GREY,
                               wraplength=520, justify="left")
            lbl.pack(anchor="w", padx=16, pady=(0, 6))
            self.wrap_labels.append(lbl)

        ctk.CTkLabel(panel, text="", height=6).pack()
        self.after(60, self.scroll_bottom)

    def click_open(self, path):
        if self.busy:
            return
        self.submit(f"open the file {path}", remember=False)

    def scroll_bottom(self):
        try:
            self.update_idletasks()
            self.chat._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def new_chat(self):
        if self.busy or self.recording:
            return
        tts.stop()
        assistant.reset_history()
        tool_defs.LAST_SEARCH.clear()
        for widget in self.chat.winfo_children():
            widget.destroy()
        self.wrap_labels = []
        self.transcript = []
        self.welcome = None
        self.show_welcome()
        self.show_page("assistant")

    def export_chat(self):
        if not self.transcript:
            self.toast("Nothing to export yet.", False)
            return
        try:
            folder = Path(tools.WORKSPACE)
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"chat_{datetime.now():%Y%m%d_%H%M%S}.txt"
            with open(path, "w", encoding="utf-8") as f:
                for who, text in self.transcript:
                    f.write(f"{who}: {text}\n\n")
            self.toast(f"Chat saved: {path.name}")
            self.show_in_folder(str(path))
        except Exception as e:
            self.toast(f"Export failed: {e}", False)

    # ---------- busy / stop ----------
    def set_busy(self, busy):
        self.busy = busy
        if busy:
            self.send_btn.configure(text="Stop", fg_color=RED, hover_color=RED_HOVER,
                                    state="normal", command=self.on_stop)
            self.busy_started = time.time()
            self.busy_bar.grid()
            self.progress.start()
            self._tick()
        else:
            self.send_btn.configure(text="Send", fg_color=ACCENT_BLUE,
                                    hover_color=ACCENT_HOVER, state="normal",
                                    command=self.send)
            self.progress.stop()
            self.busy_bar.grid_remove()

    def on_stop(self):
        if self.busy:
            assistant.stop()
            self.busy_text.configure(text="Stopping...")

    def _tick(self):
        if not self.busy:
            return
        if not tool_defs.STOP_EVENT.is_set():
            secs = int(time.time() - self.busy_started)
            self.busy_text.configure(
                text=f"Processing... {secs}s   (whole PC search can take 1-2 mins)")
        self.after(1000, self._tick)

    # ---------- sending ----------
    def send(self, event=None):
        if self.busy:
            return
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.submit(text)

    def submit(self, text, remember=True):
        text = (text or "").strip()
        if not text or self.busy:
            return
        if remember:
            self.cmd_hist.append(text)
            self.hist_idx = len(self.cmd_hist)
        tts.stop()
        self.show_page("assistant")
        self.hide_welcome()
        self.add_bubble(text, "user")
        self.thinking = self.add_bubble("Thinking...", "note")
        self.stream_row = self.stream_header = self.stream_lbl = None
        self.stream_text = ""
        self.set_busy(True)
        threading.Thread(target=self.worker, args=(text,), daemon=True).start()

    def worker(self, text):
        tool_defs.LAST_SEARCH.clear()
        try:
            mode, reply, note = assistant.ask(text, on_token=self._on_token)
        except Exception as e:
            mode, reply, note = "Error", f"Something went wrong: {e}", ""
        found = list(tool_defs.LAST_SEARCH)
        self.ui(self.finish, mode, reply, note, found)

    def finish(self, mode, reply, note, found=None):
        if self.thinking is not None:
            self.thinking.destroy()
            self.thinking = None
        if self._stream_job is not None:
            self.after_cancel(self._stream_job)
            self._stream_job = None

        final = reply or "(no reply)"
        if self.stream_lbl is not None:
            self.stream_header.configure(text=mode)
            self.stream_lbl.configure(text=final)
            self.transcript.append(("Assistant", final))
            self.stream_row = self.stream_header = self.stream_lbl = None
        else:
            self.add_bubble(final, "assistant", label=mode)

        for line in (note or "").split("\n"):
            if line.strip():
                self.add_bubble(line, "note")
        if found:
            self.add_search_results(found)

        self.set_busy(False)
        self.refresh_status()
        self.entry.focus_set()
        self.scroll_bottom()

        if settings.get("speak_replies") and reply and mode not in ("Error", "Stopped"):
            tts.speak(reply)

    # ---------- voice ----------
    def on_mic(self):
        if self.recording:
            self._stop_recording = True
            return
        if self.busy:
            return
        tts.stop()
        self.show_page("assistant")
        self.recording = True
        self._stop_recording = False
        self.mic_btn.configure(text="Stop", fg_color=RED)
        self.hide_welcome()
        self.listen_row = self.add_bubble(
            "Listening... (click Stop or press Esc when done)", "note")
        threading.Thread(target=self._record_and_transcribe, daemon=True).start()

    def _get_whisper(self, WhisperModel):
        name = settings.get("whisper_model")
        with self._whisper_lock:
            if self._whisper is None or self._whisper_name != name:
                self.ui(self.add_bubble,
                        f"Loading speech model '{name}' (first time it downloads)...", "note")
                self._whisper = WhisperModel(name, device="cpu", compute_type="int8")
                self._whisper_name = name
            return self._whisper

    def _record_and_transcribe(self):
        try:
            import numpy as np
            import sounddevice as sd
            from faster_whisper import WhisperModel
        except Exception:
            self.ui(self._voice_failed,
                    "Missing packages. Run: pip install faster-whisper sounddevice numpy")
            return

        sr = 16000
        frames = []
        error = None
        max_seconds = int(settings.get("voice_seconds"))

        def callback(indata, _frames, _time, _status):
            frames.append(indata.copy())

        try:
            with sd.InputStream(samplerate=sr, channels=1, dtype="int16", callback=callback):
                for _ in range(max_seconds * 20):
                    if self._stop_recording:
                        break
                    time.sleep(0.05)
        except Exception as e:
            error = e

        if error is not None:
            self.ui(self._voice_failed, f"Microphone error: {error}")
            return
        if not frames:
            self.ui(self._voice_failed, "No audio was recorded.")
            return

        self.ui(self._voice_processing)
        audio = np.concatenate(frames, axis=0)
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(audio.tobytes())
            model = self._get_whisper(WhisperModel)
            segments, _ = model.transcribe(path, language="en", vad_filter=True)
            text = " ".join(s.text for s in segments).strip()
        except Exception as e:
            self.ui(self._voice_failed, f"Transcription failed: {e}")
            return
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        self.ui(self._voice_done, text)

    def _clear_listen_row(self):
        if self.listen_row is not None:
            try:
                self.listen_row.destroy()
            except Exception:
                pass
            self.listen_row = None

    def _voice_processing(self):
        self.mic_btn.configure(text="...", fg_color=CARD, state="disabled")

    def _voice_reset(self):
        self.recording = False
        self._clear_listen_row()
        self.mic_btn.configure(text="Voice", fg_color=CARD, state="normal")

    def _voice_done(self, text):
        self._voice_reset()
        if not text:
            self.add_bubble("I didn't catch that. Try again.", "note")
            return
        self._set_entry(text)
        self.send()

    def _voice_failed(self, msg):
        self._voice_reset()
        self.add_bubble(msg, "note")

    # ---------- permission dialog ----------
    def confirm_from_thread(self, text):
        result = {"ok": False, "dlg": None}
        done = threading.Event()
        self.ui(self._show_confirm, text, result, done)
        deadline = time.time() + CONFIRM_TIMEOUT
        answered = False
        while time.time() < deadline:
            if done.wait(0.2):
                answered = True
                break
            if tool_defs.STOP_EVENT.is_set():
                break
        if not answered:
            result["ok"] = False
            self.ui(self._kill_dialog, result, done)
        return result["ok"]

    def _kill_dialog(self, result, done):
        dlg = result.get("dlg")
        if dlg is not None:
            try:
                dlg.grab_release()
            except Exception:
                pass
            try:
                dlg.destroy()
            except Exception:
                pass
        done.set()

    def _show_confirm(self, text, result, done):
        dlg = ctk.CTkToplevel(self)
        result["dlg"] = dlg
        dlg.title("Permission needed")
        dlg.resizable(False, False)
        dlg.configure(fg_color=PANEL_DARK)
        dlg.transient(self)
        try:
            dlg.attributes("-topmost", True)
        except Exception:
            pass

        def close(value):
            result["ok"] = value
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()
            done.set()

        dlg.protocol("WM_DELETE_WINDOW", lambda: close(False))

        ctk.CTkLabel(dlg, text="Permission needed", font=(FONT, 18, "bold"),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=24, pady=(22, 2))
        ctk.CTkLabel(dlg, text="The assistant wants to:", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(anchor="w", padx=24)
        box = ctk.CTkFrame(dlg, fg_color=CARD, corner_radius=12)
        box.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(box, text=text, wraplength=380, justify="left", font=(FONT, 13),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=14, pady=12)

        buttons = ctk.CTkFrame(dlg, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(buttons, text="Deny", width=100, height=36, fg_color="#3a3f5c",
                      hover_color="#4a5078", command=lambda: close(False)).pack(
            side="right", padx=(8, 0))
        ctk.CTkButton(buttons, text="Allow", width=100, height=36, fg_color=ACCENT_BLUE,
                      hover_color=ACCENT_HOVER, command=lambda: close(True)).pack(side="right")

        dlg.update_idletasks()
        width = 460
        height = dlg.winfo_reqheight()
        x = self.winfo_x() + (self.winfo_width() - width) // 2
        y = self.winfo_y() + (self.winfo_height() - height) // 2
        dlg.geometry(f"{width}x{height}+{x}+{y}")

        def focus():
            try:
                dlg.lift()
                dlg.focus_force()
                dlg.grab_set()
            except Exception:
                pass

        dlg.after(150, focus)

    # ---------- settings window ----------
    def open_settings(self):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        win = ctk.CTkToplevel(self)
        self.settings_win = win
        win.title("Settings")
        win.geometry("520x600")
        win.resizable(False, False)
        win.configure(fg_color=PANEL_DARK)
        win.transient(self)

        ctk.CTkLabel(win, text="Settings", font=(FONT, 20, "bold"),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=26, pady=(22, 8))

        def field(label, value, show=None):
            ctk.CTkLabel(win, text=label, font=(FONT, 12), text_color=TEXT_GREY).pack(
                anchor="w", padx=26, pady=(10, 2))
            e = ctk.CTkEntry(win, height=36, font=(FONT, 13), show=show)
            e.pack(fill="x", padx=26)
            e.insert(0, str(value))
            return e

        key_entry = field("Gemini API key", os.getenv("GEMINI_API_KEY", ""), show="*")
        gem_entry = field("Gemini model (online)", settings.get("gemini_model"))
        oll_entry = field("Ollama model (offline)", settings.get("ollama_model"))
        voice_entry = field("Max voice recording (seconds, 5 to 120)",
                            settings.get("voice_seconds"))

        ctk.CTkLabel(win, text="Speech model (bigger = more accurate, slower)",
                     font=(FONT, 12), text_color=TEXT_GREY).pack(anchor="w", padx=26, pady=(10, 2))
        whisper_menu = ctk.CTkOptionMenu(win, values=["tiny.en", "base.en", "small.en"],
                                         fg_color=CARD, button_color=ACCENT_BLUE)
        whisper_menu.set(settings.get("whisper_model"))
        whisper_menu.pack(anchor="w", padx=26)

        msg = ctk.CTkLabel(win, text="", font=(FONT, 12), text_color=GREEN)
        msg.pack(anchor="w", padx=26, pady=(14, 0))

        def save():
            try:
                secs = max(5, min(120, int(voice_entry.get().strip())))
            except ValueError:
                msg.configure(text="Voice seconds must be a number.", text_color=RED)
                return
            key = key_entry.get().strip()
            if key and key != os.getenv("GEMINI_API_KEY", ""):
                settings.save_api_key(key)
            settings.update({
                "gemini_model": gem_entry.get().strip() or settings.DEFAULTS["gemini_model"],
                "ollama_model": oll_entry.get().strip() or settings.DEFAULTS["ollama_model"],
                "voice_seconds": secs,
                "whisper_model": whisper_menu.get(),
            })
            providers.reset_client()
            self.refresh_status()
            msg.configure(text="Saved", text_color=GREEN)
            win.after(700, win.destroy)

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=26, pady=(18, 0))
        ctk.CTkButton(row, text="Cancel", width=100, height=38, fg_color="#3a3f5c",
                      hover_color="#4a5078", command=win.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Save", width=100, height=38, fg_color=ACCENT_BLUE,
                      hover_color=ACCENT_HOVER, command=save).pack(side="right")

        win.after(150, lambda: (win.lift(), win.focus_force()))

    # ---------- status ----------
    def refresh_status(self, loop=False):
        if not self._status_running:
            self._status_running = True

            def check():
                try:
                    mode = assistant.get_mode()
                except Exception:
                    mode = "offline"
                self._status_running = False
                self.ui(self.show_status, mode)

            threading.Thread(target=check, daemon=True).start()
        if loop:
            self.after(15000, lambda: self.refresh_status(loop=True))

    def show_status(self, mode):
        prefix = "Auto: " if assistant.get_preference() == "auto" else ""
        if mode == "online":
            self.status_badge.configure(text=f"{prefix}Online - Gemini", text_color=GREEN)
        else:
            self.status_badge.configure(text=f"{prefix}Offline - Local AI", text_color=RED)

    def open_log(self):
        if tool_defs.LOG_FILE.exists():
            self.open_path(tool_defs.LOG_FILE)
        else:
            self.toast("No actions have been logged yet.", False)


if __name__ == "__main__":
    App().mainloop()