"""Run GarlicBot: python -m garlicbot"""
import os

from .config import setup_logging


def main() -> None:
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN is required (set it in the environment, never in the code).")
    setup_logging()
    from .bot import bot

    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()
