# Telethon Task Controller — Dokumentasi UI/UX

## Ringkasan

Project ini adalah controller Telegram berbasis Telethon untuk menjalankan dan menjadwalkan script Python secara terpusat. Sistem didesain untuk kasus di mana banyak task Python perlu dijalankan bergantian menurut jam harian, dengan aturan bahwa hanya satu task aktif pada satu waktu.

Bot Telegram berfungsi sebagai panel kontrol utama. User yang masuk whitelist dapat:

- Melihat status runner dengan info uptime, session, restart count
- Menjalankan task langsung dari dashboard (Quick Run)
- Menghentikan task dengan konfirmasi
- Mengatur task config dari bot (tanpa edit kode)
- Melihat log per-task, events dengan filter, dan pagination
- Menerima notifikasi yang informatif (uptime, exit code, restart attempt)

## Arsitektur

```mermaid
flowchart TD
    A["Telegram User (Whitelisted)"] --> B["Telethon Bot Controller"]
    B --> C["Controller UI / Inline Dashboard"]
    B --> D["Task Runtime Manager"]
    D --> E["Scheduler Harian"]
    D --> F["Python Task Process"]
    B --> G["SQLite Database"]
    D --> G
    F --> H["logs/tasks/*.log"]
    B --> I["logs/controller.log"]
    B --> J["tasks/*.py"]
    B --> K["sessions/*.session"]
    G --> L["task_configs table"]
```

## Information Architecture

```text
Dashboard
├── Quick Run (task picker)
├── Stop (dengan konfirmasi)
├── Tasks
│   ├── Task List (paginated)
│   └── Task Detail
│       ├── Config (key-value editor)
│       ├── Session Picker (paginated)
│       ├── Task Log (configurable lines)
│       └── Stop Confirm
├── Schedule (visual timeline)
├── Sessions
│   └── Session Detail
├── Logs
│   ├── Controller Log
│   ├── Per-Task Logs (30/50/100 lines)
│   ├── Events (all levels, paginated)
│   └── Events (ERROR only, paginated)
└── Users
```

---

## Screen Spec

### 1. Dashboard (Enhanced)

Tujuan: Memberi gambaran cepat kondisi sistem, menjadi pusat kontrol utama.

```text
Pak Gembus Controller
━━━━━━━━━━━━━━━━━━━━

Waktu: 08 Apr 2026 13:20 WIB
Status: ● RUNNING
Task: pet.py (PID 8172)
Uptime: 5j 20m
Session: gembus
Restarts: 0
━━━━━━━━━━━━━━━━━━━━
Next: gbk_farming.py @ 14:00
Slot aktif: pet.py
━━━━━━━━━━━━━━━━━━━━
Tasks: 9 | Sessions: 2
Error: -

[ ▶ Run ] [ ⏹ Stop ] [ 🔄 Refresh ]
[ Tasks ] [ Schedule ]
[ Sessions ] [ Logs ] [ Users ]
```

**Elemen baru:**
- Status icon: `● RUNNING`, `○ IDLE`, `↻ RESTARTING`
- Uptime dihitung dari `started_at`
- Session name yang sedang dipakai
- Restart count dari runtime state
- Quick action `Run` (buka task picker) dan `Stop` (buka konfirmasi) langsung dari dashboard
- Format waktu singkat dan timezone

### 2. Quick Run

Tujuan: Menjalankan task tanpa harus navigasi ke Tasks > pilih task > Run Now.

```text
Quick Run

Pilih task untuk dijalankan sekarang:

[ pet.py ]
[ gbk_farming.py ]
[ roket.py ]
[ scan.py ]
...

[ Back ]
```

**Akses:** Tombol `▶ Run` di dashboard.

### 3. Konfirmasi Stop

Tujuan: Mencegah penghentian task yang tidak disengaja.

```text
Konfirmasi

Hentikan task pet.py?
Uptime: 5j 20m

[ Ya, Stop ] [ Batal ]
```

**Trigger:** Tombol `⏹ Stop` di dashboard atau `Stop Active` di task detail.

### 4. Task Detail (Enhanced)

Tujuan: Pusat kontrol satu task dengan info lengkap.

```text
Task Detail

Nama: gbk_farming.py
Path: gbk_farming.py
Enabled: ya
Available: ya
Jadwal harian: 08:00
Order index: 1
Session profile: gembus
Auto restart: ya
Sedang aktif: ya
Uptime: 5j 20m
━━━━━━━━━━━━━━━━━━━━
Last run: 2026-04-08 08:00:01
Last exit code: -
Total restarts: 0
━━━━━━━━━━━━━━━━━━━━
Config:
  TARGET_SPOT: GuaEmas
  ELEVASIO: 20

[ Disable ] [ Auto Restart ]
[ Set Time ] [ Pick Session ]
[ Config ] [ Run Now ]
[ Stop Active ] [ Task Log ]
[ Move Up ] [ Move Down ]
[ Back ]
```

**Elemen baru:**
- Uptime jika task sedang aktif
- Last run time, last exit code, total restarts
- Task config section
- Tombol `Config` untuk mengatur key-value config

### 5. Task Config Editor

Tujuan: Mengatur parameter task tanpa edit kode script.

```text
Config: gbk_farming.py

TARGET_SPOT = GuaEmas
ELEVASIO = 20

[ Edit TARGET_SPOT ]
[ Del TARGET_SPOT ]
[ Edit ELEVASIO ]
[ Del ELEVASIO ]
[ + Tambah Config ]
[ Back ]
```

**Cara kerja:**
1. Tekan `+ Tambah Config` → bot minta input key (contoh: `TARGET_SPOT`)
2. Bot minta input value (contoh: `GuaEmas`)
3. Config tersimpan di database dan dikirim sebagai `TASK_CONFIG_TARGET_SPOT=GuaEmas` saat task dijalankan
4. Script membaca: `os.getenv("TASK_CONFIG_TARGET_SPOT", "GuaEmas")`

### 6. Schedule (Visual Timeline)

Tujuan: Menunjukkan timeline harian dengan status visual.

```text
Schedule Hari Ini (08 Apr 2026)
━━━━━━━━━━━━━━━━━━━━

✅ 08:00  pet.py         ← RUNNING
⏳ 14:00  gbk_farming.py
🌙 21:30  roket.py

! 14:00  xx2.py (skipped)

━━━━━━━━━━━━━━━━━━━━
Next: gbk_farming.py @ 14:00

[ 08:00 pet.py ] [ Up ] [ Down ]
[ 14:00 gbk_farming.py ] [ Up ] [ Down ]
[ 21:30 roket.py ] [ Up ] [ Down ]
[ Back ]
```

**Ikon status:**
- `✅` = sedang running
- `⏳` = sudah lewat (selesai)
- `🌙` = belum lewat (akan datang)
- `!` = skipped karena bentrok

### 7. Logs (Enhanced)

Tujuan: Menyediakan akses log yang komprehensif.

```text
Logs

Pilih log yang ingin dilihat:

[ Controller Log ]
[ Active: pet.py ]
[ Events (semua) ]
[ Events (ERROR) ]
[ pet.py ]
[ gbk_farming.py ]
[ roket.py ]
[ scan.py ]
...
[ Back ]
```

**Elemen baru:**
- Per-task log untuk semua task (bukan hanya active)
- Event viewer dengan filter level
- Configurable line count (30/50/100)

### 8. Event Viewer

Tujuan: Melihat riwayat event dengan filter dan pagination.

```text
Events (ERROR)

[15] 08:04 14:00:01 ERROR task_crashed
      pet.py exited unexpectedly code 1
[12] 08:04 08:10:22 ERROR task_crashed
      gbk_farming.py exited unexpectedly code -2

Halaman 1/3 (24 total)

[ Semua Level ]
[ Prev ] [ 1/3 ] [ Next ]
[ Back ]
```

**Fitur:**
- Filter by level (All / ERROR)
- Pagination (8 events per halaman)
- Preview pesan yang ringkas

### 9. Task Log Viewer

Tujuan: Melihat log file per-task dengan jumlah line yang bisa diatur.

```text
Task log: pet.py

... (50 lines terakhir) ...

[ 30 lines ] [ 100 lines ]
[ Back ]
```

---

## Notifikasi

Bot mengirim notifikasi ke semua user whitelist saat event penting.

### Format Notifikasi

**Task Started:**
```text
Task Started
━━━━━━━━━━━━━━━━━━━━
Task: pet.py
Reason: scheduled
PID: 8172
Session: gembus
Time: 08 Apr 2026 14:00 WIB
```

**Task Stopped:**
```text
Task Stopped
━━━━━━━━━━━━━━━━━━━━
Task: pet.py
Reason: manual stop by 123456789
Uptime: 5j 20m
Exit code: 0
```

**Task Crashed (dengan restart):**
```text
Task Crashed
━━━━━━━━━━━━━━━━━━━━
Task: pet.py
Exit code: 1
Uptime: 2j 15m
Auto-restart: 30s (attempt 2)
```

**Task Crashed (tanpa restart):**
```text
Task Crashed
━━━━━━━━━━━━━━━━━━━━
Task: pet.py
Exit code: 1
Uptime: 2j 15m
```

---

## Kontrak ke Script Task

### Environment Variable

| Variable | Fungsi |
|----------|--------|
| `TASK_NAME` | Nama task (nama file) |
| `TASK_RUN_ID` | ID unik setiap run |
| `TASK_SESSION_PROFILE` | Nama session profile |
| `TASK_SESSION_PATH` | Path absolut file .session |
| `TG_API_ID` | API ID Telegram |
| `TG_API_HASH` | API hash Telegram |
| `TASK_LOG_PATH` | Lokasi log file task |
| `TASK_CONFIG_*` | Config key-value dari bot |

### Task Config System

Config adalah key-value pairs yang disimpan di database dan dikirim ke task via env var dengan prefix `TASK_CONFIG_`.

**Contoh:**
- Bot config: key=`TARGET_SPOT`, value=`GuaEmas`
- Env var dikirim: `TASK_CONFIG_TARGET_SPOT=GuaEmas`
- Script membaca: `os.getenv("TASK_CONFIG_TARGET_SPOT", "GuaEmas")`

Lihat `docs/TASK_SCRIPT_GUIDE.md` untuk panduan lengkap membuat script baru.

---

## Data Model

### `tasks` (updated)

| Kolom | Keterangan |
|---|---|
| `id` | ID internal |
| `name` | Nama task |
| `relative_path` | Lokasi file relatif |
| `enabled` | Aktif dalam schedule atau tidak |
| `available` | File ada di folder atau tidak |
| `daily_time` | Jam harian `HH:MM` |
| `order_index` | Prioritas urutan |
| `session_profile_id` | Session yang dipakai |
| `auto_restart` | Restart saat crash atau tidak |
| `last_run_at` | Kapan terakhir dijalankan |
| `last_exit_code` | Exit code terakhir |
| `total_restarts` | Total restart akumulasi |

### `task_configs` (new)

| Kolom | Keterangan |
|---|---|
| `task_id` | FK ke tasks.id |
| `key` | Nama config (UPPER_SNAKE_CASE) |
| `value` | Nilai config |
| `updated_at` | Waktu update terakhir |

---

## Konfigurasi Environment

File `.env` minimal:

| Key | Wajib | Fungsi |
|---|---|---|
| `BOT_TOKEN` | ya | Token bot Telegram |
| `CONTROLLER_API_ID` | ya | API ID Telethon bot controller |
| `CONTROLLER_API_HASH` | ya | API hash Telethon bot controller |
| `WHITELIST_USER_IDS` | ya | Daftar user ID dipisah koma |
| `DEFAULT_TIMEZONE` | tidak | Timezone default (`Asia/Jakarta`) |
| `PYTHON_BIN` | tidak | Binary Python (`python`) |
| `TASKS_DIR` | tidak | Folder task (`tasks`) |
| `SESSIONS_DIR` | tidak | Folder session (`sessions`) |
| `LOGS_DIR` | tidak | Folder log (`logs`) |
| `DATA_DIR` | tidak | Folder data SQLite (`data`) |

---

## Interaction Pattern

### Inline Button

Dipakai untuk navigasi, toggle status, run now, stop, move, buka detail, config editor.

### Prompt Input

Dipakai untuk data yang lebih efisien diketik:

| Prompt | Format | Contoh |
|--------|--------|--------|
| Set jam task | `HH:MM` atau `off` | `14:00` |
| Set credential | `api_id api_hash` atau `clear` | `224069 abc123` |
| Tambah user | user ID | `123456789` |
| Tambah config key | key name | `TARGET_SPOT` |
| Set config value | value | `GuaEmas` |

Setiap prompt bisa dibatalkan dengan `/cancel`.

---

## Operasional Harian

Workflow standar:

1. Taruh script `.py` ke folder `tasks/` (ikuti `docs/TASK_SCRIPT_GUIDE.md`)
2. Taruh file `.session` ke folder `sessions/`
3. Tekan `Refresh` di dashboard
4. Buka `Sessions`, isi credential jika perlu
5. Buka `Tasks`, pilih task
6. Atur `Enable`, `Set Time`, `Pick Session`
7. Tambah `Config` jika script membutuhkan parameter
8. Cek `Schedule` untuk verifikasi timeline
9. Tekan `Run Now` atau tunggu schedule
10. Monitor dari `Dashboard` dan `Logs`

---

## Setup

```bash
pip install -r requirements.txt
python run_bot.py
```

## Test

```bash
python -m pytest tests/ -v
```

## Referensi File

| File | Penjelasan |
|------|------------|
| `app/controller.py` | Bot UI, callback handlers, screen rendering |
| `app/runtime.py` | Task lifecycle, env injection, notifications |
| `app/database.py` | SQLite CRUD, task_configs, events, migrations |
| `app/models.py` | Data models termasuk TaskConfig |
| `app/task_sdk.py` | SDK untuk task script |
| `app/schedule_logic.py` | Scheduler semantics |
| `docs/TASK_SCRIPT_GUIDE.md` | Panduan membuat task script baru |
| `examples/heartbeat_task.py` | Template task non-Telethon |
| `examples/telethon_task_template.py` | Template task Telethon |
