import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
SCRCPY = os.path.join(BASE, "scrcpy.exe")
ADB = os.path.join(BASE, "adb.exe")
FASTBOOT = os.path.join(BASE, "fastboot.exe")
SETTINGS = os.path.join(BASE, "launcher-settings.json")
CHG = "/data/adb/modules/chgswitch/chg.sh"

DEFAULTS = {
    "screen_off": True, "stay_awake": True, "no_audio": True, "no_control": False,
    "max_size": "1024", "bitrate": "8M", "fps": "30",
    "auto_charge": False,
}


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


class App:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.q = queue.Queue()
        self.cfg = dict(DEFAULTS)
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                self.cfg.update(json.load(f))
        except Exception:
            pass

        root.title("Scrcpy Launcher")
        root.resizable(False, False)
        pad = {"padx": 10, "pady": 4}

        # Perangkat
        f = ttk.LabelFrame(root, text="Perangkat")
        f.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        self.dev = ttk.Combobox(f, state="readonly", width=34)
        self.dev.grid(row=0, column=0, **pad)
        ttk.Button(f, text="Refresh", command=self.refresh_devices).grid(row=0, column=1, **pad)

        # Opsi
        o = ttk.LabelFrame(root, text="Opsi mirroring")
        o.grid(row=1, column=0, sticky="ew", padx=10, pady=4)
        self.v = {
            "screen_off": tk.BooleanVar(value=self.cfg["screen_off"]),
            "stay_awake": tk.BooleanVar(value=self.cfg["stay_awake"]),
            "no_audio": tk.BooleanVar(value=self.cfg["no_audio"]),
            "no_control": tk.BooleanVar(value=self.cfg["no_control"]),
            "auto_charge": tk.BooleanVar(value=self.cfg["auto_charge"]),
        }
        ttk.Checkbutton(o, text="Layar HP mati saat mirroring", variable=self.v["screen_off"]).grid(row=0, column=0, columnspan=4, sticky="w", **pad)
        ttk.Checkbutton(o, text="Layar tetap menyala (stay awake)", variable=self.v["stay_awake"]).grid(row=1, column=0, columnspan=4, sticky="w", **pad)
        ttk.Checkbutton(o, text="Tanpa audio", variable=self.v["no_audio"]).grid(row=2, column=0, columnspan=4, sticky="w", **pad)
        ttk.Checkbutton(o, text="Tanpa kontrol (hanya lihat)", variable=self.v["no_control"]).grid(row=3, column=0, columnspan=4, sticky="w", **pad)
        ttk.Label(o, text="Resolusi maks").grid(row=4, column=0, sticky="w", **pad)
        self.max_size = ttk.Combobox(o, values=["0", "1920", "1280", "1024", "800"], width=7)
        self.max_size.set(self.cfg["max_size"]); self.max_size.grid(row=4, column=1, **pad)
        ttk.Label(o, text="Bitrate").grid(row=4, column=2, sticky="w", **pad)
        self.bitrate = ttk.Combobox(o, values=["2M", "4M", "8M", "16M"], width=7)
        self.bitrate.set(self.cfg["bitrate"]); self.bitrate.grid(row=4, column=3, **pad)
        ttk.Label(o, text="FPS maks").grid(row=5, column=0, sticky="w", **pad)
        self.fps = ttk.Combobox(o, values=["15", "30", "60"], width=7)
        self.fps.set(self.cfg["fps"]); self.fps.grid(row=5, column=1, **pad)
        ttk.Checkbutton(o, text="Matikan pengisian saat mulai, hidupkan lagi saat stop", variable=self.v["auto_charge"]).grid(row=6, column=0, columnspan=4, sticky="w", **pad)

        # Tombol utama
        b = ttk.Frame(root)
        b.grid(row=2, column=0, sticky="ew", padx=10, pady=6)
        self.start_btn = ttk.Button(b, text="Mulai mirroring", command=self.start)
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.stop_btn = ttk.Button(b, text="Stop", command=self.stop, state="disabled")
        self.stop_btn.grid(row=0, column=1, sticky="ew")
        b.columnconfigure(0, weight=2); b.columnconfigure(1, weight=1)

        # Pengisian
        c = ttk.LabelFrame(root, text="Pengisian baterai (butuh modul Charge Switch)")
        c.grid(row=3, column=0, sticky="ew", padx=10, pady=4)
        self.chg_label = ttk.Label(c, text="Belum dicek")
        self.chg_label.grid(row=0, column=0, columnspan=3, sticky="w", **pad)
        ttk.Button(c, text="Data only", command=lambda: self.charge("dataonly")).grid(row=1, column=0, **pad)
        ttk.Button(c, text="Normal", command=lambda: self.charge("normal")).grid(row=1, column=1, **pad)
        ttk.Button(c, text="Cek status", command=lambda: self.charge("status")).grid(row=1, column=2, **pad)

        # Sidebar kanan: daya & boot
        side = ttk.LabelFrame(root, text="Daya & Boot")
        side.grid(row=0, column=1, rowspan=4, sticky="ns", padx=(0, 10), pady=(10, 4))
        for i, (label, act) in enumerate([
            ("Fastboot\n(bootloader)", "bootloader"),
            ("Fastboot reboot", "fb_reboot"),
            ("Recovery", "recovery"),
            ("Mati daya", "poweroff"),
            ("Mulai ulang", "reboot"),
            ("Mulai ulang soft", "softreboot"),
        ]):
            ttk.Button(side, text=label, width=16,
                       command=lambda a=act: self.power(a)).grid(row=i, column=0, padx=10, pady=6, ipady=4)

        self.status = ttk.Label(root, text="", foreground="#555")
        self.status.grid(row=4, column=0, columnspan=2, sticky="w", padx=10, pady=(4, 10))

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if not (os.path.isfile(SCRCPY) and os.path.isfile(ADB)):
            messagebox.showerror("File tidak ditemukan",
                "scrcpy.exe dan adb.exe tidak ada di folder ini:\n%s\n\n"
                "Taruh launcher ini di dalam folder scrcpy." % BASE)
        self.refresh_devices()
        self.poll()

    # ---------- util ----------
    def serial(self):
        s = self.dev.get()
        return s.split()[0] if s else ""

    def adb_args(self):
        s = self.serial()
        return ["-s", s] if s else []

    def set_status(self, text):
        self.status.config(text=text)

    def save(self):
        self.cfg.update({k: v.get() for k, v in self.v.items()})
        self.cfg.update({"max_size": self.max_size.get(), "bitrate": self.bitrate.get(), "fps": self.fps.get()})
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f)
        except Exception:
            pass

    # ---------- perangkat ----------
    def refresh_devices(self):
        def work():
            try:
                _, out = run_adb(["devices", "-l"])
                items = [l.strip() for l in out.splitlines()[1:] if "\tdevice" in l or " device " in l]
                self.q.put(("devices", items))
            except Exception as e:
                self.q.put(("status", "Gagal menjalankan adb: %s" % e))
        threading.Thread(target=work, daemon=True).start()

    # ---------- mirroring ----------
    def build_cmd(self):
        cmd = [SCRCPY] + self.adb_args()
        if self.v["screen_off"].get(): cmd.append("--turn-screen-off")
        if self.v["stay_awake"].get(): cmd.append("--stay-awake")
        if self.v["no_audio"].get(): cmd.append("--no-audio")
        if self.v["no_control"].get(): cmd.append("--no-control")
        if self.max_size.get() not in ("", "0"): cmd += ["--max-size", self.max_size.get()]
        if self.bitrate.get(): cmd += ["--video-bit-rate", self.bitrate.get()]
        if self.fps.get(): cmd += ["--max-fps", self.fps.get()]
        return cmd

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        if not self.serial():
            messagebox.showwarning("Perangkat", "Tidak ada perangkat. Colok HP, aktifkan USB debugging, lalu klik Refresh.")
            return
        self.save()
        if self.v["auto_charge"].get():
            self.charge("dataonly")
        try:
            self.proc = subprocess.Popen(self.build_cmd(), cwd=BASE, creationflags=NO_WINDOW,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            messagebox.showerror("Gagal", str(e)); return
        self.start_btn.config(state="disabled"); self.stop_btn.config(state="normal")
        self.set_status("Mirroring berjalan...")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def on_stopped(self):
        self.start_btn.config(state="normal"); self.stop_btn.config(state="disabled")
        self.set_status("Mirroring berhenti.")
        if self.v["auto_charge"].get():
            self.charge("normal")

    # ---------- pengisian ----------
    def charge(self, action):
        args = self.adb_args()
        if not args:
            self.set_status("Pilih perangkat dulu."); return
        self.chg_label.config(text="Memproses...")
        def work():
            try:
                code, out = run_adb(args + ["shell", 'su -c "sh %s %s"' % (CHG, action)], timeout=25)
                self.q.put(("charge", out))
            except Exception as e:
                self.q.put(("charge", "error=%s" % e))
        threading.Thread(target=work, daemon=True).start()

    def show_charge(self, out):
        d = kv(out)
        if "mode" in d:
            mode = "Data only (tidak ngecas)" if d["mode"] == "dataonly" else "Normal (ngecas)"
            temp = ""
            try: temp = ", %.1f C" % (int(d.get("temp", "")) / 10)
            except Exception: pass
            self.chg_label.config(text="%s | %s, %s%%%s" % (mode, d.get("batt", "?"), d.get("cap", "?"), temp))
        elif d.get("node") == "none":
            self.chg_label.config(text="Kernel tidak punya node pengisian yang dikenal.")
        else:
            self.chg_label.config(text="Gagal. Cek modul Charge Switch dan izin root untuk Shell.")
            self.set_status(out.strip()[:120])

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
                self.q.put(("status", "%s: %s" % (title, out[:100] if r.returncode else "perintah terkirim")))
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
                    self.dev["values"] = data
                    if data:
                        if self.dev.get() not in data: self.dev.current(0)
                        self.set_status("%d perangkat terdeteksi." % len(data))
                    else:
                        self.dev.set(""); self.set_status("Tidak ada perangkat. Cek kabel dan USB debugging.")
                elif kind == "charge": self.show_charge(data)
                elif kind == "status": self.set_status(data)
                elif kind == "refresh": self.root.after(4000, self.refresh_devices)
        except queue.Empty:
            pass
        if self.proc and self.proc.poll() is not None:
            self.proc = None
            self.on_stopped()
        self.root.after(300, self.poll)

    def on_close(self):
        self.save(); self.stop(); self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
