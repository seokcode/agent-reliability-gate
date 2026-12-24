// ARG API 클라이언트. 브라우저는 이 API 만 호출한다(upstream 게이트웨이·트레이스 백엔드·DB 주소와 키는 서버 쪽에만 있다).
// 토큰은 개발 편의로 sessionStorage 에만 둔다(탭을 닫으면 사라짐). 운영은 OIDC 로 대체할 자리이며 아직 미구현이다.
// 서비스 워커는 /v1/* 를 캐시하지 않는다(vite.config.ts) — 승인·결정 같은 값이 오래된 채로 보이면 안 되기 때문이다.
import type { Comparison, Versions } from './types'

export type Decision = 'pass' | 'warn' | 'fail' | 'not_ready'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'timed_out'

export interface Project { id: string; slug: string; name: string; my_role?: string; role_source?: string }
export interface DatasetRow { id: string; name: string; version: string; digest: string; n_cases: number; approved: boolean; approved_by: string | null }
export interface PolicyRow {
  spec?: unknown; id: string; name: string; version: string; thresholds_approved: boolean; thresholds_approved_by: string | null }
export interface RunRow {
  id: string; ref: string; model: string; prompt_id: string; status: RunStatus; error: string | null; started_at: string | null; finished_at: string | null
  executor?: string; external?: boolean; requested_by?: string; repeats?: number; judge?: string | null; dataset_id?: string | null
  prompt?: { ref: string; name: string; version: number | null; linked: boolean }
  versions?: Versions | null
}
export interface RunCreate { dataset_id: string; ref: 'base' | 'head' | 'adhoc'; model: string; prompt_id: string; repeats: number; judge?: string | null; policy_id?: string | null; execute: boolean }
export interface RunCreated extends RunRow { warnings: string[] }
export interface AuditRow { id: string; at: string; actor: string; action: string; target_type: string; target_id: string | null; detail: Record<string, unknown> | null }
export interface RunSide { model: string | null; prompt_id: string | null; dataset: string | null; ref: string | null }
export interface ComparisonRow { id: string; base_run_id: string; head_run_id: string; created_at: string; comparable: boolean | null; base?: RunSide; head?: RunSide }
export interface DecisionRow {
  id: string; comparison_id: string; decision: Decision; effective_decision: Decision; reasons: unknown[]
  overridden_by: string | null; override_reason: string | null; created_at: string
  // #328·#348: observe 는 결정을 기록만 하고 병합을 막지 않는다. 예전 서버 응답에는 없을 수 있다(없으면 enforce)
  mode?: 'enforce' | 'observe'
  // #329: 팀 정책이 이 warn 은 approver 승인 전에는 통과하지 않도록 정했다
  requires_approval?: boolean
  // D1: 팀 정책의 improvement 기준을 만족했을 때 표시(결정 값은 바꾸지 않는다)
  improvement?: { applied: boolean; label?: string; reasons?: string[] } | null
}
export interface DecisionCreated extends DecisionRow { exit_code: number; approved: unknown }
export interface ReviewItem { case_id: string; priority?: number; reasons?: string[]; reviewed: boolean }
export interface ReviewQueue { run_id: string; top_fraction: number; items: ReviewItem[] }

// 점수 척도(#55)
export type ScoreDataType = 'numeric' | 'categorical' | 'boolean'
export interface ScoreCategory { label: string; value: unknown }
export interface ScoreConfigRow {
  id: string; name: string; data_type: ScoreDataType
  min_value: number | null; max_value: number | null; categories: ScoreCategory[] | null
  description: string | null; is_archived: boolean; created_at: string
}

// 영속 사람 검토 큐(#56)
export type AnnotationStatus = 'pending' | 'completed'
export interface QueueRow {
  id: string; name: string; description: string | null; score_config_ids: string[]
  created_at: string; pending: number; completed: number
}
export interface QueueItemRow {
  id: string; queue_id: string; run_id: string; case_id: string; status: AnnotationStatus
  priority: number | null; locked_by: string | null; locked_at: string | null; in_progress: boolean
  completed_by: string | null; completed_at: string | null; score: number | null; note: string | null
}

// 관측(#96): 고정 패널. series.points 는 [unix초, 값문자열][].
export interface PanelMeta { id: string; title: string; unit: string }
export interface PanelCatalog { configured: boolean; panels: PanelMeta[]; ranges: string[]; default_range: string }
export interface PanelSeries { label: string; points: [number, string | number][] }
export interface PanelData { panel: string; title: string; unit: string; range: string; step: number; series: PanelSeries[] }

export interface ApiKeyRow {
  id: string; subject: string; masked: string; scope: string; created_by: string
  created_at: string; last_used_at: string | null; expires_at: string | null; revoked_at: string | null; active: boolean
}
export interface ApiKeyCreated extends ApiKeyRow { token: string; warning: string }

// 사용량(#130): 저장된 실행 결과 요약의 읽기 전용 집계. 비용은 가격을 모르면 null(0 아님).
export interface UsageGroup {
  key: Record<string, string>; runs: number; calls: number; tokens: number | null
  agent_tokens?: number | null; judge_tokens?: number | null      // 묶음은 에이전트 모델 기준. 판정(메인+교차) 토큰은 따로
  cost_usd: number | null; cost_status: 'measured' | 'partial' | 'unknown'; cost_unknown_runs: number
}
export interface UsageResponse { group_by: string[]; groups: UsageGroup[]; runs_considered: number; skipped_runs: number; limit: number; note: string }

// 모델·제공사 설정(#324, 플랫폼 관리자만). 키는 보낼 때만 있고 응답에는 설정 여부와 지문만 온다.
export interface LlmKind { kind: string; label: string; default_base_url: string | null; base_url_required: boolean }
export interface LlmProviderRow {
  id: string; name: string; kind: string; base_url: string | null; enabled: boolean; key_set: boolean; key_fingerprint: string
  allow_patterns: string[]; deny_patterns: string[]; models: string[]
  last_test_status: 'ok' | 'error' | null; last_test_error: string | null; last_test_at: string | null
  external_transfer_notice: string
}
export interface LlmProviderCreate {
  kind: string; name: string; api_key: string; base_url: string | null; enabled: boolean; allow_patterns: string[]; deny_patterns: string[]
}
export interface LlmTestResult { ok: boolean; status: number | null; models: string[]; error: string | null }
export interface LlmModelRow { model_id: string; provider_id: string; provider: string; kind: string }
export type LlmRole = 'main_judge' | 'cross_judge' | 'default_agent'
export type LlmRoles = Record<LlmRole, { model_id: string; provider: string | null; updated_by: string } | null>
export interface LlmRoleSaved { role: string; model_id: string; provider: string; warnings: string[] }
// 알림 채널(#323). 웹훅 URL 은 서버가 다시 내려주지 않는다(마스킹된 앞부분만).
export interface NotificationMeta {
  kinds: { kind: string; label: string; url_prefix: string }[]
  events: { event: string; label: string }[]
}
export interface NotificationChannel {
  id: string; kind: string; name: string; url_masked: string; url_fingerprint: string; enabled: boolean; events: string[]
  last_delivery: { status: 'ok' | 'error'; http_status: number | null; error: string | null; at: string | null } | null
}
export interface NotificationDelivery {
  id: string; event: string; status: 'pending' | 'sent' | 'failed' | 'cancelled'; attempts: number; http_status: number | null; error: string | null
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

const TOKEN_KEY = 'arg:token'
export const getToken = (): string => { try { return sessionStorage.getItem(TOKEN_KEY) ?? '' } catch { return '' } }
export const setToken = (t: string) => { try { t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY) } catch { /* 저장소가 막혀도 동작해야 한다 */ } }

// "/" 는 웹과 같은 출처의 API(Ingress 뒤). 주소가 박히지 않아 이미지 하나를 어느 호스트에서나 쓴다. 비우면 정적 데모 모드다.
const RAW_API_URL: string = import.meta.env.VITE_ARG_API_URL ?? ''
export const API_MODE = RAW_API_URL !== ''
export const API_URL: string = RAW_API_URL.replace(/\/$/, '')

async function call<T>(method: string, path: string, body?: unknown, token = getToken(), base = API_URL): Promise<T> {
  const r = await fetch(`${base}/v1${path}`, {
    method, cache: 'no-store',
    credentials: 'include',   // 세션 쿠키 포함. 토큰이 있으면 Bearer 도 함께, 없으면 쿠키만으로 인증한다.
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!r.ok) {
    let msg = `HTTP ${r.status}`
    try { const j = await r.json(); if (typeof j.detail === 'string') msg = j.detail } catch { /* 본문이 JSON 이 아니면 상태 코드만 */ }
    throw new ApiError(r.status, msg)
  }
  return (await r.json()) as T
}

// 세션 로그인(/auth/*)은 /v1 밖이고 Authorization 을 보내지 않는다 — HttpOnly 쿠키를 쓴다.
// must_change_password: 임시 비밀번호로 만든 계정은 true 이고, 비밀번호를 바꾸기 전에는 다른 API 가 403 으로 막힌다(#313).
export interface Me { subject: string; email: string | null; platform_admin: boolean; must_change_password?: boolean }

async function authCall(method: string, path: string, body?: unknown): Promise<Response> {
  return fetch(`${API_URL}${path}`, {
    method, cache: 'no-store', credentials: 'include',
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
}

export async function authLogin(email: string, password: string): Promise<Me> {
  const r = await authCall('POST', '/auth/login', { email, password })
  if (!r.ok) {
    let msg = r.status === 401 ? '이메일 또는 비밀번호가 올바르지 않습니다.' : `HTTP ${r.status}`
    try { const j = await r.json(); if (typeof j.detail === 'string') msg = j.detail } catch { /* 기본 문구 */ }
    throw new ApiError(r.status, msg)
  }
  return (await r.json()) as Me
}

export async function authLogout(): Promise<void> { await authCall('POST', '/auth/logout') }

// 내 비밀번호 변경(#313). 성공하면 서버가 세션을 새로 발급한다(쿠키 교체). 실패 사유(현재 비밀번호 오류 403, 규칙 위반 422, 시도 과다 429)를 문구로 돌려준다.
export async function authChangePassword(currentPassword: string, newPassword: string): Promise<void> {
  const r = await authCall('PATCH', '/auth/password', { current_password: currentPassword, new_password: newPassword })
  if (!r.ok) {
    let msg = `HTTP ${r.status}`
    try {
      const j = await r.json()
      if (typeof j.detail === 'string') msg = j.detail
      else if (Array.isArray(j.detail) && j.detail[0]?.msg) msg = String(j.detail[0].msg)
    } catch { /* 기본 문구 */ }
    throw new ApiError(r.status, msg)
  }
}

export async function authMe(): Promise<Me | null> {
  const r = await authCall('GET', '/auth/me')
  return r.ok ? ((await r.json()) as Me) : null
}

export interface CatalogMetric { metric: string; label: string; help: string; threshold_key: 'max_drop_pp' | 'max_increase_pct'; default: number; min: number; max: number; step: number; unit_label: string }
export interface CatalogCheck { name: string; metric: string; label: string; help: string; unit: string; direction: string; threshold_key: 'min_value' | 'max_value'; default: number; file: string }
export interface SpecRule {
  metric: string; max_drop_pp?: number; max_increase_pct?: number; min_value?: number; max_value?: number
  severity?: string; optional?: boolean; when_missing?: string; required?: boolean; locked?: boolean
}
export interface PolicySpec {
  version?: number; name?: string; mode?: 'enforce' | 'observe'; on_warn?: 'pass' | 'require_approval'; rules: SpecRule[]
  declared_metrics?: Record<string, { unit: string; direction: string; check?: string }>
  allowed_models?: { models: string[]; on_violation?: string }
  approval?: unknown; resolved?: unknown; [key: string]: unknown
}
export interface Starter { id: string; label: string; help: string; mode: 'enforce' | 'observe'; on_warn: 'pass' | 'require_approval'; checks: string[]; rules: SpecRule[] }
export interface PolicyCatalog { metrics: CatalogMetric[]; checks: CatalogCheck[]; starters: Starter[] }
export interface PolicyCheckResult { ok: boolean; spec: PolicySpec | null; error: string | null }

const p = (slug: string) => `/projects/${encodeURIComponent(slug)}`
export const api = {
  projects: () => call<Project[]>('GET', '/projects'),
  project: (s: string) => call<Project>('GET', p(s)),
  datasets: (s: string) => call<DatasetRow[]>('GET', `${p(s)}/datasets`),
  approveDataset: (s: string, id: string, evidence: string) => call<DatasetRow>('POST', `${p(s)}/datasets/${id}/approve`, { evidence }),
  policies: (s: string) => call<PolicyRow[]>('GET', `${p(s)}/policies`),
  policyCatalog: (s: string) => call<PolicyCatalog>('GET', `${p(s)}/policy-catalog`),
  checkPolicy: (s: string, body: { spec?: PolicySpec; yaml?: string }) => call<PolicyCheckResult>('POST', `${p(s)}/policy-check`, body),
  createPolicy: (s: string, spec: PolicySpec) => call<PolicyRow>('POST', `${p(s)}/policies`, { spec }),
  approveThresholds: (s: string, id: string, evidence: string) => call<PolicyRow>('POST', `${p(s)}/policies/${id}/approve-thresholds`, { evidence }),
  runs: (s: string) => call<RunRow[]>('GET', `${p(s)}/runs`),
  cancelRun: (s: string, id: string) => call<RunRow>('POST', `${p(s)}/runs/${id}/cancel`),
  retryRun: (s: string, id: string) => call<RunRow>('POST', `${p(s)}/runs/${id}/retry`),
  createRun: (s: string, body: RunCreate) => call<RunCreated>('POST', `${p(s)}/runs`, body),
  createComparison: (s: string, baseRunId: string, headRunId: string) =>
    call<ComparisonRow>('POST', `${p(s)}/comparisons`, { base_run_id: baseRunId, head_run_id: headRunId }),
  audit: (s: string, limit = 100, offset = 0) => call<AuditRow[]>('GET', `${p(s)}/audit?limit=${limit}&offset=${offset}`),
  comparisons: (s: string) => call<ComparisonRow[]>('GET', `${p(s)}/comparisons`),
  comparison: (s: string, id: string) => call<{ id: string; result: Comparison }>('GET', `${p(s)}/comparisons/${id}`),
  decisions: (s: string, cid: string) => call<DecisionRow[]>('GET', `${p(s)}/comparisons/${cid}/decisions`),
  projectDecisions: (s: string, limit = 100) => call<DecisionRow[]>('GET', `${p(s)}/decisions?limit=${limit}`),
  decide: (s: string, cid: string, policyId: string) => call<DecisionCreated>('POST', `${p(s)}/comparisons/${cid}/decision`, { policy_id: policyId }),
  override: (s: string, did: string, reason: string) => call<DecisionRow>('POST', `${p(s)}/decisions/${did}/override`, { reason }),
  reviewQueue: (s: string, runId: string) => call<ReviewQueue>('GET', `${p(s)}/runs/${runId}/review-queue`),
  review: (s: string, runId: string, caseId: string, score: number) => call<unknown>('POST', `${p(s)}/runs/${runId}/review/${encodeURIComponent(caseId)}`, { score }),
  // 점수 척도(#55)
  scoreConfigs: (s: string, includeArchived = false) =>
    call<ScoreConfigRow[]>('GET', `${p(s)}/score-configs${includeArchived ? '?include_archived=true' : ''}`),
  createScoreConfig: (s: string, body: { name: string; data_type: ScoreDataType; min_value?: number | null; max_value?: number | null; categories?: ScoreCategory[] | null; description?: string | null }) =>
    call<ScoreConfigRow>('POST', `${p(s)}/score-configs`, body),
  archiveScoreConfig: (s: string, id: string) => call<ScoreConfigRow>('POST', `${p(s)}/score-configs/${id}/archive`),
  // 영속 검토 큐(#56)
  queues: (s: string) => call<QueueRow[]>('GET', `${p(s)}/queues`),
  createQueue: (s: string, body: { name: string; description?: string; score_config_ids?: string[] }) =>
    call<QueueRow>('POST', `${p(s)}/queues`, body),
  populateQueue: (s: string, qid: string, runId: string, top?: number) =>
    call<{ added: number; skipped: number }>('POST', `${p(s)}/queues/${qid}/populate`, top != null ? { run_id: runId, top } : { run_id: runId }),
  queueItems: (s: string, qid: string, status?: AnnotationStatus) =>
    call<QueueItemRow[]>('GET', `${p(s)}/queues/${qid}/items${status ? `?status=${status}` : ''}`),
  claimItem: (s: string, qid: string, iid: string) => call<QueueItemRow>('POST', `${p(s)}/queues/${qid}/items/${iid}/claim`),
  completeItem: (s: string, qid: string, iid: string, body: { config_id?: string; score_value: unknown; note?: string }) =>
    call<QueueItemRow>('POST', `${p(s)}/queues/${qid}/items/${iid}/complete`, body),
  // 관측(#96) — 프로젝트 경계 밖(플랫폼 지표). 로그인 필요.
  obsPanels: () => call<PanelCatalog>('GET', '/observability/panels'),
  obsPanel: (id: string, range: string) => call<PanelData>('GET', `/observability/panels/${encodeURIComponent(id)}?range=${encodeURIComponent(range)}`),
  usage: (s: string, group = 'team,agent') => call<UsageResponse>('GET', `${p(s)}/usage?group=${encodeURIComponent(group)}`),
  // API 키(#60, CI/머신 인증). 프로젝트 경계 밖, 호출자 기준.
  listKeys: () => call<ApiKeyRow[]>('GET', '/keys'),
  createKey: (body: { name: string; expires_in_days?: number }) => call<ApiKeyCreated>('POST', '/keys', body),
  revokeKey: (id: string) => call<ApiKeyRow>('POST', `/keys/${encodeURIComponent(id)}/revoke`),
  // 모델·제공사 설정(#324). 본문이 없는 쓰기도 {} 를 보낸다: 쿠키 세션의 CSRF 검사가 JSON Content-Type 을 요구한다.
  llmKinds: () => call<LlmKind[]>('GET', '/llm/kinds'),
  llmProviders: () => call<LlmProviderRow[]>('GET', '/llm/providers'),
  createLlmProvider: (body: LlmProviderCreate) => call<LlmProviderRow>('POST', '/llm/providers', body),
  updateLlmProvider: (id: string, body: { enabled?: boolean; api_key?: string }) =>
    call<LlmProviderRow>('PATCH', `/llm/providers/${encodeURIComponent(id)}`, body),
  deleteLlmProvider: (id: string) => call<{ deleted: boolean; cleared_roles: LlmRole[] }>('DELETE', `/llm/providers/${encodeURIComponent(id)}`, {}),
  testLlmProvider: (id: string) => call<LlmTestResult>('POST', `/llm/providers/${encodeURIComponent(id)}/test`, {}),
  llmModels: () => call<LlmModelRow[]>('GET', '/llm/models'),
  llmRoles: () => call<LlmRoles>('GET', '/llm/roles'),
  setLlmRole: (role: LlmRole, modelId: string) => call<LlmRoleSaved>('PUT', `/llm/roles/${role}`, { model_id: modelId }),
  clearLlmRole: (role: LlmRole) => call<{ cleared: boolean }>('DELETE', `/llm/roles/${role}`, {}),
  // 알림 채널(#323, 플랫폼 관리자). 본문이 없는 변경 요청도 {} 를 보낸다: 쿠키 인증은 Content-Type: application/json 을 요구한다.
  notificationMeta: () => call<NotificationMeta>('GET', '/notifications/meta'),
  notificationChannels: () => call<NotificationChannel[]>('GET', '/notifications/channels'),
  createNotificationChannel: (body: { kind: string; name: string; url: string; events: string[] }) =>
    call<NotificationChannel>('POST', '/notifications/channels', body),
  updateNotificationChannel: (id: string, body: { name?: string; url?: string; events?: string[]; enabled?: boolean }) =>
    call<NotificationChannel>('PATCH', `/notifications/channels/${encodeURIComponent(id)}`, body),
  deleteNotificationChannel: (id: string) => call<{ deleted: boolean }>('DELETE', `/notifications/channels/${encodeURIComponent(id)}`, {}),
  testNotificationChannel: (id: string) => call<NotificationDelivery>('POST', `/notifications/channels/${encodeURIComponent(id)}/test`, {}),
  notificationDeliveries: (id: string) => call<NotificationDelivery[]>('GET', `/notifications/channels/${encodeURIComponent(id)}/deliveries`),
}
