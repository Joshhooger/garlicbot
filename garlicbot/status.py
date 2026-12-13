"""GarlicSaves status card from the public statistics (GET /api/v1/stats)."""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
import discord

from . import config
from .ui import Colors, Link, card, escape, fields

FETCH_TIMEOUT = 15

DEFAULT_CLOSED_MESSAGE = "The free queue is temporarily closed due to high demand. Priority remains available."
CLOSED_MESSAGE_FILE = Path(os.environ.get(
    "GARLICBOT_QUEUE_MESSAGE_FILE", "~/.garlicbot_queue_message.txt")).expanduser()


def closed_message() -> str:
    try:
        value = CLOSED_MESSAGE_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return DEFAULT_CLOSED_MESSAGE
    return value if 0 < len(value) <= 500 else DEFAULT_CLOSED_MESSAGE


def save_closed_message(value: str) -> None:
    value = value.strip()
    if not 0 < len(value) <= 500:
        raise ValueError("Message must be 1 to 500 characters.")
    CLOSED_MESSAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                     dir=CLOSED_MESSAGE_FILE.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(value)
        except BaseException:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, CLOSED_MESSAGE_FILE)
    finally:
        temporary.unlink(missing_ok=True)



@dataclass
class StatusResult:
    ok: bool
    elapsed: float
    http_status: int | None = None
    stats: dict = field(default_factory=dict)


async def fetch_status() -> StatusResult:
    started = time.monotonic()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(config.STATUS_URL, timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT)) as response:
                elapsed = time.monotonic() - started
                if response.status != 200:
                    return StatusResult(False, elapsed, response.status)
                try:
                    stats = await response.json(content_type=None)
                except ValueError:
                    return StatusResult(False, elapsed, response.status)
                if not isinstance(stats, dict):
                    return StatusResult(False, elapsed, response.status)
                return StatusResult(True, elapsed, 200, stats)
    except (asyncio.TimeoutError, aiohttp.ClientError):
        return StatusResult(False, time.monotonic() - started)


def _count(value) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def assessment(stats: dict, ppr_delay: bool = False) -> str:
    rates = stats.get("stats") if isinstance(stats.get("stats"), dict) else {}
    free_queue = _count(stats.get("free_queued", stats.get("queued", 0)))
    workers = _count(stats.get("workers_online"))
    users_online = _count(stats.get("online_now"))
    ppr_rate = rates.get("ppr_submissions_per_min", 0)
    if ppr_delay:
        return (
            "Delayed PPR is usually queue congestion, not a broken save or transfer. "
            f"There are {workers} workers serving {users_online} users online, with PPR requests arriving at {ppr_rate}/min. "
            "The workers cannot keep up, so free PPR jobs wait for available capacity. "
            "Do not keep resubmitting; it adds more load and does not move you ahead. Priority is typically faster."
        )
    if stats.get("free_queue_closed") is True:
        return escape(closed_message())
    if free_queue >= 100:
        return "The free queue is very high, so free jobs may be delayed. Priority is typically faster."
    if workers == 0:
        return "No volunteer workers are online right now. Priority is typically faster."
    return "Free jobs are processing. Priority is typically faster."


def status_card(result: StatusResult, ppr_delay: bool = False):
    links = [Link("Live stats", config.STATUS_URL, "📊"), Link("Get Priority", config.PRIORITY_URL, "⚡")]
    if not result.ok and result.http_status is None:
        return card(
            "GarlicSaves is unreachable",
            f"I couldn't reach the GarlicSaves stats in **{result.elapsed:.2f}s**. The site may be down or unreachable.",
            color=Colors.ERROR,
            links=links[:1],
        )
    if not result.ok:
        return card(
            "GarlicSaves may be having issues",
            f"The stats returned **HTTP {result.http_status}** in **{result.elapsed:.2f}s**.",
            color=Colors.WARN,
            links=links[:1],
        )

    stats = result.stats
    rates = stats.get("stats") if isinstance(stats.get("stats"), dict) else {}
    free_queue = _count(stats.get("free_queued", stats.get("queued", 0)))
    workers = _count(stats.get("workers_online"))
    closed = stats.get("free_queue_closed") is True
    busy = free_queue >= 100 or workers == 0 or ppr_delay
    free_color = Colors.ERROR if closed else Colors.WARN if busy else Colors.OK
    free_state = "closed" if closed else "high demand" if busy else "open"
    free_label = f"{free_queue}/{config.FREE_QUEUE_LIMIT} ({free_state})"

    # Keep the three rate metrics on the same line when space allows.
    summary = fields([
        ("Workers online", workers),
        ("Users online", _count(stats.get("online_now"))),
    ], per_line=2) + "\n" + fields([
        ("Saves/min", rates.get("save_submissions_per_min", 0)),
        ("PPR/min", rates.get("ppr_submissions_per_min", 0)),
        ("Completed/min", rates.get("spm", 0)),
    ], per_line=3)

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.TextDisplay("### GarlicSaves is online"))
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(f"**Free queue:** {free_label}\n{assessment(stats, ppr_delay)}"),
        accent_colour=free_color,
    ))
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(f"**Priority queue:** {_count(stats.get('priority_queued'))}"),
        accent_colour=0xD4AF37,
    ))
    view.add_item(discord.ui.TextDisplay(summary))
    view.add_item(discord.ui.ActionRow(*[
        discord.ui.Button(label=link.label, url=link.url, emoji=link.emoji)
        for link in links
    ]))
    return view
