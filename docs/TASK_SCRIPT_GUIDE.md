# Panduan Membuat Task Script Baru

Dokumen ini menjelaskan pola script task yang kompatibel dengan PakGembusTask Controller. Gunakan [../examples/contoh_telethon_task.py](../examples/contoh_telethon_task.py) sebagai contoh utama karena strukturnya dibuat mengikuti script produksi seperti `tasks/pet.py` dan `tasks/slotsixoptimus.py`.

## Daftar Isi

1. Aturan Wajib
2. Environment Variable
3. Task Config
4. Struktur Script Telethon
5. GracefulStop
6. Template Ringkas
7. Anti-Pattern
8. Task Non-Python
9. Checklist Sebelum Deploy

## 1. Aturan Wajib

| # | Aturan | Alasan |
| --- | --- | --- |
| 1 | Entry point berupa `async def main()` dan `asyncio.run(main())` | Controller menjalankan script sebagai subprocess |
| 2 | Gunakan `GracefulStop` | Stop dari controller bisa disconnect Telethon dengan rapi |
| 3 | Gunakan `await asyncio.sleep()` | `time.sleep()` memblokir event loop |
| 4 | Baca credential dari env var | Controller mengirim credential dan session saat task start |
| 5 | Buat `TelegramClient` di dalam `main()` | Menghindari bentrok event loop |
| 6 | Register handler setelah `client.start()` | Handler perlu client yang sudah siap |
| 7 | Cek `stopper.is_stopped` di handler | Pesan baru tidak diproses saat task sedang stop |
| 8 | Buat shutdown watcher | Stop dari bot langsung memutus client |
| 9 | Cleanup di `finally` | Session file lebih aman |
| 10 | Jangan pakai `input()` | Subprocess tidak interaktif |

## 2. Environment Variable

Controller mengirim env var berikut ke setiap task:

| Variable | Contoh | Penjelasan |
| --- | --- | --- |
| `TASK_NAME` | `pet.py` | Nama task |
| `TASK_RUN_ID` | `a1b2c3d4` | ID unik per run |
| `TASK_SESSION_PROFILE` | `gembus` | Nama session yang dipilih |
| `TASK_SESSION_PATH` | full path | Path file `.session` |
| `TG_API_ID` | `224069` | API ID dari session profile, fallback ke `.env` |
| `TG_API_HASH` | hash string | API Hash dari session profile, fallback ke `.env` |
| `TASK_LOG_PATH` | full path | Path log task |
| `PYTHONPATH` | project root | Agar `from app.task_sdk import ...` bisa jalan |
| `TASK_CONFIG_*` | bebas | Config dari menu Task Config |
| `PROFILE_ID` | `1` | ID profile jika task dijalankan dari profile |
| `PROFILE_NAME` | `Akun 1` | Nama profile |
| `PROFILE_MODE` | `DEFAULT` / `TAKEOVER` | Mode task dalam profile |
| `PROFILE_SCHEDULE_ID` | `3` | ID takeover schedule, kosong untuk default task |

Pola baca credential:

```python
import os

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "isi_api_hash_default_kalau_test_manual"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"
```

Fallback hanya untuk test manual. Saat dijalankan dari controller, env var akan terisi otomatis.

Jika script perlu tahu sedang berjalan sebagai default atau takeover:

```python
profile_mode = os.getenv("PROFILE_MODE", "")
if profile_mode == "TAKEOVER":
    print("Task ini sedang menjalankan event takeover")
```

## 3. Task Config

Task Config adalah key-value yang diatur dari Telegram:

1. Buka **Tasks** > pilih task > **Config**.
2. Tekan **+ Tambah Config**.
3. Kirim key, contoh `TARGET_CHAT`.
4. Kirim value, contoh `kampungmaifamxbot`.
5. Script menerima `TASK_CONFIG_TARGET_CHAT=kampungmaifamxbot`.

Pola di script:

```python
chat = os.getenv("TASK_CONFIG_TARGET_CHAT", "me")
jeda_detik = int(os.getenv("TASK_CONFIG_JEDA_DETIK", "2"))
```

Gunakan `UPPER_SNAKE_CASE` untuk key config dan selalu sediakan default value yang aman.

## 4. Struktur Script Telethon

Pola yang dipakai project:

1. Import standar, `os`, `asyncio`, `TelegramClient`, `events`.
2. Import `GracefulStop` dan `load_task_context`.
3. Definisikan credential/config global dari env var.
4. Buat helper kecil seperti `timestamp()`.
5. Di `main()`, load context dan install stopper.
6. Buat client dan `await client.start()`.
7. Resolve chat target.
8. Register handler.
9. Buat `_shutdown_watcher()`.
10. Kirim command awal.
11. `await client.run_until_disconnected()`.
12. Cleanup di `finally`.

Contoh lengkap ada di:

```text
examples/contoh_telethon_task.py
```

## 5. GracefulStop

Saat tombol **Stop** ditekan, controller mengirim sinyal ke proses task. `GracefulStop` menangkap sinyal itu dan membuat flag `stopper.is_stopped` menjadi `True`.

Pola wajib:

```python
stopper = GracefulStop()
stopper.install()

@client.on(events.NewMessage(chat_entity))
async def handler(event):
    if stopper.is_stopped:
        return
    # proses pesan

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

Tanpa pola ini, task bisa menunggu timeout stop dan session Telethon lebih berisiko rusak.

## 6. Template Ringkas

```python
from __future__ import annotations

import asyncio
import os

from telethon import TelegramClient, events

from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "isi_api_hash_default_kalau_test_manual"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

chat = os.getenv("TASK_CONFIG_TARGET_CHAT", "me")
command_awal = os.getenv("TASK_CONFIG_COMMAND_AWAL", "/start")


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()
    chat_entity = await client.get_input_entity(chat)

    @client.on(events.NewMessage(chat_entity))
    async def handler(event):
        if stopper.is_stopped:
            return
        if (event.raw_text or "").lower() == "ping":
            await event.reply("pong")

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())
    try:
        print(f"Task start: {ctx.task_name} session={ctx.session_profile}")
        await client.send_message(chat_entity, command_awal)
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
```

## 7. Anti-Pattern

Hindari ini:

- `time.sleep(...)` di async function.
- `input()` di task.
- Membuat `TelegramClient` di top-level.
- Tidak cek `stopper.is_stopped` di handler.
- Tidak punya `_shutdown_watcher()`.
- Menaruh token/API hash rahasia di log.
- Mengubah file `.session` saat task lain sedang memakai session yang sama.

## 8. Task Non-Python

Controller juga bisa menjalankan `.sh`, `.js`, `.ts`, `.rb`, `.pl`, `.lua`, `.ps1`, `.bat`, `.cmd`, dan `.exe`.

Untuk non-Python task:

- Baca config dari env var `TASK_CONFIG_*`.
- Tulis output ke stdout/stderr agar masuk log.
- Handle SIGINT/SIGTERM jika runner mendukung.
- Exit code `0` berarti sukses, non-zero dianggap crash.

## 9. Checklist Sebelum Deploy

- Script ada di folder `tasks/`.
- File `.session` ada di folder `sessions/`.
- `.env` sudah berisi `BOT_TOKEN`, `CONTROLLER_API_ID`, `CONTROLLER_API_HASH`, dan `WHITELIST_USER_IDS`.
- Task sudah di-Refresh dari dashboard.
- Task sudah Enable.
- Task sudah Pick Session.
- Jika perlu schedule, `Set Time` sudah diisi `HH:MM`.
- Config task sudah dibuat dengan key yang sesuai env var.
- Script memakai `GracefulStop`.
- Stop task sudah dites dan client disconnect rapi.
- Log task bisa dibaca dari menu Logs.

## Profile Multi-Akun

Untuk multi-akun, jangan menjalankan dua task random dengan session yang sama. Gunakan **Profiles**:

1. Buat profile untuk setiap akun.
2. Set session profile.
3. Set default task.
4. Jalankan **Run Profile**.
5. Tambahkan takeover schedule jika ada event jam tertentu.

Takeover behavior:

- Saat jadwal takeover masuk, default task profile dihentikan.
- Takeover task dijalankan dengan `PROFILE_MODE=TAKEOVER`.
- Jika script takeover exit sendiri, controller langsung balik ke default.
- Jika durasi habis, controller stop takeover lalu balik ke default.
- Jika takeover crash, error dicatat dan controller tetap mencoba balik ke default.

Session safety:

- Satu session hanya boleh dipakai oleh satu profile aktif.
- Dua profile dengan session berbeda boleh jalan paralel.
- Task lama tetap bisa **Run Now** manual untuk debugging, tapi schedule utama ada di Profiles.

## Cara Update Project

Sebelum update, backup:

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

Lalu update:

```bash
git pull
pip install -r requirements.txt
python tools/setup_check.py
python run_bot.py
```
