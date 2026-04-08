# Panduan Membuat Task Script Baru

Dokumen ini menjelaskan aturan dan konvensi yang **wajib** diikuti saat menulis script task baru agar kompatibel dengan PakGembusTask Controller.

---

## Daftar Isi

1. [Aturan Wajib](#1-aturan-wajib)
2. [Environment Variable](#2-environment-variable)
3. [Task Config](#3-task-config-dari-bot)
4. [GracefulStop: Dengan vs Tanpa](#4-gracefulstop-dengan-vs-tanpa)
5. [load_task_context(): Perlu atau Tidak?](#5-load_task_context-perlu-atau-tidak)
6. [Struktur Script](#6-struktur-script)
7. [Template](#7-template)
8. [Anti-Pattern](#8-anti-pattern-yang-harus-dihindari)
9. [Task dengan Event Handler Telethon](#9-task-dengan-event-handler-telethon)
10. [Task Non-Telethon](#10-task-non-telethon)
11. [Checklist Sebelum Deploy](#11-checklist-sebelum-deploy)

---

## 1. Aturan Wajib

| # | Aturan | Alasan |
|---|--------|--------|
| 1 | Entry point harus berupa `async def main()` yang dipanggil dari `asyncio.run(main())` | Controller menjalankan script sebagai subprocess, tidak ada event loop yang dibagikan |
| 2 | Gunakan `from app.task_sdk import GracefulStop` | Menyediakan mekanisme shutdown yang rapi saat controller mengirim sinyal stop |
| 3 | Instal `GracefulStop` di awal `main()` dan cek `stopper.is_stopped` di loop/handler | Controller mengirim SIGINT/SIGTERM untuk menghentikan task |
| 4 | Ganti semua `sleep(N)` dengan `await asyncio.sleep(N)` | `time.sleep()` memblokir event loop dan membuat task tidak bisa dihentikan |
| 5 | Baca credentials dari env var, fallback ke hardcoded hanya untuk development | Controller mengirim credentials via env var dari session profile |
| 6 | Tidak boleh ada `input()` | Script berjalan sebagai subprocess, tidak ada stdin interaktif |
| 7 | Import Telethon client **di dalam** `main()`, bukan di top-level | Telethon membuat event loop saat import, bentrok dengan `asyncio.run()` |
| 8 | Register handler Telethon **di dalam** `main()` setelah `client.start()` | Handler perlu akses ke `stopper` dan client yang sudah terhubung |
| 9 | Cek `stopper.is_stopped` di setiap handler Telethon | Agar handler tidak memproses pesan saat task sedang dihentikan |
| 10 | Buat shutdown watcher task yang memanggil `await stopper.wait()` lalu `await client.disconnect()` | Agar client Telethon disconnect rapi saat sinyal stop diterima |

---

## 2. Environment Variable

Controller mengirim env var berikut ke setiap task saat startup:

### Env Var Standar

| Variable | Contoh | Penjelasan |
|----------|--------|------------|
| `TASK_NAME` | `pet.py` | Nama task (nama file) |
| `TASK_RUN_ID` | `a1b2c3d4e5f6` | ID unik per run |
| `TASK_SESSION_PROFILE` | `gembus` | Nama session profile yang dipilih |
| `TASK_SESSION_PATH` | full path | Path absolut file .session |
| `TG_API_ID` | `224069` | API ID Telegram |
| `TG_API_HASH` | hash string | API hash Telegram |
| `TASK_LOG_PATH` | full path | Path file log task |
| `PYTHONPATH` | project root | Supaya `from app.task_sdk import ...` berfungsi |

### Env Var Config (per task, dikonfigurasi dari bot)

| Variable | Contoh | Penjelasan |
|----------|--------|------------|
| `TASK_CONFIG_TARGET_SPOT` | `GuaEmas` | Config key-value, prefix `TASK_CONFIG_` |
| `TASK_CONFIG_ELEVASIO` | `20` | Config key-value |
| `TASK_CONFIG_*` | (bebas) | Semua config yang ditambahkan via bot |

### Cara Baca Env Var di Script

```python
import os

# Credentials -- wajib fallback ke hardcoded untuk testing manual
api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

# Config -- wajib fallback ke default value
TARGET_SPOT = os.getenv("TASK_CONFIG_TARGET_SPOT", "GuaEmas")
ELEVASIO = int(os.getenv("TASK_CONFIG_ELEVASIO", "20"))
```

---

## 3. Task Config (dari Bot)

Task config adalah key-value pair yang bisa diatur dari bot Telegram tanpa mengubah kode script.

**Cara kerja:**

1. Di bot, buka Task Detail > Config > Tambah Config
2. Misalnya tambah key `TARGET_SPOT` dengan value `GuaEmas`
3. Controller mengirim env var `TASK_CONFIG_TARGET_SPOT=GuaEmas` ke subprocess
4. Script membaca dengan `os.getenv("TASK_CONFIG_TARGET_SPOT", "GuaEmas")`

**Konvensi penamaan config key:**

- Gunakan UPPER_SNAKE_CASE
- Nama harus deskriptif, contoh: `TARGET_SPOT`, `ELEVASIO`, `ATTACK_TOLERANCE`
- Default value harus aman (tidak membuat script crash jika config belum diatur)

---

## 4. GracefulStop: Dengan vs Tanpa

Ini bagian **paling penting** dari task script. `GracefulStop` adalah satu-satunya cara agar controller bisa menghentikan task dengan rapi.

### Apa itu GracefulStop?

`GracefulStop` menangkap sinyal OS (SIGINT, SIGTERM) dan mengubahnya menjadi flag `is_stopped` yang bisa dicek di dalam script. Ini memungkinkan script untuk:

1. Berhenti memproses pesan baru
2. Disconnect TelegramClient dengan bersih
3. Menutup koneksi dan file dengan rapi

### Bagaimana Controller Menghentikan Task?

Saat kamu tekan **Stop** di bot, controller menjalankan proses bertahap di `app/runtime.py`:

```
Langkah 1: SIGINT   -> tunggu 10 detik
Langkah 2: SIGTERM  -> tunggu 5 detik
Langkah 3: SIGKILL  -> force kill tanpa tunggu
```

### DENGAN GracefulStop (Rekomendasi)

```python
from app.task_sdk import GracefulStop

async def main():
    stopper = GracefulStop()
    stopper.install()  # Tangkap SIGINT/SIGTERM

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        if stopper.is_stopped:  # Cek sebelum proses
            return
        # ... proses pesan ...

    # Shutdown watcher: putuskan client saat sinyal stop
    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())
    try:
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()
```

**Apa yang terjadi saat Stop ditekan:**

```
00:00s  Controller kirim SIGINT
00:00s  GracefulStop.install() menangkap sinyal
00:00s  stopper.is_stopped = True
00:00s  Handler berhenti memproses pesan baru
00:00s  _shutdown_watcher terbangun
00:00s  client.disconnect() dipanggil
00:00s  run_until_disconnected() return
00:00s  Process exit dengan code 0 (sukses)
        Total waktu: < 1 detik
```

### TANPA GracefulStop

```python
async def main():
    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        # Tidak ada cek stopper
        # ... proses pesan ...

    await client.run_until_disconnected()  # Tidak ada cara untuk disconnect
```

**Apa yang terjadi saat Stop ditekan:**

```
00:00s  Controller kirim SIGINT       -> Tidak ada handler! Diabaikan.
00:10s  Controller kirim SIGTERM      -> Tidak ada handler! Diabaikan.
00:15s  Controller kirim SIGKILL      -> Force kill proses
00:15s  TelegramClient mati mendadak
00:15s  File .session mungkin CORRUPT
00:15s  Perlu login ulang / re-auth
        Total waktu: 15+ detik
```

### Perbandingan Lengkap

| Aspek | Dengan GracefulStop | Tanpa GracefulStop |
|-------|--------------------|--------------------|
| Waktu stop | < 1 detik | 15+ detik |
| Session file | Aman, disconnect rapi | Berisiko corrupt |
| Re-login | Tidak perlu | Mungkin perlu |
| Handler aman | Berhenti proses baru | Tetap jalan sampai killed |
| Cleanup | finally block jalan | Tidak ada cleanup |
| User experience | Notifikasi cepat | Notifikasi lama, 15s timeout |
| Ctrl+C manual | Berhenti rapi juga | Bergantung pada Telethon default |

---

## 11. Non-Python Task (Bash, Node, dll)

Controller bukan hanya untuk Python! Task bisa berupa **script bash**, **Node.js**, **Ruby**, atau **executable apapun**.

### Auto-Detect Runner

Controller otomatis mendeteksi runner berdasarkan extension file:

| Extension | Runner | Contoh |
|-----------|--------|--------|
| `.py` | `python` | `python pet.py` |
| `.sh` / `.bash` | `bash` | `bash farm.sh` |
| `.js` | `node` | `node scan.js` |
| `.ts` | `npx` | `npx bot.ts` |
| `.rb` | `ruby` | `ruby worker.rb` |
| `.pl` | `perl` | `perl bot.pl` |
| `.lua` | `lua` | `lua script.lua` |
| `.ps1` | `pwsh` | `pwsh task.ps1` |
| `.bat` / `.cmd` / `.exe` | langsung | `task.bat` |

### Override Runner

Jika auto-detect tidak sesuai, override via **Set Runner** di bot atau **TASK_CONFIG_RUNNER**:

```
TASK_CONFIG_RUNNER=python3
TASK_CONFIG_RUNNER=/usr/local/bin/node
TASK_CONFIG_RUNNER=off       # jalankan langsung tanpa runner
```

Dari bot: Buka Task Detail > **Set Runner** > kirim nama runner atau `auto`/`off`.

### Bash Task: Contoh

```bash
#!/bin/bash

cleanup() {
    echo "[$(date)] Shutdown rapi..."
    exit 0
}

trap cleanup SIGINT SIGTERM

echo "Task dimulai: $TASK_NAME"
echo "Session: $TASK_SESSION_PROFILE"
echo "Config: $TASK_CONFIG_TARGET_SPOT"

while true; do
    echo "tick"
    sleep 30
done
```

### Aturan untuk Non-Python Task

| # | Aturan | Alasan |
|---|--------|--------|
| 1 | Handle SIGINT/SIGTERM dengan `trap` | Controller kirim sinyal stop ke semua proses |
| 2 | Gunakan `sleep` (bukan `sleep` blocking di Python) | Bash `sleep` sudah non-blocking untuk sinyal |
| 3 | Baca config dari env var `TASK_CONFIG_*` | Controller inject semua config sebagai env var |
| 4 | Output ke stdout/stderr | Otomatis ditangkap ke log file |
| 5 | Exit code 0 = sukses, non-0 = crash | Controller membedakan intentional stop vs crash |

### Env Var yang Tersedia

Semua env var standar tetap tersedia untuk task non-Python:

- `TASK_NAME` — nama task
- `TASK_RUN_ID` — ID unik per run
- `TASK_SESSION_PROFILE` — nama session
- `TASK_SESSION_PATH` — path file session
- `TG_API_ID` / `TG_API_HASH` — credential Telegram
- `TASK_CONFIG_*` — config dari bot

### Diagram Alur Stop

```
+-----------------------------------------------------------+
|                 CONTROLLER: Stop Task                      |
+---------------------------+-------------------------------+
                            |
                            v
                 +------------------------+
                 |   Kirim SIGINT         |
                 +----------+-------------+
                            |
             +---------
