"""Generic provenance fields parsed out of a log line.

Nothing here knows about a particular dataset: a service is whatever program
name the line declares (``sshd[123]:``, ``ftpd:``, ``app-api:``), and a system
name comes from the file or URL the logs arrived through.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlparse

__all__ = ["extract_service", "system_name_from_filename", "system_name_from_url"]

#: ``prog[pid]:``, ``prog(module)[pid]:``, ``prog:`` at a token boundary.
_PROGRAM_RE = re.compile(
    r"(?<![\w:/.\-])([A-Za-z][\w.@+-]{1,31})(?:\(\w+\))?(?:\[\d+\])?:\s"
)

#: Words that look like a ``word:`` prefix but are field names, levels or URL
#: schemes rather than a program that produced the line.
_NOT_A_PROGRAM = frozenset(
    {
        "alert",
        "and",
        "at",
        "by",
        "client",
        "code",
        "critical",
        "crit",
        "debug",
        "emerg",
        "emergency",
        "err",
        "error",
        "fatal",
        "file",
        "for",
        "from",
        "host",
        "http",
        "https",
        "if",
        "in",
        "info",
        "level",
        "message",
        "msg",
        "notice",
        "note",
        "on",
        "or",
        "server",
        "service",
        "severity",
        "source",
        "status",
        "system",
        "time",
        "timestamp",
        "to",
        "trace",
        "ts",
        "user",
        "warn",
        "warning",
        "when",
        "with",
    }
)

#: Android logcat: ``MM-DD HH:MM:SS.mmm PID TID L Tag: msg``. The tag before the
#: colon is the program name, exactly like ``prog:`` in the other dialects.
_LOGCAT_RE = re.compile(r"^\s*\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+\s+\d+\s+\d+\s+[VDIWEAF]\s+([^\s:]+):")

#: ``foo (4).log`` -> ``foo``; the suffix is a browser duplicate marker, not a name.
_DUPLICATE_SUFFIX_RE = re.compile(r"\s*\(\d+\)\s*$")


def extract_service(text: str | None) -> str | None:
    """Return the program name the line declares, or ``None`` when it has none.

    ``Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure``
    yields ``sshd``; a line with only a message yields ``None`` so the caller can
    fall back to the system name.
    """
    if not text:
        return None
    logcat = _LOGCAT_RE.match(text)
    if logcat is not None:
        return logcat.group(1)
    for match in _PROGRAM_RE.finditer(text):
        name = match.group(1)
        if name.lower() in _NOT_A_PROGRAM:
            continue
        if name.upper() in {"DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"}:
            continue
        return name
    return None


def system_name_from_filename(filename: str | None) -> str:
    """``Linux_2k.log`` -> ``Linux_2k``; ``report (4).txt`` -> ``report``."""
    raw = (filename or "").strip()
    name = Path(raw.replace("\\", "/")).name
    stem = Path(name).stem or name
    stem = _DUPLICATE_SUFFIX_RE.sub("", stem).strip()
    return (stem or name or "upload")[:60]


def system_name_from_url(url: str | None) -> str:
    """Use the URL path's file name, not the host: ``/logs/Linux_2k.log`` -> ``Linux_2k``."""
    parsed = urlparse((url or "").strip())
    stem = Path(unquote(parsed.path or "")).stem
    if not stem or stem in {".", "/", "\\"}:
        stem = parsed.hostname or "web-import"
    return stem[:60]
