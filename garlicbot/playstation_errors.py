"""PlayStation error codes (CE-…, NP-…, NW-…, 0x80…, SCE_…).

Codes are looked up in the optional local database (error_codes.json). When it
is missing or has no match, the card still explains where to look the code up
instead of answering "No results".
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from urllib.parse import urlencode

from . import config
from .config import log
from .ui import SEP, Colors, Link, card, escape, numbered

ERROR_CODE_RE = re.compile(
    r"\b([A-Z]{2}-\d{4,6}-\d)\b|"          # CE-30001-4, NP-12345-6, CE-107101-0
    r"\b(0x[0-9a-fA-F]{8})\b|"              # 0x80020001
    r"\b(SCE_[A-Z0-9]+_[A-Z0-9_]+)\b",      # SCE_KERNEL_ERROR_EPERM (not sce_sys)
    re.I,
)

QUEUE_BACKED_UP = "NW-102254-4"
NETWORK_STEPS = [
    "On Windows, set your network to **Private**.",
    "Allow GarlicTransfer through the firewall on **Private networks**.",
    "Keep the PC and the PS5 on the same normal home network. Avoid guest Wi-Fi, VPNs, hotspots and AP/client isolation.",
    "Enable **Network discovery** and **File and printer sharing**.",
]


def find_code(text: str) -> str | None:
    match = ERROR_CODE_RE.search(text or "")
    return (match.group(1) or match.group(2) or match.group(3)) if match else None


def lookup_url(code: str) -> str:
    return f"{config.ERROR_LOOKUP_URL}?{urlencode({'q': code.strip(), 'platform': 'all'})}"


@lru_cache(maxsize=1)
def _database() -> tuple[dict, ...]:
    try:
        entries = json.loads(config.ERROR_CODES_FILE.read_text("utf-8"))
    except FileNotFoundError:
        log.info("no local PlayStation error database (%s); using the GarlicSaves lookup link",
                 config.ERROR_CODES_FILE.name)
        return ()
    except (OSError, ValueError) as exc:
        log.warning("PlayStation error database unreadable: %s", exc)
        return ()
    if not isinstance(entries, list):
        log.warning("PlayStation error database is not a list; ignored")
        return ()
    log.info("loaded %d PlayStation error codes", len(entries))
    return tuple(entry for entry in entries if isinstance(entry, dict))


def lookup(query: str, limit: int = 5) -> list[dict]:
    """Exact matches first, then prefix, then substring (code, hex, SCE name, description)."""
    q = (query or "").strip().lower()
    if not q:
        return []
    exact, prefix, sub = [], [], []
    for entry in _database():
        keys = [str(entry.get(name, "")).lower() for name in ("code", "hex", "sce")]
        desc = str(entry.get("desc", "")).lower()
        if q in keys:
            exact.append(entry)
        elif any(key.startswith(q) for key in keys if key):
            prefix.append(entry)
        elif any(q in key for key in keys if key) or q in desc:
            sub.append(entry)
        if len(exact) + len(prefix) + len(sub) >= 15:
            break
    return (exact + prefix + sub)[:limit]


def error_card(code: str):
    """The card for one PlayStation code."""
    normalized = code.strip().upper()
    lookup_link = Link("Look up on GarlicSaves", lookup_url(normalized), "🔎")

    if normalized == QUEUE_BACKED_UP:
        return card(
            f"{normalized} · GarlicSaves is backed up",
            "Free PPR jobs wait when the workers cannot keep up. This is not a problem with your save or your network.",
            "**Priority Queue** usually avoids this delay. Resubmitting does not move you ahead.",
            color=Colors.WARN,
            links=[Link("Get Priority", config.PRIORITY_URL, "⚡"), Link("Live queue", config.STATUS_URL, "📊")],
        )

    if normalized.startswith("NW-"):
        return card(
            f"{normalized} · Network connection issue",
            "This code usually means the PC and the PS5 could not reach each other.",
            SEP,
            "**What to do**\n" + numbered(NETWORK_STEPS),
            color=Colors.ORANGE,
            links=[lookup_link],
        )

    results = lookup(code)
    if not results:
        return card(
            f"{escape(code)} · Not in the local list",
            "I don't have a description for this code here. The GarlicSaves error lookup covers PS4 and PS5 codes.",
            color=Colors.MUTED,
            links=[lookup_link],
        )

    blocks = []
    for entry in results:
        platform = str(entry.get("platform", "?")).upper()
        name = escape(entry.get("code") or "—")
        hex_value = entry.get("hex") or "—"
        sce = entry.get("sce") or "—"
        desc = escape(entry.get("desc") or "No description")
        blocks += [SEP, f"**[{platform}] {name}** · `{hex_value}`\n`{sce}`\n{desc}"]
    count = len(results)
    return card(
        f"{escape(code)} · {count} result{'s' if count != 1 else ''}",
        *blocks,
        color=Colors.INFO,
        links=[lookup_link],
    )
