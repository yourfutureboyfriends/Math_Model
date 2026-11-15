/**
 * Response shapes of the ML operations, data-contract, job and decision endpoints (api/routers/ml_platform.py,
 * api/ml/operations.py, docs/ML_OPERATIONS.md). Only fields the frontend reads are typed; fields the backend may
 * omit are optional or nullable. Free-form evidence stays `Record<string, unknown>` and is rendered as text.
 */

// ── /ml/ops/status, /ml/ops/incidents, /ml/ops/schedules, /ml/ops/reliability, /ml/backups ──
export interface OpsComponent {
  key: string; label: string; status: string; detail: string; essential: boolean; link: string;
  evidence?: { job?: string | null } & Record<string, unknown>;
}
export interface OpsStatusResponse { overall: string; checked_at: string; note: string; components: OpsComponent[] }

export interface Incident {
  key: string; title: string; severity: string; state: string; resolution?: string | null;
  first_seen: string; last_seen: string; occurrences: number; evidence: Record<string, unknown>;
  affected: string[]; action: string;
}
export interface IncidentsResponse { incidents: Incident[] }

export interface ScheduleDecision { slot: string; attempt: number | string; state: string; reason?: string | null }
export interface CollectionOutcome {
  job?: string | null; slot?: string | null; label: string; at?: string | null; outcome: string; new_receipts?: number | null;
  revisions?: number | null; quality_failures?: number | null; detail?: string | null;
  older_inputs?: { source: string; reason?: string | null }[];
}
export interface CollectionWait { since: string; resolved_at?: string | null; pending: string[]; latest_permitted?: string | null; resolution?: string | null }
export interface Schedule {
  id: string; label: string; cadence: string; catch_up_hours: number; retries: number; current_slot: string;
  last_success?: string | null; next_due?: string | null; missed: number; history: ScheduleDecision[];
  waiting?: CollectionWait | null; outcomes?: CollectionOutcome[];
}
export interface SchedulesResponse { policy: string; schedules: Schedule[] }

export interface ReliabilityMetric { value: number | null; n?: number | null; target?: number | string | null; meets_target?: boolean | null }
export interface ReliabilityResponse {
  observation: { from: string; to: string; days: number } | null; sufficient: boolean; note: string;
  metrics: Record<string, ReliabilityMetric>;
}
export interface BackupsResponse { backups: { name: string; files: number; verified: boolean | null }[]; restore: string }

// ── /ops/summary ──
export interface OpsRouteStat { route: string; requests: number; errors_5xx: number; errors_4xx: number; p50_ms: number; p95_ms: number }
export interface OpsWindow {
  process_started?: string | null; window_from?: string | null; route_note?: string;
  providers?: Record<string, number>; cache?: Record<string, number>; alert_deliveries?: Record<string, number>;
  coverage?: { registry_cache?: { hits?: number; misses?: number }; private_registries_configured?: string[] };
  collection?: { outcomes?: string[]; waiting?: boolean };
  routes?: OpsRouteStat[];
}
export interface OpsSummaryResponse { note: string; current: OpsWindow; restarts: { started: string }[] }

// ── /ml/data/readiness ──
export type ReadinessLevel = 'development' | 'shadow' | 'production';
export interface ReadinessInput {
  key: string; availability: string;
  coverage: { from?: string | null; to?: string | null; months_behind?: number | null };
  receipts: { months_of_recorded_vintages: number; since?: string | null; revisions: number };
}
export interface TaskReadiness {
  task: string; title: string; supports: Record<ReadinessLevel, boolean>;
  blocking: Record<ReadinessLevel, { input: string; reason: string; action: string }[]>;
  inputs: ReadinessInput[]; contract: { run?: string | null };
}
export interface ReadinessResponse { tasks: TaskReadiness[]; judged_at: string; note: string }

// ── /ml/jobs, /ml/jobs/{id}, /ml/jobs/{id}/log, POST /ml/jobs, POST /ml/jobs/{id}/cancel ──
export interface MlJob {
  id: string; kind?: string; label: string; state: string; stage?: string | null; progress?: number | null; message?: string | null;
  attempts: number; max_attempts: number; owner: string; source: string; created_at: string; finished_at?: string | null;
  error?: string | null; cancel_requested?: boolean;
}
export interface MlJobsResponse { jobs: MlJob[] }
export interface MlJobDetail extends MlJob {
  budget: { timeout_s: number; memory_mb: number; cpu_seconds: number };
  events: { at: string; state?: string | null; stage?: string | null; message?: string | null }[];
  result?: unknown; config?: Record<string, unknown> | null;
}
export interface MlJobLogResponse { lines?: string[] }
export interface JobSubmitResponse { created: boolean; reason?: string; job: MlJob }
export interface JobCancelResponse { decision: string; reason?: string }

// ── /ml/ops/health ──
export interface OpsHealthResponse {
  jobs: {
    worker: { alive: boolean; last_heartbeat?: string | null };
    queue: { running: number; queued: number; failed?: number; interrupted?: number };
    oldest_queued_age_s?: number | null;
    recent_failures?: { error?: string | null }[];
    storage: { share: number; used_bytes: number; quota_bytes: number };
    limits: { max_running: number; lease_seconds: number; cpu: string; memory: string };
    kinds: Record<string, { label: string; timeout_s: number; max_attempts: number; roles: string[] }>;
  };
  provider: { recent_failures: unknown[]; last_success?: string | null };
  datasets: { quality_failures?: unknown[] | null; as_of?: string | null };
  artifact_integrity: { ok: boolean | null; checked?: number; checked_at?: string | null };
  serving?: { error?: string | null; pointers?: number; recent_inferences?: number; median_latency_ms?: number | null; recent_fallbacks?: unknown[] } | null;
  training_failures?: { task: string; reason: string }[];
}

// ── /ml/data/catalogue, /ml/data/targets ──
export interface SeriesContract {
  key: string; provider: string; series_id: string; units?: string | null; frequency: string; seasonal_adjustment?: string | null;
  transform?: string | null; lag_months?: number | null; timing_limitation?: string | null; availability: string;
  quality: { from: string; to: string; observations: number; interior_gap_share: number; months_behind: number; passed: boolean; failures: string[] };
  version?: string | null; first_version_seen?: string | null; received_periods: number; revisions_recorded: number; archive_started?: string | null;
}
export interface CatalogueResponse { series: SeriesContract[]; runs?: { recorded_at: string }[]; classes: Record<string, string>; note: string }
export interface LabelContract { task: string; question: string; outcome_interval: string; earliest_maturity: string; observation_policy: string; revision_policy: string }
export interface TargetsResponse { targets: LabelContract[] }

// ── /ml/experiments, /ml/experiments/{run_id} ──
export interface ExperimentRun {
  run_id: string; started_at: string; state: string; failure?: string | null; protocol?: string | null; tested_factors?: number | null;
  results: number; statuses: Record<string, number>; revision?: { commit?: string | null; ml_tree_dirty?: boolean } | null;
}
export interface ExperimentsResponse { runs: ExperimentRun[] }
export interface ScoreSet { brier: number; log_loss: number; auc: number | null }
export interface EvaluationResult {
  candidate_id: string; factor: string; task: string; status: string; reason?: string | null; protocol?: string | null;
  discovery_gain?: number | null; recent_48m_gain?: number | null; gain_ci90?: [number, number] | null;
  p_value?: number | null; adjusted_p?: number | null; trials_searched?: number | null;
  evaluation_months?: number; from?: string; to?: string; positives?: number;
  metrics?: Record<string, ScoreSet> | null;
  calibration?: { ece: number; bins: { predicted: number; observed: number; n: number }[] } | null;
  subgroups?: { by_decade?: Record<string, { mean_gain: number; n: number }> } | null;
  regularization?: { chosen_counts?: Record<string, number> } | null;
  model_comparison?: { available: boolean; months?: number; note?: string; reason?: string | null; models: Record<string, ScoreSet> } | null;
}
export interface ExperimentDetail {
  results: EvaluationResult[];
  data_contract?: { digest: string; classes: Record<string, number> } | null;
  started?: { environment?: { python?: string; libraries?: Record<string, string> } } | null;
  batches: { task: string; snapshot: string }[];
  shadow_candidates: unknown[]; skipped: unknown[];
  replays?: { at: string; matches: boolean; code_changed_since_run?: string[] }[];
}

// ── /ml/forecasts ──
export interface ShadowForecast {
  id: number | string; task: string; issued_at: string; as_of: string; origin: string; matures: string;
  challenger: number; baseline: number; label_set: unknown; outcome?: number | null; prospective: boolean;
}
export interface ForecastsResponse { forecasts: ShadowForecast[]; abstentions?: { origin?: string | null; reason: string }[]; label_revisions?: unknown[] }

// ── /ml/research/hypotheses, /ml/artifacts/storage ──
export interface HypothesisProposal { factor: string; hypothesis: string; mechanism: string; rejection_criterion: string }
export interface TaskSuggestion { name: string; question: string; mechanism: string; checks: { target_history_months: number; history_sufficient: boolean }; gate: string }
export interface HypothesesResponse {
  hypotheses: { identity: string; provider: string; model: string; recorded_at: string; proposals?: HypothesisProposal[] }[];
  task_suggestions?: {
    provider?: { used?: boolean; provider?: string; model?: string; failure?: string | null } | null; scope: string;
    suggestions: TaskSuggestion[];
    rejected?: { proposal?: { target_series?: string } | null; reason: string }[];
    coverage_gaps?: { key: string; issues: string[] }[];
  }[];
  provider_failures?: { reason: string }[];
}
export interface StorageResponse {
  storage: { snapshots: number; snapshot_bytes: number; referenced_snapshots: number };
  retention_plan: { count: number; older_than_days: number; bytes: number; policy: string };
}

// ── /ml/candidates, /ml/candidates/{id}, /ml/promotion-policy ──
export interface CandidateRow {
  id: string; kind: string; factor: string; task: string; stage: string; status: string; generation?: number | null;
  discovery_gain?: number | null; recent_48m_gain?: number | null; p_value?: number | null; adjusted_p?: number | null;
  trials?: number | null; evaluation_months?: number | null; run_id?: string | null; recorded_at?: string | null;
}
export interface CandidatesResponse { candidates: CandidateRow[]; counts: Record<string, number> }
export interface PromotionPolicyResponse {
  version: string; frozen_at: string; note: string;
  statistics: { minimum_paired_origins: number; minimum_relative_brier_gain: number; family_alpha: number };
}
export interface Requirement { key: string; label: string; status: string; reason: string }
export interface HistoricalEvidence {
  status?: string; evaluation_months?: number | null; from?: string; to?: string; positives?: number | null;
  discovery_gain?: number | null; recent_48m_gain?: number | null; gain_ci90?: [number, number] | null;
  p_value?: number | null; adjusted_p?: number | null; trials_searched?: number | null;
  metrics?: Record<string, { brier?: number | null } | undefined> | null; calibration?: { ece?: number | null } | null;
}
export interface CandidateReportResponse {
  id: string; kind: string; factor: string; task: string; stage: string; decision: string; explanation: string; next_action: string;
  requirements: Requirement[];
  diagnosis?: { requirement: string; label: string; category: string; evidence: string; next_action: string; time_resolvable: boolean }[];
  policy_version?: string | null; evidence_digest?: string | null;
  definition: {
    recipe?: string | null; sources?: string[]; task_inputs?: string[];
    hypothesis?: { hypothesis: string; rejection_criterion: string } | null;
    agent_recipe?: { operation: string; window: number | string; hypothesis: string } | null;
  };
  lineage: {
    run_id?: string | null; protocol?: string | null; data_contract?: { digest: string } | null; job?: { id: string; state: string } | null;
    model_digest?: string | null; generation?: number | null; retrain_of?: string | null; input_snapshot?: string | null;
  };
  historical?: HistoricalEvidence | null; historical_note?: string;
  evaluation_history: { run_id: string; status: string }[];
  prospective?: { forecasts: number; matured_outcomes: number; pending: number; calibration?: { calibration?: string } | null;
    coverage?: { coverage_state?: string; reason?: string } | null } | null;
  earliest_maturity?: string | null; maturity_note?: string | null;
  comparison?: {
    counts?: { candidate_forecasts: number; incumbent_forecasts: number } | null; available?: boolean; origins?: number; from?: string; to?: string;
    candidate_brier?: number | null; incumbent_brier?: number | null; exclusions?: Record<string, Record<string, number>> | null; rule?: string;
  } | null;
  test?: { n?: number; relative_brier_gain?: number | null; interval?: [number, number] | null; alpha?: number | null; attempt?: number; status?: string } | null;
}

// ── /ml/data/periods, /ml/data/revisions ──
export interface PeriodsResponse { periods: { period: string; r?: number; first: string }[] }
export interface Receipt {
  seq: number; received_at: string; released_at?: string | null; value: number | null; previous_value?: number | null; kind: string;
  out_of_order?: boolean; tie?: boolean; provenance: string;
}
export interface RevisionsResponse {
  series: string; period: string; history: Receipt[]; first?: Receipt | null; as_known_at?: Receipt | null; latest?: Receipt | null;
  availability?: string | null; availability_note?: string | null; note: string;
  usage?: Record<string, { runs: unknown[]; shadow_candidates: unknown[] }>;
  migration?: { migration?: { note: string } | null } | null;
}

// ── /ml/retraining, /ml/comparisons ──
export interface RetrainingResponse {
  paused?: { by: string; at: string; reason: string } | null;
  config: { policy_version: string; new_matured_labels: number; drift_z_high: number; sustained_checks: number; drift_z_low: number; cooldown_days: number; max_retrains_per_day: number };
  candidates: { candidate: string; last_check_at?: string | null; drift_streak: number; perf_streak: number;
    last?: { decision?: string; new_labels?: number; max_drift_z?: number | null; reasons?: string[]; incidents?: string[] } | null }[];
}
export interface ComparisonModel extends ScoreSet { cost: { fit_seconds: number; predict_seconds: number; fits: number } }
export interface MatchedComparison {
  comparison_id: string; task: string; factor?: string | null; at: string; snapshot: string; wall_seconds: number;
  result: { available: boolean; reason?: string; models?: Record<string, ComparisonModel>; months?: number; from?: string; to?: string; positives?: number; rules?: string };
  replays?: { matches: boolean }[];
}
export interface ComparisonsResponse { comparisons: MatchedComparison[]; excluded_models: Record<string, string> }

// ── /ml/campaigns, /ml/campaigns/{id} ──
export interface CampaignBudgets { max_candidates?: number; max_final_evaluations?: number; family_alpha?: number }
export interface CampaignSummary {
  campaign_id: string; name: string; state: string; untouched?: boolean; owner: string; tasks: string[];
  final_start?: string | null; final_end?: string | null; members: unknown[]; budgets?: CampaignBudgets | null;
  remaining: { evaluations: number; candidates?: number; alpha_unclaimed?: number | null }; created_at: string;
}
export interface CampaignsResponse { campaigns: CampaignSummary[]; access_policy: string; boundary: string }
export interface CampaignOpenResponse { campaign_id: string; frozen_digest: string }
export interface CampaignTest { status: string; reason: string; interval?: [number, number] | null; alpha?: number | null }
export interface CampaignDetail extends Omit<CampaignSummary, 'members' | 'remaining'> {
  version: number; sealed_at?: string | null; ended_at?: string | null; exposure?: string | null; end_reason?: string | null;
  policy_version?: string | null; policy_digest?: string | null; protocol?: string | null; frozen_digest?: string | null;
  implementation?: Record<string, string> | null; development_through?: string | null; incumbent_rule?: string | null; stopping_rule?: string | null;
  remaining: { evaluations: number; candidates: number; alpha_unclaimed?: number | null };
  members: { slot: number; candidate_id: string; task: string; model_digest: string; registered_by: string; registered_at: string }[];
  operations: { op_key: string; eval_index: number; state: string; job_id?: string | null; requested_by: string; created_at: string; read_at?: string | null; error?: string | null }[];
  disclosures: { id: string | number; at: string; by: string; scope: { members: unknown[]; months: string[]; eval_index: number } }[];
  results?: { eval_index: number; results: { candidate_id: string; incumbent: string; final_pairs: number; test: CampaignTest }[] }[] | null;
}

// ── /ml/maturity, /ml/efficiency ──
export interface MaturityForecast {
  id: string | number; task: string; origin: string; issued_at: string; estimated_maturity: string; state: string; restricted?: boolean;
  target_interval: string[]; info_cutoff: string; scored_at?: string | null; next_action?: string | null;
}
export interface ReferenceForecast {
  task: string; model: string; origin: string; issued_at: string; deadline?: string | null; info_cutoff?: string | null;
  estimated_maturity?: string | null; eligible: boolean; ineligible_reasons?: string[];
}
export interface MaturityResponse {
  forecasts: MaturityForecast[]; empty_reason: string; legend: string;
  tasks: Record<string, { horizon_months: number; publication_note: string; restricted_windows: { from: string; to: string; campaign_id: string }[] }>;
  reference?: { note?: string; forecasts?: ReferenceForecast[] } | null;
}
export interface EfficiencyModel { brier: number; skill_vs_base_rate: number; vs_logistic?: number | null; cpu_seconds: number }
export interface EfficiencyResponse {
  trials: { unique: number; duplicates_avoided: number; passed_screening: number; statuses: Record<string, number>; failure_reasons: Record<string, number> };
  jobs: Record<string, { label: string; states: Record<string, number>; rates: { completed: number; failed: number; cancelled: number; interrupted: number }; seconds: number }>;
  storage: { used_bytes: number; quota_bytes: number; unreferenced_snapshots: number };
  comparisons: { task: string; factor?: string | null; at: string; months?: number; models: Record<string, EfficiencyModel> }[];
  evidence_gaps: string[]; separation: { development: string; prospective: string }; note: string;
}

// ── /ml/factor-discovery (autonomous factor lab and its research ledger) ──
interface LedgerTransition { identity: string; at: string; by: string; action: string; result?: { adapter?: string; decision?: string; reason?: string; version?: number | null } | null }
export interface FactorLedger {
  counts?: Record<string, number>;
  sources?: { identity: string; url: string; title: string; history_months: number; units?: string | null; lag_months: number;
    release_delay_months?: number | null; seasonal_adjustment?: string | null; usage: string; scope: string }[];
  source_rejections?: { series: string; detail?: string | null; reason: string }[];
  forecasts?: { identity: string; task: string; as_of?: string | null; horizon?: number | null; origin: string; issued_at: string;
    label_set?: unknown; uncertainty?: { count?: number; status?: string } | null }[];
  abstentions?: { origin?: string | null; reason: string }[];
  hypotheses?: { identity: string; proposals: HypothesisProposal[] }[];
  agent_failures?: unknown[];
  recent_runs?: { identity: string; run_at: string; run_id: string; result_count?: number | null; results?: unknown[] }[];
  recent_failures?: { identity: string; recorded_at: string; reason: string }[];
  evaluations?: { identity: string; candidate_id: string; origins: number; brier_gain: number | null; status: string;
    realized_coverage?: number | null; nominal_coverage?: number | null; production_eligible?: boolean }[];
  transitions?: LedgerTransition[]; holds?: LedgerTransition[]; retirements?: LedgerTransition[];
}
export interface DiscoveryResult extends Omit<EvaluationResult, 'candidate_id' | 'factor'> {
  factor?: string | null; hypothesis?: { hypothesis: string } | null;
}
export interface FactorDiscoveryResponse {
  running?: boolean; run_at?: string | null; available_sources?: number; candidate_universe?: number; tested_factors?: number;
  error?: string | null; interrupted_runs?: { run_id: string }[]; method?: string; ledger?: FactorLedger | null; results?: DiscoveryResult[];
}
export interface QueuedResponse { queued: boolean; reason?: string }

// ── /ml/lifecycle, /ml/serving, POST /ml/lifecycle/transition ──
export interface LifecycleRecord {
  id: string; name: string; family: string; task: string; horizon?: number | null; stage: string;
  observed_origins?: number | null; issued_forecasts?: number | null;
  coverage?: { available?: boolean; realized_coverage?: number | null; nominal_coverage?: number | null; coverage_state?: string } | null;
  uncertainty?: { calibration?: string } | null; incumbent_cohort?: { available?: boolean; reason?: string } | null;
  policy?: string; note?: string | null; promotion_eligible?: boolean; promotion_blockers?: string[]; actions?: string[];
  /** The state the operator reviewed; sent back so a changed registry answers 409 instead of acting. */
  expected?: { incumbent?: string | null; version?: number | null } & Record<string, unknown> | null;
}
export interface LifecycleResponse { records: LifecycleRecord[]; transitions?: LedgerTransition[]; holds?: LedgerTransition[]; policy: string; identity_contract: string }
export interface TransitionResponse { result?: { decision?: string; reason?: string; version?: number | null } | null }
export interface ServingPointer { task: string; candidate_id?: string | null; version?: number | null; approved_by?: string | null; approved_at?: string | null }
export interface ServingResponse {
  pointers?: Record<string, ServingPointer>;
  history?: { id: string | number; at: string; by: string; action: string; task: string; candidate_id?: string | null; version?: number | null; reason?: string | null }[];
  inferences?: { task: string; month: string; fallback?: string | null }[];
}
