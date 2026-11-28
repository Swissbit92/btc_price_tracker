"""Guard for tests/conftest.py: importing the entrypoints must not load a .env."""

import os


def test_importing_the_entrypoints_does_not_load_the_bot_token():
    from bin import run_watchdog  # noqa: F401  (load_dotenv at import)
    from btc_tracker_mongodb import db  # noqa: F401  (load_dotenv at import)

    assert "TG_BOT_TOKEN" not in os.environ
    assert "TG_CHAT_ID" not in os.environ
