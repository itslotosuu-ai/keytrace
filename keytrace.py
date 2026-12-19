import csv
import ctypes
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from datetime import datetime
import json
import threading
import sys
from pathlib import Path
import pygame
from diagnostics import collect_diagnostics

# Reads Windows virtual-key state only. Typed text is never recorded.
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
POLL_MS = 10
SUSPECT_SECONDS = 1.5
MAX_EVENTS = 100000

SPECIAL = {
    0x08:"Backspace",0x09:"Tab",0x0D:"Enter",0x10:"Shift",0x11:"Ctrl",0x12:"Alt",
    0x13:"Pause",0x14:"Caps Lock",0x1B:"Esc",0x20:"Space",0x21:"Page Up",
    0x22:"Page Down",0x23:"End",0x24:"Home",0x25:"Left",0x26:"Up",0x27:"Right",
    0x28:"Down",0x2C:"Print Screen",0x2D:"Insert",0x2E:"Delete",
    0x5B:"Left Win",0x5C:"Right Win",0x5D:"Menu",0x90:"Num Lock",0x91:"Scroll Lock",
    0xA0:"Left Shift",0xA1:"Right Shift",0xA2:"Left Ctrl",0xA3:"Right Ctrl",
    0xA4:"Left Alt",0xA5:"Right Alt",
    0xBA:"OEM ;",0xBB:"OEM +",0xBC:"OEM ,",0xBD:"OEM -",0xBE:"OEM .",
    0xBF:"OEM /",0xC0:"OEM grave",0xDB:"OEM [",0xDC:"OEM backslash",
    0xDD:"OEM ]",0xDE:"OEM quote",
}
for i in range(10):
    SPECIAL[0x60+i] = f"NumPad {i}"
    SPECIAL[0x30+i] = str(i)
for i in range(26):
    SPECIAL[0x41+i] = chr(65+i)
for i in range(1, 25):
    SPECIAL[0x6F+i] = f"F{i}"

EXCLUDED = {0x01,0x02,0x03,0x04,0x05,0x06,0x07,0x0A,0x0B,0x0E,0x0F,
            0x16,0x18,0x1A,0x3A,0x3B,0x3C,0x3D,0x3E,0x3F,0x40,0x5E,
            0x88,0x89,0x8A,0x8B,0x8C,0x8D,0x8E,0x8F,0x97,0x98,0x99,
            0x9A,0x9B,0x9C,0x9D,0x9E,0x9F,0xB8,0xB9}
# Only modifier keys are monitored for stuck-key alerts.
# Left and right variants are tracked separately for accurate diagnosis.
KEYS = {
    0xA0: "Left Shift",
    0xA1: "Right Shift",
    0xA2: "Left Ctrl",
    0xA3: "Right Ctrl",
    0xA4: "Left Alt",
    0xA5: "Right Alt",
}

class KeyTrace:
    def __init__(self, root):
        self.root = root
        self.root.title("KeyTrace - Full Keyboard Diagnostics")
        self.root.geometry("940x650")
        self.root.minsize(760, 500)
        self.running = False
        self.previous = {vk: False for vk in KEYS}
        self.pressed_at = {}
        self.warned = set()
        self.suspects = set()
        self.capture_active = False
        self.events = []
        self.last_poll = None
        self.music_enabled = tk.BooleanVar(value=True)
        self.music_event = threading.Event()
        self.music_playing = False
        self.music_path = Path(sys.executable).resolve().parent / "system_audio.mp3" if getattr(sys, "frozen", False) else Path(__file__).resolve().parent / "system_audio.mp3"
        self.music_error_logged = False
        self._build_ui()
        # Owner shortcut: Ctrl+Alt+M toggles the optional alert sound.
        self.root.bind_all("<Control-Alt-m>", self._toggle_music)
        self.root.bind_all("<Control-Alt-M>", self._toggle_music)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text="KeyTrace", font=("Segoe UI", 19, "bold")).pack(side="left")
        self.status = ttk.Label(top, text="Stopped", foreground="gray")
        self.status.pack(side="right")
        controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        controls.pack(fill="x")
        self.start_button = ttk.Button(controls, text="Start full scan", command=self.start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(controls, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        ttk.Button(controls, text="Export CSV", command=self.export_csv).pack(side="left")
        ttk.Button(controls, text="Clear log", command=self.clear).pack(side="left", padx=8)
        ttk.Button(controls, text="Deep scan + report", command=self.deep_scan).pack(side="left", padx=8)
        info = ttk.LabelFrame(self.root, text="Live diagnostics", padding=9)
        info.pack(fill="x", padx=12, pady=4)
        self.down_label = ttk.Label(info, text="Keys currently down: none", wraplength=880)
        self.down_label.pack(anchor="w")
        self.stats = ttk.Label(info, text=f"Monitored modifier keys: {len(KEYS)} | Poll interval: {POLL_MS} ms")
        self.stats.pack(anchor="w", pady=(4,0))
        self.alert = ttk.Label(self.root, text="No suspected stuck keys.", foreground="green",
                               font=("Segoe UI", 11, "bold"))
        self.alert.pack(anchor="w", padx=14, pady=(9, 3))
        ttk.Label(self.root, text=(
            "Monitors only left/right Shift, Ctrl and Alt. Logs their DOWN/UP transitions and long holds, never the text typed. "
            "A warning means Windows still reports a key held after 1.5 seconds; this can be intentional. "
            "Tap a key once and release it during the test."
        ), wraplength=900).pack(anchor="w", padx=14, pady=(0, 8))
        frame = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        frame.pack(fill="both", expand=True)
        self.log = tk.Text(frame, height=20, wrap="none", font=("Consolas", 9))
        ys = ttk.Scrollbar(frame, orient="vertical", command=self.log.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=self.log.xview)
        self.log.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

    def add_event(self, key, event, details=""):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        if len(self.events) < MAX_EVENTS:
            self.events.append((stamp, key, event, details))
        self.log.insert("end", f"{stamp} | {key} | {event} | {details}\n")
        self.log.see("end")

    def start(self):
        if self.running:
            return
        self.running = True
        self.previous = {vk: False for vk in KEYS}
        self.pressed_at.clear()
        self.warned.clear()
        self.suspects.clear()
        self.last_poll = None
        self.status.config(text="Scanning", foreground="green")
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")
        self.add_event("SYSTEM", "SCAN_START", f"{len(KEYS)} virtual keys; poll={POLL_MS}ms")
        self.poll()

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.music_event.clear()
        self._stop_music()
        self.status.config(text="Stopped", foreground="gray")
        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")
        self.add_event("SYSTEM", "SCAN_STOP")

    def poll(self):
        if not self.running:
            return
        now = time.monotonic()
        if self.last_poll is not None:
            gap_ms = (now - self.last_poll) * 1000
            if gap_ms > POLL_MS * 4:
                self.add_event("SYSTEM", "POLL_DELAY", f"poll gap {gap_ms:.1f}ms")
        self.last_poll = now
        down_names = []
        for vk, name in KEYS.items():
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            was_down = self.previous[vk]
            if down:
                down_names.append(name)
            if down and not was_down:
                self.pressed_at[vk] = now
                self.warned.discard(vk)
                self.suspects.discard(vk)
                self.add_event(name, "DOWN", f"VK=0x{vk:02X}")
            elif was_down and not down:
                started = self.pressed_at.pop(vk, now)
                self.warned.discard(vk)
                self.suspects.discard(vk)
                self.add_event(name, "UP", f"held {now-started:.3f}s; VK=0x{vk:02X}")
            if down and vk in self.pressed_at:
                duration = now - self.pressed_at[vk]
                if duration >= SUSPECT_SECONDS and vk not in self.warned:
                    self.warned.add(vk)
                    self.suspects.add(vk)
                    self.add_event(name, "POSSIBLE_STUCK",
                                   f"Windows reports DOWN for {duration:.2f}s; VK=0x{vk:02X}")
            self.previous[vk] = down
        self.down_label.config(text="Keys currently down: " + (", ".join(down_names) if down_names else "none"))
        self._sync_music()
        if self.suspects:
            names = [KEYS[vk] for vk in sorted(self.suspects)]
            self.alert.config(text="POSSIBLE STUCK: " + ", ".join(names), foreground="red")
        else:
            self.alert.config(text="No suspected stuck keys.", foreground="green")

        # Trigger only after three keys have each exceeded the long-hold threshold.
        if len(self.suspects) >= 3 and not self.capture_active:
            self.capture_active = True
            captured = ", ".join(KEYS[vk] for vk in sorted(self.suspects))
            self.add_event("SYSTEM", "EMERGENCY_CAPTURE",
                           f"3+ possible stuck keys detected: {captured}")
            self.root.deiconify()
            self.root.state("normal")
            self.root.attributes("-fullscreen", True)
            self.root.lift()
            self.root.focus_force()
            self.alert.config(text="EMERGENCY CAPTURE: " + captured, foreground="red")
        elif len(self.suspects) < 3:
            self.capture_active = False

        self.root.after(POLL_MS, self.poll)

    def _toggle_music(self, _event=None):
        self.music_enabled.set(not self.music_enabled.get())
        if not self.music_enabled.get():
            self.music_event.clear()
            self._stop_music()

    def _sync_music(self):
        should_play = self.running and self.music_enabled.get() and bool(self.suspects)
        if should_play:
            self._start_music()
        else:
            self._stop_music()

    def _start_music(self):
        if self.music_playing or not self.music_path.is_file():
            if not self.music_path.is_file() and not self.music_error_logged:
                self.add_event("AUDIO", "FILE_NOT_FOUND",
                               f"Place system_audio.mp3 beside KeyTrace.exe: {self.music_path}")
                self.music_error_logged = True
            return
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(str(self.music_path))
            pygame.mixer.music.play(-1)
            self.music_playing = True
            self.add_event("AUDIO", "PLAY", "system_audio.mp3")
        except Exception as exc:
            self.add_event("AUDIO", "PLAY_ERROR", str(exc))
            self.music_error_logged = True

    def _stop_music(self):
        if self.music_playing:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
            self.music_playing = False

    def export_csv(self):
        if not self.events:
            messagebox.showinfo("KeyTrace", "No events to export.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                    filetypes=[("CSV files", "*.csv")], initialfile="keytrace-full-log.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(["timestamp", "key", "event", "details"])
            writer.writerows(self.events)
        messagebox.showinfo("KeyTrace", f"Log saved to:\n{path}")

    def deep_scan(self):
        self.status.config(text="Collecting diagnostics...", foreground="blue")
        recent = list(self.events[-200:])
        def worker():
            report = collect_diagnostics(recent)
            self.root.after(0, lambda: self._save_diagnostic_report(report))
        threading.Thread(target=worker, daemon=True).start()

    def _save_diagnostic_report(self, report):
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".json",
            filetypes=[("JSON report", "*.json"), ("Text report", "*.txt")],
            initialfile="keytrace-deep-scan.json")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(report, f, ensure_ascii=False, indent=2, default=str)
                messagebox.showinfo("KeyTrace", f"Diagnostic report saved to:\\n{path}")
            except Exception as exc:
                messagebox.showerror("KeyTrace", str(exc))
        self.status.config(text="Scanning" if self.running else "Stopped",
                           foreground="green" if self.running else "gray")

    def clear(self):
        self.events.clear()
        self.log.delete("1.0", "end")

    def close(self):
        self.running = False
        self.music_event.clear()
        self._stop_music()
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = KeyTrace(root)
    root.mainloop()
