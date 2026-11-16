// arg compare 가 만드는 비교 결과 JSON(arg/compare.py: compare())의 타입. 화면은 이 정적 JSON 만 읽는다(자체 DB 없음).

export interface IndexEntry {
  id: string
  file: string
  title: string
  created_at: string
  base: string
  head: string
}
export interface IndexFile {
  comparisons: IndexEntry[]
}

export interface MetricSummary {
  name: string
  mean: number | null
  stddev: number | null
  n: number
  unit: string
  direction: 'higher_is_better' | 'lower_is_better'
  source: string
}

export type VersionStatus = 'snapshot' | 'alias_only' | 'unknown' | 'no_record'
export interface ModelVersion {
  requested: string
  response_models: string[]
  response_model_counts: Record<string, number>
  response_model_missing_calls: number | null
  gateway_model_names: string[]
  gateway_model_ids: string[]
  gateway_versions: string[]
  status: VersionStatus
  mixed: boolean
}
export interface PromptVersion { id: string | null; name: string | null; version: number | null; source: 'registry' | 'file' | 'builtin' | null; digest: string | null }
export interface Versions {
  agent: ModelVersion | null
  judge: ModelVersion | null
  cross: ModelVersion | null
  prompt: PromptVersion | null
  judge_prompt: { digest: string | null; recommended: boolean | null } | null
}

export interface RunBrief {
  run_id: string
  ref: string
  created_at?: string
  dataset: { id: string; version: string; digest: string; n_cases?: number }
  agent: { model: string; prompt_id: string; params?: Record<string, unknown> }
  evaluator: { runner: string; judge_model?: string | null; judge_calls?: number; judge_cost_usd?: number | null
    judge_cross_model?: string | null; cross_status?: string; judge_cross_same_provider?: boolean }
  repeats: number
  metrics: MetricSummary[]
  usage: { avg_cost_per_call?: number | null; cost_status?: string; avg_latency_ms?: number | null; total_tokens?: number | null }
  versions?: Versions
}

export interface DeltaRow {
  name: string
  base: number | null
  head: number | null
  change: number | null
  change_kind: 'pp' | 'pct' | 'abs'
  within_noise: boolean | null
}

export interface TraceRef {
  trace_id: string
  url: string | null
  observed?: boolean | null
}

export interface HumanReview {
  status: 'pending' | 'provisional' | 'confirmed'
  reason?: string
  route_reason?: string
  provisional_score?: number | null
  reviewer?: string | null
  note?: string
}

export interface CaseDiff {
  case_id: string
  base_correct_rate: number | null
  head_correct_rate: number | null
  base_label: string | null
  head_label: string | null
  changed: boolean
  direction: 'worse' | 'better' | null
  trace_base: TraceRef | null
  trace_head: TraceRef | null
  human_review: HumanReview | null
}

export interface Comparison {
  schema_version: string
  base: RunBrief
  head: RunBrief
  comparison: {
    base_run_id: string
    head_run_id: string
    comparability: { comparable: boolean; reasons: string[] }
    delta: DeltaRow[]
    report_mode: 'report_only'
    advisory: string[]
  }
  cases_diff: CaseDiff[]
  summary: { agreement?: { n_common: number; n_agree: number; rate: number | null }; changed_cases: number; worse: number; better: number; human_pending: number; human_provisional: number }
}
