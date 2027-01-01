import threading
import time
import traceback

import psutil
import customtkinter as ctk
import theme


# ---- safe theme loading (missing names no longer crash or silently break) ----
def _t(name, default):
    return getattr(theme, name, default)

FONT         = _t("FONT", "Segoe UI")
PANEL_DARK   = _t("PANEL_DARK", "#151827")
TEXT_WHITE   = _t("TEXT_WHITE", "#ffffff")
TEXT_GREY    = _t("TEXT_GREY", "#8b92b0")
ACCENT_BLUE  = _t("ACCENT_BLUE", "#3b6cf6")
ACCENT_HOVER = _t("ACCENT_HOVER", "#2f58d0")
GREEN        = _t("GREEN", "#2ecc8f")
RED          = _t("RED", "#ff5b5b")
ORANGE       = _t("ORANGE", "#f39c12")
PURPLE       = _t("PURPLE", "#9b59b6")
TRACK        = "#232842"
GB = 1024 ** 3


def _load_color(pct, normal):
    if pct > 90:
        return RED
    if pct > 75:
        return ORANGE
    return normal


def _safe(fn, name="action"):
    """Wrap a button callback so an error or sys.exit() inside it
    can never close or freeze the whole interface."""
    def run():
        if fn is None:
            return
        try:
            fn()
        except (Exception, SystemExit):
            print(f"[QuickTools] '{name}' failed:")
            traceback.print_exc()
    return run


class CircleMeter(ctk.CTkCanvas):
    """Modern circular gauge used for CPU, RAM and every disk."""
    def __init__(self, master, size=90, thickness=8, **kwargs):
        super().__init__(master, width=size, height=size, bg=PANEL_DARK,
                         highlightthickness=0, bd=0, **kwargs)
        pad = thickness / 2 + 1
        box = (pad, pad, size - pad, size - pad)
        self.create_oval(*box, outline=TRACK, width=thickness)
        self.arc_fg = self.create_arc(*box, start=90, extent=0,
                                      outline=ACCENT_BLUE, width=thickness,
                                      style="arc", state="hidden")
        self.text_id = self.create_text(
            size / 2, size / 2 - (size // 14), text="0%", fill=TEXT_WHITE,
            font=(FONT, max(9, size // 7), "bold"))
        self.sub_id = self.create_text(
            size / 2, size / 2 + (size // 5), text="", fill=TEXT_GREY,
            font=(FONT, max(7, size // 11)))
        self._last = None

    def set(self, percent, color, sub_text=""):
        percent = max(0.0, min(100.0, float(percent)))
        key = (round(percent, 1), color, sub_text)
        if key == self._last:
            return
        self._last = key
        if percent < 0.5:
            self.itemconfigure(self.arc_fg, state="hidden")
        else:
            extent = -min(359.9, percent / 100 * 360)   # 360 would draw nothing
            self.itemconfigure(self.arc_fg, state="normal",
                               outline=color, extent=extent)
        self.itemconfigure(self.text_id, text=f"{int(round(percent))}%")
        self.itemconfigure(self.sub_id, text=sub_text)


class SystemOverviewPanel(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, fg_color=PANEL_DARK, corner_radius=15, **kwargs)

        # ---------- header ----------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(15, 8))
        ctk.CTkLabel(header, text="System Overview", font=(FONT, 16, "bold"),
                     text_color=TEXT_WHITE).pack(side="left")
        ctk.CTkLabel(header, text="● Live", font=(FONT, 11),
                     text_color=GREEN).pack(side="right")

        # ---------- CPU + RAM rings side by side ----------
        meters = ctk.CTkFrame(self, fg_color="transparent")
        meters.pack(fill="x", padx=14, pady=(4, 6))
        meters.grid_columnconfigure((0, 1), weight=1, uniform="m")

        cpu_cell = ctk.CTkFrame(meters, fg_color="transparent")
        cpu_cell.grid(row=0, column=0, sticky="n")
        self.cpu_ring = CircleMeter(cpu_cell, size=104, thickness=10)
        self.cpu_ring.pack()
        ctk.CTkLabel(cpu_cell, text="CPU Load", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(pady=(4, 0))
        self.cpu_val_lbl = ctk.CTkLabel(cpu_cell, text="0.0%",
                                        font=(FONT, 14, "bold"), text_color=TEXT_WHITE)
        self.cpu_val_lbl.pack()

        ram_cell = ctk.CTkFrame(meters, fg_color="transparent")
        ram_cell.grid(row=0, column=1, sticky="n")
        self.ram_ring = CircleMeter(ram_cell, size=104, thickness=10)
        self.ram_ring.pack()
        ctk.CTkLabel(ram_cell, text="RAM Usage", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(pady=(4, 0))
        self.ram_val_lbl = ctk.CTkLabel(ram_cell, text="0.0 / 0.0 GB",
                                        font=(FONT, 13, "bold"), text_color=TEXT_WHITE)
        self.ram_val_lbl.pack()

        # ---------- storage: one ring per drive ----------
        ctk.CTkLabel(self, text="Storage (all drives)", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(anchor="w", padx=20, pady=(12, 2))
        self.disk_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.disk_frame.pack(fill="x", padx=14, pady=(0, 4))
        self.disk_frame.grid_columnconfigure((0, 1), weight=1, uniform="d")
        self.disk_widgets = {}
        self._drive_key = None

        # ---------- processes ----------
        ctk.CTkLabel(self, text="Running Processes", font=(FONT, 12),
                     text_color=TEXT_GREY).pack(anchor="w", padx=20, pady=(10, 0))
        proc_frame = ctk.CTkFrame(self, fg_color="transparent")
        proc_frame.pack(fill="x", padx=20, pady=(5, 15))
        self.proc_rows = []
        for _ in range(4):
            row = ctk.CTkFrame(proc_frame, fg_color="transparent")
            row.pack(fill="x", pady=2)
            name_lbl = ctk.CTkLabel(row, text="", font=(FONT, 12), text_color=TEXT_WHITE)
            name_lbl.pack(side="left")
            mem_lbl = ctk.CTkLabel(row, text="", font=(FONT, 12), text_color=TEXT_GREY)
            mem_lbl.pack(side="right")
            self.proc_rows.append((name_lbl, mem_lbl))

        # ---------- background worker (keeps the UI fast) ----------
        self.running = True
        self._data = None
        self._seen = 0
        self._after_id = None
        self._stop = threading.Event()
        threading.Thread(target=self._worker, daemon=True).start()
        self._after_id = self.after(700, self._poll)

    # ======================= background thread =======================
    @staticmethod
    def _list_drives():
        drives = []
        try:
            for p in psutil.disk_partitions(all=False):
                if "cdrom" in p.opts.lower() or not p.fstype:
                    continue
                if p.mountpoint not in drives:
                    drives.append(p.mountpoint)
        except Exception as e:
            print("[SystemOverview] drive list error:", e)
        return sorted(drives)

    @staticmethod
    def _top_procs():
        totals = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                name = p.info["name"]
                mi = p.info["memory_info"]
                if name and mi:
                    totals[name] = totals.get(name, 0) + mi.rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return sorted(totals.items(), key=lambda x: x[1], reverse=True)[:4]

    def _worker(self):
        psutil.cpu_percent(interval=None)          # prime CPU counter
        ver, procs, drives = 0, [], []
        last_drv = last_proc = 0.0
        while not self._stop.wait(0.6 if ver == 0 else 2.0):
            try:
                now = time.monotonic()
                cpu = psutil.cpu_percent(interval=None)
                vm = psutil.virtual_memory()

                if not drives or now - last_drv > 15:
                    drives, last_drv = self._list_drives(), now
                disks = []
                for mp in drives:
                    try:
                        u = psutil.disk_usage(mp)
                        disks.append((mp.rstrip("\\/") or mp, u.percent,
                                      u.free / GB, u.total / GB))
                    except Exception:
                        continue

                if not procs or now - last_proc > 6:
                    procs, last_proc = self._top_procs(), now

                ver += 1
                self._data = {"ver": ver, "cpu": cpu, "ram_pct": vm.percent,
                              "ram_used": vm.used / GB, "ram_total": vm.total / GB,
                              "disks": disks, "procs": procs}
            except Exception as e:
                print("[SystemOverview] worker error:", e)

    # ======================= UI thread =======================
    def _poll(self):
        if not self.running:
            return
        try:
            d = self._data
            if d and d["ver"] != self._seen:
                self._seen = d["ver"]
                self._apply(d)
        except Exception:
            traceback.print_exc()
        if self.running:
            self._after_id = self.after(1000, self._poll)

    def _apply(self, d):
        cpu = d["cpu"]
        self.cpu_ring.set(cpu, _load_color(cpu, ACCENT_BLUE))
        self.cpu_val_lbl.configure(text=f"{cpu:.1f}%")

        self.ram_ring.set(d["ram_pct"], _load_color(d["ram_pct"], PURPLE))
        self.ram_val_lbl.configure(text=f"{d['ram_used']:.1f} / {d['ram_total']:.1f} GB")

        key = tuple(x[0] for x in d["disks"])
        if key != self._drive_key:                 # rebuild ONLY if drives changed
            self._build_disks(key)
        for label, pct, free, total in d["disks"]:
            w = self.disk_widgets.get(label)
            if not w:
                continue
            ring, free_lbl, total_lbl = w
            ring.set(pct, _load_color(pct, GREEN), label)
            free_lbl.configure(text=f"{free:.0f} GB free")
            total_lbl.configure(text=f"of {total:.0f} GB")

        for i, (name_lbl, mem_lbl) in enumerate(self.proc_rows):
            if i < len(d["procs"]):
                name, mem = d["procs"][i]
                name_lbl.configure(text=name[:18])
                mem_lbl.configure(text=f"{mem / (1024 ** 2):.0f} MB")

    def _build_disks(self, labels):
        for w in self.disk_frame.winfo_children():
            w.destroy()
        self.disk_widgets.clear()
        self._drive_key = labels
        for i, label in enumerate(labels):
            cell = ctk.CTkFrame(self.disk_frame, fg_color="transparent")
            cell.grid(row=i // 2, column=i % 2, padx=4, pady=6, sticky="n")
            ring = CircleMeter(cell, size=78, thickness=8)
            ring.pack()
            free_lbl = ctk.CTkLabel(cell, text="", font=(FONT, 12, "bold"),
                                    text_color=TEXT_WHITE)
            free_lbl.pack(pady=(3, 0))
            total_lbl = ctk.CTkLabel(cell, text="", font=(FONT, 10),
                                     text_color=TEXT_GREY)
            total_lbl.pack()
            self.disk_widgets[label] = (ring, free_lbl, total_lbl)

    def destroy(self):
        self.running = False
        self._stop.set()
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        super().destroy()


class QuickToolsPanel(ctk.CTkFrame):
    def __init__(self, master, on_screenshot, on_voice, on_calc, on_notepad, **kwargs):
        super().__init__(master, fg_color=PANEL_DARK, corner_radius=15, **kwargs)
        ctk.CTkLabel(self, text="Quick Tools", font=(FONT, 14, "bold"),
                     text_color=TEXT_WHITE).pack(anchor="w", padx=20, pady=(15, 10))
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=(0, 15))
        grid.grid_columnconfigure((0, 1, 2, 3), weight=1)
        tools = [
            ("Screenshot", on_screenshot, "#3b6cf6"),
            ("Voice", on_voice, "#9b59b6"),
            ("Calculator", on_calc, "#f39c12"),
            ("Notepad", on_notepad, "#2ecc8f"),
        ]
        for i, (label, cmd, color) in enumerate(tools):
            ctk.CTkButton(grid, text=label, height=45, corner_radius=10,
                          fg_color=TRACK, hover_color=color,
                          font=(FONT, 13, "bold"),
                          command=_safe(cmd, label)).grid(
                row=0, column=i, padx=5, sticky="ew")


class HeroHeader(ctk.CTkFrame):
    def __init__(self, master, on_mode_change=None, **kwargs):
        super().__init__(master, fg_color=ACCENT_BLUE, corner_radius=15,
                         height=80, **kwargs)
        self.pack_propagate(False)
        title_frame = ctk.CTkFrame(self, fg_color="transparent")
        title_frame.pack(side="left", padx=20, pady=10)
        ctk.CTkLabel(title_frame, text="NEXUS AI", font=(FONT, 22, "bold"),
                     text_color="white").pack(anchor="w")
        ctk.CTkLabel(title_frame, text="Your Intelligent Desktop Companion",
                     font=(FONT, 11), text_color="#d0e0ff").pack(anchor="w")
        self.mode_var = ctk.StringVar(value="Auto")
        self.mode_menu = ctk.CTkSegmentedButton(
            self, values=["Auto", "Online", "Offline"],
            variable=self.mode_var, command=_safe_mode(on_mode_change),
            selected_color="#1e4ac2", selected_hover_color="#153a99",
            fg_color=ACCENT_HOVER, text_color="white")
        self.mode_menu.pack(side="right", padx=20)


def _safe_mode(fn):
    def run(value):
        if fn is None:
            return
        try:
            fn(value)
        except (Exception, SystemExit):
            traceback.print_exc()
    return run