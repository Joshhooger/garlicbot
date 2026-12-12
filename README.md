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
.venv/bin/pip install aiohttp discord.py
.venv/bin/python garlic_discord_mod.py
```
