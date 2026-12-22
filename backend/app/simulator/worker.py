"""Order status simulator, run as its own process (from backend/):

    python -m app.simulator.worker

Nothing is really cooked or delivered: statuses advance on a timer.
"""

import logging
import signal
import threading

import pymysql

from app.config import (
    CommerceSettings,
    DatabaseSettings,
    load_commerce_settings,
    load_database_settings,
)
from app.database.connection import open_connection
from app.services.orders import advance_due

logger = logging.getLogger("twiggy.simulator")


def run(database: DatabaseSettings, settings: CommerceSettings, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            with open_connection(database) as connection:
                count = advance_due(connection, settings.simulator_interval_seconds)
            if count:
                logger.info("advanced %d order(s)", count)
        except pymysql.MySQLError as error:  # keep running; try again on the next poll
            logger.error("database error: %s", type(error).__name__)
        stop.wait(settings.simulator_poll_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stop = threading.Event()

    handled_signals = [signal.SIGINT, signal.SIGTERM]

# Windows requires CTRL_BREAK_EVENT for graceful subprocess shutdown.
    if hasattr(signal, "SIGBREAK"):
        handled_signals.append(signal.SIGBREAK)

    for name in handled_signals:
        signal.signal(name, lambda *_: stop.set())
    
    settings = load_commerce_settings()
    logger.info("started; %ss per status", settings.simulator_interval_seconds)
    run(load_database_settings(), settings, stop)
    logger.info("stopped")


if __name__ == "__main__":
    main()
