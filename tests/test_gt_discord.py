import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord import app_commands
from discord.ext import commands

from fakes import bot_user, sent_view
from fakes import message as fake_message
from garlicbot import bot as garlicbot
from garlicbot import chat, playstation_errors, tickets
from garlicbot.gt_diagnostics import DiagnosticStore
from garlicbot.gt_discord import register_gt_diagnostics
from garlicbot.ui import SEVERITY_COLORS, view_color, view_links, view_text


class DiscordTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.overrides = Path(directory.name) / "overrides.json"
        env = patch.dict(os.environ, {
            "GT_DIAGNOSTICS_OWNER_IDS": "12345",
            "GT_DIAGNOSTICS_OVERRIDES": str(self.overrides),
        })
        env.start()
        self.addCleanup(env.stop)
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        self.addAsyncCleanup(self.bot.close)
        self.store = register_gt_diagnostics(self.bot)

    def command(self, name):
        return self.bot.tree.get_command(name).callback

    def interaction(self, user_id=12345, administrator=False):
        return SimpleNamespace(
            user=SimpleNamespace(id=user_id, guild_permissions=discord.Permissions(
                administrator=administrator)),
            guild=SimpleNamespace(owner_id=user_id),
            response=SimpleNamespace(send_message=AsyncMock()),
        )

    def message(self, content, reference=None, mention=True):
        return fake_message(content, user=self.user, reference=reference, mention=mention)

    async def asyncSetUp(self):
        self.user = bot_user()
        for target, name, value in (
            (garlicbot, "gt_diagnostics", self.store),
            (tickets, "close_from_message", AsyncMock(return_value=False)),
            (tickets, "follow_ticket", AsyncMock(return_value=False)),
            (tickets, "open_ticket", AsyncMock(return_value=False)),
            (garlicbot, "_mention_cooldowns", {}),
            (chat, "reply", AsyncMock()),
        ):
            replacement = patch.object(target, name, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        replacement = patch.object(garlicbot.bot._connection, "user", self.user)
        replacement.start()
        self.addCleanup(replacement.stop)

    async def test_every_code_routes_through_live_bot_handler(self):
        for code in self.store.list_codes():
            with self.subTest(code=code):
                message = self.message(f"<@222> What does {code.lower()} mean?")
                await garlicbot.on_message(message)
                view = sent_view(message.reply)
                text = view_text(view)
                self.assertIn(code, text)
                entry = self.store.get(code)
                for field in ("severity", "title", "meaning", "recovery"):
                    self.assertIn(discord.utils.escape_markdown(entry[field]), text)
                self.assertEqual(view_color(view), SEVERITY_COLORS[entry["severity"]])
        chat.reply.assert_not_awaited()

    async def test_mention_only_reply_resolves_error(self):
        reference = SimpleNamespace(resolved=SimpleNamespace(content="GT-JB-003"))
        message = self.message("<@222>", reference)
        await garlicbot.on_message(message)
        self.assertIn("GT-JB-003", view_text(sent_view(message.reply)))
        tickets.follow_ticket.assert_not_awaited()

    async def test_unresolved_reply_fetches_original(self):
        reference = SimpleNamespace(resolved=None, message_id=11, channel_id=10)
        message = self.message("<@222>", reference)
        message.channel.fetch_message.return_value = SimpleNamespace(content="GT-JB-003")
        await garlicbot.on_message(message)
        message.channel.fetch_message.assert_awaited_once_with(11)
        self.assertIn("GT-JB-003", view_text(sent_view(message.reply)))

    async def test_unknown_code_does_not_use_ai(self):
        message = self.message("<@222> GT-JB-002")
        await garlicbot.on_message(message)
        self.assertIn("Unknown code", view_text(sent_view(message.reply)))
        chat.reply.assert_not_awaited()

    async def test_unmentioned_codes_do_not_trigger_lookup(self):
        message = self.message("GT-JB-003", mention=False)
        with (
            patch("garlicbot.moderation.check", AsyncMock(return_value={})),
            patch("garlicbot.config.REACT_CHANCE", 0),
        ):
            await garlicbot.on_message(message)
        message.reply.assert_not_awaited()

    async def test_playstation_error_uses_existing_lookup(self):
        sample = {"code": "CE-30001-4", "platform": "ps4", "desc": "Sample PlayStation error"}
        message = self.message("<@222> ce-30001-4")
        with patch.object(playstation_errors, "_database", lambda: (sample,)):
            await garlicbot.on_message(message)
            await asyncio.sleep(0)
        view = sent_view(message.reply)
        self.assertIn("Sample PlayStation error", view_text(view))
        self.assertIn("https://garlicsaves.com/tools/error-lookup?q=CE-30001-4&platform=all", view_links(view))

    async def test_authorized_edit_reload_reset_and_audit(self):
        edit = self.command("gt_error_edit")
        reset = self.command("gt_error_reset")
        reload = self.command("gt_error_reload")
        original = self.store.get("GT-AUTH-001")
        with self.assertLogs("garlicbot.gt_diagnostics", level="INFO") as logs:
            for key in ("title", "meaning", "recovery", "troubleshooting"):
                interaction = self.interaction()
                choice = app_commands.Choice(name=key, value=key)
                await edit(interaction, "gt-auth-001", choice, "Private test text")
                self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
                self.assertEqual(self.store.get("GT-AUTH-001")[key], "Private test text")
            self.assertEqual(DiagnosticStore(overrides_path=self.overrides).get("GT-AUTH-001"),
                             self.store.get("GT-AUTH-001"))
            self.overrides.write_text("bad JSON")
            interaction = self.interaction()
            await reload(interaction)
            self.assertIn("Could not read", view_text(sent_view(interaction.response.send_message)))
            self.assertEqual(self.store.get("GT-AUTH-001")["title"], "Private test text")
            await reset(self.interaction(), "GT-AUTH-001")
            await reload(self.interaction())
        self.assertEqual(self.store.get("GT-AUTH-001"), original)
        self.assertNotIn("Private test text", "\n".join(logs.output))
        self.assertIn("action=reset result=success code=GT-AUTH-001", "\n".join(logs.output))

    async def test_every_command_rechecks_ids_without_admin_bypass(self):
        field = app_commands.Choice(name="Title", value="title")
        with patch.dict(os.environ, {"GT_DIAGNOSTICS_OWNER_IDS": "67890,garbage,²"}):
            for admin in (True, False):
                for name, args in (
                    ("gt_error_edit", ("GT-AUTH-001", field, "Changed")),
                    ("gt_error_reset", ("GT-AUTH-001",)),
                    ("gt_error_reload", ()),
                ):
                    with self.subTest(name=name, admin=admin):
                        interaction = self.interaction(administrator=admin)
                        await self.command(name)(interaction, *args)
                        response = interaction.response.send_message.await_args
                        self.assertIn("not authorized", view_text(response.kwargs["view"]))
                        self.assertTrue(response.kwargs["ephemeral"])
        self.assertFalse(self.overrides.exists())

    async def test_mention_suppression_in_edited_display(self):
        self.store.edit("GT-AUTH-001", "troubleshooting", "@everyone <@123456789012345678> <@&321098765432109876>")
        message = self.message("<@222> GT-AUTH-001")
        await garlicbot.on_message(message)
        options = message.reply.await_args.kwargs
        text = view_text(options["view"])
        self.assertFalse(options["mention_author"])
        self.assertEqual(options["allowed_mentions"].to_dict(), {"parse": []})
        self.assertNotIn("@everyone", text)
        self.assertNotIn("<@123456789012345678>", text)
        self.assertNotIn("<@&321098765432109876>", text)

    async def test_only_three_dm_commands_and_disabled_by_default(self):
        registered = self.bot.tree.get_commands()
        self.assertEqual({command.name for command in registered}, {
            "gt_error_edit", "gt_error_reset", "gt_error_reload",
        })
        for command in registered:
            self.assertEqual(command.allowed_contexts.to_array(), [1])
        with patch.dict(os.environ, {"GT_DIAGNOSTICS_OWNER_IDS": "invalid"}):
            other = commands.Bot(command_prefix="!", intents=discord.Intents.none())
            self.addAsyncCleanup(other.close)
            register_gt_diagnostics(other)
            self.assertEqual(other.tree.get_commands(), [])


if __name__ == "__main__":
    unittest.main()
