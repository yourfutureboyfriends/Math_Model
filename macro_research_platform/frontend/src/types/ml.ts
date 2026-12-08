/**
 * ML payloads (api/routers/macro_extras.py → /api/v1/ml/…; built in api/ml/engine.py, deep.py, live.py,
 * online.py, autonomous.py, visualizer.py and api/models_ml/knowledge_scanner.py).
 */

export type ModelKey = string;

/** Out-of-sample scores of one model (walk-forward). */
export interface ModelRecord {
  auroc: number | null;
  brier: number;
  skill_vs_base_rate: number | null;
  hit_rate: number | null;
  months?: number;
  from?: string;
}

/** One row of GET /ml/tasks: a task's signal and each model's reading, or a not-yet-trained placeholder. */
export interface MlTaskSummary {
  task: string;
  title: string;
  question: string;
  used_for: string;
  ready: boolean;
  /** The desk headline figure this task challenges. */
  headline?: { label: string; probability: number; model: string; relation: string } | null;
  training?: boolean;
  queued?: boolean;
  training_since?: number | null;
  fit?: MlFitState | null;
  state?: string;
  signal?: MlSignal;
  network_probability?: number;
  network_range?: [number, number];
  champion_probability?: number;
  models?: Record<ModelKey, { name: string; probability: number; skill: number | null }>;
  best_by_record?: ModelKey | null;
  overall?: Record<ModelKey, ModelRecord>;
  promotion?: string;
  data_ok?: boolean;
  flags?: string[];
  month?: string;
  base_rate?: number;
  as_of?: string;
  /** The same model's forecast logged for the latest earlier month; the change includes any refit in between. */
  previous?: { month: string; probability: number; logged_at: string; change_pp?: number } | null;
}
export interface MlTasksResponse { tasks: MlTaskSummary[] }
/** A task as listed before the summaries load: just its name, or the full summary. */
export type MlTaskRow = Partial<MlTaskSummary> & { task: string; title: string };

/** The task's background fit as the engine reports it (`fit`, api/ml/engine.py); `state` is the result state
 *  (e.g. `incompatible` when definitions changed and the old result is not served). */
export interface MlFitState { state?: string; job_id?: string | null; stage?: string | null; error?: string | null; message?: string | null }
interface MlFitFields { fit?: MlFitState | null; state?: string; training?: boolean; queued?: boolean; training_since?: number | null }

export interface MlSignal { probability: number; model: ModelKey; skill_vs_base_rate: number | null; useful: boolean; model_id?: string; origin?: string }

export interface MlModelReading {
  name: string;
  what: string;
  probability: number;
  raw?: number;
  record?: ModelRecord | null;
  gain?: { brier: number; p_no_gain: number } | null;
  gate?: string;
}

/** An exported network: inputs are standardised with mu/sd, one tanh layer, logistic output. */
export interface ExportedNet { b1: number[]; W1: number[][]; W2: number[]; b2: number }
export interface ExportedWeights { mu: number[]; sd: number[]; nets: ExportedNet[] }

export interface InputCheck {
  value: number;
  train_min: number;
  train_max: number;
  z: number;
  outside_training_range: boolean;
  shift_12m_sd: number;
  psi_12m: number;
}

export interface SectionsDetail {
  probability_raw: number;
  method: string;
  as_of: string;
  situation: { key: string; label: string; on: boolean }[];
  sections: {
    section: string;
    label: string;
    inputs: number;
    available: boolean;
    probability: number | null;
    weight_now: number | null;
    contribution: number;
    record: { months: number; from?: string; brier?: number; skill_vs_base_rate?: number | null; auroc?: number | null };
    top_inputs: { key: string; label: string; coef: number }[];
  }[];
  inputs_total: number;
}

export interface Backtest {
  from: string;
  to: string;
  forecasts: number;
  positive_share: number;
  overall: Record<ModelKey, ModelRecord>;
  by_era: Record<string, Record<ModelKey, ModelRecord>>;
  gains: Record<ModelKey, { brier: number; p_no_gain: number }>;
}

/** GET /ml/tasks/{name} once trained this month. */
export interface MlTaskResult {
  available: true;
  task: string;
  title: string;
  question: string;
  used_for: string;
  backtest_key?: string;
  notes: string[];
  month: string;
  as_of_inputs: string;
  signal: MlSignal;
  /** The pre-autonomy signal, when an autonomous model serves instead. */
  legacy_signal?: MlSignal;
  autonomous_provenance?: { model_id: string; origin: string };
  models: Record<ModelKey, MlModelReading>;
  best_by_record: ModelKey | null;
  champion: { probability: number; raw: number; coefficients: Record<string, number> };
  network: { probability: number; raw: number; range: [number, number]; spread: number; weights: ExportedWeights; calibration: number[] | null };
  features: { key: string; label: string; unit: string }[];
  inputs: Record<string, number>;
  attributions: { champion: Record<string, number>; network: Record<string, number> };
  tuned_settings: { network?: { hidden_units?: number; l2_alpha?: number } & Record<string, unknown>; boosting?: { leaves?: number; trees?: number } & Record<string, unknown> };
  regime: { low_growth_state_probability: number; history: { month: string; p: number }[] } | null;
  deep: { seeds: number[]; inputs_per_month: number | null; sequence_months: number | null; as_of: string | null; configuration?: unknown; fingerprint?: string } & Record<string, unknown> | null;
  importance: Record<string, { top: { key: string; label: string; group: string; share: number }[]; by_group: Record<string, number> }>;
  sections_detail: SectionsDetail | null;
  panel: { series: number; groups: Record<string, number>; factor_variance_share: number[] };
  data_checks: { inputs: Record<string, InputCheck>; flags: string[]; ok: boolean };
  training_months: number;
  positive_share: number;
  backtest: Backtest | null;
  backtest_status?: string;
  live: { logged_months: number; first?: string; scored_months: number; models: Record<ModelKey, { scored: number; brier: number; paired_champion_brier: number; ahead_of_champion: boolean | null }> };
  promotion: { promoted: unknown; eligible: boolean; eligible_models: ModelKey[]; requires_human_approval: boolean; bar: number; comparisons: number; status: string };
}
/** GET /ml/tasks/{name} while training, or when unavailable. */
export interface MlTaskPending {
  available: false;
  /** Set by the server; absent on the client's own fallback after a failed request (mlShared.useTask). */
  task?: string;
  reason?: string;
  training?: boolean;
  started_at?: number | null;
  elapsed_s?: number;
}
export type MlTaskResponse = (MlTaskResult | MlTaskPending) & MlFitFields;

/** GET /ml/tasks/{name}/history — recalibrated walk-forward forecasts by month. */
export interface MlHistoryResponse { task: string; months: string[]; outcome: number[]; models: Record<ModelKey, number[]>; names: Record<ModelKey, string> }
/** GET /ml/tasks/{name}/inputs — the core inputs month by month, for replaying through the network. */
export interface MlInputHistoryResponse { task: string; features: string[]; months: string[]; values: number[][]; outcome: (number | null)[] }

/** GET /ml/registry — stages, promotions, retrains and logged forecasts. */
export interface MlRegistryResponse {
  stages: { task: string; task_title: string; model: ModelKey; model_name: string; stage: 'production' | 'shadow'; probability: number | null; skill: number | null; gate: string | null; live_months: number }[];
  promotions: { task: string; model: ModelKey; approved_at: string; approved_by: string; active: boolean; model_version?: string | null }[];
  retrains: { task: string; month: string; trained_at: string; training_months: number; data_ok: number; flags: string[] }[];
  recent_forecasts: { task: string; model: ModelKey; month: string; probability: number; logged_at: string }[];
  deep_sequence_training: DeepStatusResponse;
  training: string[];
  models: Record<ModelKey, { name: string; what: string }>;
}

/** GET /ml/knowledge — candidate series scanned for out-of-sample value, and the approved ones. */
export interface MlKnowledgeResponse {
  scan: {
    run_at: string;
    candidates: number;
    bar: number;
    results: { series: string; label: string; transform: string; why: string; from: string; to: string; brier_base: number; brier_with: number; brier_gain: number; brier_gain_since_2005: number; p_no_gain: number; status: string }[];
  } | null;
  approved: { series: string; approved_at?: string; approved_by?: string; label?: string }[];
}

/** GET /ml/features — the feature store's coverage by input. */
export interface MlFeaturesResponse { features: Record<string, { label?: string; unit?: string; from?: string; to?: string; months?: number; source: string } & Record<string, unknown>> }

export interface DeepConfiguration {
  profile: string;
  architecture: string;
  hidden: number;
  layers: number;
  attention_heads: number;
  dropout: number;
  seeds: number;
  epochs: number;
  patience: number;
  learning_rate: number;
  weight_decay: number;
  gradient_clip: number;
  recent_half_life_months: number;
  seed_budget_seconds: number;
  batch_size: number;
}
/** GET /ml/deep/status — the deep sequence model's configuration, latest fit and continual-learning state. */
export interface DeepStatusResponse {
  configured_modules: string[];
  stages: { name: string; detail: string }[];
  configured: DeepConfiguration;
  fingerprint: string;
  forecast_key: string;
  profiles: Record<string, DeepConfiguration>;
  learning: string;
  validation: string;
  promotion: string;
  limits: string;
  training: boolean;
  /** From the latest joint fit (present once trained). */
  routing?: Record<string, number>[];
  modules?: Record<string, string[]>;
  training_reports?: { profile: string; architecture: string; modules: string[]; fingerprint: string; parameters: number; epochs: number; validation_loss: number; elapsed_s: number; stop_reason: string; train_windows: number; validation_windows: number; trained_heads: unknown }[];
  error?: string | null;
  continual: {
    enabled: boolean;
    schedule: string;
    policy: string;
    action: string;
    error: string | null;
    observation: { as_of: string; months: number; tasks: string[]; limitation: string; terminal_coverage?: Record<string, number>; known_label_counts?: Record<string, number> } & Record<string, unknown>;
    /** api/ml/continual.status(): epoch seconds; the last 100 decisions, oldest first. */
    next_check_eligible_at?: number | null;
    last_completed?: number | null;
    running?: boolean;
    improvement_claim?: string;
    events?: { at: number; action: string; as_of?: string | null; new_matured_labels?: boolean | number | null }[];
  } & Record<string, unknown>;
}

export interface TrainingProgress {
  stage: string;
  message: string;
  updated_at: string;
  history: { at: number; seed: number; epoch: number; validation_loss: number; train_loss: number; profile: string }[];
  seed?: number;
  epoch?: number;
  validation_loss?: number;
  train_loss?: number;
  profile?: string;
}
/** One seed's measured pass through the modular network. */
export interface SeedTrace { routing: number[][]; module_rms: number[][]; hidden: number[][]; memory_rms: number[]; attention: number[][]; probabilities: number[][]; modules: string[];
  /** [month][module][task]: probability with the module minus with its inputs at their training mean (occlusion). Absent on older checkpoints. */
  module_effects?: number[][][] }
export interface LiveTrace {
  version: string;
  run_fingerprint: string;
  configuration: DeepConfiguration;
  purpose: string;
  trained_at: string;
  months: string[];
  tasks: string[];
  as_of: string;
  inferred_at: string;
  input_digest: string;
  inputs_changed: boolean;
  seeds: SeedTrace[];
  note: string;
}
/** GET /ml/deep/live — the live modular-network trace and training progress. */
export interface DeepLiveResponse {
  job: { running: boolean; error?: string | null };
  trace: LiveTrace | null;
  training: TrainingProgress | null;
  preview_training: TrainingProgress | null;
  inference: TrainingProgress | null;
  checkpoint_available: boolean;
  cadence: string;
  /** Walk-forward record of the deep model per task vs the best other model (api/ml/deep_evidence.py). */
  evidence?: DeepEvidence | null;
}

export interface DeepEvidenceTask {
  deep: { skill: number | null; auc: number | null; brier: number | null };
  best: { model: string; name: string; skill: number | null; auc: number | null } | null;
  rank: number;
  of: number;
}
export interface DeepEvidence { tasks: Record<string, DeepEvidenceTask>; basis: string }

/** GET /ml/online/status — the scheduled data refresh and its source checks. */
export interface OnlineStatusResponse {
  enabled: boolean;
  schedule: string;
  sources: {
    id: string;
    title: string;
    used_for: string;
    status: string;
    last_attempt: number | null;
    last_success: number | null;
    failures: number;
    error: string | null;
    quality: Record<string, number | string>;
    drift: { changed_latest_series: number; revised_aligned_values: number; aligned_values: number; largest_latest_z: number; review_flag: boolean; meaning: string } | null;
    refreshed_at?: string;
    required?: string[];
  }[];
  running: boolean;
  last_check: number | null;
  policy: string;
  learning: string;
}

/** GET /ml/autonomous/status — the autonomous TFT / GAT pipeline. */
/** A pipeline stage's status, with the reason it is waiting. */
export interface StageStatus {
  status?: string;
  reason?: string;
  distinct_days?: number;
  complete_episodes?: number;
  incomplete_episodes?: number;
  verified_episodes?: number;
  labelled_monthly_origins?: number | null;
  required_monthly_origins?: number | null;
  sources?: string[];
  /** Research foraging: whether the live policy learner is switched on. */
  live_ppo_enabled?: boolean;
}
/** The autonomous pipeline's persisted state (api/ml/autonomous.py). */
export interface AutonomousState {
  valuation_shadow?: {
    status: string;
    eligible?: number;
    universe?: string[];
    paired_months?: number;
    scores?: Record<string, { brier: number; calibration_bias: number }> | null;
  };
  phase?: string;
  message?: string;
  updated_at?: string;
  input_month?: string;
  foundation_history?: string;
  epoch?: number;
  epochs?: number;
  loss?: number;
  model_id?: string;
  training_mode?: string;
  trained_through?: string;
  provider?: { available: boolean; provider: string; model: string };
  new_matured_origins?: number;
  evaluation?: { matured_paired_rows?: number; note?: string } & Record<string, unknown>;
  query_collection?: StageStatus;
  source_policy?: StageStatus;
  debate?: StageStatus;
  research_probes?: {
    scope?: string;
    foraging?: StageStatus;
    causal?: StageStatus & { variables?: number; lagged_edges?: number };
    world_model?: StageStatus & { synthetic_paths?: number };
  };
  last_run?: StageStatus & { promote?: boolean; source_failures?: string[] };
  [key: string]: unknown;
}
export interface AutonomousStatusResponse {
  enabled: boolean;
  job: { running: boolean; error?: string | null };
  state: AutonomousState;
  forecast: {
    origin: string;
    model_id: string;
    tasks: string[];
    horizons: number[];
    probabilities: number[][];
    calibration_ready: boolean[][];
    graph_nodes?: number;
    trained_through: string;
    target_month: string;
    scope: string;
  } & Record<string, unknown> | null;
  recent_events: { entity: string; action: string; evidence: string; source_url: string; available_at: string; confidence: number }[];
  registry_champion: string | null;
  failure: { message?: string } | null;
  schedule: string;
  learning_policy: string;
  promotion_policy: string;
}

/** GET /ml/tasks/{name}/visualizer — a bounded, uncalibrated inspection fit for the network viewer (api/ml/visualizer.py). */
export interface VisualizerResult {
  available: true;
  task: string;
  month: string;
  as_of_inputs: string;
  inspection_only: true;
  calibration_basis: string;
  network: { weights: ExportedWeights; calibration: number[] | null };
  champion: { probability: number };
  features: { key: string; label: string }[];
  inputs: Record<string, number>;
  data_checks: { inputs: Record<string, InputCheck>; flags: string[]; ok: boolean };
  tuned_settings: MlTaskResult['tuned_settings'] | null;
  /** Empty for an inspection fit. */
  models: Record<ModelKey, MlModelReading>;
}
/** What the network viewer reads: the inspection fit, plus any served-task fields that happen to be present. */
export type NetworkViewData = VisualizerResult & Partial<Omit<MlTaskResult, keyof VisualizerResult>>;
export interface VisualizerPending { available: false; task: string; reason?: string; training?: boolean; elapsed_s?: number; inspection_only?: boolean }
export type VisualizerResponse = NetworkViewData | VisualizerPending;
