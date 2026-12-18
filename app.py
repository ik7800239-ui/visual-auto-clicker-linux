"""Desktop GUI multi-target visual auto-clicker with browser-safe refocus & background click."""

from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk
from typing import Dict, List, Optional, Tuple

import mss
import numpy as np
from PIL import Image, ImageTk
from pynput import keyboard, mouse

from matcher import MatchResult, find_color_target, find_image_target
from window_helper import (
    activate_window_id,
    get_active_window_id,
    get_window_at_point,
    get_window_title,
    send_background_click,
)

APP_DIR = Path(__file__).resolve().parent
STORE_FILE = APP_DIR / "targets_store.json"
TARGETS_DIR = APP_DIR / "saved_targets"


def enable_windows_dpi_awareness() -> None:
    """Align screen capture and cursor coordinates on scaled Windows displays."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class ClickTarget:
    """Single saved button/color target in the multi-target queue."""

    tid: str
    label: str
    mode: str  # "image" | "color"
    template_bgr: np.ndarray
    target_rgb: Tuple[int, int, int]
    captured_xy: Tuple[int, int]
    enabled: bool = True
    window_id: Optional[int] = None
    window_title: str = ""
    clicks: int = 0


@dataclass(frozen=True)
class ClickerConfig:
    """Snapshot of detection, timing, and browser-safe click settings."""

    threshold: float
    tolerance: int
    scope: str
    region_radius: int
    scan_interval: float
    click_cooldown: float
    click_type: str
    trigger_mode: str
    click_behavior: str  # "smart_refocus" | "background_window" | "direct"
    idle_guard_ms: int
    corner_failsafe: bool


class VisualAutoClickerApp:
    """Tkinter multi-target visual auto-clicker built to run smoothly alongside browsing."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Visual Auto-Clicker Pro (Multi-Target · Browser-Safe)")
        self.root.resizable(False, False)

        self.mouse_ctrl = mouse.Controller()
        self.stop_event = threading.Event()
        self.worker_thread: Optional[threading.Thread] = None
        self.key_listener: Optional[keyboard.Listener] = None
        self.countdown_job: Optional[str] = None

        self.targets: List[ClickTarget] = []
        self._target_seq = 1
        self.preview_photo: Optional[ImageTk.PhotoImage] = None
        self.selector_photo: Optional[ImageTk.PhotoImage] = None
        self.click_count = 0
        self.locked_window_id: Optional[int] = None
        self.locked_window_title: str = ""
        self._mini_mode = False
        self._main_frame: Optional[ttk.Frame] = None
        self._mini_frame: Optional[ttk.Frame] = None

        self._init_variables()
        self._build_ui()
        self._load_targets_from_disk()
        self._start_hotkey_listener()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _init_variables(self) -> None:
        self.mode_var = tk.StringVar(value="image")
        self.label_var = tk.StringVar(value="Allow / Action")
        self.box_size_var = tk.IntVar(value=56)
        self.threshold_var = tk.DoubleVar(value=0.88)
        self.tolerance_var = tk.IntVar(value=12)
        self.scope_var = tk.StringVar(value="fullscreen")
        self.region_radius_var = tk.IntVar(value=250)
        self.scan_interval_var = tk.DoubleVar(value=0.15)
        self.cooldown_var = tk.DoubleVar(value=0.45)
        self.click_type_var = tk.StringVar(value="left")
        self.trigger_mode_var = tk.StringVar(value="once_per_appearance")
        self.click_behavior_var = tk.StringVar(value="smart_refocus")
        self.idle_guard_ms_var = tk.IntVar(value=180)
        self.failsafe_var = tk.BooleanVar(value=True)
        self.topmost_var = tk.BooleanVar(value=True)

        self.status_var = tk.StringVar(
            value="Idle - Capture 1+ buttons (Drag or F8) & press F9 while browsing"
        )
        self.target_info_var = tk.StringVar(value="No target selected")
        self.win_lock_var = tk.StringVar(value="Target Window: Auto (Captured Window)")
        self.count_var = tk.StringVar(value="Clicks: 0")
        self.mini_summary_var = tk.StringVar(value="Targets: 0 | Clicks: 0 | Idle")

    def _build_ui(self) -> None:
        self.root.attributes("-topmost", bool(self.topmost_var.get()))

        main = ttk.Frame(self.root, padding=10)
        main.grid(row=0, column=0, sticky="nsew")
        self._main_frame = main

        # 1. Target Capture & Multi-Target Queue
        cap_frame = ttk.LabelFrame(main, text="1. Multi-Target Capture Queue", padding=8)
        cap_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        row0 = ttk.Frame(cap_frame)
        row0.grid(row=0, column=0, columnspan=3, sticky="ew")
        ttk.Label(row0, text="Label:").pack(side="left")
        ttk.Entry(row0, textvariable=self.label_var, width=16).pack(side="left", padx=(4, 10))
        ttk.Radiobutton(row0, text="Image Match", variable=self.mode_var, value="image").pack(
            side="left", padx=(0, 8)
        )
        ttk.Radiobutton(row0, text="Color Match", variable=self.mode_var, value="color").pack(
            side="left"
        )

        row1 = ttk.Frame(cap_frame)
        row1.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        ttk.Label(row1, text="F8 Box (px):").pack(side="left")
        ttk.Spinbox(
            row1, from_=16, to=160, increment=4, textvariable=self.box_size_var, width=6
        ).pack(side="left", padx=(4, 12))
        self.select_btn = ttk.Button(
            row1, text="+ Select Button (Drag)", command=self.start_region_selector
        )
        self.select_btn.pack(side="left", padx=(0, 6))
        self.capture_btn = ttk.Button(
            row1, text="+ Cursor (3s / F8)", command=lambda: self.start_capture_countdown(3)
        )
        self.capture_btn.pack(side="left")

        list_row = ttk.Frame(cap_frame)
        list_row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 4))
        self.target_list = tk.Listbox(list_row, height=4, width=48, exportselection=False)
        self.target_list.pack(side="left", fill="x", expand=True)
        self.target_list.bind("<<ListboxSelect>>", self._on_select_target)

        list_btns = ttk.Frame(list_row)
        list_btns.pack(side="left", padx=(6, 0), fill="y")
        ttk.Button(list_btns, text="On / Off", width=9, command=self._toggle_selected_target).pack(
            pady=(0, 3)
        )
        ttk.Button(list_btns, text="Rename", width=9, command=self._rename_selected_target).pack(
            pady=(0, 3)
        )
        ttk.Button(list_btns, text="Remove", width=9, command=self._remove_selected_target).pack()

        preview_row = ttk.Frame(cap_frame)
        preview_row.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        self.preview_label = ttk.Label(
            preview_row, text="[Preview]", width=11, anchor="center", relief="solid"
        )
        self.preview_label.pack(side="left", padx=(0, 8))
        self.color_swatch = tk.Canvas(
            preview_row, width=26, height=26, highlightthickness=1, highlightbackground="#666"
        )
        self.color_swatch.pack(side="left", padx=(0, 8))
        ttk.Label(preview_row, textvariable=self.target_info_var, wraplength=290).pack(
            side="left", fill="x"
        )

        # 2. Browser-Safe Click Mode & Detection
        det_frame = ttk.LabelFrame(main, text="2. Browser-Safe Mode & Detection", padding=8)
        det_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(det_frame, text="Click Behavior:").grid(row=0, column=0, sticky="w")
        ttk.Combobox(
            det_frame,
            textvariable=self.click_behavior_var,
            values=("smart_refocus", "background_window", "direct"),
            state="readonly",
            width=20,
        ).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(det_frame, text="Idle Guard (ms):").grid(row=0, column=2, sticky="w", padx=(6, 0))
        ttk.Spinbox(
            det_frame, from_=0, to=1000, increment=30, textvariable=self.idle_guard_ms_var, width=6
        ).grid(row=0, column=3, sticky="w", padx=4)

        win_row = ttk.Frame(det_frame)
        win_row.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(6, 0))
        self.pick_win_btn = ttk.Button(
            win_row, text="Lock Target Window (3s)", command=self.start_window_picker
        )
        self.pick_win_btn.pack(side="left", padx=(0, 6))
        ttk.Button(win_row, text="Clear Lock", command=self._clear_window_lock).pack(
            side="left", padx=(0, 8)
        )
        ttk.Label(win_row, textvariable=self.win_lock_var, wraplength=235).pack(side="left")

        det_r2 = ttk.Frame(det_frame)
        det_r2.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(6, 0))
        ttk.Label(det_r2, text="Match Conf:").pack(side="left")
        ttk.Spinbox(
            det_r2,
            from_=0.50,
            to=0.99,
            increment=0.02,
            textvariable=self.threshold_var,
            width=6,
            format="%.2f",
        ).pack(side="left", padx=(4, 10))
        ttk.Label(det_r2, text="Color Tol:").pack(side="left")
        ttk.Spinbox(
            det_r2, from_=0, to=80, increment=2, textvariable=self.tolerance_var, width=5
        ).pack(side="left", padx=(4, 10))
        ttk.Label(det_r2, text="Area:").pack(side="left")
        ttk.Radiobutton(det_r2, text="Full", variable=self.scope_var, value="fullscreen").pack(
            side="left", padx=(2, 4)
        )
        ttk.Radiobutton(det_r2, text="Region", variable=self.scope_var, value="region").pack(
            side="left"
        )
        ttk.Spinbox(
            det_r2, from_=50, to=1000, increment=25, textvariable=self.region_radius_var, width=5
        ).pack(side="left", padx=(4, 0))

        # 3. Timing & Controls
        clk_frame = ttk.LabelFrame(main, text="3. Timing & Browser Controls", padding=8)
        clk_frame.grid(row=2, column=0, sticky="ew", pady=(0, 8))

        t_r0 = ttk.Frame(clk_frame)
        t_r0.grid(row=0, column=0, sticky="ew")
        ttk.Radiobutton(
            t_r0,
            text="Click once per appearance",
            variable=self.trigger_mode_var,
            value="once_per_appearance",
        ).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(
            t_r0, text="Repeat while visible", variable=self.trigger_mode_var, value="repeat"
        ).pack(side="left")

        t_r1 = ttk.Frame(clk_frame)
        t_r1.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(t_r1, text="Scan (s):").pack(side="left")
        ttk.Spinbox(
            t_r1,
            from_=0.05,
            to=5.0,
            increment=0.05,
            textvariable=self.scan_interval_var,
            width=6,
            format="%.2f",
        ).pack(side="left", padx=(4, 10))
        ttk.Label(t_r1, text="Cooldown (s):").pack(side="left")
        ttk.Spinbox(
            t_r1,
            from_=0.05,
            to=10.0,
            increment=0.05,
            textvariable=self.cooldown_var,
            width=6,
            format="%.2f",
        ).pack(side="left", padx=(4, 10))
        ttk.Label(t_r1, text="Click:").pack(side="left")
        ttk.Combobox(
            t_r1,
            textvariable=self.click_type_var,
            values=("left", "double", "right"),
            state="readonly",
            width=7,
        ).pack(side="left", padx=(4, 0))

        t_r2 = ttk.Frame(clk_frame)
        t_r2.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ttk.Checkbutton(
            t_r2,
            text="Corner failsafe (0,0 stop)",
            variable=self.failsafe_var,
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            t_r2,
            text="Always on top",
            variable=self.topmost_var,
            command=lambda: self.root.attributes("-topmost", bool(self.topmost_var.get())),
        ).pack(side="left")

        # 4. Run Bar
        ctrl_frame = ttk.LabelFrame(main, text="4. Run Controls", padding=8)
        ctrl_frame.grid(row=3, column=0, sticky="ew")

        btn_ctrl = ttk.Frame(ctrl_frame)
        btn_ctrl.grid(row=0, column=0, sticky="ew")
        self.start_btn = ttk.Button(btn_ctrl, text="Start (F9)", command=self.start_clicking)
        self.start_btn.pack(side="left", padx=(0, 6))
        self.stop_btn = ttk.Button(
            btn_ctrl, text="Stop (F9 / ESC)", command=self.stop_clicking, state="disabled"
        )
        self.stop_btn.pack(side="left", padx=(0, 8))
        ttk.Button(btn_ctrl, text="Mini Pill", command=self.toggle_mini_mode).pack(
            side="left", padx=(0, 10)
        )
        ttk.Label(btn_ctrl, textvariable=self.count_var).pack(side="left")

        ttk.Label(
            ctrl_frame, textvariable=self.status_var, foreground="#1f4e79", wraplength=435
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        # Mini collapsed floating bar for unobstructed browser usage
        mini = ttk.Frame(self.root, padding=6)
        ttk.Label(mini, textvariable=self.mini_summary_var).pack(side="left", padx=(0, 8))
        ttk.Button(mini, text="Start/Stop (F9)", command=self.toggle_clicking).pack(
            side="left", padx=(0, 4)
        )
        ttk.Button(mini, text="Expand", command=self.toggle_mini_mode).pack(side="left")
        self._mini_frame = mini

    def toggle_mini_mode(self) -> None:
        if self._main_frame is None or self._mini_frame is None:
            return
        self._mini_mode = not self._mini_mode
        if self._mini_mode:
            self._main_frame.grid_remove()
            self._mini_frame.grid(row=0, column=0, sticky="ew")
            self.root.attributes("-topmost", True)
        else:
            self._mini_frame.grid_remove()
            self._main_frame.grid(row=0, column=0, sticky="nsew")
            self.root.attributes("-topmost", bool(self.topmost_var.get()))
        self._update_mini_summary()

    def _update_mini_summary(self) -> None:
        active = sum(1 for t in self.targets if t.enabled)
        state = "Running" if (self.worker_thread and self.worker_thread.is_alive()) else "Idle"
        self.mini_summary_var.set(f"Targets: {active}/{len(self.targets)} | Clicks: {self.click_count} | {state}")

    def _start_hotkey_listener(self) -> None:
        def on_press(key: keyboard.Key | keyboard.KeyCode) -> None:
            if key == keyboard.Key.f8:
                self.root.after(0, self.capture_at_cursor)
            elif key == keyboard.Key.f9:
                self.root.after(0, self.toggle_clicking)
            elif key == keyboard.Key.esc:
                self.root.after(0, self.stop_clicking)

        try:
            self.key_listener = keyboard.Listener(on_press=on_press)
            self.key_listener.daemon = True
            self.key_listener.start()
        except Exception as exc:
            self.status_var.set(f"Hotkeys unavailable ({exc}); use buttons instead")

    # ── Target Queue & Persistence ───────────────────────────────────────────

    def _refresh_target_list(self, select_idx: Optional[int] = None) -> None:
        self.target_list.delete(0, tk.END)
        for t in self.targets:
            mark = "✓" if t.enabled else "✕"
            w_tag = f" | Win:{t.window_title[:14]}" if t.window_title else ""
            self.target_list.insert(
                tk.END,
                f"[{mark}] {t.label} ({t.mode} @ {t.captured_xy[0]},{t.captured_xy[1]}) [{t.clicks}]{w_tag}",
            )
        if select_idx is not None and 0 <= select_idx < len(self.targets):
            self.target_list.selection_clear(0, tk.END)
            self.target_list.selection_set(select_idx)
            self._show_target_preview(self.targets[select_idx])
        elif self.targets:
            self.target_list.selection_set(len(self.targets) - 1)
            self._show_target_preview(self.targets[-1])
        else:
            self.target_info_var.set("No target captured yet")
        self._update_mini_summary()

    def _selected_target_index(self) -> Optional[int]:
        sel = self.target_list.curselection()
        if not sel:
            return None
        idx = int(sel[0])
        return idx if 0 <= idx < len(self.targets) else None

    def _on_select_target(self, _event: object = None) -> None:
        idx = self._selected_target_index()
        if idx is not None:
            self._show_target_preview(self.targets[idx])

    def _toggle_selected_target(self) -> None:
        idx = self._selected_target_index()
        if idx is None:
            return
        self.targets[idx].enabled = not self.targets[idx].enabled
        self._refresh_target_list(idx)
        self._save_targets_to_disk()

    def _rename_selected_target(self) -> None:
        idx = self._selected_target_index()
        if idx is None:
            return
        new_lbl = self.label_var.get().strip()
        if new_lbl:
            self.targets[idx].label = new_lbl
            self._refresh_target_list(idx)
            self._save_targets_to_disk()

    def _remove_selected_target(self) -> None:
        idx = self._selected_target_index()
        if idx is None:
            return
        removed = self.targets.pop(idx)
        png = TARGETS_DIR / f"{removed.tid}.png"
        try:
            if png.is_file():
                png.unlink()
        except OSError:
            pass
        self._refresh_target_list(min(idx, len(self.targets) - 1) if self.targets else None)
        self._save_targets_to_disk()

    def _add_target(
        self,
        bgr: np.ndarray,
        rgb: np.ndarray,
        target_rgb: Tuple[int, int, int],
        xy: Tuple[int, int],
    ) -> None:
        wid = self.locked_window_id or get_window_at_point(xy[0], xy[1])
        wtitle = self.locked_window_title or (get_window_title(wid) if wid else "")
        raw_lbl = self.label_var.get().strip() or f"Target {self._target_seq}"
        lbl = raw_lbl if not any(t.label == raw_lbl for t in self.targets) else f"{raw_lbl} #{self._target_seq}"
        tid = f"t_{int(time.time())}_{self._target_seq}"
        self._target_seq += 1

        t = ClickTarget(
            tid=tid,
            label=lbl,
            mode=self.mode_var.get(),
            template_bgr=bgr,
            target_rgb=target_rgb,
            captured_xy=xy,
            enabled=True,
            window_id=wid,
            window_title=wtitle,
        )
        self.targets.append(t)
        self._refresh_target_list(len(self.targets) - 1)
        self._save_targets_to_disk()
        if float(np.std(bgr)) < 1.0 and t.mode == "image":
            self.status_var.set("Added flat patch; include button text/border or use Color Match")
        else:
            self.status_var.set(f"Added '{t.label}' ({len(self.targets)} targets ready). Press F9 to run")

    def _save_targets_to_disk(self) -> None:
        try:
            TARGETS_DIR.mkdir(parents=True, exist_ok=True)
            rows = []
            for t in self.targets:
                img_path = TARGETS_DIR / f"{t.tid}.png"
                rgb = t.template_bgr[:, :, ::-1]
                Image.fromarray(rgb, mode="RGB").save(img_path, format="PNG")
                rows.append({
                    "tid": t.tid,
                    "label": t.label,
                    "mode": t.mode,
                    "target_rgb": list(t.target_rgb),
                    "captured_xy": list(t.captured_xy),
                    "enabled": bool(t.enabled),
                    "window_title": t.window_title,
                })
            payload = {
                "seq": self._target_seq,
                "click_behavior": self.click_behavior_var.get(),
                "idle_guard_ms": int(self.idle_guard_ms_var.get()),
                "targets": rows,
            }
            tmp = STORE_FILE.with_name(f"{STORE_FILE.name}.tmp")
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(STORE_FILE)
        except Exception:
            pass

    def _load_targets_from_disk(self) -> None:
        if not STORE_FILE.is_file():
            return
        try:
            data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
            self._target_seq = int(data.get("seq") or 1)
            if data.get("click_behavior") in ("smart_refocus", "background_window", "direct"):
                self.click_behavior_var.set(data["click_behavior"])
            if isinstance(data.get("idle_guard_ms"), int):
                self.idle_guard_ms_var.set(max(0, min(1000, data["idle_guard_ms"])))
            for r in data.get("targets") or []:
                tid = str(r.get("tid") or "")
                img_path = TARGETS_DIR / f"{tid}.png"
                if not img_path.is_file():
                    continue
                rgb = np.asarray(Image.open(img_path).convert("RGB"))
                bgr = rgb[:, :, ::-1].copy()
                trgb = tuple(int(x) for x in r["target_rgb"][:3])
                xy = (int(r["captured_xy"][0]), int(r["captured_xy"][1]))
                self.targets.append(ClickTarget(
                    tid=tid,
                    label=str(r.get("label") or tid),
                    mode="color" if r.get("mode") == "color" else "image",
                    template_bgr=bgr,
                    target_rgb=(trgb[0], trgb[1], trgb[2]),
                    captured_xy=xy,
                    enabled=bool(r.get("enabled", True)),
                    window_id=None,
                    window_title=str(r.get("window_title") or ""),
                ))
            self._refresh_target_list()
        except Exception:
            pass

    # ── Window Locking & Capture ─────────────────────────────────────────────

    def start_window_picker(self) -> None:
        if self.countdown_job is not None:
            self.root.after_cancel(self.countdown_job)
        self._window_pick_step(3)

    def _window_pick_step(self, secs: int) -> None:
        if secs <= 0:
            self.pick_win_btn.config(state="normal")
            wid = get_active_window_id()
            cx, cy = self.mouse_ctrl.position
            pt_wid = get_window_at_point(int(round(cx)), int(round(cy)))
            chosen = wid or pt_wid
            if chosen:
                self.locked_window_id = chosen
                self.locked_window_title = get_window_title(chosen) or f"0x{chosen:x}"
                self.win_lock_var.set(f"Locked: {self.locked_window_title[:24]}")
                self.status_var.set(f"Locked target window: {self.locked_window_title}")
            else:
                self.status_var.set("Could not read X11 window ID")
            return
        self.pick_win_btn.config(state="disabled")
        self.status_var.set(f"Focus or hover target window... locking in {secs}s")
        self.countdown_job = self.root.after(1000, lambda: self._window_pick_step(secs - 1))

    def _clear_window_lock(self) -> None:
        self.locked_window_id = None
        self.locked_window_title = ""
        self.win_lock_var.set("Target Window: Auto (Captured Window)")

    def start_region_selector(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            self.stop_clicking()
        self.root.withdraw()
        self.root.after(250, self._show_region_selector)

    def _show_region_selector(self) -> None:
        try:
            with mss.mss() as sct:
                mon = sct.monitors[0]
                shot = np.asarray(sct.grab(mon))
        except Exception as exc:
            self.root.deiconify()
            self.status_var.set(f"Screen capture failed: {exc}")
            return

        bgr_full = shot[:, :, :3].copy()
        rgb_full = bgr_full[:, :, ::-1].copy()

        sel = tk.Toplevel(self.root)
        sel.overrideredirect(True)
        sel.geometry(f"{mon['width']}x{mon['height']}+{mon['left']}+{mon['top']}")
        sel.attributes("-topmost", True)

        canvas = tk.Canvas(
            sel, width=mon["width"], height=mon["height"], highlightthickness=0, cursor="crosshair"
        )
        canvas.pack(fill="both", expand=True)

        pil_full = Image.fromarray(rgb_full, mode="RGB")
        self.selector_photo = ImageTk.PhotoImage(pil_full)
        canvas.create_image(0, 0, anchor="nw", image=self.selector_photo)

        canvas.create_rectangle(14, 14, 520, 46, fill="#111111", outline="#38bdf8", width=2)
        canvas.create_text(
            24,
            30,
            anchor="w",
            text="Drag a box around the button to add to queue (ESC to cancel)",
            fill="#ffffff",
            font=("TkDefaultFont", 10, "bold"),
        )

        state = {"sx": 0, "sy": 0, "rect": None}

        def cancel(_event: object = None) -> None:
            sel.destroy()
            self.selector_photo = None
            self.root.deiconify()
            self.status_var.set("Button selection cancelled")

        def on_press(event: tk.Event) -> None:
            state["sx"] = int(event.x)
            state["sy"] = int(event.y)
            if state["rect"] is not None:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(
                state["sx"], state["sy"], state["sx"], state["sy"],
                outline="#38bdf8", width=2, dash=(5, 3),
            )

        def on_drag(event: tk.Event) -> None:
            if state["rect"] is not None:
                canvas.coords(state["rect"], state["sx"], state["sy"], int(event.x), int(event.y))

        def on_release(event: tk.Event) -> None:
            x1, x2 = sorted((state["sx"], max(0, min(mon["width"], int(event.x)))))
            y1, y2 = sorted((state["sy"], max(0, min(mon["height"], int(event.y)))))
            sel.destroy()
            self.selector_photo = None
            self.root.deiconify()

            if (x2 - x1) < 8 or (y2 - y1) < 8:
                self.status_var.set("Selection too small (drag at least 8x8 px)")
                return

            bgr = bgr_full[y1:y2, x1:x2].copy()
            rgb = rgb_full[y1:y2, x1:x2].copy()
            pixel = rgb[rgb.shape[0] // 2, rgb.shape[1] // 2]
            target_rgb = (int(pixel[0]), int(pixel[1]), int(pixel[2]))
            center_xy = (int(mon["left"]) + (x1 + x2) // 2, int(mon["top"]) + (y1 + y2) // 2)
            self._add_target(bgr, rgb, target_rgb, center_xy)

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        sel.bind("<Escape>", cancel)
        sel.bind("<Button-3>", cancel)
        sel.focus_force()

    def start_capture_countdown(self, seconds: int) -> None:
        if self.countdown_job is not None:
            self.root.after_cancel(self.countdown_job)
            self.countdown_job = None
        if seconds <= 0:
            self.capture_btn.config(state="normal")
            self.capture_at_cursor()
            return
        self.capture_btn.config(state="disabled")
        self.status_var.set(f"Move cursor onto button... capturing in {seconds}s")
        self.countdown_job = self.root.after(1000, lambda: self.start_capture_countdown(seconds - 1))

    def _find_monitor_for_point(self, sct: mss.mss, x: int, y: int) -> dict[str, int]:
        for mon in sct.monitors[1:]:
            if mon["left"] <= x < mon["left"] + mon["width"] and mon["top"] <= y < mon["top"] + mon["height"]:
                return mon
        return sct.monitors[0]

    def capture_at_cursor(self) -> None:
        cx_float, cy_float = self.mouse_ctrl.position
        cx, cy = int(round(cx_float)), int(round(cy_float))
        box_size = max(16, min(160, int(self.box_size_var.get())))
        half = box_size // 2

        try:
            with mss.mss() as sct:
                mon = self._find_monitor_for_point(sct, cx, cy)
                left = max(mon["left"], cx - half)
                top = max(mon["top"], cy - half)
                right = min(mon["left"] + mon["width"], left + box_size)
                bottom = min(mon["top"] + mon["height"], top + box_size)
                left = max(mon["left"], right - box_size)
                top = max(mon["top"], bottom - box_size)
                region = {
                    "left": int(left), "top": int(top),
                    "width": max(1, int(right - left)), "height": max(1, int(bottom - top)),
                }
                shot = np.asarray(sct.grab(region))
        except Exception as exc:
            self.status_var.set(f"Screen capture failed: {exc}")
            return

        bgr = shot[:, :, :3].copy()
        rgb = bgr[:, :, ::-1].copy()
        rel_x = max(0, min(rgb.shape[1] - 1, cx - region["left"]))
        rel_y = max(0, min(rgb.shape[0] - 1, cy - region["top"]))
        pixel = rgb[rel_y, rel_x]
        target_rgb = (int(pixel[0]), int(pixel[1]), int(pixel[2]))
        self._add_target(bgr, rgb, target_rgb, (cx, cy))

    def _show_target_preview(self, t: ClickTarget) -> None:
        rgb = t.template_bgr[:, :, ::-1]
        pil_img = Image.fromarray(rgb, mode="RGB")
        pil_img.thumbnail((84, 52), Image.Resampling.NEAREST)
        self.preview_photo = ImageTk.PhotoImage(pil_img)
        self.preview_label.config(image=self.preview_photo, text="")

        hex_color = "#{:02x}{:02x}{:02x}".format(*t.target_rgb)
        self.color_swatch.delete("all")
        self.color_swatch.create_rectangle(0, 0, 26, 26, fill=hex_color, outline="")

        win_txt = f" | Win: {t.window_title[:20]}" if t.window_title else ""
        self.target_info_var.set(
            f"{t.label} ({t.mode}) | Pos: {t.captured_xy} | {rgb.shape[1]}x{rgb.shape[0]}{win_txt}"
        )

    # ── Worker Execution ─────────────────────────────────────────────────────

    def _snapshot_config(self) -> ClickerConfig:
        return ClickerConfig(
            threshold=max(0.50, min(0.99, float(self.threshold_var.get()))),
            tolerance=max(0, min(80, int(self.tolerance_var.get()))),
            scope=self.scope_var.get(),
            region_radius=max(50, min(1000, int(self.region_radius_var.get()))),
            scan_interval=max(0.05, float(self.scan_interval_var.get())),
            click_cooldown=max(0.05, float(self.cooldown_var.get())),
            click_type=self.click_type_var.get(),
            trigger_mode=self.trigger_mode_var.get(),
            click_behavior=self.click_behavior_var.get(),
            idle_guard_ms=max(0, min(1000, int(self.idle_guard_ms_var.get()))),
            corner_failsafe=bool(self.failsafe_var.get()),
        )

    def toggle_clicking(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            self.stop_clicking()
        else:
            self.start_clicking()

    def start_clicking(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        active = [t for t in self.targets if t.enabled]
        if not active:
            self.status_var.set("Capture and enable at least one button target first")
            return

        cfg = self._snapshot_config()
        self._save_targets_to_disk()
        self.stop_event.clear()
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.status_var.set(
            f"Watching {len(active)} target(s) [{cfg.click_behavior}] — keep using your browser (F9/ESC stops)"
        )
        self._update_mini_summary()

        self.worker_thread = threading.Thread(
            target=self._worker_loop,
            args=(cfg, list(active)),
            daemon=True,
        )
        self.worker_thread.start()

    def stop_clicking(self) -> None:
        self.stop_event.set()
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        if self.targets:
            self.status_var.set("Stopped (Press F9 or Start to resume)")
        self._update_mini_summary()

    def _set_status_async(self, text: str) -> None:
        self.root.after(0, lambda: self.status_var.set(text))

    def _increment_clicks_async(self, tid: str) -> None:
        def _inc() -> None:
            self.click_count += 1
            self.count_var.set(f"Clicks: {self.click_count}")
            for i, t in enumerate(self.targets):
                if t.tid == tid:
                    t.clicks += 1
                    break
            self._refresh_target_list(self._selected_target_index())

        self.root.after(0, _inc)

    def _perform_click(
        self, x: int, y: int, cfg: ClickerConfig, target: ClickTarget
    ) -> str:
        """Execute click with browser cursor & window focus preservation."""
        if cfg.click_behavior == "background_window":
            wid = self.locked_window_id or target.window_id
            if send_background_click(x, y, cfg.click_type, target_wid=wid):
                return "bg"

        prev_pos = self.mouse_ctrl.position
        prev_wid = get_active_window_id() if cfg.click_behavior == "smart_refocus" else None

        self.mouse_ctrl.position = (x, y)
        if cfg.click_type == "right":
            self.mouse_ctrl.click(mouse.Button.right, 1)
        elif cfg.click_type == "double":
            self.mouse_ctrl.click(mouse.Button.left, 2)
        else:
            self.mouse_ctrl.click(mouse.Button.left, 1)

        if cfg.click_behavior == "smart_refocus":
            time.sleep(0.02)
            self.mouse_ctrl.position = prev_pos
            if prev_wid:
                activate_window_id(prev_wid)
            return "refocus"
        return "direct"

    def _worker_loop(self, cfg: ClickerConfig, active_targets: List[ClickTarget]) -> None:
        last_click_time: Dict[str, float] = {}
        clicked_this_app: Dict[str, bool] = {}
        last_mouse_pos = self.mouse_ctrl.position
        last_move_ts = time.monotonic()
        last_status = ""

        def update_status(msg: str) -> None:
            nonlocal last_status
            if msg != last_status:
                last_status = msg
                self._set_status_async(msg)

        try:
            with mss.mss() as sct:
                while not self.stop_event.is_set():
                    cur_pos = self.mouse_ctrl.position
                    cur_x, cur_y = cur_pos
                    now = time.monotonic()

                    if abs(cur_x - last_mouse_pos[0]) > 2 or abs(cur_y - last_mouse_pos[1]) > 2:
                        last_mouse_pos = cur_pos
                        last_move_ts = now

                    if cfg.corner_failsafe and cur_x <= 2 and cur_y <= 2:
                        update_status("Stopped by corner failsafe (0, 0)")
                        self.root.after(0, self.stop_clicking)
                        break

                    # If user is actively moving the mouse inside their browser, skip click
                    # briefly until hand pauses (unless background X11 mode with zero cursor move).
                    user_busy = (
                        cfg.click_behavior != "background_window"
                        and cfg.idle_guard_ms > 0
                        and ((now - last_move_ts) * 1000.0) < cfg.idle_guard_ms
                    )

                    # Grab full display once per scan tick when all targets use fullscreen,
                    # otherwise grab targeted region per target.
                    full_shot = None
                    if cfg.scope == "fullscreen":
                        full_box = sct.monitors[0]
                        full_shot = (full_box, np.asarray(sct.grab(full_box))[:, :, :3])

                    for t in active_targets:
                        if self.stop_event.is_set():
                            break
                        if full_shot is not None:
                            grab_box, bgr = full_shot
                        else:
                            mon = self._find_monitor_for_point(sct, t.captured_xy[0], t.captured_xy[1])
                            r = cfg.region_radius
                            left = max(mon["left"], t.captured_xy[0] - r)
                            top = max(mon["top"], t.captured_xy[1] - r)
                            right = min(mon["left"] + mon["width"], t.captured_xy[0] + r)
                            bottom = min(mon["top"] + mon["height"], t.captured_xy[1] + r)
                            grab_box = {
                                "left": int(left), "top": int(top),
                                "width": max(1, int(right - left)), "height": max(1, int(bottom - top)),
                            }
                            bgr = np.asarray(sct.grab(grab_box))[:, :, :3]

                        if t.mode == "color":
                            match: MatchResult = find_color_target(
                                bgr[:, :, ::-1],
                                t.target_rgb,
                                tolerance=cfg.tolerance,
                                anchor_xy=t.captured_xy,
                                offset_x=grab_box["left"],
                                offset_y=grab_box["top"],
                            )
                        else:
                            match = find_image_target(
                                bgr,
                                t.template_bgr,
                                threshold=cfg.threshold,
                                offset_x=grab_box["left"],
                                offset_y=grab_box["top"],
                            )

                        if match.found:
                            if user_busy:
                                update_status(f"Found '{t.label}' — waiting for mouse pause to avoid interrupting browser")
                                continue
                            prev_click = last_click_time.get(t.tid, 0.0)
                            if cfg.trigger_mode == "once_per_appearance":
                                if not clicked_this_app.get(t.tid, False):
                                    how = self._perform_click(match.x, match.y, cfg, t)
                                    clicked_this_app[t.tid] = True
                                    last_click_time[t.tid] = time.monotonic()
                                    last_mouse_pos = self.mouse_ctrl.position
                                    self._increment_clicks_async(t.tid)
                                    update_status(f"Clicked '{t.label}' ({match.x},{match.y}) [{how}]")
                            elif (now - prev_click) >= cfg.click_cooldown:
                                how = self._perform_click(match.x, match.y, cfg, t)
                                last_click_time[t.tid] = time.monotonic()
                                last_mouse_pos = self.mouse_ctrl.position
                                self._increment_clicks_async(t.tid)
                                update_status(
                                    f"Clicked '{t.label}' ({match.x},{match.y}) conf={match.confidence:.2f} [{how}]"
                                )
                        else:
                            clicked_this_app[t.tid] = False

                    if self.stop_event.wait(cfg.scan_interval):
                        break
        except Exception as exc:
            self._set_status_async(f"Worker error: {exc}")
            self.root.after(0, self.stop_clicking)

    def on_close(self) -> None:
        self.stop_event.set()
        self._save_targets_to_disk()
        if self.countdown_job is not None:
            self.root.after_cancel(self.countdown_job)
        if self.key_listener is not None:
            self.key_listener.stop()
        self.root.destroy()


def main() -> None:
    enable_windows_dpi_awareness()
    root = tk.Tk()
    VisualAutoClickerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
