"""Scheduler entry point — runs the background job pipeline."""

import asyncio
import logging
import signal
import sys

from scheduler.jobs import setup_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/scheduler.log", encoding="utf-8"),
    ],
)

logger = logging.getLogger("scheduler.main")


async def main() -> None:
    import os
    os.makedirs("logs", exist_ok=True)

    logger.info("Iniciando JobHunter Pro Scheduler...")

    # Initialize DB
    from db.session import init_db, check_db_connection
    if not await check_db_connection():
        logger.error("Não foi possível conectar ao banco de dados. Encerrando.")
        sys.exit(1)
    await init_db()
    logger.info("Banco de dados inicializado.")

    scheduler = setup_scheduler()
    scheduler.start()
    logger.info("Scheduler iniciado. Pressione Ctrl+C para encerrar.")

    stop_event = asyncio.Event()

    def _handle_signal(sig, frame):
        logger.info(f"Sinal {sig} recebido. Encerrando scheduler...")
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    await stop_event.wait()

    scheduler.shutdown(wait=True)
    logger.info("Scheduler encerrado com sucesso.")


if __name__ == "__main__":
    asyncio.run(main())
