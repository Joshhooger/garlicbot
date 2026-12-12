"""Fake Discord objects shared by the tests."""
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

BOT_ID = 222

# Expected warnings stay out of the test output (assertLogs still sees them).
logging.getLogger("garlic-discord-mod").addHandler(logging.NullHandler())


def bot_user():
    return SimpleNamespace(id=BOT_ID, mention=f"<@{BOT_ID}>")


def channel(name="support", channel_id=10, **extra):
    async def empty_history(*args, **kwargs):
        return
        yield

    values = dict(id=channel_id, name=name, fetch_message=AsyncMock(), send=AsyncMock(),
                  edit=AsyncMock(), history=empty_history, parent_id=None)
    values.update(extra)
    return SimpleNamespace(**values)


def message(content, *, user=None, reference=None, mention=True, channel_obj=None, author=None, guild=None):
    user = user or bot_user()
    return SimpleNamespace(
        id=999, content=content, reference=reference,
        author=author or SimpleNamespace(bot=False, id=111, display_name="test", mention="<@111>"),
        guild=guild or SimpleNamespace(me=None, text_channels=[]),
        mentions=[user] if mention else [],
        role_mentions=[], channel_mentions=[], attachments=[], embeds=[], components=[],
        channel=channel_obj or channel(),
        reply=AsyncMock(), delete=AsyncMock(),
    )


def sent_view(mock):
    """The LayoutView passed to the last reply/send call."""
    view = mock.await_args.kwargs.get("view")
    assert isinstance(view, discord.ui.LayoutView), f"expected a Components V2 card, got {mock.await_args}"
    return view
