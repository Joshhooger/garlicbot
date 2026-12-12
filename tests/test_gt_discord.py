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
from gt_discord import register_gt_diagnostics, response_text, ErrorEditor, ErrorModal, response_view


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
                view = message.reply.await_args.kwargs["view"]
                entry = self.store.get(code)
                container = view.children[0]
                self.assertEqual(container.children[0].content, f"**{code} - {discord.utils.escape_markdown(entry['title'])}**")
                self.assertEqual(container.accent_colour.value, 0xED4245 if entry["severity"] == "ERROR" else 0xFEE75C)
                self.assertEqual(container.children[1].content, discord.utils.escape_markdown(response_text(entry)))
                self.assertEqual(len(container.children), 2)
        garlicbot.chat_reply.assert_not_awaited()

    async def test_mention_only_reply_resolves_error(self):
        reference = SimpleNamespace(resolved=SimpleNamespace(content="GT-JB-003"))
        message = self.message("<@222>", reference)
        await garlicbot.on_message(message)
        self.assertIn("GT-JB-003", message.reply.await_args.kwargs["view"].children[0].children[0].content)
        garlicbot._ticket_flow_message.assert_not_awaited()

    async def test_unresolved_reply_fetches_original(self):
        reference = SimpleNamespace(resolved=None, message_id=11, channel_id=10)
        message = self.message("<@222>", reference)
        message.channel.fetch_message.return_value = SimpleNamespace(content="GT-JB-003")
        await garlicbot.on_message(message)
        message.channel.fetch_message.assert_awaited_once_with(11)
        self.assertIn("GT-JB-003", message.reply.await_args.kwargs["view"].children[0].children[0].content)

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

    async def test_dm_lookup_matches_public(self):
        dm = self.message("GT-AUTH-001", mention=False)
        dm.guild = None
        await garlicbot.on_message(dm)
        public = self.message("<@222> GT-AUTH-001")
        await garlicbot.on_message(public)
        self.assertEqual(dm.reply.await_args.kwargs["view"].to_components(),
                         public.reply.await_args.kwargs["view"].to_components())

    async def test_editor_authorization_and_atomic_save(self):
        interaction = self.interaction()
        interaction.guild = None
        interaction.response.edit_message = AsyncMock()
        interaction.followup = SimpleNamespace(send=AsyncMock())
        await self.command("gt_errors")(interaction)
        editor = interaction.response.send_message.await_args.kwargs["view"]
        self.assertIsInstance(editor, ErrorEditor)
        self.assertTrue(await editor.interaction_check(interaction))
        original = self.store.get(editor.code)
        self.store.edit(editor.code, "recovery", "Legacy recovery")
        self.assertIn("Legacy recovery", response_text(self.store.get(editor.code)))
        current = self.store.get(editor.code)
        draft = {**current, "title": "Edited", "description": "New response"}
        preview = ErrorEditor(self.store, 12345, editor.code, draft, current)
        await preview.test(interaction)
        self.assertEqual(self.store.get(editor.code), current)
        await preview.save(interaction)
        self.assertEqual(response_text(self.store.get(editor.code)), "New response")
        self.assertEqual(DiagnosticStore(overrides_path=self.overrides).get(editor.code),
                         self.store.get(editor.code))
        self.store.reset(editor.code)
        self.assertEqual(self.store.get(editor.code), original)

    async def test_editor_denies_unauthorized_and_guild_interactions(self):
        editor = ErrorEditor(self.store, 12345, "GT-AUTH-001")
        for actor, guild in ((999, None), (12345, object())):
            interaction = self.interaction(user_id=actor, administrator=True)
            interaction.guild = guild
            self.assertFalse(await editor.interaction_check(interaction))
            await self.command("gt_errors")(interaction)
            self.assertIn("not authorized", interaction.response.send_message.await_args.args[0])
        self.assertFalse(self.overrides.exists())

    async def test_custom_draft_and_public_lookup(self):
        interaction = self.interaction()
        interaction.guild = None
        interaction.response.edit_message = AsyncMock()
        interaction.followup = SimpleNamespace(send=AsyncMock())
        code = "GT-TEST-001"
        draft = {"code": code, "title": "Example", "description": "Guidance", "severity": "WARNING"}
        editor = ErrorEditor(self.store, 12345, code, draft)
        await editor.test(interaction)
        self.assertIsNone(self.store.get(code))
        await editor.save(interaction)
        message = self.message(f"<@222> {code}")
        await garlicbot.on_message(message)
        self.assertIn(code, message.reply.await_args.kwargs["view"].children[0].children[0].content)
        self.store.delete(code)
        self.assertIsNone(self.store.get(code))

    async def test_editor_paginates_custom_codes(self):
        for i in range(20):
            self.store.add(f"GT-TEST-{i:03}", "Example", "Guidance", "ERROR")
        editor = ErrorEditor(self.store, 12345, "GT-TEST-019")
        self.assertEqual(editor.page, 1)
        self.assertLessEqual(len(editor.children[0].children[1].children[0].options), 25)

    async def test_mention_suppression_in_edited_display(self):
        self.store.edit("GT-AUTH-001", "troubleshooting", "@everyone <@123456789012345678> <@&321098765432109876>")
        message = self.message("<@222> GT-AUTH-001")
        await garlicbot.on_message(message)
        options = message.reply.await_args.kwargs
        self.assertFalse(options["mention_author"])
        self.assertEqual(options["allowed_mentions"].to_dict(), {"parse": []})
        self.assertNotIn("@everyone", options["view"].children[0].children[1].content)
        self.assertNotIn("<@123456789012345678>", options["view"].children[0].children[1].content)
        self.assertNotIn("<@&321098765432109876>", options["view"].children[0].children[1].content)

    async def test_only_one_dm_command_and_disabled_by_default(self):
        registered = self.bot.tree.get_commands()
        self.assertEqual({command.name for command in registered}, {
            "gt_errors",
        })
        for command in registered:
            self.assertEqual(command.allowed_contexts.to_array(), [1])
        with patch.dict(os.environ, {"GT_DIAGNOSTICS_OWNER_IDS": "invalid"}):
            other = commands.Bot(command_prefix="!", intents=discord.Intents.none())
            self.addAsyncCleanup(other.close)
            register_gt_diagnostics(other)
            self.assertEqual(other.tree.get_commands(), [])
