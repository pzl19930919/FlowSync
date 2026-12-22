"""日志初始化：按大小轮转，写入配置目录 logs/flowsync.log。"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from ..paths import is_frozen, log_dir

_configured = False


def setup_logging(level: int = logging.INFO) -> str:
    global _configured
    log_file = log_dir() / "flowsync.log"
    if _configured:
        return str(log_file)
    logger = logging.getLogger("flowsync")
    logger.setLevel(level)
    logger.propagate = False
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(threadName)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        file_handler = RotatingFileHandler(
            log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        file_handler.setLevel(level)
        logger.addHandler(file_handler)
    except OSError:
        pass
    if not is_frozen() and sys.stderr is not None:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(fmt)
        stream.setLevel(level)
        logger.addHandler(stream)
    logging.getLogger("paramiko").setLevel(logging.WARNING)
    logging.getLogger("watchdog").setLevel(logging.WARNING)
    _configured = True
    return str(log_file)
