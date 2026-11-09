"""Small Windows/Tk frontend for the existing BigRun acquisition layer."""
import asyncio
from collections import deque
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

from .connector import PreviewConnector, discover

PHASES = {
    "idle": "未连接", "scan": "扫描中", "connect_gatt": "连接蓝牙",
    "initialize": "订阅与初始化", "receiving": "正在接收",
    "waiting_for_data": "等待新数据", "disconnected": "连接已断开",
    "retry_wait": "等待重连", "failed": "连接已停止", "stopped": "已手动断开",
    "wait_advertisement": "等待胸带重新广播",
    "wait_release": "等待 Windows 释放旧连接",
}
INSTANCE_NAME = "Local\\SRP.BigRunConnector"
TITLE = "BigRun Connector"


def data_root():
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[4] / "agent/local/artifacts/bigrun-preflight"
    folder = Path(sys.executable).parent
    if folder.parts[-3:] == ("human", "deliverables", "bigrun-connector"):
        project = folder.parents[2]
        if (project / "agent/runtime/bigrun-trace.ps1").is_file():
            return project / "agent/local/artifacts/bigrun-preflight"
    return Path(os.environ["LOCALAPPDATA"]) / "SRP/BigRun"


@contextmanager
def single_instance():
    if sys.platform != "win32":
        yield True
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexW(None, False, INSTANCE_NAME)
    already_exists = ctypes.get_last_error() == 183
    if not handle:
        raise ctypes.WinError()
    try:
        yield not already_exists
    finally:
        kernel.CloseHandle(handle)


def device_row(entry):
    source = "BLE广播" if entry.advertising else "Windows记录"
    if entry.connected is True:
        system = "系统已连接"
    elif entry.paired:
        system = "已配对 / 未连接"
    elif entry.connected is False:
        system = "系统未连接"
    else:
        system = "未查询"
    return (entry.device.name or "未命名协议候选", entry.device.address, source,
            system, entry.rssi if entry.rssi is not None else "--")


def preview_geometry(width=1080, height=780):
    """Respect the current primary flag; use a secondary screen when present."""
    if sys.platform != "win32":
        return f"{width}x{height}"

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    monitors = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    @callback_type
    def collect(handle, dc, rect, data):
        info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
        if not ctypes.windll.user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            raise ctypes.WinError()
        r = info.rcWork
        monitors.append((bool(info.dwFlags & 1), r.left, r.top, r.right, r.bottom))
        return True

    if not ctypes.windll.user32.EnumDisplayMonitors(None, None, collect, 0):
        raise ctypes.WinError()
    primary, left, top, right, bottom = next((m for m in monitors if not m[0]), monitors[0])
    width, height = min(width, right - left - 40), min(height, bottom - top - 40)
    return f"{width}x{height}{left + (right - left - width) // 2:+d}{top + (bottom - top - height) // 2:+d}"


class ConnectorApp:
    def __init__(self, root):
        self.root = root
        root.title(TITLE)
        if getattr(sys, "frozen", False):
            root.iconbitmap(str(Path(sys._MEIPASS) / "bigrun.ico"))
        root.geometry(preview_geometry())
        root.minsize(740, 570)
        root.configure(bg="#f2f5f6")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10))
        style.configure("TFrame", background="#f2f5f6")
        style.configure("TLabel", background="#f2f5f6", foreground="#263238")
        style.configure("TButton", padding=(14, 7), background="#e0eae7", foreground="#23483f",
                        borderwidth=0, focusthickness=1)
        style.map("TButton", background=[("disabled", "#edf0ef"), ("active", "#cde1db")],
                  foreground=[("disabled", "#76837e")])
        style.configure("TCheckbutton", background="#f2f5f6")
        style.configure("Primary.TButton", background="#147568", foreground="white", borderwidth=0)
        style.map("Primary.TButton", background=[("disabled", "#d6dfdd"), ("active", "#0c6055")],
                  foreground=[("disabled", "#566966")])
        style.configure("TNotebook", borderwidth=0, background="#f2f5f6")
        style.configure("TNotebook.Tab", padding=(18, 6), borderwidth=0, background="#e6ecea")
        style.map("TNotebook.Tab", background=[("selected", "#ffffff")],
                  foreground=[("selected", "#116b61")])
        style.configure("Treeview", rowheight=28, fieldbackground="white", borderwidth=0)
        style.configure("Treeview.Heading", padding=(8, 6), background="#eaf0ed",
                        foreground="#415952", relief="flat", borderwidth=0)
        style.map("Treeview", background=[("selected", "#d3eae5")], foreground=[("selected", "#152d28")])
        self.events = queue.Queue()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.connector = PreviewConnector(data_root(), self.events.put)
        self.future = None
        self.busy = False
        self.closing = False
        self.devices = {}
        self.archive = None
        self.messages = deque(maxlen=35)
        self.reconnect = tk.BooleanVar(value=True)
        self.td = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="未连接")
        self.detail = tk.StringVar(value="")
        self.hr = tk.StringVar(value="--")
        self.duration = tk.StringVar(value="00:00")
        self.age = tk.StringVar(value="--")
        self.archive_text = tk.StringVar(value="尚无采集记录")
        self.last_curves = {}
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def _build(self):
        r = self.root
        r.geometry(preview_geometry(640, 480))
        r.minsize(540, 385)
        r.configure(bg="white")
        style = ttk.Style(r)
        for cls in ("TFrame", "TLabel", "TCheckbutton", "TNotebook"):
            style.configure(cls, background="white", foreground="#303030")
        style.configure("TButton", background="#eeeeee", foreground="#303030")
        style.map("TButton", background=[("active", "#dddddd")])
        style.configure("Primary.TButton", background="#383838", foreground="white")
        style.map("Primary.TButton", background=[("disabled", "#dddddd"), ("active", "#505050")])
        style.configure("TNotebook.Tab", background="#eeeeee", padding=(9, 3),
                        font=("Microsoft YaHei UI", 9))
        style.map("TNotebook.Tab", background=[("selected", "white")],
                  foreground=[("selected", "#202020")],
                  padding=[("selected", (20, 7))],
                  expand=[("selected", (1, 3, 1, 0))],
                  font=[("selected", ("Microsoft YaHei UI", 11, "bold"))])
        top = ttk.Frame(r, padding=(12,10))
        top.pack(fill="x")
        self.pick = ttk.Combobox(top, state="readonly", width=19)
        self.pick.pack(side="left")
        self.pick.bind("<<ComboboxSelected>>", lambda e: self.buttons())
        self.scan_button = ttk.Button(top, text="刷新", command=self.scan)
        self.scan_button.pack(side="left", padx=5)
        self.status_label = ttk.Label(top, textvariable=self.status)
        self.status_label.pack(side="left")
        self.action = ttk.Button(top, style="Primary.TButton", command=lambda: self.stop() if self.busy else self.connect())
        self.action.pack(side="right")
        foot = ttk.Frame(r, padding=(12,5))
        foot.pack(side="bottom", fill="x")
        ttk.Label(foot,text="本段").pack(side="left")
        ttk.Label(foot,textvariable=self.duration).pack(side="left",padx=6)
        ttk.Button(foot,text="设置",command=lambda:self.views.select(2)).pack(side="right")
        ttk.Button(foot,text="数据目录",command=self.open_data).pack(side="right",padx=4)
        self.views = ttk.Notebook(r)
        self.views.pack(fill="both", expand=True,padx=10)
        mon, hist, cfg = [ttk.Frame(self.views,padding=6) for _ in range(3)]
        for tab,name in zip((mon,hist,cfg),("监测","日志","设置")):
            self.views.add(tab,text=name)
        metrics=ttk.Frame(mon)
        metrics.pack(fill="x",pady=(4,10))
        self.values={}
        for i,(key,title) in enumerate((("hr","心率 · bpm"),("rr","RR · 原值"),("ecg","ECG · 原值"),("acc","ACC Z · 原值"))):
            metrics.columnconfigure(i,weight=1,uniform="metric")
            v=self.hr if key=="hr" else tk.StringVar(value="--")
            self.values[key]=v
            ttk.Label(metrics,text=title).grid(row=0,column=i,sticky="w")
            ttk.Label(metrics,textvariable=v,font=("Consolas",19,"bold")).grid(row=1,column=i,sticky="w")
        self.canvas=tk.Canvas(mon,bg="white",highlightthickness=1,highlightbackground="#d5d5d5")
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>",lambda e:self.draw_curves(self.last_curves))
        self.archive_button=ttk.Button(hist,text="打开本段记录",command=self.open_archive)
        self.archive_button.pack(side="bottom",anchor="e")
        self.log=tk.Text(hist,wrap="word",state="disabled",relief="flat",font=("Microsoft YaHei UI",10))
        bar=ttk.Scrollbar(hist,command=self.log.yview)
        bar.pack(side="right",fill="y")
        self.log.configure(yscrollcommand=bar.set)
        self.log.pack(fill="both",expand=True)
        self.retry_check=ttk.Checkbutton(cfg,text="自动重连（最多 5 次）",variable=self.reconnect)
        self.td_check=ttk.Checkbutton(cfg,text="转发到 TD · UDP 5005",variable=self.td)
        for w in (self.retry_check,self.td_check): w.pack(anchor="w",pady=8)
        self.counts=tk.StringVar(value="HR 0    RR 0    ECG 0    ACC 0")
        ttk.Label(cfg,textvariable=self.counts).pack(anchor="w",pady=8)
        self.buttons()

    def buttons(self):
        self.scan_button.configure(state="disabled" if self.busy else "normal")
        self.pick.configure(state="disabled" if self.busy else "readonly")
        self.action.configure(text=("取消" if self.busy and not self.archive else "断开") if self.busy else "连接",
                              state="normal" if self.busy or self.pick.current()>=0 else "disabled")
        for w in (self.retry_check,self.td_check): w.configure(state="disabled" if self.busy else "normal")
        self.archive_button.configure(state="normal" if self.archive else "disabled")

    def submit(self, operation):
        self.busy = True
        self.buttons()

        async def work():
            try:
                await operation
            except asyncio.CancelledError:
                self.events.put(dict(type="state", phase="stopped"))
            except Exception as error:
                self.events.put(dict(type="state", phase="failed", error=f"{type(error).__name__}: {error}"))
            finally:
                self.events.put(dict(type="finished"))

        self.future = asyncio.run_coroutine_threadsafe(work(), self.loop)

    def scan(self):
        async def scan_devices():
            self.events.put(dict(type="state", phase="scan"))
            devices = await discover()
            self.events.put(dict(type="devices", devices=devices))

        self.submit(scan_devices())

    def connect(self):
        selected = self.pick.current()
        if selected < 0 or self.busy:
            return
        self.clear_live()
        entry = list(self.devices.values())[selected]
        self.submit(self.connector.run(entry.device, discovery=entry, td=self.td.get(), reconnect=self.reconnect.get()))

    def stop(self):
        if self.future and self.busy:
            self.detail.set("正在断开并关闭本段记录")
            self.future.cancel()

    def clear_live(self, reset=True):
        self.hr.set("--")
        self.age.set("--")
        if reset:
            self.duration.set("00:00")
        for value in self.values.values(): value.set("--")
        if reset: self.counts.set("HR 0    RR 0    ECG 0    ACC 0")
        self.draw_curves({})

    def draw_curves(self, curves):
        self.last_curves = curves
        self.canvas.delete("all")
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width < 30 or height < 54:
            return
        for x in range(12, width, 48):
            self.canvas.create_line(x, 4, x, height-4, fill="#eeeeee")
        for index, (kind, title, color) in enumerate((("ecg", "ECG raw", "#303030"), ("acc", "ACC Z raw", "#808080"))):
            top, bottom = index * height / 2 + 22, (index + 1) * height / 2 - 8
            self.canvas.create_text(8, top - 12, text=title, anchor="w", fill="#526164", font=("Segoe UI", 9))
            self.canvas.create_line(8, bottom, width - 8, bottom, fill="#e1e8e9")
            values = curves.get(kind, [])
            if len(values) < 2:
                continue
            low, high = min(values), max(values)
            span = high - low or 1
            points = [coordinate for i, value in enumerate(values)
                      for coordinate in (8 + i * (width - 16) / (len(values) - 1), bottom - (value - low) / span * (bottom - top))]
            self.canvas.create_line(*points, fill=color, width=1.4)

    def add_message(self, text):
        self.messages.append(time.strftime("%H:%M:%S ") + text)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", "\n".join(self.messages))
        self.log.see("end")
        self.log.configure(state="disabled")

    def poll(self):
        while not self.events.empty():
            event = self.events.get_nowait()
            kind = event["type"]
            if kind == "finished":
                self.busy = False
                self.buttons()
            elif kind == "devices":
                self.devices = {entry.device.address: entry for entry in event["devices"]}
                self.pick["values"] = [f"{device_row(e)[0]} · {e.device.address[-5:]} · {device_row(e)[2]}" for e in self.devices.values()]
                self.pick.set("")
                if len(self.devices)==1: self.pick.current(0)
                self.status.set(f"发现 {len(self.devices)} 台胸带")
                self.detail.set("")
                self.add_message(self.status.get())
            elif kind == "segment":
                self.clear_live()
                self.archive = Path(event["archive"])
                self.buttons()
                self.archive_text.set("记录：" + self.archive.name[:16])
                self.add_message("已建记录，尚未确认收数：" + self.archive.name[:16])
            elif kind == "first_packet":
                self.add_message("收到首个数据包：" + event["kind"].upper())
            elif kind == "state":
                phase = event["phase"]
                self.status.set(PHASES[phase] + (f" {event['attempt']}/5" if event.get("attempt") else ""))
                self.detail.set(event.get("error", ""))
                self.status_label.configure(foreground="#525252" if phase in {"failed", "retry_wait", "disconnected"} else "#263238")
                self.add_message(self.status.get() + (" · " + event["error"] if event.get("error") else ""))
                if phase in {"stopped", "failed", "disconnected", "retry_wait"}:
                    self.clear_live(reset=False)
            elif kind == "telemetry":
                self.status.set(PHASES[event["phase"]])
                self.status_label.configure(foreground="#303030" if event["phase"] == "receiving" else "#666666")
                self.detail.set("TD 输出已启用 · UDP 5005" if self.td.get() else "TD 输出已关闭")
                hr = event["heart_rate_bpm"]
                self.hr.set(f"{hr:.1f}" if hr is not None else "--")
                seconds = int(event["elapsed_s"])
                self.duration.set(f"{seconds // 60:02}:{seconds % 60:02}")
                self.age.set(f"{event['data_age_s']:.1f}" if event["data_age_s"] is not None else "--")
                for channel in ("rr","ecg","acc"):
                    val=event["latest"].get(channel)
                    if channel=="acc" and val is not None: val=val[2]
                    self.values[channel].set(str(val) if val is not None else "--")
                self.counts.set("    ".join(f"{k.upper()} {event['packet_counts'].get(k,0)}" for k in self.values))
                self.draw_curves(event["curves"] if event["phase"] == "receiving" else {})
        if self.closing and not self.busy:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.root.destroy()
            return
        self.root.after(100, self.poll)

    def open_archive(self):
        if self.archive:
            os.startfile(self.archive)

    def open_data(self):
        folder = self.connector.root
        folder.mkdir(exist_ok=True, parents=True)
        os.startfile(folder)

    def close(self):
        self.closing = True
        self.stop()


def main():
    with single_instance() as acquired:
        if not acquired:
            user = ctypes.windll.user32
            user.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
            user.FindWindowW.restype = wintypes.HWND
            user.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
            user.SetForegroundWindow.argtypes = (wintypes.HWND,)
            window = user.FindWindowW(None, TITLE)
            if window:
                user.ShowWindow(window, 9)
                user.SetForegroundWindow(window)
            return
        root = tk.Tk()
        ConnectorApp(root)
        root.mainloop()
