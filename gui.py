import os
import tempfile
import threading
import wave

import customtkinter as ctk

import assistant
import tool_defs
import tools
from assistant import ask, get_mode

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG = "#0f111a"
SIDEBAR = "#151826"
PANEL = "#1b1f31"
USER_BUBBLE = "#3b6cf6"
USER_HOVER = "#2f58d0"
AI_BUBBLE = "#232842"
AI_HOVER = "#2e3556"
NOTE = "#8b90a8"
TEXT = "#eceef7"
GREEN = "#2ecc8f"
RED = "#ff6b6b"
FONT = "Segoe UI"

VOICE_SECONDS = 6


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("AI Desktop Assistant")
        self.geometry("1100x720")
        self.minsize(820, 560)
        self.configure(fg_color=BG)
        self.busy = False
        self.welcome = None
        self.recording = False

        tool_defs.set_confirm_handler(self.confirm_from_thread)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.build_sidebar()
        self.build_main()
        self.show_welcome()
        self.refresh_status()

    # ---------- layout ----------
    def build_sidebar(self):
        side = ctk.CTkFrame(self, width=240, corner_radius=0, fg_color=SIDEBAR)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)

        ctk.CTkLabel(side, text="✦", font=(FONT, 34), text_color=USER_BUBBLE).pack(
            anchor="w", padx=24, pady=(26, 0))
        ctk.CTkLabel(side, text="AI Desktop\nAssistant", font=(FONT, 20, "bold"),
                     text_color=TEXT, justify="left").pack(anchor="w", padx=24)
        ctk.CTkLabel(side, text="Online + offline helper", font=(FONT, 11),
                     text_color=NOTE).pack(anchor="w", padx=24, pady=(2, 22))

        ctk.CTkButton(side, text="+  New chat", height=42, corner_radius=12,
                      font=(FONT, 13, "bold"), fg_color=USER_BUBBLE,
                      hover_color=USER_HOVER, command=self.new_chat).pack(
            fill="x", padx=18, pady=(0, 14))

        for label, command in (
            ("Workspace", lambda: os.startfile(tools.WORKSPACE)),
            ("Downloads", lambda: os.startfile(tools.DOWNLOADS)),
            ("Action log", self.open_log),
        ):
            ctk.CTkButton(side, text=label, height=38, corner_radius=10,
                          anchor="w", font=(FONT, 13), fg_color="transparent",
                          text_color=TEXT, hover_color=PANEL,
                          command=command).pack(fill="x", padx=18, pady=2)

        self.status_badge = ctk.CTkLabel(
            side, text="●  Checking...", height=38, corner_radius=14,
            fg_color=PANEL, text_color=NOTE, font=(FONT, 12, "bold"))
        self.status_badge.pack(side="bottom", fill="x", padx=18, pady=22)

    def build_main(self):
        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(main, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 0))
        ctk.CTkLabel(header, text="Chat", font=(FONT, 20, "bold"),
                     text_color=TEXT).pack(side="left")
        self.mode_label = ctk.CTkLabel(header, text="", font=(FONT, 12),
                                       text_color=NOTE)
        self.mode_label.pack(side="right")

        self.chat = ctk.CTkScrollableFrame(main, fg_color=BG, corner_radius=0)
        self.chat.grid(row=1, column=0, sticky="nsew", padx=(18, 10), pady=(8, 0))

        self.busy_bar = ctk.CTkFrame(main, fg_color="transparent")
        self.busy_bar.grid(row=2, column=0, sticky="ew", padx=32, pady=(6, 0))
        ctk.CTkLabel(self.busy_bar,
                     text="Thinking... (the local AI can take up to a minute)",
                     font=(FONT, 11), text_color=NOTE).pack(anchor="w")
        self.progress = ctk.CTkProgressBar(
            self.busy_bar, mode="indeterminate", height=4,
            progress_color=USER_BUBBLE, fg_color=PANEL)
        self.progress.pack(fill="x", pady=(4, 0))
        self.busy_bar.grid_remove()

        bar = ctk.CTkFrame(main, fg_color=PANEL, corner_radius=28)
        bar.grid(row=3, column=0, sticky="ew", padx=28, pady=(10, 22))
        bar.grid_columnconfigure(0, weight=1)

        self.entry = ctk.CTkEntry(
            bar, height=48, border_width=0, fg_color="transparent",
            font=(FONT, 14), text_color=TEXT,
            placeholder_text="Type a message, for example: create a file named notes.txt")
        self.entry.grid(row=0, column=0, sticky="ew", padx=(20, 8), pady=6)
        self.entry.bind("<Return>", self.send)

        self.mic_btn = ctk.CTkButton(
            bar, text="🎙 Voice", width=84, height=40, corner_radius=20,
            font=(FONT, 12), fg_color=AI_BUBBLE, hover_color=AI_HOVER,
            command=self.on_mic)
        self.mic_btn.grid(row=0, column=1, padx=4)

        self.send_btn = ctk.CTkButton(
            bar, text="Send", width=84, height=40, corner_radius=20,
            font=(FONT, 13, "bold"), fg_color=USER_BUBBLE,
            hover_color=USER_HOVER, command=self.send)
        self.send_btn.grid(row=0, column=2, padx=(4, 10))

        self.after(300, self.entry.focus_set)

    # ---------- welcome ----------
    def show_welcome(self):
        self.welcome = ctk.CTkFrame(self.chat, fg_color="transparent")
        self.welcome.pack(fill="x", pady=(50, 10))
        ctk.CTkLabel(self.welcome, text="✦", font=(FONT, 44),
                     text_color=USER_BUBBLE).pack()
        ctk.CTkLabel(self.welcome, text="How can I help you today?",
                     font=(FONT, 26, "bold"), text_color=TEXT).pack(pady=(6, 4))
        ctk.CTkLabel(
            self.welcome,
            text="I can create files, open apps, search for files, read files "
                 "and download from the internet. I always ask before I act.",
            font=(FONT, 13), text_color=NOTE, wraplength=520).pack()

        chips = ctk.CTkFrame(self.welcome, fg_color="transparent")
        chips.pack(pady=22)
        for label, text in (
            ("Create a file", "create a file named notes.txt with the text Hello"),
            ("Open calculator", "open calculator"),
            ("Find a file", "find the file logo"),
            ("Download a file",
             "download https://www.python.org/static/img/python-logo.png as logo5.png"),
        ):
            ctk.CTkButton(chips, text=label, height=36, corner_radius=18,
                          font=(FONT, 12), fg_color=PANEL, hover_color=AI_BUBBLE,
                          command=lambda t=text: self.use_chip(t)).pack(
                side="left", padx=5)

    def hide_welcome(self):
        if self.welcome is not None:
            self.welcome.destroy()
            self.welcome = None

    def use_chip(self, text):
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        self.entry.focus_set()

    # ---------- chat ----------
    def wrap(self):
        width = self.chat.winfo_width()
        return max(320, int(width * 0.62)) if width > 100 else 560

    def add_bubble(self, text, kind, label=None):
        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", pady=5)

        if kind == "note":
            ctk.CTkLabel(row, text=text, font=(FONT, 11), text_color=NOTE,
                         wraplength=self.wrap(), justify="left").pack(
                side="left", padx=(22, 0))
        else:
            is_user = kind == "user"
            bubble = ctk.CTkFrame(
                row, corner_radius=18,
                fg_color=USER_BUBBLE if is_user else AI_BUBBLE)
            if is_user:
                bubble.pack(side="right", padx=(80, 8))
            else:
                bubble.pack(side="left", padx=(8, 80))
            if label:
                ctk.CTkLabel(bubble, text=label, font=(FONT, 10, "bold"),
                             text_color=NOTE).pack(anchor="w", padx=16, pady=(10, 0))
            ctk.CTkLabel(
                bubble, text=text, wraplength=self.wrap(), justify="left",
                anchor="w", font=(FONT, 13),
                text_color="white" if is_user else TEXT).pack(
                anchor="w", padx=16, pady=(6 if label else 12, 12))

        self.after(60, self.scroll_bottom)

    # NEW: clickable search result list
    def add_search_results(self, paths):
        if not paths:
            return
        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", pady=(2, 6))
        panel = ctk.CTkFrame(row, fg_color=PANEL, corner_radius=14)
        panel.pack(side="left", padx=(22, 80), fill="x", expand=True)

        ctk.CTkLabel(panel, text="Click a result to open it:",
                     font=(FONT, 11, "bold"), text_color=NOTE).pack(
            anchor="w", padx=14, pady=(10, 4))

        for i, path in enumerate(paths, start=1):
            name = os.path.basename(path)
            btn = ctk.CTkButton(
                panel, text=f"{i}. {name}", height=32, corner_radius=8,
                anchor="w", font=(FONT, 12), fg_color=AI_BUBBLE,
                hover_color=AI_HOVER, text_color=TEXT,
                command=lambda p=path: self.click_open(p))
            btn.pack(fill="x", padx=12, pady=2)
            ctk.CTkLabel(panel, text=path, font=(FONT, 10),
                         text_color=NOTE, wraplength=520,
                         justify="left").pack(anchor="w", padx=14, pady=(0, 4))

        ctk.CTkLabel(panel, text="", height=4).pack()
        self.after(60, self.scroll_bottom)

    def click_open(self, path):
        if self.busy:
            return
        self.add_bubble(f"open the file {path}", "user")
        self.set_busy(True)
        threading.Thread(target=self.worker, args=(f"open the file {path}",),
                         daemon=True).start()

    def scroll_bottom(self):
        try:
            self.update_idletasks()
            self.chat._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def new_chat(self):
        if self.busy:
            return
        assistant.reset_history()
        tool_defs.LAST_SEARCH.clear()
        for widget in self.chat.winfo_children():
            widget.destroy()
        self.welcome = None
        self.show_welcome()

    def set_busy(self, busy):
        self.busy = busy
        self.send_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.busy_bar.grid()
            self.progress.start()
        else:
            self.progress.stop()
            self.busy_bar.grid_remove()

    def send(self, event=None):
        text = self.entry.get().strip()
        if not text or self.busy:
            return
        self.entry.delete(0, "end")
        self.hide_welcome()
        self.add_bubble(text, "user")
        self.set_busy(True)
        threading.Thread(target=self.worker, args=(text,), daemon=True).start()

    def worker(self, text):
        tool_defs.LAST_SEARCH.clear()
        try:
            mode, reply, note = ask(text)
        except Exception as e:
            mode, reply, note = "Error", f"Something went wrong: {e}", ""
        found = list(tool_defs.LAST_SEARCH)
        self.after(0, self.finish, mode, reply, note, found)

    def finish(self, mode, reply, note, found=None):
        for line in note.split("\n"):
            if line.strip():
                self.add_bubble(line, "note")
        self.add_bubble(reply or "(no reply)", "assistant", label=mode)
        if found:
            self.add_search_results(found)
        self.set_busy(False)
        self.refresh_status()
        self.entry.focus_set()

    # ---------- voice ----------
    def on_mic(self):
        if self.recording:
            self._stop_recording = True
            return
        if self.busy:
            return
        self.recording = True
        self._stop_recording = False
        self.mic_btn.configure(text="■ Stop", fg_color=RED)
        self.hide_welcome()
        self.add_bubble("Listening for up to 6 seconds... click Stop to finish early.",
                        "note")
        threading.Thread(target=self._record_and_transcribe, daemon=True).start()

    def _record_and_transcribe(self):
        try:
            import numpy as np
            import sounddevice as sd
            from faster_whisper import WhisperModel
        except Exception as e:
            self.after(0, self._voice_failed,
                       f"Voice needs packages. Run: pip install faster-whisper sounddevice numpy\n({e})")
            return

        sr = 16000
        frames = []
        try:
            def callback(indata, _f, _t, _s):
                if self._stop_recording:
                    raise sd.CallbackStop
                frames.append(indata.copy())

            with sd.InputStream(samplerate=sr, channels=1, dtype="int16",
                                callback=callback):
                sd.sleep(VOICE_SECONDS * 1000)
        except Exception:
            pass

        if not frames:
            self.after(0, self._voice_failed, "No audio was recorded.")
            return

        audio = np.concatenate(frames, axis=0)
        path = tempfile.mktemp(suffix=".wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(audio.tobytes())

        try:
            model = WhisperModel("base.en", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(path, language="en")
            text = " ".join(s.text for s in segments).strip()
        except Exception as e:
            self.after(0, self._voice_failed, f"Transcription failed: {e}")
            return

        try:
            os.remove(path)
        except OSError:
            pass
        self.after(0, self._voice_done, text)

    def _voice_done(self, text):
        self.recording = False
        self.mic_btn.configure(text="🎙 Voice", fg_color=AI_BUBBLE)
        if not text:
            self.add_bubble("I did not catch that. Try again.", "note")
            return
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        self.send()

    def _voice_failed(self, msg):
        self.recording = False
        self.mic_btn.configure(text="🎙 Voice", fg_color=AI_BUBBLE)
        self.add_bubble(msg, "note")

    # ---------- permission dialog ----------
    def confirm_from_thread(self, text):
        result = {"ok": False}
        done = threading.Event()

        def show():
            dlg = ctk.CTkToplevel(self)
            dlg.title("Permission needed")
            dlg.resizable(False, False)
            dlg.configure(fg_color=PANEL)
            dlg.transient(self)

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
                         text_color=TEXT).pack(anchor="w", padx=24, pady=(22, 2))
            ctk.CTkLabel(dlg, text="The assistant wants to:", font=(FONT, 12),
                         text_color=NOTE).pack(anchor="w", padx=24)
            box = ctk.CTkFrame(dlg, fg_color=AI_BUBBLE, corner_radius=12)
            box.pack(fill="x", padx=24, pady=12)
            ctk.CTkLabel(box, text=text, wraplength=380, justify="left",
                         font=(FONT, 13), text_color=TEXT).pack(
                anchor="w", padx=14, pady=12)

            buttons = ctk.CTkFrame(dlg, fg_color="transparent")
            buttons.pack(fill="x", padx=24, pady=(0, 20))
            ctk.CTkButton(buttons, text="Deny", width=100, height=36,
                          fg_color="#3a3f5c", hover_color="#4a5078",
                          command=lambda: close(False)).pack(side="right", padx=(8, 0))
            ctk.CTkButton(buttons, text="Allow", width=100, height=36,
                          fg_color=USER_BUBBLE, hover_color=USER_HOVER,
                          command=lambda: close(True)).pack(side="right")

            width, height = 460, 290
            self.update_idletasks()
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

        self.after(0, show)
        done.wait()
        return result["ok"]

    # ---------- status ----------
    def refresh_status(self):
        def check():
            mode = get_mode()
            try:
                self.after(0, self.show_status, mode)
            except Exception:
                pass

        threading.Thread(target=check, daemon=True).start()
        self.after(15000, self.refresh_status)

    def show_status(self, mode):
        if mode == "online":
            self.status_badge.configure(text="●  Online - Gemini", text_color=GREEN)
            self.mode_label.configure(text="Cloud AI (Gemini)")
        else:
            self.status_badge.configure(text="●  Offline - Local AI", text_color=RED)
            self.mode_label.configure(text="Local AI (Ollama) on this PC")

    def open_log(self):
        if tool_defs.LOG_FILE.exists():
            os.startfile(tool_defs.LOG_FILE)
        else:
            self.add_bubble("No actions have been logged yet.", "note")


if __name__ == "__main__":
    App().mainloop()