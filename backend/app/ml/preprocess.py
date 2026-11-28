"""Log preprocessing: mask volatile entities, normalize, tokenize.

Stage 0 of the hybrid pipeline. The masking step is what lets embeddings
generalise: two log lines that differ only by timestamp, UUID, host IP or a
latency number become identical, so the classifier learns the *failure mode*
instead of the identifier.

The mapping of what was masked is preserved (``masked``) so the UI can show the
raw -> normalized diff and the token explanation can point at real text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

__all__ = ["PreprocessedLog", "preprocess", "normalize_text", "MASK_DISPLAY"]


@dataclass(frozen=True)
class _Mask:
    name: str
    token: str
    pattern: re.Pattern[str]


# Order matters: timestamps before numbers, UUID before hex, IP before number.
_MASKS: Final[tuple[_Mask, ...]] = (
    _Mask(
        "timestamp",
        "__ts__",
        re.compile(
            r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?"
        ),
    ),
    _Mask(
        "timestamp",
        "__ts__",
        re.compile(r"[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}"),
    ),
    _Mask("time", "__time__", re.compile(r"\b\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?\b")),
    _Mask("url", "__url__", re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)),
    _Mask(
        "email",
        "__email__",
        re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]{2,}\b", re.IGNORECASE),
    ),
    _Mask(
        "uuid",
        "__uuid__",
        re.compile(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            re.IGNORECASE,
        ),
    ),
    _Mask(
        "ip",
        "__ip__",
        re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b"),
    ),
    _Mask("hex", "__hex__", re.compile(r"\b0x[0-9a-f]+\b|\b[0-9a-f]{16,}\b", re.IGNORECASE)),
    _Mask(
        "id",
        "__id__",
        re.compile(
            r"\b(?:req|request|txn|transaction|order|ord|user|usr|sess|session|trace|span|job|inc|ticket|msg|corr|invoice|invc|acct|account)"
            r"[-_:#]?[a-z0-9]{3,}\b",
            re.IGNORECASE,
        ),
    ),
    _Mask("number", "__num__", re.compile(r"\b\d+(?:\.\d+)?\b")),
)

#: Human-readable placeholders for the UI.
MASK_DISPLAY: Final[dict[str, str]] = {
    "__ts__": "<TIMESTAMP>",
    "__time__": "<TIME>",
    "__url__": "<URL>",
    "__email__": "<EMAIL>",
    "__uuid__": "<UUID>",
    "__ip__": "<IP>",
    "__hex__": "<HEX>",
    "__id__": "<ID>",
    "__num__": "<NUM>",
}

#: A leading level tag ("[ERROR]", "WARN -", "crit:") is noise for the classifier:
#: severity is decided separately, so it must not leak the answer into the text.
_LEVEL_PREFIX: Final[re.Pattern[str]] = re.compile(
    r"^\s*(?:\[|\()?(?:info|warn|warning|error|err|critical|crit|fatal|debug|trace)(?:\]|\))?\s*[-:|\]]?\s*",
    re.IGNORECASE,
)

_NON_WORD: Final[re.Pattern[str]] = re.compile(r"[^a-z0-9_]+")
_SPACES: Final[re.Pattern[str]] = re.compile(r"\s+")
_TOKEN_SPLIT: Final[re.Pattern[str]] = re.compile(r"\s+")


@dataclass(frozen=True)
class PreprocessedLog:
    """Result of Stage 0."""

    raw: str
    normalized: str
    tokens: tuple[str, ...]
    masked: dict[str, list[str]] = field(default_factory=dict)

    @property
    def token_count(self) -> int:
        return len(self.tokens)

    @property
    def display(self) -> str:
        """Normalized text with placeholders rendered for humans."""
        out = self.normalized
        for token, label in MASK_DISPLAY.items():
            out = out.replace(token, label)
        return out


def normalize_text(text: str) -> str:
    """Lowercase, strip a leading level tag, collapse punctuation and whitespace."""
    text = _LEVEL_PREFIX.sub("", text)
    text = text.lower()
    text = _NON_WORD.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    return text


def preprocess(raw: str) -> PreprocessedLog:
    """Run masking + normalization + tokenization on one raw log line."""
    if not isinstance(raw, str):
        raise TypeError(f"raw log must be a str, got {type(raw).__name__}")
    working = raw
    masked: dict[str, list[str]] = {}
    for mask in _MASKS:
        found = mask.pattern.findall(working)
        if not found:
            continue
        values = masked.setdefault(mask.name, [])
        for value in found:
            if value not in values:
                values.append(value)
        working = mask.pattern.sub(f" {mask.token} ", working)

    normalized = normalize_text(working)
    tokens = tuple(t for t in _TOKEN_SPLIT.split(normalized) if t)
    return PreprocessedLog(raw=raw, normalized=normalized, tokens=tokens, masked=masked)
