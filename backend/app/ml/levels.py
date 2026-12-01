"""Level extraction shared by every ingestion route.

A log line carries its severity in many dialects: ``ERROR``, ``err``, ``[E]``,
``syslog <3>``, Apache's ``[error]``, and so on. ``extract_level`` normalises any
of them to one of :data:`LEVELS`, or returns ``None`` when the line carries no
level at all.

``None`` is a real answer: it must never be replaced with ``INFO``. The pipeline
uses the difference between "the line says INFO" and "the line says nothing" to
decide between the ``Normal`` category and ``Unknown Anomaly``.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = ["LEVELS", "LEVEL_ALIASES", "extract_level", "normalise_level"]

#: The only levels stored in the database. ``DEBUG`` is included because a line
#: that says DEBUG is not the same as a line that says nothing.
LEVELS: Final[tuple[str, ...]] = ("DEBUG", "INFO", "WARN", "ERROR", "CRITICAL")

LEVEL_ALIASES: Final[dict[str, str]] = {
    "DEBUG": "DEBUG",
    "TRACE": "DEBUG",
    "D": "DEBUG",
    "INFO": "INFO",
    "INFORMATION": "INFO",
    "NOTICE": "INFO",
    "I": "INFO",
    "WARN": "WARN",
    "WARNING": "WARN",
    "W": "WARN",
    "ERROR": "ERROR",
    "ERR": "ERROR",
    "E": "ERROR",
    "SEVERE": "ERROR",
    "CRIT": "CRITICAL",
    "CRITICAL": "CRITICAL",
    "FATAL": "CRITICAL",
    "ALERT": "CRITICAL",
    "EMERG": "CRITICAL",
    "EMERGENCY": "CRITICAL",
}

# Longest first so ``ERROR`` wins over ``ERR`` at the same position.
_WORD_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(CRITICAL|CRIT|EMERGENCY|EMERG|WARNING|NOTICE|SEVERE|FATAL|ALERT|"
    r"ERROR|ERR|WARN|DEBUG|TRACE|INFO)\b",
    re.IGNORECASE,
)

#: Syslog PRI, e.g. ``<34>`` (facility 4, severity 2) or ``<3>``.
_PRI_RE: Final[re.Pattern[str]] = re.compile(r"^\s*<(\d{1,3})>")

#: Bracket/field forms for the one-letter dialects: ``[E]``, ``(W)``, ``E:``,
#: ``|I|``. Deliberately conservative: a bare ``I`` in prose is not a level.
_SINGLE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:[\[\(\{<|]\s*([EWID])\s*[\]\)\}>|]|\b([EWID])\s*[:=]\s)",
)

#: A single-letter level assigned to a field: ``level=W``, ``severity: E``.
_ASSIGN_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:level|loglevel|severity)\s*[=:]\s*([EWID])\b", re.IGNORECASE
)

#: A level word at the very start, optionally behind a PRI: ``E 10:00:00 ...``.
_LEADING_SINGLE_RE: Final[re.Pattern[str]] = re.compile(r"^\s*(?:<\d{1,3}>\s*)?([EWD])\s")

#: Android logcat: ``MM-DD HH:MM:SS.mmm PID TID L Tag: msg``. The level is the
#: single letter that follows the timestamp, PID and TID, so it is anchored to
#: that exact position; a lone letter anywhere else in a line is never a level.
_LOGCAT_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+\s+\d+\s+\d+\s+([VDIWEAF])\s"
)
_LOGCAT_LEVELS: Final[dict[str, str]] = {
    "V": "DEBUG",
    "D": "DEBUG",
    "I": "INFO",
    "W": "WARN",
    "E": "ERROR",
    "F": "CRITICAL",
    "A": "CRITICAL",
}

#: PRI number -> normalised level (``n % 8``; the facility is the quotient).
_PRI_LEVELS: Final[dict[int, str]] = {
    0: "CRITICAL",
    1: "CRITICAL",
    2: "CRITICAL",
    3: "ERROR",
    4: "WARN",
    5: "INFO",
    6: "INFO",
    7: "DEBUG",
}


def normalise_level(value: str | None) -> str | None:
    """Return the canonical level for ``value``, or ``None`` when unknown."""
    if not value:
        return None
    return LEVEL_ALIASES.get(str(value).strip().upper())


def extract_level(text: str | None) -> str | None:
    """Detect the level a log line declares, or ``None`` when it declares none.

    Detection order: syslog PRI, then a named level word, then the conservative
    single-letter forms. A line without a level returns ``None``; callers must
    not substitute ``INFO``.
    """
    if not text:
        return None

    pri = _PRI_RE.match(text)
    if pri is not None:
        priority = int(pri.group(1)) % 8
        return _PRI_LEVELS.get(priority)

    logcat = _LOGCAT_RE.match(text)
    if logcat is not None:
        return _LOGCAT_LEVELS.get(logcat.group(1).upper())

    match = _WORD_RE.search(text)
    if match is not None:
        return LEVEL_ALIASES.get(match.group(1).upper())

    assigned = _ASSIGN_RE.search(text)
    if assigned is not None:
        return LEVEL_ALIASES.get(assigned.group(1).upper())

    single = _SINGLE_RE.search(text)
    if single is not None:
        letter = (single.group(1) or single.group(2) or "").upper()
        return LEVEL_ALIASES.get(letter)

    leading = _LEADING_SINGLE_RE.match(text)
    if leading is not None:
        return LEVEL_ALIASES.get(leading.group(1).upper())

    return None
