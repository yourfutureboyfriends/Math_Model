"""Run recurring jobs in one dedicated process per deployment."""
import asyncio
import signal


async def run():
    from api.main import _scheduler, start_scheduled_jobs
    from api.report_scheduler import stop_scheduler
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopped.set)
    try:
        start_scheduled_jobs()
        await stopped.wait()
    finally:
        if _scheduler.running:
            _scheduler.shutdown()
        stop_scheduler()


if __name__ == "__main__":
    asyncio.run(run())
