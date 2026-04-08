from __future__ import annotations

import asyncio
import json
import os
import random
import re

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.types import InputMessagesFilterVideo, MessageMediaDocument, DocumentAttributeVideo

from app.task_sdk import GracefulStop, load_task_context

API_ID = int(os.getenv("TG_API_ID", "0")) or 224069
API_HASH = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
SESSION_NAME = os.getenv("TASK_SESSION_PATH", "") or "gaea"

BATCH_SIZE = 1000
STATE_FILE = "scan_state.json"

JEDA_MIN = 10
JEDA_MAX = 30

MY_ID = None
is_scanning = False


def bytes_to_mb(size_bytes):
    return round(size_bytes / (1024 * 1024), 2)


def get_video_duration(attributes):
    for attr in attributes:
        if isinstance(attr, DocumentAttributeVideo):
            return attr.duration
    return None


def format_durasi(detik):
    jam = detik // 3600
    menit = (detik % 3600) // 60
    sisa = detik % 60
    if jam > 0:
        return f"{jam}j {menit}m {sisa}s"
    return f"{menit}m {sisa}s"


def parse_durasi(text):
    total = 0
    matches = re.findall(r"(\d+)(h|m|s)", text.lower())
    for nilai, satuan in matches:
        if satuan == "h":
            total += int(nilai) * 3600
        elif satuan == "m":
            total += int(nilai) * 60
        elif satuan == "s":
            total += int(nilai)
    return total if total > 0 else None


def save_state(state: dict):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {}


def clear_state():
    if os.path.exists(STATE_FILE):
        os.remove(STATE_FILE)


async def resolve_target(client, target_str):
    if target_str == "me":
        return "me"

    if re.match(r"^-?\d+$", target_str):
        raw_id = int(target_str)
        async for dialog in client.iter_dialogs():
            if dialog.entity.id == abs(raw_id):
                return dialog.entity

        from telethon.tl.types import PeerChannel, PeerChat
        try:
            return await client.get_entity(PeerChannel(abs(raw_id)))
        except Exception:
            try:
                return await client.get_entity(PeerChat(abs(raw_id)))
            except Exception:
                raise ValueError(f"Tidak bisa menemukan grup ID `{target_str}`.")

    return await client.get_entity(target_str)


async def auto_scan(client, state: dict):
    global is_scanning
    is_scanning = True

    try:
        target_raw = state["target_raw"]
        min_detik = state["min_detik"]
        max_detik = state["max_detik"]
        min_mb = state["min_mb"]

        try:
            target = await resolve_target(client, target_raw)
        except ValueError as e:
            await client.send_message("me", f"Error: {e}")
            is_scanning = False
            return

        label = "Saved Messages" if target == "me" else getattr(target, "title", target_raw)
        total_video_found = 0
        total_scanned = 0
        batch_no = state.get("batch_no", 1)
        offset_id = state.get("last_offset_id", 0)

        await client.send_message(
            "me",
            f"Auto Scan dimulai!\n"
            f"Target: {label}\n"
            f"Filter: `{format_durasi(min_detik)}` -> `{'inf' if not max_detik else format_durasi(max_detik)}`\n"
            f"Min size: `{min_mb} MB`\n"
            f"Batch size: `{BATCH_SIZE}` | Jeda: `{JEDA_MIN}-{JEDA_MAX}` detik\n"
            f"Ketik `/stop` untuk berhenti",
        )

        reached_end = False
        while is_scanning:
            hasil_batch = []
            total_scan_batch = 0
            last_msg_id = offset_id

            try:
                async for message in client.iter_messages(
                    target, limit=BATCH_SIZE, offset_id=offset_id, reverse=False, filter=InputMessagesFilterVideo
                ):
                    if not is_scanning:
                        break

                    last_msg_id = message.id
                    total_scan_batch += 1

                    if not message.media:
                        continue
                    if not isinstance(message.media, MessageMediaDocument):
                        continue

                    doc = message.media.document
                    if not doc.mime_type.startswith("video/"):
                        continue

                    durasi = get_video_duration(doc.attributes)
                    if durasi is None:
                        continue

                    if durasi < min_detik:
                        continue
                    if max_detik and durasi > max_detik:
                        continue

                    size_mb = bytes_to_mb(doc.size)
                    if size_mb < min_mb:
                        continue

                    hasil_batch.append(
                        {
                            "message": message,
                            "ukuran_mb": size_mb,
                            "durasi": durasi,
                            "tanggal": message.date.strftime("%Y-%m-%d %H:%M"),
                        }
                    )

            except FloodWaitError as e:
                await client.send_message("me", f"FloodWait! Auto pause `{e.seconds}` detik...")
                await asyncio.sleep(e.seconds + 5)
                continue
            except Exception as e:
                await client.send_message("me", f"Error: `{e}`")
                break

            total_scanned += total_scan_batch
            total_video_found += len(hasil_batch)

            await client.send_message(
                "me",
                f"Batch #{batch_no} selesai\n"
                f"Scan: `{total_scan_batch}` pesan | Cocok: `{len(hasil_batch)}` video\n"
                f"Total sejauh ini: `{total_scanned}` pesan | `{total_video_found}` video",
            )

            if hasil_batch:
                hasil_batch.sort(key=lambda x: x["durasi"], reverse=True)
                for v in hasil_batch:
                    if not is_scanning:
                        break
                    try:
                        caption = (
                            f"`{format_durasi(v['durasi'])}` | "
                            f"`{v['ukuran_mb']} MB` | "
                            f"`{v['tanggal']}`"
                        )
                        await client.send_message("me", caption, parse_mode="md")
                        await client.forward_messages("me", v["message"])
                        await asyncio.sleep(random.uniform(0.5, 1.5))
                    except Exception as e:
                        await client.send_message("me", f"Gagal forward: `{e}`")

            if total_scan_batch < BATCH_SIZE:
                reached_end = True

            offset_id = last_msg_id
            batch_no += 1
            save_state(
                {
                    "target_raw": target_raw,
                    "min_detik": min_detik,
                    "max_detik": max_detik,
                    "min_mb": min_mb,
                    "last_offset_id": offset_id,
                    "batch_no": batch_no,
                }
            )

            if reached_end or not is_scanning:
                break

            jeda = random.randint(JEDA_MIN, JEDA_MAX)
            await client.send_message("me", f"Jeda `{jeda}` detik sebelum Batch #{batch_no}...")
            await asyncio.sleep(jeda)

        if reached_end:
            await client.send_message(
                "me",
                f"Scan selesai!\n"
                f"Total scan: `{total_scanned}` pesan\n"
                f"Total video ditemukan: `{total_video_found}` video",
            )
            clear_state()
        else:
            await client.send_message(
                "me",
                f"Scan dihentikan\n"
                f"Sudah scan: `{total_scanned}` pesan\n"
                f"Video ditemukan: `{total_video_found}` video\n"
                f"Progress tersimpan. Lanjut dengan `/resume`",
            )

    finally:
        is_scanning = False


async def main():
    global MY_ID, is_scanning

    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(SESSION_NAME, API_ID, API_HASH)
    await client.start()

    me = await client.get_me()
    MY_ID = me.id
    print(f"Login: {me.first_name} (ID: {MY_ID})")

    print("Loading dialogs...")
    await client.get_dialogs()
    print("Siap!")

    panduan = (
        "Video Finder - Auto Scan + Preview\n\n"
        "Command:\n"
        "`/scan <target> [min:X] [max:X] [size:X]`\n"
        "`/resume` -> Lanjut scan yang tertunda\n"
        "`/stop` -> Hentikan scan\n\n"
        "Contoh:\n"
        "`/scan 3819411292 min:10m`\n"
        "`/scan me min:30m max:2h size:50`\n"
        "`/scan @grupku min:1h`\n\n"
        f"Batch: `{BATCH_SIZE}` pesan | Jeda: `{JEDA_MIN}-{JEDA_MAX}` detik"
    )
    await client.send_message("me", panduan)

    @client.on(events.NewMessage(outgoing=True, chats=MY_ID))
    async def handler(event):
        global is_scanning
        if stopper.is_stopped:
            return

        text = event.raw_text.strip()
        print(f"[DEBUG] {text}")

        if text == "/stop":
            if is_scanning:
                is_scanning = False
                await client.send_message("me", "Menghentikan scan... tunggu sebentar.")
            else:
                await client.send_message("me", "Tidak ada scan yang berjalan.")

        elif text == "/resume":
            if is_scanning:
                await client.send_message("me", "Scan sedang berjalan!")
                return
            state = load_state()
            if not state:
                await client.send_message("me", "Tidak ada progress tersimpan.")
                return
            await client.send_message("me", f"Resume dari Batch #{state.get('batch_no', 1)}...")
            asyncio.create_task(auto_scan(client, state))

        elif text.startswith("/scan"):
            if is_scanning:
                await client.send_message("me", "Scan sedang berjalan! Ketik `/stop` dulu.")
                return

            parts = text.split()
            if len(parts) < 2:
                await client.send_message("me", "Format: `/scan <target> min:10m`")
                return

            full_text = text.lower()
            min_str = re.search(r"min:(\S+)", full_text)
            max_str = re.search(r"max:(\S+)", full_text)
            size_str = re.search(r"size:(\d+)", full_text)

            state = {
                "target_raw": parts[1],
                "min_detik": parse_durasi(min_str.group(1)) if min_str else 0,
                "max_detik": parse_durasi(max_str.group(1)) if max_str else None,
                "min_mb": float(size_str.group(1)) if size_str else 0,
                "last_offset_id": 0,
                "batch_no": 1,
            }

            clear_state()
            asyncio.create_task(auto_scan(client, state))

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        print("Siap menerima command...")
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
