# GarlicBot

Discord moderation and support bot for the GarlicSaves community.

Every message the bot writes itself (server status, error codes, tickets,
mod-log, DMs, welcome) is a [Components V2](https://discord.com/developers/docs/components/reference)
card: a coloured container with a title, separators and link buttons. AI chat
answers stay plain text.

## Configuration

Set credentials in the process environment or in a local `.env` file loaded by your service manager. Never commit them.

```bash
export DISCORD_BOT_TOKEN=...
export GEMINI_API_KEY=...
```

Optional:

```bash
export KIMI_BIN="kimi"
export CLAUDE_BIN="claude"
export GARLICBOT_WELCOME_CHANNEL_ID=...        # default: the GarlicSaves welcome channel
export GARLICBOT_MODDED_OUTFITS_CHANNEL_ID=... # default: the GarlicSaves modded-outfits forum
export GARLICBOT_TICKET_STATE=~/.garlic_ticket_state.json
export GARLICBOT_LOG_FILE=~/.garlic_discord_mod.log
```

The optional `garlicbot-source-context.md` file is intentionally ignored. Do not add internal source code, private credentials, API keys, customer data, or private infrastructure details to it.
It can sit in `data/` or, as before, next to `garlic_discord_mod.py`. The same goes
for the optional PlayStation error database `error_codes.json`: without it, error
codes link to the [GarlicSaves error lookup](https://garlicsaves.com/tools/error-lookup).

## Run

Requires Python 3.10 or newer and discord.py 2.6 or newer (Components V2).

```bash
python3 -m venv .venv
.venv/bin/pip install aiohttp 'discord.py>=2.6,<3'
.venv/bin/python -m garlicbot          # or: .venv/bin/python garlic_discord_mod.py
```

## Layout

```
garlic_discord_mod.py   entry point kept for existing service files
garlicbot/
  bot.py                Discord client, events and the message router
  config.py             settings, channel IDs, links, limits
  ui.py                 Components V2 card builder (colours, separators, buttons)
  ai.py                 Claude CLI, Gemini, Kimi and Ollama providers
  prompts.py            prompts sent to the AI
  moderation.py         verdict parsing, punishments, mod-log and DM cards
  chat.py               AI answers to mentions, reactions
  support.py            canned answers (priority, network setup, downloads…)
  status.py             GarlicSaves status card (/api/v1/stats)
  playstation_errors.py CE-/NW-/0x80… codes
  tickets.py            #issues-and-help tickets (menu + Close button)
  gt_diagnostics.py     GarlicTransfer iOS catalogue and overrides
  gt_discord.py         GT-… lookups and the maintainer slash commands
  knowledge.py          knowledge base and source context loading
data/
  garlicbot-knowledge.md
  gt_error_codes.json
tests/
```

## Tickets

A member without a role who writes in `#issues-and-help` gets a ticket thread.
The ticket card has a category menu and a **Close ticket** button. Replying with
a number, a category name or `!close` works too. The menu and the button keep
working after a restart. Inactive tickets are archived after 24 h (queue info)
or 48 h.

## GarlicTransfer iOS diagnostics

Mention GarlicBot with a code, such as `@garlicbot GT-AUTH-001`, or reply to a
message containing the code with a GarlicBot mention. The bundled catalogue
comes from [GarlicTransfer iOS at a13b96d](https://github.com/jxz4y/GarlicTransfer-iOS/blob/a13b96d7c8866bf51064f47f617d2b6ecec2100e/App/Resources/DiagnosticCatalog.json).

Set `GT_DIAGNOSTICS_OWNER_IDS` in the bot service environment to a
comma-separated list of authorized Discord user IDs to register the editor.
The commands appear in direct messages with the bot. Other users may see
them in their own bot DMs. Every invocation checks the configured IDs and
replies ephemerally.

- `/gt_error_edit` updates the title, description, troubleshooting or recovery text.
- `/gt_error_reset` restores one code's bundled text.
- `/gt_error_reload` validates the local catalogue and overrides before activating them.

Set `GT_DIAGNOSTICS_OVERRIDES` to a writable file on a persistent volume outside
the checkout, or persist the default `~/.config/garlicbot/gt-error-overrides.json`.
Run one bot process per override file. Invalid overrides on startup fall back
to the bundled guidance. A rejected reload leaves the active guidance in place.
The regular GarlicBot log records the editor's user ID, action and result,
along with the code and field for successful changes where applicable.
Edited text is omitted from the audit entries.

## Tests

```bash
ruff check .
python -m unittest discover -s tests -v
```

The same checks run in GitHub Actions on Python 3.10 and 3.13.
