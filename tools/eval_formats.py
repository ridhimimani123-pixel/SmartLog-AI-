#!/usr/bin/env python3
"""Evaluate an arbitrary log file through the production ingestion pipeline.

Usage
-----
    python -m tools.eval_formats --file PATH --label NAME

Every line goes through the same code path as an upload: the shared level
extractor and ``classify_lines_batch`` (the one implementation used by the API,
Web Import and uploads). The report prints:

* total lines and distinct templates,
* share per category and per severity,
* share of ``Unknown Anomaly``,
* average confidence,
* share of high-confidence lines (>= 0.7 on the 0-1 scale, i.e. >= 70),
* share of lines whose severity disagrees with their declared level
  (INFO/DEBUG as Medium or higher, ERROR as Low).

The first 50 predictions are written to ``tools/eval_out/NAME_sample.csv``.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

#: Confidence in this codebase is 0-100; the report speaks the 0-1 scale.
HIGH_CONFIDENCE = 70.0
SAMPLE_ROWS = 50
OUTPUT_DIR = PROJECT_ROOT / "tools" / "eval_out"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Classify a log file with the production pipeline and print format statistics."
    )
    parser.add_argument("--file", required=True, type=Path, help="Path to the log file")
    parser.add_argument("--label", required=True, type=str, help="Short name for this file")
    return parser.parse_args(argv)


def _share(count: int, total: int) -> str:
    return f"{(100.0 * count / total):6.2f}%" if total else "  0.00%"


def _print_counter(title: str, counts: Counter[str], total: int) -> None:
    print(f"\n{title}")
    print(f"  {'name':<20}{'count':>8}{'share':>10}")
    for name, count in sorted(counts.items(), key=lambda item: (-item[1], str(item[0]))):
        print(f"  {name:<20}{count:>8}{_share(count, total):>10}")


def _severity_disagrees(level: str | None, severity: str | None) -> bool:
    """True when a routine level is reported as an incident, or an error is benign."""
    if level is None or severity is None:
        return False
    if level in {"INFO", "DEBUG"} and severity in {"Medium", "High", "Critical"}:
        return True
    if level in {"ERROR", "CRITICAL"} and severity == "Low":
        return True
    return False


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    path = Path(args.file)
    if not path.exists():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        return 2

    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip()]
    if not lines:
        print(f"ERROR: no non-empty lines in {path}", file=sys.stderr)
        return 2

    # Imported lazily so ``--help`` stays instant and fails only when used.
    from app.ml.levels import extract_level
    from app.ml.registry import build_pipeline, load_artifacts
    from app.services.ingest import classify_lines_batch

    pipeline = build_pipeline(load_artifacts(), explain=False)
    levels = [extract_level(line) for line in lines]
    results, templates = classify_lines_batch(pipeline, lines, levels)

    categories: Counter[str] = Counter()
    severities: Counter[str] = Counter()
    confidences: list[float] = []
    high_confidence = 0
    disagreements = 0
    unknown = 0
    errors = 0

    for level, result in zip(levels, results):
        if result is None:
            # A classification failure is not a prediction. Counting it as
            # Unknown Anomaly would silently turn a broken run into plausible
            # statistics, so it is reported separately.
            errors += 1
            continue
        categories[result.category] += 1
        severities[result.severity] += 1
        confidences.append(float(result.confidence))
        if result.confidence >= HIGH_CONFIDENCE:
            high_confidence += 1
        if _severity_disagrees(level, result.severity):
            disagreements += 1
        if result.category == "unknown_anomaly":
            unknown += 1

    total = len(lines)
    average_confidence = sum(confidences) / len(confidences) if confidences else 0.0

    if errors == total:
        print(
            f"ERROR: classification failed for all {total} lines. The pipeline could not be "
            "run (check that the model artifacts and the embedding backend are available).",
            file=sys.stderr,
        )
        return 1

    print(f"File: {path}")
    print(f"Label: {args.label}")
    print(f"Total lines: {total}")
    print(f"Distinct templates: {templates}")
    if errors:
        print(f"Classification errors: {errors} ({_share(errors, total).strip()})")
    _print_counter("Categories", categories, total)
    _print_counter("Severities", severities, total)
    print(f"\nUnknown Anomaly: {unknown} ({_share(unknown, total).strip()})")
    print(f"Average confidence: {average_confidence:.2f}")
    print(
        f"High confidence (>=0.7): {high_confidence} "
        f"({_share(high_confidence, total).strip()})"
    )
    print(
        f"Severity disagrees with level: {disagreements} "
        f"({_share(disagreements, total).strip()})"
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe_label = "".join(char if char.isalnum() or char in {"-", "_"} else "_" for char in args.label)
    output = OUTPUT_DIR / f"{safe_label}_sample.csv"
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["line_no", "level", "category", "severity", "confidence", "band", "stage_used", "raw_text"]
        )
        for index, (line, level, result) in enumerate(zip(lines, levels, results), start=1):
            if index > SAMPLE_ROWS:
                break
            if result is None:
                writer.writerow([index, level or "", "", "", 0.0, "", "error", line])
                continue
            writer.writerow(
                [
                    index,
                    level or "",
                    result.category,
                    result.severity,
                    round(float(result.confidence), 2),
                    result.band,
                    result.stage_used,
                    line,
                ]
            )
    print(f"Sample written: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
