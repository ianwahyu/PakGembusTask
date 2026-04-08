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

dataPet = {}
listReadyPet = []
attack_tolerance = int(os.getenv("TASK_CONFIG_ATTACK_TOLERANCE", "100"))
min_food_to_attack = int(os.getenv("TASK_CONFIG_MIN_FOOD_TO_ATTACK", "2000"))

huntResults = {}
jurnal_channel = "jurnalgembus"


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


def print_header(text):
    print(f"\n{'=' * 50}")
    print(f"  {text}")
    print(f"{'=' * 50}")


def print_divider():
    print(f"{'-' * 50}")


async def send_hunt_report(client):
    global huntResults

    if not huntResults:
        return

    total = sum(huntResults.values())
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    report = f"""**LAPORAN BURUAN**
{now}

"""

    sorted_results = sorted(huntResults.items(), key=lambda x: x[1], reverse=True)

    for i, (pet, food) in enumerate(sorted_results, 1):
        medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else "  "
        report += f"{medal} {pet}: **{food:,}** \n"

    report += f"""
{'━' * 20}
**TOTAL: {total:,}**
"""

    try:
        await client.send_message(jurnal_channel, report)
        print(f"[{timestamp()}] Laporan terkirim ke @{jurnal_channel}")
    except Exception as e:
        print(f"[{timestamp()}] Gagal kirim laporan: {e}")

    huntResults = {}


def get_best_attacker(ready_pets: list, enemy_power: int, enemy_food: int) -> str | None:
    min_power = enemy_power - attack_tolerance
    max_power = enemy_power + attack_tolerance

    print(f"   Data Power Tersimpan:")
    for pet in ready_pets:
        if pet in dataPet:
            print(f"      + {pet}: {dataPet[pet]:,}")
        else:
            print(f"      + {pet}: TIDAK ADA DATA!")

    eligible_pets = []
    strong_pets = []

    for pet in ready_pets:
        if pet not in dataPet:
            print(f"   {pet} tidak ada di dataPet, skip!")
            continue

        pet_power = dataPet[pet]

        if min_power <= pet_power <= max_power:
            eligible_pets.append((pet, pet_power))

        if pet_power >= enemy_power:
            strong_pets.append((pet, pet_power))

    if eligible_pets:
        eligible_pets.sort(key=lambda x: x[1])
        best_pet, best_power = eligible_pets[0]
        print(f"OK {best_pet} ({best_power:,}) -> Enemy ({enemy_power:,}) | {enemy_food:,}")
        return best_pet

    if enemy_food >= min_food_to_attack and strong_pets:
        strong_pets.sort(key=lambda x: x[1])
        force_pet, force_power = strong_pets[0]
        print(f"Force! {force_pet} ({force_power:,}) -> Enemy ({enemy_power:,}) | {enemy_food:,}")
        return force_pet

    if enemy_food >= min_food_to_attack:
        print(f"Skip! Semua pet lebih lemah dari Enemy ({enemy_power:,})")
    else:
        print(f"Skip! Makanan hanya {enemy_food:,}")
    return None


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    @client.on(events.NewMessage(chat))
    async def handler(event):
        global dataPet, listReadyPet

        if stopper.is_stopped:
            return

        if "Telusuri Hutan dan serang hewan-hewan yang ada di sana untuk mendapat lebih banyak makanan." in event.raw_text:
            print(f"[{timestamp()}] Memulai petualangan di Hutan...")
            await asyncio.sleep(2)
            await event.click(text="Telusuri Hutan")
            return

        if "telah kembali dari Hutan dan berhasil mengumpulkan" in event.raw_text:
            match = re.search(r"([A-Za-z]+)\s*\[\w\]\[Lv\d+\]\s*telah kembali.*mengumpulkan\s*([\d,]+)", event.raw_text)
            if match:
                pet_name = match.group(1)
                food_collected = int(match.group(2).replace(",", ""))
                huntResults[pet_name] = food_collected
                print(f"[{timestamp()}] {pet_name} kembali dengan {food_collected:,}")
            else:
                print(f"[{timestamp()}] Pet kembali dengan makanan!")

            await asyncio.sleep(2)
            await event.respond("/pet_hutan")
            return

        if "telusuri kembali hutan untuk mencari target lain" in event.raw_text:
            print(f"[{timestamp()}] Menelusuri kembali untuk target baru...")
            await asyncio.sleep(2)
            await event.click(text="Telusuri Hutan")
            return

        if "Kamu hanya bisa mengirim maksimal 5 hewan peliharaan ke hutan" in event.raw_text:
            print(f"[{timestamp()}] Hutan sudah penuh (5/5)! Langsung ke hutan...")
            listReadyPet.clear()
            await asyncio.sleep(2)
            await event.respond("/pet_hutan")
            return

        if "Kamu bisa mengirim maksimal 5 hewan untuk mencari makan di " in event.raw_text:
            await asyncio.sleep(2)

            if "(5/5)" in event.raw_text:
                pattern = r"/pet_(\w+)\s*\[\w+\]\[Lv\d+\]"
                pets_in_forest = re.findall(pattern, event.raw_text)

                for pet in pets_in_forest:
                    if pet not in dataPet:
                        env_power = os.getenv(f"TASK_CONFIG_POWER_{pet.upper()}", "")
                        if env_power:
                            dataPet[pet] = int(env_power)
                        else:
                            print(f"[{timestamp()}] WARNING: No power data for {pet}, using 0. Set TASK_CONFIG_POWER_{pet.upper()} env var.")

                print_header("TIM PET SIAP TEMPUR")
                for pet in pets_in_forest:
                    print(f"   + {pet}: {dataPet.get(pet, 0):,}")
                print_divider()
                print(f"[{timestamp()}] Memasuki Hutan...")
                await event.click(text="Hutan")
                return

            matches = re.findall(r"/pet_kirim_(\w+)\s*-\s*([\d,]+)", event.raw_text)
            all_pets = {name: int(power.replace(",", "")) for name, power in matches}
            top5_pets = dict(sorted(all_pets.items(), key=lambda x: x[1], reverse=True)[:5])
            dataPet.update(top5_pets)
            listReadyPet = list(top5_pets.keys())

            if huntResults:
                print(f"[{timestamp()}] Sesi hunting sebelumnya selesai! Mengirim laporan...")
                await send_hunt_report(client)

            print_header("MENGIRIM PET KE HUTAN")
            print(f"   Pet terpilih: {', '.join(listReadyPet)}")
            print(f"[{timestamp()}] Mengirim {listReadyPet[0]}...")
            await event.respond("/pet_kirim_" + listReadyPet[0])
            listReadyPet.pop(0)

            return
        if "milikmu menyerang " in event.raw_text:
            print(f"[{timestamp()}] Serangan berhasil! Mencari target selanjutnya...")
            await asyncio.sleep(2)
            await event.click(text="Telusuri Hutan")
            return

        if "dikirim ke hutan dan akan kembali dalam waktu" in event.raw_text:
            await asyncio.sleep(2)
            if listReadyPet:
                print(f"[{timestamp()}] Mengirim {listReadyPet[0]}...")
                await event.respond("/pet_kirim_" + listReadyPet[0])
                listReadyPet.pop(0)
            else:
                print(f"[{timestamp()}] Semua pet sudah terkirim! Checking hutan...")
                await event.respond("/pet_hutan")
            return

        if "Kamu menelusuri Hutan" in event.raw_text:
            text = event.raw_text

            enemy_match = re.search(r"bertemu dengan (.+?) liar", text)
            enemy_name = enemy_match.group(1) if enemy_match else "Unknown"

            availablePet = [x.replace("/pet_x_", "") for x in text.split() if "/pet_x_" in x]

            if availablePet:
                powerEnemy = int(re.search(r"Power:\s*([\d,]+)", text).group(1).replace(",", ""))
                food_match = re.search(r"Makanan:\s*([\d,]+)", text)
                foodEnemy = int(food_match.group(1).replace(",", "")) if food_match else 0

                print(f"[{timestamp()}] {enemy_name} | {powerEnemy:,} | {foodEnemy:,}")

                attacker = get_best_attacker(availablePet, powerEnemy, foodEnemy)

                if attacker:
                    await asyncio.sleep(2)
                    await event.respond("/pet_x_" + attacker)
                    return
                else:
                    print(f"[{timestamp()}] Skip, cari lagi...")
                    await asyncio.sleep(2)
                    await event.click(text="Telusuri Hutan")
                    return

            cooldown_pattern = r"\((\d{2}):(\d{2})\)"
            cooldowns = re.findall(cooldown_pattern, text)

            if cooldowns:
                cooldown_seconds = []
                for minutes, seconds in cooldowns:
                    total_seconds = int(minutes) * 60 + int(seconds)
                    cooldown_seconds.append(total_seconds)

                shortest_cooldown = min(cooldown_seconds)
                wait_time = shortest_cooldown + 2

                print_divider()
                print(f"[{timestamp()}] COOLDOWN MODE")
                print(f"   + Semua pet sedang cooldown")
                print(f"   + Cooldown terpendek: {shortest_cooldown}s")
                print(f"   + Menunggu: {wait_time}s (+ 2s buffer)")
                await asyncio.sleep(wait_time)
                print(f"[{timestamp()}] Bangun! Melanjutkan...")
            else:
                await asyncio.sleep(2)

            await event.click(text="Telusuri Hutan")
            return

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        print("\n")
        print("PET HUNTER BOT - Pak Gembus Edition")
        print(f"  Toleransi Power : {attack_tolerance}")
        print(f"  Min Food Attack : {min_food_to_attack}")
        print(f"  Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("")
        print(f"[{timestamp()}] Memulai /pet_hutan...")
        await client.send_message(chat, "/pet_hutan")
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
