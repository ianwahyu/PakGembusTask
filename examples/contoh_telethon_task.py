from __future__ import annotations

import asyncio
import os
from datetime import datetime

from telethon import TelegramClient, events

from app.task_sdk import GracefulStop, load_task_context

# Credential dikirim otomatis oleh controller lewat env var.
# Kalau script dijalankan manual di luar controller, fallback di kanan akan dipakai.
api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "isi_api_hash_default_kalau_test_manual"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

# Config bisa diatur dari menu Task > Config.
# Contoh key TARGET_CHAT akan masuk sebagai TASK_CONFIG_TARGET_CHAT.
# BAGIAN YANG PERLU DIEDIT USER:
# - chat: username/id target bot atau chat.
# - command_awal: command pertama yang dikirim saat task start.
# - jeda_detik: delay kecil sebelum respond/click.
chat = os.getenv("TASK_CONFIG_TARGET_CHAT", "me")
command_awal = os.getenv("TASK_CONFIG_COMMAND_AWAL", "/start")
jeda_detik = int(os.getenv("TASK_CONFIG_JEDA_DETIK", "2"))


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


async def main():
    # Context berisi info task dari controller: nama task, run_id, session, log path, dll.
    ctx = load_task_context()

    # GracefulStop membuat task bisa berhenti rapi saat tombol Stop ditekan di controller.
    stopper = GracefulStop()
    stopper.install()

    # Pola ini sama seperti task produksi: client dibuat dari session_path, api_id, api_hash.
    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    # Resolve target chat sekali di awal agar handler hanya menerima pesan dari chat ini.
    chat_entity = await client.get_input_entity(chat)

    @client.on(events.NewMessage(chat_entity))
    async def handler(event):
        # Jangan proses pesan baru kalau controller sedang menghentikan task.
        if stopper.is_stopped:
            return

        text = event.raw_text or ""
        print(f"[{timestamp()}] Pesan masuk: {text[:80]}")

        # BAGIAN YANG PERLU DIEDIT USER:
        # Tambahkan/ubah kondisi di bawah sesuai pesan dari bot target.
        # Contoh 1: balas pesan berdasarkan teks.
        # Ganti kondisi dan response ini sesuai kebutuhan task kamu.
        if "ping" in text.lower():
            await asyncio.sleep(jeda_detik)
            await event.respond("pong")
            return

        # Contoh 2: klik tombol pertama di pesan bot.
        # Ubah index/text tombol sesuai UI bot target.
        if "tombol" in text.lower():
            await asyncio.sleep(jeda_detik)
            await event.click(0)
            return

        # Contoh 3: kirim laporan ke Saved Messages.
        # Biasanya dipakai saat task selesai atau mencapai batas tertentu.
        # Ubah isi laporan sesuai kebutuhan task kamu.
        if "selesai" in text.lower():
            await asyncio.sleep(jeda_detik)
            await client.send_message("me", "Task selesai.")
            return

    async def _shutdown_watcher():
        # Saat Stop ditekan, stopper.wait() selesai lalu client diputus rapi.
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        # Bagian ini biasanya menjadi "kick off" task, misalnya kirim /pet_hutan atau command slot.
        print("")
        print("CONTOH TELETHON TASK")
        print(f"Task    : {ctx.task_name}")
        print(f"Session : {ctx.session_profile}")
        print(f"Chat    : {chat}")
        print(f"Started : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("")

        await client.send_message(chat_entity, command_awal)
        await client.run_until_disconnected()
    finally:
        # Cleanup wajib agar file .session tidak ditinggal dalam kondisi koneksi menggantung.
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
