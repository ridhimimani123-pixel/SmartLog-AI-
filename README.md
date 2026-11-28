# SmartLog AI

**Intelligent Incident Classification using Hybrid AI for Enterprise Log Monitoring**
EL Project

A hybrid log-classification and incident-intelligence platform: regex rules → calibrated Sentence-BERT classifier → DBSCAN anomaly detection → LLM few-shot fallback, with a calibrated confidence score, per-stage decision trail, and human-in-the-loop feedback.

## Status

| Phase | Scope | State |
| --- | --- | --- |
| 1 | Architecture, folder structure, DB schema | **complete — awaiting approval** |
| 2 | Dataset generator, preprocessing, ML pipeline, calibration, tests | not started |
| 3 | FastAPI backend, auth/RBAC, simulator, correlation, alerts | not started |
| 4 | Frontend foundation, Login/Register, shell | not started |
| 5 | Dashboard, Live Monitor, Playground | not started |
| 6 | Incidents, Upload, Anomaly Explorer, Model Performance | not started |
| 7a | Web Import by URL | complete |
| 7 | Alerts, Ask SmartLog, Settings, Demo Mode, PDF | not started |
| 8 | Polish, docs, demo script, final test run | not started |

## Design docs

- [Architecture](docs/01-ARCHITECTURE.md) — pipeline, confidence formula, API surface, non-functional targets
- [Database schema](docs/02-DB-SCHEMA.md) — every table, column, index and constraint
- [Roadmap](docs/03-ROADMAP.md) — phases, acceptance criteria, exact PowerShell commands

## Planned stack

Backend: Python 3.12 · FastAPI · SQLAlchemy 2.0 · SQLite · Pydantic v2 · python-socketio · JWT + bcrypt · scikit-learn · sentence-transformers (`all-MiniLM-L6-v2`) · ReportLab
Frontend: React 19 · Vite · TypeScript · Tailwind v4 · TanStack Query · Recharts · socket.io-client · framer-motion · lucide-react

## Web import

Paste a public log or error page URL on **Web Import** (admin/analyst). `POST /api/v1/web/preview`
fetches and extracts the lines; `POST /api/v1/web/ingest` classifies them through the same pipeline
as ingestion with `source = "web"`, optionally saving them (`persist: true`) and correlating
incidents.

The fetcher accepts `http`/`https` only, with a 10 s timeout, 1 MB cap, 3 redirects, and it honours
`robots.txt`. It refuses loopback, private, link-local and metadata addresses, re-checking every
redirect. Plain text is read line by line; HTML prefers `<pre>`/`<code>` and falls back to
visible log-looking lines; output is de-duplicated and capped at 500 lines.

Limitations: no crawling, JavaScript rendering, cookies or authenticated pages; only one URL per
request; the resolve-then-connect check is not DNS-rebinding proof (a production deployment would
pin the resolved IP). See [Architecture §10](docs/01-ARCHITECTURE.md#10-web-import-phase-7a).

Full setup instructions arrive in Phase 8.
