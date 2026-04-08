# Panduan Membuat Task Script Baru

Dokumen ini menjelaskan aturan dan konvensi yang **wajib** diikuti saat menulis script task baru agar kompatibel dengan PakGembusTask Controller.

---

## Daftar Isi

1. [Aturan Wajib](#1-aturan-wajib)
2. [Environment Variable](#2-environment-variable)
3. [Task Config](#3-task-config-dari-bot)
4. [Struktur Script](#4-struktur-script)
5. [Template](#5-template)
6. [Anti-Pattern](#6-anti-pattern-yang-harus-dihindari)
7. [Task dengan Event Handler Telethon](#7-task-dengan-event-handler-telethon)
8. [Task Non-Telethon](#8-task-non-telethon)
9. [Checklist Sebelum Deploy](#9-checklist-sebelum-deploy)

---

## 1. Aturan Wajib

| # | Aturan | Alasan |
|---|--------|--------|
| 1 | Entry point harus berupa `async def main()` yang dipanggil dari `asyncio.run(main())` | Controller menjalankan script sebagai subprocess, tidak ada event loop yang dibagikan |
| 2 | Gunakan `from app.task_sdk import GracefulStop, load_task_context` | Menyediakan akses ke env var dan mekanisme shutdown yang rapi |
| 3 | Instal `GracefulStop` di awal `main()` dan cek `stopper.is_stopped` di loop | Controller mengirim SIGINT/SIGTERM untuk menghentikan task |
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
| `TASK_SESSION_PATH` | `C:\...\sessions\gembus.session` | Path absolut file .session |
| `TG_API_ID` | `224069` | API ID Telegram |
| `TG_API_HASH` | `f2ddfd53867f28a3b6b98e80fa010e9d` | API hash Telegram |
| `TASK_LOG_PATH` | `C:\...\logs\tasks\pet.log` | Path file log task |
| `PYTHONPATH` | `C:\...\PakGembusTask` | Supaya `from app.task_sdk import ...` berfungsi |

### Env Var Config (per task, dikonfigurasi dari bot)

| Variable | Contoh | Penjelasan |
|----------|--------|------------|
| `TASK_CONFIG_TARGET_SPOT` | `GuaEmas` | Config key-value, prefix `TASK_CONFIG_` |
| `TASK_CONFIG_ELEVASIO` | `20` | Config key-value |
| `TASK_CONFIG_*` | (bebas) | Semua config yang ditambahkan via bot |

### Cara Baca Env Var di Script

```python
import os

# Credentials — wajib fallback ke hardcoded untuk testing manual
api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

# Config — wajib fallback ke default value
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
- Nama harus deskriptif, contoh: `TARGET_SPOT`, `ELEVASIO`, `ATTACK_TOLERANCE`, `MIN_FOOD_TO_ATTACK`
- Default value harus aman (tidak membuat script crash jika config belum diatur)

---

## 4. Struktur Script

Setiap task script **wajib** mengikuti struktur ini:

```
Bagian 1: Imports
Bagian 2: Konstanta dan konfigurasi (dari env var)
Bagian 3: Fungsi helper
Bagian 4: async def main()
Bagian 5: if __name__ == "__main__"
```

### Penjelasan per bagian:

**Bagian 1 — Imports**

```python
from __future__ import annotations

import asyncio
import os
# ... import lainnya

from app.task_sdk import GracefulStop, load_task_context
```

- `from __future__ import annotations` wajib di baris pertama
- `from app.task_sdk import ...` wajib ada
- Jangan import `TelegramClient` di top-level jika script berbasis Telethon

**Bagian 2 — Konstanta**

```python
api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

MY_CONFIG = os.getenv("TASK_CONFIG_MY_CONFIG", "default_value")
```

- Semua credentials baca dari env var
- Hardcoded value hanya sebagai fallback untuk testing manual

**Bagian 3 — Helper functions**

```python
def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
```

**Bagian 4 — async def main()**

```python
async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    # ... buat client, register handler, dll

    try:
        # ... jalankan bot
        await client.run_until_disconnected()
    finally:
        # ... cleanup
        await client.disconnect()
```

**Bagian 5 — Entry point**

```python
if __name__ == "__main__":
    asyncio.run(main())
```

---

## 5. Template

### Template A: Task Telethon dengan Event Handler

Untuk task yang merespons pesan dari bot Telegram (misalnya game bot).

```python
from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime

from telethon import TelegramClient, events

from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

chat = "target_bot_username"
MY_PARAM = os.getenv("TASK_CONFIG_MY_PARAM", "default")


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        if stopper.is_stopped:
            return

        text = event.raw_text

        # ... logika handler di sini
        # Gunakan await asyncio.sleep() bukan sleep()
        # Jangan gunakan input()

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        print(f"Task {ctx.task_name} dimulai")
        await client.send_message(chat, "/start")
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
```

### Template B: Task Telethon Sederhana (Tanpa Handler)

Untuk task yang melakukan aksi satu arah (scraping, fetching, dll).

```python
from __future__ import annotations

import asyncio

from app.task_sdk import GracefulStop, build_telethon_client, load_task_context


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = build_telethon_client(ctx)
    await client.connect()

    try:
        print(f"{ctx.task_name} dimulai")
        while not stopper.is_stopped:
            # ... logika utama di sini
            await asyncio.sleep(30)
    finally:
        await client.disconnect()
        print(f"{ctx.task_name} selesai")


if __name__ == "__main__":
    asyncio.run(main())
```

### Template C: Task Non-Telethon

Untuk task yang tidak membutuhkan Telegram client.

```python
from __future__ import annotations

import asyncio

from app.task_sdk import GracefulStop, load_task_context


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    print(f"Task {ctx.task_name} dimulai")

    while not stopper.is_stopped:
        # ... logika utama di sini
        await asyncio.sleep(10)

    print(f"{ctx.task_name} shutdown rapi")


if __name__ == "__main__":
    asyncio.run(main())
```

---

## 6. Anti-Pattern yang Harus Dihindari

### ❌ Jangan: Blocking `sleep()`

```python
from time import sleep
sleep(2)  # MEMBLOKIR event loop!
```

### ✅ Gunakan: `await asyncio.sleep()`

```python
await asyncio.sleep(2)
```

---

### ❌ Jangan: Hardcoded credentials tanpa fallback

```python
api_id = 224069
api_hash = "f2ddfd53867f28a3b6b98e80fa010e9d"
```

### ✅ Gunakan: Env var dengan fallback

```python
api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
```

---

### ❌ Jangan: Telethon client di top-level

```python
from telethon import TelegramClient
client = TelegramClient('gembus', api_id, api_hash).start()

@client.on(events.NewMessage(chat))
async def handler(event):
    ...

with client:
    client.loop.run_until_complete(main())
```

Ini membuat event loop di top-level yang bentrok dengan `asyncio.run()`.

### ✅ Gunakan: Client di dalam `main()` dengan shutdown watcher

```python
async def main():
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        if stopper.is_stopped:
            return
        ...

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())
    try:
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
```

---

### ❌ Jangan: `input()` untuk konfigurasi

```python
PET_NAME = input("Nama pet: ")
```

Script berjalan sebagai subprocess, tidak ada stdin. Akan hang forever.

### ✅ Gunakan: Env var config

```python
PET_NAME = os.getenv("TASK_CONFIG_PET_NAME", "cat")
```

Lalu atur value-nya dari bot: Task Detail > Config > Tambah `PET_NAME`

---

### ❌ Jangan: Global state tanpa proteksi stopper

```python
@client.on(events.NewMessage(chat))
async def handler(event):
    # Tidak cek stopper — bisa jalan setelah task seharusnya sudah stop
    await asyncio.sleep(2)
    await event.respond("/command")
```

### ✅ Gunakan: Cek stopper di setiap handler

```python
@client.on(events.NewMessage(chat))
async def handler(event):
    if stopper.is_stopped:
        return
    await asyncio.sleep(2)
    await event.respond("/command")
```

---

### ❌ Jangan: `with client:` pattern lama

```python
with client:
    client.loop.run_until_complete(main())
```

### ✅ Gunakan: `asyncio.run(main())`

```python
if __name__ == "__main__":
    asyncio.run(main())
```

---

## 7. Task dengan Event Handler Telethon

Untuk task yang merespons pesan (game bot, automation bot), ada pola khusus:

### Shutdown Watcher

Wajib membuat task yang menunggu sinyal stop lalu disconnect client:

```python
async def _shutdown_watcher():
    await stopper.wait()
    await client.disconnect()

shutdown_task = asyncio.create_task(_shutdown_watcher())
```

Tanpa ini, `client.run_until_disconnected()` tidak akan pernah return saat controller mengirim SIGINT.

### Pattern Handler

```python
@client.on(events.NewMessage(chat))
async def handler(event):
    # 1. Selalu cek stopper dulu
    if stopper.is_stopped:
        return

    text = event.raw_text

    # 2. Match keyword
    if "keyword" in text:
        # 3. Delay pakai asyncio.sleep
        await asyncio.sleep(2)
        # 4. Aksi
        await event.respond("/command")
        return
```

### Background Task (opsional)

Jika task punya loop background (statistik, heartbeat):

```python
async def background_job():
    while not stopper.is_stopped:
        print("statistik...")
        await asyncio.sleep(60)

bg_task = asyncio.create_task(background_job())
# ... di finally:
bg_task.cancel()
```

---

## 8. Task Non-Telethon

Untuk task yang tidak pakai Telegram client:

```python
from __future__ import annotations

import asyncio
import os

import requests

from app.task_sdk import GracefulStop, load_task_context


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    URL = os.getenv("TASK_CONFIG_API_URL", "https://api.example.com/data")

    while not stopper.is_stopped:
        try:
            data = requests.get(URL).json()
            print(f"Data: {data}")
        except Exception as e:
            print(f"Error: {e}")

        await asyncio.sleep(30)

    print("Task selesai")


if __name__ == "__main__":
    asyncio.run(main())
```

Catatan: untuk HTTP request dalam async context, `requests` bekerja karena call-nya singkat. Untuk request yang berat, pertimbangkan `aiohttp`.

---

## 9. Checklist Sebelum Deploy

Sebelum menaruh script baru ke folder `tasks/`, pastikan:

- [ ] Entry point adalah `async def main()` dipanggil via `asyncio.run(main())`
- [ ] Menggunakan `from app.task_sdk import GracefulStop, load_task_context`
- [ ] `GracefulStop` diinstal di awal `main()` dan dicek di loop/handler
- [ ] Tidak ada `from time import sleep` atau `time.sleep()` — ganti dengan `await asyncio.sleep()`
- [ ] Tidak ada `input()` — ganti dengan `os.getenv("TASK_CONFIG_*", "default")`
- [ ] Credentials dibaca dari `os.getenv("TG_API_ID", ...)`, `os.getenv("TG_API_HASH", ...)`, `os.getenv("TASK_SESSION_PATH", ...)`
- [ ] TelegramClient dibuat di dalam `main()`, bukan top-level
- [ ] Event handler Telethon dicek `if stopper.is_stopped: return`
- [ ] Ada shutdown watcher: `asyncio.create_task(_shutdown_watcher())`
- [ ] Cleanup di `finally` block: `await client.disconnect()`
- [ ] Bisa dijalankan manual (tanpa controller) dengan hardcoded fallback values
- [ ] `print()` digunakan untuk logging (output otomatis masuk ke `logs/tasks/*.log`)

### Testing Manual

Sebelum deploy ke controller, test script secara mandiri:

```bash
cd C:\Users\IT\Desktop\Project\PakGembusTask
python tasks/script_baru.py
```

Pastikan:
1. Script berjalan tanpa error
2. Bisa dihentikan dengan `Ctrl+C` tanpa hang
3. Output muncul di console

### Deploy ke Controller

1. Taruh script ke folder `tasks/`
2. Di bot Telegram, tekan **Refresh** di dashboard
3. Buka **Tasks**, pilih script baru
4. Atur **Enable**, **Set Time**, **Pick Session**
5. Tambahkan **Config** jika diperlukan
6. Tekan **Run Now** untuk test
7. Cek **Task Log** untuk melihat output

---

## Referensi

| File | Penjelasan |
|------|------------|
| `app/task_sdk.py` | SDK: `load_task_context()`, `GracefulStop`, `build_telethon_client()` |
| `app/runtime.py` | Runtime manager: spawn subprocess, inject env var |
| `app/controller.py` | Bot UI: config management, log viewer |
| `app/database.py` | Database: `task_configs` table |
| `examples/heartbeat_task.py` | Template task non-Telethon paling sederhana |
| `examples/telethon_task_template.py` | Template task Telethon dasar |
| `tasks/pet.py` | Contoh task Telethon kompleks dengan handler |
| `tasks/gbk_farming.py` | Contoh task dengan TASK_CONFIG_* |
