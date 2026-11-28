# SmartLog AI — Architecture (Phase 1)

**Intelligent Incident Classification using Hybrid AI for Enterprise Log Monitoring**
EL Project

Project root: `C:\Users\RIDHI MIMANI\Downloads\smartlog-ai-v2`
Status: Phase 2 — data generator + ML core implemented (see `docs/03-ROADMAP.md`).

---

## 0. Environment decisions (fixed unless you override)

| Item | Decision | Why |
| --- | --- | --- |
| OS / shell | Windows 11 + WSL2 Ubuntu | Windows Application Control intermittently blocks compiled `.pyd` files in the Windows venv (`WinError 4551`), so **all Python execution runs inside WSL**. Security settings are left untouched. |
| Python | 3.12.16 inside WSL | Linux wheels for torch / sentence-transformers install and load cleanly. |
| Python env | `~/smartlog-venv`, called as `~/smartlog-venv/bin/python` | `backend\.venv` is ignored (kept on disk, never used). |
| Project path | Windows: `C:\Users\RIDHI MIMANI\Downloads\smartlog-ai-v2` · WSL: `/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2` | Files stay on Windows; WSL executes them through `/mnt/c`. |
| Command form | `wsl -- bash -c "cd '<wsl-path>' && ~/smartlog-venv/bin/python <args>"` | Every Python / pytest / uvicorn command in the roadmap uses this form. |
| Install form | `wsl -- bash -c "~/.local/bin/uv pip install --python ~/smartlog-venv/bin/python <pkg>"` | uv is the installer inside WSL. |
| Node | 26.13.1 / npm 11.20 inside WSL via fnm (`~/.local/share/fnm/fnm exec --using=v26.13.1 <cmd>`) | Never the Windows npm — Application Control can break esbuild/rollup. Vite 6, React 19, TypeScript 5. |
| DB | SQLite (`backend/smartlog.db`), SQLAlchemy 2.0, WAL | Zero-install demo. `create_all` on boot; Alembic config kept optional. |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` (384-d, CPU) | ~90 MB, downloaded once during Phase 2 training, then offline. |
| Classifier | `LogisticRegression` over SBERT embeddings, wrapped in `CalibratedClassifierCV` | Fast, inspectable, calibratable. |
| Calibration | sigmoid *and* isotonic both trained with `cv=3`; the lower-ECE variant is kept and the reason recorded | 9 classes × 8k rows is thin for isotonic; we don't assume, we measure. |
| Reducer for scatter | PCA (default) with optional UMAP via `EMBEDDING_REDUCER=umap` | UMAP pulls numba; PCA has zero extra risk and is deterministic for the demo. |
| LLM | `MockProvider` default (offline, templated, deterministic seed); `LLM_PROVIDER=openai_compatible` + `LLM_API_KEY` to switch | Demo never depends on a paid API. |
| Realtime | `socketio.AsyncServer(async_mode="asgi")` wrapped in `socketio.ASGIApp`, mounted by FastAPI | Native async ASGI. CPU-bound SBERT/sklearn inference is pushed to a threadpool (`anyio.to_thread`) so the event loop never blocks. |
| Auth | JWT HS256, bcrypt via `bcrypt` package directly (not passlib) | passlib 1.7 breaks with bcrypt ≥4. |
| PDF | ReportLab, server-side | Vector output, no headless Chrome. |
| Rate limiting | `slowapi` (in-memory) | Simple, testable, no Redis. |

Deliberate exclusions: no Docker, no Postgres, no Celery/Redis, no cloud dependency. Background work is an in-process task manager with a `jobs` table so status survives page reloads.

---

## 1. System context

```mermaid
flowchart LR
  subgraph Client
    SPA["React SPA<br/>Vite + TS + Tailwind"]
    SW["socket.io-client"]
  end
  subgraph API["FastAPI (uvicorn)"]
    REST["REST /api/v1"]
    WS["Socket.IO namespaces"]
    SVC["Service layer"]
    PIPE["HybridPipeline"]
    SIM["Log simulator<br/>(async task)"]
  end
  subgraph Storage
    DB[("SQLite<br/>SQLAlchemy 2.0")]
    ART["/artifacts<br/>model · index · metrics"]
    DATA["/data<br/>synthetic + LogHub"]
  end
  subgraph AI
    LLM["LLMProvider<br/>Mock | OpenAI-compatible"]
    ML["scikit-learn<br/>+ sentence-transformers"]
  end
  SPA --> REST
  SW <--> WS
  REST --> SVC
  SVC --> PIPE
  PIPE --> ML
  PIPE --> ART
  PIPE --> LLM
  SIM --> SVC
  SVC --> DB
  SIM --> DB
  WS --- SVC
  ML -.train offline.-> ART
  DATA -.-> ML
```

### Request path invariant

Every ingestion route (`/logs/classify`, batch upload, simulator, demo mode) calls exactly one function:

```
HybridPipeline.classify(raw_text, ts, system, level) -> PipelineResult
```

That immutable result object is what gets persisted (`predictions`), rendered in the Playground, and consumed by correlation/alerts. **There is one classification implementation** — the UI, simulator and importer can never disagree.

Training is separate: `backend/ml/*` scripts write `/artifacts`; `backend/app/ml/*` only loads them. Retraining writes a new `model_runs` row + artifact directory and hot-swaps the in-process model, so "before vs after" is a real diff, not a mock.

---

## 2. Hybrid pipeline

```mermaid
flowchart TD
  A["Raw log line"] --> B["Stage 0 · Preprocess<br/>mask ts / IP / UUID / hex / numbers<br/>normalize, tokenize, keep token map"]
  B --> C["Stage 1 · Regex rules<br/>~45 high-precision patterns<br/>category + severity + rule_id"]
  C --> D["Stage 2 · SBERT + calibrated LR<br/>top-3 probs, p1, margin, entropy<br/>5-NN distance (OOD signal)"]
  D --> E["Stage 3 · DBSCAN<br/>cluster id / noise"]
  E --> F{"confidence band<br/>+ OOD risk"}
  F -->|"High ≥85"| G["Auto-handled"]
  F -->|"Medium 60-85"| H["Needs review"]
  F -->|"Low <60 or abstain"| I["Stage 4 · LLM few-shot<br/>or mock root-cause"]
  I --> J["unknown_anomaly<br/>or refined label"]
  G --> K["PipelineResult"]
  H --> K
  J --> K
```

Stages are **cumulative, not vetoes**. Stage 1 can settle the label; stage 2 always runs because its probability feeds confidence and the Model Performance page; stage 3 supplies the OOD/abstain signal; stage 4 fires only for Low/abstained logs. `stage_used` records who produced the final label, and `stage_trail` records every stage's verdict so the UI can show the reasoning.

### Stage decision table (frozen in this plan)

| Condition | Final category source | Band |
| --- | --- | --- |
| Rule fired **and** calibrated `p1 ≥ 0.55` for same category | Rule (rule + model agree) | from confidence |
| Rule fired, model disagrees, rule specificity `= high` | Rule wins, `needs_review` if `p1 < 0.55` | Medium max |
| No rule, `r ≤ 0.75` and `p1 ≥ 0.35` | Model argmax | High / Medium / Low from score |
| `r > 0.75` or `p1 < 0.35` | **abstain** | Low |
| Abstained **and** DBSCAN assigns a known cluster with ≥ 5 members and a user label | `unknown_anomaly`, `cluster_label` attached | Low |
| Abstained and Stage 4 returns a label with self-reported ≥ 0.7 | LLM label, `stage_used=llm`, flagged for review | Low |
| Abstained, all else fails | `unknown_anomaly` | Low |

---

## 3. Confidence score (flagship feature)

Inputs, all in `[0, 1]`:

| Symbol | Meaning | Source |
| --- | --- | --- |
| `p` | calibrated top-1 probability | `CalibratedClassifierCV` |
| `m` | margin `p1 − p2` | calibrated probs |
| `H` | Shannon entropy of the calibrated distribution ÷ `ln K` where `K = 8` trainable classes | calibrated probs |
| `r` | OOD risk | distance to training manifold |

OOD risk is scale-free:

```
d = mean cosine distance to the 5 nearest training embeddings
r = clip( (d − D50) / (D90 − D50), 0, 1 )
```

`D50`, `D90` are percentiles of `d` **on the training set**, stored in `artifacts/calibration.json`. A median training log has `r ≈ 0`; anything past the 90th percentile has `r ≈ 1`.

```
confidence = 100 · p^0.55 · (0.5 + 0.5·m)^0.20 · (1 − H)^0.15 · (1 − 0.9·r)^0.10
```

Why a closed-form blend rather than a stacked meta-learner: every factor is inspectable per log, so the UI can show *each term's contribution* — which is the entire point of "trustworthy AI". Weights and exponents live in `settings.confidence_weights`, exposed **read-only** on the Settings page; Phase 8 adds a 3-weight ablation table to `metrics.json`.

**Bands:** High `≥ 85` auto-handled · Medium `60 – 85` needs review · Low `< 60` escalated / human queue.
**Abstain (v2, revised):** `p < 0.35` **or** (`r > 0.75` **and** `p < 0.60`) ⇒ `unknown_anomaly`, `abstained = true`, band `Low`. OOD risk remains a penalty in the score and flags the log for review, but cannot veto a confident prediction. See the design revision log below for the v1 rule and why it changed.

`unknown_anomaly` is an **output-only** label: it has no training examples, so `K = 8` trainable classes drive the entropy term. Held-out families are excluded from training, calibration and every threshold fit.

**LLM-stage policy (never violated):** any label produced by Stage 4 is marked `llm_suggested = true`, `needs_review = true`, and its band is capped at `medium` — an LLM suggestion can never be auto-handled as High confidence.

**Calibration is reported twice:** ECE, Brier, NLL and the reliability bins are computed both for the *calibrated top-1 class probability* and for the *final blended confidence score* (target = was the prediction correct). Both live in `metrics.json`; the Model Performance page plots both curves so the blend's honesty is visible, not assumed.

### Severity

`severity = max(level_severity, category_floor, keyword_severity)` with escalation caps:

| Input | Mapping |
| --- | --- |
| Level | INFO→Low, WARN→Medium, ERROR→High, CRITICAL→Critical |
| Category floor | `security_alert`→High, `database_error`/`payment_issue`→High, `resource_usage`→Medium, `user_action`→Low |
| Keywords | `breach`, `unauthorized`, `compromised`, `ransomware`→Critical · `outage`, `down`, `timeout`, `disk full`, `5xx`, `deadlock`→High |
| Confidence guard | if final confidence < 60 and severity would be Critical, cap at High and mark `severity_unconfirmed = true` |

### Design revision log

**v1 (frozen before the first evaluation) — hard OOD veto.**
Abstain when `r > 0.75` **or** `p < 0.35`, with `D50`/`D90` taken from the 5-NN cosine distances of the training pool against itself.

**What v1 measured.** On the phrasing-B test split the gate abstained on 51.4 % of logs: accuracy 0.4665 and macro-F1 0.5981, while the same classifier without the gate scored 0.9175 / 0.9170. The percentile fit was biased by duplication — each generator template appears ~100 times in the pool, so the "normal" 5-NN distance was the distance between near-duplicates (D90 = 0.133) while a genuinely new phrasing sits at ~0.20. The veto therefore fired on surface novelty rather than on unseen failure modes.

**v2 (this revision) — template-held-out calibration and soft OOD.**

- `D50`/`D90` are fitted on the validation split using 5-NN distances to the pool with every neighbour sharing the same `template_id` removed. Only training-pool rows are read; the test split and the four unseen families are never used to fit or choose any threshold, `eps` or weight.
- Abstain when `p < 0.35` **or** (`r > 0.75` **and** `p < 0.60`). OOD stays in the confidence score as the `(1 − 0.9·r)^0.10` penalty, and high-risk answered logs are flagged `needs_review`.
- Calibration of the blended confidence is reported on answered (non-abstained) predictions only. Abstain rate, coverage, accuracy-on-answered, accuracy-with-abstain-as-wrong and a risk–coverage curve are reported separately; the v1 numbers are preserved in `metrics.json` under `v1_frozen_rule`.
- DBSCAN `eps` is chosen from the k-distance elbow of the training embeddings rather than a fixed 0.35.

**Why the revision was made.** The first evaluation showed the v1 rule rejecting the very distribution shift the project is meant to classify (new wording of *known* categories) while the classifier itself was accurate and well calibrated. A gate that overrides a confident, calibrated prediction is not trustworthy AI; OOD belongs in the confidence score and the review flag, with abstention reserved for genuine model uncertainty.

---

## 4. Evaluation plan (no invented numbers anywhere)

Computed by `backend/ml/train.py` + `evaluate.py` into `artifacts/metrics.json`, and served verbatim by `/api/v1/models/metrics`:

- 80/20 stratified split by category, seed 42, test set never touched by calibration CV.
- accuracy, macro & weighted precision/recall/F1, top-3 accuracy, per-class table with support.
- ECE (15 equal-width bins) overall + per class, Brier score, NLL, reliability bins for the diagram.
- confusion matrix (JSON + PNG), ROC/PR per class (one-vs-rest, JSON for Recharts).
- confidence histogram split by correct vs incorrect.
- DBSCAN quality on held-out families: purity, noise ratio, ARI vs "novel" ground truth.
- baseline comparison for the Model Performance page: **regex-only**, **ML-only**, **hybrid**, **hybrid+LLM** — same test set, plus p50/p95 latency per stage.
- after a feedback retrain, the new `model_runs` row stores the same metric block so before/after is a true diff.

---

## 5. Dataset strategy

`backend/ml/generate_dataset.py` (seed 42, reproducible):

- ≥ 8,000 logs (target 9,000) across **CRM, HRMS, Billing, Cloud**; levels INFO/WARN/ERROR/CRITICAL with a realistic skew.
- 9 labels; each category has many surface templates per system, e.g. `database_error` appears as Postgres deadlock, Oracle ORA- code, MySQL lock wait, connection-pool exhaustion.
- Deliberately hard, not clean:
  - **Overlapping categories** — ~8 % of logs carry a distractor clause from a neighbouring category (e.g. a `payment_issue` whose text also mentions pool exhaustion), so a perfect score is not achievable by design.
  - **~2 % label noise** in the training pool — each noisy row is flipped to a confusion-graph neighbour (`database_error↔resource_usage`, `api_failure↔workflow_error`, `login_failure↔security_alert`, …). Test labels stay clean so metrics measure the model, not the noise.
  - **Different phrasing between train and test** — train uses phrasing A, the 20 % test split uses phrasing B with different verbs, clause order, field names and error-code formatting. Same semantics, different surface form.
- Noise: typos (1–2 char edits), casing, extra whitespace, truncated lines, JSON / `key=value` / nginx / syslog / stack-trace shapes, masked IDs and IPs.
- **Held-out unseen families** (never in training, expected to land in `unknown_anomaly`): Kubernetes eviction storm, SSO token clock skew, CDN cache poisoning, plus a 4th "cron drift" family.
- Output: `data/synthetic/logs_all.jsonl`, `train.jsonl`, `test.jsonl`, `unseen.jsonl` + `dataset_stats.json`.
- `backend/ml/load_loghub.py` maps real LogHub logs dropped in `data/raw/` into the same JSONL schema (severity + category inferred from templates where absent, `label_source="weak"` so metrics can exclude them).

---

## 6. API surface (`/api/v1`)

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, `POST /auth/refresh` |
| Users (admin) | `GET/PATCH/DELETE /users`, `PATCH /users/{id}/role` |
| Logs | `GET /logs` (filter/paginate), `GET /logs/{id}`, `POST /logs/classify`, `POST /logs/ingest`, `GET /logs/stream-config` |
| Uploads | `POST /uploads` (multipart), `GET /uploads`, `GET /uploads/{id}`, `GET /uploads/{id}/results`, `GET /uploads/{id}/export.csv` |
| Web import | `POST /web/preview`, `POST /web/ingest` |
| Incidents | `GET /incidents`, `GET /incidents/{id}`, `PATCH /incidents/{id}` (status/assignee), `POST /incidents/{id}/comments`, `GET /incidents/{id}/report.pdf`, `GET /reports/daily.pdf` |
| Feedback | `POST /feedback`, `GET /feedback`, `GET /feedback/summary` |
| Anomalies | `GET /anomalies/clusters`, `POST /anomalies/recluster`, `GET /anomalies/scatter`, `POST /anomalies/clusters/{id}/label` |
| Models | `GET /models/metrics`, `GET /models/runs`, `POST /models/retrain`, `GET /models/curve?kind=roc|pr|reliability` |
| Rules / alerts | `GET/POST/PATCH/DELETE /rules`, `GET /alerts`, `POST /alerts/{id}/ack`, `GET /notifications` |
| Analytics | `GET /analytics/overview`, `/timeseries`, `/heatmap`, `/pipeline-stages`, `/categories`, `/severity`, `/latency` |
| Chat | `POST /chat`, `GET /chat/sessions`, `GET /chat/sessions/{id}`, `DELETE /chat/sessions/{id}` |
| Admin | `GET/PUT /admin/settings`, `POST /admin/reset-demo`, `GET /admin/audit`, `POST /admin/api-keys`, `DELETE /admin/api-keys/{id}` |
| Demo | `POST /demo/start`, `POST /demo/stop`, `GET /demo/status` |
| Ops | `GET /health`, `GET /ready`, docs at `/docs` |

**Socket.IO events:** `log.classified`, `incident.created`, `incident.updated`, `alert.fired`, `notification.sent`, `pipeline.stage`, `upload.progress`, `demo.step`. JWT passed in the handshake `auth` payload; rooms per user role so viewers don't receive admin events.

**RBAC:** `viewer` read-only analytics/logs/incidents; `analyst` + classify, feedback, comments, incident status, rules; `admin` + users, settings, reset, retrain. Enforced by a `require_role()` dependency on every mutating route, and re-tested in `test_api_rbac.py`.

---

## 7. Frontend architecture

```
src/
  lib/      api.ts (typed fetch + JWT refresh), socket.ts, queryClient.ts, format.ts, cn.ts
  store/    auth (context), theme (dark default, localStorage), toasts
  hooks/    useSocket, useLogs, useIncidents, useShortcuts, useDemoMode, useDebounce
  components/
    ui/       Button, Card, Badge, Input, Select, Modal, Drawer, Table, Tabs,
              Skeleton, Toast, Tooltip, EmptyState, Pagination
    charts/   ConfidenceGauge (radial SVG), Top3Bars, Sparkline, Donut, BarChart,
              Heatmap, EmbeddingScatter, ReliabilityDiagram, ConfusionMatrix, RocPr
    layout/   Shell, Sidebar (collapsible), Topbar, CommandPalette (Ctrl+K), NotificationsBell
    domain/   PipelineTrail, TokenHighlights, SimilarLogs, SeverityBadge, IncidentCard,
              LogLine, WhyPanel, ExportMenu
  pages/    Login, Register, Dashboard, LiveMonitor, Playground, BatchUpload, Incidents,
            AnomalyExplorer, ModelPerformance, AlertRules, AskSmartLog, Settings,
            Profile, About, NotFound
```

Design system: navy base (`#070b17` / `#0b1220`), cyan `#22d3ee`, indigo `#6366f1`, violet `#a78bfa`; glassmorphism cards (`bg-white/5`, `backdrop-blur`, 1px `white/10` border); Framer Motion for page/stage transitions; light theme via a `data-theme` attribute on `<html>` with CSS variables so both themes are one token set.

Data: TanStack Query for all REST (staleTime 30s, socket-driven invalidation for live pages), Recharts for charts, `@tanstack/react-virtual` for the batch results table.

---

## 8. Non-functional targets

| Concern | Target |
| --- | --- |
| Classify latency (p95) | < 120 ms including explanation; LLM stage excluded (mock is ~2 ms) |
| Batch upload | 2,000 rows under 20 s, streamed progress every 100 rows |
| Dashboard queries | < 300 ms on 9k logs with indexes |
| Simulator | 1 log/1.5 s normal, burst 40 logs/s at incident injection |
| Test suite | pytest < 90 s; API tests use an isolated temp SQLite |
| Accessibility | keyboard-reachable controls, visible focus rings, `aria-label` on icon buttons, AA contrast |

---

## 9. Risks

1. **First-run model download** (~90 MB). Training prefetches it; serving never downloads. If offline, training fails with an actionable message and the API still boots with a `model_ready: false` banner.
2. **OneDrive/Downloads sync locking SQLite.** DB is `backend/smartlog.db`, WAL mode, `.gitignore`d. If locking appears, `data/` can move to a local path via `SMARTLOG_DATA_DIR`.
3. **8k rows / 8 trainable classes, on purpose-hard data, is thin for calibration.** Sigmoid vs isotonic compared by validation ECE on a 3-fold CV, honest ECE for both the calibrated probability and the blend, held-out families excluded from training *and* threshold fitting. Acceptance gates are minimums, never tuning targets — the reported numbers are whatever the run produces.
4. **Leave-one-out explanations cost.** 384-d embeddings → ~1–3 ms per occlusion on a ≤ 40-token window, computed on demand and cached per prediction.
5. **Live stream volume in the browser.** Live Monitor keeps a 500-line ring buffer; the DB holds the truth.

---

## 10. Web import (Phase 7a)

A single public URL can be imported without a file: `POST /web/preview` fetches and extracts,
`POST /web/ingest` classifies the extracted lines through the existing
`HybridPipeline.classify` contract with `source = "web"`, `service = "web-import"`. Nothing about
the classifier, thresholds or trained artifacts changes.

**Fetcher (`backend/app/services/web_ingest.py`).** `http`/`https` only, 10 s timeout, 1 MB
response cap, descriptive `SmartLogAI-WebImport/0.1` user agent, maximum 3 redirects. The host is
resolved with `getaddrinfo` and every address is refused if it is loopback, link-local, private,
reserved, multicast, CGNAT or one of the cloud-metadata ranges; the same check runs on every
redirect hop. `robots.txt` is fetched through the same guarded client and parsed with
`urllib.robotparser`. Only `text/plain`, `text/html` and `application/json` are accepted.

**Extraction.** Plain text and JSON are read line by line; HTML has scripts/styles removed and
prefers `<pre>` then `<code>` blocks, falling back to visible lines that carry a timestamp, a log
level or an error word. Blank lines are dropped, duplicates removed in order, and the result is
capped at 500 lines. Each error is specific: blocked by robots.txt, blocked address, timeout, too
large, unsupported content type, no log lines found.

**Endpoints (admin/analyst; Viewer 403).**

- `POST /api/v1/web/preview {url}` → `{url, requested_url, fetched_at, content_type, robots_allowed,
  line_count, lines}`. Saves nothing.
- `POST /api/v1/web/ingest {url, persist}` → the same provenance plus the upload-style summary
  (`rows_total/ok/failed`, categories, severities, bands, abstained, avg confidence, duration),
  per-line classifications and the incidents created by correlation when `persist=true`. With
  `persist=false` no log, prediction, alert or audit row is written.

**Limitations.** Resolve-then-connect is not DNS-rebinding proof (a hostile resolver could answer
differently between check and connection). Only one URL per request — no crawling, scheduling or
monitoring. No JavaScript rendering, cookies or authentication, so login-protected pages and
JS-only dashboards cannot be imported; robots.txt is advisory and can change between fetch and
parse. The 500-line cap and de-duplication mean counts are unique extracted lines, not raw page
occurrences; multi-line stack traces are classified line by line. Incident correlation still
requires at least 4 similar lines from the same service within 15 minutes.
