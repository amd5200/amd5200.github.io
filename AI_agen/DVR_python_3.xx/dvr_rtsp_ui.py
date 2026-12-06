import sys
import os
import math
import json
import threading
import queue
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk
from pathlib import Path
import cv2

# 在匯入 cv2 前設定 FFmpeg RTSP 傳輸預設為 TCP（比較穩定）
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

# YOLOv8（離線，優先使用本地 models/ 內的 .pt 模型）
try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
except Exception:
    YOLO_AVAILABLE = False

# 文字轉語音
try:
    import pyttsx3
    TTS_AVAILABLE = True
except Exception:
    TTS_AVAILABLE = False

# PyInstaller --onefile 會將檔案解壓到暫存 _MEIxxxx，需改用 exe 所在目錄
if getattr(sys, "frozen", False):
    BASE = Path(sys.executable).resolve().parent
else:
    BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
SNAPSHOT_DIR = BASE / "snapshots"
MODEL_DIR = BASE / "models"

# Pillow 9+ 抗鋸齋常數已移至 Image.Resampling，這裡做相容處理
RESAMPLING = getattr(Image, "Resampling", Image)
LANCZOS = RESAMPLING.LANCZOS

# ════════════════════════════════════════════════════════════════════════
# 科幻黑色主題色碼
# ════════════════════════════════════════════════════════════════════════
COLOR_BG = "#0a0a0c"
COLOR_PANEL = "#121218"
COLOR_ACCENT = "#00ff41"
COLOR_ACCENT_DIM = "#006b1e"
COLOR_TEXT = "#00ff41"
COLOR_DANGER = "#ff0040"
COLOR_WARN = "#ffcc00"

DEFAULT_VOICE_MAP = {"car": "五掐", "person": "五郎"}


class ChannelCard:
    """單一通道的顯示卡片（多通道模式使用）"""

    def __init__(self, parent, channel, app):
        self.channel = channel
        self.app = app
        self.frame = tk.LabelFrame(
            parent, text=f"通道 {channel}",
            bg=COLOR_PANEL, fg=COLOR_ACCENT, font=("微軟正黑體", 10, "bold"),
            bd=1, relief=tk.SOLID, highlightbackground=COLOR_ACCENT_DIM,
            highlightcolor=COLOR_ACCENT, highlightthickness=1,
        )

        # ---- 控制按鈕列 ----
        ctrl = tk.Frame(self.frame, bg=COLOR_PANEL)
        ctrl.pack(fill=tk.X, padx=3, pady=2)

        self.btn_draw = tk.Button(
            ctrl, text="▣ 畫範圍",
            bg=COLOR_PANEL, fg=COLOR_ACCENT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_BG,
            command=lambda: app._toggle_draw_mode(channel),
            relief=tk.FLAT, padx=7, pady=1,
            font=("微軟正黑體", 9, "bold"),
        )
        self.btn_draw.pack(side=tk.LEFT, padx=1)

        self.btn_done = tk.Button(
            ctrl, text="完成範圍",
            bg=COLOR_PANEL, fg=COLOR_ACCENT_DIM,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_BG,
            command=lambda: app._finish_draw_mode(channel),
            relief=tk.FLAT, padx=7, pady=1,
            font=("微軟正黑體", 9, "bold"),
            state="disabled",
        )
        self.btn_done.pack(side=tk.LEFT, padx=1)

        self.btn_clear = tk.Button(
            ctrl, text="清範圍",
            bg=COLOR_PANEL, fg=COLOR_ACCENT,
            activebackground=COLOR_DANGER, activeforeground=COLOR_BG,
            command=lambda: app._clear_ranges(channel),
            relief=tk.FLAT, padx=7, pady=1,
            font=("微軟正黑體", 9, "bold"),
        )
        self.btn_clear.pack(side=tk.LEFT, padx=1)

        self.lbl_mode = tk.Label(
            ctrl, text="", bg=COLOR_PANEL, fg=COLOR_WARN,
            font=("微軟正黑體", 8),
        )
        self.lbl_mode.pack(side=tk.LEFT, padx=6)

        # ---- 影像畫布 ----
        self.canvas = tk.Canvas(
            self.frame, bg="black", width=320, height=240,
            highlightthickness=0, bd=0,
        )
        self.canvas.pack(padx=4, pady=4)

        self.status = tk.StringVar(value="未連線")
        lbl = tk.Label(
            self.frame, textvariable=self.status,
            fg=COLOR_ACCENT, bg=COLOR_BG, font=("微軟正黑體", 9),
        )
        lbl.pack(pady=2)

        self.photo = None
        self.current_frame = None
        self.canvas_image_id = None

        # AI 手動範圍
        self.ranges = []  # list of [nx1, ny1, nx2, ny2] normalized 0-1
        self.drawing = False
        self.drag_start = None
        self.temp_rect_id = None
        self.temp_rect_coords = None
        # 畫布映射參數（canvas -> frame normalized）
        self.canvas_offset_x = 0
        self.canvas_offset_y = 0
        self.canvas_scale_x = 1.0
        self.canvas_scale_y = 1.0

        self.canvas.bind("<Double-1>", lambda e: app._toggle_solo(channel))
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

    # ----- 滑鼀畫框 -----
    def _on_press(self, event):
        if self.app.draw_mode_channel != self.channel:
            return
        self.drawing = True
        self.drag_start = (event.x, event.y)
        self.temp_rect_coords = [event.x, event.y, event.x, event.y]
        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
        self.temp_rect_id = self.canvas.create_rectangle(
            *self.temp_rect_coords, outline=COLOR_ACCENT, width=2, tags="temp"
        )

    def _on_drag(self, event):
        if not self.drawing:
            return
        self.temp_rect_coords[2] = event.x
        self.temp_rect_coords[3] = event.y
        self.canvas.coords(self.temp_rect_id, *self.temp_rect_coords)

    def _on_release(self, event):
        if not self.drawing:
            return
        self.drawing = False
        x1, y1, x2, y2 = self.temp_rect_coords
        if abs(x2 - x1) < 5 or abs(y2 - y1) < 5:
            if self.temp_rect_id:
                self.canvas.delete(self.temp_rect_id)
                self.temp_rect_id = None
            return
        nx1, nx2 = sorted([x1, x2])
        ny1, ny2 = sorted([y1, y2])

        # canvas 座標 -> 影像座標 -> 正規化幀座標 (0-1)
        if self.current_frame is not None:
            fw, fh = self.current_frame.shape[1], self.current_frame.shape[0]
        else:
            fw, fh = 1, 1

        ix1 = (nx1 - self.canvas_offset_x) / max(self.canvas_scale_x, 1e-6)
        iy1 = (ny1 - self.canvas_offset_y) / max(self.canvas_scale_y, 1e-6)
        ix2 = (nx2 - self.canvas_offset_x) / max(self.canvas_scale_x, 1e-6)
        iy2 = (ny2 - self.canvas_offset_y) / max(self.canvas_scale_y, 1e-6)

        nfx1 = max(0.0, min(1.0, ix1 / fw))
        nfy1 = max(0.0, min(1.0, iy1 / fh))
        nfx2 = max(0.0, min(1.0, ix2 / fw))
        nfy2 = max(0.0, min(1.0, iy2 / fh))

        self.ranges.append([nfx1, nfy1, nfx2, nfy2])
        self.canvas.create_rectangle(
            nx1, ny1, nx2, ny2, outline="#00ff00", width=2, tags="range"
        )
        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
            self.temp_rect_id = None

    # ----- 顯示幀（疊上綠色範圍）-----
    def show_frame(self, frame):
        disp = frame.copy()
        fw, fh = disp.shape[1], disp.shape[0]
        for r in self.ranges:
            x1 = int(r[0] * fw)
            y1 = int(r[1] * fh)
            x2 = int(r[2] * fw)
            y2 = int(r[3] * fh)
            cv2.rectangle(disp, (x1, y1), (x2, y2), (0, 255, 0), 2)
            cv2.putText(disp, "AI", (x1 + 4, y1 + 20),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

        rgb = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)
        cw, ch_ = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 10 or ch_ < 10:
            cw, ch_ = 320, 240
        img.thumbnail((cw, ch_), LANCZOS)
        self.photo = ImageTk.PhotoImage(img)

        if self.canvas_image_id:
            self.canvas.delete(self.canvas_image_id)
        self.canvas_image_id = self.canvas.create_image(
            cw // 2, ch_ // 2, image=self.photo
        )
        self.current_frame = frame

        # 記錄映射，供畫框用
        self.canvas_offset_x = cw // 2 - img.width // 2
        self.canvas_offset_y = ch_ // 2 - img.height // 2
        self.canvas_scale_x = img.width / fw
        self.canvas_scale_y = img.height / fh

    def clear_ranges(self):
        self.ranges = []
        self.canvas.delete("range")

    def set_status(self, text):
        self.status.set(text)

    def set_mode_label(self, text, color=COLOR_WARN):
        self.lbl_mode.config(text=text, fg=color)

    def set_draw_ui(self, active: bool):
        if active:
            self.btn_draw.config(bg=COLOR_ACCENT, fg=COLOR_BG, relief=tk.SUNKEN)
            self.btn_done.config(state="normal", fg=COLOR_ACCENT)
            self.lbl_mode.config(text="畫框模式中", fg=COLOR_WARN)
        else:
            self.btn_draw.config(bg=COLOR_PANEL, fg=COLOR_ACCENT, relief=tk.FLAT)
            self.btn_done.config(state="disabled", fg=COLOR_ACCENT_DIM)
            self.lbl_mode.config(text="")


class DVRRTSPApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DVR RTSP 監視器 - 科幻黑 AI 版")
        self.root.geometry("1250x800")
        self.root.configure(bg=COLOR_BG)

        self.cfg = self._load_config()
        dvr = self.cfg.get("dvr", {})
        if "channels" in dvr:
            self.channels = dvr["channels"]
        elif "channel" in dvr:
            self.channels = [dvr["channel"]]
        else:
            self.channels = [1]

        self.caps = {}
        self.queues = {}
        self.threads = {}
        self.stop_event = threading.Event()
        self.cards = {}
        self.solo_channel = None
        self.solo_scale = 1.0
        self.solo_photo = None
        self.solo_offset_x = 0
        self.solo_offset_y = 0
        self.solo_drag_start = None

        # AI 狀態
        self.yolo_model = None
        self.yolo_lock = threading.Lock()
        self.ai_loading = False
        self.ai_ready = False

        # 手動畫框模式
        self.draw_mode_channel = None

        # 語音提示
        self.tts_engine = None
        self.tts_lock = threading.Lock()
        self.last_tts_time = {}
        self.voice_map = dict(self.cfg.get("ai_voice_map", DEFAULT_VOICE_MAP))

        # 自動拍照
        self.auto_snapshot = bool(self.cfg.get("ai_auto_snapshot", False))
        self.detection_classes = list(self.cfg.get("ai_detection_classes", ["car", "person"]))
        self.last_snapshot_time = {}

        # 效能/省電模式（高效能 vs 無人值守省電）
        self.power_save_mode = False
        self.target_fps = 30
        self.ai_skip_frames = 0          # 0=每幀跑 AI，4=每 5 幀跑 1 次
        self.frame_count = {ch: 0 for ch in self.channels}

        self._build_ui()
        self._apply_config_to_fields()
        self._poll_all_queues()

    # ---------- config ----------
    def _load_config(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            messagebox.showerror("錯誤", f"讀取 config.json 失敗：{e}")
            return {
                "dvr": {},
                "rtsp_url_template": "",
                "rtsp_transport": "tcp",
                "ai_enabled": False,
                "ai_conf": 0.5,
                "ai_model": "models/yolov8n.pt",
                "ai_detection_classes": ["car", "person"],
                "ai_auto_snapshot": False,
                "ai_voice_map": DEFAULT_VOICE_MAP,
            }

    def _save_config(self):
        dvr = self.cfg.setdefault("dvr", {})
        dvr["ip"] = self.var_ip.get().strip()
        dvr["port"] = int(self.var_port.get().strip() or 554)
        dvr["username"] = self.var_user.get().strip()
        dvr["password"] = self.var_pass.get().strip()
        ch_text = self.var_ch.get().strip()
        try:
            dvr["channels"] = [int(x.strip()) for x in ch_text.split(",") if x.strip()]
        except ValueError:
            dvr["channels"] = [1]
        dvr["stream"] = self.var_stream.get()
        self.cfg["rtsp_url_template"] = self.var_template.get().strip()
        self.cfg["rtsp_transport"] = self.var_transport.get()
        self.cfg["ai_enabled"] = bool(self.var_ai.get())
        self.cfg["ai_conf"] = float(self.var_ai_conf.get())
        self.cfg["ai_model"] = self.var_ai_model.get().strip()
        self.cfg["ai_detection_classes"] = [
            c.strip() for c in self.var_ai_classes.get().split(",") if c.strip()
        ]
        self.cfg["ai_auto_snapshot"] = bool(self.var_auto_snapshot.get())
        self.cfg["ai_voice_map"] = self.voice_map
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            self.status.set("config.json 已儲存")
        except Exception as e:
            messagebox.showerror("錯誤", f"寫入 config.json 失敗：{e}")

    def _apply_config_to_fields(self):
        dvr = self.cfg.get("dvr", {})
        self.var_ip.set(dvr.get("ip", ""))
        self.var_port.set(str(dvr.get("port", 554)))
        self.var_user.set(dvr.get("username", ""))
        self.var_pass.set(dvr.get("password", ""))
        self.var_ch.set(",".join(str(x) for x in dvr.get("channels", [1])))
        self.var_stream.set(dvr.get("stream", "main"))
        self.var_transport.set(self.cfg.get("rtsp_transport", "tcp"))
        self.var_template.set(self.cfg.get(
            "rtsp_url_template",
            "rtsp://{username}:{password}@{ip}:{port}/main_{channel_idx}",
        ))
        self.var_ai.set(bool(self.cfg.get("ai_enabled", False)))
        self.var_ai_conf.set(float(self.cfg.get("ai_conf", 0.5)))
        self.var_ai_model.set(self.cfg.get("ai_model", "models/yolov8n.pt"))
        self.var_ai_classes.set(",".join(self.cfg.get("ai_detection_classes", ["car", "person"])))
        self.var_auto_snapshot.set(bool(self.cfg.get("ai_auto_snapshot", False)))
        self.auto_snapshot = self.var_auto_snapshot.get()
        self.detection_classes = [
            c.strip() for c in self.cfg.get("ai_detection_classes", ["car", "person"]) if c.strip()
        ]
        self.voice_map = dict(self.cfg.get("ai_voice_map", DEFAULT_VOICE_MAP))

    # ---------- url ----------
    def _build_url(self, channel):
        dvr = self.cfg["dvr"]
        stream_idx = 0 if dvr.get("stream", "main") == "main" else 1
        channel_idx = channel - 1
        template = self.cfg.get(
            "rtsp_url_template",
            "rtsp://{username}:{password}@{ip}:{port}/main_{channel_idx}",
        )
        return template.format(
            username=dvr["username"],
            password=dvr["password"],
            ip=dvr["ip"],
            port=dvr["port"],
            channel=channel,
            channel_idx=channel_idx,
            stream_idx=stream_idx,
        )

    # ---------- ui ----------
    def _build_ui(self):
        self.var_ip = tk.StringVar()
        self.var_port = tk.StringVar()
        self.var_user = tk.StringVar()
        self.var_pass = tk.StringVar()
        self.var_ch = tk.StringVar()
        self.var_stream = tk.StringVar(value="main")
        self.var_transport = tk.StringVar(value="tcp")
        self.var_template = tk.StringVar()
        self.var_ai = tk.BooleanVar(value=False)
        self.var_ai_conf = tk.DoubleVar(value=0.5)
        self.var_ai_model = tk.StringVar(value="models/yolov8n.pt")
        self.var_ai_classes = tk.StringVar(value="car,person")
        self.var_auto_snapshot = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="未連線")

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background=COLOR_BG)
        style.configure("TLabel", background=COLOR_BG, foreground=COLOR_TEXT, font=("微軟正黑體", 9))
        style.configure("TLabelframe", background=COLOR_PANEL, foreground=COLOR_ACCENT,
                        bordercolor=COLOR_ACCENT_DIM, font=("微軟正黑體", 9, "bold"))
        style.configure("TLabelframe.Label", background=COLOR_PANEL, foreground=COLOR_ACCENT)
        style.configure("TButton", background=COLOR_PANEL, foreground=COLOR_ACCENT,
                        bordercolor=COLOR_ACCENT_DIM, font=("微軟正黑體", 9))
        style.configure("TCheckbutton", background=COLOR_BG, foreground=COLOR_TEXT,
                        font=("微軟正黑體", 9))
        style.configure("TCombobox", fieldbackground=COLOR_PANEL, background=COLOR_PANEL,
                        foreground=COLOR_TEXT)
        style.map("TButton", background=[("active", COLOR_ACCENT_DIM)])

        # 上方設定區
        frm_cfg = tk.LabelFrame(
            self.root, text="DVR 連線設定 (修改後請按儲存)",
            bg=COLOR_PANEL, fg=COLOR_ACCENT, font=("微軟正黑體", 10, "bold"),
            bd=1, relief=tk.SOLID, highlightbackground=COLOR_ACCENT_DIM,
            highlightcolor=COLOR_ACCENT, highlightthickness=1,
        )
        frm_cfg.pack(fill=tk.X, padx=8, pady=6)

        row1 = tk.Frame(frm_cfg, bg=COLOR_PANEL)
        row1.pack(fill=tk.X, padx=4, pady=2)
        fields = [
            ("IP", self.var_ip, 16),
            ("Port", self.var_port, 6),
            ("帳號", self.var_user, 16),
            ("密碼", self.var_pass, 16),
            ("通道(如 1,3,4)", self.var_ch, 16),
        ]
        for label, var, width in fields:
            f = tk.Frame(row1, bg=COLOR_PANEL)
            f.pack(side=tk.LEFT, padx=4)
            tk.Label(f, text=label, bg=COLOR_PANEL, fg=COLOR_TEXT,
                     font=("微軟正黑體", 9)).pack(side=tk.LEFT)
            show_char = "*" if label == "密碼" else ""
            ent = tk.Entry(f, textvariable=var, width=width, show=show_char,
                           bg=COLOR_PANEL, fg=COLOR_TEXT, insertbackground=COLOR_ACCENT)
            ent.pack(side=tk.LEFT, padx=2)

        row2 = tk.Frame(frm_cfg, bg=COLOR_PANEL)
        row2.pack(fill=tk.X, padx=4, pady=2)
        tk.Label(row2, text="碼流", bg=COLOR_PANEL, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT, padx=4)
        ttk.Combobox(row2, textvariable=self.var_stream, values=["main", "sub"],
                     width=8, state="readonly").pack(side=tk.LEFT, padx=4)
        tk.Label(row2, text="傳輸", bg=COLOR_PANEL, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT, padx=4)
        ttk.Combobox(row2, textvariable=self.var_transport, values=["tcp", "udp"],
                     width=6, state="readonly").pack(side=tk.LEFT, padx=4)
        tk.Label(row2, text="RTSP 範本", bg=COLOR_PANEL, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT, padx=4)
        ent_template = tk.Entry(row2, textvariable=self.var_template, width=50,
                                bg=COLOR_PANEL, fg=COLOR_TEXT, insertbackground=COLOR_ACCENT)
        ent_template.pack(side=tk.LEFT, padx=4, fill=tk.X, expand=True)

        row3 = tk.Frame(frm_cfg, bg=COLOR_PANEL)
        row3.pack(fill=tk.X, padx=4, pady=4)
        btn_kwargs = dict(bg=COLOR_PANEL, fg=COLOR_ACCENT,
                          activebackground=COLOR_ACCENT, activeforeground=COLOR_BG,
                          relief=tk.FLAT, padx=8, pady=2,
                          font=("微軟正黑體", 9, "bold"))
        tk.Button(row3, text="儲存設定", command=self._save_config, **btn_kwargs).pack(side=tk.LEFT, padx=4)
        tk.Button(row3, text="開始串流", command=self._start, **btn_kwargs).pack(side=tk.LEFT, padx=4)
        tk.Button(row3, text="停止串流", command=self._stop, **btn_kwargs).pack(side=tk.LEFT, padx=4)
        tk.Button(row3, text="擷取截圖", command=self._snapshot, **btn_kwargs).pack(side=tk.LEFT, padx=4)

        self.btn_power_save = tk.Button(
            row3, text="⚡ 省電模式：關閉",
            bg=COLOR_PANEL, fg=COLOR_WARN,
            command=self._toggle_power_save,
            relief=tk.FLAT, padx=8, pady=2,
            font=("微軟正黑體", 9, "bold"),
        )
        self.btn_power_save.pack(side=tk.LEFT, padx=4)

        # AI 控制區
        row4 = tk.Frame(frm_cfg, bg=COLOR_PANEL)
        row4.pack(fill=tk.X, padx=4, pady=2)
        self.chk_ai = tk.Checkbutton(
            row4, text="啟用 AI 物件辨識 (YOLOv8)", variable=self.var_ai,
            command=self._toggle_ai, bg=COLOR_PANEL, fg=COLOR_TEXT,
            selectcolor=COLOR_PANEL, activebackground=COLOR_PANEL,
            activeforeground=COLOR_ACCENT, font=("微軟正黑體", 9),
        )
        self.chk_ai.pack(side=tk.LEFT, padx=4)

        tk.Label(row4, text="置信度", bg=COLOR_PANEL, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT, padx=4)
        scale = ttk.Scale(row4, from_=0.1, to=0.9, variable=self.var_ai_conf,
                          orient=tk.HORIZONTAL, length=120)
        scale.pack(side=tk.LEFT, padx=4)
        self.lbl_ai_conf = tk.Label(row4, text=f"{self.var_ai_conf.get():.1f}",
                                    bg=COLOR_PANEL, fg=COLOR_ACCENT,
                                    font=("微軟正黑體", 9))
        self.lbl_ai_conf.pack(side=tk.LEFT, padx=2)
        scale.config(command=lambda v: self.lbl_ai_conf.config(text=f"{float(v):.1f}"))

        tk.Label(row4, text="模型", bg=COLOR_PANEL, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT, padx=4)
        tk.Entry(row4, textvariable=self.var_ai_model, width=20,
                 bg=COLOR_PANEL, fg=COLOR_TEXT, insertbackground=COLOR_ACCENT
                 ).pack(side=tk.LEFT, padx=4)

        tk.Label(row4, text="偵測類別", bg=COLOR_PANEL, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT, padx=(10, 2))
        tk.Entry(row4, textvariable=self.var_ai_classes, width=18,
                 bg=COLOR_PANEL, fg=COLOR_TEXT, insertbackground=COLOR_ACCENT
                 ).pack(side=tk.LEFT, padx=2)
        tk.Label(row4, text="(如 car,person,dog)", bg=COLOR_PANEL, fg="#55aa55",
                 font=("微軟正黑體", 8)).pack(side=tk.LEFT, padx=2)

        self.btn_auto_snap = tk.Button(
            row4, text="📸 開啟拍照功能",
            bg=COLOR_PANEL, fg=COLOR_ACCENT_DIM,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_BG,
            command=self._toggle_auto_snapshot,
            relief=tk.FLAT, padx=8, pady=2,
            font=("微軟正黑體", 9, "bold"),
        )
        self.btn_auto_snap.pack(side=tk.LEFT, padx=8)

        self.lbl_ai_status = tk.Label(row4, text="AI: 未載入", foreground="gray",
                                      bg=COLOR_PANEL, font=("微軟正黑體", 9))
        self.lbl_ai_status.pack(side=tk.LEFT, padx=8)
        tk.Label(row4, text="   提示：請將 yolov8n.pt 放入 models/ 資料夾，與 .exe 同目錄。",
                 foreground="#55aa55", bg=COLOR_PANEL,
                 font=("微軟正黑體", 8)).pack(side=tk.LEFT, padx=12)

        row5 = tk.Frame(frm_cfg, bg=COLOR_PANEL)
        row5.pack(fill=tk.X, padx=4, pady=2)
        tk.Label(row5, text="   操作：雙擊任一畫面可進入單通道放大模式，再雙擊返回。單通道下滑鼠滾輪縮放、左鍵拖曳移動。",
                 foreground="#55aa55", bg=COLOR_PANEL,
                 font=("微軟正黑體", 8)).pack(side=tk.LEFT, padx=4)

        # 中間影像區
        self.center = tk.Frame(self.root, bg=COLOR_BG)
        self.center.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        self._redraw_grid()

        # 下方狀態
        frm_status = tk.Frame(self.root, bg=COLOR_BG)
        frm_status.pack(fill=tk.X, padx=8, pady=4)
        tk.Label(frm_status, text="狀態：", bg=COLOR_BG, fg=COLOR_TEXT,
                 font=("微軟正黑體", 9)).pack(side=tk.LEFT)
        tk.Label(frm_status, textvariable=self.status, fg=COLOR_ACCENT,
                 font=("微軟正黑體", 9, "bold")).pack(side=tk.LEFT, padx=4)
        tk.Label(frm_status, text="   按 'q' 鍵或關閉視窗 離開", bg=COLOR_BG,
                 fg="#55aa55", font=("微軟正黑體", 8)).pack(side=tk.RIGHT)

        self.root.bind("<q>", lambda e: self._stop())
        self.root.bind("<Q>", lambda e: self._stop())
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- 紅繪格線 ----------
    def _redraw_grid(self):
        for widget in self.center.winfo_children():
            widget.destroy()
        self.cards = {}

        cols = 2
        rows = math.ceil(len(self.channels) / cols)
        for i, ch in enumerate(self.channels):
            card = ChannelCard(self.center, ch, self)
            r, c = divmod(i, cols)
            card.frame.grid(row=r, column=c, padx=6, pady=6, sticky="nsew")
            self.center.columnconfigure(c, weight=1)
            self.center.rowconfigure(r, weight=1)
            self.cards[ch] = card
            cap = self.caps.get(ch)
            if cap is not None and cap.isOpened():
                card.set_status("已連線")

    # ---------- AI ----------
    def _load_yolo_model(self):
        model_path = self.var_ai_model.get().strip()
        candidate_paths = []
        if getattr(sys, "frozen", False):
            candidate_paths.append(Path(sys._MEIPASS) / model_path)
        candidate_paths.append(BASE / model_path)

        full_path = None
        for p in candidate_paths:
            if p.exists():
                full_path = p
                break

        try:
            if full_path is None:
                self.root.after(0, lambda: self._set_ai_status(f"模型不存在：{model_path}", "red"))
                self.ai_loading = False
                self.ai_ready = False
                return
            model = YOLO(str(full_path))
            self.yolo_model = model
            self.ai_ready = True
            self.root.after(0, lambda: self._set_ai_status("AI: 已載入", "green"))
            self.root.after(0, lambda: self.status.set("AI 模型已載入"))
        except Exception as e:
            self.ai_ready = False
            self.root.after(0, lambda: self._set_ai_status("AI 載入失敗", "red"))
            self.root.after(0, lambda: self.status.set(f"AI 模型載入失敗：{e}"))
        finally:
            self.ai_loading = False

    def _set_ai_status(self, text, color):
        self.lbl_ai_status.config(text=text, foreground=color)

    def _toggle_ai(self):
        if self.var_ai.get() and not YOLO_AVAILABLE:
            messagebox.showerror("錯誤", "ultralytics 未安裝，請先 pip install ultralytics")
            self.var_ai.set(False)
            return
        if self.var_ai.get() and not self.ai_ready and not self.ai_loading:
            self.ai_loading = True
            self.status.set("加載 AI 模型中...")
            self._set_ai_status("AI: 載入中...", "orange")
            threading.Thread(target=self._load_yolo_model, daemon=True).start()

    def _run_yolo(self, frame):
        if not self.var_ai.get() or not self.ai_ready or self.ai_loading or self.yolo_model is None:
            return frame, []
        try:
            with self.yolo_lock:
                results = self.yolo_model(frame, conf=float(self.var_ai_conf.get()), verbose=False)
                res = results[0]
                plotted = res.plot()
                detections = []
                for box in res.boxes:
                    cls = int(box.cls[0])
                    conf = float(box.conf[0])
                    name = res.names[cls]
                    xyxy = box.xyxy[0].tolist()
                    detections.append({"name": name, "conf": conf, "xyxy": xyxy})
                return plotted, detections
        except Exception as e:
            self.status.set(f"AI 推理錯誤：{e}")
            return frame, []

    # ---------- 語音 ----------
    def _speak(self, text):
        if not TTS_AVAILABLE:
            self.status.set("TTS 未安裝：pip install pyttsx3")
            return

        def run():
            with self.tts_lock:
                try:
                    engine = pyttsx3.init()
                    engine.say(text)
                    engine.runAndWait()
                except Exception as e:
                    self.root.after(0, lambda: self.status.set(f"TTS 錯誤：{e}"))

        threading.Thread(target=run, daemon=True).start()

    # ---------- 手動畫框 ----------
    def _toggle_draw_mode(self, channel):
        if self.draw_mode_channel == channel:
            self._finish_draw_mode(channel)
            return
        # 若其他通道在畫框，先結束
        if self.draw_mode_channel is not None:
            self._finish_draw_mode(self.draw_mode_channel)
        self.draw_mode_channel = channel
        card = self.cards.get(channel)
        if card:
            card.set_draw_ui(True)
        self.status.set(f"通道 {channel} 進入畫框模式：按住滑鼠拖曳畫範圍，再點「完成範圍」")

    def _finish_draw_mode(self, channel):
        self.draw_mode_channel = None
        card = self.cards.get(channel)
        if card:
            card.set_draw_ui(False)
        self.status.set(f"通道 {channel} 畫框模式結束，共 {len(card.ranges) if card else 0} 個範圍")

    def _clear_ranges(self, channel):
        card = self.cards.get(channel)
        if card:
            card.clear_ranges()
        self.status.set(f"通道 {channel} 已清除所有範圍")

    # ---------- 偵測與範圍檢查 ----------
    def _check_detections(self, channel, detections, frame):
        card = self.cards.get(channel)
        if not card or not card.ranges:
            return
        now = time.time()
        fw, fh = frame.shape[1], frame.shape[0]

        for det in detections:
            name = det["name"]
            if name not in self.detection_classes:
                continue
            x1, y1, x2, y2 = det["xyxy"]
            cx = (x1 + x2) / 2
            cy = (y1 + y2) / 2
            ncx = cx / fw
            ncy = cy / fh

            inside = False
            for r in card.ranges:
                if r[0] <= ncx <= r[2] and r[1] <= ncy <= r[3]:
                    inside = True
                    break
            if not inside:
                continue

            key = f"{channel}_{name}"

            # 語音提示（3秒防抖）
            last = self.last_tts_time.get(key, 0)
            if now - last > 3.0:
                self.last_tts_time[key] = now
                text = self.voice_map.get(name, name)
                self._speak(text)

            # 自動拍照（每通道每類別 5秒防抖）
            if self.auto_snapshot:
                snap_last = self.last_snapshot_time.get(key, 0)
                if now - snap_last > 5.0:
                    self.last_snapshot_time[key] = now
                    self._auto_snapshot(channel, frame, name)

    def _auto_snapshot(self, channel, frame, obj_name):
        SNAPSHOT_DIR.mkdir(exist_ok=True)
        dvr = self.cfg["dvr"]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        path = SNAPSHOT_DIR / f"auto_{dvr['ip']}_ch{channel}_{obj_name}_{timestamp}.jpg"
        try:
            cv2.imwrite(str(path), frame)
            self.root.after(0, lambda: self.status.set(
                f"自動拍照：通道 {channel} 偵測到 {obj_name}，已儲存 {path.name}"
            ))
        except Exception as e:
            self.root.after(0, lambda: self.status.set(f"自動拍照失敗：{e}"))

    # ---------- 自動拍照開關 ----------
    def _toggle_auto_snapshot(self):
        self.auto_snapshot = not self.auto_snapshot
        self.var_auto_snapshot.set(self.auto_snapshot)
        if self.auto_snapshot:
            self.btn_auto_snap.config(bg=COLOR_ACCENT, fg=COLOR_BG, relief=tk.SUNKEN,
                                      text="📸 關閉拍照功能")
            self.status.set("自動拍照已開啟")
        else:
            self.btn_auto_snap.config(bg=COLOR_PANEL, fg=COLOR_ACCENT_DIM, relief=tk.FLAT,
                                      text="📸 開啟拍照功能")
            self.status.set("自動拍照已關閉")

    # ---------- 省電模式切換 ----------
    def _toggle_power_save(self):
        self.power_save_mode = not self.power_save_mode
        if self.power_save_mode:
            self.target_fps = 5
            self.ai_skip_frames = 4  # 每 5 幀才跑 1 次 YOLO
            self.btn_power_save.config(bg=COLOR_ACCENT, fg=COLOR_BG, relief=tk.SUNKEN,
                                       text="⚡ 省電模式：開啟")
            self.status.set("省電模式已開啟（FPS 降低、AI 降頻，適合無人值守）")
        else:
            self.target_fps = 30
            self.ai_skip_frames = 0
            self.btn_power_save.config(bg=COLOR_PANEL, fg=COLOR_WARN, relief=tk.FLAT,
                                       text="⚡ 省電模式：關閉")
            self.status.set("高效能模式已開啟（保留原始 FPS，適合即時觀看）")
        # 重置幀計數，避免切換時 AI 時機異常
        for ch in self.frame_count:
            self.frame_count[ch] = 0

    # ---------- stream control ----------
    def _start(self):
        self._save_config()
        self.channels = self.cfg["dvr"].get("channels", [1])
        self.frame_count = {ch: 0 for ch in self.channels}
        self.stop_event.clear()
        self.solo_channel = None
        self._redraw_grid()
        for ch in self.channels:
            q = queue.Queue(maxsize=2)
            self.queues[ch] = q
            t = threading.Thread(target=self._capture_loop, args=(ch,), daemon=True)
            self.threads[ch] = t
            t.start()
        if self.var_ai.get() and not self.ai_ready and not self.ai_loading:
            self.ai_loading = True
            self.status.set("加載 AI 模型中...")
            self._set_ai_status("AI: 載入中...", "orange")
            threading.Thread(target=self._load_yolo_model, daemon=True).start()
        else:
            self.status.set("連線中...")

    def _stop(self):
        self.stop_event.set()
        for ch, cap in self.caps.items():
            try:
                cap.release()
            except Exception:
                pass
        self.caps.clear()
        self.status.set("已停止")
        self._redraw_grid()

    def _capture_loop(self, channel):
        url = self._build_url(channel)
        transport = self.cfg.get("rtsp_transport", "tcp")
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = f"rtsp_transport;{transport}"
        cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000)
        self.caps[channel] = cap

        pwd = self.cfg["dvr"].get("password", "")
        safe_url = url.replace(pwd, "****") if pwd else url
        if not cap.isOpened():
            self.root.after(0, lambda: self._set_channel_status(channel, "開啟失敗"))
            return

        self.root.after(0, lambda: self._set_channel_status(channel, "已連線"))
        last_frame_time = time.time()
        while not self.stop_event.is_set():
            # 幀率節流：依目前模式（高效能/省電）控制讀取頻率
            frame_interval = 1.0 / max(self.target_fps, 1)
            now = time.time()
            elapsed = now - last_frame_time
            if elapsed < frame_interval:
                time.sleep(frame_interval - elapsed)
                continue
            last_frame_time = time.time()

            ok, frame = cap.read()
            if not ok or frame is None:
                cap.release()
                cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
                if not cap.isOpened():
                    break
                self.caps[channel] = cap
                continue
            # AI 降頻：省電模式下不每幀都跑 YOLO，降低 CPU 負載
            self.frame_count[channel] = self.frame_count.get(channel, 0) + 1
            run_ai = (self.frame_count[channel] % (self.ai_skip_frames + 1) == 0)
            if run_ai:
                # AI 物件辨識（若啟用）
                frame, detections = self._run_yolo(frame)
            else:
                detections = []
            if detections:
                self._check_detections(channel, detections, frame)
            try:
                q = self.queues.get(channel)
                if q is None:
                    break
                if q.full():
                    q.get_nowait()
                q.put_nowait(frame)
            except Exception:
                break
        cap.release()
        self.caps[channel] = None
        if not self.stop_event.is_set():
            self.root.after(0, lambda: self._set_channel_status(channel, "串流中斷"))

    def _set_channel_status(self, channel, text):
        card = self.cards.get(channel)
        if card:
            card.set_status(text)
        else:
            self.status.set(f"通道 {channel}: {text}")

    # ---------- queue poll & display ----------
    def _poll_all_queues(self):
        for ch, card in self.cards.items():
            q = self.queues.get(ch)
            if q is None:
                continue
            try:
                frame = q.get_nowait()
            except queue.Empty:
                continue
            if frame is not None:
                card.current_frame = frame
                if self.solo_channel is None:
                    card.show_frame(frame)
                elif ch == self.solo_channel:
                    self._refresh_solo(frame)
        poll_interval = 200 if self.power_save_mode else 30
        self.root.after(poll_interval, self._poll_all_queues)

    # ---------- solo mode ----------
    def _toggle_solo(self, channel):
        if self.solo_channel == channel:
            self.solo_channel = None
            self.solo_scale = 1.0
            self.solo_offset_x = 0
            self.solo_offset_y = 0
            self._redraw_grid()
            self.status.set("多通道模式")
        else:
            self.solo_channel = channel
            self.solo_scale = 1.0
            self.solo_offset_x = 0
            self.solo_offset_y = 0
            self._show_solo(channel)

    def _show_solo(self, channel):
        for widget in self.center.winfo_children():
            widget.destroy()
        self.solo_canvas = tk.Canvas(self.center, bg="black", highlightthickness=0)
        self.solo_canvas.pack(fill=tk.BOTH, expand=True)
        self.solo_canvas.bind("<Double-1>", lambda e: self._toggle_solo(channel))
        self.solo_canvas.bind("<MouseWheel>", self._on_solo_wheel)
        self.solo_canvas.bind("<Button-4>", lambda e: self._on_solo_wheel_delta(1))
        self.solo_canvas.bind("<Button-5>", lambda e: self._on_solo_wheel_delta(-1))
        self.solo_canvas.bind("<ButtonPress-1>", self._on_solo_press)
        self.solo_canvas.bind("<B1-Motion>", self._on_solo_drag)
        self.solo_canvas.bind("<ButtonRelease-1>", self._on_solo_release)
        card = self.cards.get(channel)
        if card and card.current_frame is not None:
            self._refresh_solo(card.current_frame)
        self.status.set(f"單通道模式：通道 {channel}，雙擊返回多通道，滑鼠滾輪縮放，左鍵拖曳移動")

    def _on_solo_wheel(self, event):
        if event.delta > 0:
            self.solo_scale = min(self.solo_scale * 1.2, 5.0)
        else:
            self.solo_scale = max(self.solo_scale / 1.2, 0.2)
        self._refresh_solo_current()

    def _on_solo_wheel_delta(self, direction):
        if direction > 0:
            self.solo_scale = min(self.solo_scale * 1.2, 5.0)
        else:
            self.solo_scale = max(self.solo_scale / 1.2, 0.2)
        self._refresh_solo_current()

    def _on_solo_press(self, event):
        self.solo_drag_start = (event.x, event.y)

    def _on_solo_drag(self, event):
        if self.solo_drag_start is None:
            return
        dx = event.x - self.solo_drag_start[0]
        dy = event.y - self.solo_drag_start[1]
        self.solo_offset_x += dx
        self.solo_offset_y += dy
        self.solo_drag_start = (event.x, event.y)
        self._refresh_solo_current()

    def _on_solo_release(self, event):
        self.solo_drag_start = None

    def _refresh_solo_current(self):
        card = self.cards.get(self.solo_channel)
        if card and card.current_frame is not None:
            self._refresh_solo(card.current_frame)

    def _refresh_solo(self, frame):
        if not hasattr(self, "solo_canvas"):
            return
        # 疊上綠色範圍
        card = self.cards.get(self.solo_channel)
        disp = frame.copy()
        if card:
            fw, fh = disp.shape[1], disp.shape[0]
            for r in card.ranges:
                x1 = int(r[0] * fw)
                y1 = int(r[1] * fh)
                x2 = int(r[2] * fw)
                y2 = int(r[3] * fh)
                cv2.rectangle(disp, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(disp, "AI", (x1 + 4, y1 + 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

        rgb = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)
        cw, ch_ = self.solo_canvas.winfo_width(), self.solo_canvas.winfo_height()
        if cw < 10 or ch_ < 10:
            cw, ch_ = 960, 720
        img.thumbnail((cw, ch_), LANCZOS)
        new_w = max(1, int(img.width * self.solo_scale))
        new_h = max(1, int(img.height * self.solo_scale))
        img = img.resize((new_w, new_h), LANCZOS)
        self.solo_photo = ImageTk.PhotoImage(img)

        max_offset_x = max(0, (new_w - cw) // 2)
        max_offset_y = max(0, (new_h - ch_) // 2)
        self.solo_offset_x = max(-max_offset_x, min(self.solo_offset_x, max_offset_x))
        self.solo_offset_y = max(-max_offset_y, min(self.solo_offset_y, max_offset_y))

        draw_x = cw // 2 + self.solo_offset_x
        draw_y = ch_ // 2 + self.solo_offset_y
        self.solo_canvas.create_image(draw_x, draw_y, image=self.solo_photo)

    # ---------- snapshot (不覆蓋，加時間戳) ----------
    def _snapshot(self):
        SNAPSHOT_DIR.mkdir(exist_ok=True)
        dvr = self.cfg["dvr"]

        self.status.set("截圖按鈕已觸發，檢查影像幀...")
        # 檢查是否有任何串流在運行且有影像幀
        has_stream = False
        saved = []
        skipped = []
        for ch in self.channels:
            card = self.cards.get(ch)
            frame = card.current_frame if card else None
            if frame is not None:
                has_stream = True
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
                path = SNAPSHOT_DIR / f"snapshot_{dvr['ip']}_ch{ch}_{timestamp}.jpg"
                cv2.imwrite(str(path), frame)
                saved.append(path.name)
            else:
                skipped.append(ch)

        if not has_stream:
            msg = "尚未啟動串流或無影像幀，請先點擊「開始串流」並等待連線成功"
            self.status.set(msg)
            messagebox.showwarning("提醒", msg)
            return

        if skipped:
            self.status.set("截圖已儲存（部分通道無影像）：" + ", ".join(saved))
            msg = f"截圖已儲存：{', '.join(saved)}\n\n以下通道無影像，可能連線失敗：{', '.join(map(str, skipped))}"
            messagebox.showwarning("提醒", msg)
        else:
            self.status.set("截圖已儲存：" + ", ".join(saved))
            self.root.after(2500, lambda: self.status.set(
                "多通道模式" if self.solo_channel is None else f"單通道模式：通道 {self.solo_channel}"
            ))

    def _on_close(self):
        self._stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = DVRRTSPApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()