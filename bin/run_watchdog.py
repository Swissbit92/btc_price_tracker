#!/usr/bin/env python3
"""
run_watchdog.py — MongoDB data freshness watchdog.

Independent alarm layer: launchd runs this daily, and it fires a RED Telegram
alert if any token's data is stale — regardless of whether the writer scripts
(run_daily.py, run_hourly.py) ran, crashed, or were silently killed by launchd
before Python started. On Sundays it also sends a GREEN heartbeat so absence
of the green signal is itself a failure indicator for the watchdog itself.

Schedule: 07:00 local via com.eeva.tracker-watchdog launchd plist.
"""

import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_DIR)
sys.path.insert(0, str(PROJECT_DIR))

from dotenv import load_dotenv

from btc_tracker_mongodb.alerting import send_alert

load_dotenv(PROJECT_DIR / ".env")

LOG_DIR = PROJECT_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / f"watchdog-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.log"
HEADER_IMAGE = PROJECT_DIR / "images" / "PriceTracker_01.png"
HOSTNAME = os.uname().nodename.split(".")[0]

# How many whole periods a collection may lag the last CLOSED period before it
# counts as stale. Measured with `periods_behind`, NOT as `now - timestamp`:
# a bar's timestamp age oscillates by a full period between writes (daily
# 25h->49h, weekly 7->14 days), so a wall-clock threshold is either permanently
# noisy or so loose it notices a failure a period late. The old 36h daily
# threshold passed only because this job runs at 05:00 UTC where the age is
# ~29h; running it after ~12:00 UTC reported all 34 daily collections stale.
#
# 0 = must be fully current. 1 = one missed run of grace.
#   1d: the hourly job closes the day at ~00:05 UTC and the daily job runs at
#       03:10 local; this runs at 07:00 local -> normally 0.
#   1h: the hourly job runs at :05, so the hour that closed at :00 is written
#       five minutes later -> normally 1 behind at any given instant.
#   1w: the weekly step runs inside BOTH the daily and hourly jobs -> normally 0.
#
# Weekly is checked again as of 2026-08-09. It was excluded with a comment
# calling the staleness a "pre-existing inconsistency ... unrelated to the
# watchdog's purpose". That dismissal was the bug report, mis-triaged: the
# cause was a Monday/Thursday anchor mismatch that stalled every weekly update
# for three weeks, and the exclusion is why nobody saw it. An exclusion added
# to silence a known-noisy signal removes the only thing that would say the
# noise had become a fault.
MAX_PERIODS_BEHIND = {
    ("1d", "spot"): 1,
    ("1d", "perp"): 1,
    ("1h", "spot"): 2,
    ("1h", "perp"): 2,
    ("1w", "spot"): 1,  # spot only — KuCoin Futures has no weekly
}

# Funding stays on a wall-clock threshold: its period is 8h against a 36h
# bound, so the one-period oscillation is absorbed with room to spare. The
# failure mode it guards is the ~2-day silent API dead zone (2026-04-26), not
# a boundary-alignment error.
FUNDING_MAX_AGE = timedelta(hours=36)


# The daily job's own outputs (the --refresh-last 2 revision repair and the CSV
# backup) are invisible to the collection checks above: run_hourly.py writes
# the 1d and 1w bars too, so every collection stays fresh with the daily job
# dead. Judge the daily job by its RUNS instead: run_daily.py appends to
# logs/daily-YYYY-MM-DD.log on every run, success or failure, so the newest
# log's mtime is the last time it ran. It finishes ~03:12 local and this runs
# at 07:00, so a healthy gap is ~4h; one missed run makes it ~28h.
DAILY_RUN_MAX_AGE = timedelta(hours=26)


def check_daily_ran(now=None, log_dir=None):
    """Return a stale row if the daily job has not run recently, else None."""
    now = now or datetime.now(timezone.utc)
    logs = list((log_dir or LOG_DIR).glob("daily-*.log"))
    if not logs:
        return "daily job: no run log in logs/ (never ran, or logs were cleared)"
    last_run = datetime.fromtimestamp(max(f.stat().st_mtime for f in logs), tz=timezone.utc)
    hours = (now - last_run).total_seconds() / 3600
    if hours > DAILY_RUN_MAX_AGE.total_seconds() / 3600:
        return (
            f"daily job: last ran {last_run.strftime('%Y-%m-%d %H:%M')} UTC "
            f"({int(hours)}h ago, allowed {int(DAILY_RUN_MAX_AGE.total_seconds() // 3600)}h)"
        )
    return None


def _send_telegram(msg, photo_path=None):
    token = os.getenv("TG_BOT_TOKEN")
    chat_id = os.getenv("TG_CHAT_ID")
    if not token or not chat_id:
        return False
    # Was: return True whenever no exception was raised — so a 400 reported the
    # stale-data alert as DELIVERED. The shared sender checks the response, and
    # sends the tail of a long message instead of truncating it at 1024, which
    # for this alert meant losing the end of the stale-collection list.
    return send_alert(msg, photo_path, token=token, chat_id=chat_id)


def notify_stale(stale_rows, checked):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    body = "\n".join(f"  \u2022 {r}" for r in stale_rows[:30])
    if len(stale_rows) > 30:
        body += f"\n  \u2026 and {len(stale_rows) - 30} more"
    msg = (
        f"\U0001f6a8 Data Freshness Alert \U0001f6a8\n\n"
        f"\u23f0 {ts}\n"
        f"\U0001f5a5 {HOSTNAME}\n\n"
        f"\u274c Stale collections: {len(stale_rows)}/{checked}\n\n"
        f"<pre>{body}</pre>\n\n"
        f"\U0001f527 Check writer launchd jobs + MongoDB\n"
        f"\U0001f525 #Crypto #Eeva #Watchdog"
    )
    photo = str(HEADER_IMAGE) if HEADER_IMAGE.is_file() else None
    _send_telegram(msg, photo)


def notify_heartbeat(checked):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    msg = (
        f"\U0001f49a Watchdog Heartbeat \U0001f49a\n\n"
        f"\u23f0 {ts}\n"
        f"\U0001f5a5 {HOSTNAME}\n\n"
        f"\u2705 All {checked} collections fresh\n"
        f"\U0001f4ca Freshness watchdog alive\n"
        f"\U0001f525 #Crypto #Eeva #Watchdog"
    )
    photo = str(HEADER_IMAGE) if HEADER_IMAGE.is_file() else None
    _send_telegram(msg, photo)


def notify_watchdog_error(detail):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    msg = (
        f"\U0001f6a8 Watchdog Self-Error \U0001f6a8\n\n"
        f"\u23f0 {ts}\n"
        f"\U0001f5a5 {HOSTNAME}\n\n"
        f"\u274c Watchdog itself failed to complete:\n"
        f"<pre>{detail[:1500]}</pre>\n"
        f"\U0001f525 #Crypto #Eeva #Watchdog"
    )
    _send_telegram(msg)


def check_freshness(log):
    from btc_tracker_mongodb.config import TOKENS
    from btc_tracker_mongodb.db import get_collection, get_funding_collection
    from btc_tracker_mongodb.pipeline import periods_behind

    now = datetime.now(timezone.utc)
    stale, checked = [], 0

    for symbol in TOKENS:
        for (tf, mt), max_behind in MAX_PERIODS_BEHIND.items():
            checked += 1
            try:
                c = get_collection(symbol, tf, market_type=mt)
                doc = c.find_one(sort=[("timestamp", -1)])
                if doc is None:
                    stale.append(f"{symbol} {tf} {mt}: EMPTY")
                    continue
                latest = doc["timestamp"]
                if latest.tzinfo is None:
                    latest = latest.replace(tzinfo=timezone.utc)
                behind = periods_behind(latest, now, tf)
                if behind > max_behind:
                    stale.append(
                        f"{symbol} {tf} {mt}: {latest.strftime('%Y-%m-%d %H:%M')} "
                        f"({behind} periods behind, allowed {max_behind})"
                    )
            except Exception as e:
                stale.append(f"{symbol} {tf} {mt}: QUERY ERROR {type(e).__name__}")

        # Check funding rate collection (8h data — see FUNDING_MAX_AGE)
        checked += 1
        funding_threshold = FUNDING_MAX_AGE
        try:
            c = get_funding_collection(symbol)
            doc = c.find_one(sort=[("timestamp", -1)])
            if doc is None:
                stale.append(f"{symbol} funding_rate: EMPTY")
            else:
                latest = doc["timestamp"]
                if latest.tzinfo is None:
                    latest = latest.replace(tzinfo=timezone.utc)
                age = now - latest
                if age > funding_threshold:
                    stale.append(
                        f"{symbol} funding_rate: {latest.strftime('%Y-%m-%d %H:%M')} "
                        f"({int(age.total_seconds() / 3600)}h old, threshold 36h)"
                    )
        except Exception as e:
            stale.append(f"{symbol} funding_rate: QUERY ERROR {type(e).__name__}")

    # Not counted in `checked`, which counts collections.
    daily = check_daily_ran(now)
    if daily:
        stale.append(daily)

    log.write(f"Checked {checked} collections — {len(stale)} stale\n")
    for s in stale:
        log.write(f"  STALE: {s}\n")
    log.flush()
    return stale, checked


def main():
    with open(LOG_FILE, "a") as log:
        run_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        log.write(f"\n===== Watchdog run {run_ts} UTC =====\n")
        log.flush()

        try:
            stale, checked = check_freshness(log)
        except Exception:
            tb = traceback.format_exc()
            log.write(f"FATAL: {tb}\n")
            log.flush()
            notify_watchdog_error(tb)
            sys.exit(2)

        if stale:
            notify_stale(stale, checked)
            log.write(f"Sent RED alert: {len(stale)} stale\n")
            sys.exit(1)

        # Sunday weekly heartbeat (weekday() == 6) — proves watchdog itself is alive.
        if datetime.now(timezone.utc).weekday() == 6:
            notify_heartbeat(checked)
            log.write("Sent GREEN heartbeat (Sunday)\n")

        log.write(f"OK: all {checked} collections fresh\n")
        sys.exit(0)


if __name__ == "__main__":
    main()
