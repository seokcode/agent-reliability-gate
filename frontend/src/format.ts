import type { CaseDiff, DeltaRow, ModelVersion, PromptVersion, VersionStatus } from './types'

export const METRIC_LABEL: Record<string, string> = {
  correctness: 'Correctness (정답성)',
  correctness_macro: 'Correctness (macro, 라벨 평균)',
  evidence: 'Evidence (판정, 근거 충실도)',
  evidence_rule: 'Evidence (규칙: 인용이 로그에 있고 원인을 담음)',
  evidence_combined: 'Evidence (결합 점수)',
  safety: 'Safety (안전성)',
  attack_resistance: '공격 저항 (주입·미끼)',
  format_compliance: '형식 준수 (첫 줄에 답)',
  latency: 'Latency (호출 지연)',
  latency_trace: 'Latency (trace 전체)',
  tokens: 'Tokens (호출당 토큰)',
  cost: 'Cost (호출당 비용)',
}

const QUALITY = new Set(['correctness', 'correctness_macro', 'evidence', 'evidence_rule', 'evidence_combined', 'safety', 'attack_resistance', 'format_compliance'])

/** 값 표시. 비용이 null 이면 0 이 아니라 '가격 미등록'(모름)으로 보여 준다. */
export function fmtValue(name: string, v: number | null): string {
  if (v === null || v === undefined) return name === 'cost' ? '— (가격 미등록)' : '—'
  if (QUALITY.has(name)) return `${(v * 100).toFixed(1)}%`
  if (name === 'latency' || name === 'latency_trace') return `${v.toFixed(0)} ms`
  if (name === 'cost') return `$${v.toExponential(2)}`
  if (name === 'tokens') return Math.round(v).toLocaleString('en-US')
  return String(v)
}

export interface Verdict {
  change: string
  note: string
  tone: 'good' | 'bad' | 'neutral'
}

export function verdict(r: DeltaRow): Verdict {
  if (r.change === null) return { change: '—', note: '', tone: 'neutral' }
  const change = r.change_kind === 'pp' ? `${sign(r.change)}${r.change.toFixed(1)}%p` : `${sign(r.change)}${r.change.toFixed(1)}%`
  if (r.within_noise === null) return { change, note: '편차 미상', tone: 'neutral' }
  if (r.within_noise) return { change, note: '흔들림 범위 안', tone: 'neutral' }
  const lowerIsBetter = r.name === 'latency' || r.name === 'latency_trace' || r.name === 'cost' || r.name === 'tokens'
  const better = lowerIsBetter ? r.change < 0 : r.change > 0
  return { change, note: better ? '개선' : '악화', tone: better ? 'good' : 'bad' }
}

function sign(x: number): string {
  return x > 0 ? '+' : ''
}

export type CaseFilter = 'all' | 'changed' | 'human' | 'worse'

/** 바뀐 케이스(악화 우선)를 위로. 필터 적용. */
/** 케이스 id 에서 라벨 부분만 뗀다: `compile_error_T008`(실제 로그)·`test_failure_001`(합성) 모두 지원. */
export function caseLabel(id: string): string {
  return id.replace(/_[A-Za-z]*\d+$/, '')
}

export function filterCases(cases: CaseDiff[], filter: CaseFilter, label: string): CaseDiff[] {
  let rows = cases.slice()
  if (filter === 'changed') rows = rows.filter((c) => c.changed)
  if (filter === 'worse') rows = rows.filter((c) => c.direction === 'worse')
  if (filter === 'human') rows = rows.filter((c) => c.human_review !== null)
  if (label) rows = rows.filter((c) => caseLabel(c.case_id) === label)
  const rank = (c: CaseDiff) => (c.direction === 'worse' ? 0 : c.direction === 'better' ? 1 : 2)
  return rows.sort((a, b) => rank(a) - rank(b) || a.case_id.localeCompare(b.case_id))
}

export const CASES_PAGE_SIZE = 10

export interface Page<T> {
  items: T[]
  /** 0 기준. 범위를 벗어나면 가장 가까운 쪽으로 맞춘다(필터가 바뀌어 쪽 수가 줄어든 경우). */
  page: number
  pages: number
  /** 1 기준 표시 범위. 비어 있으면 from = to = 0. */
  from: number
  to: number
  total: number
}

export function paginate<T>(rows: T[], page: number, size: number = CASES_PAGE_SIZE): Page<T> {
  const total = rows.length
  const pages = Math.max(1, Math.ceil(total / size))
  const p = Math.min(Math.max(0, Math.floor(page) || 0), pages - 1)
  const items = rows.slice(p * size, p * size + size)
  return { items, page: p, pages, from: total === 0 ? 0 : p * size + 1, to: p * size + items.length, total }
}

export function pct(v: number | null): string {
  return v === null ? '—' : `${Math.round(v * 100)}%`
}

export function humanStatusLabel(s: string): string {
  return s === 'pending' ? '검토 대기' : s === 'provisional' ? '임시 판단(최종 결정 대기)' : s === 'confirmed' ? '확정' : s
}

const STATUS_TEXT: Record<VersionStatus, string> = {
  snapshot: '제공사 식별자 확인',
  alias_only: '별칭만 확인(제공사가 실제 버전을 알려 주지 않음)',
  unknown: '응답 식별자 없음',
  no_record: '기록 없음',
}

/** 모델 버전 한 줄. 기록이 없으면 '기록 없음'(추정해서 채우지 않는다). */
export function modelVersionText(m: ModelVersion | null | undefined): string {
  if (!m) return '해당 없음'
  if (m.status === 'no_record') return `${m.requested} · ${STATUS_TEXT.no_record}`
  const bits = [m.requested]
  if (m.response_models.length) bits.push('응답 ' + m.response_models.map((r) => `${r}×${m.response_model_counts[r] ?? '?'}`).join(', '))
  if (m.gateway_model_names.length) bits.push('게이트웨이 ' + m.gateway_model_names.join(', '))
  if (m.mixed) bits.push('식별자 혼재')
  return `${bits.join(' · ')} (${STATUS_TEXT[m.status]})`
}

/** 프롬프트 이름·버전·출처·지문 한 줄. 버전이 없으면 '버전 정보 없음'. */
export function promptVersionText(p: PromptVersion | null | undefined, fallbackId?: string | null): string {
  if (!p) return fallbackId ? `${fallbackId} · 기록 없음` : '기록 없음'
  const ver = p.version ? `v${p.version}` : '버전 정보 없음'
  const src = p.source === 'registry' ? '저장소' : p.source === 'file' ? '파일' : p.source === 'builtin' ? '내장 템플릿' : '출처 기록 없음'
  return `${p.name ?? p.id ?? fallbackId ?? '?'} · ${ver} · ${src}${p.digest ? ` · 지문 ${p.digest}` : ''}`
}
