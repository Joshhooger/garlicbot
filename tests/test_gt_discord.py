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

import garlic_discord_mod as garlicbot
from gt_diagnostics import DiagnosticStore
from gt_discord import register_gt_diagnostics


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
        return SimpleNamespace(
            content=content, reference=reference,
            author=SimpleNamespace(bot=False, id=111, display_name="test"),
            guild=SimpleNamespace(me=None, text_channels=[]),
            mentions=[self.user] if mention else [],
            role_mentions=[],
            channel=SimpleNamespace(id=10, name="support", fetch_message=AsyncMock()),
            reply=AsyncMock(),
        )

    async def asyncSetUp(self):
        self.user = SimpleNamespace(id=222)
        for name, value in {
            "gt_diagnostics": self.store,
            "_handle_ticket_close": AsyncMock(return_value=False),
            "_ticket_flow_message": AsyncMock(return_value=False),
            "_handle_ticket_message": AsyncMock(return_value=False),
            "_mention_cooldowns": {},
            "chat_reply": AsyncMock(),
        }.items():
            replacement = patch.object(garlicbot, name, value)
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
                embed = message.reply.await_args.kwargs["embed"]
                entry = self.store.get(code)
                self.assertEqual(embed.title, f"{code} | {discord.utils.escape_markdown(entry['title'])}")
                self.assertEqual(embed.footer.text, "GarlicTransfer iOS")
                self.assertEqual(embed.color.value, 0xED4245 if entry["severity"] == "ERROR" else 0xFEE75C)
                for field in ("meaning", "recovery"):
                    self.assertIn(discord.utils.escape_markdown(entry[field]), embed.description)
                self.assertIn("**How to fix it**", embed.description)
                for label in ("**Severity:**", "**Meaning:**", "**Recovery:**"):
                    self.assertNotIn(label, embed.description)
        garlicbot.chat_reply.assert_not_awaited()

    async def test_mention_only_reply_resolves_error(self):
        reference = SimpleNamespace(resolved=SimpleNamespace(content="GT-JB-003"))
        message = self.message("<@222>", reference)
        await garlicbot.on_message(message)
        self.assertIn("GT-JB-003", message.reply.await_args.kwargs["embed"].title)
        garlicbot._ticket_flow_message.assert_not_awaited()

    async def test_unresolved_reply_fetches_original(self):
        reference = SimpleNamespace(resolved=None, message_id=11, channel_id=10)
        message = self.message("<@222>", reference)
        message.channel.fetch_message.return_value = SimpleNamespace(content="GT-JB-003")
        await garlicbot.on_message(message)
        message.channel.fetch_message.assert_awaited_once_with(11)
        self.assertIn("GT-JB-003", message.reply.await_args.kwargs["embed"].title)

    async def test_unknown_code_does_not_use_ai(self):
        message = self.message("<@222> GT-JB-002")
        await garlicbot.on_message(message)
        self.assertIn("I couldn\'t find", message.reply.await_args.args[0])
        garlicbot.chat_reply.assert_not_awaited()

    async def test_unmentioned_codes_do_not_trigger_lookup(self):
        message = self.message("GT-JB-003", mention=False)
        with (
            patch.object(garlicbot, "claude_check", AsyncMock(return_value={})),
            patch.object(garlicbot, "REACT_CHANCE", 0),
        ):
            await garlicbot.on_message(message)
        message.reply.assert_not_awaited()

    async def test_playstation_error_uses_existing_lookup(self):
        sample = {"code": "CE-30001-4", "platform": "ps4", "desc": "Sample PlayStation error"}
        message = self.message("<@222> ce-30001-4")
        with patch.object(garlicbot, "_error_codes", [sample]):
            await garlicbot.on_message(message)
            await asyncio.sleep(0)
        self.assertIn("Sample PlayStation error", message.reply.await_args.args[0])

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
            self.assertIn("Could not read", interaction.response.send_message.await_args.args[0])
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
                        self.assertIn("not authorized", response.args[0])
                        self.assertTrue(response.kwargs["ephemeral"])
        self.assertFalse(self.overrides.exists())

    async def test_mention_suppression_in_edited_display(self):
        self.store.edit("GT-AUTH-001", "troubleshooting", "@everyone <@123456789012345678> <@&321098765432109876>")
        message = self.message("<@222> GT-AUTH-001")
        await garlicbot.on_message(message)
        options = message.reply.await_args.kwargs
        self.assertFalse(options["mention_author"])
        self.assertEqual(options["allowed_mentions"].to_dict(), {"parse": []})
        self.assertNotIn("@everyone", options["embed"].description)
        self.assertNotIn("<@123456789012345678>", options["embed"].description)
        self.assertNotIn("<@&321098765432109876>", options["embed"].description)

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
