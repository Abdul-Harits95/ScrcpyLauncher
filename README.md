# Scrcpy Launcher

Launcher GUI untuk scrcpy, tanpa terminal.

## Pakai
1. Download `ScrcpyLauncher.exe` dari tab Actions (artifact `ScrcpyLauncher`).
2. Taruh di dalam folder scrcpy, sejajar dengan `scrcpy.exe` dan `adb.exe`.
3. Colok HP (USB debugging aktif), klik dua kali exe, lalu Mulai mirroring.

## Kontrol pengisian
Tombol "Data only / Normal" memanggil modul KernelSU Charge Switch lewat
`adb shell su -c`. Saat pertama kali, HP akan minta izin root untuk Shell.
Izinkan di aplikasi KernelSU Next.

## Build
Push repo ke GitHub. Workflow `Build EXE` jalan otomatis, hasilnya ada di artifact.
