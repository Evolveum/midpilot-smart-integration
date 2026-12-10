# Copyright (c) 2010-2025 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

import asyncio
import logging

from hypercorn.asyncio import serve
from hypercorn.config import Config
from hypercorn.middleware import ProxyFixMiddleware

from src.app import api
from src.common.logger import setup_logging
from src.config import config

setup_logging()

ACCESS_LOG_FORMAT = '"%(m)s %(U)s %(H)s" %(s)s %(b)s %(D)s'


def run_application():
    hypercorn_config = Config()
    hypercorn_config.bind = [f"{config.app.host}:{config.app.port}"]
    hypercorn_config.workers = config.app.workers
    hypercorn_config.root_path = config.app.root_path
    hypercorn_config.keep_alive_timeout = config.app.timeout_keep_alive
    hypercorn_config.graceful_timeout = config.app.timeout_graceful_shutdown
    hypercorn_config.use_reloader = config.app.live_reload

    if config.app.ssl_certfile and config.app.ssl_keyfile:
        hypercorn_config.certfile = config.app.ssl_certfile
        hypercorn_config.keyfile = config.app.ssl_keyfile

    hypercorn_config.accesslog = logging.getLogger("hypercorn.access") if config.logging.access_log else None
    hypercorn_config.access_log_format = ACCESS_LOG_FORMAT
    hypercorn_config.errorlog = logging.getLogger("hypercorn.error")
    hypercorn_config.loglevel = config.logging.level.value.upper()

    if config.app.limit_max_requests:
        hypercorn_config.max_requests = config.app.limit_max_requests

    asyncio.run(serve(ProxyFixMiddleware(api, mode="legacy", trusted_hops=1), hypercorn_config))


if __name__ == "__main__":
    run_application()
