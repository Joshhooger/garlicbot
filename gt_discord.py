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

    @bot.tree.command(description="Manage GarlicTransfer iOS error messages")
    @app_commands.dm_only()
    async def gt_errors(interaction: discord.Interaction):
        if not authorized(interaction):
            await respond(interaction, "You are not authorized to manage iOS diagnostics.")
            return
        await interaction.response.send_message(
            view=ErrorEditor(store, interaction.user.id, store.list_codes()[0]),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    return store


def authorized(interaction, actor=None):
    return (interaction.guild is None and interaction.user.id in owner_ids()
            and (actor is None or interaction.user.id == actor))


def response_text(entry):
    return entry.get("description") or "\n\n".join(
        entry[key] for key in ("meaning", "recovery", "troubleshooting") if entry.get(key))


def response_view(entry):
    view = discord.ui.LayoutView(timeout=None)
    colors = {"INFO": 0x5865F2, "WARNING": 0xFEE75C, "ERROR": 0xED4245, "CRITICAL": 0xED4245}
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(f"**{entry['code']} - {safe_text(entry['title'])}**"),
        discord.ui.TextDisplay(safe_text(response_text(entry))),
        accent_colour=colors[entry["severity"]]))
    return view


class ErrorEditor(discord.ui.LayoutView):
    def __init__(self, store, actor, code, draft=None, original=None):
        super().__init__(timeout=600)
        self.store, self.actor, self.code = store, actor, code
        self.draft, self.original = draft, original
        entry = draft or store.get(code)
        picker = discord.ui.Select(placeholder="Select an error", options=[
            discord.SelectOption(label=c, description=store.get(c)["title"][:100],
                                 value=c, default=c == code)
            for c in store.list_codes()])
        picker.callback = self.select_code
        controls = []
        for label, style, callback in (
            ("Edit", discord.ButtonStyle.primary, self.edit),
            ("Test response", discord.ButtonStyle.secondary, self.test),
            ("Reset", discord.ButtonStyle.danger, self.confirm_reset),
            *([("Save changes", discord.ButtonStyle.success, self.save),
               ("Discard", discord.ButtonStyle.secondary, self.discard)] if draft else []),
        ):
            button = discord.ui.Button(label=label, style=style)
            button.callback = callback
            controls.append(button)
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay("**Error editor**" + (" - Unsaved preview" if draft else "")),
            discord.ui.ActionRow(picker),
            discord.ui.TextDisplay(f"**{code} - {safe_text(entry['title'])}**"),
            discord.ui.TextDisplay(safe_text(response_text(entry))),
            discord.ui.ActionRow(*controls)))

    async def interaction_check(self, interaction):
        if authorized(interaction, self.actor):
            return True
        await respond(interaction, "You are not authorized to manage iOS diagnostics.")
        return False

    async def select_code(self, interaction):
        if self.draft:
            await respond(interaction, "Save or discard your draft before selecting another error.")
            return
        code = interaction.data["values"][0]
        if code not in self.store.list_codes():
            await respond(interaction, "Unknown error code.")
            return
        await interaction.response.edit_message(view=ErrorEditor(self.store, self.actor, code))

    async def edit(self, interaction):
        await interaction.response.send_modal(ErrorModal(self))

    async def test(self, interaction):
        await interaction.response.send_message(
            view=response_view(self.draft or self.store.get(self.code)), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())

    async def discard(self, interaction):
        await interaction.response.edit_message(view=ErrorEditor(self.store, self.actor, self.code))

    async def save(self, interaction):
        if not self.draft or self.store.get(self.code) != self.original:
            await respond(interaction, "This error changed since you opened it. Discard and reopen the editor.")
            return
        try:
            self.store.edit_response(self.code, self.draft["title"], response_text(self.draft))
        except (OSError, ValueError):
            await respond(interaction, "Could not save changes. Your previous response is still active.")
            return
        audit.info("iOS diagnostics actor=%d action=edit result=success code=%s", self.actor, self.code)
        await interaction.response.edit_message(view=ErrorEditor(self.store, self.actor, self.code))
        await interaction.followup.send("Changes saved.", ephemeral=True)

    async def confirm_reset(self, interaction):
        if self.draft:
            await respond(interaction, "Discard your draft before resetting.")
            return
        await interaction.response.send_message("Restore the default wording?",
            view=ResetConfirmation(self), ephemeral=True)


class ResetConfirmation(discord.ui.View):
    def __init__(self, editor):
        super().__init__(timeout=120)
        self.editor = editor
        self.original = editor.store.get(editor.code)

    async def interaction_check(self, interaction):
        if authorized(interaction, self.editor.actor):
            return True
        await respond(interaction, "You are not authorized to manage iOS diagnostics.")
        return False

    @discord.ui.button(label="Reset error", style=discord.ButtonStyle.danger)
    async def reset_error(self, interaction, button):
        e = self.editor
        if e.store.get(e.code) != self.original:
            await respond(interaction, "This error changed. Open the editor again.")
            return
        try:
            e.store.reset(e.code)
        except (OSError, ValueError):
            await respond(interaction, "Could not reset. Your previous response is still active.")
            return
        audit.info("iOS diagnostics actor=%d action=reset result=success code=%s", e.actor, e.code)
        await interaction.response.edit_message(content="Default wording restored. Reopen /gt_errors to refresh.", view=None)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        await interaction.response.edit_message(content="Reset cancelled.", view=None)
        self.stop()


class ErrorModal(discord.ui.Modal, title="Edit error"):
    def __init__(self, editor):
        super().__init__(timeout=300)
        self.editor = editor
        self.original = editor.original if editor.draft else editor.store.get(editor.code)
        entry = editor.draft or self.original
        self.heading = discord.ui.TextInput(label="Title", default=entry["title"], max_length=100)
        self.description = discord.ui.TextInput(label="Description", default=response_text(entry),
            style=discord.TextStyle.paragraph, max_length=1704)
        self.add_item(self.heading)
        self.add_item(self.description)

    async def on_submit(self, interaction):
        e = self.editor
        if not authorized(interaction, e.actor):
            await respond(interaction, "You are not authorized to manage iOS diagnostics.")
            return
        title, description = self.heading.value.strip(), self.description.value.strip()
        if not title or not description:
            await respond(interaction, "Title and description cannot be empty.")
            return
        draft = {**self.original, "title": title, "description": description}
        await interaction.response.edit_message(view=ErrorEditor(e.store, e.actor, e.code, draft, self.original))


def safe_text(value: str) -> str:
    return discord.utils.escape_mentions(discord.utils.escape_markdown(value))


async def handle_gt_mention(message: discord.Message, bot_user: discord.ClientUser,
                            store: DiagnosticStore) -> bool:
    if message.guild is None:
        if not GT_ERROR_RE.fullmatch(message.content.strip()):
            return False
    elif bot_user not in message.mentions:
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

    await message.reply(view=response_view(entry), **options)
    return True
