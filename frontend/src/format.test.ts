import { describe, expect, it } from 'vitest'
import { METRIC_LABEL, caseLabel, filterCases, fmtValue, modelVersionText, paginate, promptVersionText, verdict } from './format'
import type { CaseDiff, DeltaRow } from './types'

const row = (o: Partial<DeltaRow>): DeltaRow => ({ name: 'correctness', base: 0.9, head: 0.8, change: -10, change_kind: 'pp', within_noise: false, ...o })
const cd = (id: string, direction: CaseDiff['direction'], changed = direction !== null, human = false): CaseDiff => ({
  case_id: id, base_correct_rate: 1, head_correct_rate: 0, base_label: 'a', head_label: 'b', changed, direction,
  trace_base: null, trace_head: null, human_review: human ? { status: 'pending' } : null,
})

describe('fmtValue', () => {
  it('shows null cost as 가격 미등록 (not zero)', () => {
    expect(fmtValue('cost', null)).toBe('— (가격 미등록)')
    expect(fmtValue('correctness', null)).toBe('—')
  })
  it('formats ratios and latency', () => {
    expect(fmtValue('correctness', 0.9306)).toBe('93.1%')
    expect(fmtValue('latency', 707.2)).toBe('707 ms')
  })
})

describe('verdict', () => {
  it('marks drop outside noise as 악화', () => {
    expect(verdict(row({}))).toMatchObject({ change: '-10.0%p', note: '악화', tone: 'bad' })
  })
  it('treats lower cost as 개선 and within noise as neutral', () => {
    expect(verdict(row({ name: 'cost', change: -30, change_kind: 'pct' }))).toMatchObject({ note: '개선', tone: 'good' })
    expect(verdict(row({ within_noise: true }))).toMatchObject({ note: '흔들림 범위 안', tone: 'neutral' })
  })
})

describe('filterCases', () => {
  const all = [cd('b_001', null), cd('a_002', 'better'), cd('a_001', 'worse'), cd('c_001', null, false, true)]
  it('puts worse first, then better, then unchanged', () => {
    expect(filterCases(all, 'all', '').map((c) => c.case_id)).toEqual(['a_001', 'a_002', 'b_001', 'c_001'])
  })
  it('filters by changed / human / label', () => {
    expect(filterCases(all, 'changed', '').map((c) => c.case_id)).toEqual(['a_001', 'a_002'])
    expect(filterCases(all, 'human', '').map((c) => c.case_id)).toEqual(['c_001'])
    expect(filterCases(all, 'all', 'b').map((c) => c.case_id)).toEqual(['b_001'])
  })
})

describe('caseLabel', () => {
  it('합성(숫자)과 실제 로그(T+숫자) 케이스 id에서 라벨만 남긴다', () => {
    expect(caseLabel('test_failure_001')).toBe('test_failure')
    expect(caseLabel('compile_error_T008')).toBe('compile_error')
    expect(caseLabel('missing_secret_or_config_112')).toBe('missing_secret_or_config')
  })
})

describe('paginate', () => {
  const rows = Array.from({ length: 25 }, (_, i) => i + 1)
  it('splits into pages of 10 with 1-based display range', () => {
    const p0 = paginate(rows, 0)
    expect(p0).toMatchObject({ page: 0, pages: 3, from: 1, to: 10, total: 25 })
    expect(p0.items).toEqual(rows.slice(0, 10))
    expect(paginate(rows, 2)).toMatchObject({ page: 2, from: 21, to: 25 })
    expect(paginate(rows, 2).items).toHaveLength(5)
  })
  it('clamps out-of-range pages and handles empty and exact multiples', () => {
    expect(paginate(rows, 99).page).toBe(2)
    expect(paginate(rows, -3).page).toBe(0)
    expect(paginate(rows, Number.NaN).page).toBe(0)
    expect(paginate([], 4)).toMatchObject({ page: 0, pages: 1, from: 0, to: 0, total: 0, items: [] })
    expect(paginate(rows.slice(0, 20), 1)).toMatchObject({ pages: 2, from: 11, to: 20 })
  })
})


describe('토큰 지표(운영 실데이터 화면에서 발견)', () => {
  it('토큰은 라벨이 있고 정수로 보인다', () => {
    expect(METRIC_LABEL.tokens).toBe('Tokens (호출당 토큰)')
    expect(fmtValue('tokens', 426.4166666666667)).toBe('426')
    expect(fmtValue('tokens', 1234.6)).toBe('1,235')
  })

  it('토큰이 늘면 개선이 아니라 악화다(낮을수록 좋음)', () => {
    const up = verdict({ name: 'tokens', base: 426, head: 442, change: 3.6, change_kind: 'pct', within_noise: false } as never)
    expect(up.note).toBe('악화')
    const down = verdict({ name: 'tokens', base: 442, head: 426, change: -3.6, change_kind: 'pct', within_noise: false } as never)
    expect(down.note).toBe('개선')
  })
})

describe('version text', () => {
  const base = { requested: 'solar-mini4', response_models: [] as string[], response_model_counts: {}, response_model_missing_calls: null, gateway_model_names: [] as string[], gateway_model_ids: [], gateway_versions: [], status: 'no_record' as const, mixed: false }
  it('shows 기록 없음 when there is no record and 해당 없음 when the role is absent', () => {
    expect(modelVersionText(base)).toBe('solar-mini4 · 기록 없음')
    expect(modelVersionText(null)).toBe('해당 없음')
  })
  it('flags mixed identifiers and alias-only responses', () => {
    const m = { ...base, status: 'snapshot' as const, response_models: ['a-1', 'a-2'], response_model_counts: { 'a-1': 5, 'a-2': 1 }, mixed: true }
    expect(modelVersionText(m)).toContain('식별자 혼재')
    expect(modelVersionText({ ...base, status: 'alias_only', response_models: ['solar-mini4'], response_model_counts: { 'solar-mini4': 3 } })).toContain('별칭만 확인')
  })
  it('prompt text says 버전 정보 없음 for file prompts without a version', () => {
    expect(promptVersionText({ id: 'ci', name: 'ci', version: null, source: 'file', digest: 'abc' })).toBe('ci · 버전 정보 없음 · 파일 · 지문 abc')
    expect(promptVersionText({ id: 'ci@v3', name: 'ci', version: 3, source: 'registry', digest: null })).toBe('ci · v3 · 저장소')
    expect(promptVersionText(undefined, 'ci_terse')).toBe('ci_terse · 기록 없음')
  })
})
