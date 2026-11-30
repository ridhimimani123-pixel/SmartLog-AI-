SmartLog AI

Intelligent Incident Classification Using Hybrid AI for Enterprise Log Monitoring

An AI-powered log monitoring and incident intelligence platform that combines rule-based classification, semantic machine learning, anomaly detection and optional LLM reasoning to turn raw enterprise logs into actionable incidents.


Table of Contents
Overview
Key Highlights
Try It in 2 Minutes
System Architecture
Features
Technology Stack
Database
API Documentation
Authentication and Role-Based Access Control
Getting Started
Testing
Project Documentation
Design Philosophy
Known Limitations
Future Scope
Overview

SmartLog AI automates the detection, classification, prioritisation and investigation of system incidents.

Traditional log monitoring relies heavily on predefined rules and keyword matching. That works for known patterns but struggles with unfamiliar log formats, evolving error patterns and previously unseen anomalies.

SmartLog AI addresses this with a hybrid pipeline: deterministic rules first, then semantic machine learning with calibrated probabilities, then a confidence and out-of-distribution (OOD) gate that makes the system abstain when it is unsure, with an optional LLM fallback for uncertain logs. Every decision keeps a full stage-by-stage trail, an interpretable confidence score, and a path for human feedback.

It provides one interface for live monitoring, incident investigation, anomaly exploration, model evaluation and analytics.

Key Highlights
Hybrid classification: regex rules, Sentence-BERT embeddings, a calibrated classifier, DBSCAN clustering, and an optional LLM fallback.
Knows what it doesn't know: an OOD-aware abstain gate labels unfamiliar logs unknown_anomaly instead of guessing.
Explainable confidence: a blended score from probability, margin, entropy and OOD risk, with per-token contributions in the UI.
Incident correlation: groups related log events into incidents, with alerts, notifications and PDF reports.
Real-time updates over Socket.IO.
Human-in-the-loop: analysts can correct predictions; corrections feed model retraining.
Role-based access control (viewer, analyst, admin) with JWT authentication and an admin audit log.
One classification entry point for every ingestion route (single log, upload, web import, simulator, demo mode).
Try It in 2 Minutes

After setting up and signing in:

Playground: paste ERROR database connection timeout on db-01 and click Classify. You get the label, calibrated confidence, the stage trail, and which tokens supported or opposed the label.
Demo Mode: runs a scripted 5-step scenario: normal traffic, an attack burst, an unseen CDN-poisoning line the system abstains on (about 21.6% confidence), an alert firing, and an incident being correlated and resolved.
Alerts and Incidents: open the new incident and download its PDF report.
Ask SmartLog: ask "Which incidents are open?" and get an answer that cites real incident IDs.
Settings: sign in as admin, then as the read-only demo viewer, to see role-based access.
System Architecture
End-to-end flow

SmartLog AI end-to-end flow

Logs enter from five routes (Playground, Upload, Live simulator, Web import, Demo Mode), pass through the FastAPI layer with JWT and role checks, are classified by the hybrid pipeline, stored in SQLite, correlated into incidents, and surfaced in the React screens. Analyst feedback loops back into retraining.

Classification flow, stage by stage
High: 85 and above
Medium: 60 to 85
Low or abstained
Raw logsPlayground, Upload, Livesimulator,Web import, Demo Mode
FastAPI APIJWT login and role checks
Stage 0: Preprocessmask IPs, numbers,timestamps
Stage 1: Regex rulesabout 45 precise patterns
Stage 2: SBERT + calibratedclassifierprobability, margin,entropy, OOD distancealways runs, even after arule matches
Stage 3: DBSCANknown cluster or noiseskipped in live classification
Confidence score+ OOD abstain gate
Auto-handled
Needs human review
Stage 4: LLM fallbackoffline mock by defaultnever High band
unknown_anomalyor LLM-suggested label
Severitymax of level, category floor,keywords
SQLite database
Incident correlation
Alert rulessimulated notifications
PDF reports
React dashboardlive updates over Socket.IO
Analyst feedback
Retrainnew inactive model run

The idea in one line: go from cheap and certain to expensive and uncertain, and never force a guess when the system does not know.

Single classification pipeline

Every ingestion route calls the same entry point:

python
HybridPipeline.classify(raw_text, ts, system, level) -> PipelineResult

The same immutable PipelineResult is used for persistence, frontend rendering, incident correlation and alert evaluation, so behaviour is consistent across sources.

Training and inference are separate
backend/
├── ml/        # offline training and evaluation scripts
└── app/
    └── ml/    # model loading and online inference

Training scripts write versioned artifacts to artifacts/; the application loads them for inference.

Features
1. Hybrid AI Classification Engine

Every log goes through the same ordered pipeline. The Playground shows the stage trail for each decision.

Stage 0: Preprocess. Raw logs contain IPs, timestamps, IDs and numbers that change every time. They are masked into tokens such as __ts__, __ip__, __id__ and __num__, so a 502 at 10:04 and a 502 at 10:05 look the same to the model.

Stage 1: Regex rules. About 45 hand-written patterns identify known signatures quickly. They are fast, fully explainable, and very precise when they match.

Stage 2: SBERT and calibrated classifier. The all-MiniLM-L6-v2 Sentence-BERT model turns the normalised log into an embedding. A trained logistic-regression classifier predicts probabilities across eight trainable log categories, and those probabilities are calibrated (isotonic or sigmoid, whichever gives the lower Expected Calibration Error) so that "70%" really means right about 70% of the time. This stage always runs, even after a regex rule matches. It also produces the margin, the entropy, and the OOD distance (distance to the five nearest training logs) that feed the confidence score.

Stage 3: DBSCAN. A density-based clustering step: a log landing in a known cluster is a recurring pattern, and a log landing in noise is genuinely novel. DBSCAN powers the Anomalies page. It is skipped during live single-log classification; see Known Limitations.

Confidence and OOD gate. All the signals are blended into one score (next section). The score decides the path: High is auto-handled, Medium needs human review, and Low or abstained logs go to Stage 4.

Stage 4: LLM fallback. Runs only for Low or abstained logs. It tries to produce a label, a root cause and a fix. By default this stage uses an offline mock provider; a real provider is optional (see Optional LLM provider). LLM output is always treated cautiously:

llm_suggested = true
needs_review = true
never allowed into the High confidence band

If the LLM cannot give a confident label, the result stays unknown_anomaly.

2. Explainable Confidence Scoring

Instead of showing a classifier's raw probability, SmartLog AI blends four measurements, each normalised to [0, 1]:

Symbol	Description
p	Calibrated top-1 prediction probability
m	Margin between the top two predicted probabilities
H	Normalised Shannon entropy
r	Out-of-distribution risk

OOD risk

d = mean cosine distance to the 5 nearest training embeddings
r = clip((d - D50) / (D90 - D50), 0, 1)

D50 and D90 are the median and 90th-percentile training-set distances, stored in artifacts/calibration.json.

Confidence formula

confidence = 100 × p^0.55
                 × (0.5 + 0.5 × m)^0.20
                 × (1 - H)^0.15
                 × (1 - 0.9 × r)^0.10

Confidence bands

Score	Band	Meaning
≥ 85	High	Eligible for automatic handling
60 to 84.99	Medium	Requires review
< 60	Low	Escalated to human review

Abstention policy. The system abstains from assigning a normal category when:

p < 0.35   OR   (r > 0.75 AND p < 0.60)

Abstained predictions are marked category = unknown_anomaly, abstained = true, band = Low.

Calibration metrics reported on the Model Performance page: Expected Calibration Error (ECE), Brier score, negative log-likelihood (NLL), and reliability diagrams, evaluated both for the top-1 probability and for the final blended confidence.

3. Severity Assessment
severity = max(level_severity, category_floor, keyword_severity)
Log level	Severity
INFO	Low
WARN	Medium
ERROR	High
CRITICAL	Critical
Category	Minimum severity
security_alert, database_error, payment_issue	High
resource_usage	Medium
user_action	Low

Keywords such as breach, unauthorized, compromised, ransomware raise severity to Critical; outage, timeout, disk full, deadlock raise it to High.

A confidence guard prevents uncertain predictions from being auto-labelled Critical: below confidence 60, Critical is capped at High and severity_unconfirmed = true is recorded.

4. Real-Time Monitoring and Incident Management
Live log stream with real-time classification updates.
Incident creation, status tracking, assignment and comments.
Alert rules (count-based conditions over a time window), fired alerts and acknowledgement.
Notifications over email, Slack and PagerDuty channels (simulated, see limitations).
Pipeline-stage events, upload progress and demo-step events.
Historical log filtering and pagination.

Socket.IO carries these events: log.classified, incident.created, incident.updated, alert.fired, notification.sent, pipeline.stage, upload.progress, demo.step.

5. Incident Correlation, Reports and Ask SmartLog

Related log events are grouped into incidents. Analysts can review an incident's logs, change its status, assign it, add comments, and download a PDF incident report. A daily operations PDF summarises the last 24 hours (log counts, category breakdown, severity distribution, top incidents). All PDF timestamps are in UTC.

Ask SmartLog is a chat interface that answers questions about stored incidents and cites real incident IDs. The facts come from the database; the wording is produced by the configured LLM provider (an offline mock by default, clearly labelled in the UI).

6. Anomaly Explorer

Powered by DBSCAN over log embeddings: discover groups of similar events, see noise points, explore cluster distributions and scatter plots, re-cluster, and label discovered clusters.

7. Model Performance and Retraining
Classification metrics, calibration evaluation, ROC and precision-recall curves, reliability diagrams.
Model run history with before-and-after comparison between runs.
Retraining is an admin action that needs at least 10 analyst corrections. It fits a new model on the training pool plus stored corrections, scores it on the held-out test split, and records an inactive model run for comparison. It does not replace the active pipeline automatically.
Training scripts (backend/ml/) are separate from online inference (backend/app/ml/).
8. Playground and Demo Mode
Playground: classify a single line (full stage trail, token contributions, normalised text) or many lines (sortable batch table). Requests use persist=false, so nothing is saved. The Level selector defaults to Auto-detect from line.
Demo Mode: a scripted scenario that writes 14 logs through the real pipeline and produces an alert and a resolved incident. Admins can remove everything it created with Reset demo data.
9. Upload and Web Import

Upload .log or .txt files for batch classification, or import from a public URL.

Web import flow

Public URL → validation → secure fetch → content extraction → log-line filtering
          → preview → hybrid pipeline → optional persistence and correlation

Security restrictions: HTTP/HTTPS only; 10 s timeout; 1 MB response cap; at most three redirects; respects robots.txt; rejects loopback, private, link-local and metadata addresses; revalidates redirect destinations; removes duplicate lines; limits extraction to 500 lines. HTML extraction prefers <pre> and <code> before falling back to visible log-like lines.

10. Human-in-the-Loop Feedback

Analysts review predictions and submit corrections. Feedback records and summary statistics support evaluation and retraining:

Prediction → analyst review → correction → feedback store → retrain → new model run → compare
Technology Stack

Backend

Technology	Purpose
Python 3.12	Core language
FastAPI	REST API
SQLAlchemy 2.0	ORM
SQLite	Database
Pydantic v2	Validation
python-socketio	Real-time events
JWT, bcrypt	Authentication and password hashing
ReportLab	PDF generation

AI / ML

Technology	Purpose
Sentence Transformers (all-MiniLM-L6-v2)	Semantic embeddings
scikit-learn	Classifier, evaluation
CalibratedClassifierCV	Probability calibration
DBSCAN	Density-based clustering
NumPy	Numerical computation
LLM provider (mock by default)	Fallback labelling, chat wording

Frontend

Technology	Purpose
React 19 + TypeScript	UI
Vite	Dev server and build
Tailwind CSS v4	Styling
TanStack Query	Server-state management
Recharts	Charts
Socket.IO client	Real-time updates
Framer Motion, Lucide React	Animation and icons
Database

SQLite with SQLAlchemy 2.0 stores users and roles, classified log predictions, incidents (with comments and assignments), alerts and notifications, analyst feedback, model runs and metrics, classification rules, platform settings, audit records, API keys, and upload history. See docs/02-DB-SCHEMA.md for tables, columns, indexes and constraints.

API Documentation

REST endpoints live under /api/v1. The authoritative, always-current list is the interactive Swagger UI at http://localhost:8000/docs. Main groups:

Module	Examples
Authentication	/auth/login, /auth/me, /auth/refresh
Users	/users, /users/{id}
Logs	/logs, /logs/{id}, /logs/classify, /logs/ingest
Uploads	/uploads, /uploads/{id}, /uploads/{id}/results
Web import	/web/preview, /web/ingest
Incidents	/incidents, /incidents/{id}, /incidents/{id}/comments
Feedback	/feedback, /feedback/summary
Anomalies	/anomalies/clusters, /anomalies/recluster, /anomalies/scatter
Models	/models/metrics, /models/runs, /models/retrain, /models/curve
Rules and alerts	/rules, /alerts, /alerts/{id}/ack
Analytics	/analytics/overview, /timeseries, /heatmap, /pipeline-stages, /categories, /severity, /latency, /daily.pdf
Chat	/chat, /chat/sessions
Admin	/admin/settings, /admin/audit, /admin/api-keys, demo reset
Demo	/demo/start, /demo/stop, /demo/status
Operations	/health, /ready
Authentication and Role-Based Access Control

JWT authentication, bcrypt password hashing, FastAPI dependency-based authorisation (require_role() on mutating endpoints), role-aware Socket.IO rooms, and an admin audit log.

Role	Permissions
Viewer	Read-only access to analytics, logs and incidents
Analyst	Viewer permissions, plus classification, feedback, comments, incident status, alert rules, alert acknowledgement and starting Demo Mode
Admin	Analyst permissions, plus user management, platform settings, audit log, demo reset and model retraining

Admin-only endpoints return 403 for analyst and viewer accounts, and the Settings page shows only the profile and theme options to non-admins.

Getting Started
Prerequisites

Python 3.12, Node.js with npm, and Git.

1. Clone and set up the backend
bash
git clone https://github.com/ridhimimani123-pixel/SmartLog-AI-.git
cd SmartLog-AI-

cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cd ..

copy .env.example .env              # Linux/macOS: cp .env.example .env
2. Start the backend (from the repository root)
bash
python -m uvicorn app.main:app --port 8000 --app-dir backend

Wait for Application startup complete (the first start can take 10 to 30 seconds while the SBERT model loads). API docs: http://localhost:8000/docs.

Trained artifacts are included in artifacts/. If they are missing, generate them with the scripts in backend/ml/ (generate_dataset.py, then train.py). The embedding cache (artifacts/embedding_cache/) is not committed and is rebuilt automatically.

3. Start the frontend
bash
cd frontend
npm install
npm run dev

Open http://localhost:5173.

First admin

No accounts are seeded and no default credentials are shipped. On first start, if both ADMIN_EMAIL and ADMIN_PASSWORD are set and the database has no users yet, exactly one admin is created from them. Otherwise nothing is created; set the two variables and restart to create the first admin.

Optional LLM provider

By default the LLM stage and Ask SmartLog use an offline mock. To use a real provider, set these in .env:

LLM_PROVIDER=openai_compatible
LLM_API_KEY=...
LLM_BASE_URL=...
LLM_MODEL=...

Never commit .env; it is excluded by .gitignore.

Testing

The backend has 113 automated tests (pytest) covering data generation and preprocessing, the ML pipeline, confidence scoring and calibration, anomaly detection, API behaviour, authentication, RBAC enforcement, ingestion consistency, PDF generation and result persistence. The frontend builds with zero TypeScript errors (npm run build).

bash
pytest backend/tests
Project Documentation
Document	Description
docs/01-ARCHITECTURE.md	Architecture, AI pipeline, confidence formula, API design
docs/02-DB-SCHEMA.md	Database design
docs/	Roadmap and further design notes
Design Philosophy
Reliability over blind automation. Predictions are judged by calibrated probabilities, uncertainty and OOD risk.
Explainability over black boxes. Every classification keeps a decision trail users can inspect.
Consistency across ingestion sources. One pipeline serves every route.
Human oversight. Uncertain classifications and all LLM suggestions remain subject to review.
Known Limitations

Stated plainly, so results are read in the right context:

DBSCAN is not used in live classification. When measured, it collapsed to a single cluster for per-log use, and no cluster index is loaded at runtime, so Stage 3 shows as skipped in the stage trail. DBSCAN is used on the Anomalies page, and OOD risk is computed in the live pipeline (Stage 2).
The LLM stage is an offline mock by default. Incident summaries and Ask SmartLog wording come from a mock provider unless LLM_PROVIDER is configured. Facts and citations always come from the database, and the UI labels mock output as such. Mock root-cause text is generic and may not match a specific incident's logs.
Training data is synthetic. Reported metrics reflect a generated dataset, not production traffic.
Demo Mode inputs are scripted. Classification, abstention, correlation and alerts are computed live, but the 14 input lines are fixed.
Notifications are simulated. Email, Slack and PagerDuty entries are recorded in the app; nothing leaves the server.
Retraining needs at least 10 analyst corrections and records an inactive model run; it does not swap the active pipeline.
Time zones. The UI shows local time with a zone label; PDFs use UTC. The source-by-hour heatmap receives whole UTC hours from the API and shifts them to local time, so it can be off by up to an hour in half-hour time zones.
Web Import handles static public pages only: no crawling, JavaScript rendering, cookies or authenticated pages, and one URL per request. Resolve-then-connect validation is not complete protection against DNS rebinding; a production deployment should pin the resolved IP during connection.
SQLite is used for simplicity; a production deployment would use PostgreSQL.
Future Scope
Distributed log ingestion and streaming
PostgreSQL-based production storage
Temporal anomaly detection
Multi-tenant deployment
More sophisticated incident correlation
Continuous evaluation and drift monitoring
Scalable background processing
Integration with external observability platforms
Project Information

Project: SmartLog AI · Domain: AI, machine learning, log analytics, AIOps
Architecture: hybrid AI classification pipeline
Backend: Python, FastAPI, SQLAlchemy, SQLite · Frontend: React, TypeScript
ML: Sentence-BERT, scikit-learn, DBSCAN · Communication: REST API, Socket.IO

Turning raw system logs into intelligent incident insights.