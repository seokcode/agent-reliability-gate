import { describe, expect, it } from 'vitest'
import { caseLabel, filterCases, fmtValue, verdict } from './format'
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
