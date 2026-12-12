"""Text files the AI reads: the knowledge base and the private source context.

Both are read once and cached. A missing or unreadable file is logged once and
treated as empty, so the bot keeps answering.
"""
from __future__ import annotations

from functools import cache
from pathlib import Path

from . import config
from .config import log


@cache
def _read(path: Path, label: str) -> str:
    try:
        text = path.read_text("utf-8")
    except OSError as exc:
        log.warning("%s not loaded (%s): %s", label, path.name, exc.strerror or exc)
        return ""
    log.info("loaded %s (%d chars)", label, len(text))
    return text


def knowledge() -> str:
    return _read(config.KNOWLEDGE_FILE, "knowledge base")


def source_context() -> str:
    return _read(config.SOURCE_CONTEXT_FILE, "source context")


def reload() -> None:
    _read.cache_clear()
