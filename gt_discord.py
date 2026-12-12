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
    def __init__(self, store, actor, code, draft=None, original=None, page=None):
        super().__init__(timeout=600)
        self.store, self.actor, self.code = store, actor, code
        self.draft, self.original = draft, original
        entry = draft or store.get(code)
        codes = store.list_codes()
        self.page = (codes.index(code) // 25 if code in codes else 0) if page is None else page
        self.page = max(0, min(self.page, (len(codes) - 1) // 25))
        picker = discord.ui.Select(placeholder="Select an error", options=[
            discord.SelectOption(label=c, description=store.get(c)["title"][:100],
                                 value=c, default=c == code)
            for c in codes[self.page * 25:(self.page + 1) * 25]])
        picker.callback = self.select_code
        controls = []
        adding = draft is not None and original is None
        custom = not adding and store.is_custom(code)
        for label, style, callback in (
            ("Edit", discord.ButtonStyle.primary, self.edit),
            ("Test response", discord.ButtonStyle.secondary, self.test),
            *([] if adding else [("Reset", discord.ButtonStyle.danger, self.confirm_reset)]),
            *([("Save changes", discord.ButtonStyle.success, self.save),
               ("Discard", discord.ButtonStyle.secondary, self.discard)] if draft else []),
        ):
            button = discord.ui.Button(label=label, style=style)
            button.callback = callback
            controls.append(button)
        management = []
        if not draft:
            for label, style, callback in (
                ("Add error", discord.ButtonStyle.success, self.add_error),
                *([("Delete error", discord.ButtonStyle.danger, self.confirm_delete)] if custom else []),
            ):
                button = discord.ui.Button(label=label, style=style)
                button.callback = callback
                management.append(button)
        if len(codes) > 25:
            for label, delta in (("Previous", -1), ("Next", 1)):
                button = discord.ui.Button(label=label, disabled=bool(draft) or not 0 <= self.page + delta <= (len(codes)-1)//25)
                async def turn(interaction, step=delta):
                    await interaction.response.edit_message(view=ErrorEditor(store, actor, code, page=self.page + step))
                button.callback = turn
                management.append(button)
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay("**Error editor**" + (" - Unsaved preview" if draft else "")),
            discord.ui.ActionRow(picker),
            discord.ui.TextDisplay(f"**{code} - {safe_text(entry['title'])}**"),
            discord.ui.TextDisplay(safe_text(response_text(entry))),
            discord.ui.ActionRow(*controls),
            *([discord.ui.ActionRow(*management)] if management else [])))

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
        if not self.draft and self.store.get(self.code) is None:
            await respond(interaction, "This error was deleted. Reopen /gt_errors.")
            return
        await interaction.response.send_modal(ErrorModal(self))

    async def test(self, interaction):
        entry = self.draft or self.store.get(self.code)
        if entry is None:
            await respond(interaction, "This error was deleted. Reopen /gt_errors.")
            return
        await interaction.response.send_message(
            view=response_view(entry), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())

    async def discard(self, interaction):
        code = self.code if self.store.get(self.code) else self.store.list_codes()[0]
        await interaction.response.edit_message(view=ErrorEditor(self.store, self.actor, code))

    async def save(self, interaction):
        if not self.draft or self.store.get(self.code) != self.original:
            await respond(interaction, "This error changed since you opened it. Discard and reopen the editor.")
            return
        try:
            if self.original is None:
                self.store.add(self.code, self.draft["title"], response_text(self.draft), self.draft["severity"])
            else:
                self.store.edit_response(self.code, self.draft["title"], response_text(self.draft))
        except (OSError, ValueError):
            await respond(interaction, "Could not save changes. Your previous response is still active.")
            return
        audit.info("iOS diagnostics actor=%d action=%s result=success code=%s", self.actor,
                   "add" if self.original is None else "edit", self.code)
        await interaction.response.edit_message(view=ErrorEditor(self.store, self.actor, self.code))
        await interaction.followup.send("Changes saved.", ephemeral=True)

    async def add_error(self, interaction):
        await interaction.response.send_modal(AddErrorModal(self))

    async def confirm_delete(self, interaction):
        if not self.store.is_custom(self.code):
            await respond(interaction, "Only custom errors can be deleted.")
            return
        await interaction.response.send_message(
            f"Delete {self.code}? This removes its saved wording and lookup.",
            view=ResetConfirmation(self, delete=True), ephemeral=True)

    async def confirm_reset(self, interaction):
        if self.draft:
            await respond(interaction, "Discard your draft before resetting.")
            return
        await interaction.response.send_message("Restore the default wording?",
            view=ResetConfirmation(self), ephemeral=True)


class ResetConfirmation(discord.ui.View):
    def __init__(self, editor, delete=False):
        super().__init__(timeout=120)
        self.delete = delete
        if delete:
            self.reset_error.label = "Delete error"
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
            if self.delete:
                e.store.delete(e.code)
            else:
                e.store.reset(e.code)
        except (OSError, ValueError):
            await respond(interaction, "Could not reset. Your previous response is still active.")
            return
        audit.info("iOS diagnostics actor=%d action=%s result=success code=%s", e.actor,
                   "delete" if self.delete else "reset", e.code)
        await interaction.response.edit_message(content=("Error deleted." if self.delete else "Default wording restored.") + " Reopen /gt_errors to refresh.", view=None)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        await interaction.response.edit_message(content="Reset cancelled.", view=None)
        self.stop()


class AddErrorModal(discord.ui.Modal, title="Add error"):
    def __init__(self, editor):
        super().__init__(timeout=300)
        self.editor = editor
        self.code = discord.ui.TextInput(label="GT- (error code suffix)", placeholder="EXAMPLE-001", min_length=6, max_length=14)
        self.heading = discord.ui.TextInput(label="Title", max_length=100)
        self.description = discord.ui.TextInput(label="Description", style=discord.TextStyle.paragraph, max_length=1704)
        self.severity = discord.ui.Select(
            placeholder="Select severity", min_values=1, max_values=1, required=True,
            options=[
                discord.SelectOption(label="Error", value="ERROR", emoji="🔴", default=True),
                discord.SelectOption(label="Warning", value="WARNING", emoji="🟡"),
            ])
        for field in (self.code, self.heading, self.description):
            self.add_item(field)
        self.add_item(discord.ui.Label(text="Severity", component=self.severity))

    async def on_submit(self, interaction):
        e = self.editor
        if not authorized(interaction, e.actor):
            await respond(interaction, "You are not authorized to manage iOS diagnostics.")
            return
        try:
            code = normalize_code("GT-" + self.code.value.strip())
            if e.store.get(code):
                raise CatalogueError("That error code already exists")
            severity = self.severity.values[0] if len(self.severity.values) == 1 else ""
            if severity not in ("ERROR", "WARNING"):
                raise CatalogueError("Choose ERROR or WARNING")
            title, description = self.heading.value.strip(), self.description.value.strip()
            if not title or not description:
                raise CatalogueError("Title and description cannot be empty")
        except CatalogueError as exc:
            await respond(interaction, str(exc))
            return
        draft = {"code": code, "title": title, "description": description, "severity": severity}
        await interaction.response.edit_message(view=ErrorEditor(e.store, e.actor, code, draft))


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
        draft = {**(e.draft or self.original), "title": title, "description": description}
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
