from __future__ import annotations

import asyncio
import os
import re

from telethon import TelegramClient, events

from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

slSite = ["/th_SlotMachine_SevenFish"]
slLimit = ["100000000Qn"]

slotResult = {
    "Fragment": 0,
    "PoinJackpot": 0,
    "CarnivalPoin": 0,
    "PoinSlot": 0,
    "Gem": 0,
    "Tiket": 0,
    "PoinIkan": 0,
    "KemampuanMemancing": 0,
    "UmpanJala": 0,
    "ikan": {},
    "Bibit": {},
    "Buah": {},
    "collectible": [],
}


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = TelegramClient(session_path, api_id, api_hash)
    await client.start()

    chat_entity = await client.get_input_entity("kampungmaifamxbot")

    @client.on(events.NewMessage(chat_entity))
    async def handler(event):
        global slotResult
        global slSite
        global slLimit

        if stopper.is_stopped:
            return

        if "Berhasil mengumpulkan 100" in event.raw_text:
            await asyncio.sleep(2)
            datas = event.raw_text.split()
            for x, y in enumerate(datas):
                if "memperoleh" in y:
                    slotResult["collectible"].append(" ".join(datas[x + 1 : x + 3]))
            slotResult["Fragment"] = 0
            await event.respond(slSite[0])
            return

        if slLimit[0] in event.raw_text:
            await asyncio.sleep(2)
            slLimit.pop(0)
            slSite.pop(0)

            if len(slLimit) != 0:
                await event.respond(slSite[0])
                return

            ik = ""
            bh = ""
            bb = ""
            cc = ""
            for y in slotResult["collectible"]:
                cc += "- {} \n".format(y)
            for y in slotResult["ikan"]:
                ik += "- {} {}x\n".format(y, slotResult["ikan"][y])
            for y in slotResult["Buah"]:
                bh += "- {} {}x\n".format(y, slotResult["Buah"][y])
            for y in slotResult["Bibit"]:
                bb += "- {} {}x\n".format(y, slotResult["Bibit"][y])

            msg = """SlotMachine diakhiri
==============================
Result:
 PoinJackpot         : {}
 CarnivalPoin         : {}
 PoinSlot            : {}
 Gem                 : {}
 Tiket               : {}
 PoinIkan            : {}
 KemampuanMemancing  : {}
 UmpanJala           : {}

 Buah :
{}

 Bibit :
{}

 Ikan :
{}

 Collectible :
{}
==============================""".format(
                slotResult["PoinJackpot"],
                slotResult["CarnivalPoin"],
                slotResult["PoinSlot"],
                slotResult["Gem"],
                slotResult["Tiket"],
                slotResult["PoinIkan"],
                slotResult["KemampuanMemancing"],
                slotResult["UmpanJala"],
                bh,
                bb,
                ik,
                cc,
            )

            await client.send_message("me", msg)
            print("selesai!!!")
            return

        if "sudah habis" in event.raw_text:
            await asyncio.sleep(2)
            await event.respond("/th_SlotMachine_add")
            return

        if "Apa kamu ingin membeli" in event.raw_text:
            await asyncio.sleep(2)
            await event.click(0)
            return

        if "Ada enam jenis daun" in event.raw_text:
            await asyncio.sleep(2)
            await event.click(1)
            return

        if "Ada tujuh jenis ikan" in event.raw_text:
            await asyncio.sleep(2)
            await event.click(1)
            return

        if "Berhasil membeli tambahan" in event.raw_text:
            await asyncio.sleep(2)
            await event.respond(slSite[0])
            return

        if "Kamu memutar SlotMachine" in event.raw_text:
            await asyncio.sleep(2)
            datas = event.raw_text.split()
            for x, y in enumerate(datas):
                if y == "CollectibleFragment":
                    slotResult["Fragment"] += int(datas[x + 1].replace("x", ""))

                if y == "UmpanJala":
                    slotResult["UmpanJala"] += int(datas[x - 1])

                if y == "KemampuanMemancing":
                    slotResult["KemampuanMemancing"] += int(datas[x - 1])

                if y == "PointJackpot":
                    slotResult["PoinJackpot"] += int(datas[x - 1])

                if y == "PoinSlot":
                    slotResult["PoinSlot"] += int(datas[x - 1])

                if y == "PoinIkan":
                    slotResult["PoinIkan"] += int(datas[x - 1])

                if "Tiket" in y:
                    slotResult["Tiket"] += int(datas[x - 1])

                if "\U0001f48e" in y:
                    slotResult["Gem"] += int(y.replace("\U0001f48e", ""))

                if "\U0001f3f5" in y:
                    slotResult["CarnivalPoin"] += int(y.replace("\U0001f3f5", ""))

                if "1000x" in y:
                    if "/th_SlotMachine_SevenFish" == slSite[0]:
                        if "".join(datas[x - 2 : x]) in slotResult["ikan"]:
                            slotResult["ikan"]["".join(datas[x - 2 : x])] += 1000
                        else:
                            slotResult["ikan"]["".join(datas[x - 2 : x])] = 1000
                    else:
                        if "".join(datas[x - 2 : x]) in slotResult["Buah"]:
                            slotResult["Buah"]["".join(datas[x - 2 : x])] += 1000
                        else:
                            slotResult["Buah"]["".join(datas[x - 2 : x])] = 1000

                if "Bibit" in y:
                    if "".join(datas[x - 1 : x + 1]) in slotResult["Bibit"]:
                        slotResult["Bibit"]["".join(datas[x - 1 : x + 1])] += 1
                    else:
                        slotResult["Bibit"]["".join(datas[x - 1 : x + 1])] = 1

                if "100x" in y:
                    if "".join(datas[x - 2 : x]) in slotResult["ikan"]:
                        slotResult["ikan"]["".join(datas[x - 2 : x])] += 100
                    else:
                        slotResult["ikan"]["".join(datas[x - 2 : x])] = 100

            if slotResult["Fragment"] >= 100:
                await event.respond("/collectibleFragment_SixLeaves")
                await asyncio.sleep(2)
            else:
                await event.click(1)
            return

        if "Kumpulkan 100 CollectibleFragment" in event.raw_text:
            await asyncio.sleep(2)
            await event.click(0)
            return

    async def _shutdown_watcher():
        await stopper.wait()
        await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        await client.send_message(chat_entity, slSite[0])
        await client.run_until_disconnected()
    finally:
        shutdown_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
