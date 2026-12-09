import { describe, expect, it } from 'vitest'
import type { DecisionRow, RunRow } from './api'
import { blocksMerge, decisionCounts, decisionTrend, passRate, runStatusCounts, topViolations } from './dashboard'

const run = (status: RunRow['status']): RunRow => ({ id: status, ref: 'head', model: 'm', prompt_id: 'p', status, error: null, started_at: null, finished_at: null })
const dec = (effective: DecisionRow['decision'], extra: Partial<DecisionRow> = {}): DecisionRow => ({
  id: Math.random().toString(), comparison_id: 'c', decision: effective, effective_decision: effective, reasons: [], overridden_by: null, override_reason: null, created_at: '', ...extra,
})

describe('dashboard 집계', () => {
  it('실행 상태를 모든 상태에 대해 세고 모르는 상태는 무시한다', () => {
    const c = runStatusCounts([run('succeeded'), run('succeeded'), run('failed'), { ...run('running'), status: 'weird' as never }])
    expect(c).toMatchObject({ succeeded: 2, failed: 1, running: 0, queued: 0, timed_out: 0, cancelled: 0 })
  })

  it('결정 개수는 예외 승인을 반영한 최종 결정 기준이고 예외 승인 건수를 따로 센다', () => {
    const ds = [dec('pass'), dec('fail'), dec('pass', { decision: 'fail', overridden_by: 'carol' }), dec('not_ready')]
    const c = decisionCounts(ds)
    expect(c.byDecision).toEqual({ pass: 2, warn: 0, fail: 1, not_ready: 1 })
    expect(c.overridden).toBe(1)
    expect(c.total).toBe(4)
  })

  it('통과율은 warn 을 통과로 세고 결정이 없으면 0% 가 아니라 null 이다', () => {
    expect(passRate([])).toBeNull()
    expect(passRate([dec('pass'), dec('warn'), dec('fail'), dec('not_ready')])).toBe(0.5)
  })

  it('추이는 시간 순으로 뒤집고 n 개로 자른다(API 는 최신순)', () => {
    const newestFirst = [dec('fail'), dec('warn'), dec('pass')]
    expect(decisionTrend(newestFirst)).toEqual(['pass', 'warn', 'fail'])
    expect(decisionTrend(newestFirst, 2)).toEqual(['warn', 'fail'])          // 최신 2개만 남기고 시간 순
  })

  it('위반 규칙은 강제된 것만 세고 참고용·문자열 사유·잘못된 항목은 무시하며 동률은 이름순이다', () => {
    const ds = [
      dec('fail', { reasons: [{ rule: 'metric.correctness', enforced: true }, { rule: 'metric.cost', enforced: false }, '문자열 사유', null, { nope: 1 }] }),
      dec('fail', { reasons: [{ rule: 'metric.correctness', enforced: true }, { rule: 'metric.safety' }] }),
      dec('warn', { reasons: [{ rule: 'metric.cost', enforced: true }] }),
    ]
    expect(topViolations(ds)).toEqual([{ rule: 'metric.correctness', count: 2 }, { rule: 'metric.cost', count: 1 }, { rule: 'metric.safety', count: 1 }])
    expect(topViolations(ds, 1)).toHaveLength(1)
    expect(topViolations([])).toEqual([])
  })
})

describe('observe·승인 대기 집계(#348)', () => {
  it('관찰 모드 fail 은 실제 차단에서 빼고 따로 센다', () => {
    const ds = [dec('fail', { mode: 'observe' }), dec('fail'), dec('warn', { requires_approval: true }), dec('warn'), dec('pass', { mode: 'observe' })]
    const c = decisionCounts(ds)
    expect(c.enforcedBlocked).toBe(2)
    expect(c.observed).toBe(2)
    expect(c.observedWouldBlock).toBe(1)
  })
  it('승인된 승인 대기 warn 은 막지 않는다', () => {
    expect(blocksMerge(dec('warn', { requires_approval: true, overridden_by: 'approver' }))).toBe(false)
    expect(blocksMerge(dec('warn', { requires_approval: true }))).toBe(true)
    expect(blocksMerge(dec('fail', { mode: 'observe' }))).toBe(false)
  })
})
