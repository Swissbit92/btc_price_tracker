"""Tests never read a developer's .env, and never reach Telegram.

`bin/run_daily.py`, `bin/run_watchdog.py` and `btc_tracker_mongodb/db.py` call
`load_dotenv()` at import time. In the live checkout that loads the real bot
token into the test process, and `alerting.send_alert` falls back to the env
when it is given no token. The suite then passes in CI (no .env) and either
fails, or posts a real message, on the Mac that runs production.

This module runs before any test module is imported, so the patch is in place
before any of those imports happen.
"""

from __future__ import annotations

import os

import dotenv
import pytest
import requests

dotenv.load_dotenv = lambda *args, **kwargs: False

for _key in ("TG_BOT_TOKEN", "TG_CHAT_ID"):
    os.environ.pop(_key, None)


@pytest.fixture(autouse=True)
def _no_real_telegram(monkeypatch):
    """A test that wants HTTP patches it itself; anything else is refused."""
    real_post = requests.post

    def guarded(url, *args, **kwargs):
        if "api.telegram.org" in str(url):
            raise AssertionError("a test tried to reach api.telegram.org")
        return real_post(url, *args, **kwargs)

    monkeypatch.setattr(requests, "post", guarded)
