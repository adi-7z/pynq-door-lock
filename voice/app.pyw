import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from engine import Gate, microphones, record


class Window:
    def __init__(self, root, gate):
        self.root = root
        self.gate = gate
        self.enrolling = gate.profile() is None
        self.pin = ""
        self.busy = False
        self.results = queue.Queue()
        root.title("Voice Gate")
        root.configure(bg="#172b38")
        root.minsize(480, 490)
        root.columnconfigure(0, weight=1)
        header = tk.Frame(root, bg="#172b38", padx=28, pady=20)
        header.grid(sticky="ew")
        tk.Label(header, text="Voice Gate", font=("Segoe UI", 22, "bold"),
                 fg="white", bg="#172b38").pack(anchor="w")
        tk.Label(header, text="PYNQ-Z2  /  Four-button simulator", font=("Segoe UI", 11),
                 fg="#b0d7da", bg="#172b38").pack(anchor="w")
        body = ttk.Frame(root, padding=28)
        body.grid(sticky="nsew")
        root.rowconfigure(1, weight=1)
        self.heading = ttk.Label(body, font=("Segoe UI", 16, "bold"))
        self.heading.pack(anchor="w")
        self.prompt = ttk.Label(body, wraplength=415, font=("Segoe UI", 11))
        self.prompt.pack(anchor="w", pady=(5, 12))
        self.dots = ttk.Label(body, font=("Segoe UI", 21))
        self.dots.pack(anchor="w")
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(4, 12))
        self.keys = []
        for i in range(4):
            key = ttk.Button(buttons, text=f"BTN{i}", command=lambda n=i: self.press(str(n)))
            key.grid(row=0, column=i, sticky="ew", padx=2, ipady=6)
            buttons.columnconfigure(i, weight=1)
            self.keys.append(key)
            root.bind(str(i), lambda event, n=i: self.press(str(n)))
        self.clear = ttk.Button(body, text="Clear PIN", command=self.reset_pin)
        self.clear.pack(anchor="w")
        ttk.Separator(body).pack(fill="x", pady=16)
        ttk.Label(body, text="Microphone input").pack(anchor="w")
        self.devices = microphones()
        self.mic = ttk.Combobox(body, state="readonly", values=list(self.devices))
        self.mic.pack(fill="x", pady=4)
        if self.devices:
            self.mic.current(0)
        self.levels = queue.Queue()
        self.meter = ttk.Progressbar(body, maximum=80)
        self.meter.pack(fill="x", pady=(2, 10))
        self.action = ttk.Button(body, command=self.start)
        self.action.pack(fill="x", ipady=6)
        self.status = ttk.Label(body, wraplength=415, font=("Segoe UI", 11))
        self.status.pack(anchor="w", pady=(10, 0))
        self.refresh()

    def refresh(self):
        self.heading.configure(text="Enroll your voice" if self.enrolling else "Verify access")
        self.prompt.configure(text=("Choose" if self.enrolling else "Enter") +
                              " a four-press PIN using BTN0–BTN3. Repeats are allowed.")
        self.dots.configure(text=" ".join(["●"] * len(self.pin) + ["○"] * (4 - len(self.pin))))
        self.action.configure(text="Record enrollment" if self.enrolling else "Verify my voice",
                              state="normal" if len(self.pin) == 4 and not self.busy and self.devices else "disabled")
        self.mic.configure(state="disabled" if self.busy else "readonly")
        if not self.devices:
            self.status.configure(text="Connect a microphone and reopen Voice Gate.")
        for key in self.keys:
            key.configure(state="disabled" if self.busy or len(self.pin) == 4 else "normal")
        self.clear.configure(state="disabled" if self.busy else "normal")

    def press(self, digit):
        if not self.busy and len(self.pin) < 4:
            self.pin += digit
            self.status.configure(text="When ready, record five seconds of natural speech.")
            self.refresh()

    def reset_pin(self):
        self.pin = ""
        self.refresh()

    def start(self):
        if self.busy or len(self.pin) != 4:
            return
        if not self.enrolling and not self.gate.pin_ok(self.pin):
            self.status.configure(text="Access denied. Enter your PIN again.")
            self.reset_pin()
            return
        self.busy = True
        self.refresh()
        self.status.configure(text="Recording… Speak a full sentence in your usual voice.")
        threading.Thread(target=self.worker, args=(self.pin, self.enrolling, self.devices[self.mic.get()]),
                         daemon=True).start()
        self.root.after(100, self.finish)

    def worker(self, pin, enrolling, device):
        try:
            audio = record(device, self.levels.put)
            if enrolling:
                self.gate.enroll(pin, audio)
                message = "Profile saved. Enter the same PIN to try verification."
            elif self.gate.verify(pin, audio):
                message = "Access granted. PIN and voice matched."
            else:
                message = "Access denied. Voice did not match."
        except Exception as exc:
            message = f"Attempt stopped. {exc}"
        self.results.put(message)

    def finish(self):
        while not self.levels.empty():
            level = self.levels.get_nowait()
            self.meter.configure(value=max(0, level + 80))
        try:
            message = self.results.get_nowait()
        except queue.Empty:
            self.root.after(100, self.finish)
            return
        self.meter.configure(value=0)
        self.busy = False
        self.enrolling = self.gate.profile() is None
        self.reset_pin()
        self.status.configure(text=message)


if __name__ == "__main__":
    root = tk.Tk()
    Window(root, Gate(Path(os.environ["LOCALAPPDATA"]) / "PBLVoiceGate"))
    root.mainloop()
