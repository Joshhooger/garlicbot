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
It can sit in `data/` or, as before, next to `garlic_discord_mod.py`.

PlayStation error codes (`CE-…`, `NW-…`, `0x80…`, `SCE_…`) are looked up live with
the search behind the [GarlicSaves error lookup](https://garlicsaves.com/tools/error-lookup)
(`/tools/api/error-search`), so the bot shows the same result as the site. Answers
are cached for an hour. The optional local database `error_codes.json` (in `data/` or
next to `garlic_discord_mod.py`) is only used when GarlicSaves can't be reached.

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
  gt_display_guidance.json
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

Discord uses separately written, plain-language guidance in `data/gt_display_guidance.json`. The original iOS catalogue remains unchanged. Local maintainer overrides take precedence over this guidance.

Set `GT_DIAGNOSTICS_OWNER_IDS` in the bot service environment to a
comma-separated list of authorized Discord user IDs to register the editor.
Open /gt_errors in a direct message with the bot. Select a code, edit the
title and description, preview the unsaved draft with Test response, then
save or discard it. Reset requires confirmation. Every interaction checks
the configured IDs. Type an exact GT code in a bot DM to test the currently
saved response. Public and DM lookups use the same Components V2 renderer.
Existing field overrides are retained and combined until a new description
is explicitly saved. Reset restores the original wording. Add error creates a custom GT code with a fixed GT- prefix, title, description and Error/Warning dropdown. Preview before saving. Delete error is available only for custom codes and requires confirmation. Custom codes and edits persist in the same override file; bundled codes cannot be deleted. The picker paginates beyond 25 codes. Custom codes are bot lookups only until the iOS app is updated to emit them.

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

## Automatic responses

Owner IDs use the existing GT_DIAGNOSTICS_OWNER_IDS configuration. Use /autoresponse edit (field: triggers, value: comma-separated phrases), list, test and preview. Other editable fields: enabled, title, message, color, button, url, cooldown, context_matching (true/false). Context matching recognizes natural variations of service and free queue questions, including with existing custom triggers. Disable it to match only the editable phrase list. Cooldowns apply per channel, member and question category. The automatic closure response requires a live closed-queue flag. Settings are persisted at GARLICBOT_AUTORESPONSE_FILE (default ~/.garlicbot_autoresponse.json).

Automatic closure notices alternate between two designs. Edit the first using title, message, color, button and url, and the second using the same fields prefixed with variant2_. Use variant2_enabled to disable the second. Preview either using /autoresponse preview variant:1 or variant:2. Notices require a successful live stats response and explicit closed flag; unknown status never promotes Priority.

### Private card editor

Set GARLICBOT_PRIMARY_OWNER_ID to the primary owner's Discord user ID before starting the bot. If unset, the first ID in GT_DIAGNOSTICS_OWNER_IDS is used. No delegated editors have access initially. In a bot DM, open /autoresponse manage, choose a card and field, then use Edit, Reset field or Preview. The primary owner can add and remove editor IDs through the panel or /autoresponse access. Delegated editors can edit cards but cannot change access. Existing diagnostics permissions remain separate. Persist the automatic response settings file across restarts. The primary owner is configured externally and cannot be removed from Discord.
