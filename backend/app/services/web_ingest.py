"""Safe fetch + log-line extraction for the Web Import feature (Phase 7a).

Nothing in here touches the classifier, thresholds or artifacts: it only turns a
public URL into a list of candidate log lines. The caller feeds those lines
through ``HybridPipeline.classify`` exactly like the upload route does.

Safety model (documented in docs/01-ARCHITECTURE.md):

* ``http`` / ``https`` only, 10 s timeout, 1 MB response cap, 3 redirects.
* the host is resolved and every resolved address must be public; the check is
  repeated for every redirect hop.
* robots.txt is fetched through the same guarded client and parsed with
  ``urllib.robotparser``.
* only ``text/plain``, ``text/html`` and ``application/json`` are accepted.

The resolve-then-connect pattern is not DNS-rebinding proof; see the
limitations section of the architecture doc.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "SmartLogAI-WebImport/0.1 (+https://github.com/smartlog-ai; incident triage)"
MAX_BYTES = 1_048_576
TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 3
MAX_LINES = 500
ALLOWED_CONTENT_TYPES = ("text/plain", "text/html", "application/json")

# Belt and braces on top of the ipaddress properties: these networks are never
# a legitimate target for a public log page, including cloud metadata.
BLOCKED_NETWORKS = tuple(
    ipaddress.ip_network(item)
    for item in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/128",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
)

TIMESTAMP_RE = re.compile(
    r"(?:\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})"
    r"|(?:\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\b)"
    r"|(?:\[\d{2}/\w{3}/\d{4}[: ]\d{2}:\d{2}:\d{2})"
)
LEVEL_RE = re.compile(
    r"\b(?:TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|CRITICAL|FATAL|SEVERE|ALERT|EMERG(?:ENCY)?)\b",
    re.IGNORECASE,
)
LOG_WORD_RE = re.compile(
    r"\b(?:error|exception|traceback|failed|failure|timeout|timed out|refused|denied|"
    r"unavailable|panic|fatal|warning|deadlock|stack\s*trace|out\s*of\s*memory|oom|"
    r"segfault|crash|retry(?:ing)?|rate\s*limit)\b"
    r"|(?:http\s*[45]\d\d)"
    r"|(?:status[\s:=]+[45]\d\d)",
    re.IGNORECASE,
)

JSON_MESSAGE_KEYS = ("message", "msg", "log", "text", "line", "error", "event", "body")
JSON_LIST_KEYS = ("logs", "data", "entries", "items", "results", "events")


class WebFetchError(Exception):
    """A user-facing fetch/extract failure with a specific HTTP status."""

    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class FetchedPage:
    requested_url: str
    url: str
    fetched_at: datetime
    content_type: str
    content: str
    robots_allowed: bool


def _make_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(TIMEOUT_SECONDS),
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )


def _is_blocked_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        return True
    return any(address in network for network in BLOCKED_NETWORKS if network.version == address.version)


def _blocked(host: str, address: str | None = None) -> WebFetchError:
    detail = f"{host} ({address})" if address else host
    return WebFetchError(
        "blocked_address",
        f"Blocked address: {detail} resolves to a local, private or link-local network. "
        "Only public URLs can be imported.",
        400,
    )


def assert_public_url(url: str) -> str:
    """Validate scheme and host, resolve DNS, and refuse non-public targets."""
    candidate = (url or "").strip()
    if not candidate:
        raise WebFetchError("invalid_url", "A URL is required.", 400)
    if len(candidate) > 2048:
        raise WebFetchError("invalid_url", "The URL is longer than 2048 characters.", 400)
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https"):
        raise WebFetchError("invalid_url", "Only http:// and https:// URLs are supported.", 400)
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        raise WebFetchError("invalid_url", "The URL has no hostname.", 400)
    if host == "localhost" or host.endswith(".localhost") or host == "localhost.localdomain":
        raise _blocked(host)

    try:
        if parsed.port is not None and not (0 < parsed.port < 65536):
            raise ValueError
    except ValueError:
        raise WebFetchError("invalid_url", "The URL has an invalid port.", 400) from None

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme.lower() == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise WebFetchError("dns_failure", f"Could not resolve the hostname {host}.", 400) from None
    if not infos:
        raise WebFetchError("dns_failure", f"Could not resolve the hostname {host}.", 400)

    for info in infos:
        raw_address = info[4][0]
        try:
            address = ipaddress.ip_address(raw_address.split("%")[0])
        except ValueError:
            raise WebFetchError("blocked_address", f"Blocked address: {host} returned an unparsable address.", 400) from None
        if _is_blocked_address(address):
            raise _blocked(host, str(address))
    return parsed.geturl()


def _robots_allowed(client: httpx.Client, url: str) -> bool:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        status, _content_type, body, _final_url = _request(client, robots_url)
    except WebFetchError:
        # Standard robots behaviour: an unreachable robots.txt means "allowed".
        return True
    if status >= 400:
        return True
    parser = RobotFileParser()
    parser.parse(body.splitlines())
    return parser.can_fetch(USER_AGENT, url)


def _request(client: httpx.Client, url: str) -> tuple[int, str, str, str]:
    """GET with manual redirects, re-validating every hop."""
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        assert_public_url(current)
        try:
            with client.stream("GET", current) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise WebFetchError(
                            "bad_redirect", "The remote server sent a redirect without a Location header.", 502
                        )
                    if hop >= MAX_REDIRECTS:
                        raise WebFetchError(
                            "too_many_redirects", f"Blocked: more than {MAX_REDIRECTS} redirects.", 400
                        )
                    current = urljoin(str(response.url), location)
                    continue

                content_type = (
                    response.headers.get("content-type", "").split(";")[0].strip().lower()
                )
                if content_type not in ALLOWED_CONTENT_TYPES:
                    raise WebFetchError(
                        "unsupported_content_type",
                        f"Unsupported content type: {content_type or 'unknown'}. "
                        "Only text/plain, text/html and application/json are accepted.",
                        415,
                    )

                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > MAX_BYTES:
                    raise WebFetchError(
                        "too_large",
                        f"The response is larger than the {MAX_BYTES // 1024} KB import limit.",
                        413,
                    )

                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise WebFetchError(
                            "too_large",
                            f"The response is larger than the {MAX_BYTES // 1024} KB import limit.",
                            413,
                        )
                    chunks.append(chunk)
                encoding = response.charset_encoding or "utf-8"
                try:
                    text = b"".join(chunks).decode(encoding, errors="replace")
                except LookupError:
                    text = b"".join(chunks).decode("utf-8", errors="replace")
                return response.status_code, content_type, text, str(response.url)
        except httpx.TimeoutException:
            raise WebFetchError(
                "timeout", f"The remote server did not respond within {int(TIMEOUT_SECONDS)} seconds.", 504
            ) from None
        except httpx.HTTPError as exc:
            raise WebFetchError("fetch_failed", f"Could not fetch the URL: {exc}", 502) from None
    raise WebFetchError("too_many_redirects", f"Blocked: more than {MAX_REDIRECTS} redirects.", 400)


def fetch_page(url: str) -> FetchedPage:
    """Fetch a public page, honouring robots.txt and every safety limit."""
    requested = (url or "").strip()
    assert_public_url(requested)
    with _make_client() as client:
        if not _robots_allowed(client, requested):
            raise WebFetchError(
                "robots_blocked",
                "Blocked by robots.txt: this page disallows automated fetching for the SmartLog AI "
                "importer's user agent.",
                403,
            )
        status, content_type, content, final_url = _request(client, requested)

    if status >= 400:
        raise WebFetchError("fetch_failed", f"The remote server returned HTTP {status}.", 502)
    return FetchedPage(
        requested_url=requested,
        url=final_url,
        fetched_at=datetime.now(timezone.utc).replace(microsecond=0),
        content_type=content_type,
        content=content,
        robots_allowed=True,
    )


# ------------------------------------------------------------------ extraction
def looks_like_log(line: str) -> bool:
    return bool(TIMESTAMP_RE.search(line) or LEVEL_RE.search(line) or LOG_WORD_RE.search(line))


def _clean(lines: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for raw in lines:
        line = " ".join(raw.replace("\u00a0", " ").split())
        if not line:
            continue
        if line in seen:
            continue
        seen.add(line)
        output.append(line)
        if len(output) >= MAX_LINES:
            break
    return output


def _json_lines(payload: Any) -> list[str]:
    def item_text(item: Any) -> str:
        if isinstance(item, str):
            return item
        if isinstance(item, dict):
            for key in JSON_MESSAGE_KEYS:
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    return value
            return json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        return json.dumps(item, ensure_ascii=False, separators=(",", ":"))

    if isinstance(payload, list):
        return [item_text(item) for item in payload]
    if isinstance(payload, dict):
        for key in JSON_LIST_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return [item_text(item) for item in value]
        return [item_text(payload)]
    return [str(payload)]


def _extract_html(content: str) -> list[str]:
    soup = BeautifulSoup(content, "html.parser")
    for tag in soup(["script", "style", "noscript", "template", "svg", "iframe"]):
        tag.decompose()

    pre_lines = [
        line
        for block in soup.find_all("pre")
        for line in block.get_text("\n").splitlines()
        if line.strip()
    ]
    if pre_lines:
        return pre_lines

    code_lines = [
        line
        for block in soup.find_all("code")
        for line in block.get_text("\n").splitlines()
        if line.strip() and looks_like_log(line)
    ]
    if code_lines:
        return code_lines

    visible = [
        line for line in soup.get_text("\n").splitlines() if line.strip() and looks_like_log(line)
    ]
    return visible


def extract_lines(content: str, content_type: str) -> list[str]:
    """Turn a fetched body into de-duplicated log lines (at most 500)."""
    if content_type == "text/html":
        candidates = _extract_html(content)
    elif content_type == "application/json":
        try:
            candidates = _json_lines(json.loads(content))
        except (json.JSONDecodeError, TypeError):
            candidates = content.splitlines()
    else:
        candidates = content.splitlines()

    lines = _clean(candidates)
    if not lines:
        raise WebFetchError(
            "no_log_lines",
            "No log lines were found on this page. Plain-text responses are read line by line; "
            "HTML pages must expose <pre>/<code> blocks or visible lines with timestamps, levels "
            "or error words.",
            422,
        )
    return lines


def fetch_and_extract(url: str) -> tuple[FetchedPage, list[str]]:
    page = fetch_page(url)
    return page, extract_lines(page.content, page.content_type)
