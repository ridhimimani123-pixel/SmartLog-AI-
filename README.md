
# SmartLog AI

### Intelligent Incident Classification Using Hybrid AI for Enterprise Log Monitoring

<p align="center">

**An AI-powered log monitoring and incident intelligence platform that combines machine learning, anomaly detection, rule-based classification, and LLM reasoning to transform raw enterprise logs into actionable insights.**

</p>

---

## Overview

**SmartLog AI** is an intelligent log monitoring and incident classification platform designed to automate the detection, classification, prioritization, and investigation of system incidents.

Traditional log monitoring systems often rely heavily on predefined rules and keyword matching. While effective for known patterns, they struggle with unfamiliar log formats, evolving error patterns, and previously unseen anomalies.

SmartLog AI addresses these limitations through a **hybrid AI architecture** that combines deterministic rule-based classification, semantic machine learning, unsupervised anomaly detection, and Large Language Model (LLM) reasoning.

The platform processes logs through a multi-stage intelligence pipeline, calculates an interpretable confidence score, maintains a complete decision trail, and incorporates human feedback to improve classification quality.

It provides a unified interface for real-time monitoring, incident investigation, anomaly exploration, model evaluation, and system analytics.

## Key Highlights

- **Hybrid AI Classification:** Combines regex-based rules, Sentence-BERT embeddings, calibrated machine learning, and LLM-based fallback reasoning.
- **Semantic Log Understanding:** Uses Sentence Transformers to understand log meaning beyond simple keyword matching.
- **Intelligent Anomaly Detection:** Applies DBSCAN clustering and out-of-distribution risk estimation to identify unusual log patterns.
- **Explainable Confidence Scoring:** Calculates an interpretable confidence score using probability, prediction margin, entropy, and OOD risk.
- **LLM Fallback:** Uses few-shot LLM reasoning when conventional classification cannot confidently determine a category.
- **Real-Time Monitoring:** Streams classified logs, incidents, alerts, and pipeline events through Socket.IO.
- **Incident Correlation:** Groups related log events into meaningful incidents.
- **Human-in-the-Loop Learning:** Allows analysts to review predictions and submit feedback.
- **Model Lifecycle Management:** Supports retraining, model version tracking, and before-versus-after performance analysis.
- **Enterprise-Style Access Control:** Implements JWT authentication and role-based authorization.

---

# Features

## 1. Hybrid AI Classification Engine

SmartLog AI uses a four-stage classification pipeline.

```mermaid
flowchart TD
    A["Raw Log Input"] --> B["Stage 1: Regex Rule Engine"]
    B --> C{"Matched?"}
    C -->|Yes| R["Rule-Based Classification"]
    C -->|No| D["Stage 2: Sentence-BERT"]
    D --> E["Calibrated ML Classifier"]
    E --> F{"Prediction Reliable?"}
    F -->|Yes| G["Classified Prediction"]
    F -->|No| H["Stage 3: DBSCAN Anomaly Analysis"]
    H --> I["Stage 4: LLM Few-Shot Fallback"]
    I --> J["LLM Suggested Prediction"]
    R --> K["Confidence & Severity Evaluation"]
    G --> K
    J --> K
    K --> L["Pipeline Result"]
```

### Stage 1 — Rule-Based Classification

Uses predefined regular expressions and deterministic patterns to identify known log signatures.

- Fast classification for recognized patterns.
- Handles known critical error signatures.
- Reduces unnecessary ML inference.
- Provides deterministic classification decisions.

### Stage 2 — Semantic Machine Learning

Uses the `all-MiniLM-L6-v2` Sentence-BERT model to convert log messages into semantic embeddings.

These embeddings are passed to a trained and calibrated machine learning classifier.

The classifier predicts probabilities across eight trainable log categories.

Calibration is performed using `CalibratedClassifierCV`, improving the reliability of predicted probabilities.

### Stage 3 — Anomaly Detection

Uses DBSCAN clustering to identify unusual patterns and group similar log events.

The system also calculates out-of-distribution (OOD) risk using cosine distances between the incoming log embedding and its nearest training embeddings.

This helps distinguish familiar patterns from logs that differ significantly from the training distribution.

### Stage 4 — LLM Few-Shot Fallback

When the conventional classification stages cannot confidently establish a category, an LLM-based fallback provides a suggested classification using few-shot examples.

LLM-generated predictions are explicitly marked:

- `llm_suggested = true`
- `needs_review = true`
- Confidence band capped at Medium.

LLM suggestions are never automatically treated as high-confidence classifications.

---

## 2. Explainable Confidence Scoring

One of SmartLog AI's central features is its interpretable confidence scoring mechanism.

Instead of relying on a classifier's raw probability alone, the platform combines four different measurements.

| Symbol | Description |
|---|---|
| `p` | Calibrated top-1 prediction probability |
| `m` | Margin between the top two predicted probabilities |
| `H` | Normalized Shannon entropy |
| `r` | Out-of-distribution risk |

All inputs are normalized to the range `[0, 1]`.

### OOD Risk Calculation

The system calculates the mean cosine distance to the five nearest training embeddings.

```text
d = mean cosine distance to 5 nearest training embeddings

r = clip((d - D50) / (D90 - D50), 0, 1)
```

Where:

- `D50` represents the median training-set distance.
- `D90` represents the 90th percentile training-set distance.
- Both values are stored in `artifacts/calibration.json`.

This creates a scale-free estimate of how unusual an incoming log is compared with the training distribution.

### Confidence Formula

The final confidence score is calculated as:

```text
confidence =
100 × p^0.55
    × (0.5 + 0.5 × m)^0.20
    × (1 - H)^0.15
    × (1 - 0.9 × r)^0.10
```

Each factor contributes to the final score:

- Probability measures the strength of the leading prediction.
- Margin measures separation between the leading classes.
- Entropy measures uncertainty across the predicted distribution.
- OOD risk penalizes unfamiliar patterns.

The formula is deliberately interpretable, allowing the platform to display individual score contributions rather than presenting confidence as an unexplained number.

### Confidence Bands

| Score | Band | Interpretation |
|---|---|---|
| ≥ 85 | High | Eligible for automatic handling |
| 60–84.99 | Medium | Requires review |
| < 60 | Low | Escalated to human review |

### Abstention Policy

The system abstains from assigning a normal category when:

```text
p < 0.35

OR

(r > 0.75 AND p < 0.60)
```

Abstained predictions are marked:

```text
category = unknown_anomaly
abstained = true
band = Low
```

OOD risk is treated as a confidence penalty and review signal rather than an unconditional rejection of otherwise confident predictions.

### Calibration Evaluation

Calibration is evaluated at two levels:

1. Calibrated top-1 class probability.
2. Final blended confidence score.

The following metrics are reported:

- Expected Calibration Error (ECE)
- Brier Score
- Negative Log-Likelihood (NLL)
- Reliability diagrams and calibration bins.

This allows the reliability of the underlying classifier and the final confidence mechanism to be evaluated separately.

---

## 3. Severity Assessment

SmartLog AI determines incident severity by combining log level, category-specific severity floors, and critical keyword detection.

```text
severity =
max(level_severity, category_floor, keyword_severity)
```

### Severity Mapping

| Input | Severity |
|---|---|
| INFO | Low |
| WARN | Medium |
| ERROR | High |
| CRITICAL | Critical |

### Category-Based Severity Floors

| Category | Minimum Severity |
|---|---|
| security_alert | High |
| database_error | High |
| payment_issue | High |
| resource_usage | Medium |
| user_action | Low |

### Keyword-Based Escalation

| Keywords | Severity |
|---|---|
| breach, unauthorized, compromised, ransomware | Critical |
| outage, down, timeout, disk full, 5xx, deadlock | High |

A confidence guard prevents uncertain predictions from automatically receiving Critical severity.

When confidence is below 60 and the calculated severity is Critical, severity is capped at High and `severity_unconfirmed = true` is recorded.

---

## 4. Real-Time Monitoring and Incident Management

The platform provides real-time visibility into incoming logs and incident activity.

Key capabilities include:

- Live log streaming.
- Real-time classification updates.
- Incident creation and status tracking.
- Alert generation and acknowledgement.
- Incident assignment and comments.
- Pipeline-stage event tracking.
- User-specific notifications.
- Historical log filtering and pagination.

Socket.IO is used to communicate live events between the backend and frontend.

### Supported Events

| Event | Purpose |
|---|---|
| `log.classified` | New classified log |
| `incident.created` | New incident |
| `incident.updated` | Incident modification |
| `alert.fired` | Alert triggered |
| `notification.sent` | User notification |
| `pipeline.stage` | Classification stage update |
| `upload.progress` | Upload processing progress |
| `demo.step` | Demo execution update |

---

## 5. Incident Correlation and Investigation

Individual log messages can be difficult to investigate in isolation.

SmartLog AI provides incident correlation to group related events into meaningful incidents.

Analysts can:

- View incident details.
- Track incident status.
- Assign incidents.
- Add investigation comments.
- Review associated logs.
- Generate PDF incident reports.
- Access daily incident reports.

---

## 6. Anomaly Explorer

The Anomaly Explorer provides visibility into unusual log patterns and clustering results.

Powered by DBSCAN, it supports:

- Discovering groups of similar log events.
- Identifying noise and unusual patterns.
- Exploring cluster distributions.
- Visualizing anomaly scatter plots.
- Re-clustering log embeddings.
- Assigning labels to discovered clusters.

---

## 7. Model Performance and Retraining

SmartLog AI includes model lifecycle management and performance evaluation.

The Model Performance section provides:

- Classification performance metrics.
- Calibration evaluation.
- ROC curves.
- Precision-Recall curves.
- Reliability diagrams.
- Model run history.
- Before-and-after retraining comparisons.

Retraining is performed independently from online inference.

Training scripts generate versioned artifacts, while the application loads the generated models.

Each retraining operation creates a new model run and artifact directory, allowing model versions to be compared.

---

## 8. Web Import

SmartLog AI supports importing logs directly from publicly accessible URLs.

Users can paste a URL containing log or error information and preview extracted log lines before ingestion.

### Processing Flow

```text
Public URL
    ↓
URL Validation
    ↓
Secure Fetching
    ↓
Content Extraction
    ↓
Log Line Filtering
    ↓
Preview
    ↓
Hybrid Classification Pipeline
    ↓
Optional Persistence and Correlation
```

### Security Restrictions

The web importer implements several protective restrictions:

- Only HTTP and HTTPS URLs are accepted.
- 10-second request timeout.
- 1 MB response-size limit.
- Maximum of three redirects.
- Respects `robots.txt`.
- Rejects loopback, private, link-local, and metadata IP addresses.
- Revalidates redirect destinations.
- Extracts plain-text and HTML log content.
- Removes duplicate lines.
- Limits extraction to 500 lines.

HTML extraction prioritizes `<pre>` and `<code>` elements before falling back to visible log-like lines.

**Limitations:** No crawling, JavaScript rendering, cookies, or authenticated pages. Only one URL is processed per request.

The resolve-then-connect validation is not complete protection against DNS rebinding. A production deployment should pin the resolved IP address during connection.

---

## 9. Human-in-the-Loop Feedback

SmartLog AI incorporates analyst feedback into its model improvement workflow.

Analysts can review predictions and submit corrections when classifications are inaccurate.

The platform maintains feedback records and summary statistics to support evaluation and future retraining.

This creates a continuous improvement cycle:

```mermaid
flowchart LR
    A["Log Classification"] --> B["Analyst Review"]
    B --> C["Feedback Submission"]
    C --> D["Feedback Dataset"]
    D --> E["Model Retraining"]
    E --> F["New Model Version"]
    F --> A
```

---

# System Architecture

SmartLog AI follows a modular client-server architecture with clearly separated application, machine learning, service, and storage layers.

```mermaid
flowchart TB
    subgraph CLIENT["Frontend"]
        SPA["React 19 SPA"]
        SOCKET["Socket.IO Client"]
    end

    subgraph BACKEND["FastAPI Backend"]
        API["REST API /api/v1"]
        WS["Socket.IO"]
        SERVICE["Service Layer"]
        PIPELINE["HybridPipeline"]
        SIM["Log Simulator"]
    end

    subgraph AI["AI and ML Layer"]
        RULE["Regex Engine"]
        SBERT["Sentence-BERT"]
        CLASSIFIER["Calibrated Classifier"]
        DBSCAN["DBSCAN"]
        LLM["LLM Provider"]
    end

    subgraph STORAGE["Storage and Artifacts"]
        DB[("SQLite Database")]
        ART["Model Artifacts"]
        DATA["Training Datasets"]
    end

    SPA --> API
    SOCKET <--> WS
    API --> SERVICE
    WS <--> SERVICE
    SERVICE --> PIPELINE
    SIM --> SERVICE

    PIPELINE --> RULE
    RULE --> SBERT
    SBERT --> CLASSIFIER
    CLASSIFIER --> DBSCAN
    DBSCAN --> LLM

    PIPELINE --> DB
    PIPELINE --> ART
    DATA --> SBERT
    SERVICE --> DB
```

## Core Design Principle: Single Classification Pipeline

Every log ingestion route uses the same classification entry point:

```python
HybridPipeline.classify(
    raw_text,
    ts,
    system,
    level
) -> PipelineResult
```

This includes:

- Individual log classification.
- Batch uploads.
- Web import.
- Log simulator.
- Demo mode.

The same immutable `PipelineResult` is used for persistence, frontend rendering, incident correlation, and alert processing.

This ensures consistent classification behaviour across all ingestion sources.

## Separation of Training and Inference

The architecture separates offline model training from online inference.

```text
backend/
├── ml/          # Training and evaluation scripts
└── app/
    └── ml/      # Model loading and inference
```

Training scripts generate model artifacts in `/artifacts`.

The application loads those artifacts for inference.

Retraining creates a new model version and artifact directory, followed by an in-process model replacement.

---

# Technology Stack

## Backend

| Technology | Purpose |
|---|---|
| Python 3.12 | Core programming language |
| FastAPI | REST API framework |
| SQLAlchemy 2.0 | ORM and database interaction |
| SQLite | Relational database |
| Pydantic v2 | Data validation |
| python-socketio | Real-time communication |
| JWT | Authentication |
| bcrypt | Password hashing |
| ReportLab | PDF generation |

## Artificial Intelligence and Machine Learning

| Technology | Purpose |
|---|---|
| Sentence Transformers | Semantic text embeddings |
| all-MiniLM-L6-v2 | Sentence embedding model |
| scikit-learn | Machine learning and evaluation |
| CalibratedClassifierCV | Probability calibration |
| DBSCAN | Density-based anomaly clustering |
| LLM Provider | Few-shot classification fallback |
| NumPy | Numerical computation |

## Frontend

| Technology | Purpose |
|---|---|
| React 19 | User interface |
| Vite | Development and build tooling |
| TypeScript | Type safety |
| Tailwind CSS v4 | Styling |
| TanStack Query | Server-state management |
| Recharts | Data visualization |
| Socket.IO Client | Real-time updates |
| Framer Motion | UI animations |
| Lucide React | Icons |

---

# Database Architecture

SmartLog AI uses SQLite with SQLAlchemy 2.0 for persistent storage.

The database supports:

- User accounts and roles.
- Authentication and session management.
- Classified log predictions.
- Incident records.
- Incident comments and assignments.
- Alerts and notifications.
- Analyst feedback.
- Model runs and evaluation metrics.
- Classification rules.
- Application settings.
- Audit records.
- API key management.
- Upload history and results.

Refer to [`docs/02-DB-SCHEMA.md`](docs/02-DB-SCHEMA.md) for the complete database schema, including tables, columns, indexes, relationships, and constraints.

---

# API Documentation

All backend REST endpoints are organized under:

```text
/api/v1
```

| Module | Endpoints |
|---|---|
| Authentication | `/auth/register`, `/auth/login`, `/auth/me`, `/auth/refresh` |
| Users | `/users`, `/users/{id}/role` |
| Logs | `/logs`, `/logs/{id}`, `/logs/classify`, `/logs/ingest` |
| Uploads | `/uploads`, `/uploads/{id}`, `/uploads/{id}/results` |
| Web Import | `/web/preview`, `/web/ingest` |
| Incidents | `/incidents`, `/incidents/{id}`, `/incidents/{id}/comments` |
| Feedback | `/feedback`, `/feedback/summary` |
| Anomalies | `/anomalies/clusters`, `/anomalies/recluster`, `/anomalies/scatter` |
| Models | `/models/metrics`, `/models/runs`, `/models/retrain`, `/models/curve` |
| Rules | `/rules` |
| Alerts | `/alerts`, `/alerts/{id}/ack` |
| Analytics | `/analytics/overview`, `/timeseries`, `/heatmap`, `/pipeline-stages`, `/categories`, `/severity`, `/latency` |
| Chat | `/chat`, `/chat/sessions` |
| Administration | `/admin/settings`, `/admin/reset-demo`, `/admin/audit`, `/admin/api-keys` |
| Demo | `/demo/start`, `/demo/stop`, `/demo/status` |
| Operations | `/health`, `/ready` |

Interactive API documentation is available through FastAPI Swagger UI at:

```text
/docs
```

---

# Authentication and Role-Based Access Control

SmartLog AI implements JWT-based authentication and role-based access control (RBAC).

### Supported Roles

| Role | Permissions |
|---|---|
| Viewer | Read-only access to analytics, logs, and incidents |
| Analyst | Viewer permissions + classification, feedback, comments, incident status, and rule management |
| Admin | Analyst permissions + user management, settings, demo reset, and model retraining |

### Security Implementation

- JWT-based authentication.
- Password hashing using bcrypt.
- Role-specific API permissions.
- Protected application routes.
- Authorization checks through FastAPI dependencies.
- `require_role()` enforcement on mutating endpoints.
- Role-aware Socket.IO event rooms.
- Admin audit logging.

Mutating API permissions are validated through RBAC tests.

---

# Getting Started

## Prerequisites

- Python 3.12
- Node.js and npm
- Git

## Clone the Repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd SmartLog-AI
```

## Backend Setup

```bash
cd backend

python -m venv .venv
```

Activate the virtual environment.

**Windows PowerShell:**

```powershell
.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
source .venv/bin/activate
```

Install backend dependencies:

```bash
pip install -r requirements.txt
```

Configure the backend environment variables using the provided environment template.

Start the FastAPI server using the project's configured application entry point.

The API documentation is accessible at:

```text
http://localhost:8000/docs
```

## Frontend Setup

```bash
cd frontend

npm install
npm run dev
```

Open the local development URL printed by Vite.

**Note:** Configure the backend URL and other required environment variables according to the project's environment template. Run the model training and artifact-generation scripts before starting inference if the required artifacts are not already available.

---

# Project Documentation

Detailed design and implementation documentation is maintained in the `docs/` directory.

| Document | Description |
|---|---|
| [Architecture](docs/01-ARCHITECTURE.md) | System architecture, AI pipeline, confidence formula, API design, and non-functional requirements |
| [Database Schema](docs/02-DB-SCHEMA.md) | Complete database design, tables, columns, indexes, and constraints |
| [Roadmap](docs/03-ROADMAP.md) | Development milestones, implementation details, acceptance criteria, and setup commands |

---

# Testing and Quality Assurance

The project includes testing across its core components.

Testing areas include:

- Data generation and preprocessing.
- ML pipeline classification.
- Confidence scoring and calibration.
- Anomaly detection.
- API functionality.
- Authentication and authorization.
- RBAC enforcement.
- Log ingestion consistency.
- Classification result persistence.

Tests can be executed using the project's configured test suite.

---

# Design Philosophy

SmartLog AI is built around four important principles:

**1. Reliability over blind automation**

Predictions are evaluated using calibrated probabilities, uncertainty measurements, and OOD risk.

**2. Explainability over black-box decisions**

Each classification maintains a decision trail, allowing users to understand how the system arrived at a prediction.

**3. Consistency across ingestion sources**

Every ingestion route uses the same classification pipeline.

**4. Human oversight over unrestricted AI decisions**

Uncertain classifications and all LLM-generated suggestions remain subject to human review.

---

# Future Scope

Potential extensions include:

- Distributed log ingestion and streaming.
- PostgreSQL-based production storage.
- Advanced temporal anomaly detection.
- Multi-tenant enterprise deployment.
- More sophisticated incident correlation.
- Continuous model evaluation and drift monitoring.
- Scalable background processing.
- Integration with external observability platforms.

---

# Project Information

**Project:** SmartLog AI

**Domain:** Artificial Intelligence · Machine Learning · Log Analytics · AIOps

**Architecture:** Hybrid AI Classification Pipeline

**Backend:** Python · FastAPI

**Frontend:** React · TypeScript

**Database:** SQLite · SQLAlchemy

**ML:** Sentence-BERT · scikit-learn · DBSCAN

**Communication:** REST API · Socket.IO

---

<p align="center">

### SmartLog AI

**Turning raw system logs into intelligent incident insights.**

</p>
