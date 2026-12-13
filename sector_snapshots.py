"""Shared Eastmoney sector snapshots and refresh policy."""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from typing import Any, Callable
from urllib.error import HTTPError


MARKET_TZ = timezone(timedelta(hours=8))
REFRESH_SECONDS = 10 * 60
RETRY_SECONDS = (5 * 60, 15 * 60, 30 * 60)
# https://www.sse.com.cn/disclosure/dealinstruc/closed/
HOLIDAY_RANGES = (
    ("2026-01-01", "2026-01-03"),
    ("2026-02-15", "2026-02-23"),
    ("2026-04-04", "2026-04-06"),
    ("2026-05-01", "2026-05-05"),
    ("2026-06-19", "2026-06-21"),
    ("2026-09-25", "2026-09-27"),
    ("2026-10-01", "2026-10-07"),
)
logger = logging.getLogger(__name__)


def market_session_open(timestamp: float) -> bool:
    now = datetime.fromtimestamp(timestamp, MARKET_TZ)
    today = now.date().isoformat()
    minute = now.hour * 60 + now.minute
    return (
        now.weekday() < 5
        and not any(start <= today <= end for start, end in HOLIDAY_RANGES)
        and (570 <= minute < 690 or 780 <= minute < 900)
    )


def _retry_after(error: Exception, now: float) -> float:
    if not isinstance(error, HTTPError) or error.code != 429 or not error.headers:
        return 0
    value = error.headers.get("Retry-After", "").strip()
    if value.isascii() and value.isdigit():
        return int(value)
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - now)
    except (TypeError, ValueError, OverflowError, OSError):
        return 0


class SectorSnapshot:
    def __init__(self, sector_type: str, path: Path) -> None:
        self.sector_type = sector_type
        self.path = path
        self.lock = Lock()
        self.rows: list[dict[str, Any]] = []
        self.fetched_ts = 0.0
        self.retry_at = 0.0
        self.failures = 0
        self.attempts = 0
        self.successes = 0
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            rows = saved["rows"]
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError("invalid snapshot rows")
            self.fetched_ts = float(saved["fetched_ts"])
            self.retry_at = float(saved["retry_at"])
            if not all(math.isfinite(value) for value in (self.fetched_ts, self.retry_at)):
                raise ValueError("invalid snapshot timestamp")
            self.failures = max(0, int(saved["failures"]))
            self.rows = rows
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
            self.fetched_ts = self.retry_at = 0.0
            self.failures = 0
            logger.warning("sector_snapshot_load type=%s error=%s", sector_type, error)

    def _save(self) -> None:
        temp_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            ) as file:
                temp_path = Path(file.name)
                json.dump({
                    "rows": self.rows,
                    "fetched_ts": self.fetched_ts,
                    "retry_at": self.retry_at,
                    "failures": self.failures,
                }, file, ensure_ascii=False)
            os.replace(temp_path, self.path)
            temp_path = None
        except OSError as error:
            logger.warning("sector_snapshot_save type=%s error=%s", self.sector_type, error)
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _status(self, now: float) -> dict[str, Any]:
        fetched = datetime.fromtimestamp(self.fetched_ts, MARKET_TZ) if self.rows else None
        in_session = market_session_open(now)
        fresh = in_session and fetched is not None and now - self.fetched_ts < REFRESH_SECONDS
        return {
            "type": self.sector_type,
            "status": "fresh" if fresh else "stale" if fetched else "unavailable",
            "market_open": in_session,
            "fetched_at": fetched.isoformat(timespec="seconds") if fetched else "",
            "updated_at": fetched.strftime("%H:%M:%S") if fetched else "",
            "retry_after": max(0, int(self.retry_at - now + 0.999)),
        }

    def get(self, limit: int, fetch: Callable[[], list[dict[str, Any]]]) -> dict[str, Any]:
        with self.lock:
            now = time.time()
            # Outside market hours, only bootstrap once if no snapshot has ever been fetched.
            may_refresh = market_session_open(now) or (not self.rows and not self.failures)
            if may_refresh and now >= self.retry_at and now - self.fetched_ts >= REFRESH_SECONDS:
                self._refresh(fetch)
            return {**self._status(time.time()), "list": self.rows[:limit]}

    def _refresh(self, fetch: Callable[[], list[dict[str, Any]]]) -> None:
        self.attempts += 1
        started = time.monotonic()
        try:
            rows = fetch()
            if not rows:
                raise ValueError("empty sector ranking")
        except (OSError, ValueError) as error:
            now = time.time()
            backoff = RETRY_SECONDS[min(self.failures, len(RETRY_SECONDS) - 1)]
            self.failures += 1
            self.retry_at = now + max(backoff, _retry_after(error, now))
            if isinstance(error, HTTPError):
                error.close()
            err = getattr(error, "reason", error)
            logger.warning(
                "sector_refresh type=%s result=failed error=%s http=%s elapsed_ms=%d "
                "attempts=%d successes=%d last_success=%s retry_in_seconds=%s",
                self.sector_type, type(err).__name__, getattr(error, "code", ""),
                (time.monotonic() - started) * 1000, self.attempts, self.successes,
                self._status(now)["fetched_at"], self.retry_at - now,
            )
        else:
            self.rows = rows
            self.fetched_ts = time.time()
            self.retry_at = 0.0
            self.failures = 0
            self.successes += 1
            logger.info(
                "sector_refresh type=%s result=ok elapsed_ms=%d attempts=%d successes=%d "
                "last_success=%s rows=%d",
                self.sector_type, (time.monotonic() - started) * 1000,
                self.attempts, self.successes, self._status(self.fetched_ts)["fetched_at"], len(rows),
            )
        self._save()
