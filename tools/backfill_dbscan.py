#!/usr/bin/env python3
"""Backfill stage 3 for predictions that were stored before batch DBSCAN existed.

The ingest path clusters a batch's abstained lines once per import (see
``app.services.ingest.classify_lines_batch``). Rows classified before that stage
existed still read ``stage_used = 'abstain'``; this tool runs the *same* DBSCAN
(same embedder, cosine metric, same ``dbscan_eps`` / ``dbscan_min_samples``
settings) over those rows so the stored stage matches a fresh import.

What it writes, for prediction ids DBSCAN puts in a cluster (label != -1) and
that are still ``abstain``:

* ``stage_used = 'dbscan'``
* ``cluster_label = <DBSCAN label>``

Category (Unknown Anomaly), severity, confidence and every other column are left
alone. Noise points (label -1) keep ``stage_used = 'abstain'``. Nothing is
invented, padded or randomly assigned.

Usage
-----
    python tools/backfill_dbscan.py --dry-run   # counts only, writes nothing
    python tools/backfill_dbscan.py             # apply the update
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select, update  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import DEFAULT_DB_PATH, get_settings  # noqa: E402
from app.db.base import apply_schema_updates, create_engine_for, session_factory  # noqa: E402
from app.db.models import Log, Prediction  # noqa: E402
from app.ml.registry import build_pipeline, load_artifacts  # noqa: E402
from app.services.ingest import cluster_abstained_vectors  # noqa: E402

#: SQLite caps bound parameters per statement; keep each UPDATE well below it.
UPDATE_CHUNK = 500


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Assign ingest-style DBSCAN clusters to existing abstained predictions."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the counts and write nothing",
    )
    return parser.parse_args(argv)


def resolve_database_url(configured: str) -> str:
    """Use the configured URL, falling back to the project DB when it is absent.

    A checkout can carry a ``.env`` written for another platform (for example a
    WSL ``/mnt/c/...`` path read from Windows), where the configured SQLite file
    does not exist. The fallback is printed, never silent, so the target is
    always visible in the output.
    """
    if not configured.startswith("sqlite:///"):
        return configured
    path = Path(configured.removeprefix("sqlite:///"))
    if path.exists() or not DEFAULT_DB_PATH.exists():
        return configured
    print(f"configured database not found: {path}")
    print(f"falling back to project database: {DEFAULT_DB_PATH}")
    return f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"


def stage_counts(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(Prediction.stage_used, func.count(Prediction.id))
        .group_by(Prediction.stage_used)
        .order_by(Prediction.stage_used)
    ).all()
    return {str(stage): int(count) for stage, count in rows}


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    database_url = resolve_database_url(settings.database_url)
    engine = create_engine_for(database_url)

    if not args.dry_run:
        # Older databases predate predictions.cluster_label; add it first so the
        # UPDATE below has somewhere to write the cluster id.
        apply_schema_updates(engine)

    db = session_factory(engine)()
    try:
        before = stage_counts(db)
        total_before = int(db.execute(select(func.count(Prediction.id))).scalar_one())
        print(f"database: {database_url}")
        print(f"total predictions: {total_before}")
        print(f"stage counts before: {before}")

        rows = db.execute(
            select(Prediction.id, Log.normalized_text)
            .join(Log, Prediction.log_id == Log.id)
            .where(Prediction.stage_used == "abstain")
            .order_by(Prediction.id)
        ).all()
        print(f"abstained rows: {len(rows)}")
        if not rows:
            print("nothing to backfill")
            return 0

        started = time.perf_counter()
        pipeline = build_pipeline(load_artifacts(), explain=False)
        vectors = pipeline.embedder.encode([text for _id, text in rows])
        embedder_name = getattr(pipeline.embedder, "model_name", "embedder")
        print(
            f"embedded {len(rows)} normalized texts with {embedder_name} "
            f"in {time.perf_counter() - started:.1f}s"
        )

        started = time.perf_counter()
        labels = cluster_abstained_vectors(
            vectors,
            eps=settings.dbscan_eps,
            min_samples=settings.dbscan_min_samples,
        )
        fit_seconds = time.perf_counter() - started
        sizes: dict[int, int] = {}
        for label in labels:
            sizes[label] = sizes.get(label, 0) + 1
        noise = sizes.get(-1, 0)
        clustered = len(labels) - noise
        cluster_ids = sorted(label for label in sizes if label != -1)
        print(
            f"DBSCAN(eps={settings.dbscan_eps:g}, min_samples={settings.dbscan_min_samples}, "
            f"metric=cosine): {len(cluster_ids)} clusters, {clustered} clustered rows, "
            f"{noise} noise rows in {fit_seconds:.2f}s"
        )
        if cluster_ids:
            print(f"cluster ids: {cluster_ids[0]}..{cluster_ids[-1]}")

        if args.dry_run:
            print(
                f"dry run: would set stage_used='dbscan' + cluster_label on {clustered} "
                f"rows; {noise} rows would stay 'abstain'; nothing written"
            )
            return 0

        ids_by_label: dict[int, list[int]] = {}
        for (prediction_id, _text), label in zip(rows, labels):
            if label == -1:
                continue
            ids_by_label.setdefault(label, []).append(int(prediction_id))

        updated = 0
        for label, ids in sorted(ids_by_label.items()):
            for start in range(0, len(ids), UPDATE_CHUNK):
                chunk = ids[start : start + UPDATE_CHUNK]
                result = db.execute(
                    update(Prediction)
                    .where(Prediction.id.in_(chunk), Prediction.stage_used == "abstain")
                    .values(stage_used="dbscan", cluster_label=label)
                    .execution_options(synchronize_session=False)
                )
                updated += int(result.rowcount or 0)
        db.commit()

        after = stage_counts(db)
        total_after = int(db.execute(select(func.count(Prediction.id))).scalar_one())
        print(f"updated rows: {updated} (stage_used 'abstain' -> 'dbscan')")
        print(f"rows left abstained (noise): {noise}")
        print(f"stage counts after: {after}")
        print(
            f"total predictions: {total_after} "
            f"(unchanged: {total_after == total_before})"
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
