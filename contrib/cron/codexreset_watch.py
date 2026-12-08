#!/usr/bin/env python3
"""Watch codex-reset.com for newly confirmed global resets and forecast moves.

Copy this file into the active Hermes profile's scripts directory and schedule
it hourly with --script codexreset_watch.py and --no-agent.

The script emits a notification when the site's
last-confirmed-reset timestamp advances, or when the 24h/48h reset probabilities
move at least PROBABILITY_ALERT_DELTA percentage points away from the last
notified values. The site's forecast covers global resets and new banked grants.
Fetch failures are silent during scheduled runs. Use --status to inspect them.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from http.client import HTTPException
from zoneinfo import ZoneInfo

from hermes_constants import get_hermes_home

SOURCE = "codex-reset.com"
URL = f"https://{SOURCE}/api/forecast"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)
STATE_PATH = get_hermes_home() / "state" / "codexreset_watch.json"
TZ = ZoneInfo("Asia/Shanghai")

# Minimum cumulative move in either forecast, measured in percentage points.
PROBABILITY_ALERT_DELTA = 10


def fetch_forecast(timeout: float = 15.0) -> tuple[datetime, dict[str, int] | None]:
    request = urllib.request.Request(
        URL, headers={"User-Agent": UA, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        forecast = json.load(response)

    reset_at = datetime.fromisoformat(forecast["last_reset_at"])
    if reset_at.tzinfo is None:
        raise ValueError("last_reset_at has no timezone")

    outlook = forecast.get("reset_outlook") or {}
    probabilities = outlook.get("probabilities") or {}
    h24 = probabilities.get("rounded_24h")
    h48 = probabilities.get("rounded_48h")
    current = None
    if type(h24) is int and type(h48) is int and 0 <= h24 <= h48 <= 100:
        current = {"24h": h24, "48h": h48}
    return reset_at.astimezone(timezone.utc), current


def format_local(value: datetime) -> str:
    local = value.astimezone(TZ)
    return f"{local.month}月{local.day}日 {local.hour:02d}:{local.minute:02d}"


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(stamp: str, notified: dict | None, seen: dict | None) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(
            {
                "source": SOURCE,
                "last_confirmed_reset": stamp,
                "notified_probabilities": notified,
                "last_seen_probabilities": seen,
                "updated_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main(argv: list[str]) -> int:
    status = "--status" in argv
    try:
        last_reset, current = fetch_forecast()
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
        if status:
            print(f"fetch failed: {exc}", file=sys.stderr)
            return 1
        return 0

    if status:
        print(f"last_confirmed_reset: {last_reset}")
        print(f"probabilities: {current}")
        print(f"state: {json.dumps(load_state(), ensure_ascii=False)}")
        return 0

    stamp = last_reset.isoformat()
    state = load_state()

    previous = state.get("last_confirmed_reset")
    if state.get("source") != SOURCE or previous is None:
        save_state(stamp, current, current)
        return 0  # Establish a baseline from this source.

    previous_reset = datetime.fromisoformat(previous)
    if last_reset < previous_reset:
        return 0  # Ignore an older snapshot after a newer reset was seen.
    if last_reset > previous_reset:
        save_state(stamp, current, current)
        lines = [f"🔁 检测到 Codex 重置：{format_local(last_reset)}（北京时间）"]
        if current is not None:
            lines.append(
                f"当前预测：24h {current['24h']}% / 48h {current['48h']}%（{SOURCE}）"
            )
        print("\n".join(lines))
        return 0

    # Same reset: notify only on a meaningful cumulative probability move.
    if current is None:
        return 0
    baseline = state.get("notified_probabilities")
    if baseline is None:
        # Migrate an older state file: adopt current values as the silent baseline.
        save_state(stamp, current, current)
        return 0
    delta_24h = abs(current["24h"] - baseline["24h"])
    delta_48h = abs(current["48h"] - baseline["48h"])
    if max(delta_24h, delta_48h) < PROBABILITY_ALERT_DELTA:
        save_state(stamp, baseline, current)
        return 0
    save_state(stamp, current, current)
    moves = []
    if delta_24h >= PROBABILITY_ALERT_DELTA:
        moves.append(f"24h {baseline['24h']}% → {current['24h']}%")
    if delta_48h >= PROBABILITY_ALERT_DELTA:
        moves.append(f"48h {baseline['48h']}% → {current['48h']}%")
    if delta_24h >= delta_48h:
        direction = "📈" if current["24h"] >= baseline["24h"] else "📉"
    else:
        direction = "📈" if current["48h"] >= baseline["48h"] else "📉"
    print(f"{direction} Codex 重置概率变动：{'，'.join(moves)}（{SOURCE}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
