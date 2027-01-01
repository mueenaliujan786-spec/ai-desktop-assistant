import threading
import time
import psutil
import customtkinter as ctk
from theme import *

class SystemOverviewPanel(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, fg_color=PANEL_DARK, corner_radius=15, **kwargs)
        
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(15, 10))
        ctk.CTkLabel(header, text="System Overview", font=(FONT, 16, "bold"), text_color=TEXT_WHITE).pack(side="left")
        ctk.CTkLabel(header, text="● Live", font=(FONT, 11), text_color=GREEN).pack(side="right")

        # --- CPU Graph ---
        ctk.CTkLabel(self, text="CPU Usage", font=(FONT, 12), text_color=TEXT_GREY).pack(anchor="w", padx=20, pady=(10, 0))
        self.cpu_val_lbl = ctk.CTkLabel(self, text="0%", font=(FONT, 24, "bold"), text_color=TEXT_WHITE)
        self.cpu_val_lbl.pack(anchor="w", padx=20, pady=(0, 5))
        self.cpu_canvas = ctk.CTkCanvas(self, height=40, bg=PANEL_DARK, highlightthickness=0)
        self.cpu_canvas.pack(fill="x", padx=20, pady=(0, 15))
        self.cpu_line = self.cpu_canvas.create_line(0, 40, 0, 40, fill=ACCENT_BLUE, width=2, smooth=True)

        # --- RAM Bar ---
        ctk.CTkLabel(self, text="RAM Usage", font=(FONT, 12), text_color=TEXT_GREY).pack(anchor="w", padx=20)
        self.ram_val_lbl = ctk.CTkLabel(self, text="0 GB / 0 GB", font=(FONT, 14, "bold"), text_color=TEXT_WHITE)
        self.ram_val_lbl.pack(anchor="w", padx=20)
        self.ram_bar = ctk.CTkProgressBar(self, height=8, progress_color=PURPLE, fg_color="#232842")
        self.ram_bar.pack(fill="x", padx=20, pady=(5, 15))
        self.ram_bar.set(0)

        # --- Network Graph ---
        ctk.CTkLabel(self, text="Network Speed", font=(FONT, 12), text_color=TEXT_GREY).pack(anchor="w", padx=20)
        self.net_val_lbl = ctk.CTkLabel(self, text="0.0 Mbps", font=(FONT, 14, "bold"), text_color=TEXT_WHITE)
        self.net_val_lbl.pack(anchor="w", padx=20)
        self.net_canvas = ctk.CTkCanvas(self, height=40, bg=PANEL_DARK, highlightthickness=0)
        self.net_canvas.pack(fill="x", padx=20, pady=(5, 15))
        self.net_line = self.net_canvas.create_line(0, 40, 0, 40, fill=ORANGE, width=2, smooth=True)

        # --- Processes ---
        ctk.CTkLabel(self, text="Running Processes", font=(FONT, 12), text_color=TEXT_GREY).pack(anchor="w", padx=20, pady=(5, 0))
        self.proc_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.proc_frame.pack(fill="x", padx=20, pady=(5, 15))
        
        self.proc_rows = []
        for _ in range(4):
            row = ctk.CTkFrame(self.proc_frame, fg_color="transparent")
            row.pack(fill="x", pady=2)
            name_lbl = ctk.CTkLabel(row, text="", font=(FONT, 12), text_color=TEXT_WHITE)
            name_lbl.pack(side="left")
            mem_lbl = ctk.CTkLabel(row, text="", font=(FONT, 12), text_color=TEXT_GREY)
            mem_lbl.pack(side="right")
            self.proc_rows.append((name_lbl, mem_lbl))

        self.running = True
        self.cpu_history = [40] * 20
        self.net_history = [40] * 20
        self.net_avg = 0.5
        
        self.last_net = psutil.net_io_counters()
        self.last_net_time = time.time()
        psutil.cpu_percent(interval=None) 
        
        self.after(1000, self.update_stats)

    def update_stats(self):
        if not self.running: return
        
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory()
            ram_used = ram.used / (1024**3)
            ram_total = ram.total / (1024**3)
            
            now = time.time()
            net = psutil.net_io_counters()
            dt = max(0.1, now - self.last_net_time)
            raw_mbps = max(0.0, ((net.bytes_recv - self.last_net.bytes_recv) * 8 / 1_000_000) / dt)
            
            # Smooth network speed over 3 readings
            self.net_avg = (self.net_avg * 2 + raw_mbps) / 3
            
            self.last_net = net
            self.last_net_time = now

            self.cpu_val_lbl.configure(text=f"{cpu:.1f}%")
            self.ram_val_lbl.configure(text=f"{ram_used:.1f} / {ram_total:.1f} GB")
            self.ram_bar.set(ram.percent / 100.0)
            self.net_val_lbl.configure(text=f"{self.net_avg:.1f} Mbps")

            self.cpu_history.pop(0); self.cpu_history.append(cpu)
            
            max_net = max(1.0, max(self.net_history), self.net_avg)
            self.net_history.pop(0); self.net_history.append((self.net_avg / max_net) * 40)

            w = self.cpu_canvas.winfo_width()
            if w > 10:
                cpu_pts, net_pts = [], []
                for i in range(20):
                    x = (w / 19) * i
                    cpu_pts.extend([x, 40 - (self.cpu_history[i] / 100 * 40)])
                    net_pts.extend([x, 40 - self.net_history[i]])
                self.cpu_canvas.coords(self.cpu_line, *cpu_pts)
                self.net_canvas.coords(self.net_line, *net_pts)

            if int(time.time()) % 3 == 0:
                procs = {}
                for p in psutil.process_iter(['name', 'memory_info']):
                    try:
                        name = p.info['name']
                        if not name: continue
                        mem = p.info['memory_info'].rss if p.info['memory_info'] else 0
                        procs[name] = procs.get(name, 0) + mem
                    except (psutil.NoSuchProcess, psutil.AccessDenied): continue
                
                top_procs = sorted(procs.items(), key=lambda x: x[1], reverse=True)[:4]
                for i, (name, mem) in enumerate(top_procs):
                    self.proc_rows[i][0].configure(text=name[:15])
                    self.proc_rows[i][1].configure(text=f"{mem / (1024**2):.0f} MB")

        except Exception: pass
        if self.running: self.after(1000, self.update_stats)

    def destroy(self):
        self.running = False
        super().destroy()

class QuickToolsPanel(ctk.CTkFrame):
    def __init__(self, master, on_screenshot, on_voice, on_calc, on_notepad, **kwargs):
        super().__init__(master, fg_color=PANEL_DARK, corner_radius=15, **kwargs)
        ctk.CTkLabel(self, text="Quick Tools", font=(FONT, 14, "bold"), text_color=TEXT_WHITE).pack(anchor="w", padx=20, pady=(15, 10))
        
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=(0, 15))
        grid.grid_columnconfigure((0,1,2,3), weight=1)

        tools = [
            ("Screenshot", on_screenshot, "#3b6cf6"),
            ("Voice", on_voice, "#9b59b6"),
            ("Calculator", on_calc, "#f39c12"),
            ("Notepad", on_notepad, "#2ecc8f")
        ]
        
        for i, (label, cmd, color) in enumerate(tools):
            ctk.CTkButton(grid, text=label, height=45, corner_radius=10, fg_color="#232842", hover_color=color, font=(FONT, 13, "bold"), command=cmd).grid(row=0, column=i, padx=5, sticky="ew")

class HeroHeader(ctk.CTkFrame):
    def __init__(self, master, on_mode_change, **kwargs):
        super().__init__(master, fg_color=ACCENT_BLUE, corner_radius=15, height=80, **kwargs)
        self.pack_propagate(False)
        
        title_frame = ctk.CTkFrame(self, fg_color="transparent")
        title_frame.pack(side="left", padx=20, pady=10)
        ctk.CTkLabel(title_frame, text="NEXUS AI", font=(FONT, 22, "bold"), text_color="white").pack(anchor="w")
        ctk.CTkLabel(title_frame, text="Your Intelligent Desktop Companion", font=(FONT, 11), text_color="#d0e0ff").pack(anchor="w")

        self.mode_var = ctk.StringVar(value="Auto")
        self.mode_menu = ctk.CTkSegmentedButton(
            self, values=["Auto", "Online", "Offline"], 
            variable=self.mode_var, command=on_mode_change,
            selected_color="#1e4ac2", selected_hover_color="#153a99", 
            fg_color=ACCENT_HOVER, text_color="white"
        )
        self.mode_menu.pack(side="right", padx=20)