"""Guard for tests/conftest.py: the suite must never load a .env.

Written so it fails in CI too, where no .env exists: it writes its own .env and
calls `load_dotenv` on it, the way every entrypoint does at import.
"""

import os

import dotenv


def test_load_dotenv_is_inert_under_test(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TG_BOT_TOKEN=would-leak\nTG_CHAT_ID=0\n")
    dotenv.load_dotenv(env)
    from dotenv import load_dotenv  # the form the entrypoints use
    load_dotenv(env)
    assert "TG_BOT_TOKEN" not in os.environ
    assert "TG_CHAT_ID" not in os.environ


def test_importing_the_entrypoints_does_not_load_the_bot_token():
    from bin import run_watchdog  # noqa: F401  (load_dotenv at import)
    from btc_tracker_mongodb import db  # noqa: F401  (load_dotenv at import)

    assert "TG_BOT_TOKEN" not in os.environ
    assert "TG_CHAT_ID" not in os.environ
