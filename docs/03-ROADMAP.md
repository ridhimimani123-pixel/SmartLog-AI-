# SmartLog AI — Phased Roadmap

Root: `C:\Users\RIDHI MIMANI\Downloads\smartlog-ai-v2`
Every phase ends with: code written → tests run here → exact commands for you → **stop**.

**Environment (fixed):** Windows 11 + WSL2 Ubuntu. Windows Application Control blocks compiled `.pyd` files in the Windows venv, so every Python command runs in WSL. `backend\.venv` is ignored; the live interpreter is `~/smartlog-venv/bin/python` (Python 3.12.16). Install new packages with:

```powershell
wsl -- bash -c "~/.local/bin/uv pip install --python ~/smartlog-venv/bin/python <package>"
```

---

## Phase 1 — Plan (this phase, done)

Deliverables: `docs/01-ARCHITECTURE.md`, `docs/02-DB-SCHEMA.md`, `docs/03-ROADMAP.md`, folder skeleton, `.gitignore`.
No code. **Acceptance:** you approve the architecture, schema and defaults.

---

## Phase 2 — Data + ML core

Build: `backend/ml/{generate_dataset,load_loghub,preprocess,train,evaluate,dbscan_eval,baselines}.py`, `backend/app/ml/{preprocess,rules,embedder,classifier,calibration,confidence,explain,ood,clustering,pipeline,registry}.py`, `backend/tests/test_{preprocess,rules,pipeline,confidence,calibration}.py`.

Artifacts: `classifier.joblib`, `calibrator.joblib`, `embeddings_train.npy`, `train_labels.npy`, `train_ids.npy`, `metrics.json`, `calibration.json`, `confusion_matrix.{json,png}`, `reliability.png`, `roc_pr.png`, `confidence_hist.png`, `dbscan_eval.json`, `dataset_stats.json`.

**Data hardness (by design, not tuned)** — ambiguous overlapping categories (~8 %), ~2 % label noise in the training pool, different phrasing between train and test templates, 4 unseen families excluded from training, calibration and threshold fitting.

**Acceptance (minimums, not tuning targets — real numbers reported even when a gate fails)**
- `data/synthetic/logs_all.jsonl` ≥ 8,000 rows, 8 trainable categories + `unknown_anomaly`, 4 systems, fixed seed, regenerates byte-identically.
- accuracy ≥ 0.85 and macro-F1 ≥ 0.80 on the phrasing-B test split.
- ECE ≤ 0.06 after calibration, reported for both the calibrated probability and the blended confidence; reliability bins sum to 1.
- Held-out unseen families: ≥ 60 % land in `unknown_anomaly` (abstain path works).
- `pytest` green, all tests < 90 s.

**Amendments applied in this phase** — async Socket.IO (`AsyncServer` + `ASGIApp`, inference in a threadpool); dual ECE/Brier/reliability (calibrated + blended); LLM labels always `needs_review` and capped at the Medium band; harder synthetic data; unseen families excluded from every fit.

**Commands (PowerShell → WSL)**
```powershell
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2' && ~/smartlog-venv/bin/python -m backend.ml.generate_dataset"
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2' && ~/smartlog-venv/bin/python -m backend.ml.train"
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2' && ~/smartlog-venv/bin/python -m backend.ml.evaluate"
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2' && ~/smartlog-venv/bin/python -m pytest backend/tests -q"
```

---

## Phase 3 — Backend

Build: FastAPI app factory, settings, JSON logging + request IDs, CORS, slowapi limits, security (bcrypt/JWT/API keys), all SQLAlchemy models + `create_all` + seed, Pydantic schemas, every `/api/v1` router, RBAC dependency, Socket.IO server, simulator worker, incident correlation, alert rule engine + notification channels, rate-spike z-score, LLM providers + prompts, audit logging, PDF service, retrain job, pytest suite (auth, RBAC, logs, incidents, alerts, correlation, e2e smoke).

**Acceptance**
- `GET /health` → `{"status":"ok"}`, `GET /docs` renders.
- Login as admin/analyst/viewer returns JWTs; viewer gets 403 on every mutating route (tested).
- `POST /logs/classify` returns the full `PipelineResult` (top-3, trail, tokens, similar logs) in < 300 ms p95.
- Simulator runs 60 s and produces ≥ 1 incident + ≥ 1 alert + notification rows.
- `pytest` green.

**Commands (PowerShell → WSL)**
```powershell
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2' && ~/smartlog-venv/bin/python -m uvicorn app.main:app --reload --port 8000 --app-dir backend"
# new terminal
Start-Process "http://127.0.0.1:8000/docs"
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2' && ~/smartlog-venv/bin/python -m pytest backend/tests -q"
```

---

## Phase 4 — Frontend foundation + auth UI

Build: Vite + React + TS + Tailwind v4 + Router + TanStack Query + theme tokens, UI primitives, `lib/api.ts` (typed, auto-refresh), auth context, protected routes, Shell (collapsible sidebar, topbar, command palette skeleton, notifications bell), toasts, skeleton loaders, empty states, animated split-screen Login/Register, 404.

**Acceptance:** `npm run build` clean (no TS errors); login with both seeded accounts reaches the app shell; wrong password shows an inline error; "Continue as demo viewer" works; theme toggle persists; Ctrl+K opens the palette; layout 360 px → 1920 px without horizontal scroll.

**Environment (frontend):** Node lives in WSL via fnm (`v26.13.1`) and is **not** on PATH by default. Windows' `npm` must never be used — Application Control can break esbuild/rollup binaries. Every Node/npm command runs through the fnm wrapper, from the frontend folder:

```powershell
# verify the toolchain resolves inside WSL (both paths must start with /home/)
wsl -- bash -c "~/.local/share/fnm/fnm exec --using=v26.13.1 bash -c 'command -v node; command -v npm'"

# install
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2/frontend' && ~/.local/share/fnm/fnm exec --using=v26.13.1 npm install"

# production build (tsc -b + vite build, must be zero TS errors)
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2/frontend' && ~/.local/share/fnm/fnm exec --using=v26.13.1 npm run build"

# dev server on 127.0.0.1:5173, reachable from Windows
wsl -- bash -c "cd '/mnt/c/Users/RIDHI MIMANI/Downloads/smartlog-ai-v2/frontend' && ~/.local/share/fnm/fnm exec --using=v26.13.1 npm run dev"
```

API base: `VITE_API_URL=/api/v1` in `frontend/.env`, proxied by Vite to `http://127.0.0.1:8000`. Backend CORS already allows `http://localhost:5173` and `http://127.0.0.1:5173`, so no backend change is needed.

**Result (Phase 4):** `npm run build` clean — 1732 modules, `dist/` written, 0 TypeScript errors.

---

## Phase 5 — Dashboard, Live Monitor, Playground

Build: KPI cards with sparklines/trend arrows, live incident feed with critical pulse, incidents-over-time, category donut, severity bars, pipeline-stage usage, source×hour heatmap, time-range + source filters; terminal-style live stream (pause/resume, search, confidence chips); Classifier Playground (animated stage visualization, radial confidence gauge, top-3 bars, token highlights, similar logs, LLM root cause + fix, copy JSON/cURL, 10 sample logs, rule-only vs ML-only vs Hybrid toggle).

**Acceptance:** every number comes from `/api/v1/analytics/*`; no hard-coded chart data; live stream appends via socket and pauses cleanly; playground shows real per-stage latency and a real OOD-driven abstain example.

---

## Phase 6 — Incidents, Upload, Anomaly Explorer, Model Performance

Build: incidents table + filters + detail drawer (raw logs, pipeline trail, correlated timeline, AI root cause, remediation checklist, comments, confirm/correct); drag-drop upload with progress, virtualized sortable table, CSV/PDF export, summary report; embedding scatter (PCA/UMAP) with cluster click-through, LLM cluster naming, "Label cluster", eps/min_samples re-cluster; model performance page (metric cards, confusion matrix heatmap, per-class table, reliability diagram, ROC/PR, confidence histogram, 4-way baseline + latency comparison) — all from `artifacts/metrics.json`.

**Acceptance:** uploading a 500-line `.log` yields a summary whose counts match the results table; correcting a label writes `feedback` and appears in the feedback summary; moving eps re-clusters and updates the scatter; every performance figure matches `metrics.json` exactly.

---

## Phase 7a — Web Import by URL

Build: `backend/app/services/web_ingest.py` (safe fetcher + extractor), `backend/app/api/v1/endpoints/web.py`
(`POST /web/preview`, `POST /web/ingest`), `frontend/src/pages/WebImport.tsx` + sidebar entry,
tests in `backend/tests/test_api_web_import.py`. Dependencies: `httpx`, `beautifulsoup4`.

Rules: http/https only, 10 s timeout, 1 MB cap, 3 redirects, descriptive user agent, robots.txt
honoured; loopback/private/link-local/metadata addresses refused and re-checked after every
redirect; only text/plain, text/html and application/json. Extraction strips scripts/styles,
prefers `<pre>`/`<code>`, drops blanks/duplicates and caps at 500 lines. Ingest reuses the existing
classify pipeline with `source = "web"`; `persist: false` writes nothing. Admin/analyst only.

**Acceptance:** pytest green (SSRF cases, redirect-to-private, robots refusal, size cap, HTML and
plain-text extraction, role check); `npm run build` with zero TypeScript errors; one real preview
and one real ingest with `persist=false` against a public plain-text log URL returns a summary.

**Limitations:** single URL, no crawling/scheduling, no JS rendering or authenticated pages, no
DNS-rebinding pinning, 500-line cap, line-by-line stack traces.

---

## Phase 7 — Alerts, Ask SmartLog, Settings, Demo Mode, PDF

Build: alert rule CRUD + fired alerts + notification log; chat with cited incidents and suggested prompts; settings (users, thresholds, DBSCAN eps, provider, theme, API keys, reset demo data); Demo Mode scripted scenario streaming `demo.step` events; incident + daily PDF reports.

**Acceptance:** a rule ">5 critical payment_issue in 120 s" can be created, triggered by the simulator, and produces 3 notification rows; chat answers cite real incident codes; Demo Mode completes all 6 steps and leaves a resolved incident; PDFs open with correct incident data.

---

## Phase 8 — Polish + docs

Build: README (setup, architecture, confidence formula, results table), mermaid architecture diagram, 5-minute demo script, About/Architecture page (pipeline diagram + objectives + SDG 8/9/16 mapping), keyboard shortcut help, PWA meta/manifest, final full test run (pytest + build + smoke), performance sanity pass.

**Acceptance:** fresh-clone instructions work end to end on this machine; all tests green; demo script timings verified.

---

## Defaults chosen (adjust any time)

| Question | Default |
| --- | --- |
| Dataset size | 9,000 logs (8,000 is the floor) |
| Split | 80/20 stratified, seed 42 |
| Unseen families | 4 (K8s eviction, SSO clock skew, CDN cache poisoning, cron drift) |
| Calibration | sigmoid vs isotonic, lower ECE wins |
| Reducer | PCA default; UMAP opt-in |
| LLM | Mock default, offline |
| Auth tokens | access 60 min, refresh 7 days, "Remember me" = localStorage vs sessionStorage |
| Ports | API 8000, Vite 5173 |
| PDF | ReportLab server-side |
| Virtualization | `@tanstack/react-virtual` |
| Tailwind | v4 with `@tailwindcss/vite` (no `tailwind.config.js` needed) |

## Stop points

I stop after every phase and wait for your OK. If a check fails, I report the failure and the fix — I never claim a phase is done on an unrun command.
