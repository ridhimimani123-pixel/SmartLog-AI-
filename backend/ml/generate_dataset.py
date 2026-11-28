"""Reproducible synthetic enterprise log dataset for SmartLog AI.

Design goals, in order:

1. **Realistic surface variety** — four systems, several services each, five
   logging formats, INFO/WARN/ERROR/CRITICAL skew, IDs/IPs/latencies everywhere.
2. **Genuinely hard** — categories overlap on purpose, ~2 % of training labels
   are noisy, and the test split uses *different phrasing* for the same
   semantics. We do not tune the data to hit the acceptance gates.
3. **Honest anomaly evaluation** — four unseen families are generated with
   vocabulary that appears nowhere in training and are written to their own
   file. Nothing here may leak them into training, calibration or thresholds.
4. **Byte-identical reruns** — one seeded ``random.Random``, sorted slots,
   fixed JSON serialisation.

Run:  python backend/ml/generate_dataset.py
"""

from __future__ import annotations

import json
import random
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import (  # noqa: E402
    CONFUSION_NEIGHBOURS,
    TRAINABLE_CATEGORIES,
    UNSEEN_FAMILIES,
    UNKNOWN_CATEGORY,
)
from app.ml.preprocess import preprocess  # noqa: E402
from app.ml.severity import derive_severity  # noqa: E402
from ml import config  # noqa: E402

SYSTEM_SERVICES: dict[str, tuple[str, ...]] = {
    "crm": ("crm-api", "crm-web", "contact-sync", "lead-router"),
    "hrms": ("hrms-api", "payroll-service", "attendance-sync", "leave-workflow"),
    "billing": ("billing-api", "payments-worker", "invoice-engine", "subscription-billing"),
    "cloud": ("edge-gateway", "auth-proxy", "storage-service", "metrics-collector"),
}

CATEGORY_LEVELS: dict[str, tuple[str, ...]] = {
    "database_error": ("ERROR", "ERROR", "CRITICAL", "WARN"),
    "api_failure": ("ERROR", "WARN", "ERROR", "CRITICAL"),
    "login_failure": ("WARN", "INFO", "ERROR", "WARN"),
    "payment_issue": ("ERROR", "CRITICAL", "WARN"),
    "security_alert": ("CRITICAL", "ERROR", "CRITICAL", "WARN"),
    "resource_usage": ("WARN", "ERROR", "CRITICAL"),
    "workflow_error": ("WARN", "ERROR", "INFO"),
    "user_action": ("INFO", "INFO", "INFO", "WARN"),
}

DISTRACTORS: dict[str, tuple[str, ...]] = {
    "database_error": (
        "the payment worker also reported a failed charge in the same batch",
        "upstream api calls were timing out at the same moment",
    ),
    "api_failure": (
        "a workflow step failed to progress around the same time",
        "disk usage warning was raised on the same node",
    ),
    "login_failure": (
        "an unauthorized access attempt was flagged nearby",
        "the user action export was recorded for the same account",
    ),
    "payment_issue": (
        "connection pool exhaustion was observed on the same host",
        "a database deadlock was reported minutes earlier",
    ),
    "security_alert": (
        "authentication failed for the same account shortly before",
        "a database query timeout was logged on the auth database",
    ),
    "resource_usage": (
        "the api gateway returned 503 under the same load",
        "database connection pool was saturated at the same time",
    ),
    "workflow_error": (
        "upstream api returned 502 during the step",
        "the user opened the workflow dashboard afterwards",
    ),
    "user_action": (
        "authentication failed once before the action",
        "a workflow approval timed out earlier in the day",
    ),
}

TABLES = ("orders", "invoices", "subscriptions", "employees", "candidates", "audit_events", "sessions")
PATHS = ("/api/v1/orders", "/api/v1/customers", "/api/v1/payslips", "/api/v1/invoices", "/api/v1/auth/token")
HOSTS = ("ip-10-0-14-22", "ip-10-0-22-91", "node-a3", "node-b7", "prod-app-04", "prod-app-11")
POP = ("fra1", "sin2", "iad3", "lhr1")


@dataclass(frozen=True)
class Core:
    """One semantic situation, rendered in two independent phrasings."""

    category: str
    system: str
    a: str
    b: str


#: 80 situations: 10 per trainable category. Phrasing A is train-only, phrasing B
#: is test-only, so a model that memorises surface form is punished honestly.
CORE_TABLE: tuple[Core, ...] = (
    # ------------------------------------------------------------ database_error
    Core("database_error", "billing",
         "connection pool exhausted after {ms}ms waiting for a free connection to {tbl}",
         "waiting for a usable handle on the {tbl} pool gave up after {ms}ms, every slot taken"),
    Core("database_error", "crm",
         "deadlock detected while updating {tbl}, transaction rolled back",
         "two writers collided on {tbl} and the transaction was aborted by a deadlock"),
    Core("database_error", "hrms",
         "query exceeded statement timeout of {ms}ms on {tbl}",
         "the {tbl} statement ran past its {ms}ms budget and was cancelled"),
    Core("database_error", "cloud",
         "replica lag on read replica reached {ms}ms",
         "the standby copy of {tbl} fell {ms}ms behind the primary"),
    Core("database_error", "billing",
         "ORA-{code}: unable to extend table {tbl} by {num} in tablespace users",
         "{tbl} could not grow further, Oracle raised ORA-{code} for the tablespace"),
    Core("database_error", "cloud",
         "index corruption detected on {tbl}, page checksum mismatch",
         "checksum failure inside the {tbl} index, page marked as damaged"),
    Core("database_error", "crm",
         "database host rejected new session, max_connections reached",
         "session refused by the {tbl} server because max_connections was reached"),
    Core("database_error", "hrms",
         "lock wait timeout exceeded on row in {tbl}",
         "a row lock in {tbl} was never released before the wait timeout"),
    Core("database_error", "billing",
         "vacuum process failed on {tbl}, bloat at {pct}%",
         "{tbl} maintenance task aborted with dead tuples at {pct}%"),
    Core("database_error", "cloud",
         "write ahead log flush stalled for {ms}ms",
         "the WAL fsync took {ms}ms and commit latency spiked"),
    # ---------------------------------------------------------------- api_failure
    Core("api_failure", "crm",
         "upstream service returned http 502 for {path}",
         "the call to {path} came back as bad gateway 502"),
    Core("api_failure", "billing",
         "connection refused when calling payments service at {host}",
         "{host} rejected the TCP connection, payments backend unreachable"),
    Core("api_failure", "cloud",
         "circuit breaker opened for auth-proxy after {num} consecutive failures",
         "{num} errors in a row tripped the breaker in front of auth-proxy"),
    Core("api_failure", "hrms",
         "request to {path} timed out after {ms}ms",
         "{path} did not answer within {ms}ms"),
    Core("api_failure", "crm",
         "response schema validation failed: field status missing",
         "the payload from lead-router did not match the contract, status was absent"),
    Core("api_failure", "cloud",
         "429 too many requests from storage-service, backing off",
         "storage-service rate limited the caller with 429, retry delayed"),
    Core("api_failure", "hrms",
         "tls handshake failed with attendance-sync",
         "handshake with attendance-sync could not complete, tls alert received"),
    Core("api_failure", "billing",
         "socket hang up while streaming response from invoice-engine",
         "invoice-engine closed the stream in the middle of the response"),
    Core("api_failure", "crm",
         "retry budget exhausted for {path} after {num} attempts",
         "gave up on {path} after {num} tries, no retry budget left"),
    Core("api_failure", "cloud",
         "deserialization error parsing metrics-collector response",
         "the reply from metrics-collector could not be deserialized"),
    # -------------------------------------------------------------- login_failure
    Core("login_failure", "crm",
         "invalid credentials supplied for {email}",
         "{email} presented credentials that were not valid"),
    Core("login_failure", "hrms",
         "mfa code expired for {email}",
         "the one time password for {email} is no longer valid"),
    Core("login_failure", "cloud",
         "session expired while the user was active",
         "the session for {email} lapsed mid activity"),
    Core("login_failure", "crm",
         "account locked by policy after repeated sign-in errors for {email}",
         "{email} is locked: too many rejected sign-in attempts by policy"),
    Core("login_failure", "cloud",
         "sso assertion expired for {email}",
         "the SSO assertion presented by {email} had already expired"),
    Core("login_failure", "hrms",
         "refresh token revoked for {email}",
         "{email} tried to use a refresh token that had been revoked"),
    Core("login_failure", "crm",
         "cannot sign in: user disabled",
         "sign-in was refused because the account is disabled"),
    Core("login_failure", "billing",
         "incorrect password for {email}",
         "the password given by {email} was incorrect"),
    Core("login_failure", "cloud",
         "totp verification failed for {email}",
         "the totp challenge for {email} did not verify"),
    Core("login_failure", "hrms",
         "login blocked by policy: untrusted device",
         "policy blocked the sign-in from an untrusted device"),
    # -------------------------------------------------------------- payment_issue
    Core("payment_issue", "billing",
         "card was declined by the issuer for order {num}",
         "the issuer declined the card on order {num}"),
    Core("payment_issue", "billing",
         "payment gateway timeout after {ms}ms on charge {num}",
         "charge {num} got no answer from the payment gateway within {ms}ms"),
    Core("payment_issue", "billing",
         "amount mismatch: captured {num} but invoice expected {pct}% more",
         "captured amount differed from the invoice by {pct}%"),
    Core("payment_issue", "billing",
         "refund failed for transaction {num}",
         "the refund on transaction {num} could not be processed"),
    Core("payment_issue", "billing",
         "duplicate payment detected for subscription {num}",
         "two charges landed on subscription {num}, a duplicate payment"),
    Core("payment_issue", "billing",
         "3ds challenge failed for card ending {num}",
         "the 3ds challenge on the card ending {num} was not completed"),
    Core("payment_issue", "billing",
         "settlement mismatch between processor report and ledger",
         "the processor report and the ledger did not reconcile at settlement"),
    Core("payment_issue", "billing",
         "invoice total does not match line items",
         "line items do not add up to the invoice total"),
    Core("payment_issue", "billing",
         "chargeback received for order {num}",
         "a chargeback was filed against order {num}"),
    Core("payment_issue", "billing",
         "currency not supported by processor for account {num}",
         "the processor does not support the currency used by account {num}"),
    # ------------------------------------------------------------- security_alert
    Core("security_alert", "cloud",
         "brute force attack detected from {ip} against the login endpoint",
         "repeated failed login attempts from {ip} indicate a brute force attempt"),
    Core("security_alert", "crm",
         "sql injection attempt in query parameter of {path}",
         "{path} received a payload containing a union select injection"),
    Core("security_alert", "cloud",
         "privilege escalation attempt by service account {num}",
         "service account {num} tried an elevation of privilege"),
    Core("security_alert", "cloud",
         "possible data exfiltration: unusual outbound transfer of {num}MB",
         "{num}MB left the network in an unusual outbound transfer"),
    Core("security_alert", "cloud",
         "token replay detected for api key ending {num}",
         "a revoked api key (ending {num}) was presented again, token reuse"),
    Core("security_alert", "cloud",
         "malware signature matched on host {host}",
         "host {host} matched a known malware signature"),
    Core("security_alert", "crm",
         "unauthorized access attempt on admin endpoint {path}",
         "an admin route {path} was hit without authorization"),
    Core("security_alert", "cloud",
         "suspicious binary executed by user {email}",
         "user {email} executed a binary flagged as suspicious"),
    Core("security_alert", "crm",
         "api key signature verification failed for request from {ip}",
         "the api key signature from {ip} did not verify"),
    Core("security_alert", "cloud",
         "path traversal attempt blocked on {path}",
         "a path traversal attempt against {path} was blocked"),
    # ------------------------------------------------------------- resource_usage
    Core("resource_usage", "cloud",
         "disk usage at {pct}% on {host}",
         "{host} reports its disk space at {pct}%"),
    Core("resource_usage", "cloud",
         "oom kill: process {num} killed due to memory pressure",
         "memory pressure forced an oom kill of process {num}"),
    Core("resource_usage", "cloud",
         "cpu usage at {pct}% for {ms}ms on {host}",
         "{host} sustained cpu throttling at {pct}% for {ms}ms"),
    Core("resource_usage", "hrms",
         "quota exceeded for storage bucket in payroll exports",
         "the payroll export bucket went past its quota"),
    Core("resource_usage", "crm",
         "thread pool saturated with {num} queued tasks",
         "{num} tasks are waiting because the thread pool is saturated"),
    Core("resource_usage", "cloud",
         "no space left on device /var/lib/docker",
         "/var/lib/docker ran out of space on the node"),
    Core("resource_usage", "cloud",
         "memory cgroup limit reached for container {num}",
         "container {num} hit its memory cgroup limit"),
    Core("resource_usage", "billing",
         "load average high on {host}: {num}",
         "{host} shows a load average of {num}, above the safe band"),
    Core("resource_usage", "hrms",
         "storage limit reached for attendance archive",
         "the attendance archive is at its storage limit"),
    Core("resource_usage", "cloud",
         "filesystem remounted read-only after io errors on {host}",
         "{host} remounted its filesystem read-only after io errors"),
    # ------------------------------------------------------------- workflow_error
    Core("workflow_error", "hrms",
         "illegal state transition attempted on leave request {num}",
         "leave request {num} was pushed through an invalid state transition"),
    Core("workflow_error", "crm",
         "workflow step failed for campaign approval {num}",
         "the approval step of campaign {num} failed inside the workflow"),
    Core("workflow_error", "billing",
         "job stuck in pending state for {ms}ms: invoice run {num}",
         "invoice run {num} sat in pending for {ms}ms, clearly stuck"),
    Core("workflow_error", "hrms",
         "approval timed out for payroll change request {num}",
         "the payroll change request {num} expired without an approval"),
    Core("workflow_error", "billing",
         "saga compensation triggered for subscription change {num}",
         "subscription change {num} rolled back through saga compensation"),
    Core("workflow_error", "crm",
         "prerequisite step not completed before contract generation",
         "contract generation started before its prerequisite task finished"),
    Core("workflow_error", "hrms",
         "batch did not progress for {ms}ms in attendance sync",
         "attendance sync stalled for {ms}ms without progress"),
    Core("workflow_error", "crm",
         "missing mandatory field owner in case {num}",
         "case {num} cannot proceed, the owner field is mandatory and empty"),
    Core("workflow_error", "billing",
         "escalation rule could not be evaluated for dunning case {num}",
         "dunning case {num} failed because the escalation rule could not be evaluated"),
    Core("workflow_error", "crm",
         "cannot move ticket {num} to closed while tasks remain open",
         "ticket {num} refused the move to closed with tasks still open"),
    # ---------------------------------------------------------------- user_action
    Core("user_action", "crm",
         "user viewed the quarterly pipeline report",
         "the quarterly pipeline report was opened by {email}"),
    Core("user_action", "billing",
         "user downloaded invoice {num}",
         "invoice {num} was exported by {email}"),
    Core("user_action", "crm",
         "user updated their profile address",
         "profile address changed by {email}"),
    Core("user_action", "hrms",
         "user changed notification preferences",
         "notification preferences were edited by {email}"),
    Core("user_action", "crm",
         "user created a new contact {num}",
         "{email} added contact {num}"),
    Core("user_action", "hrms",
         "user invited a new employee to the portal",
         "a new employee was invited to the portal by {email}"),
    Core("user_action", "crm",
         "user exported the dashboard to csv",
         "the dashboard was downloaded as csv by {email}"),
    Core("user_action", "hrms",
         "password was changed by user {email}",
         "{email} changed their own password"),
    Core("user_action", "cloud",
         "consent granted for analytics processing by {email}",
         "{email} granted consent for analytics processing"),
    Core("user_action", "hrms",
         "user printed payslip for period {num}",
         "the payslip for period {num} was printed by {email}"),
)

#: Four families whose vocabulary never appears in training. Expected verdict:
#: `unknown_anomaly` via abstention, not a forced known label.
UNSEEN_TEMPLATES: dict[str, tuple[str, ...]] = {
    "k8s_eviction_storm": (
        "pod {pod} evicted from node {host}: node pressure crossed the eviction threshold",
        "kubelet on {host} marked {pod} for eviction, memory pressure is node wide",
        "scheduler could not place {pod}: no node has room after {num} evictions",
        "the descheduler moved {pod} twice within {num} minutes",
        "eviction storm in progress on {host}: {num} pods already gone",
        "pod disruption budget exhausted on {host}, {pod} terminated anyway",
    ),
    "sso_clock_skew": (
        "saml assertion not yet valid: clock skew of {num}s between the idp and the sp",
        "jwt nbf claim is {num}s in the future, rejecting the assertion",
        "kerberos ticket start time is ahead of the client clock by {num}s",
        "assertion validator refused the token, not_before is later than now",
        "identity provider and relying party clocks disagree by {num}s",
        "token freshness check failed: not yet valid, drift of {num}s",
    ),
    "cdn_cache_poisoning": (
        "edge cache served an object with an unexpected vary header at pop {pop}",
        "cache key collision observed at pop {pop}, wrong body returned",
        "poisoned cache entry served for {num} requests before purge at {pop}",
        "shared cache at {pop} stored a response containing another tenant reference",
        "cache purge storm at {pop}: {num} objects invalidated in {ms}ms",
        "origin shield at {pop} returned a stale poisoned object",
    ),
    "cron_drift": (
        "scheduled batch drifted {num}s behind its slot, backlog growing",
        "cron expression evaluated in the wrong timezone, run started {num}s late",
        "scheduler backlog grew to {num} pending triggers",
        "timer wheel fired {num} tasks at once after a clock jump",
        "recurring trigger missed {num} windows and is now catching up",
        "periodic runner detected drift of {num}s against wall clock",
    ),
}


# --------------------------------------------------------------------------- utils
def _slots(rng: random.Random, service: str, system: str) -> dict[str, str]:
    return {
        "svc": service,
        "system": system,
        "tbl": rng.choice(TABLES),
        "path": rng.choice(PATHS),
        "host": rng.choice(HOSTS),
        "ip": f"{rng.randint(11, 223)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}",
        "ms": str(rng.choice((120, 250, 480, 900, 1500, 2400, 5000, 12000))),
        "num": str(rng.randint(2, 99999)),
        "pct": str(rng.choice((82, 88, 91, 94, 97, 99))),
        "code": str(rng.randint(16000, 49999)),
        "email": f"{rng.choice(('asha', 'rahul', 'meera', 'vikram', 'sneha', 'arjun', 'priya'))}"
        f"{rng.randint(1, 99)}@smartlog.ai",
        "pod": f"{rng.choice(('api', 'worker', 'edge'))}-{rng.choice(('a', 'b', 'c'))}"
        f"{rng.randint(10, 99)}-{rng.choice(('x7k', 'q2m', 'z9p'))}",
        "pop": rng.choice(POP),
    }


def _apply_typo(rng: random.Random, text: str) -> str:
    """One realistic surface error, so exact-match rules cannot carry the demo."""
    words = text.split()
    if not words:
        return text
    idx = rng.randrange(len(words))
    word = words[idx]
    kind = rng.choice(("swap", "drop", "double", "case", "space"))
    if kind == "swap" and len(word) > 3:
        pos = rng.randrange(len(word) - 1)
        word = word[:pos] + word[pos + 1] + word[pos] + word[pos + 2 :]
    elif kind == "drop" and len(word) > 4:
        pos = rng.randrange(len(word))
        word = word[:pos] + word[pos + 1 :]
    elif kind == "double" and len(word) > 2:
        pos = rng.randrange(len(word))
        word = word[:pos] + word[pos] + word[pos:]
    elif kind == "case":
        word = word.upper() if rng.random() < 0.5 else word.capitalize()
    else:
        words.insert(idx, "")
    words[idx] = word
    return " ".join(words)


def _format_line(
    rng: random.Random,
    *,
    ts: str,
    level: str,
    system: str,
    service: str,
    host: str,
    message: str,
) -> str:
    """Render one of five logging shapes, all of which preprocessing must survive."""
    roll = rng.random()
    if roll < 0.52:
        return f"{ts} [{level}] {service} ({host}) {message}"
    if roll < 0.70:
        return f'{{"ts":"{ts}","level":"{level}","system":"{system}","service":"{service}","host":"{host}","msg":"{message}"}}'
    if roll < 0.84:
        return f"{ts} level={level} svc={service} host={host} msg=\"{message}\""
    if roll < 0.93:
        return f"{ts} {host} {service}[{rng.randint(200, 32000)}]: {level}: {message}"
    return f"{level} {service} - {message} (at {ts})"


def _noise_label(rng: random.Random, category: str) -> str:
    return rng.choice(CONFUSION_NEIGHBOURS[category])


def _render_pool(
    rng: random.Random,
    *,
    phrasing: str,
    per_category: int,
    split: str,
    start_id: int,
    base_ts: datetime,
    noisy: bool,
) -> list[dict]:
    records: list[dict] = []
    next_id = start_id
    for category in TRAINABLE_CATEGORIES:
        cores = [c for c in CORE_TABLE if c.category == category]
        for i in range(per_category):
            core_index = i % len(cores)
            core = cores[core_index]
            service = rng.choice(SYSTEM_SERVICES[core.system])
            slots = _slots(rng, service, core.system)
            template = core.a if phrasing == "A" else core.b
            message = template.format(**slots)

            ambiguous = rng.random() < config.AMBIGUITY_RATE
            if ambiguous:
                message = f"{message}; {rng.choice(DISTRACTORS[category])}"

            if rng.random() < config.TYPO_RATE:
                message = _apply_typo(rng, message)
            if rng.random() < config.TRUNCATION_RATE:
                message = message[: max(24, int(len(message) * 0.7))]

            level = rng.choice(CATEGORY_LEVELS[category])
            ts = base_ts + timedelta(seconds=rng.randint(0, 14 * 24 * 3600))
            ts_str = ts.strftime("%Y-%m-%dT%H:%M:%S")
            line = _format_line(
                rng, ts=ts_str, level=level, system=core.system,
                service=service, host=slots["host"], message=message,
            )

            label = category
            is_noisy = False
            if noisy and rng.random() < config.LABEL_NOISE_RATE:
                label = _noise_label(rng, category)
                is_noisy = True

            severity, _ = derive_severity(level, label, preprocess(line).normalized)
            records.append(
                {
                    "id": f"LOG-{next_id:06d}",
                    "ts": ts_str,
                    "system": core.system,
                    "service": service,
                    "host": slots["host"],
                    "level": level,
                    "raw_text": line,
                    "category": label,
                    "true_category": category,
                    "severity": severity,
                    "split": split,
                    "phrasing": phrasing,
                    "ambiguous": ambiguous,
                    "noisy_label": is_noisy,
                    "template_id": f"{category}:{core_index:02d}",
                    "label_source": "synthetic",
                }
            )
            next_id += 1
    return records


def _render_unseen(rng: random.Random, start_id: int, base_ts: datetime) -> list[dict]:
    records: list[dict] = []
    next_id = start_id
    per_family = config.N_PER_UNSEEN_FAMILY
    for family in UNSEEN_FAMILIES:
        templates = UNSEEN_TEMPLATES[family]
        system = "cloud" if family != "sso_clock_skew" else "crm"
        for i in range(per_family):
            template_index = i % len(templates)
            service = rng.choice(SYSTEM_SERVICES[system])
            slots = _slots(rng, service, system)
            message = templates[template_index].format(**slots)
            if rng.random() < config.TYPO_RATE:
                message = _apply_typo(rng, message)
            level = rng.choice(("WARN", "ERROR", "ERROR", "CRITICAL"))
            ts = base_ts + timedelta(seconds=rng.randint(0, 14 * 24 * 3600))
            ts_str = ts.strftime("%Y-%m-%dT%H:%M:%S")
            line = _format_line(
                rng, ts=ts_str, level=level, system=system,
                service=service, host=slots["host"], message=message,
            )
            severity, _ = derive_severity(level, UNKNOWN_CATEGORY, preprocess(line).normalized)
            records.append(
                {
                    "id": f"LOG-{next_id:06d}",
                    "ts": ts_str,
                    "system": system,
                    "service": service,
                    "host": slots["host"],
                    "level": level,
                    "raw_text": line,
                    # Ground truth for evaluation only: the model must reach this
                    # label by abstaining, never by learning it.
                    "category": UNKNOWN_CATEGORY,
                    "true_category": UNKNOWN_CATEGORY,
                    "severity": severity,
                    "split": "unseen",
                    "phrasing": "B",
                    "ambiguous": False,
                    "noisy_label": False,
                    "template_id": f"unseen:{family}:{template_index:02d}",
                    "family": family,
                    "label_source": "synthetic_unseen",
                }
            )
            next_id += 1
    return records


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for record in records:
            fh.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")


def _stats(train_pool: list[dict], test: list[dict], unseen: list[dict]) -> dict:
    def counts(rows: list[dict], key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in rows:
            out[str(row[key])] = out.get(str(row[key]), 0) + 1
        return dict(sorted(out.items()))

    return {
        "seed": config.SEED,
        "total": len(train_pool) + len(test) + len(unseen),
        "counts": {
            "train_pool": len(train_pool),
            "test": len(test),
            "unseen": len(unseen),
        },
        "category_counts": {
            "train_pool": counts(train_pool, "category"),
            "test": counts(test, "category"),
            "unseen_true": counts(unseen, "family"),
        },
        "level_counts": counts(train_pool + test + unseen, "level"),
        "system_counts": counts(train_pool + test + unseen, "system"),
        "label_noise": {
            "rows": sum(1 for r in train_pool if r["noisy_label"]),
            "rate": round(sum(1 for r in train_pool if r["noisy_label"]) / max(1, len(train_pool)), 4),
            "target_rate": config.LABEL_NOISE_RATE,
        },
        "ambiguity": {
            "rows": sum(1 for r in train_pool + test if r["ambiguous"]),
            "rate": round(sum(1 for r in train_pool + test if r["ambiguous"]) / max(1, len(train_pool) + len(test)), 4),
        },
        "phrasing": {"train_pool": "A", "test": "B"},
        "unseen_families": list(UNSEEN_FAMILIES),
        "leakage_guard": "unseen.jsonl is never read by train.py for fitting or thresholds",
    }


def main() -> None:
    config.ensure_dirs()
    rng = random.Random(config.SEED)
    base_ts = datetime(2026, 11, 4, 0, 0, 0)

    train_pool = _render_pool(
        rng,
        phrasing="A",
        per_category=config.N_TRAIN_POOL // len(TRAINABLE_CATEGORIES),
        split="train_pool",
        start_id=1,
        base_ts=base_ts,
        noisy=True,
    )
    test = _render_pool(
        rng,
        phrasing="B",
        per_category=config.N_TEST // len(TRAINABLE_CATEGORIES),
        split="test",
        start_id=len(train_pool) + 1,
        base_ts=base_ts,
        noisy=False,
    )
    unseen = _render_unseen(rng, start_id=len(train_pool) + len(test) + 1, base_ts=base_ts)

    _write_jsonl(config.TRAIN_POOL_FILE, train_pool)
    _write_jsonl(config.TEST_FILE, test)
    _write_jsonl(config.UNSEEN_FILE, unseen)
    _write_jsonl(config.ALL_FILE, train_pool + test + unseen)

    stats = _stats(train_pool, test, unseen)
    config.STATS_FILE.write_text(json.dumps(stats, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(json.dumps(stats, indent=2, sort_keys=True))
    print(f"\nWrote {stats['total']} logs to {config.SYNTHETIC_DIR}")


if __name__ == "__main__":
    main()
