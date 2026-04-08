from __future__ import annotations

import asyncio
import os

from telethon import TelegramClient, events

from app.task_sdk import GracefulStop, load_task_context

api_id = int(os.getenv("TG_API_ID", "0")) or 224069
api_hash = os.getenv("TG_API_HASH", "") or "f2ddfd53867f28a3b6b98e80fa010e9d"
session_path = os.getenv("TASK_SESSION_PATH", "") or "gembus"

mese = "/spex"
a = "\u26cf"

session_names = os.getenv("TASK_CONFIG_SESSIONS", "gembus").split(",")


async def run_session(client, session_name, stopper):
    @client.on(events.NewMessage(from_users="kampungmaifamxbot"))
    async def handler(event):
        if stopper.is_stopped:
            return

        print(event.text)

        if "The mining process lasts" in event.raw_text:
            await asyncio.sleep(1.5)
            await event.respond("/act_SpaceMiner")
            return

        if "Kumpulkan mineral sebanyak-banyaknya" in event.raw_text:
            mezo = event

            if (
                mezo.message.reply_markup.rows[0].buttons[0].text == a
                or mezo.message.reply_markup.rows[0].buttons[1].text == a
                or mezo.message.reply_markup.rows[0].buttons[2].text == a
            ):
                await event.click(text=a)
                return
            return

        if "Wait for" in event.raw_text:
            await asyncio.sleep(145)
            mezo = event

            if (
                mezo.message.reply_markup.rows[0].buttons[0].text == a
                or mezo.message.reply_markup.rows[0].buttons[1].text == a
                or mezo.message.reply_markup.rows[0].buttons[2].text == a
            ):
                await event.click(text=a)
                return
            return

        if "Proses tambang berlangsung" in event.raw_text:
            await asyncio.sleep(145)
            await event.respond("/act_SpaceMiner")
            return

        if "Collect as many" in event.raw_text:
            mezo = event

            if (
                mezo.message.reply_markup.rows[0].buttons[0].text == a
                or mezo.message.reply_markup.rows[0].buttons[1].text == a
                or mezo.message.reply_markup.rows[0].buttons[2].text == a
            ):
                await asyncio.sleep(145)
                await event.click(text=a)
                return
            return

        if "SpaceMiner" in event.raw_text:
            if "Claim" in str(event):
                await asyncio.sleep(1.7)
                await event.click(text="Claim")
                return
            else:
                await asyncio.sleep(1.7)
                await event.respond(mese)
            return

        if "Berhasil menyelesaikan Misi" in event.raw_text:
            await asyncio.sleep(1.7)
            await event.respond(mese)
            return

        if "Successfully claimed" in event.raw_text:
            await asyncio.sleep(1.7)
            await event.respond(mese)
            return

        if "Untuk setiap 100 meteor" in event.raw_text:
            await asyncio.sleep(1.7)
            await event.respond(mese)
            return

        if "Roket akan tinggal selama sekitar satu setengah jam dan akan kembali ke Bumi pada" in event.raw_text:
            await asyncio.sleep(1.7)
            await event.click(0)
            return

        if "Selama berada di dalam roket" in event.raw_text:
            await asyncio.sleep(1.7)
            await event.click(0)
            return

    await client.send_message("kampungmaifamxbot", mese)
    print(f"Sesi {session_name} dimulai...")
    await client.run_until_disconnected()


async def main():
    ctx = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    clients = []
    for sn in session_names:
        client = TelegramClient(sn.strip(), api_id, api_hash)
        await client.start()
        clients.append(client)

    tasks = [asyncio.create_task(run_session(client, sn, stopper)) for client, sn in zip(clients, session_names)]

    async def _shutdown_watcher():
        await stopper.wait()
        for client in clients:
            await client.disconnect()

    shutdown_task = asyncio.create_task(_shutdown_watcher())

    try:
        await asyncio.gather(*tasks)
    finally:
        shutdown_task.cancel()
        for client in clients:
            await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
