from __future__ import annotations

import asyncio
import os
import re

import requests
from telethon import TelegramClient, events

from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

chat = "kampungmaifamx4bot"

TARGET_SPOT = os.getenv("TASK_CONFIG_TARGET_SPOT", "GuaEmas")
ELEVASIO = int(os.getenv("TASK_CONFIG_ELEVASIO", "20"))

# [Kelas G] AreaTupai            - Acorn, Banana
# [Kelas G] GuaBeracun           - PoisonousMushroom
# [Kelas G] KebunTerbengkalai    - Tomato, Apple, WildBerry
# [Kelas G] TamanMatahari        - SunFlower
# [Kelas G] KebunMerah           - Apple, Tomato, Strawberry
# [Kelas G] GuaGibi              - Coal, Stone, Gravel, Nickel
# [Kelas G] KolamKecil           - SmallKoi, SmallGourami, SmallTilapia
# [Kelas G] LubangKelinciRaksasa - Carrot, Peanut, Potato, Cucumber
# [Kelas G] SurgaBurung          - OwlEgg, HawkEgg, EagleEgg, QuailEgg
# [Kelas F] HutanMonyet          - Cucumber, SacredBanana
# [Kelas F] RumahMawar           - RedRose, WhiteRose, PurpleRose
# [Kelas F] KebunEmas            - GoldenApple, GoldenMango, GoldenBanana
# [Kelas F] GoaL                 - Amethyst, Moonstone, LemonQuartz
# [Kelas E] TamanAsmara          - BlueSalvia, YellowAcacia, YellowDafodil
# [Kelas D] GuaEmas              - Gold, BlueGold, BlackGold, WhiteGold
# [Kelas B] LembahNaga           - DragonEgg, BabyDragon, FireDragon
# [Kelas S] TamanImpian          - HolyBat, HolyBee, HolySnail
# [Kelas SS] DanauTersembunyi    - Berbagai ikan
# [Kelas SSS] TamanPuncak        - Jasmine, Angelica, Edelweiss

state = {
    "target_ketinggian": 0,
    "max_ketinggian": 0,
    "current_elevasio": ELEVASIO,
    "is_farming": False,
    "items_collected": {},
}


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    print("Loading data dari API...")
    SPOT_DATA = requests.get("https://api.npoint.io/2a2ac9fb6a1af17dcbff").json()

    target_info = None
    for spot in SPOT_DATA:
        if spot["spot"] == TARGET_SPOT:
            target_info = spot
            break

    if target_info is None:
        print(f"Spot '{TARGET_SPOT}' tidak ditemukan!")
        return

    state["target_ketinggian"] = target_info["min"]
    state["max_ketinggian"] = target_info["maks"]

    print(f"Target Spot: {TARGET_SPOT}")
    print(f"Kelas: {target_info['kelas']}")
    print(f"Item tersedia: {', '.join(target_info['items'].keys())}")
    print("=" * 50)

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        global state

        if stopper.is_stopped:
            return

        if "Energy is fully restored" in event.raw_text:
            await asyncio.sleep(2)
            await event.respond("/gbk")
            return

        if "Energy Successfully" in event.raw_text:
            await asyncio.sleep(2)
            await event.respond("/gbk")

        if "- GBK " in event.raw_text:
            await asyncio.sleep(2)
            raw_data = event.raw_text.split("\n\n")
            current_spot = ""

            for x in raw_data:
                if "GBK" in x:
                    parts = x.split()
                    if len(parts) >= 3:
                        current_spot = parts[2]
                    break

            print(f"Spot saat ini: {current_spot}")

            for x in raw_data:
                if "berhasil mendapat" in x or "Kamu berhasil menangkap" in x:
                    if "berhasil mendapat" in x:
                        words = x.split()
                        for i, word in enumerate(words):
                            if "mendapat" in word and i + 1 < len(words):
                                item = "".join([c for c in words[i + 1] if c.isalpha() or c in "[]"])
                                print(f"Dapat: {item}")
                                state["items_collected"][item] = state["items_collected"].get(item, 0) + 1
                                break

                    if "Kamu berhasil menangkap" in x:
                        words = x.split()
                        for i, word in enumerate(words):
                            if "menangkap" in word and i + 1 < len(words):
                                item = "".join([c for c in words[i + 1] if c.isalpha() or c in "[]"])
                                print(f"Tangkap: {item}")
                                state["items_collected"][item] = state["items_collected"].get(item, 0) + 1
                                break

                    if "GoaL" in event.raw_text or "GuaGibi" in event.raw_text or "GuaEmas" in event.raw_text:
                        await event.click(0, 3)
                    else:
                        await event.click(0)
                    return

            if "Kamu menelusuri LembahNaga dan menemukan seekor" in event.raw_text:
                await event.click(text="Tangkap")
                return

            if "Ketinggian:" in event.raw_text:
                if current_spot == TARGET_SPOT:
                    print(f"Masuk ke {TARGET_SPOT}...")
                    await event.click(text=f"Masuk+ke+{TARGET_SPOT}")
                    state["is_farming"] = True
                    return

            if current_spot == TARGET_SPOT:
                state["is_farming"] = True
                if "GoaL" in event.raw_text or "GuaGibi" in event.raw_text or "GuaEmas" in event.raw_text:
                    await event.click(0, 3)
                else:
                    await event.click(0)
                return

            await event.click(text="Lanjut Mendaki")
            return

        if "Gunung Belakang Kebun" in event.raw_text:
            await asyncio.sleep(2)

            if "Kamu mendaki gunung dan menemukan sebuah" in event.raw_text:
                print("Dapat item saat mendaki!")
                await event.click(0)
                return

            if "Kamu sedang berada di ketinggian" in event.raw_text:
                await event.click(0)
                return

            if "kamu hanya bisa mendaki sampai ketinggian" in event.raw_text:
                await event.click(0)
                return

            game_elevasio = 0
            if "Elevasio (" in event.raw_text:
                match = re.search(r"Elevasio \((\d+)", event.raw_text)
                if match:
                    game_elevasio = int(match.group(1))

            state["current_elevasio"] = game_elevasio

            if "Ketinggian" in event.raw_text:
                words = event.raw_text.split()
                ketinggian = 0
                for i, word in enumerate(words):
                    if "Ketinggian:" in word and i + 1 < len(words):
                        ketinggian = int(words[i + 1])
                        break

                print(f"Ketinggian: {ketinggian} | Elevasio: {game_elevasio}")

                if ketinggian > state["max_ketinggian"]:
                    print("Terlalu tinggi, turun...")
                    await event.respond("/gbk_turun")
                    return

                if state["target_ketinggian"] <= ketinggian <= state["max_ketinggian"]:
                    print("Sudah di ketinggian target!")
                    if game_elevasio != 0:
                        await event.respond("/gbk_elevasio_0")
                        return
                    await event.click(0)
                    return

                if ketinggian < state["target_ketinggian"]:
                    remaining = state["target_ketinggian"] - ketinggian
                    needed_elevasio = min(remaining, ELEVASIO)

                    if game_elevasio != needed_elevasio:
                        await event.respond(f"/gbk_elevasio_{needed_elevasio}")
                        return

                    await event.click(0)
                    return

                await event.click(0)
                return

            if game_elevasio != ELEVASIO:
                await event.respond(f"/gbk_elevasio_{ELEVASIO}")
                return

            await event.click(0)
            return

        if "Keranjang - GunungBelakangKebun" in event.raw_text:
            await asyncio.sleep(2)
            await event.respond("/gbk_keranjang_kirim")
            return

    async def print_stats():
        while not stopper.is_stopped:
            await asyncio.sleep(60)
            if state["items_collected"]:
                print("\nStatistik Item:")
                for item, count in sorted(state["items_collected"].items()):
                    print(f"   {item}: {count}")
                print()

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())
    stats_task = asyncio.create_task(print_stats())

    try:
        print("Bot farming dimulai...")
        print(f"Menuju ke spot: {TARGET_SPOT}")
        await client.send_message(chat, "/gbk")
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        stats_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
