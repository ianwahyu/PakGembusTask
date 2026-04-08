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

chat = "kampungmaifamxbot"

PET_NAME = os.getenv("TASK_CONFIG_PET_NAME", "cat")
TARGET_LEVEL = int(os.getenv("TASK_CONFIG_TARGET_LEVEL", "100"))
DELAY = 2

current_level = 0
current_power = 0
is_running = True
needs_upgrade = False


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


def print_header(text):
    print(f"\n{'=' * 55}")
    print(f"  {text}")
    print(f"{'=' * 55}")


def print_progress(lvl, pwr, target):
    progress = (lvl / target) * 100
    bar_length = 30
    filled = int(bar_length * lvl / target)
    bar = "█" * filled + "░" * (bar_length - filled)
    print(f"   [{bar}] {progress:.1f}%")
    print(f"   Level: {lvl}/{target} | Power: {pwr:,}")


async def main():
    global current_level, current_power, is_running, needs_upgrade

    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        global current_level, current_power, is_running, needs_upgrade

        if stopper.is_stopped:
            return

        text = event.raw_text

        if "Pet @KampungMaifamBot" in text or "Pet @KampungMaifamXBot" in text:
            level_match = re.search(r"Level:\s*(\d+)", text)
            if level_match:
                current_level = int(level_match.group(1))

            power_match = re.search(r"Power:\s*([\d,]+)", text)
            if power_match:
                current_power = int(power_match.group(1).replace(",", ""))

            print(f"[{timestamp()}] Status Pet: Level {current_level}, Power {current_power:,}")
            print_progress(current_level, current_power, TARGET_LEVEL)

            if current_level >= TARGET_LEVEL:
                print_header(f"TARGET TERCAPAI! Level {current_level}")
                is_running = False
                return

            if "memerlukan perlakukan ekstra" in text or "klik Upgrade" in text:
                needs_upgrade = True
                print(f"[{timestamp()}] Pet memerlukan UPGRADE untuk naik level!")
                await asyncio.sleep(DELAY)
                await event.click(text="Upgrade")
                return

            if "Beri makan" in text or "PetFood dimiliki" in text:
                needs_upgrade = False
                print(f"[{timestamp()}] Memberikan makan...")
                await asyncio.sleep(DELAY)
                await event.click(text="Beri Makan")
                return

        if "menginginkan makanan khusus" in text and "Level" in text:
            upgrade_level_match = re.search(r"Level\s*(\d+):", text)
            if upgrade_level_match:
                upgrade_to_level = int(upgrade_level_match.group(1))
                print(f"[{timestamp()}] Upgrade ke Level {upgrade_to_level}...")

                if upgrade_to_level > TARGET_LEVEL:
                    print_header(f"TARGET TERCAPAI! Level {current_level}")
                    print(f"[{timestamp()}] Upgrade ke Level {upgrade_to_level} dibatalkan (melebihi target {TARGET_LEVEL})!")
                    is_running = False
                    return

            if "❌" in text:
                print(f"[{timestamp()}] Material tidak cukup untuk upgrade!")
                print(f"   Silakan kumpulkan material yang diperlukan.")
                is_running = False
                return

            print(f"[{timestamp()}] Semua material tersedia! Melakukan upgrade...")
            await asyncio.sleep(DELAY)
            await event.click(text="Upgrade")
            return

        if "Berhasil memberi makan" in text or "Berhasil meningkatkan level" in text:
            level_match = re.search(r"Level:\s*\d+\s*>>\s*(\d+)", text)
            if level_match:
                new_level = int(level_match.group(1))
                current_level = new_level
                print(f"[{timestamp()}] Level UP! -> Level {new_level}")

            power_match = re.search(r"Power:\s*[\d,]+\s*>>\s*([\d,]+)", text)
            if power_match:
                new_power = int(power_match.group(1).replace(",", ""))
                current_power = new_power

            print_progress(current_level, current_power, TARGET_LEVEL)

            if current_level >= TARGET_LEVEL:
                print_header(f"TARGET TERCAPAI! Level {current_level}")
                print(f"[{timestamp()}] Script berhenti. Pet sudah level {current_level}!")
                is_running = False
                return

            if "memerlukan perlakukan ekstra" in text or "klik Upgrade" in text:
                print(f"[{timestamp()}] Pet memerlukan UPGRADE untuk naik level!")
                await asyncio.sleep(DELAY)
                await event.click(text="Upgrade")
                return

            await asyncio.sleep(DELAY)
            try:
                await event.click(text="Beri Makan")
            except Exception:
                await event.respond(f"/pet_{PET_NAME}")
            return

        if "tidak memiliki cukup" in text.lower():
            print(f"[{timestamp()}] PetFood tidak cukup!")
            is_running = False
            return

        if "tunggu" in text.lower() and "detik" in text.lower():
            wait_match = re.search(r"(\d+)\s*detik", text.lower())
            if wait_match:
                wait_time = int(wait_match.group(1)) + 2
                print(f"[{timestamp()}] Cooldown {wait_time}s...")
                await asyncio.sleep(wait_time)
                await event.respond(f"/pet_{PET_NAME}")
            return

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        print("\n")
        print("AUTO PET LEVELING & UPGRADE BOT")
        print(f"  Pet Target  : {PET_NAME}")
        print(f"  Target Level: {TARGET_LEVEL}")
        print(f"  Delay       : {DELAY}s")
        print(f"  Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("")

        print(f"[{timestamp()}] Mengecek status pet {PET_NAME}...")
        await client.send_message(chat, f"/pet_{PET_NAME}")
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
