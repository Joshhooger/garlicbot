# GarlicBot

Discord moderation and support bot for the GarlicSaves community.

## Configuration

Set credentials in the process environment or in a local `.env` file loaded by your service manager. Never commit them.

```bash
export DISCORD_BOT_TOKEN=...
export GEMINI_API_KEY=...
```

Optional command paths:

```bash
export KIMI_BIN="kimi"
export CLAUDE_BIN="claude"
```

The optional `garlicbot-source-context.md` file is intentionally ignored. Do not add internal source code, private credentials, API keys, customer data, or private infrastructure details to it.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install aiohttp 'discord.py>=2.6,<3'
.venv/bin/python garlic_discord_mod.py
```

## GarlicTransfer iOS diagnostics

Mention GarlicBot with a code, such as `@garlicbot GT-AUTH-001`, or reply to a
message containing the code with a GarlicBot mention. The bundled catalogue
comes from [GarlicTransfer iOS at a13b96d](https://github.com/jxz4y/GarlicTransfer-iOS/blob/a13b96d7c8866bf51064f47f617d2b6ecec2100e/App/Resources/DiagnosticCatalog.json).

Discord uses separately written, plain-language guidance in `gt_display_guidance.json`. The original iOS catalogue remains unchanged. Local maintainer overrides take precedence over this guidance.

Set `GT_DIAGNOSTICS_OWNER_IDS` in the bot service environment to a
comma-separated list of authorized Discord user IDs to register the editor.
Open /gt_errors in a direct message with the bot. Select a code, edit the
title and description, preview the unsaved draft with Test response, then
save or discard it. Reset requires confirmation. Every interaction checks
the configured IDs. Type an exact GT code in a bot DM to test the currently
saved response. Public and DM lookups use the same Components V2 renderer.
Existing field overrides are retained and combined until a new description
is explicitly saved. Reset restores the original wording. Add error creates a custom GT code with a title, description and ERROR or WARNING severity. Preview before saving. Delete error is available only for custom codes and requires confirmation. Custom codes and edits persist in the same override file; bundled codes cannot be deleted. The picker paginates beyond 25 codes. Custom codes are bot lookups only until the iOS app is updated to emit them.

Set `GT_DIAGNOSTICS_OVERRIDES` to a writable file on a persistent volume outside
the checkout, or persist the default `~/.config/garlicbot/gt-error-overrides.json`.
Run one bot process per override file. Invalid overrides on startup fall back
to the bundled guidance. A rejected reload leaves the active guidance in place.
The regular GarlicBot log records the editor's user ID, action and result,
along with the code and field for successful changes where applicable.
Edited text is omitted from the audit entries.

Run the diagnostic and PlayStation routing tests with
`python -m unittest discover -s tests -v`.
