import os
import threading
import time
from datetime import datetime
from pathlib import Path

import customtkinter as ctk

import tool_defs
import tools
from theme import *

TYPES = ["Any", "PDF", "Image", "Video", "Audio", "Word", "Excel",
         "PowerPoint", "Text", "Archive", "Code"]
DAYS = {"Any time": 0, "Last 1 day": 1, "Last 7 days": 7, "Last 30 days": 30}
MAX_SHOWN = 30
MAX_FILES_LISTED = 50


def _short_dir(path):
    d = os.path.dirname(path)
    return d if len(d) <= 70 else "..." + d[-67:]


class SearchPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._stop = threading.Event()
        self._searching = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(self, text="Search Files", font=(FONT, 20, "bold"),
                     text_color=TEXT_WHITE).grid(row=0, column=0, sticky="w", padx=10, pady=(0, 8))

        bar = ctk.CTkFrame(self, fg_color=PANEL_DARK, corner_radius=16)
        bar.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 6))
        bar.grid_columnconfigure(0, weight=1)
        self.name_entry = ctk.CTkEntry(
            bar, height=40, border_width=0, fg_color="transparent", font=(FONT, 14),
            text_color=TEXT_WHITE, placeholder_text="File name or part of a name...")
        self.name_entry.grid(row=0, column=0, sticky="ew", padx=(16, 8), pady=8)
        self.name_entry.bind("<Return>", lambda e: self.on_go())
        self.type_menu = ctk.CTkOptionMenu(bar, values=TYPES, width=120,
                                           fg_color=CARD, button_color=ACCENT_BLUE)
        self.type_menu.set("Any")
        self.type_menu.grid(row=0, column=1, padx=4)
        self.days_menu = ctk.CTkOptionMenu(bar, values=list(DAYS), width=130,
                                           fg_color=CARD, button_color=ACCENT_BLUE)
        self.days_menu.set("Any time")
        self.days_menu.grid(row=0, column=2, padx=4)
        self.go_btn = ctk.CTkButton(bar, text="Search", width=90, height=36, corner_radius=18,
                                    font=FONT_BOLD, fg_color=ACCENT_BLUE,
                                    hover_color=ACCENT_HOVER, command=self.on_go)
        self.go_btn.grid(row=0, column=3, padx=(4, 10))

        self.status = ctk.CTkLabel(
            self, text="Type a name or pick a file type, then press Search.",
            font=(FONT, 12), text_color=TEXT_GREY, anchor="w", justify="left", wraplength=800)
        self.status.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 6))

        self.results = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.results.grid(row=3, column=0, sticky="nsew")

    def on_show(self):
        self.name_entry.focus_set()

    def on_go(self):
        if self._searching:
            self._stop.set()
            self.status.configure(text="Stopping...")
        else:
            self.start()

    def _clear(self):
        for w in self.results.winfo_children():
            w.destroy()

    def start(self):
        if self.app.busy:
            self.app.toast("Please wait for the AI to finish.", False)
            return
        name = self.name_entry.get().strip()
        ftype = self.type_menu.get()
        days = DAYS.get(self.days_menu.get(), 0)
        if ftype == "Any" and not name:
            self.status.configure(text="Type a file name, or choose a file type.")
            return
        self._stop.clear()
        self._searching = True
        self.go_btn.configure(text="Stop", fg_color=RED, hover_color=RED_HOVER)
        self.status.configure(text="Searching... (whole PC can take 1-2 minutes)",
                              text_color=TEXT_GREY)
        self._clear()
        threading.Thread(target=self._work, args=(name, ftype, days), daemon=True).start()

    def _work(self, name, ftype, days):
        try:
            if ftype == "Any":
                result = tools.search_files(name, self._stop.is_set)
            else:
                result = tools.search_by_type(ftype.lower(), days, name, self._stop.is_set)
        except Exception as e:
            result = f"Error: {e}"
        self.app.ui(self._done, result, name or ftype, ftype, days)

    def _done(self, result, label, ftype, days):
        self._searching = False
        self.go_btn.configure(text="Search", fg_color=ACCENT_BLUE, hover_color=ACCENT_HOVER)
        result = str(result)
        paths, notes = [], []
        if result.startswith("Found:"):
            for line in result.splitlines()[1:]:
                if line.startswith("Note:"):
                    notes.append(line)
                    continue
                p = line.rsplit(" (", 1)[0].strip()
                if p:
                    paths.append(p)
            if ftype == "Any" and days > 0:
                cutoff = time.time() - days * 86400
                kept = []
                for p in paths:
                    try:
                        if os.path.getmtime(p) >= cutoff:
                            kept.append(p)
                    except OSError:
                        pass
                paths = kept

        if paths:
            text = f"{len(paths)} file(s) found. Click a name to open it."
            if notes:
                text += "   " + " ".join(notes)
            self.status.configure(text=text, text_color=GREEN)
        else:
            first = result.splitlines()[0] if result else "No files found."
            self.status.configure(text=first, text_color=TEXT_GREY)
        self.app._log_action("search_files", bool(paths), f"{label}: {len(paths)} found")

        for i, path in enumerate(paths[:MAX_SHOWN], start=1):
            row = ctk.CTkFrame(self.results, fg_color=PANEL_DARK, corner_radius=12)
            row.pack(fill="x", pady=4, padx=2)
            row.grid_columnconfigure(0, weight=1)
            ctk.CTkButton(
                row, text=f"{i}. {os.path.basename(path)}", anchor="w", height=34,
                fg_color="transparent", hover_color=CARD, text_color=TEXT_WHITE,
                font=(FONT, 13, "bold"),
                command=lambda p=path: self.app.direct_open(p)).grid(
                row=0, column=0, sticky="ew", padx=(8, 4), pady=(6, 0))
            ctk.CTkButton(
                row, text="Folder", width=70, height=30, fg_color=CARD,
                hover_color=ACCENT_BLUE,
                command=lambda p=path: self.app.show_in_folder(p)).grid(
                row=0, column=1, padx=(0, 10), pady=(6, 0))
            try:
                st = os.stat(path)
                meta = (f"{_short_dir(path)}  |  {max(1, st.st_size // 1024)} KB  |  "
                        f"{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d}")
            except OSError:
                meta = _short_dir(path)
            ctk.CTkLabel(row, text=meta, font=(FONT, 10), text_color=TEXT_GREY,
                         anchor="w", justify="left").grid(
                row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 8))


class DownloadsPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._downloading = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(0, 8))
        ctk.CTkLabel(head, text="Downloads", font=(FONT, 20, "bold"),
                     text_color=TEXT_WHITE).pack(side="left")
        ctk.CTkButton(head, text="Open Folder", width=110, height=32, corner_radius=10,
                      font=(FONT, 12, "bold"), fg_color=CARD, hover_color=ACCENT_BLUE,
                      command=lambda: self.app.open_folder(tools.DOWNLOADS)).pack(side="right")

        form = ctk.CTkFrame(self, fg_color=PANEL_DARK, corner_radius=16)
        form.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 6))
        form.grid_columnconfigure(0, weight=1)
        self.url_entry = ctk.CTkEntry(
            form, height=40, border_width=0, fg_color="transparent", font=(FONT, 14),
            text_color=TEXT_WHITE, placeholder_text="Paste a link (http or https)...")
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(16, 8), pady=8)
        self.url_entry.bind("<Return>", lambda e: self.start())
        self.name_entry = ctk.CTkEntry(
            form, height=36, width=190, font=(FONT, 13), text_color=TEXT_WHITE,
            placeholder_text="Save as (optional)")
        self.name_entry.grid(row=0, column=1, padx=4)
        self.dl_btn = ctk.CTkButton(form, text="Download", width=100, height=36,
                                    corner_radius=18, font=FONT_BOLD, fg_color=ACCENT_BLUE,
                                    hover_color=ACCENT_HOVER, command=self.start)
        self.dl_btn.grid(row=0, column=2, padx=(4, 10))

        state = ctk.CTkFrame(self, fg_color="transparent")
        state.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 6))
        self.status = ctk.CTkLabel(state, text="Paste a link and press Download.",
                                   font=(FONT, 12), text_color=TEXT_GREY, anchor="w",
                                   justify="left", wraplength=800)
        self.status.pack(fill="x")
        self.progress = ctk.CTkProgressBar(state, mode="indeterminate", height=4,
                                           progress_color=ACCENT_BLUE, fg_color=PANEL_DARK)

        self.listing = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.listing.grid(row=3, column=0, sticky="nsew")

    def on_show(self):
        self.refresh()
        self.url_entry.focus_set()

    # ---------- download ----------
    def start(self):
        if self._downloading:
            return
        if self.app.busy:
            self.app.toast("Please wait for the AI to finish.", False)
            return
        url = self.url_entry.get().strip()
        name = self.name_entry.get().strip()
        if not url:
            self.status.configure(text="Paste a link first.", text_color=TEXT_GREY)
            return
        self._downloading = True
        self.dl_btn.configure(state="disabled")
        self.status.configure(text="Waiting for permission, then downloading...",
                              text_color=TEXT_GREY)
        self.progress.pack(fill="x", pady=(4, 0))
        self.progress.start()
        threading.Thread(target=self._work, args=(url, name), daemon=True).start()

    def _work(self, url, name):
        tool_defs.STOP_EVENT.clear()
        try:
            result = tool_defs.download_file(url, name)
        except Exception as e:
            result = f"Error: {e}"
        self.app.ui(self._done, result)

    def _done(self, result):
        self._downloading = False
        self.dl_btn.configure(state="normal")
        self.progress.stop()
        self.progress.pack_forget()
        result = str(result)
        ok = result.startswith("Downloaded")
        self.status.configure(text=result[:250], text_color=GREEN if ok else RED)
        if ok:
            self.url_entry.delete(0, "end")
            self.name_entry.delete(0, "end")
        self.app.toast(result[:120], ok)
        self.refresh()

    # ---------- file list ----------
    def refresh(self):
        for w in self.listing.winfo_children():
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
            ctk.CTkLabel(self.listing, text="No downloads yet.", font=(FONT, 13),
                         text_color=TEXT_GREY).pack(anchor="w", padx=10, pady=10)
            return
        for mtime, p in files[:MAX_FILES_LISTED]:
            row = ctk.CTkFrame(self.listing, fg_color=PANEL_DARK, corner_radius=12)
            row.pack(fill="x", pady=4, padx=2)
            row.grid_columnconfigure(0, weight=1)
            try:
                kb = max(1, p.stat().st_size // 1024)
            except OSError:
                kb = 0
            ctk.CTkButton(
                row, text=p.name, anchor="w", height=34, fg_color="transparent",
                hover_color=CARD, text_color=TEXT_WHITE, font=(FONT, 13, "bold"),
                command=lambda q=str(p): self.app.direct_open(q)).grid(
                row=0, column=0, sticky="ew", padx=(8, 4), pady=(6, 0))
            ctk.CTkButton(
                row, text="Folder", width=70, height=30, fg_color=CARD,
                hover_color=ACCENT_BLUE,
                command=lambda q=str(p): self.app.show_in_folder(q)).grid(
                row=0, column=1, padx=(0, 6), pady=(6, 0))
            ctk.CTkButton(
                row, text="Delete", width=70, height=30, fg_color="#3a3f5c",
                hover_color=RED, command=lambda q=str(p): self.delete(q)).grid(
                row=0, column=2, padx=(0, 10), pady=(6, 0))
            ctk.CTkLabel(
                row, text=f"{kb} KB  |  {datetime.fromtimestamp(mtime):%Y-%m-%d %H:%M}",
                font=(FONT, 10), text_color=TEXT_GREY, anchor="w").grid(
                row=1, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 8))

    def delete(self, path):
        if self._downloading or self.app.busy:
            self.app.toast("Please wait, something is still running.", False)
            return

        def work():
            tool_defs.STOP_EVENT.clear()
            try:
                res = tool_defs.delete_file(path)
            except Exception as e:
                res = f"Error: {e}"
            self.app.ui(self._after_delete, res)

        threading.Thread(target=work, daemon=True).start()

    def _after_delete(self, res):
        res = str(res)
        self.app.toast(res[:120], res.startswith("Moved"))
        self.refresh()
from search_page import SearchPage
