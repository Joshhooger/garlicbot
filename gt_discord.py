"""Discord lookup and maintainer commands for GarlicTransfer iOS diagnostics."""

import logging
import os
import re

import discord
from discord import app_commands

from gt_diagnostics import CatalogueError, DiagnosticStore, normalize_code

GT_ERROR_RE = re.compile(r"\bGT-[A-Z]{2,10}-[0-9]{3}\b", re.IGNORECASE | re.ASCII)
audit = logging.getLogger("garlicbot.gt_diagnostics")


def owner_ids() -> set[int]:
    values = os.environ.get("GT_DIAGNOSTICS_OWNER_IDS", "").split(",")
    return {int(value) for raw in values if re.fullmatch(r"[1-9][0-9]{0,19}", value := raw.strip())}


async def respond(interaction: discord.Interaction, text: str) -> None:
    await interaction.response.send_message(
        text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )


async def run_edit(interaction: discord.Interaction, action: str, operation,
                   code: str = "", field: str = "") -> None:
    actor = interaction.user.id
    if actor not in owner_ids():
        audit.info("iOS diagnostics actor=%d action=%s result=denied", actor, action)
        await respond(interaction, "You are not authorized to manage iOS diagnostics.")
        return

    try:
        canonical_code = normalize_code(code) if action != "reload" else "-"
        operation()
    except CatalogueError as exc:
        audit.info("iOS diagnostics actor=%d action=%s result=rejected", actor, action)
        await respond(interaction, f"Change rejected: {exc}. Current guidance is still active.")
        return
    except (OSError, ValueError):
        audit.warning("iOS diagnostics actor=%d action=%s result=invalid_file", actor, action)
        await respond(interaction, "Could not read or save diagnostic data. Current guidance is still active.")
        return

    audit.info("iOS diagnostics actor=%d action=%s result=success code=%s field=%s",
               actor, action, canonical_code, field or "-")
    await respond(interaction, {
        "edit": "Diagnostic guidance updated.",
        "reset": "Diagnostic guidance reset.",
        "reload": "Diagnostic catalogue reloaded.",
    }[action])


def register_gt_diagnostics(bot: discord.Client) -> DiagnosticStore:
    store = DiagnosticStore()
    if not owner_ids():
        return store

    @bot.tree.command(description="Edit displayed GarlicTransfer iOS diagnostic guidance")
    @app_commands.dm_only()
    @app_commands.describe(code="Existing GT code", field="Text field", value="New displayed text")
    @app_commands.choices(field=[
        app_commands.Choice(name="Title", value="title"),
        app_commands.Choice(name="Description", value="meaning"),
        app_commands.Choice(name="Troubleshooting", value="troubleshooting"),
        app_commands.Choice(name="Recovery", value="recovery"),
    ])
    async def gt_error_edit(interaction: discord.Interaction, code: str,
                            field: app_commands.Choice[str], value: str):
        await run_edit(interaction, "edit", lambda: store.edit(code, field.value, value),
                       code, field.value)

    @bot.tree.command(description="Restore the original GarlicTransfer iOS diagnostic guidance")
    @app_commands.dm_only()
    async def gt_error_reset(interaction: discord.Interaction, code: str):
        await run_edit(interaction, "reset", lambda: store.reset(code), code)

    @bot.tree.command(description="Reload the validated GarlicTransfer iOS diagnostic files")
    @app_commands.dm_only()
    async def gt_error_reload(interaction: discord.Interaction):
        await run_edit(interaction, "reload", store.reload)

    return store


def safe_text(value: str) -> str:
    return discord.utils.escape_mentions(discord.utils.escape_markdown(value))


async def handle_gt_mention(message: discord.Message, bot_user: discord.ClientUser,
                            store: DiagnosticStore) -> bool:
    if bot_user not in message.mentions:
        return False

    match = GT_ERROR_RE.search(message.content)
    if not match and message.reference:
        reference = message.reference
        original = reference.resolved
        if original is None and reference.message_id and reference.channel_id == message.channel.id:
            try:
                original = await message.channel.fetch_message(reference.message_id)
            except discord.HTTPException:
                pass
        match = GT_ERROR_RE.search(getattr(original, "content", "") or "")
    if not match:
        return False

    code = match.group().upper()
    entry = store.get(code)
    options = {"mention_author": False, "allowed_mentions": discord.AllowedMentions.none()}
    if entry is None:
        await message.reply(
            f"I couldn't find **{code}** in the GarlicTransfer iOS error list. "
            "Double-check the code in the app’s diagnostic report.", **options
        )
        return True

    description = (
        f"{safe_text(entry['meaning'])}\n\n"
        f"**How to fix it**\n{safe_text(entry['recovery'])}"
    )
    if "troubleshooting" in entry:
        description += f"\n\n{safe_text(entry['troubleshooting'])}"
    colors = {"INFO": 0x5865F2, "WARNING": 0xFEE75C, "ERROR": 0xED4245, "CRITICAL": 0xED4245}
    embed = discord.Embed(title=f"{code} | {safe_text(entry['title'])}",
                          description=description, color=colors[entry["severity"]])
    embed.set_footer(text="GarlicTransfer iOS")
    await message.reply(embed=embed, **options)
    return True
