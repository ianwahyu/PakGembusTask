from __future__ import annotations

import asyncio

from app.task_sdk import GracefulStop, build_telethon_client, load_task_context


async def main() -> None:
    context = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    client = build_telethon_client(context)
    await client.connect()
    try:
        print(f"{context.task_name} connected with session {context.session_profile}")
        while not stopper.is_stopped:
            me = await client.get_me()
            print(f"connected as {getattr(me, 'id', '-')}")
            await asyncio.sleep(30)
    finally:
        await client.disconnect()
        print("Telethon client disconnected")


if __name__ == "__main__":
    asyncio.run(main())

