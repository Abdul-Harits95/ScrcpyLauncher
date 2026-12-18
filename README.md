# Scrcpy Launcher v2.0

Launcher GUI untuk scrcpy, tanpa terminal. UI gelap, logo exe sendiri,
dan perbaikan crash/freeze saat main.

## Pakai
1. Download `ScrcpyLauncher.exe` dari tab Actions (artifact `ScrcpyLauncher`).
2. Taruh di dalam folder scrcpy, sejajar dengan `scrcpy.exe` dan `adb.exe`.
3. Colok HP (USB debugging aktif), klik dua kali exe, lalu Mulai mirroring.
   Exe belum ditandatangani, jadi SmartScreen mungkin muncul:
   klik **More info**, lalu **Run anyway**.

## Anti crash / freeze
- **Mode stabil** (default nyala) menambah buffer tampilan 50ms dan codec
  dipaksa h264, jalur encoder paling kompatibel.
- **Preset Lancar** (800/4M/30) buat main yang penting mulus;
  **Preset Tajam** (1280/8M/60) buat gambar lebih jernih.
- Kalau mirroring berhenti sendiri, status menampilkan sebabnya dan tombol
  berubah jadi **Mulai lagi**. Detail lengkap ada di `launcher.log`
  di folder yang sama.
- Masih freeze? Coba kabel USB lain atau port USB lain, kabel jelek adalah
  penyebab freeze paling sering. Turunkan bitrate sebelum menaikkan resolusi.

## Fitur v2.0
- Nama perangkat, baterai, dan suhu HP tampil di kartu perangkat.
  Perangkat unauthorized/offline ditampilkan dengan petunjuk, bukan disembunyikan.
- **Sambung WiFi**: isi IP HP (contoh `192.168.1.5`), klik Sambung WiFi.
  Sekali saja lewat kabel jalankan `adb tcpip 5555`, sesudah itu bisa
  nirkabel selama HP dan PC satu WiFi.
- **Rekam ke file MP4** di folder launcher, nama file pakai tanggal-jam.
- **Selalu di atas** biar jendela launcher tidak ketutup jendela mirroring.
- Pengaturan tersimpan otomatis di `launcher-settings.json`.

## Kontrol pengisian
Tombol "Data only / Normal" memanggil modul KernelSU Charge Switch lewat
`adb shell su -c`. Launcher mencari modul nama baru
(`chargeswitch/switch.sh`) dulu, lalu nama lama (`chgswitch/chg.sh`).
Saat pertama kali, HP akan minta izin root untuk Shell.
Izinkan di aplikasi KernelSU Next.

## Build
Push repo ke GitHub. Workflow `Build EXE` jalan otomatis, hasilnya ada di
artifact `ScrcpyLauncher`. Logo dibuat saat build oleh `make_icon.py`,
metadata versi dari `version.txt`.
