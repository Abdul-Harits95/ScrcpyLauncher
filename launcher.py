"""Scrcpy Launcher v2.0 - GUI mirroring tanpa terminal.

Perbaikan v2.0 (crash/freeze saat main):
- Output scrcpy ditulis ke launcher.log, bukan dibuang, jadi sebab crash
  kelihatan dan baris error terakhir ditampilkan di status.
- Codec dipaksa h264 (jalur encoder paling kompatibel) dan opsi
  Mode stabil menambah --display-buffer=50 untuk meredam freeze/jitter.
- Preset Lancar/Tajam, watchdog yang membedakan stop manual vs crash,
  dan stop yang membunuh proses dengan bersih (terminate -> kill).
- Path modul Charge Switch dicari di nama baru (chargeswitch/switch.sh)
  lalu nama lama (chgswitch/chg.sh).
- Tidak ada polling adb berkala selama mirroring; baterai/suhu hanya
  dicek saat Refresh, supaya adb tidak berebut dengan stream.
"""

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

VERSION = "2.0"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
SCRCPY = os.path.join(BASE, "scrcpy.exe")
ADB = os.path.join(BASE, "adb.exe")
FASTBOOT = os.path.join(BASE, "fastboot.exe")
SETTINGS = os.path.join(BASE, "launcher-settings.json")
LOG = os.path.join(BASE, "launcher.log")
# Modul baru dulu, modul lama sebagai cadangan.
CHARGE_PATHS = (
    "/data/adb/modules/chargeswitch/switch.sh",
    "/data/adb/modules/chgswitch/chg.sh",
)

DEFAULTS = {
    "screen_off": True, "stay_awake": True, "no_audio": True, "no_control": False,
    "max_size": "1024", "bitrate": "8M", "fps": "30",
    "auto_charge": False, "stable": True, "record": False,
    "always_top": False, "wifi_ip": "",
}

# Palet UI gelap sesuai preview yang disetujui BOS.
BG = "#17181c"
CARD = "#1e2026"
BORDER = "#2c2e35"
TEXT = "#e8e9ec"
MUTED = "#9aa0ab"
GREEN = "#3fb96b"
RED = "#e06c5f"


def run_adb(args, timeout=15):
    r = subprocess.run([ADB] + args, capture_output=True, text=True, timeout=timeout,
                       creationflags=NO_WINDOW, cwd=BASE)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def kv(text):
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_devices(out):
    """Hasil `adb devices -l` -> list dict serial/state/model/label."""
    devices = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = ""
        for p in parts[2:]:
            if p.startswith("model:"):
                model = p[6:].replace("_", " ")
        name = model or serial
        if state == "device":
            label = "%s (%s)" % (name, serial)
        elif state == "unauthorized":
            label = "%s (%s) - belum diizinkan, cek popup di HP" % (name, serial)
        elif state == "offline":
            label = "%s (%s) - offline, cabut-colok kabel" % (name, serial)
        else:
            label = "%s (%s) - %s" % (name, serial, state)
        devices.append({"serial": serial, "state": state, "model": name, "label": label})
    return devices


def log_tail(max_lines=40):
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip() for l in f.readlines() if l.strip()]
        return lines[-max_lines:]
    except Exception:
        return []


def last_error_line():
    lines = log_tail()
    for line in reversed(lines):
        low = line.lower()
        if any(w in low for w in ("error", "failed", "exception", "could not", "unable", "denied")):
            return line.strip()[:160]
    return lines[-1].strip()[:160] if lines else ""


class App:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.log_file = None
        self.user_stop = False
        self.closing = False
        self.devices = []
        self.q = queue.Queue()
        self.cfg = dict(DEFAULTS)
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                self.cfg.update(json.load(f))
        except Exception:
            pass

        root.title("Scrcpy Launcher v%s" % VERSION)
        root.configure(bg=BG)
        root.minsize(720, 600)
        self._style()

        # Header: titik status + judul + versi
        head = tk.Frame(root, bg=BG)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(14, 4))
        self.dot = tk.Label(head, text="●", fg=MUTED, bg=BG, font=("Segoe UI", 11))
        self.dot.pack(side="left")
        tk.Label(head, text=" Scrcpy Launcher", fg=TEXT, bg=BG,
                 font=("Segoe UI", 13, "bold")).pack(side="left")
        tk.Label(head, text=" v%s" % VERSION, fg=MUTED, bg=BG,
                 font=("Segoe UI", 10)).pack(side="left")

        left = tk.Frame(root, bg=BG)
        left.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=8)
        side = tk.Frame(root, bg=BG)
        side.grid(row=1, column=1, sticky="ns", padx=(8, 16), pady=8)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        # Kartu perangkat
        f = self._card(left, "Perangkat")
        self.dev_name = tk.Label(f, text="Belum ada perangkat", fg=TEXT, bg=CARD,
                                 font=("Segoe UI", 11, "bold"), anchor="w")
        self.dev_name.pack(fill="x", padx=14, pady=(2, 0))
        self.dev_info = tk.Label(f, text="Colok HP, aktifkan USB debugging, lalu Refresh",
                                 fg=MUTED, bg=CARD, font=("Segoe UI", 9), anchor="w")
        self.dev_info.pack(fill="x", padx=14, pady=(0, 8))
        row = tk.Frame(f, bg=CARD)
        row.pack(fill="x", padx=14, pady=(0, 12))
        self.dev = ttk.Combobox(row, state="readonly")
        self.dev.pack(side="left", fill="x", expand=True)
        self.dev.bind("<<ComboboxSelected>>", lambda e: self._show_selected())
        ttk.Button(row, text="Refresh", command=self.refresh_devices).pack(side="left", padx=(8, 0))

        # Kartu opsi
        o = self._card(left, "Opsi mirroring")
        self.v = {k: tk.BooleanVar(value=bool(self.cfg[k])) for k in
                  ("screen_off", "stay_awake", "no_audio", "no_control",
                   "auto_charge", "stable", "record", "always_top")}
        for key, label in (
            ("screen_off", "Layar HP mati saat mirroring"),
            ("stay_awake", "Layar tetap menyala (stay awake)"),
            ("no_audio", "Tanpa audio"),
            ("no_control", "Tanpa kontrol (hanya lihat)"),
            ("stable", "Mode stabil (buffer 50ms, anti freeze)"),
            ("record", "Rekam ke file MP4 di folder ini"),
            ("always_top", "Jendela launcher selalu di atas"),
            ("auto_charge", "Matikan pengisian saat mulai, hidupkan lagi saat stop"),
        ):
            cmd = self._apply_top if key == "always_top" else None
            tk.Checkbutton(o, text=label, variable=self.v[key], command=cmd,
                           bg=CARD, fg=TEXT, selectcolor=BG, activebackground=CARD,
                           activeforeground=TEXT, font=("Segoe UI", 10),
                           anchor="w").pack(fill="x", padx=12, pady=1)
        grid = tk.Frame(o, bg=CARD)
        grid.pack(fill="x", padx=14, pady=(8, 4))
        self.max_size = self._combo(grid, 0, "Resolusi maks",
                                    ["0", "1920", "1280", "1024", "800"], self.cfg["max_size"])
        self.bitrate = self._combo(grid, 1, "Bitrate",
                                   ["2M", "4M", "8M", "16M"], self.cfg["bitrate"])
        self.fps = self._combo(grid, 2, "FPS maks",
                               ["15", "30", "60"], self.cfg["fps"])
        presets = tk.Frame(o, bg=CARD)
        presets.pack(fill="x", padx=14, pady=(4, 12))
        ttk.Button(presets, text="Preset Lancar (800/4M/30)",
                   command=lambda: self.preset("800", "4M", "30")).pack(side="left")
        ttk.Button(presets, text="Preset Tajam (1280/8M/60)",
                   command=lambda: self.preset("1280", "8M", "60")).pack(side="left", padx=(8, 0))

        # Tombol utama
        b = tk.Frame(left, bg=BG)
        b.pack(fill="x", pady=(2, 12))
        self.start_btn = tk.Button(b, text="Mulai mirroring", command=self.start,
                                   bg=TEXT, fg=BG, activebackground="#ffffff",
                                   font=("Segoe UI", 11, "bold"), relief="flat",
                                   padx=16, pady=10, cursor="hand2")
        self.start_btn.pack(side="left", fill="x", expand=True)
        self.stop_btn = tk.Button(b, text="Stop", command=self.stop, state="disabled",
                                  bg=BG, fg=MUTED, activebackground=CARD,
                                  font=("Segoe UI", 11), relief="flat",
                                  highlightbackground=BORDER, highlightthickness=1,
                                  padx=16, pady=10, cursor="hand2")
        self.stop_btn.pack(side="left", padx=(8, 0))

        # Kartu pengisian
        c = self._card(left, "Pengisian baterai (butuh modul Charge Switch)")
        self.chg_label = tk.Label(c, text="Belum dicek", fg=MUTED, bg=CARD,
                                  font=("Segoe UI", 10), anchor="w")
        self.chg_label.pack(fill="x", padx=14, pady=(2, 8))
        crow = tk.Frame(c, bg=CARD)
        crow.pack(fill="x", padx=14, pady=(0, 12))
        for label, act in (("Data only", "dataonly"), ("Normal", "normal"),
                           ("Cek status", "status")):
            ttk.Button(crow, text=label,
                       command=lambda a=act: self.charge(a)).pack(side="left", padx=(0, 8))

        # Sidebar daya & boot
        self._side_title(side, "Daya & Boot")
        for label, act in (
            ("Fastboot (bootloader)", "bootloader"),
            ("Fastboot reboot", "fb_reboot"),
            ("Recovery", "recovery"),
            ("Mulai ulang", "reboot"),
            ("Mulai ulang soft", "softreboot"),
            ("Mati daya", "poweroff"),
        ):
            btn = tk.Button(side, text=label, command=lambda a=act: self.power(a),
                            bg=CARD, fg=RED if act == "poweroff" else TEXT,
                            activebackground=BORDER, activeforeground=TEXT,
                            font=("Segoe UI", 10), relief="flat", anchor="w",
                            highlightbackground=BORDER, highlightthickness=1,
                            padx=12, pady=7, cursor="hand2", width=20)
            btn.pack(fill="x", pady=(0, 8))

        # Sidebar nirkabel
        self._side_title(side, "Nirkabel")
        self.wifi_ip = tk.Entry(side, bg=CARD, fg=TEXT, insertbackground=TEXT,
                                relief="flat", highlightbackground=BORDER,
                                highlightthickness=1, font=("Segoe UI", 10))
        self.wifi_ip.insert(0, self.cfg.get("wifi_ip", ""))
        self.wifi_ip.pack(fill="x", ipady=6, pady=(0, 8))
        tk.Label(side, text="IP HP, contoh 192.168.1.5", fg=MUTED, bg=BG,
                 font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(0, 8))
        tk.Button(side, text="Sambung WiFi", command=self.connect_wifi,
                  bg=CARD, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                  font=("Segoe UI", 10), relief="flat", anchor="w",
                  highlightbackground=BORDER, highlightthickness=1,
                  padx=12, pady=7, cursor="hand2", width=20).pack(fill="x")

        # Footer status
        self.status = tk.Label(root, text="", fg=MUTED, bg=BG, font=("Segoe UI", 9),
                               anchor="w", wraplength=680, justify="left")
        self.status.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(2, 14))

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._apply_top()
        if not (os.path.isfile(SCRCPY) and os.path.isfile(ADB)):
            messagebox.showerror("File tidak ditemukan",
                "scrcpy.exe dan adb.exe tidak ada di folder ini:\n%s\n\n"
                "Taruh launcher ini di dalam folder scrcpy." % BASE)
        self.refresh_devices()
        self.poll()

    # ---------- tampilan ----------
    def _style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton", background=CARD, foreground=TEXT,
                        bordercolor=BORDER, focusthickness=1, focuscolor=GREEN,
                        font=("Segoe UI", 10), padding=(10, 6))
        style.map("TButton", background=[("active", BORDER)],
                  foreground=[("disabled", MUTED)])
        style.configure("TCombobox", fieldbackground=CARD, background=CARD,
                        foreground=TEXT, bordercolor=BORDER, arrowcolor=MUTED,
                        font=("Segoe UI", 10))
        style.map("TCombobox", fieldbackground=[("readonly", CARD)],
                  foreground=[("readonly", TEXT)])

    def _card(self, parent, title):
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        outer.pack(fill="x", pady=(0, 12))
        tk.Label(outer, text=title.upper(), fg=MUTED, bg=CARD,
                 font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(10, 6))
        return outer

    def _side_title(self, parent, title):
        tk.Label(parent, text=title.upper(), fg=MUTED, bg=BG,
                 font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(6, 8))

    def _combo(self, parent, col, label, values, current):
        tk.Label(parent, text=label, fg=MUTED, bg=CARD,
                 font=("Segoe UI", 9)).grid(row=0, column=col, sticky="w", padx=(0, 16))
        box = ttk.Combobox(parent, values=values, width=9)
        box.set(current)
        box.grid(row=1, column=col, sticky="w", padx=(0, 16), pady=(2, 0))
        return box

    def _apply_top(self):
        try:
            self.root.attributes("-topmost", bool(self.v["always_top"].get()))
        except Exception:
            pass

    # ---------- util ----------
    def selected(self):
        label = self.dev.get()
        for d in self.devices:
            if d["label"] == label:
                return d
        return None

    def serial(self):
        d = self.selected()
        return d["serial"] if d else ""

    def adb_args(self):
        s = self.serial()
        return ["-s", s] if s else []

    def set_status(self, text):
        self.status.config(text=text)

    def save(self):
        self.cfg.update({k: bool(v.get()) for k, v in self.v.items()})
        self.cfg.update({"max_size": self.max_size.get(), "bitrate": self.bitrate.get(),
                         "fps": self.fps.get(), "wifi_ip": self.wifi_ip.get().strip()})
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=2)
        except Exception:
            pass

    def preset(self, size, bitrate, fps):
        self.max_size.set(size)
        self.bitrate.set(bitrate)
        self.fps.set(fps)
        self.save()
        self.set_status("Preset dipakai: resolusi %s, bitrate %s, FPS %s. "
                        "Kalau masih freeze, coba kabel USB lain/port lain." % (size, bitrate, fps))

    # ---------- perangkat ----------
    def refresh_devices(self):
        def work():
            try:
                _, out = run_adb(["devices", "-l"])
                devices = parse_devices(out)
                battery = ""
                ready = [d for d in devices if d["state"] == "device"]
                if ready:
                    try:
                        _, bout = run_adb(["-s", ready[0]["serial"], "shell",
                                           "dumpsys", "battery"], timeout=10)
                        level = re.search(r"level:\s*(\d+)", bout)
                        temp = re.search(r"temperature:\s*(\d+)", bout)
                        bits = []
                        if level:
                            bits.append("baterai %s%%" % level.group(1))
                        if temp:
                            bits.append("%.1f°C" % (int(temp.group(1)) / 10))
                        battery = " · ".join(bits)
                    except Exception:
                        battery = ""
                self.q.put(("devices", (devices, battery)))
            except Exception as e:
                self.q.put(("status", "Gagal menjalankan adb: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    def _show_selected(self, battery=""):
        d = self.selected()
        if not d:
            self.dot.config(fg=MUTED)
            self.dev_name.config(text="Belum ada perangkat")
            self.dev_info.config(text="Colok HP, aktifkan USB debugging, lalu Refresh")
            return
        self.dev_name.config(text=d["model"])
        if d["state"] == "device":
            self.dot.config(fg=GREEN)
            kind = "WiFi" if ":" in d["serial"] else "USB"
            info = kind + (" · " + battery if battery else "")
            self.dev_info.config(text=info + " · " + d["serial"])
        else:
            self.dot.config(fg=RED)
            self.dev_info.config(text=d["label"].split(" - ", 1)[-1])

    def connect_wifi(self):
        ip = self.wifi_ip.get().strip()
        if not ip:
            self.set_status("Isi IP HP dulu. Lihat di Pengaturan HP > Tentang > Status, "
                            "atau adb tcpip 5555 sekali lewat kabel.")
            return
        if ":" not in ip:
            ip = ip + ":5555"
        self.save()
        self.set_status("Menyambung ke %s..." % ip)

        def work():
            try:
                _, out = run_adb(["connect", ip], timeout=12)
                text = out.strip()
                if "connected to" in text or "already connected" in text:
                    self.q.put(("status", "Tersambung WiFi ke %s." % ip))
                    self.q.put(("refresh", None))
                else:
                    self.q.put(("status",
                                "Gagal sambung WiFi: %s. Pastikan HP dan PC satu WiFi, "
                                "dan adb tcpip 5555 sudah pernah dijalankan lewat kabel."
                                % (text[:120] or "tidak ada jawaban")))
            except Exception as e:
                self.q.put(("status", "Gagal sambung WiFi: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    # ---------- mirroring ----------
    def build_cmd(self):
        cmd = [SCRCPY] + self.adb_args()
        cmd.append("--video-codec=h264")
        if self.v["stable"].get():
            cmd.append("--display-buffer=50")
        if self.v["screen_off"].get():
            cmd.append("--turn-screen-off")
        if self.v["stay_awake"].get():
            cmd.append("--stay-awake")
        if self.v["no_audio"].get():
            cmd.append("--no-audio")
        if self.v["no_control"].get():
            cmd.append("--no-control")
        if self.max_size.get() not in ("", "0"):
            cmd += ["--max-size", self.max_size.get()]
        if self.bitrate.get():
            cmd += ["--video-bit-rate", self.bitrate.get()]
        if self.fps.get():
            cmd += ["--max-fps", self.fps.get()]
        record_name = ""
        if self.v["record"].get():
            record_name = "scrcpy-%s.mp4" % time.strftime("%Y%m%d-%H%M%S")
            cmd += ["--record", os.path.join(BASE, record_name)]
        return cmd, record_name

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        d = self.selected()
        if not d:
            messagebox.showwarning("Perangkat",
                "Tidak ada perangkat. Colok HP, aktifkan USB debugging, lalu klik Refresh.")
            return
        if d["state"] != "device":
            messagebox.showwarning("Perangkat belum siap", d["label"])
            return
        self.save()
        if self.v["auto_charge"].get():
            self.charge("dataonly")
        cmd, record_name = self.build_cmd()
        try:
            self.log_file = open(LOG, "a", encoding="utf-8", errors="replace")
            self.log_file.write("\n=== %s | %s ===\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(cmd)))
            self.log_file.flush()
            self.proc = subprocess.Popen(cmd, cwd=BASE, creationflags=NO_WINDOW,
                                         stdout=self.log_file, stderr=subprocess.STDOUT)
        except Exception as e:
            messagebox.showerror("Gagal", str(e))
            self._close_log()
            return
        self.user_stop = False
        self.start_btn.config(state="disabled", text="Mulai mirroring")
        self.stop_btn.config(state="normal")
        if record_name:
            self.set_status("Mirroring berjalan, merekam ke %s. Log: launcher.log" % record_name)
        else:
            self.set_status("Mirroring berjalan. Log: launcher.log")

    def _close_log(self):
        if self.log_file:
            try:
                self.log_file.close()
            except Exception:
                pass
            self.log_file = None

    def stop(self):
        proc = self.proc
        if not proc or proc.poll() is not None:
            return
        self.user_stop = True
        self.stop_btn.config(state="disabled")
        self.set_status("Menghentikan mirroring...")

        def work():
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def on_stopped(self, returncode):
        self._close_log()
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        if self.user_stop:
            self.start_btn.config(text="Mulai mirroring")
            self.set_status("Mirroring berhenti. Log: launcher.log")
        else:
            self.start_btn.config(text="Mulai lagi")
            err = last_error_line()
            self.set_status(
                "Mirroring berhenti sendiri (kode %s)%s. Klik Mulai lagi, "
                "atau pakai Preset Lancar kalau sering freeze. Detail di launcher.log."
                % (returncode, (": " + err) if err else ""))
        if self.v["auto_charge"].get():
            self.charge("normal")

    # ---------- pengisian ----------
    def charge(self, action):
        args = self.adb_args()
        if not args:
            self.set_status("Pilih perangkat dulu.")
            return
        self.chg_label.config(text="Memproses...")
        script = (
            'for p in %s; do if [ -f "$p" ]; then su -c "sh $p %s"; exit 0; fi; done; '
            'echo error=module_not_found'
        ) % (" ".join(CHARGE_PATHS), action)

        def work():
            try:
                _, out = run_adb(args + ["shell", script], timeout=25)
                self.q.put(("charge", out))
            except Exception as e:
                self.q.put(("charge", "error=%s" % e))
        threading.Thread(target=work, daemon=True).start()

    def show_charge(self, out):
        d = kv(out)
        if "mode" in d:
            mode = "Data only (tidak ngecas)" if d["mode"] == "dataonly" else "Normal (ngecas)"
            temp = ""
            try:
                temp = ", %.1f°C" % (int(d.get("temp", "")) / 10)
            except Exception:
                pass
            self.chg_label.config(text="%s | %s, %s%%%s" % (
                mode, d.get("batt", "?"), d.get("cap", "?"), temp))
        elif d.get("error") == "module_not_found":
            self.chg_label.config(text="Modul Charge Switch tidak ketemu di HP. "
                                       "Flash dulu module-nya, lalu Cek status lagi.")
        elif d.get("node") == "none":
            self.chg_label.config(text="Kernel tidak punya node pengisian yang dikenal.")
        else:
            self.chg_label.config(text="Gagal. Cek modul Charge Switch dan izin root untuk Shell.")
            self.set_status(out.strip()[:160])

    # ---------- daya & boot ----------
    POWER = {
        "bootloader": ("Masuk mode fastboot (bootloader)", ["reboot", "bootloader"]),
        "recovery": ("Masuk recovery", ["reboot", "recovery"]),
        "reboot": ("Mulai ulang HP", ["reboot"]),
        "softreboot": ("Mulai ulang soft (restart sistem Android)",
                       ["shell", 'su -c "setprop ctl.restart zygote || killall zygote"']),
        "poweroff": ("Matikan daya HP", ["shell", 'reboot -p || su -c "reboot -p"']),
    }

    def power(self, action):
        if action == "fb_reboot":
            fb = FASTBOOT if os.path.isfile(FASTBOOT) else shutil.which("fastboot")
            if not fb:
                messagebox.showinfo("fastboot.exe tidak ada",
                    "Tombol ini butuh fastboot.exe.\nTaruh fastboot.exe (dari Android platform-tools) "
                    "di folder yang sama dengan launcher ini.")
                return
            if not messagebox.askyesno("Konfirmasi", "Keluar dari fastboot dan boot normal (fastboot reboot)?"):
                return
            cmd, title = [fb, "reboot"], "fastboot reboot"
        else:
            title, args = self.POWER[action]
            if not self.adb_args():
                self.set_status("Pilih perangkat dulu (HP harus terdeteksi lewat adb).")
                return
            if not messagebox.askyesno("Konfirmasi", title + "?"):
                return
            cmd = [ADB] + self.adb_args() + args
        self.set_status(title + "...")

        def work():
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                                   creationflags=NO_WINDOW, cwd=BASE)
                out = ((r.stdout or "") + (r.stderr or "")).strip()
                self.q.put(("status", "%s: %s" % (
                    title, out[:100] if r.returncode else "perintah terkirim")))
            except Exception as e:
                self.q.put(("status", "%s gagal: %s" % (title, e)))
            self.q.put(("refresh", None))
        threading.Thread(target=work, daemon=True).start()

    # ---------- loop ----------
    def poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "devices":
                    devices, battery = data
                    self.devices = devices
                    labels = [d["label"] for d in devices]
                    self.dev["values"] = labels
                    if labels:
                        if self.dev.get() not in labels:
                            ready = [d["label"] for d in devices if d["state"] == "device"]
                            self.dev.set(ready[0] if ready else labels[0])
                        self._show_selected(battery)
                        ready_count = sum(1 for d in devices if d["state"] == "device")
                        self.set_status("%d perangkat siap, %d terdeteksi." % (
                            ready_count, len(devices)))
                    else:
                        self.dev.set("")
                        self._show_selected()
                        self.set_status("Tidak ada perangkat. Cek kabel dan USB debugging.")
                elif kind == "charge":
                    self.show_charge(data)
                elif kind == "status":
                    self.set_status(data)
                elif kind == "refresh":
                    self.root.after(4000, self.refresh_devices)
        except queue.Empty:
            pass
        if self.proc and self.proc.poll() is not None:
            returncode = self.proc.returncode
            self.proc = None
            self.on_stopped(returncode)
        if self.closing and not self.proc:
            self.root.destroy()
            return
        self.root.after(300, self.poll)

    def on_close(self):
        self.save()
        if self.proc and self.proc.poll() is None:
            self.closing = True
            self.stop()
            self.set_status("Menghentikan mirroring sebelum tutup...")
        else:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
