"""The daily job alerts on failure only.

A daily "all good" message trained the operator to stop reading the channel,
so success is silent. Absence of the job is the watchdog's to report, and it
cannot see it in the data (run_hourly.py writes 1d/1w too), so it checks the
job's run log instead; see the second half of this file.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "run_daily.py"


@pytest.fixture
def run_daily(tmp_path, monkeypatch):
    cwd = os.getcwd()
    spec = importlib.util.spec_from_file_location("run_daily_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    os.chdir(cwd)  # the script chdirs to the project on import
    monkeypatch.setattr(mod, "LOG_FILE", tmp_path / "daily.log")
    monkeypatch.setattr(mod, "wait_for_mongo", lambda **_: True)
    monkeypatch.setenv("TG_BOT_TOKEN", "t")
    monkeypatch.setenv("TG_CHAT_ID", "c")
    return mod


def _run(mod, returncode):
    done = subprocess.CompletedProcess(args=[], returncode=returncode)
    with patch.object(mod.subprocess, "run", return_value=done), \
         patch.object(mod, "send_alert") as sent, \
         pytest.raises(SystemExit) as exit_:
        mod.main()
    return sent, exit_.value.code


def test_a_clean_run_sends_nothing(run_daily):
    sent, code = _run(run_daily, 0)
    assert code == 0
    sent.assert_not_called()


def test_a_failed_step_still_alerts(run_daily):
    sent, code = _run(run_daily, 1)
    assert code == 1
    sent.assert_called_once()
    assert "FAILED" in sent.call_args.args[0]


def test_there_is_no_success_notifier_left_to_call(run_daily):
    assert not hasattr(run_daily, "notify_success")


def test_a_crash_still_alerts(run_daily):
    def boom(*a, **k):
        raise FileNotFoundError("venv/bin/python")
    with patch.object(run_daily.subprocess, "run", side_effect=boom), \
         patch.object(run_daily, "send_alert") as sent, \
         pytest.raises(SystemExit) as exit_:
        run_daily.run()
    assert exit_.value.code == 2
    sent.assert_called_once()
    assert "Crashed" in sent.call_args.args[0]


# ── The watchdog must notice the daily job not running ──────────────────────
# Its collections do not go stale when it dies (run_hourly.py writes 1d/1w),
# so this is judged on the job's run log, not on the data.

from datetime import datetime, timedelta, timezone  # noqa: E402

from bin import run_watchdog  # noqa: E402

NOW = datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc)


def _log_at(tmp_path, when, name="daily-2026-11-28.log"):
    f = tmp_path / name
    f.write_text("run\n")
    os.utime(f, (when.timestamp(), when.timestamp()))
    return f


def test_a_run_last_night_is_fine(tmp_path):
    _log_at(tmp_path, NOW - timedelta(hours=4))
    assert run_watchdog.check_daily_ran(NOW, tmp_path) is None


def test_one_missed_run_is_flagged(tmp_path):
    _log_at(tmp_path, NOW - timedelta(hours=28), "daily-2026-11-27.log")
    row = run_watchdog.check_daily_ran(NOW, tmp_path)
    assert row and "28h ago" in row


def test_no_run_log_at_all_is_flagged(tmp_path):
    assert "no run log" in run_watchdog.check_daily_ran(NOW, tmp_path)


def test_the_newest_log_wins(tmp_path):
    _log_at(tmp_path, NOW - timedelta(days=3), "daily-2026-11-25.log")
    _log_at(tmp_path, NOW - timedelta(hours=4))
    assert run_watchdog.check_daily_ran(NOW, tmp_path) is None


def test_check_freshness_includes_the_daily_run(tmp_path, monkeypatch):
    """A wiring test: the helper existing proves nothing if nothing calls it."""
    import inspect
    assert "check_daily_ran(" in inspect.getsource(run_watchdog.check_freshness)
