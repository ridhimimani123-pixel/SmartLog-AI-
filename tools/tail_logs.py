#!/usr/bin/env python3
"""``tools/tail_logs.py`` – follow a log file and POST new lines to ``/api/v1/ingest``.

Usage
-----
    python tools/tail_logs.py --file PATH --system NAME --url http://localhost:8000 \
        --api-key KEY [--from-start]

Flags
-----
--file PATH           Path to the log file to follow.
--system NAME         System key (created on first use if not already in DB).
--url BASE_URL        Base URL of the API (default http://localhost:8000).
--api-key KEY         X-API-Key value for authentication (required if INGEST_API_KEY
                      is not set in the environment).
--from-start          Start reading from the beginning of the file instead of the
                      current end.
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import List

import json


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Follow a log file and POST new lines to /api/v1/ingest"
    )
    parser.add_argument(
        "--file",
        required=True,
        type=Path,
        help="Path to the log file to follow",
    )
    parser.add_argument(
        "--system",
        required=True,
        type=str,
        help="System key (created on first use if not already in DB)",
    )
    parser.add_argument(
        "--url",
        default="http://localhost:8000",
        type=str,
        help="Base URL of the API (default: http://localhost:8000)",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        required=True,
        help="X-API-Key value for authentication (required if INGEST_API_KEY "
        "is not set in the environment)",
    )
    parser.add_argument(
        "--from-start",
        action="store_true",
        help="Start reading from the beginning of the file instead of the end",
    )
    return parser.parse_args(argv)


def post_batch(url: str, api_key: str, system: str, lines: List[str]) -> None:
    """POST a batch of lines to the /api/v1/ingest endpoint.

    Args:
        url: Base URL of the API.
        api_key: X-API-Key value for authentication.
        system: System key to associate with the logs.
        lines: List of log lines to send.
    """
    import http.client

    # Build the JSON body
    body = json.dumps(
        {"system": system, "lines": lines, "source": "watcher"}
    ).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "X-API-Key": api_key,
    }

    # Parse URL
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = "/api/v1/ingest"

    if parsed.scheme == "https":
        conn = http.client.HTTPSConnection(host, port)
    else:
        conn = http.client.HTTPConnection(host, port)

    try:
        conn.request("POST", path, body=body, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        reason = resp.reason
        data = resp.read().decode("utf-8")

        if status >= 400:
            print(f"ERROR {status} {reason}: {data}", file=sys.stderr)
        else:
            try:
                result = json.loads(data)
                print(f"sent {result.get('stored', 0)} / {result.get('received', 0)} lines")
            except json.JSONDecodeError:
                print(f"sent {status} response", file=sys.stderr)
    finally:
        conn.close()


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)

    file_path: Path = args.file
    if not file_path.exists():
        print(f"ERROR: file not found: {file_path}", file=sys.stderr)
        sys.exit(1)

    system = args.system
    base_url = args.url.rstrip("/")
    api_key = args.api_key

    # Determine read start position
    if args.from_start:
        start_pos = 0
        mode = "r"
    else:
        start_pos = file_path.stat().st_size
        mode = "rb"

    # Open file and seek to start position
    with open(file_path, mode) as f:
        if not args.from_start:
            f.seek(start_pos)

        batch: List[str] = []
        last_send = time.time()

        while True:
            line_bytes = f.readline()
            if not line_bytes:
                # No more data – wait and try again
                now = time.time()
                if now - last_send > 2.0:
                    # Still reading – just loop
                    last_send = now
                time.sleep(0.5)
                continue

            # Decode and strip
            if mode == "rb":
                line = line_bytes.decode("utf-8", errors="replace")
            else:
                line = line_bytes

            # Remove trailing newline(s)
            line = line.rstrip("\r\n")

            # Skip empty/whitespace-only lines (but count them for batching)
            if not line.strip():
                # Just ignore empty lines but still check batch timeout
                if batch:
                    if time.time() - last_send > 1.0:
                        post_batch(base_url, api_key, system, batch)
                        batch = []
                        last_send = time.time()
                continue

            batch.append(line)

            # Send batch every 1-2 seconds
            if time.time() - last_send >= 1.5:
                if batch:
                    post_batch(base_url, api_key, system, batch)
                    batch = []
                    last_send = time.time()

            # Small sleep to avoid busy-waiting
            time.sleep(0.1)


if __name__ == "__main__":
    main()
