from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone

from telethon import TelegramClient

from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

chat = "KampungMaifamXBot"

START_DATE = datetime(2026, 1, 9, 0, 0, 0)
END_DATE = datetime(2026, 1, 14, 23, 59, 59)

WIB = timezone(timedelta(hours=7))
START_DATE_UTC = START_DATE.replace(tzinfo=WIB).astimezone(timezone.utc)
END_DATE_UTC = END_DATE.replace(tzinfo=WIB).astimezone(timezone.utc)

OUTPUT_FILE = "pet_feeding_data.json"


def parse_feeding_message(text, msg_date):
    wib_time = msg_date.astimezone(WIB)

    result = {
        "timestamp": wib_time.isoformat(),
        "date": wib_time.strftime("%Y-%m-%d"),
        "time": wib_time.strftime("%H:%M:%S"),
    }

    pet_match = re.search(r"Berhasil memberi makan\s*.?\*\*(\w+)\[(\w)\]\*\*!!", text)
    if pet_match:
        result["pet_name"] = pet_match.group(1)
        result["grade"] = pet_match.group(2)
    else:
        return None

    level_match = re.search(r"Level:\s*\*\*(\d+)\s*>>\s*(\d+)\*\*", text)
    if level_match:
        result["level_before"] = int(level_match.group(1))
        result["level_after"] = int(level_match.group(2))
        result["level_gained"] = result["level_after"] - result["level_before"]

    power_match = re.search(r"Power:\s*\*\*([\d,]+)\s*>>\s*([\d,]+)\*\*", text)
    if power_match:
        result["power_before"] = int(power_match.group(1).replace(",", ""))
        result["power_after"] = int(power_match.group(2).replace(",", ""))
        result["power_gained"] = result["power_after"] - result["power_before"]

    food_values = re.findall(r"\u2b07\ufe0f\s*\*\*([\d,]+)\*\*\s*\U0001f96b", text)
    if len(food_values) >= 2:
        result["food_before"] = int(food_values[0].replace(",", ""))
        result["food_after"] = int(food_values[1].replace(",", ""))
        result["food_spent"] = result["food_before"] - result["food_after"]

    next_cost_match = re.search(r"memberi makan hewan\s*\*\*([\d,]+)\*\*\U0001f96b", text)
    if next_cost_match:
        result["next_level_cost"] = int(next_cost_match.group(1).replace(",", ""))

    if "memerlukan perlakukan ekstra" in text or "klik Upgrade" in text:
        result["needs_upgrade"] = True

    return result


async def scrape_messages(client):
    print("\n")
    print("PET FEEDING SCRAPER - @KampungMaifamXBot")
    print(f"  Dari  : 09 Januari 2026 00:00 WIB")
    print(f"  Sampai: 14 Januari 2026 23:59 WIB")
    print(f"  Output: {OUTPUT_FILE}")
    print("")

    bot_entity = await client.get_entity(chat)
    bot_id = bot_entity.id
    print(f"Bot ID: {bot_id}")

    data = {
        "metadata": {
            "scraped_at": datetime.now().isoformat(),
            "bot": "@KampungMaifamXBot",
            "date_range": "2026-01-09 s/d 2026-01-14",
            "total_records": 0,
        },
        "pets": {},
        "feeding_history": [],
    }

    print("Mengambil pesan dari @KampungMaifamXBot...\n")

    count = 0
    bot_msg_count = 0
    feeding_count = 0

    async for message in client.iter_messages(chat, offset_date=END_DATE_UTC, reverse=False):
        if message.date < START_DATE_UTC:
            break

        count += 1

        if message.sender_id != bot_id:
            continue

        bot_msg_count += 1

        if message.text and "Berhasil memberi makan" in message.text and "Level:" in message.text:
            feeding_data = parse_feeding_message(message.text, message.date)

            if feeding_data:
                feeding_count += 1
                data["feeding_history"].append(feeding_data)

                pet_name = feeding_data.get("pet_name", "Unknown")
                if pet_name not in data["pets"]:
                    data["pets"][pet_name] = {
                        "grade": feeding_data.get("grade"),
                        "feeding_count": 0,
                        "total_food_spent": 0,
                        "total_power_gained": 0,
                        "total_levels_gained": 0,
                        "level_start": feeding_data.get("level_before", 0),
                        "level_end": 0,
                        "power_start": feeding_data.get("power_before", 0),
                        "power_end": 0,
                    }

                pet = data["pets"][pet_name]
                pet["feeding_count"] += 1
                pet["total_food_spent"] += feeding_data.get("food_spent", 0)
                pet["total_power_gained"] += feeding_data.get("power_gained", 0)
                pet["total_levels_gained"] += feeding_data.get("level_gained", 0)
                pet["level_end"] = feeding_data.get("level_after", pet["level_end"])
                pet["power_end"] = feeding_data.get("power_after", pet["power_end"])

                print(
                    f"[{feeding_data['date']} {feeding_data['time']}] "
                    f"{pet_name}[{feeding_data.get('grade')}] "
                    f"Lv.{feeding_data.get('level_before')}->{feeding_data.get('level_after')} "
                    f"| +{feeding_data.get('power_gained')}"
                )

        if bot_msg_count % 100 == 0:
            print(f"   Progress: {bot_msg_count} pesan bot, {feeding_count} feeding...")

    data["feeding_history"].sort(key=lambda x: x["timestamp"])

    for pet_name in data["pets"]:
        pet_records = [r for r in data["feeding_history"] if r.get("pet_name") == pet_name]
        if pet_records:
            data["pets"][pet_name]["level_start"] = pet_records[0].get("level_before", 0)
            data["pets"][pet_name]["power_start"] = pet_records[0].get("power_before", 0)

    data["metadata"]["total_records"] = len(data["feeding_history"])
    data["metadata"]["total_messages_scanned"] = count
    data["metadata"]["bot_messages"] = bot_msg_count

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print("\n" + "=" * 50)
    print(f"SELESAI!")
    print(f"   Total pesan diperiksa : {count:,}")
    print(f"   Pesan dari bot        : {bot_msg_count:,}")
    print(f"   Total feeding ditemukan: {feeding_count:,}")
    print(f"   Jumlah pet berbeda    : {len(data['pets'])}")
    print(f"   Data disimpan ke      : {OUTPUT_FILE}")
    print("=" * 50)

    if data["pets"]:
        print("\nRINGKASAN PER PET:")
        print("-" * 50)
        for pet_name, pet_data in sorted(data["pets"].items()):
            print(f"\n{pet_name}[{pet_data['grade']}]")
            print(f"   + Feeding  : {pet_data['feeding_count']}x")
            print(f"   + Level    : {pet_data['level_start']} -> {pet_data['level_end']} (+{pet_data['total_levels_gained']})")
            print(f"   + Power    : {pet_data['power_start']:,} -> {pet_data['power_end']:,} (+{pet_data['total_power_gained']:,})")
            print(f"   + Spent : {pet_data['total_food_spent']:,}")

        total_food = sum(p["total_food_spent"] for p in data["pets"].values())
        total_levels = sum(p["total_levels_gained"] for p in data["pets"].values())
        print("\n" + "=" * 50)
        print(f"TOTAL SEMUA PET:")
        print(f"   + Food Spent  : {total_food:,}")
        print(f"   + Level Gained: {total_levels}")
        print("=" * 50)


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    try:
        await scrape_messages(client)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
