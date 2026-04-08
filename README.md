# Pak Gembus Task Controller

Bot Telegram untuk menjalankan dan menjadwalkan task berbasis `subprocess` secara terpusat. Task bisa berasal dari file di folder `tasks/` atau command task yang dibuat dari Telegram. Hanya satu task aktif pada satu waktu, dengan scheduler takeover harian, auto-restart, dan panel kontrol lengkap langsung dari Telegram.

---

## Fitur

- **Bot Dashboard** — Kontrol penuh dari Telegram: task, schedule, session, log, config, user management
- **Scheduler Harian** — Set task jalan pada jam tertentu, takeover otomatis
- **Command Task** — Buat task command bebas dari Telegram tanpa harus menaruh file baru
- **Scheduler Control** — Pause/resume scheduler global langsung dari dashboard atau text command
- **Satu Task Aktif** — Tidak ada bentrok antar task
- **Auto Restart** — Task yang crash auto restart dengan backoff (10s → 30s → 60s → 300s)
- **Graceful Stop** — SIGINT → SIGTERM → SIGKILL, disconnect Telethon dengan rapi
- **Task Config** — Atur parameter task dari bot tanpa edit kode
- **Session Management** — Kelola banyak session Telethon dari satu tempat
- **Rich Notifications** — Notifikasi start/stop/crash dengan uptime dan exit code
- **Log Viewer** — Log per-task, event viewer dengan filter, pagination
- **Tutorial di Bot** — 7 halaman panduan built-in, bisa diakses kapan saja
- **Whitelist** — Hanya user tertentu yang bisa mengakses bot

---

## Screenshot Workflow

```text
Dashboard:
┌─────────────────────────────────┐
│ Pak Gembus Controller           │
│ ━━━━━━━━━━━━━━━━━━━━           │
│ Waktu: 08 Apr 2026 14:00 WIB    │
│ Status: ● RUNNING               │
│ Task: pet.py (PID 8172)         │
│ Uptime: 5j 20m                  │
│ Session: gembus                  │
│ ━━━━━━━━━━━━━━━━━━━━           │
│ Next: gbk_farming.py @ 18:00    │
│                                  │
│ [ ▶ Run ] [ ⏹ Stop ] [ 🔄 ]    │
│ [ Tasks ] [ Schedule ]           │
│ [ Sessions ] [ Logs ] [ Users ]  │
│ [ Help / Tutorial ]              │
└─────────────────────────────────┘
```

---

## Quick Start

### 1. Clone & Install

```bash
git clone https://github.com/<username>/PakGembusTask.git
cd PakGembusTask
pip install -r requirements.txt
```

### 2. Konfigurasi

```bash
cp .env.example .env
```

Edit `.env`:

```env
BOT_TOKEN=123456:ABCDEF
CONTROLLER_API_ID=12345
CONTROLLER_API_HASH=abcdef1234567890
WHITELIST_USER_IDS=111111111,222222222
DEFAULT_TIMEZONE=Asia/Jakarta
```

| Key | Wajib | Penjelasan |
|-----|-------|------------|
| `BOT_TOKEN` | ya | Token bot dari @BotFather |
| `CONTROLLER_API_ID` | ya | API ID dari my.telegram.org |
| `CONTROLLER_API_HASH` | ya | API Hash dari my.telegram.org |
| `WHITELIST_USER_IDS` | ya | User ID yang boleh akses, pisah koma |
| `DEFAULT_TIMEZONE` | tidak | Default `Asia/Jakarta` |
| `PYTHON_BIN` | tidak | Default `python` |
| `TASKS_DIR` | tidak | Default `tasks` |
| `SESSIONS_DIR` | tidak | Default `sessions` |

### 3. Siapkan Task

- Taruh script `.py` ke folder `tasks/`
- Taruh file `.session` Telethon ke folder `sessions/`
- Atau buat task command langsung dari menu **Tasks** → **+ New Command Task**

### 4. Jalankan

```bash
python run_bot.py
```

### 5. Setup dari Telegram

1. Buka bot, kirim `/start`
2. Tekan **Refresh** — bot mendeteksi file baru
3. Buka **Sessions** → pilih session → **Set Creds** → kirim `api_id api_hash`
4. Buka **Tasks** → pilih task → **Enable** → **Set Time** → **Pick Session**
5. Tekan **Run Now** untuk test, atau tunggu schedule otomatis
6. Untuk freeze takeover schedule sementara, pakai **Pause Scheduler** atau command `/pause`

---

## Struktur Folder

```text
PakGembusTask/
├── app/                          # Source controller
│   ├── config.py                 # Konfigurasi & env
│   ├── controller.py             # Bot UI & handler
│   ├── database.py               # SQLite CRUD
│   ├── discovery.py              # Scan folder tasks/ & sessions/
│   ├── logging_utils.py          # Setup log & tail
│   ├── models.py                 # Data models
│   ├── runtime.py                # Task lifecycle manager
│   ├── schedule_logic.py         # Scheduler semantics
│   └── task_sdk.py               # SDK untuk task script
├── tasks/                        # Script task Python
├── sessions/                     # File .session Telethon
├── logs/                         # Log controller & tasks
│   ├── controller.log
│   └── tasks/*.log
├── data/                         # SQLite database
├── docs/                         # Dokumentasi
│   ├── PROJECT_COMPLETE_UI_UX.md # UI/UX spec lengkap
│   └── TASK_SCRIPT_GUIDE.md      # Panduan buat script baru
├── examples/                     # Template task
│   ├── heartbeat_task.py         # Template non-Telethon
│   └── telethon_task_template.py # Template Telethon
├── tests/                        # Unit test
├── .env.example                  # Template env
├── requirements.txt              # Dependencies
└── run_bot.py                    # Entry point
```

---

## Cara Pakai dari Telegram

### Dashboard

Kirim `/start` atau `/status` untuk membuka dashboard. Menampilkan:
- Status (running/idle/restarting)
- Status scheduler global (active/paused)
- Task aktif + PID + uptime
- Session yang dipakai
- Next schedule
- Quick action: Run, Stop, Refresh
- Quick action: Pause/Resume Scheduler

### Task Management

| Aksi | Cara |
|------|------|
| Lihat semua task | **Tasks** di dashboard |
| Buat command task | **Tasks** → **+ New Command Task** |
| Enable/Disable task | Task Detail → Enable/Disable |
| Set jadwal | Task Detail → Set Time → kirim `HH:MM` |
| Aktif/nonaktifkan schedule task | Task Detail → Schedule ON/OFF |
| Hapus jadwal | Task Detail → Set Time → kirim `off` |
| Assign session | Task Detail → Pick Session |
| Ubah executable command task | Task Detail → Set Command |
| Ubah args command task | Task Detail → Set Args |
| Ubah working dir command task | Task Detail → Set Workdir |
| Atur parameter | Task Detail → Config → + Tambah Config |
| Jalankan manual | Task Detail → Run Now atau dashboard → Run |
| Stop task | Dashboard → Stop atau Task Detail → Stop Active |
| Ubah prioritas | Task Detail → Move Up / Move Down |

### Schedule

- Buka **Schedule** di dashboard untuk melihat timeline harian
- Gunakan **Pause Scheduler** untuk menghentikan takeover jadwal tanpa menghapus konfigurasi task
- Task yang sedang running ditandai `✅ RUNNING`
- Task yang sudah lewat ditandai `⏳`
- Task yang belum lewat ditandai `🌙`
- Task yang kalah clash ditandai `! skipped`

### Task Config

Config adalah parameter yang bisa diatur dari bot tanpa edit kode:

1. Buka Tasks → pilih task → Config
2. Tekan **+ Tambah Config**
3. Kirim **key** (contoh: `TARGET_SPOT`)
4. Kirim **value** (contoh: `GuaEmas`)
5. Config dikirim sebagai `TASK_CONFIG_TARGET_SPOT=GuaEmas` ke subprocess
6. Script membaca: `os.getenv("TASK_CONFIG_TARGET_SPOT", "GuaEmas")`

### Logs

| Log | Penjelasan |
|-----|------------|
| Controller Log | Log bot controller sendiri |
| Task Log | Output `print()` dari script, per-task |
| Events (semua) | Riwayat event dari database |
| Events (ERROR) | Filter hanya error |

---

## Command Cheat Sheet

### Text Command

| Command | Fungsi |
|---------|--------|
| `/start` | Buka dashboard |
| `/status` | Buka dashboard |
| `/stop` | Stop task aktif |
| `/run <nama>` | Jalankan task tertentu |
| `/refresh` | Scan folder ulang |
| `/pause` | Pause scheduler global |
| `/resume` | Resume scheduler global |
| `/cancel` | Batalkan prompt input |

### Prompt Input

| Prompt | Format | Contoh |
|--------|--------|--------|
| Set Time | `HH:MM` atau `off` | `14:00` |
| Set Credentials | `api_id api_hash` atau `clear` | `224069 abc123` |
| Add User | Telegram user ID | `123456789` |
| Add Config | key lalu value | `TARGET_SPOT` → `GuaEmas` |

---

## Buat Script Task Baru

### Aturan Wajib

1. Entry point: `async def main()` dipanggil via `asyncio.run(main())`
2. Import `from app.task_sdk import GracefulStop, load_task_context`
3. Instal `GracefulStop` di awal `main()`
4. Gunakan `await asyncio.sleep()` **bukan** `time.sleep()`
5. Baca credentials dari `os.getenv()` dengan fallback
6. **Dilarang**: `input()`, `time.sleep()`
7. TelegramClient dibuat di dalam `main()`, bukan top-level
8. Cek `stopper.is_stopped` di setiap event handler
9. Buat shutdown watcher untuk disconnect Telethon
10. Cleanup di `finally` block

### Template Minimal (Non-Telethon)

```python
from __future__ import annotations
import asyncio
from app.task_sdk import GracefulStop, load_task_context

async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    while not stopper.is_stopped:
        print(f"{ctx.task_name} berjalan")
        await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(main())
```

### Template Telethon (Event Handler)

```python
from __future__ import annotations
import asyncio, os
from telethon import TelegramClient, events
from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "your_hash"
session_path = os.getenv("TASK_SESSION_PATH", "") or "default"
MY_CONFIG = os.getenv("TASK_CONFIG_MY_CONFIG", "default")

async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()
    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage("target_bot"))
    async def handler(event):
        if stopper.is_stopped:
            return
        await asyncio.sleep(2)
        await event.respond("/command")

    async def _shutdown():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown())
    try:
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
```

Panduan lengkap: [`docs/TASK_SCRIPT_GUIDE.md`](docs/TASK_SCRIPT_GUIDE.md)

---

## Testing

```bash
python -m pytest tests/ -v
```

---

## Dokumentasi

| File | Isi |
|------|-----|
| [`docs/TASK_SCRIPT_GUIDE.md`](docs/TASK_SCRIPT_GUIDE.md) | Panduan lengkap membuat task script baru |
| [`docs/PROJECT_COMPLETE_UI_UX.md`](docs/PROJECT_COMPLETE_UI_UX.md) | Spesifikasi UI/UX dan arsitektur |
| [`examples/heartbeat_task.py`](examples/heartbeat_task.py) | Template task non-Telethon |
| [`examples/telethon_task_template.py`](examples/telethon_task_template.py) | Template task Telethon |

---

## Tech Stack

- **Python 3.10+**
- **Telethon** — Telegram client library
- **APScheduler** — Cron-based scheduler
- **SQLite** — Metadata & state storage
- **python-dotenv** — Environment config

---

## License

MIT
