"""Silent moderation: the AI judges a message, the bot applies the action.

Actions: delete, mute_5m / mute_30m / mute_1h, ban, rename. The member gets a
DM card, the mod-log gets a card with what happened, including any action the
bot could not carry out (missing permission, Discord error).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import discord

from . import ai, config
from .config import MUTE_DURATIONS, MUTE_LABELS, log
from .prompts import MODERATION_PROMPT
from .ui import SEP, Colors, card, escape, fields, send_card

ACTION_STYLE = {
    "delete": ("🗑️ Deleted", Colors.INFO),
    "mute_5m": ("🔇 Muted 5m", Colors.ORANGE),
    "mute_30m": ("🔇 Muted 30m", Colors.ERROR),
    "mute_1h": ("🔇 Muted 1h", Colors.DARK_RED),
    "ban": ("🔨 Banned", 0x23272A),
    "rename": ("✏️ Renamed", Colors.PURPLE),
}
NEAR_MISS_WORDS = ("violation", "flag", "rude", "hostile", "borderline", "considered", "close")
JSON_OBJECT_RE = re.compile(r'\{[^{}]*"flag"[^{}]*\}')


def parse_verdict(raw: str | None) -> dict:
    """The AI answer as {"flag", "reason", "action", "_thinking"}. Never raises."""
    if not raw:
        return {"flag": False, "reason": "err: no response", "_thinking": ""}
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.M)
    cleaned = re.sub(r"```\s*$", "", cleaned, flags=re.M).strip()
    thinking = ""
    try:
        match = JSON_OBJECT_RE.search(cleaned)
        if match:
            thinking = cleaned[:match.start()].strip()
            verdict = json.loads(match.group())
        else:
            verdict = json.loads(cleaned)
    except ValueError as exc:
        log.warning("moderation JSON parse err: %s | raw: %s", exc, raw[:200])
        return {"flag": False, "reason": "parse err", "_thinking": raw[:500]}
    if not isinstance(verdict, dict):
        return {"flag": False, "reason": "parse err", "_thinking": raw[:500]}
    verdict["_thinking"] = thinking
    return verdict


async def check(text: str) -> dict:
    return parse_verdict(await ai.claude_call(MODERATION_PROMPT + text, allow_ollama=False))


def is_near_miss(thinking: str) -> bool:
    lowered = thinking.lower()
    return any(word in lowered for word in NEAR_MISS_WORDS)


# Cards --------------------------------------------------------------------

def mod_log_card(action: str, member, channel: str, reason: str, text: str,
                 thinking: str = "", problems: list[str] | None = None):
    title, color = ACTION_STYLE.get(action, (f"🔴 {action}", Colors.MUTED))
    blocks = [
        fields([("User", member.mention), ("Channel", channel)], per_line=2),
        f"**Reason:** {escape(reason)}",
        SEP,
        f"**Message**\n{escape(text[:1000])}",
    ]
    if thinking:
        blocks += [SEP, f"**Thinking**\n{escape(thinking[:1000])}"]
    if problems:
        blocks += [SEP, "⚠️ " + "\n⚠️ ".join(problems)]
    return card(title, *blocks, color=color, footer=f"User ID {member.id}")


def near_miss_card(member, channel: str, text: str, thinking: str):
    return card(
        "🟡 Considered but allowed",
        fields([("User", member.mention), ("Channel", channel)], per_line=2),
        SEP,
        f"**Message**\n{escape(text[:1000])}",
        f"**Thinking**\n{escape(thinking[:1000])}",
        color=Colors.WARN,
    )


def member_notice_card(action: str, reason: str, channel_name: str):
    """What the member receives by DM."""
    reason_line = f"**Reason:** {escape(reason)}"
    appeal = "If you think this was a mistake, contact a server admin."
    if action == "rename":
        return card("Your nickname was changed",
                    "It went against the server rules.", reason_line, SEP, appeal, color=Colors.PURPLE)
    if action == "ban":
        return card("You have been banned from the server", reason_line, color=0x23272A)
    label = MUTE_LABELS.get(action)
    return card(
        "Your message was removed",
        f"Your message in **#{escape(channel_name)}** was removed and you've been muted for **{label}**.",
        reason_line,
        SEP,
        appeal,
        color=Colors.ORANGE,
    )


# Actions ------------------------------------------------------------------

@dataclass
class Outcome:
    action: str
    problems: list[str] = field(default_factory=list)


async def _try(problems: list[str], what: str, operation) -> bool:
    try:
        await operation
        return True
    except discord.Forbidden:
        problems.append(f"Couldn't {what}: missing permission.")
    except discord.HTTPException as exc:
        problems.append(f"Couldn't {what}: Discord error {exc.status}.")
    return False


async def _dm(member, view) -> None:
    try:
        await member.send(view=view)
    except discord.HTTPException:
        pass  # DMs closed: nothing else to do


async def apply(message: discord.Message, verdict: dict) -> Outcome:
    """Delete the message and apply the punishment. Every failure is recorded."""
    member = message.author
    reason = str(verdict.get("reason") or "rule violation")[:500]
    action = verdict.get("action", "delete")
    outcome = Outcome(action)
    problems = outcome.problems

    if await _try(problems, "delete the message", message.delete()):
        log.info("  deleted message")

    if not isinstance(member, discord.Member):
        return outcome

    if action == "rename":
        if await _try(problems, "rename the member", member.edit(nick="reformed", reason=reason)):
            log.info("  renamed %s to 'reformed'", member.display_name)
        await _dm(member, member_notice_card(action, reason, message.channel.name))
    elif action == "ban":
        await _dm(member, member_notice_card(action, reason, message.channel.name))
        if await _try(problems, "ban the member", member.ban(reason=reason, delete_message_seconds=86400)):
            log.info("  BANNED %s: %s", member.display_name, reason)
    elif action in MUTE_DURATIONS:
        if await _try(problems, "time out the member",
                      member.timeout(MUTE_DURATIONS[action], reason=reason)):
            log.info("  muted %s for %s", member.display_name, MUTE_LABELS[action])
        await _dm(member, member_notice_card(action, reason, message.channel.name))
    # "delete" or an unknown action: the message is already gone.

    for problem in problems:
        log.warning("  %s", problem)
    return outcome


async def post_mod_log(log_channel, view) -> None:
    if log_channel is None:
        return
    try:
        await send_card(log_channel, view)
    except discord.HTTPException as exc:
        log.warning("  mod-log post failed: %s", exc)


def channel_label(channel) -> str:
    """A clickable channel mention when Discord gives one, else #name."""
    mention = getattr(channel, "mention", None)
    return mention if isinstance(mention, str) else f"#{getattr(channel, 'name', '?')}"


def find_log_channel(guild):
    return discord.utils.get(guild.text_channels, name=config.LOG_CHANNEL_NAME)
