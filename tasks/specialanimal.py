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

ITEM_NAME = os.getenv("TASK_CONFIG_ITEM_NAME", "DragonEgg")
ITEM_AMOUNT = int(os.getenv("TASK_CONFIG_ITEM_AMOUNT", "1"))
LOOP_COUNT = int(os.getenv("TASK_CONFIG_LOOP_COUNT", "0"))
DELAY = 2
LOOP_DELAY = 0
TIMEOUT = 30

current_cycle = 0
is_running = True
response_received = asyncio.Event()


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


def print_header(text):
    print(f"\n{'=' * 55}")
    print(f"  {text}")
    print(f"{'=' * 55}")


def print_progress(cycle, total):
    if total > 0:
        progress = (cycle / total) * 100
        bar_length = 30
        filled = int(bar_length * cycle / total)
        bar = "█" * filled + "░" * (bar_length - filled)
        print(f"   [{bar}] {progress:.1f}%")
        print(f"   Siklus: {cycle}/{total}")
    else:
        print(f"   Siklus: {cycle} (Infinite Mode)")


async def wait_for_response(action_name):
    global response_received

    response_received.clear()
    print(f"[{timestamp()}] Menunggu response...")

    try:
        await asyncio.wait_for(response_received.wait(), timeout=TIMEOUT)
        print(f"[{timestamp()}] Response diterima!")
    except asyncio.TimeoutError:
        print(f"[{timestamp()}] Timeout! Tidak ada response dalam {TIMEOUT}s, melanjutkan...")

    await asyncio.sleep(DELAY)


async def run_automation(client):
    global current_cycle, is_running

    while is_running:
        current_cycle += 1

        print_header(f"Siklus #{current_cycle} - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print_progress(current_cycle, LOOP_COUNT)

        print(f"\n[{timestamp()}] Mengirim: /add_{ITEM_NAME}_{ITEM_AMOUNT}")
        await client.send_message(chat, f"/add_{ITEM_NAME}_{ITEM_AMOUNT}")
        await wait_for_response("add_item")

        print(f"[{timestamp()}] Mengirim: /collectAnimal")
        await client.send_message(chat, "/collectAnimal")
        await wait_for_response("collect_animal")

        print(f"[{timestamp()}] Siklus #{current_cycle} selesai!")

        if LOOP_COUNT > 0 and current_cycle >= LOOP_COUNT:
            print_header(f"TARGET TERCAPAI! {current_cycle} siklus selesai!")
            is_running = False
            break

        if LOOP_DELAY > 0:
            print(f"[{timestamp()}] Menunggu {LOOP_DELAY} detik sebelum siklus berikutnya...")
            await asyncio.sleep(LOOP_DELAY)


async def main():
    global response_received, is_running

    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        global current_cycle, is_running, response_received

        if stopper.is_stopped:
            return

        text = event.raw_text

        print(f"[{timestamp()}] Response dari bot:")
        lines = text.split("\n")[:5]
        for line in lines:
            print(f"   {line}")
        if len(text.split("\n")) > 5:
            print("   ...")

        if ITEM_NAME in text and ("berhasil" in text.lower() or "ditambahkan" in text.lower()):
            print(f"[{timestamp()}] {ITEM_NAME} berhasil ditambahkan!")
            response_received.set()
            return

        if "collectAnimal" in text.lower() or "animal" in text.lower():
            if "berhasil" in text.lower() or "dikumpulkan" in text.lower():
                print(f"[{timestamp()}] Animal berhasil dikumpulkan!")
                response_received.set()
                return

        if "/add_" in text or "Special Animals" in text or "Animal List" in text:
            response_received.set()
            return

        if "tidak memiliki cukup" in text.lower():
            print(f"[{timestamp()}] Resource tidak cukup!")
            response_received.set()
            return

        if "tunggu" in text.lower() and "detik" in text.lower():
            wait_match = re.search(r"(\d+)\s*detik", text.lower())
            if wait_match:
                wait_time = int(wait_match.group(1)) + 2
                print(f"[{timestamp()}] Cooldown {wait_time}s...")
                await asyncio.sleep(wait_time)
            response_received.set()
            return

        response_received.set()

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        print("\n")
        print("AUTO ADD ITEM & COLLECT ANIMAL BOT")
        print(f"  Item Name   : {ITEM_NAME}")
        print(f"  Item Amount : {ITEM_AMOUNT}")
        print(f"  Loop Count  : {LOOP_COUNT if LOOP_COUNT > 0 else 'Infinite'}")
        print(f"  Delay       : {DELAY}s")
        print(f"  Loop Delay  : {LOOP_DELAY}s")
        print(f"  Timeout     : {TIMEOUT}s")
        print(f"  Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("")

        print(f"[{timestamp()}] Memulai automasi...")
        asyncio.create_task(run_automation(client))
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        is_running = False
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
