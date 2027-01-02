import json
import os
import queue
import re
import ssl
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

import customtkinter as ctk

import assistant
import providers
import settings
import tool_defs
import tools
import tts
import voice_router as voice
import quick_commands
import file_info
import file_creator
import dashboard_ui
import history
from theme import *

try:
    import web_answer
except Exception:                       # the app still starts without live web answers
    traceback.print_exc()
    web_answer = None

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

CONFIRM_TIMEOUT = 120
MAX_RESULTS_SHOWN = 10
ICON_FILE = tools.BASE / "assets" / "icon.ico"
SAFE_ID_RE = re.compile(r"^[0-9A-Za-z_-]+$")
FALLBACK_GEMINI = "gemini-3.5-flash-lite"

NEW_FILE_RE = re.compile(
    r"^(?:please\s+)?(?:create|make|new|generate)\s+(?:a\s+|an\s+)?(?:new\s+)?file\s+"
    r"(?:(?:with\s+)?(?:the\s+)?(?:name|named|called)\s+)?(?:as\s+)?(.+)$",
    re.IGNORECASE,
)


def clean_md(text):
    """Shows AI text without raw markdown marks (**bold**, # headers, * bullets)."""
    text = str(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.S)
    text = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]*", "", text)
    text = re.sub(r"(?m)^([ \t]*)[*-][ \t]+", r"\1• ", text)
    return text.replace("`", "")


def _ssl_contexts():
    """Windows' certificate list first, then certifi (older Windows lists can be out of date)."""
    contexts = [ssl.create_default_context()]
    try:
        import certifi
        contexts.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    return contexts


def gemini_check(key, model):
    """Sends one tiny real request. Returns (ok, message)."""
    if not key:
        return False, "No API key. Paste your Gemini key above."
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = json.dumps({"contents": [{"parts": [{"text": "Reply with the single word: OK"}]}]})
    req = urllib.request.Request(
        url, data=body.encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    last = None
    for ctx in _ssl_contexts():
        try:
            with urllib.request.urlopen(req, timeout=20, context=ctx):
                return True, f"Gemini works with {model}."
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(raw)["error"]["message"]
            except Exception:
                detail = raw
            return False, f"HTTP {e.code}: {detail[:180]}"
        except urllib.error.URLError as e:
            last = e
            if not isinstance(e.reason, ssl.SSLError):
                break
        except Exception as e:
            last = e
            break
    return False, f"No connection to Google: {last}"


class App(ctk.CTk):
    def __init__(self):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mueen.ai.desktop.assistant")
        except Exception:
            pass
        super().__init__()
        self.title("NEXUS AI - Desktop Assistant")

        # fit the screen (the old fixed 1400x850 was bigger than a 1366x768 screen)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1400, sw - 40), min(850, sh - 100)
        self.geometry(f"{w}x{h}+20+10")
        self.minsize(min(1100, w), min(650, h))

        self.configure(fg_color=BG_DARK)
        if ICON_FILE.exists():
            self.after(250, lambda: self._set_icon())

        self._closing = False
        self.busy = False
        self.search_busy = False
        self.busy_started = 0.0
        self.welcome = None
        self.thinking = None
        self.search_thinking = None
        self.listen_row = None
        self.recording = False
        self._stop_recording = False
        self._mic_ready = threading.Event()
        self._status_running = False
        self.wrap_labels = []
        self.transcript = []
        self._dirty = False
        self._resize_job = None
        self.settings_win = None
        self._tick_timer = None
        self._user_mode = False
        self._chat_gen = 0
        self._session_id = None
        self._cmd_hist = []
        self._hist_idx = 0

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
        self.restore_history()
        self.refresh_status(loop=True)

        self.bind("<Control-n>", lambda e: self.new_chat())
        self.bind("<F2>", lambda e: self.on_mic())
        self.bind("<Escape>", lambda e: self.on_escape())
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<Configure>", self._on_resize)

        voice.listener.warm_up()

    def _set_icon(self):
        try:
            self.iconbitmap(str(ICON_FILE))
        except Exception:
            pass

    def ui(self, fn, *args):
        self.q.put((fn, args))

    def _poll(self):
        if self._closing:
            return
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
        self._closing = True
        self.save_current_chat()
        self._stop_recording = True
        for fn in (voice.listener.cancel, assistant.stop, tts.stop, voice.listener.shutdown):
            try:
                fn()
            except Exception:
                pass
        for job in (self._tick_timer, self._resize_job, self._stream_job):
            if job:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
        self.destroy()

    def save_current_chat(self):
        if not self.transcript or not self._dirty:
            return
        greetings = {"hi", "hello", "hey", "salam", "assalamualaikum"}
        mine = [t for who, t in self.transcript if who == "You"]
        better = [t for t in mine if t.lower().strip(" .!?") not in greetings]
        raw = (better or mine or [self.transcript[0][1]])[0][:40]
        first_msg = "".join(c for c in raw if c not in '<>:"/\\|?*\n\r').strip() or "Chat"
        if self._session_id is None:
            try:
                self._session_id = history.new_session_id()
            except AttributeError:          # old history.py without chat IDs
                self._session_id = None
        try:
            try:
                history.save_session(first_msg, self.transcript, self._session_id)
            except TypeError:               # old history.py: only 2 arguments
                history.save_session(first_msg, self.transcript)
            self._dirty = False
            self.refresh_history_sidebar()
        except Exception:
            traceback.print_exc()

    def _on_resize(self, event=None):
        if event is not None and event.widget is not self:
            return
        if self._resize_job:
            try:
                self.after_cancel(self._resize_job)
            except Exception:
                pass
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

    def _bring_front(self):
        try:
            self.lift()
            self.focus_force()
            self.entry.focus_set()
        except Exception:
            pass

    # ------------------------------------------------------------------ sidebar
    def build_sidebar(self):
        side = ctk.CTkFrame(self, width=240, corner_radius=0, fg_color=SIDEBAR)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)

        ctk.CTkLabel(side, text="NEXUS AI", font=FONT_TITLE,
                     text_color=ACCENT_BLUE).pack(anchor="w", padx=24, pady=(24, 4))
        self.status_badge = ctk.CTkLabel(side, text="Checking...", height=40,
                                         corner_radius=10, fg_color=BG_DARK,
                                         text_color=TEXT_GREY, font=(FONT, 12, "bold"))
        self.status_badge.pack(fill="x", padx=20, pady=(14, 14))
        ctk.CTkButton(side, text="+ New Chat", height=45, corner_radius=10, anchor="w",
                      font=(FONT, 14, "bold"), fg_color=ACCENT_BLUE,
                      hover_color=ACCENT_HOVER, command=self.new_chat).pack(
            fill="x", padx=14, pady=(0, 14))
        ctk.CTkLabel(side, text="RECENT CHATS", font=(FONT, 11, "bold"),
                     text_color=TEXT_GREY).pack(anchor="w", padx=24, pady=(0, 4))

        # bottom items are packed first, so the chat list gets the leftover space
        self.speak_switch = ctk.CTkSwitch(side, text="Speak replies", font=(FONT, 13),
                                          text_color=TEXT_WHITE, command=self.on_speak_toggle)
        if settings.get("speak_replies"):
            self.speak_switch.select()
        self.speak_switch.pack(side="bottom", anchor="w", padx=24, pady=(8, 14))
        for label, cmd in reversed((
            ("🔍  Find Files", self.toggle_search),
            ("📁  Workspace Folder", lambda: self.open_folder(tools.WORKSPACE)),
            ("📥  Downloads Folder", lambda: self.open_folder(tools.DOWNLOADS)),
            ("📋  Action Log", self.open_log),
            ("📊  System Panel", self.toggle_system_panel),
            ("⚙  Settings", self.open_settings),
        )):
            ctk.CTkButton(side, text=label, height=32, corner_radius=8, anchor="w",
                          font=(FONT, 13), fg_color="transparent", text_color=TEXT_WHITE,
                          hover_color=PANEL_DARK, command=cmd).pack(
                side="bottom", fill="x", padx=14, pady=1)
        ctk.CTkLabel(side, text="TOOLS", font=(FONT, 11, "bold"),
                     text_color=TEXT_GREY).pack(side="bottom", anchor="w", padx=24, pady=(8, 4))

        self.history_frame = ctk.CTkScrollableFrame(side, fg_color="transparent")
        self.history_frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.refresh_history_sidebar()

    def refresh_history_sidebar(self):
        for w in self.history_frame.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        try:
            sessions = list(history.get_all_sessions())
        except Exception:
            traceback.print_exc()
            sessions = []
        if not sessions:
            ctk.CTkLabel(self.history_frame, text="No saved chats yet",
                         font=(FONT, 12), text_color=TEXT_GREY).pack(anchor="w", padx=8, pady=6)
            return
        for name, path in sessions:
            row = ctk.CTkFrame(self.history_frame, fg_color="transparent")
            row.pack(fill="x", pady=1)
            row.grid_columnconfigure(0, weight=1)
            ctk.CTkButton(row, text=str(name)[:24], height=30,
                          corner_radius=8, anchor="w", font=(FONT, 12),
                          fg_color="transparent", hover_color="#232842",
                          command=lambda p=path: self.load_old_chat(p)).grid(
                row=0, column=0, sticky="ew")
            ctk.CTkButton(row, text="✕", width=28, height=30, corner_radius=8,
                          font=(FONT, 12), fg_color="transparent", text_color=TEXT_GREY,
                          hover_color=RED,
                          command=lambda p=path: self.delete_chat(p)).grid(
                row=0, column=1, padx=(2, 0))

    def delete_chat(self, path):
        remover = getattr(history, "delete_session", None)
        try:
            if remover:
                remover(path)
            else:
                Path(path).unlink()
        except Exception:
            traceback.print_exc()
        if self._session_id is not None and Path(path).stem == self._session_id:
            self._session_id = None         # the open chat was deleted: do not bring it back
            self._dirty = False
        self.refresh_history_sidebar()

    def load_old_chat(self, path):
        if self.busy or self.recording:
            return
        data = history.load_session(path)
        if not data:
            return
        self.new_chat()
        self.hide_welcome()
        stem = Path(path).stem
        self._session_id = stem if SAFE_ID_RE.match(stem) else None
        messages = list(data.get("messages", []))
        for role, text in messages:
            self.add_bubble(text, "user" if role == "You" else "assistant", label=role)
        try:
            assistant.load_history_from_transcript(messages)
        except Exception:
            traceback.print_exc()
        self._dirty = False

    def toggle_search(self):
        if self.search_bar.winfo_ismapped():
            self.search_bar.grid_remove()
            self.entry.focus_set()
        else:
            self.show_search()

    def show_search(self):
        self.search_bar.grid()
        self.after(100, self.search_entry.focus_set)

    def toggle_system_panel(self):
        if self.sys_overview.winfo_ismapped():
            self.sys_overview.grid_remove()     # the chat area takes the free space
        else:
            self.sys_overview.grid()
        self.after(200, self._apply_wrap)

    # ------------------------------------------------------------------ main area
    def build_main(self):
        main = ctk.CTkFrame(self, fg_color=BG_DARK, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_columnconfigure(1, weight=0)
        main.grid_rowconfigure(1, weight=1)

        self.hero = dashboard_ui.HeroHeader(main, on_mode_change=self.on_pref)
        self.hero.grid(row=0, column=0, columnspan=2, sticky="ew", padx=20, pady=(10, 0))

        center = ctk.CTkFrame(main, fg_color="transparent")
        center.grid(row=1, column=0, sticky="nsew", padx=(20, 10), pady=10)
        center.grid_columnconfigure(0, weight=1)
        center.grid_rowconfigure(1, weight=1)

        search_bar = ctk.CTkFrame(center, fg_color=PANEL_DARK, corner_radius=15)
        search_bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        search_bar.grid_columnconfigure(0, weight=1)
        self.search_entry = ctk.CTkEntry(search_bar, height=45, border_width=0,
                                         fg_color="transparent", font=(FONT, 14),
                                         text_color=TEXT_WHITE,
                                         placeholder_text="Search for any file on your PC...")
        self.search_entry.grid(row=0, column=0, sticky="ew", padx=(20, 10), pady=10)
        self.search_entry.bind("<Return>", lambda e: self.do_search())
        ctk.CTkButton(search_bar, text="Search", width=90, height=40, corner_radius=10,
                      font=FONT_BOLD, fg_color="#232842", hover_color=ACCENT_BLUE,
                      command=self.do_search).grid(row=0, column=1, padx=(0, 10), pady=10)
        self.search_bar = search_bar
        search_bar.grid_remove()        # opened with "Find Files" in the sidebar

        self.chat = ctk.CTkScrollableFrame(center, fg_color="transparent", corner_radius=0)
        self.chat.grid(row=1, column=0, sticky="nsew")

        self.busy_bar = ctk.CTkFrame(center, fg_color="transparent")
        self.busy_bar.grid(row=2, column=0, sticky="ew", padx=10, pady=(6, 0))
        self.busy_text = ctk.CTkLabel(self.busy_bar, text="Thinking...",
                                      font=(FONT, 11), text_color=TEXT_GREY)
        self.busy_text.pack(anchor="w")
        self.progress = ctk.CTkProgressBar(self.busy_bar, mode="indeterminate", height=4,
                                           progress_color=ACCENT_BLUE, fg_color=PANEL_DARK)
        self.progress.pack(fill="x", pady=(4, 0))
        self.busy_bar.grid_remove()

        input_bar = ctk.CTkFrame(center, fg_color=PANEL_DARK, corner_radius=28)
        input_bar.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        input_bar.grid_columnconfigure(0, weight=1)

        self.entry = ctk.CTkEntry(input_bar, height=48, border_width=0, fg_color="transparent",
                                  font=(FONT, 14), text_color=TEXT_WHITE,
                                  placeholder_text="Type a command or ask a question...")
        self.entry.grid(row=0, column=0, sticky="ew", padx=(20, 8), pady=6)
        self.entry.bind("<Return>", self.send)
        self.entry.bind("<Up>", self.hist_up)
        self.entry.bind("<Down>", self.hist_down)

        self.mic_btn = ctk.CTkButton(input_bar, text="🎤", width=56, height=40,
                                     corner_radius=20, font=FONT_BOLD, fg_color="#232842",
                                     hover_color=ACCENT_BLUE, command=self.on_mic)
        self.mic_btn.grid(row=0, column=1, padx=4)

        self.send_btn = ctk.CTkButton(input_bar, text="Send", width=90, height=40,
                                      corner_radius=20, font=FONT_BOLD, fg_color=ACCENT_BLUE,
                                      hover_color=ACCENT_HOVER, command=self.send)
        self.send_btn.grid(row=0, column=2, padx=(4, 10))

        self.sys_overview = dashboard_ui.SystemOverviewPanel(main)
        self.sys_overview.grid(row=1, column=1, sticky="nsew", padx=(10, 20), pady=10)

        self.after(300, self.entry.focus_set)
        self.show_welcome()

    # ------------------------------------------------------------------ file search
    def do_search(self):
        query = self.search_entry.get().strip()
        if not query or self.search_busy:
            return
        self.search_busy = True
        gen = self._chat_gen
        self.hide_welcome()
        self._dirty = True
        self.add_bubble(f"Search: {query}", "user")
        self.search_entry.delete(0, "end")
        if self.search_thinking:
            try:
                self.search_thinking.destroy()
            except Exception:
                pass
        self.search_thinking = self.add_bubble("Searching...", "note")

        def run():
            if not self.busy:
                tool_defs.STOP_EVENT.clear()      # an old Stop must not cancel this search
            try:
                result_text = tools.search_files(query)
                self.ui(self.finish_search, result_text, gen)
            except Exception as e:
                self.ui(self.finish_search, f"Error: {e}", gen)

        threading.Thread(target=run, daemon=True).start()

    def finish_search(self, text, gen=None):
        self.search_busy = False
        try:
            if self.search_thinking:
                self.search_thinking.destroy()
        except Exception:
            pass
        self.search_thinking = None

        if gen is not None and gen != self._chat_gen:
            return
        if not text or not text.strip():
            self.add_bubble("No results found.", "note")
            return
        if text.startswith("No files") or text.startswith("Error"):
            self.add_bubble(text, "note")
            return

        lines = [l for l in text.split("\n") if l.strip() and l.strip() != "Found:"]
        paths = []
        for line in lines[:MAX_RESULTS_SHOWN]:
            cleaned = line.rsplit(" (", 1)[0].strip().lstrip("-*• ").strip("*").strip()
            p = Path(cleaned)
            if p.exists():
                paths.append(p)
        for p in paths:
            self.file_card(p)
        if not paths:
            self.add_bubble("No results found (the files may have been moved).", "note")
        elif len(lines) > MAX_RESULTS_SHOWN:
            self.add_bubble(f"Showing {MAX_RESULTS_SHOWN} of {len(lines)} results.", "note")
        self.scroll_bottom()

    def file_card(self, p):
        p = Path(p)
        row = ctk.CTkFrame(self.chat, fg_color=PANEL_DARK, corner_radius=10)
        row.pack(fill="x", pady=4, padx=(10, 80))
        ctk.CTkLabel(row, text=p.name, font=(FONT, 14, "bold"),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=15, pady=(10, 0))
        path_lbl = ctk.CTkLabel(row, text=str(p), font=(FONT, 11), text_color=TEXT_GREY,
                                wraplength=self.wrap(), justify="left")
        path_lbl.pack(anchor="w", padx=15, pady=(0, 6))
        self.wrap_labels.append(path_lbl)
        btns = ctk.CTkFrame(row, fg_color="transparent")
        btns.pack(fill="x", padx=15, pady=(0, 10))
        sp = str(p)
        ctk.CTkButton(btns, text="Open File", width=90, height=30,
                      fg_color=ACCENT_BLUE, hover_color=ACCENT_HOVER,
                      command=lambda: self.open_and_describe(sp)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(btns, text="Open Folder", width=90, height=30, fg_color="#232842",
                      command=lambda: self.show_in_folder(sp)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(btns, text="Summary", width=90, height=30, fg_color="#232842",
                      command=lambda: self.describe_file(sp)).pack(side="left")
        self.after(60, self.scroll_bottom)

    def open_and_describe(self, path):
        self.open_path(path)
        self.describe_file(path)

    def describe_file(self, path):
        def run():
            try:
                info = file_info.describe(path)
            except Exception as e:
                info = f"Could not read file info: {e}"
            self.ui(self.add_bubble, info, "assistant", "File info")
        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------------ create file
    def ask_file_type(self, name):
        row = ctk.CTkFrame(self.chat, fg_color=PANEL_DARK, corner_radius=10)
        row.pack(fill="x", pady=4, padx=(10, 80))
        ctk.CTkLabel(row, text=f'Which type of file do you want for "{name}"?',
                     font=(FONT, 13, "bold"), text_color=TEXT_WHITE).pack(
            anchor="w", padx=15, pady=(10, 6))
        grid = ctk.CTkFrame(row, fg_color="transparent")
        grid.pack(fill="x", padx=15, pady=(0, 10))
        for i, (ext, label) in enumerate(file_creator.TYPES.items()):
            ctk.CTkButton(grid, text=label, width=110, height=30, fg_color="#232842",
                          hover_color=ACCENT_BLUE,
                          command=lambda e=ext: self.make_file(name, e)).grid(
                row=i // 4, column=i % 4, padx=3, pady=3)
        self.after(60, self.scroll_bottom)

    def make_file(self, name, ext):
        try:
            path = file_creator.create(tools.WORKSPACE, name, ext)
        except Exception as e:
            self.add_bubble(f"Could not create the file: {e}", "note")
            return
        self._dirty = True
        self.add_bubble(f"Created: {path}", "assistant", label="Command")
        row = ctk.CTkFrame(self.chat, fg_color=PANEL_DARK, corner_radius=10)
        row.pack(fill="x", pady=4, padx=(10, 80))
        btns = ctk.CTkFrame(row, fg_color="transparent")
        btns.pack(fill="x", padx=15, pady=10)

        def go(how):
            try:
                file_creator.open_with(path, how)
            except Exception as e:
                self.add_bubble(f"Could not open: {e}", "note")

        for text, how in (("Open", "default"), ("Notepad", "notepad"), ("VS Code", "vscode")):
            ctk.CTkButton(btns, text=text, width=90, height=30,
                          fg_color=ACCENT_BLUE if how == "default" else "#232842",
                          hover_color=ACCENT_HOVER,
                          command=lambda h=how: go(h)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(btns, text="Folder", width=90, height=30, fg_color="#232842",
                      command=lambda: self.show_in_folder(str(path))).pack(side="left")
        self.after(60, self.scroll_bottom)
        self.save_current_chat()

    # ------------------------------------------------------------------ small helpers
    def on_pref(self, val):
        self._user_mode = True
        assistant.set_preference(val.lower())
        self.refresh_status()

    def open_path(self, path):
        try:
            os.startfile(str(path))
        except Exception as e:
            self.add_bubble(f"Could not open file: {e}", "note")

    def open_folder(self, folder):
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self.open_path(folder)

    def show_in_folder(self, path):
        try:
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        except Exception as e:
            self.add_bubble(f"Could not open folder: {e}", "note")

    def on_speak_toggle(self):
        on = bool(self.speak_switch.get())
        settings.set_value("speak_replies", on)
        if not on:
            tts.stop()

    def on_escape(self):
        if self.recording:
            self.on_mic()
        elif self.busy:
            self.on_stop()

    # ------------------------------------------------------------------ chat bubbles
    def show_welcome(self):
        self.welcome = ctk.CTkFrame(self.chat, fg_color="transparent")
        self.welcome.pack(fill="x", pady=(40, 10))
        ctk.CTkLabel(self.welcome, text="How can I help you today?",
                     font=FONT_TITLE, text_color=TEXT_WHITE).pack(pady=(6, 4))
        if not os.getenv("GEMINI_API_KEY"):
            ctk.CTkLabel(self.welcome, text="⚠️ No Gemini API key found. Online mode will be disabled.",
                         font=(FONT, 12), text_color=ORANGE).pack(pady=(0, 10))
        ctk.CTkLabel(self.welcome,
                     text="Type a command below, use the microphone (F2), or click Find Files.",
                     font=(FONT, 13), text_color=TEXT_GREY, wraplength=520).pack()

        buttons = ctk.CTkFrame(self.welcome, fg_color="transparent")
        buttons.pack(pady=(20, 0))
        examples = [
            ("Open calculator", lambda: self.submit("open calculator")),
            ("Weather today", lambda: self.submit("weather today")),
            ("Find a file", self.show_search),
            ("Create a document", lambda: self.submit("make file named MyDocument")),
        ]
        for i, (title, action) in enumerate(examples):
            ctk.CTkButton(buttons, text=title, width=190, height=48, corner_radius=12,
                          font=FONT_BOLD, fg_color=PANEL_DARK, hover_color=ACCENT_BLUE,
                          command=action).grid(row=i // 2, column=i % 2, padx=6, pady=6)
        self.after(50, lambda: self.chat._parent_canvas.yview_moveto(0))

    def hide_welcome(self):
        if self.welcome is not None:
            try:
                self.welcome.destroy()
            except Exception:
                pass
            self.welcome = None

    def restore_history(self):
        past = assistant.get_display_history()
        if not past:
            return
        self.hide_welcome()
        self.add_bubble("Previous conversation restored.", "note")
        # record=False: these messages are already saved, so they must not be saved again
        for role, text in past:
            self.add_bubble(text, "user" if role == "user" else "assistant",
                            label="Earlier", record=False)
        self._dirty = False

    def wrap(self):
        width = self.chat.winfo_width()
        return max(320, int(width * 0.65)) if width > 100 else 560

    def _build_assistant_bubble(self, text, label):
        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", pady=6)
        bubble = ctk.CTkFrame(row, corner_radius=18, fg_color="#232842")
        bubble.pack(side="left", padx=(10, 80))
        header = ctk.CTkLabel(bubble, text=label or "Assistant", font=(FONT, 10, "bold"),
                              text_color=TEXT_GREY)
        header.pack(anchor="w", padx=18, pady=(10, 0))
        body = ctk.CTkLabel(bubble, text=clean_md(text), wraplength=self.wrap(), justify="left",
                            anchor="w", font=(FONT, 14), text_color=TEXT_WHITE)
        body.pack(anchor="w", padx=18, pady=(6, 4))
        self.wrap_labels.append(body)
        btn_row = ctk.CTkFrame(bubble, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkButton(btn_row, text="Copy", width=50, height=22, corner_radius=8,
                      font=(FONT, 11), fg_color="transparent", text_color=TEXT_GREY,
                      hover_color=ACCENT_BLUE,
                      command=lambda: self.copy_text(body.cget("text"))).pack(side="right")
        return row, header, body

    def add_bubble(self, text, kind, label=None, record=True):
        if kind == "assistant":
            row, _, _ = self._build_assistant_bubble(text, label)
            if record:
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
            if record:
                self.transcript.append(("You", text))
        self.wrap_labels.append(lbl)
        self.after(60, self.scroll_bottom)
        return row

    def copy_text(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    # ------------------------------------------------------------------ streaming
    def _on_token(self, tok):
        self.ui(self._stream_token, tok)

    def _stream_token(self, tok):
        if self.thinking is not None:
            try:
                self.thinking.destroy()
            except Exception:
                pass
            self.thinking = None
        if tok is None:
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
            self.stream_lbl.configure(text=clean_md(self.stream_text) or "...")
            self.scroll_bottom()

    # ------------------------------------------------------------------ input history
    def hist_up(self, event=None):
        if self._cmd_hist:
            self._hist_idx = max(0, self._hist_idx - 1)
            self.entry.delete(0, "end")
            self.entry.insert(0, self._cmd_hist[self._hist_idx])
        return "break"

    def hist_down(self, event=None):
        if self._cmd_hist:
            self._hist_idx = min(len(self._cmd_hist), self._hist_idx + 1)
            self.entry.delete(0, "end")
            if self._hist_idx < len(self._cmd_hist):
                self.entry.insert(0, self._cmd_hist[self._hist_idx])
        return "break"

    def scroll_bottom(self):
        try:
            self.chat._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def new_chat(self):
        if self.busy or self.recording:
            return
        tts.stop()
        assistant.reset_history()
        tool_defs.LAST_SEARCH.clear()
        self.save_current_chat()
        self._chat_gen += 1
        self._session_id = None
        for w in self.chat.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        self.wrap_labels = []
        self.transcript = []
        self._dirty = False
        self.welcome = None
        self.search_thinking = None
        self.show_welcome()

    # ------------------------------------------------------------------ busy / send
    def set_busy(self, busy):
        self.busy = busy
        if busy:
            self.send_btn.configure(text="Stop", fg_color=RED, hover_color=RED_HOVER,
                                    state="normal", command=self.on_stop)
            self.busy_started = time.time()
            self.busy_bar.grid()
            self.progress.start()
            if self._tick_timer:
                try:
                    self.after_cancel(self._tick_timer)
                except Exception:
                    pass
            self._tick()
        else:
            self.send_btn.configure(text="Send", fg_color=ACCENT_BLUE,
                                    hover_color=ACCENT_HOVER, state="normal",
                                    command=self.send)
            self.progress.stop()
            self.busy_bar.grid_remove()
            if self._tick_timer:
                try:
                    self.after_cancel(self._tick_timer)
                except Exception:
                    pass
                self._tick_timer = None

    def on_stop(self):
        if self.busy:
            assistant.stop()
            self.busy_text.configure(text="Stopping...")

    def _tick(self):
        if not self.busy:
            return
        if not tool_defs.STOP_EVENT.is_set():
            secs = int(time.time() - self.busy_started)
            self.busy_text.configure(text=f"Thinking... {secs}s")
        self._tick_timer = self.after(1000, self._tick)

    def send(self, event=None):
        if self.busy:
            return
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self._cmd_hist.append(text)
        self._hist_idx = len(self._cmd_hist)
        self.submit(text)

    def submit(self, text=None):
        if self.busy:
            return
        if text is None:
            text = self.entry.get().strip()
        if not text:
            return
        tts.stop()
        self.hide_welcome()

        low = text.lower().strip().rstrip(".!?")
        if low == "new chat":
            self.new_chat()
            return

        self._dirty = True
        self.add_bubble(text, "user")

        # "make file named Ali" -> ask which type
        m = NEW_FILE_RE.match(text.strip().rstrip(".!?"))
        if m:
            self.ask_file_type(m.group(1).strip())
            return

        self.thinking = self.add_bubble("Thinking...", "note")
        self.stream_row = self.stream_header = self.stream_lbl = None
        self.stream_text = ""
        self.set_busy(True)
        threading.Thread(target=self.worker, args=(text,), daemon=True).start()

    def worker(self, text):
        # runs in a background thread, so the window never freezes
        # 1) fast local commands: apps, websites, date, time, weather
        try:
            quick = quick_commands.run(text)
        except Exception as e:
            quick = f"Command failed: {e}"
        if quick is not None:
            self.ui(self.finish_quick, quick)
            return

        tool_defs.STOP_EVENT.clear()          # an old Stop must not cancel this request
        tool_defs.LAST_SEARCH.clear()

        # 2) live questions (prices, news, scores): Gemini with Google Search
        try:
            live = web_answer is not None and web_answer.needs_web(text)
        except Exception:
            live = False
        if live:
            try:
                ans, err = web_answer.answer(text)
            except Exception as e:
                ans, err = None, str(e)
            if tool_defs.STOP_EVENT.is_set():
                self.ui(self.finish_quick, "Stopped.", "Stopped")
            elif ans:
                self.ui(self.finish_quick, ans, "Web answer")
            else:
                try:
                    quick_commands._search("google", text)     # open Google as a backup
                except Exception:
                    pass
                self.ui(self.finish_quick,
                        f"I could not get a live answer. {err} I opened Google for you instead.",
                        "Web answer")
            return

        # 3) everything else: the normal AI
        try:
            mode, reply, note = assistant.ask(text, on_token=self._on_token)
        except Exception as e:
            mode, reply, note = "Error", f"Something went wrong: {e}", ""
        found = list(tool_defs.LAST_SEARCH)
        self.ui(self.finish, mode, reply, note, found)

    def finish_quick(self, quick, label="Command"):
        if self.thinking is not None:
            try:
                self.thinking.destroy()
            except Exception:
                pass
            self.thinking = None
        self.add_bubble(quick, "assistant", label=label)
        self.set_busy(False)
        self.entry.focus_set()
        self.save_current_chat()
        if settings.get("speak_replies") and label != "Stopped":
            threading.Thread(target=tts.speak, args=(clean_md(quick),), daemon=True).start()

    def finish(self, mode, reply, note, found=None):
        if self.thinking is not None:
            try:
                self.thinking.destroy()
            except Exception:
                pass
            self.thinking = None
        if self._stream_job is not None:
            try:
                self.after_cancel(self._stream_job)
            except Exception:
                pass
            self._stream_job = None
        final = reply or "(no reply)"
        if self.stream_lbl is not None:
            self.stream_header.configure(text=mode)
            self.stream_lbl.configure(text=clean_md(final))
            self.transcript.append(("Assistant", final))
            self.stream_row = self.stream_header = self.stream_lbl = None
        else:
            self.add_bubble(final, "assistant", label=mode)
        for line in (note or "").split("\n"):
            if line.strip():
                self.add_bubble(line, "note")

        if found:
            paths = [str(x) for x in found if x and Path(str(x)).exists()][:5]
            if paths:
                self.add_bubble("Files found by the assistant:", "note")
                for p in paths:
                    self.file_card(p)

        self.set_busy(False)
        self.refresh_status()
        self.entry.focus_set()
        self.after(100, self.scroll_bottom)
        self.save_current_chat()

        if settings.get("speak_replies") and reply and mode not in ("Error", "Stopped"):
            threading.Thread(target=tts.speak, args=(clean_md(reply),), daemon=True).start()

    # ------------------------------------------------------------------ voice (Chrome, Vosk fallback)
    def on_mic(self):
        if self.recording:
            if self._stop_recording:
                return
            self._stop_recording = True
            self.mic_btn.configure(text="Stopping...", state="disabled")
            self._update_listen_note("Stopping...")
            threading.Thread(target=self._send_stop, daemon=True).start()
            return
        if self.busy:
            self.add_bubble("The AI is busy. Wait for the reply, or click Stop.", "note")
            return
        tts.stop()
        self.recording = True
        self._stop_recording = False
        self._mic_ready = threading.Event()
        self.mic_btn.configure(text="Stop", fg_color=RED)
        self.hide_welcome()
        self.listen_row = self.add_bubble("Listening...", "note")
        threading.Thread(target=self._record_and_transcribe, daemon=True).start()

    def _send_stop(self):
        try:
            if self._mic_ready.is_set():
                voice.listener.stop()      # finish and return what was heard
            else:
                voice.listener.cancel()    # engine still loading: cancel
        except Exception:
            pass

    def _update_listen_note(self, text):
        if self.listen_row is not None:
            try:
                children = self.listen_row.winfo_children()
                if children:
                    children[0].configure(text=text)
            except Exception:
                pass

    def _record_and_transcribe(self):
        try:
            self._record_and_transcribe_inner()
        except Exception as e:
            self.ui(self._voice_failed, f"Voice error: {e}")

    def _record_and_transcribe_inner(self):
        try:
            max_seconds = int(settings.get("voice_seconds"))
        except Exception:
            max_seconds = 30
        max_seconds = max(5, min(max_seconds, 120))
        ready = self._mic_ready

        def on_ready():
            ready.set()
            if not self._stop_recording:
                self.ui(self._update_listen_note,
                        "Speak when the voice window says Listening")

        def on_partial(t):
            if not self._stop_recording:
                self.ui(self._update_listen_note, "Listening: " + t)

        self.ui(self._update_listen_note, "Opening the voice window...")
        text, error = voice.listener.listen(
            wait_seconds=max_seconds,
            on_ready=on_ready,
            on_partial=on_partial,
        )
        if error:
            self.ui(self._voice_failed, error)
            return
        self.ui(self._voice_processing)
        self.ui(self._voice_done, text)

    def _clear_listen_row(self):
        if self.listen_row is not None:
            try:
                self.listen_row.destroy()
            except Exception:
                pass
            self.listen_row = None

    def _voice_processing(self):
        self.mic_btn.configure(text="...", fg_color="#232842", state="disabled")

    def _voice_reset(self):
        self.recording = False
        self._stop_recording = False
        self._clear_listen_row()
        self.mic_btn.configure(text="🎤", fg_color="#232842", state="normal")
        self.after(150, self._bring_front)      # Chrome's window may have taken the focus

    def _voice_done(self, text):
        self._voice_reset()
        note = getattr(voice.listener, "fallback_note", "")
        if note:
            self.add_bubble("Chrome voice was not available, so the offline engine was used. "
                            + note, "note")
        if not text:
            self.add_bubble("I didn't catch that. Try again.", "note")
            return

        if getattr(voice.listener, "last_source", "free") == "cmd":
            low = text.lower().strip(" .!?")
            if low in ("stop", "cancel"):
                if self.busy:
                    self.on_stop()
                else:
                    self.add_bubble("Nothing to stop.", "note")
                return

        if not self.busy:
            self.entry.delete(0, "end")
            self.submit(text)
        else:
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self.add_bubble("AI is busy. Your voice text is in the input box.", "note")

    def _voice_failed(self, msg):
        self._voice_reset()
        if msg == voice.CANCELLED:
            msg = "Voice input cancelled."
        self.add_bubble(msg, "note")

    # ------------------------------------------------------------------ permission dialog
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
            if tool_defs.STOP_EVENT.is_set() or self._closing:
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

        def close(value):
            result["ok"] = value
            try:
                dlg.grab_release()
            except Exception:
                pass
            try:
                dlg.destroy()
            except Exception:
                pass
            done.set()

        dlg.protocol("WM_DELETE_WINDOW", lambda: close(False))
        ctk.CTkLabel(dlg, text="Permission needed", font=(FONT, 18, "bold"),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=24, pady=(22, 2))
        ctk.CTkLabel(dlg, text="The assistant wants to:", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(anchor="w", padx=24)
        box = ctk.CTkFrame(dlg, fg_color="#232842", corner_radius=12)
        box.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(box, text=text, wraplength=380, justify="left",
                     font=(FONT, 13), text_color=TEXT_WHITE).pack(anchor="w", padx=14, pady=12)
        buttons = ctk.CTkFrame(dlg, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(buttons, text="Deny", width=100, height=36, fg_color="#3a3f5c",
                      hover_color="#4a5078", command=lambda: close(False)).pack(side="right", padx=(8, 0))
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

    # ------------------------------------------------------------------ settings
    def open_settings(self):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        win = ctk.CTkToplevel(self)
        self.settings_win = win
        win.title("Settings")
        win.geometry("520x540")
        win.resizable(False, False)
        win.configure(fg_color=PANEL_DARK)
        win.transient(self)
        ctk.CTkLabel(win, text="Settings", font=(FONT, 20, "bold"),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=26, pady=(22, 8))

        def field(label, value, show=None):
            ctk.CTkLabel(win, text=label, font=(FONT, 12), text_color=TEXT_GREY).pack(
                anchor="w", padx=26, pady=(10, 2))
            kw = {"height": 36, "font": (FONT, 13)}
            if show is not None:
                kw["show"] = show
            e = ctk.CTkEntry(win, **kw)
            e.pack(fill="x", padx=26)
            e.insert(0, str(value))
            return e

        key_entry = field("Gemini API key", os.getenv("GEMINI_API_KEY", ""), show="*")
        gem_entry = field("Gemini model (online)", settings.get("gemini_model"))
        oll_entry = field("Ollama model (offline)", settings.get("ollama_model"))
        voice_entry = field("Max voice recording (seconds, 5 to 120)", settings.get("voice_seconds"))

        msg = ctk.CTkLabel(win, text="", font=(FONT, 12), text_color=GREEN,
                           wraplength=460, justify="left")
        msg.pack(anchor="w", padx=26, pady=(14, 0))

        def safe_close():
            try:
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass

        def test_gemini():
            key = key_entry.get().strip() or os.getenv("GEMINI_API_KEY", "")
            model = (gem_entry.get().strip() or FALLBACK_GEMINI).replace("models/", "")
            msg.configure(text=f"Testing {model} ...", text_color=TEXT_GREY)

            def show_result(ok, text):
                try:
                    if win.winfo_exists():
                        msg.configure(text=text, text_color=GREEN if ok else RED)
                except Exception:
                    pass

            def run():
                ok, text = gemini_check(key, model)
                self.ui(show_result, ok, text)

            threading.Thread(target=run, daemon=True).start()

        def save():
            try:
                secs = max(5, min(120, int(voice_entry.get().strip())))
            except ValueError:
                msg.configure(text="Voice seconds must be a number.", text_color=RED)
                return

            key = key_entry.get().strip()
            current_key = os.getenv("GEMINI_API_KEY", "")

            if key:
                if key != current_key:
                    settings.save_api_key(key)
            else:
                if current_key:
                    settings.save_api_key("")

            settings.update({
                "gemini_model": gem_entry.get().strip().replace("models/", "") or FALLBACK_GEMINI,
                "ollama_model": oll_entry.get().strip() or settings.DEFAULTS["ollama_model"],
                "voice_seconds": secs,
            })
            providers.reset_client()
            self.refresh_status()

            if self.welcome is not None:
                try:
                    self.welcome.destroy()
                except Exception:
                    pass
                self.welcome = None
                self.show_welcome()

            msg.configure(text="Saved", text_color=GREEN)
            win.after(700, safe_close)

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=26, pady=(18, 0))
        ctk.CTkButton(row, text="Test Gemini", width=120, height=38, fg_color="#232842",
                      hover_color=ACCENT_BLUE, command=test_gemini).pack(side="left")
        ctk.CTkButton(row, text="Cancel", width=100, height=38, fg_color="#3a3f5c",
                      hover_color="#4a5078", command=safe_close).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Save", width=100, height=38, fg_color=ACCENT_BLUE,
                      hover_color=ACCENT_HOVER, command=save).pack(side="right")
        win.after(150, lambda: (win.lift(), win.focus_force()))

    # ------------------------------------------------------------------ status
    def refresh_status(self, loop=False):
        if self._closing:
            return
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
        if mode == "online":
            self.status_badge.configure(text="Online - Gemini", text_color=GREEN)
            if not self._user_mode:
                self.hero.mode_menu.set("Online")
        else:
            self.status_badge.configure(text="Offline - Local AI", text_color=RED)
            if not self._user_mode:
                self.hero.mode_menu.set("Offline")

    def open_log(self):
        if tool_defs.LOG_FILE.exists():
            self.open_path(tool_defs.LOG_FILE)
        else:
            self.add_bubble("No actions have been logged yet.", "note")


if __name__ == "__main__":
    App().mainloop()