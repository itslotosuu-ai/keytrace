import csv
import ctypes
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from datetime import datetime

# Reads the key state reported by Windows. It cannot inspect keyboard wiring.
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

KEYS = {
    0xA0: "Left Shift", 0xA1: "Right Shift",
    0xA2: "Left Ctrl", 0xA3: "Right Ctrl",
    0xA4: "Left Alt", 0xA5: "Right Alt",
}
POLL_MS = 15
SUSPECT_SECONDS = 1.5

class KeyTrace:
    def __init__(self, root):
        self.root = root
        self.root.title("KeyTrace - Keyboard Diagnostics")
        self.root.geometry("800x560")
        self.root.minsize(680, 460)
        self.running = False
        self.previous = {vk: False for vk in KEYS}
        self.pressed_at = {}
        self.warned = set()
        self.suspects = {}
        self.events = []
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text="KeyTrace", font=("Segoe UI", 19, "bold")).pack(side="left")
        self.status = ttk.Label(top, text="Stopped", foreground="gray")
        self.status.pack(side="right")

        controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        controls.pack(fill="x")
        self.start_button = ttk.Button(controls, text="Start monitoring", command=self.start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(controls, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        ttk.Button(controls, text="Export CSV", command=self.export_csv).pack(side="left")
        ttk.Button(controls, text="Clear log", command=self.clear).pack(side="left", padx=8)

        state = ttk.LabelFrame(self.root, text="Live key states", padding=10)
        state.pack(fill="x", padx=12, pady=5)
        self.key_labels = {}
        for vk, name in KEYS.items():
            label = ttk.Label(state, text=f"{name}: UP", width=19)
            label.pack(side="left", padx=3, pady=5)
            self.key_labels[vk] = label

        self.alert = ttk.Label(self.root, text="No suspected stuck keys.", foreground="green",
                               font=("Segoe UI", 11, "bold"))
        self.alert.pack(anchor="w", padx=14, pady=(10, 3))
        ttk.Label(self.root, text=(
            "A red warning means Windows has reported a key as held for at least 1.5 seconds. "
            "This may be intentional. Release the key; if the warning remains, record the log."
        ), wraplength=750).pack(anchor="w", padx=14, pady=(0, 8))

        frame = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        frame.pack(fill="both", expand=True)
        self.log = tk.Text(frame, height=17, wrap="none", font=("Consolas", 9))
        scroll = ttk.Scrollbar(frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def add_event(self, key, event, details=""):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        self.events.append((stamp, key, event, details))
        self.log.insert("end", f"{stamp} | {key} | {event} | {details}\n")
        self.log.see("end")

    def start(self):
        if self.running:
            return
        self.running = True
        self.status.config(text="Monitoring", foreground="green")
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")
        self.add_event("SYSTEM", "START")
        self.poll()

    def stop(self):
        self.running = False
        self.status.config(text="Stopped", foreground="gray")
        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")
        self.add_event("SYSTEM", "STOP")

    def poll(self):
        if not self.running:
            return
        now = time.monotonic()
        for vk, name in KEYS.items():
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            was_down = self.previous[vk]

            if down and not was_down:
                self.pressed_at[vk] = now
                self.warned.discard(vk)
                self.suspects.pop(vk, None)
                self.add_event(name, "DOWN")
            elif was_down and not down:
                started = self.pressed_at.pop(vk, now)
                self.warned.discard(vk)
                self.suspects.pop(vk, None)
                self.add_event(name, "UP", f"held {now - started:.2f}s")

            if down and vk in self.pressed_at:
                duration = now - self.pressed_at[vk]
                if duration >= SUSPECT_SECONDS and vk not in self.warned:
                    self.warned.add(vk)
                    self.suspects[vk] = name
                    self.add_event(name, "POSSIBLE STUCK",
                                   f"Windows still reports key down after {duration:.1f}s")

            self.previous[vk] = down
            state = "CHECK" if vk in self.suspects else ("DOWN" if down else "UP")
            color = "red" if vk in self.suspects else ("orange" if down else "green")
            self.key_labels[vk].config(text=f"{name}: {state}", foreground=color)

        if self.suspects:
            self.alert.config(text="POSSIBLE STUCK KEY: " + ", ".join(self.suspects.values()),
                              foreground="red")
        else:
            self.alert.config(text="No suspected stuck keys.", foreground="green")
        self.root.after(POLL_MS, self.poll)

    def export_csv(self):
        if not self.events:
            messagebox.showinfo("KeyTrace", "No events to export.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                    filetypes=[("CSV files", "*.csv")], initialfile="keytrace-log.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(["timestamp", "key", "event", "details"])
            writer.writerows(self.events)
        messagebox.showinfo("KeyTrace", f"Log saved to:\n{path}")

    def clear(self):
        self.events.clear()
        self.log.delete("1.0", "end")

    def close(self):
        self.running = False
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = KeyTrace(root)
    root.mainloop()
