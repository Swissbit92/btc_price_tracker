"""The daily job alerts on failure only.

A daily "all good" message trained the operator to stop reading the channel,
so success is silent. Absence of the job is the watchdog's to report (stale
data alert + Sunday heartbeat), not this script's.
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
