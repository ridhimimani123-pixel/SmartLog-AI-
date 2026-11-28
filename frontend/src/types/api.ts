/** Shapes mirrored from the backend OpenAPI (/openapi.json), Phase 3. */

export type Role = 'admin' | 'analyst' | 'viewer'

/** components.schemas.UserOut */
export interface User {
  id: number
  email: string
  full_name: string
  role: Role
  is_active: boolean
  avatar_color?: string | null
  created_at: string
  last_login_at?: string | null
}

/** components.schemas.TokenOut */
export interface TokenResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  user: User
}

/** components.schemas.LoginIn */
export interface LoginInput {
  email: string
  password: string
}

/** components.schemas.RegisterIn */
export interface RegisterInput {
  full_name: string
  email: string
  password: string
}

/** components.schemas.RefreshIn */
export interface RefreshInput {
  refresh_token: string
}

export interface ApiErrorBody {
  detail?: string | { msg?: string; loc?: (string | number)[] }[] | unknown
  message?: string
}

/** Shapes mirrored from POST /api/v1/logs/classify (Phase 3 pipeline result). */
export type LogLevel = 'INFO' | 'WARN' | 'ERROR' | 'CRITICAL'

export interface ClassifyInput {
  text: string
  /** Omit to let the API read the level from the line (falls back to ERROR). */
  level?: LogLevel
  system?: string
  persist?: boolean
}

export interface ClassifyTop3 {
  category: string
  probability: number
}

export interface ClassifyRule {
  rule_id: string
  category: string
  severity: string
  specificity: string
  description: string
  matched_text: string
  probability: number
}

export interface SimilarLog {
  id: string
  text: string
  category: string
  distance: number
}

export interface StageTrace {
  stage: string
  name: string
  status: string
  detail: string
  latency_ms: number
}

export interface TokenContribution {
  token: string
  position: number
  delta: number
}

export interface ClassifyExplanation {
  baseline_probability: number
  supporting: TokenContribution[]
  opposing: TokenContribution[]
  scanned: number
}

export interface ClassifyResult {
  raw_text: string
  normalized: string
  tokens: string[]
  category: string
  confidence: number
  band: string
  severity: string
  severity_unconfirmed: boolean
  stage_used: string
  abstained: boolean
  needs_review: boolean
  llm_suggested: boolean
  probability: number
  margin: number
  entropy: number
  ood_distance: number
  ood_risk: number
  top3: ClassifyTop3[]
  rule: ClassifyRule | null
  similar: SimilarLog[]
  cluster: Record<string, unknown> | null
  explanation: ClassifyExplanation | null
  trail: StageTrace[]
  latency_ms: number
  model_version: string
  rules_version: string
}

export interface ClassifyResponse {
  log_id: number | null
  prediction_id: number | null
  result: ClassifyResult
}

/* --------------------------------------------------------------- alerts/rules */

export interface AlertCondition {
  category?: string
  system?: string
  severity_min?: Severity
  count?: number
  window_seconds?: number
  spike?: boolean
}

export type AlertChannel = 'email' | 'slack' | 'pagerduty'

export interface AlertRule {
  id: number
  name: string
  description: string | null
  enabled: boolean
  condition: AlertCondition
  channels: AlertChannel[]
  created_by: number | null
  created_at: string
  updated_at: string
  last_fired_at: string | null
}

export interface FiredAlert {
  id: number
  rule_id: number
  rule: string
  incident_id: number | null
  message: string
  severity: string
  matched_count: number
  status: string
  fired_at: string
  acked_by: number | null
  meta: Record<string, unknown>
}

export interface NotificationRecord {
  id: number
  alert_id: number
  channel: string
  recipient: string
  status: string
  payload: Record<string, unknown>
  sent_at: string
}

/* --------------------------------------------------------------------- chat */

export interface ChatCitation {
  incident_id: number
  code: string
  snippet: string
}

export interface ChatSessionSummary {
  id: number
  title: string
  created_at: string
}

export interface ChatMessageRecord {
  id: number
  role: string
  content: string
  citations: ChatCitation[]
  latency_ms: number | null
  created_at: string
}

export interface ChatSessionDetail {
  id: number
  title: string
  messages: ChatMessageRecord[]
}

export interface ChatAnswer {
  session_id: number
  message_id: number
  answer: string
  citations: ChatCitation[]
  provider: string
  label: string
  latency_ms: number
}

/* --------------------------------------------------------------------- demo */

export type DemoStepStatus = 'pending' | 'running' | 'done' | 'failed' | 'stopped'

export interface DemoStepState {
  key: string
  label: string
  description: string
  status: DemoStepStatus
  detail: string
}

export interface DemoStatus {
  running: boolean
  stopped: boolean
  error: string | null
  started_at: string | null
  finished_at: string | null
  current: number
  logs_written: number
  alert_id: number | null
  incident_id: number | null
  unseen_category: string | null
  steps: DemoStepState[]
  delay_seconds: number
}

/* -------------------------------------------------------------------- admin */

export interface AdminSetting {
  key: string
  value: unknown
  updated_at: string
}

export interface AuditEntry {
  id: number
  user_id: number | null
  email: string | null
  action: string
  entity_type: string | null
  entity_id: number | string | null
  meta: Record<string, unknown>
  ip: string | null
  created_at: string
}

export interface JobRecord {
  id: number
  kind: string
  status: string
  progress: number
  payload: Record<string, unknown>
  result: Record<string, unknown>
  error: string | null
  started_at: string | null
  finished_at: string | null
}

export interface ModelRunRecord {
  id: number
  version: string
  trained_at: string
  n_train: number
  n_test: number
  n_feedback_rows: number
  accuracy: number
  macro_f1: number
  weighted_f1: number
  ece: number
  brier: number
  top3_accuracy: number
  calibration_method: string
  artifact_dir: string
  is_active: boolean
  notes: string | null
  per_class: ClassMetric[]
}

/* ------------------------------------------------------------------ incidents */

/** components.schemas.IncidentPatch accepts these three states. */
export type IncidentStatus = 'open' | 'investigating' | 'resolved'
export type Severity = 'Low' | 'Medium' | 'High' | 'Critical'
export type Band = 'high' | 'medium' | 'low'

export interface RemediationItem {
  text: string
  done: boolean
}

/** GET /api/v1/incidents items (app.services.incidents.incident_to_dict) */
export interface Incident {
  id: number
  code: string
  title: string
  status: string
  severity: string
  category: string
  window_start: string
  window_end: string
  services: string[]
  log_count: number
  avg_confidence: number
  root_cause: string | null
  remediation: RemediationItem[]
  assignee_id: number | null
  origin: string
  created_at: string
  updated_at: string
  resolved_at: string | null
  comment_count: number
}

export interface IncidentLogEntry {
  log_id: number
  ts: string
  service: string
  level: string
  raw_text: string
  category: string | null
  severity: string | null
  confidence: number | null
}

export interface IncidentComment {
  id: number
  body: string
  user_id: number | null
  author: string
  created_at: string
}

/** GET /api/v1/incidents/{id} */
export interface IncidentDetail extends Incident {
  logs: IncidentLogEntry[]
  comments: IncidentComment[]
  affected_services: string[]
  /** Provider recorded for the stored summary (e.g. "mock"). */
  summary_provider?: string | null
}

export interface IncidentListResponse {
  items: Incident[]
  total: number
  page: number
  size: number
}

/* -------------------------------------------------------------------- uploads */

export interface UploadSummary {
  categories: Record<string, number>
  severities: Record<string, number>
  avg_confidence: number
  duration_seconds: number
}

/** GET /api/v1/uploads items */
export interface UploadRecord {
  id: number
  filename: string
  size_bytes: number
  rows_total: number
  rows_ok: number
  rows_failed: number
  status: string
  summary: UploadSummary | null
  error: string | null
  created_at: string
  finished_at: string | null
}

export interface UploadListResponse {
  items: UploadRecord[]
  total: number
  page: number
  size: number
}

export interface UploadResultRow {
  log_id: number
  raw_text: string
  level: string
  category: string
  severity: string
  confidence: number
  band: string
  abstained: boolean
}

export interface UploadResultsResponse {
  upload: UploadRecord
  items: UploadResultRow[]
  total: number
  page: number
  size: number
}

/* ---------------------------------------------------------------- web import */

/** POST /api/v1/web/preview · POST /api/v1/web/ingest provenance block */
export interface WebProvenance {
  url: string
  requested_url: string
  fetched_at: string
  content_type: string
  robots_allowed: boolean
}

export interface WebPreviewResponse extends WebProvenance {
  line_count: number
  lines: string[]
}

export interface WebIngestItem {
  log_id: number | null
  raw_text: string
  level: string
  category: string
  severity: string
  confidence: number
  band: string
  abstained: boolean
}

export interface WebIngestSummary {
  categories: Record<string, number>
  severities: Record<string, number>
  bands: Record<string, number>
  abstained: number
  avg_confidence: number
  duration_seconds: number
}

export interface WebCreatedIncident {
  id: number
  code: string
  title: string
  severity: string
  category: string
  log_count: number
}

export interface WebIngestResponse extends WebProvenance {
  line_count: number
  rows_total: number
  rows_ok: number
  rows_failed: number
  persisted: boolean
  summary: WebIngestSummary
  abstained: number
  incidents: WebCreatedIncident[]
  items: WebIngestItem[]
}

/** Socket.IO "upload.progress" payload */
export interface UploadProgress {
  upload_id: number
  processed: number
  total: number
  percent: number
}

/* ------------------------------------------------------------------- feedback */

export interface FeedbackSummary {
  total: number
  by_action: Record<string, number>
  corrections_by_category: Record<string, number>
  pending_for_retrain: number
}

/* ------------------------------------------------------------------ anomalies */

export interface ClusterRun {
  id: number
  eps: number
  min_samples: number
  n_clusters: number
  noise_ratio: number
  silhouette: number | null
  created_at: string
}

export interface ClusterInfo {
  id: number
  label: number
  name: string | null
  summary: string | null
  size: number
  is_noise: boolean
  centroid: number[]
  top_terms: string[]
  user_labeled: boolean
  mapped_category: string | null
}

export interface ClustersResponse {
  run: ClusterRun | null
  clusters: ClusterInfo[]
}

export interface ScatterPoint {
  log_id: number
  x: number
  y: number
  cluster_id: number
  cluster_label: number
  cluster_name: string | null
  is_noise: boolean
  category: string
  confidence: number
  text: string
}

export interface ScatterResponse {
  run_id: number
  eps?: number
  min_samples?: number
  points: ScatterPoint[]
}

/* ---------------------------------------------------------- model performance */

/** Verbatim shapes from artifacts/metrics.json via GET /api/v1/models/metrics. */
export interface ClassMetric {
  category: string
  precision: number
  recall: number
  f1: number
  support: number
}

export interface ReliabilityBin {
  lower: number
  upper: number
  confidence: number
  accuracy: number
  count: number
  gap: number
  share: number
}

export interface RocPrEntry {
  auc: number
  average_precision: number
  /** [[fpr, tpr], ...] */
  roc: number[][]
  /** [[recall, precision], ...] */
  pr: number[][]
}

export interface BaselineMetric {
  name: string
  accuracy: number
  coverage: number
  macro_f1: number
  macro_precision: number
  macro_recall: number
  n: number
}

export interface GateResult {
  passed: boolean
  target: string | number
  value: string | number | Record<string, number>
  note?: string
}

export interface ModelMetrics {
  generated_at: string
  revision: Record<string, string | number>
  model: {
    classifier: string
    embedding_model: string
    classes: string[]
    n_train: number
    n_val: number
    n_pool: number
    calibration_method: string
    calibration_candidates: Record<string, { validation_accuracy: number; validation_ece: number }>
    ood?: Record<string, number | string>
  }
  dataset: {
    total: number
    train_pool: number
    test: number
    unseen: number
    stats?: Record<string, unknown>
  }
  test: {
    n: number
    accuracy: number
    macro_f1: number
    top3_accuracy: number
    top3_hybrid_accuracy: number
    abstain_rate: number
    coverage: number
    nll: number
    ece: {
      calibrated: number
      confidence: number
      calibrated_scope?: string
      confidence_scope?: string
      confidence_rows?: number
    }
    brier: { calibrated: number; confidence: number }
    ece_per_class: Record<string, number>
    labels: string[]
    confusion_matrix: number[][]
    per_class: ClassMetric[]
    reliability: { calibrated: ReliabilityBin[]; confidence: ReliabilityBin[] }
    confidence_histogram: { edges: number[]; correct: number[]; incorrect: number[] }
    roc_pr: Record<string, RocPrEntry>
    stage_usage: Record<string, number>
    latency_ms: { mean: number; p50: number; p95: number }
    answered: { accuracy: number; macro_f1: number; n: number; scope: string }
  }
  unseen: {
    n: number
    abstain_rate: number
    latency_ms: { mean: number; p50: number; p95: number }
    per_family: Record<string, { n: number; abstained: number; abstain_rate: number }>
  }
  baselines: BaselineMetric[]
  gates: Record<string, GateResult>
  llm_stage: { provider: string; labels_produced: number; note: string }
  dbscan: { eps_source: string; test: Record<string, unknown>; unseen: Record<string, unknown> }
  novelty_sensitivity: {
    default_id: string
    p_threshold: number
    ood_probability_cap: number
    note: string
    levels: {
      id: string
      label: string
      risk_threshold: number
      is_default: boolean
      test_abstain_rate: number
      test_coverage: number
      test_answered_accuracy: number
      unseen_abstain_rate: number
    }[]
  }
  reliability_sums: Record<string, number>
  plots: string[]
  runtime_seconds: number
}
