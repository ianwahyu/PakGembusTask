from __future__ import annotations

import asyncio

from app.task_sdk import GracefulStop, load_task_context


async def main() -> None:
    context = load_task_context()
    stopper = GracefulStop()
    stopper.install()

    print(f"task={context.task_name} run_id={context.run_id} session={context.session_profile}")
    while not stopper.is_stopped:
        print(f"{context.task_name} masih hidup")
        await asyncio.sleep(5)

    print(f"{context.task_name} shutdown rapi")


if __name__ == "__main__":
    asyncio.run(main())

