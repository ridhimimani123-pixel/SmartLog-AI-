# SmartLog AI — Database Schema (Phase 1)

Engine: SQLite (WAL). ORM: SQLAlchemy 2.0 (`Mapped[...]` / `mapped_column`). Models live in `backend/app/db/models/`.
Conventions: `id INTEGER PRIMARY KEY`; timestamps stored **UTC**, naive; JSON columns are `TEXT` validated by Pydantic v2 before write; enums are `TEXT` with a Python-side `Literal`/`Enum` plus a DB `CHECK`; every FK has `ondelete` behavior stated.

---

## 1. ER overview

```mermaid
erDiagram
  users ||--o{ api_keys : owns
  users ||--o{ audit_logs : performs
  users ||--o{ incidents : "assigned to"
  users ||--o{ feedback : gives
  users ||--o{ chat_sessions : opens
  users ||--o{ uploads : imports

  systems ||--o{ logs : groups
  uploads ||--o{ logs : batches
  logs ||--|| predictions : "classified as"
  model_runs ||--o{ predictions : "produced by"
  model_runs ||--o{ model_class_metrics : reports

  incidents ||--o{ incident_logs : contains
  logs ||--o{ incident_logs : belongs
  incidents ||--o{ incident_comments : has
  incidents ||--o{ alerts : triggers

  cluster_runs ||--o{ clusters : produces
  clusters ||--o{ cluster_members : contains
  logs ||--o{ cluster_members : "mapped in"

  alert_rules ||--o{ alerts : fire
  alerts ||--o{ notifications : sends

  chat_sessions ||--o{ chat_messages : contains
```

---

## 2. Identity & access

### `users`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| email | str(255) | UNIQUE NOT NULL, lowercased |
| hashed_password | str(255) | NOT NULL (bcrypt) |
| full_name | str(120) | NOT NULL |
| role | str(16) | NOT NULL, CHECK in (`admin`,`analyst`,`viewer`), default `viewer` |
| is_active | bool | NOT NULL default 1 |
| avatar_color | str(16) | nullable, deterministic from email for the UI |
| created_at | dt | NOT NULL default now |
| last_login_at | dt | nullable |

No accounts are seeded by default. The first admin is created on first start from `ADMIN_EMAIL` and `ADMIN_PASSWORD` when both are set and no user exists yet.

### `api_keys`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| user_id | int | FK users.id ON DELETE CASCADE, indexed |
| name | str(80) | NOT NULL |
| prefix | str(12) | NOT NULL (lookup, e.g. `slk_live_ab12`) |
| key_hash | str(128) | NOT NULL (sha256 of full key; full key shown once) |
| created_at / last_used_at / revoked_at | dt | last_used/revoked nullable |

### `audit_logs`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| user_id | int | FK users.id ON DELETE SET NULL, nullable (system actions) |
| action | str(64) | NOT NULL, e.g. `incident.resolve`, `settings.update` |
| entity_type | str(40) | NOT NULL |
| entity_id | str(40) | nullable |
| meta | text(JSON) | NOT NULL default `{}` |
| ip | str(45) | nullable |
| created_at | dt | NOT NULL, **indexed** |

---

## 3. Logs & classification

### `systems`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| key | str(24) | UNIQUE NOT NULL (`crm`,`hrms`,`billing`,`cloud`) |
| name | str(60) | NOT NULL |
| color | str(16) | NOT NULL (heatmap/labels) |

### `uploads`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| user_id | int | FK users.id ON DELETE CASCADE |
| filename | str(255) | NOT NULL |
| size_bytes | int | NOT NULL |
| rows_total / rows_ok / rows_failed | int | default 0 |
| status | str(16) | CHECK in (`queued`,`running`,`done`,`failed`) |
| summary | text(JSON) | nullable — category counts, severity counts, avg confidence, duration |
| error | text | nullable |
| created_at / finished_at | dt | finished nullable |

### `logs`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| ts | dt | NOT NULL, **indexed** |
| system_id | int | FK systems.id, **index `(system_id, ts)`** |
| service | str(80) | NOT NULL, indexed in `(service, ts)` |
| host | str(80) | nullable |
| level | str(10) | NOT NULL, CHECK in (`INFO`,`WARN`,`ERROR`,`CRITICAL`), indexed |
| raw_text | text | NOT NULL |
| normalized_text | text | NOT NULL (Stage 0 output, stored for search + retrain) |
| masked | text(JSON) | NOT NULL — `{timestamp, ip, uuid, hex, number, emails}` originals for the Playground's "raw → normalized" diff |
| source | str(16) | CHECK in (`simulator`,`upload`,`manual`,`dataset`), default `manual` |
| ingest_batch_id | int | FK uploads.id ON DELETE SET NULL, nullable, indexed |
| created_at | dt | NOT NULL default now |

### `predictions` (one row per classified log — the UI never recomputes)
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| log_id | int | FK logs.id ON DELETE CASCADE, **UNIQUE** |
| model_run_id | int | FK model_runs.id, nullable (null = rule-only/abstain before first model) |
| category | str(32) | NOT NULL, indexed with confidence |
| severity | str(10) | NOT NULL |
| confidence | float | NOT NULL (0–100) |
| band | str(8) | CHECK in (`high`,`medium`,`low`) |
| abstained | bool | NOT NULL default 0 |
| top3 | text(JSON) | `[{"category":…,"probability":…}]` ×3 |
| p1 / margin / entropy / ood_distance / ood_risk | float | NOT NULL |
| stage_used | str(12) | CHECK in (`regex`,`ml`,`dbscan`,`llm`,`abstain`) |
| rule_id | str(48) | nullable |
| stage_trail | text(JSON) | one object per stage: verdict, reason, latency_ms |
| token_contributions | text(JSON) | `[{"token":…,"delta":…,"direction":"for|against"}]` |
| similar_logs | text(JSON) | `[{"log_id":…,"text":…,"category":…,"similarity":…}]` |
| cluster_id | int | FK clusters.id ON DELETE SET NULL, nullable |
| llm | text(JSON) | nullable `{explanation, remediation[], provider, latency_ms}` |
| severity_unconfirmed | bool | default 0 |
| latency_ms | float | NOT NULL |
| created_at | dt | NOT NULL |

Indexes: `(category, confidence)`, `(band)`, `(created_at)`.

---

## 4. Incidents & human feedback

### `incidents`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| code | str(12) | UNIQUE NOT NULL (`INC-0001`) |
| title | str(200) | NOT NULL (generated from dominant category + services) |
| status | str(16) | CHECK in (`open`,`investigating`,`resolved`), default `open`, indexed |
| severity | str(10) | NOT NULL, indexed |
| category | str(32) | NOT NULL |
| window_start / window_end | dt | NOT NULL, `(window_start)` indexed |
| services | text(JSON) | NOT NULL `["billing-api","payments-worker"]` |
| log_count | int | NOT NULL |
| avg_confidence | float | NOT NULL |
| root_cause | text | nullable — AI generated, editable by analyst |
| remediation | text(JSON) | checklist `[{"text":…,"done":false}]` |
| assignee_id | int | FK users.id ON DELETE SET NULL, nullable |
| origin | str(12) | CHECK in (`simulator`,`correlation`,`demo`,`manual`) |
| first_log_id / last_log_id | int | nullable |
| created_at / updated_at | dt | NOT NULL |
| resolved_at | dt | nullable |

### `incident_logs`
| column | type | constraints |
| --- | --- | --- |
| incident_id | int | FK incidents.id ON DELETE CASCADE, PK part |
| log_id | int | FK logs.id ON DELETE CASCADE, PK part, indexed |
| added_at | dt | NOT NULL |

### `incident_comments`
`id`, `incident_id` (FK CASCADE, indexed), `user_id` (FK SET NULL), `body` text NOT NULL, `created_at`.

### `feedback` (source of truth for retraining)
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| log_id | int | FK logs.id ON DELETE CASCADE, nullable |
| incident_id | int | FK incidents.id ON DELETE SET NULL, nullable |
| user_id | int | FK users.id ON DELETE SET NULL, nullable |
| action | str(12) | CHECK in (`confirm`,`correct`) |
| predicted_category / corrected_category | str(32) | corrected nullable for `confirm` |
| predicted_severity / corrected_severity | str(10) | corrected nullable |
| note | text | nullable |
| used_in_model_run_id | int | FK model_runs.id ON DELETE SET NULL, nullable |
| created_at | dt | NOT NULL |

A CHECK ensures at least one of `log_id` / `incident_id` is present.

---

## 5. Model runs, clusters

### `model_runs`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| version | str(24) | UNIQUE NOT NULL (`v1`, `v2-feedback-3`) |
| trained_at | dt | NOT NULL |
| n_train / n_test / n_feedback_rows | int | NOT NULL |
| accuracy / macro_f1 / weighted_f1 / ece / brier / top3_accuracy | float | NOT NULL |
| calibration_method | str(12) | `sigmoid` \| `isotonic` (the winner) |
| artifact_dir | str(255) | NOT NULL (relative to `/artifacts`) |
| is_active | bool | NOT NULL default 0, **partial-unique: only one active** |
| notes | text | nullable |

### `model_class_metrics`
PK (`model_run_id`, `category`); columns `precision`, `recall`, `f1`, `support`.

### `cluster_runs`
`id`, `eps` float, `min_samples` int, `n_clusters` int, `noise_ratio` float, `silhouette` float nullable, `created_at`. Lets the eps/min_samples slider re-cluster and keep history.

### `clusters`
`id`, `run_id` (FK cluster_runs CASCADE, indexed), `label` int (DBSCAN label, `-1` = noise), `name` str(120) nullable (LLM or user), `summary` text nullable, `size` int, `is_noise` bool, `centroid` text(JSON) 2-D, `top_terms` text(JSON), `user_labeled` bool, `mapped_category` str(32) nullable.

### `cluster_members`
PK (`cluster_id`, `log_id`); `distance` float nullable.

---

## 6. Rules, alerts, chat, settings, jobs

### `alert_rules`
| column | type | constraints |
| --- | --- | --- |
| id | int | PK |
| name | str(120) | NOT NULL |
| description | text | nullable |
| enabled | bool | default 1 |
| condition | text(JSON) | `{category?, severity_min?, system?, count, window_seconds}` |
| channels | text(JSON) | `["email","slack","pagerduty"]` |
| created_by | int | FK users.id SET NULL |
| created_at / updated_at | dt | NOT NULL |
| last_fired_at | dt | nullable |

### `alerts`
`id`, `rule_id` (FK CASCADE, indexed), `incident_id` (FK SET NULL, nullable), `message` text, `severity` str(10), `matched_count` int, `status` str(8) (`open`,`acked`,`resolved`), `fired_at` dt indexed, `acked_by` FK users SET NULL nullable, `meta` text(JSON).

### `notifications`
`id`, `alert_id` (FK CASCADE, indexed), `channel` str(12) (`email`,`slack`,`pagerduty`), `recipient` str(255), `status` str(12) (`simulated`,`failed`), `payload` text(JSON), `sent_at` dt.

### `chat_sessions` / `chat_messages`
`sessions`: `id`, `user_id` (FK CASCADE, indexed), `title` str(160), `created_at`.
`messages`: `id`, `session_id` (FK CASCADE, indexed), `role` str(10) (`user`,`assistant`), `content` text, `citations` text(JSON) `[{"incident_id":…,"code":…,"snippet":…}]`, `latency_ms` float nullable, `created_at`.

### `llm_calls`
`id`, `task` str(32), `provider` str(32), `model` str(64), `prompt_preview` str(500), `latency_ms` float, `tokens_in`/`tokens_out` int nullable, `ok` bool, `incident_id`/`log_id` nullable, `created_at` indexed.

### `settings`
`key` PK str(64), `value` text(JSON), `updated_by` FK users SET NULL nullable, `updated_at` dt.
Keys: `confidence_bands`, `confidence_weights`, `ood_threshold`, `abstain_probability`, `dbscan_params`, `llm_provider`, `simulator_params`, `theme_default`, `category_floors`.

### `jobs`
`id`, `kind` str(16) (`simulator`,`upload`,`retrain`,`demo`,`recluster`), `status` str(12) (`queued`,`running`,`done`,`failed`,`cancelled`), `progress` float, `payload` text(JSON), `result` text(JSON), `error` text, `started_at`/`finished_at` dt nullable. Gives the UI durable progress and a clean shutdown story.

---

## 7. Data volume & maintenance

Seed: 9,000 logs + 9,000 predictions + ~350 incidents + ~25 rules/alerts ≈ 15 MB SQLite. Every analytics query is index-backed; time buckets use SQLite `strftime` grouping rather than Python loops.

`POST /admin/reset-demo` truncates `logs, predictions, incidents, incident_logs, incident_comments, alerts, notifications, chat_*`, keeps `users`, `settings`, `model_runs`, `alert_rules`, and reseeds a 200-log starter window — so the demo restarts clean in ~2 s without losing the trained model.

SQLite pragmas set on connect: `journal_mode=WAL`, `foreign_keys=ON`, `synchronous=NORMAL`, `busy_timeout=5000`.
