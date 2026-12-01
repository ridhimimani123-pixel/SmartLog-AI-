"""Parse the timestamp a log line carries (syslog, Apache, ISO 8601).

Imported files are usually replayed long after the events they describe, so the
ingestion time is the wrong clock for incident windows. ``parse_log_timestamp``
returns a naive UTC datetime, or ``None`` when the line carries no usable stamp
(the caller then falls back to ingestion time).

Supported shapes:

* ISO 8601 — ``2026-11-27T10:00:04Z``, ``2026-11-27 10:00:04,123``, offsets
  (this also covers the OpenStack ``2017-05-16 00:00:01.000`` shape).
* Apache — ``[Sun Dec 04 04:47:44 2005]``.
* syslog — ``Jun 29 12:12:03`` (the year is inferred; see ``_infer_year``).
* Android logcat — ``03-17 16:14:03.294`` (the year is inferred, same as syslog).
* HDFS — ``081109 203615`` (``YYMMDD HHMMSS``; the year is ``2000 + YY``).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Final

__all__ = ["parse_log_timestamp"]

_MONTHS: Final[dict[str, int]] = {
    name: index
    for index, name in enumerate(
        ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
        start=1,
    )
}

_ISO_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?"
    r"(Z|[+-]\d{2}:?\d{2})?"
)
_APACHE_RE: Final[re.Pattern[str]] = re.compile(
    r"\[[A-Z][a-z]{2} ([A-Z][a-z]{2}) +(\d{1,2}) (\d{2}):(\d{2}):(\d{2}) (\d{4})\]"
)
_SYSLOG_RE: Final[re.Pattern[str]] = re.compile(
    r"\b([A-Z][a-z]{2}) +(\d{1,2}) (\d{2}):(\d{2}):(\d{2})\b"
)
#: HDFS names its logs ``YYMMDD HHMMSS`` at the start of every line.
_HDFS_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*(\d{2})(\d{2})(\d{2}) (\d{2})(\d{2})(\d{2})(?:[.,](\d{1,6}))?\b"
)
#: Android logcat starts every line with ``MM-DD HH:MM:SS.mmm`` and has no year.
_LOGCAT_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})\.(\d{1,6})\s"
)


def _naive_utc(year: int, month: int, day: int, hour: int, minute: int, second: int,
               micro: int = 0) -> datetime | None:
    try:
        return datetime(year, month, day, hour, minute, second, micro)
    except ValueError:
        return None


def _infer_year(month: int, day: int, hour: int, minute: int, second: int,
                now: datetime, micro: int = 0) -> datetime | None:
    """A timestamp without a year (syslog, logcat): use the current one unless
    that is in the future."""
    candidate = _naive_utc(now.year, month, day, hour, minute, second, micro)
    if candidate is None:
        return None
    if candidate - now > timedelta(days=1):
        candidate = _naive_utc(now.year - 1, month, day, hour, minute, second, micro)
    return candidate


def parse_log_timestamp(text: str, *, now: datetime | None = None) -> datetime | None:
    """Return the line's own UTC timestamp, or ``None`` if it has none."""
    if not text:
        return None
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)

    match = _ISO_RE.search(text)
    if match:
        year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
        fraction = match.group(7)
        micro = int(fraction.ljust(6, "0")) if fraction else 0
        parsed = _naive_utc(year, month, day, hour, minute, second, micro)
        if parsed is None:
            return None
        offset = match.group(8)
        if offset and offset != "Z":
            sign = 1 if offset[0] == "+" else -1
            digits = offset[1:].replace(":", "")
            delta = timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
            parsed = parsed - sign * delta
        return parsed

    match = _APACHE_RE.search(text)
    if match:
        month = _MONTHS.get(match.group(1))
        if month is None:
            return None
        return _naive_utc(
            int(match.group(6)),
            month,
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
        )

    match = _HDFS_RE.match(text)
    if match:
        year = 2000 + int(match.group(1))
        fraction = match.group(7)
        return _naive_utc(
            year,
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6)),
            int(fraction.ljust(6, "0")) if fraction else 0,
        )

    match = _LOGCAT_RE.match(text)
    if match:
        return _infer_year(
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            now,
            int(match.group(6).ljust(6, "0")),
        )

    match = _SYSLOG_RE.search(text)
    if match:
        month = _MONTHS.get(match.group(1))
        if month is None:
            return None
        return _infer_year(
            month,
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            now,
        )

    return None
