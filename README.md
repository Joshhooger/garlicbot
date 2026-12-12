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
.venv/bin/pip install aiohttp 'discord.py>=2.4,<3'
.venv/bin/python garlic_discord_mod.py
```

## GarlicTransfer iOS diagnostics

Mention GarlicBot with a code, such as `@garlicbot GT-AUTH-001`, or reply to a
message containing the code with a GarlicBot mention. The bundled catalogue
comes from [GarlicTransfer iOS at a13b96d](https://github.com/jxz4y/GarlicTransfer-iOS/blob/a13b96d7c8866bf51064f47f617d2b6ecec2100e/App/Resources/DiagnosticCatalog.json).

Discord uses separately written, plain-language guidance in `gt_display_guidance.json`. The original iOS catalogue remains unchanged. Local maintainer overrides take precedence over this guidance.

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

Run the diagnostic and PlayStation routing tests with
`python -m unittest discover -s tests -v`.
