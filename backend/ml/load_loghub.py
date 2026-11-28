"""Import real LogHub logs dropped in ``data/raw/`` into the shared schema.

Labels are *weak*: a category is taken from a Stage 1 rule when one fires, and
the row is marked ``label_source = "weak"`` so evaluation can exclude it. This
lets the 4-system demo show real-world log shapes without pretending we have
ground truth for them.

Supported inputs: ``.log``, ``.txt``, ``.csv`` (first column or a ``message`` /
``content`` header). Every non-empty line becomes one record.

Run:  python -m backend.ml.load_loghub
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import UNKNOWN_CATEGORY  # noqa: E402
from app.ml.preprocess import preprocess  # noqa: E402
from app.ml.rules import match_rule  # noqa: E402
from app.ml.severity import derive_severity  # noqa: E402
from ml import config  # noqa: E402

SUPPORTED_SUFFIXES = {".log", ".txt", ".csv"}
MESSAGE_HEADERS = ("message", "content", "log", "text", "line")


def _lines_from_csv(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = [name.lower() for name in (reader.fieldnames or [])]
        column = next((name for name in MESSAGE_HEADERS if name in fieldnames), None)
        if column is None:
            handle.seek(0)
        lines: list[str] = []
        for row in reader:
            if column is not None:
                value = row.get(column) or ""
            else:
                value = next(iter(row.values()), "")
            if value and value.strip():
                lines.append(value.strip())
        return lines


def read_lines(path: Path) -> list[str]:
    if path.suffix.lower() == ".csv":
        try:
            return _lines_from_csv(path)
        except (csv.Error, StopIteration):
            pass
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if line.strip()
    ]


def to_record(line: str, index: int, source: str) -> dict:
    rule = match_rule(line)
    category = rule.category if rule is not None else UNKNOWN_CATEGORY
    normalized = preprocess(line).normalized
    severity, _ = derive_severity("ERROR", category, normalized)
    return {
        "id": f"LOGHUB-{index:06d}",
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "system": source,
        "service": source,
        "host": "loghub",
        "level": rule.severity if rule is not None else "ERROR",
        "raw_text": line,
        "category": category,
        "true_category": category,
        "severity": severity,
        "split": "loghub",
        "phrasing": "real",
        "ambiguous": False,
        "noisy_label": False,
        "label_source": "weak",
        "rule_id": rule.rule_id if rule is not None else None,
    }


def main() -> None:
    config.ensure_dirs()
    inputs = sorted(
        path
        for path in config.RAW_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )
    if not inputs:
        print(f"no .log/.txt/.csv files found in {config.RAW_DIR}; nothing to import")
        return

    records: list[dict] = []
    for path in inputs:
        lines = read_lines(path)
        for line in lines:
            records.append(to_record(line, len(records) + 1, path.stem.lower()))
        print(f"{path.name}: {len(lines)} lines")

    out = config.SYNTHETIC_DIR / "loghub_weak.jsonl"
    with out.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")

    labelled = sum(1 for r in records if r["category"] != UNKNOWN_CATEGORY)
    print(f"\nwrote {len(records)} weak-labelled logs to {out} ({labelled} rule-labelled)")


if __name__ == "__main__":
    main()
