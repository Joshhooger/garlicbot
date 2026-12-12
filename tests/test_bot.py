import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from fakes import bot_user, channel, sent_view
from fakes import message as fake_message
from garlicbot import bot as garlicbot
from garlicbot import moderation
from garlicbot.ui import view_text


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        replacement = patch.object(garlicbot.bot._connection, "user", bot_user())
        replacement.start()
        self.addCleanup(replacement.stop)

    async def test_welcome_card_links_real_channels(self):
        welcome = channel(name="welcome")
        announcements = SimpleNamespace(name="announcements", mention="<#1>")
        member = SimpleNamespace(
            id=5, mention="<@5>", display_name="new", display_avatar=SimpleNamespace(url="https://cdn/a.png"),
            guild=SimpleNamespace(member_count=18452, text_channels=[announcements]),
        )
        with patch.object(garlicbot.bot, "get_channel", lambda _id: welcome):
            await garlicbot.on_member_join(member)
        text = view_text(sent_view(welcome.send))
        self.assertIn("member **#18,452**", text)
        self.assertIn("<#1>", text)
        self.assertIn("#issues-and-help", text)
        self.assertEqual(welcome.send.await_args.kwargs["allowed_mentions"].users, [member])

    async def test_outfit_post_without_image_is_removed_with_a_dm(self):
        forum_post = channel(name="my outfit", channel_id=999, parent_id=garlicbot.config.MODDED_OUTFITS_CHANNEL_ID,
                             delete=AsyncMock())
        author = SimpleNamespace(bot=False, id=1, display_name="a", send=AsyncMock())
        message = fake_message("look", channel_obj=forum_post, author=author, mention=False)
        await garlicbot.on_message(message)
        forum_post.delete.assert_awaited_once()
        self.assertIn("Screenshot required", view_text(author.send.await_args.kwargs["view"]))

    async def test_flagged_message_reaches_the_mod_log(self):
        log_channel = channel(name="mod-log")
        author = MagicMock(spec=discord.Member)
        author.id, author.display_name, author.mention, author.roles = 7, "x", "<@7>", [object()]
        author.guild_permissions = discord.Permissions.none()
        author.bot = False
        author.timeout, author.send = AsyncMock(), AsyncMock()
        general = channel(name="general", mention="<#300>")
        message = fake_message("you are trash, leave", channel_obj=general, author=author, mention=False,
                               guild=SimpleNamespace(me=None, text_channels=[log_channel]))
        verdict = {"flag": True, "reason": "harassment", "action": "mute_5m", "_thinking": ""}
        with patch.object(moderation, "check", AsyncMock(return_value=verdict)), \
                patch.object(garlicbot.tickets, "follow_ticket", AsyncMock(return_value=False)):
            await garlicbot.on_message(message)
        text = view_text(sent_view(log_channel.send))
        self.assertIn("Muted 5m", text)
        self.assertIn("**Channel:** <#300>", text)
        author.timeout.assert_awaited_once()

    async def test_members_with_roles_are_not_moderated(self):
        author = MagicMock(spec=discord.Member)
        author.bot, author.id, author.display_name = False, 8, "trusted"
        author.roles = [object(), object()]
        message = fake_message("anything at all", author=author, mention=False)
        check = AsyncMock()
        with patch.object(moderation, "check", check), \
                patch.object(garlicbot.tickets, "follow_ticket", AsyncMock(return_value=False)):
            await garlicbot.on_message(message)
        check.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
