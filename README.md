# Pak Gembus Task Controller

Bot Telegram untuk menjalankan, menjadwalkan, memonitor, dan menghentikan task dari satu dashboard Telegram. Task bisa berupa script di folder `tasks/` atau command task yang dibuat dari menu bot. Controller mendukung **Profile multi-akun**: satu profile memakai satu session, punya default task 24 jam, dan bisa takeover task pada jam tertentu.

## Fitur Utama

- Dashboard Telegram untuk Profiles, Tasks, Schedule, Sessions, Logs, Users, dan Help.
- Profile multi-akun: beberapa akun bisa jalan paralel selama session berbeda.
- Default task per profile untuk script yang berjalan 24 jam.
- Takeover schedule per profile untuk event jam tertentu, lalu otomatis balik default.
- Session lock: session yang sama tidak bisa dipakai dua profile aktif.
- Auto-restart task yang crash dengan backoff.
- Graceful stop: task diberi sinyal stop agar Telethon disconnect rapi.
- Session management untuk banyak file `.session`.
- Task Config untuk mengubah parameter script tanpa edit kode.
- Log per task dan event viewer langsung dari Telegram.

## Quick Start

### 1. Install

```bash
git clone https://github.com/<username>/PakGembusTask.git
cd PakGembusTask
pip install -r requirements.txt
```

Jalankan checker:

```bash
python tools/setup_check.py
```

Checker hanya memberi panduan dan membuat folder runtime yang hilang. File penting seperti `.env`, `sessions/`, dan `data/` tidak ditimpa.

### 2. Buat `.env`

Copy template:

```bash
cp .env.example .env
```

Isi `.env`:

```env
BOT_TOKEN=123456:ABCDEF
CONTROLLER_API_ID=12345
CONTROLLER_API_HASH=abcdef1234567890
WHITELIST_USER_IDS=111111111,222222222
DEFAULT_TIMEZONE=Asia/Jakarta
```

Keterangan:

| Key | Wajib | Fungsi |
| --- | --- | --- |
| `BOT_TOKEN` | Ya | Token bot dari BotFather |
| `CONTROLLER_API_ID` | Ya | API ID dari my.telegram.org |
| `CONTROLLER_API_HASH` | Ya | API Hash dari my.telegram.org |
| `WHITELIST_USER_IDS` | Ya | User ID Telegram yang boleh akses bot |
| `DEFAULT_TIMEZONE` | Tidak | Default `Asia/Jakarta` |
| `PYTHON_BIN` | Tidak | Python untuk menjalankan task, default `python` |
| `TASKS_DIR` | Tidak | Folder task, default `tasks` |
| `SESSIONS_DIR` | Tidak | Folder session, default `sessions` |

### 3. Siapkan session dan task

1. Taruh file Telethon `.session` di folder `sessions/`.
2. Taruh script task `.py` di folder `tasks/`.
3. Untuk membuat task baru, copy contoh:

```bash
copy examples\contoh_telethon_task.py tasks\my_task.py
```

Di Linux/macOS:

```bash
cp examples/contoh_telethon_task.py tasks/my_task.py
```

Task otomatis menerima:

- `TG_API_ID` dan `TG_API_HASH` dari `.env`.
- `TASK_SESSION_PATH` dari session yang dipilih di bot.
- `TASK_CONFIG_*` dari menu Task Config.
- `PROFILE_ID`, `PROFILE_NAME`, `PROFILE_MODE`, dan `PROFILE_SCHEDULE_ID` jika dijalankan dari profile.

`Sessions > Set Creds` hanya perlu jika session tertentu ingin memakai API ID/API Hash yang berbeda dari `.env`.

### 4. Jalankan controller

```bash
python run_bot.py
```

Buka bot Telegram, lalu:

1. Kirim `/start`.
2. Tekan **Refresh** agar task dan session terdeteksi.
3. Buka **Profiles** > **+ New Profile**.
4. Pilih **Set Session** dan **Set Default**.
5. Tekan **Run Profile** untuk menjalankan default task.
6. Buka **Schedules** > **+ Add Takeover** untuk event jam tertentu.
7. Isi jam `HH:MM` dan durasi menit.
8. Buka **Logs** untuk melihat output `print()` dari script.

## Struktur Folder

```text
PakGembusTask/
├── app/                         # Source controller
├── tasks/                       # Script task yang dijalankan controller
├── sessions/                    # File .session Telethon
├── logs/                        # Log controller dan task
├── data/                        # SQLite database controller, profile, runtime
├── docs/                        # Dokumentasi detail
├── examples/
│   └── contoh_telethon_task.py  # Contoh task seperti script produksi
├── tools/
│   └── setup_check.py           # Checker setup lokal
├── .env.example
├── requirements.txt
└── run_bot.py
```

## Cara Pakai dari Telegram

### Dashboard

Kirim `/start` atau `/status`. Dashboard menampilkan task manual legacy, jumlah profile, profile aktif, scheduler status, quick run, stop, refresh, dan navigasi.

### Profiles Multi-Akun

Profile adalah paket akun:

- satu session Telethon
- satu default task
- daftar takeover schedule

Contoh:

```text
Profile Akun 1
Session: akun1.session
Default: pet.py
Takeover: 23:00 event_malam.py durasi 30 menit
```

Saat jam 23:00, controller menghentikan default task profile itu, menjalankan takeover task, lalu kembali ke default setelah durasi habis atau script takeover exit sendiri. Beberapa profile bisa jalan bersamaan selama session berbeda.

### Task Management

| Aksi | Cara |
| --- | --- |
| Lihat task | Dashboard > **Tasks** |
| Enable task | Task Detail > **Enable/Disable** |
| Pilih session | Task Detail > **Pick Session** |
| Set jadwal legacy | Task Detail > **Set Time** > kirim `HH:MM` |
| Hapus jadwal legacy | Task Detail > **Set Time** > kirim `off` |
| Config task | Task Detail > **Config** |
| Jalankan manual | Task Detail > **Run Now** |
| Stop task | Dashboard > **Stop** atau Task Detail > **Stop Active** |
| Ubah prioritas | Task Detail > **Move Up/Move Down** |

### Profile Schedule

- Buka **Profiles** > pilih profile > **Schedules**.
- Tambahkan takeover task dengan jam dan durasi.
- Jika takeover selesai lebih cepat karena script exit, controller langsung balik ke default.
- Jika durasi habis lebih dulu, controller stop takeover dan balik ke default.
- **Pause Scheduler** mencegah takeover baru, tapi profile yang sedang jalan tetap hidup.

### Task Config

Config membuat parameter script bisa diubah dari Telegram tanpa edit kode.

Contoh di bot:

1. Tasks > pilih task > Config.
2. Tekan **+ Tambah Config**.
3. Kirim key: `TARGET_CHAT`.
4. Kirim value: `kampungmaifamxbot`.
5. Controller mengirim env var `TASK_CONFIG_TARGET_CHAT=kampungmaifamxbot`.

Contoh di script:

```python
chat = os.getenv("TASK_CONFIG_TARGET_CHAT", "me")
```

## Buat Script Task Baru

Gunakan [examples/contoh_telethon_task.py](examples/contoh_telethon_task.py) sebagai pola utama. Struktur script mengikuti `tasks/pet.py` dan `tasks/slotsixoptimus.py`:

- Import `GracefulStop` dan `load_task_context`.
- Baca credential dari env var dengan fallback untuk test manual.
- Buat `TelegramClient(session_path, api_id, api_hash)` di dalam `main()`.
- Register handler setelah `client.start()`.
- Cek `stopper.is_stopped` di handler.
- Buat `_shutdown_watcher()` agar client disconnect saat Stop ditekan.
- Jalankan `await client.run_until_disconnected()`.
- Disconnect lagi di `finally`.

Panduan detail ada di [docs/TASK_SCRIPT_GUIDE.md](docs/TASK_SCRIPT_GUIDE.md).

## Cara Update Project

Sebelum update, backup data penting:

```bash
copy .env .env.backup
xcopy sessions sessions_backup /E /I
xcopy data data_backup /E /I
```

Linux/macOS:

```bash
cp .env .env.backup
cp -r sessions sessions_backup
cp -r data data_backup
```

Update source dan dependency:

```bash
git pull
pip install -r requirements.txt
python tools/setup_check.py
python run_bot.py
```

Jangan hapus folder `sessions/` dan `data/` karena berisi session Telegram dan database controller.

## Command Cheat Sheet

| Command | Fungsi |
| --- | --- |
| `/start` | Buka dashboard |
| `/status` | Buka dashboard |
| `/refresh` | Scan ulang folder task/session |
| `/run <nama_task>` | Jalankan task manual legacy untuk debugging |
| `/stop` | Stop task aktif |
| `/pause` | Pause scheduler global |
| `/resume` | Resume scheduler global |
| `/cancel` | Batalkan prompt input |

## Testing

```bash
python -m pytest tests/ -v
```

## Dokumentasi

| File | Isi |
| --- | --- |
| [docs/TASK_SCRIPT_GUIDE.md](docs/TASK_SCRIPT_GUIDE.md) | Panduan membuat task script |
| [docs/PROJECT_COMPLETE_UI_UX.md](docs/PROJECT_COMPLETE_UI_UX.md) | Spesifikasi UI/UX dan arsitektur |
| [examples/contoh_telethon_task.py](examples/contoh_telethon_task.py) | Contoh script Telethon siap copy |

## Tech Stack

- Python 3.10+
- Telethon
- APScheduler
- SQLite
- python-dotenv
