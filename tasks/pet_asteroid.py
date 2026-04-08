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

chat = "kampungmaifamx4bot"

AREA = int(os.getenv("TASK_CONFIG_AREA", "9"))
TOTAL_POWER = int(os.getenv("TASK_CONFIG_TOTAL_POWER", "1000000"))


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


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

        if "Kamu menelusuri Area" in text and "dihadang oleh anomali-anomali:" in text:
            match = re.search(r"Total Power:\s*([\d,]+)", text)
            enemy_power = int(match.group(1).replace(",", "")) if match else 0
            log(f"Enemy Power: {enemy_power:,}")

            ready_pets = re.findall(r"/pet_xx_(\w+)", text)

            if ready_pets:
                if enemy_power >= TOTAL_POWER:
                    log(f"Terlalu kuat! ({enemy_power:,} >= {TOTAL_POWER:,}) Skip...")
                    await asyncio.sleep(2)
                    await event.respond(f"/pet_Area_{AREA}")
                else:
                    attacker = ready_pets[0]
                    log(f"Serang dengan {attacker}")
                    await asyncio.sleep(2)
                    await event.respond(f"/pet_xx_{attacker}")
            else:
                cooldowns = re.findall(r"\((\d{2}):(\d{2})\)", text)
                if cooldowns:
                    wait = min(int(m) * 60 + int(s) for m, s in cooldowns) + 2
                    log(f"Cooldown {wait}s...")
                    await asyncio.sleep(wait)
                await event.respond(f"/pet_Area_{AREA}")
            return

        if "berhasil mengalahkannya" in text:
            log("Berhasil! Cari lagi...")
            await asyncio.sleep(3)
            await event.respond(f"/pet_Area_{AREA}")
            return

        if "anomali sudah pergi" in text:
            log("Anomali pergi, cari lagi...")
            await asyncio.sleep(2)
            await event.respond(f"/pet_Area_{AREA}")
            return

        if "namun sayang sekali mereka terlalu kuat" in text or "harus beristirahat" in text:
            log("Kalah! Telusuri lagi...")
            await asyncio.sleep(2)
            await event.click(text="Telusuri Area")
            return

        if "Telusuri Area" in text and "tangkap anomali-anomali yang ada" in text:
            log(f"Klik Telusuri Area...")
            await asyncio.sleep(2)
            await event.click(text="Telusuri Area")
            return

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        print("\nPET ASTEROID HUNTER")
        print(f"   Area: {AREA} | Max Power: {TOTAL_POWER:,}")
        print(f"   Started: {datetime.now().strftime('%H:%M:%S')}\n")

        log(f"Memulai /pet_Area_{AREA}...")
        await client.send_message(chat, f"/pet_Area_{AREA}")
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
