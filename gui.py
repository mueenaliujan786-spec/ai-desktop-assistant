import os
import threading
import tkinter as tk
from tkinter import messagebox

import tool_defs
import tools
from assistant import ask, get_mode

BG = "#1b1d27"
PANEL = "#242735"
TEXT = "#e8e9f0"
MUTED = "#9a9db0"
ACCENT = "#4f8cff"
GREEN = "#3ecf8e"
RED = "#ff6b6b"
FONT = "Segoe UI"


class App:
    def __init__(self, root):
        self.root = root
        self.busy = False
        root.title("AI Desktop Assistant")
        root.geometry("860x660")
        root.minsize(620, 480)
        root.configure(bg=BG)

        tool_defs.set_confirm_handler(self.confirm_from_thread)
        self.build_ui()
        self.add_message(
            "Assistant",
            "Hello! I can create files, open apps and download files.\n"
            "I always ask your permission before I act.",
            "assistant",
        )
        self.refresh_status()

    # ---------- layout ----------
    def build_ui(self):
        top = tk.Frame(self.root, bg=PANEL)
        top.pack(fill="x")

        tk.Label(top, text="AI Desktop Assistant", bg=PANEL, fg=TEXT,
                 font=(FONT, 15, "bold")).pack(side="left", padx=16, pady=12)

        self.status_dot = tk.Label(top, text="●", bg=PANEL, fg=MUTED, font=(FONT, 14))
        self.status_dot.pack(side="right", padx=(0, 16))
        self.status_text = tk.Label(top, text="Checking...", bg=PANEL, fg=MUTED,
                                    font=(FONT, 10))
        self.status_text.pack(side="right")

        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill="x", padx=16, pady=(10, 0))
        for label, command in (
            ("Workspace", lambda: self.open_path(tools.WORKSPACE)),
            ("Downloads", lambda: self.open_path(tools.DOWNLOADS)),
            ("Action log", self.open_log),
            ("Clear chat", self.clear_chat),
        ):
            tk.Button(bar, text=label, command=command, bg=PANEL, fg=TEXT,
                      activebackground=ACCENT, activeforeground="white",
                      relief="flat", font=(FONT, 9), padx=10, pady=4,
                      cursor="hand2").pack(side="left", padx=(0, 8))

        mid = tk.Frame(self.root, bg=BG)
        mid.pack(fill="both", expand=True, padx=16, pady=10)

        self.chat = tk.Text(mid, bg=PANEL, fg=TEXT, wrap="word", relief="flat",
                            font=(FONT, 11), padx=14, pady=12, state="disabled",
                            borderwidth=0, highlightthickness=0)
        scroll = tk.Scrollbar(mid, command=self.chat.yview)
        self.chat.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.chat.pack(side="left", fill="both", expand=True)

        self.chat.tag_configure("name", font=(FONT, 9, "bold"), foreground=MUTED)
        self.chat.tag_configure("user", foreground="#8fb8ff")
        self.chat.tag_configure("assistant", foreground=TEXT)
        self.chat.tag_configure("system", foreground=MUTED, font=(FONT, 10, "italic"))

        self.thinking = tk.Label(self.root, text="", bg=BG, fg=MUTED, font=(FONT, 9))
        self.thinking.pack(anchor="w", padx=18)

        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(fill="x", padx=16, pady=(0, 14))

        self.entry = tk.Entry(bottom, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                              relief="flat", font=(FONT, 12))
        self.entry.pack(side="left", fill="x", expand=True, ipady=10, padx=(0, 10))
        self.entry.bind("<Return>", self.send)
        self.entry.focus_set()

        self.send_btn = tk.Button(bottom, text="Send", command=self.send, bg=ACCENT,
                                  fg="white", activebackground="#3b73d6",
                                  activeforeground="white", relief="flat",
                                  font=(FONT, 11, "bold"), padx=22, pady=6,
                                  cursor="hand2")
        self.send_btn.pack(side="right")

    # ---------- chat ----------
    def add_message(self, who, text, tag):
        self.chat.configure(state="normal")
        self.chat.insert(tk.END, f"{who}\n", ("name",))
        self.chat.insert(tk.END, f"{text}\n\n", (tag,))
        self.chat.configure(state="disabled")
        self.chat.see(tk.END)

    def clear_chat(self):
        self.chat.configure(state="normal")
        self.chat.delete("1.0", tk.END)
        self.chat.configure(state="disabled")

    def set_busy(self, busy):
        self.busy = busy
        self.send_btn.configure(state="disabled" if busy else "normal")
        self.thinking.configure(text="Thinking... (the local AI can take up to a minute)"
                                if busy else "")

    def send(self, event=None):
        text = self.entry.get().strip()
        if not text or self.busy:
            return
        self.entry.delete(0, tk.END)
        self.add_message("You", text, "user")
        self.set_busy(True)
        threading.Thread(target=self.worker, args=(text,), daemon=True).start()

    def worker(self, text):
        try:
            mode, reply, note = ask(text)
        except Exception as e:
            mode, reply, note = "Error", f"Something went wrong: {e}", ""
        self.root.after(0, self.finish, mode, reply, note)

    def finish(self, mode, reply, note):
        if note:
            self.add_message("System", note, "system")
        self.add_message(f"Assistant  [{mode}]", reply or "(no reply)", "assistant")
        self.set_busy(False)
        self.refresh_status()
        self.entry.focus_set()

    # ---------- permission popup ----------
    def confirm_from_thread(self, text):
        result = {}
        done = threading.Event()

        def show():
            result["ok"] = messagebox.askyesno(
                "Permission needed",
                f"The assistant wants to:\n\n{text}\n\nDo you allow this?",
                parent=self.root,
            )
            done.set()

        self.root.after(0, show)
        done.wait()
        return result["ok"]

    # ---------- status ----------
    def refresh_status(self):
        def check():
            mode = get_mode()
            self.root.after(0, self.show_status, mode)

        threading.Thread(target=check, daemon=True).start()
        self.root.after(15000, self.refresh_status)

    def show_status(self, mode):
        if mode == "online":
            self.status_dot.configure(fg=GREEN)
            self.status_text.configure(text="Online - Gemini  ", fg=GREEN)
        else:
            self.status_dot.configure(fg=RED)
            self.status_text.configure(text="Offline - Local AI  ", fg=RED)

    # ---------- buttons ----------
    def open_path(self, path):
        os.startfile(path)

    def open_log(self):
        if tool_defs.LOG_FILE.exists():
            os.startfile(tool_defs.LOG_FILE)
        else:
            messagebox.showinfo("Action log", "No actions have been logged yet.")


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()