// 대시보드 집계(순수 함수; #15). 앱 도메인 지표만 다룬다: 실행 상태, release 결정, 위반 규칙. 인프라 시계열(CPU·지연 히스토그램)은 범위 밖이다.
import type { Decision, DecisionRow, RunRow, RunStatus } from './api'

export const RUN_STATUSES: RunStatus[] = ['queued', 'running', 'succeeded', 'failed', 'timed_out', 'cancelled']
export const DECISIONS: Decision[] = ['pass', 'warn', 'fail', 'not_ready']

export function runStatusCounts(runs: RunRow[]): Record<RunStatus, number> {
  const out = Object.fromEntries(RUN_STATUSES.map((s) => [s, 0])) as Record<RunStatus, number>
  for (const r of runs) if (r.status in out) out[r.status] += 1
  return out
}

/** 최종 결정(예외 승인 반영)별 개수. overridden 은 예외 승인으로 통과 처리된 건수다. */
export function decisionCounts(ds: DecisionRow[]): { byDecision: Record<Decision, number>; overridden: number; total: number; observed: number; observedWouldBlock: number; enforcedBlocked: number } {
  const by = Object.fromEntries(DECISIONS.map((d) => [d, 0])) as Record<Decision, number>
  let overridden = 0, observed = 0, observedWouldBlock = 0, enforcedBlocked = 0
  for (const d of ds) {
    if (d.effective_decision in by) by[d.effective_decision] += 1
    if (d.overridden_by) overridden += 1
    if (d.mode === 'observe') { observed += 1; if (d.effective_decision === 'fail' || d.effective_decision === 'not_ready') observedWouldBlock += 1 }
    else if (blocksMerge(d)) enforcedBlocked += 1
  }
  // #348: observe 의 fail 은 병합을 막지 않았다. 실제로 막은 건수(enforcedBlocked)와 관찰만 한 건수를 따로 센다
  return { byDecision: by, overridden, total: ds.length, observed, observedWouldBlock, enforcedBlocked }
}

/** 이 결정이 실제로 병합을 막았나(#348). observe 는 막지 않는다. 승인 대기 warn(#329)은 승인(override) 전까지 막는다. */
export function blocksMerge(d: Pick<DecisionRow, 'effective_decision' | 'mode' | 'requires_approval' | 'overridden_by'>): boolean {
  if (d.mode === 'observe') return false
  return d.effective_decision === 'fail' || d.effective_decision === 'not_ready' || (d.effective_decision === 'warn' && !!d.requires_approval && !d.overridden_by)
}

/** 통과율 = (pass + warn) / 전체. warn 은 차단하지 않으므로 통과로 센다. 결정이 없으면 null(0% 와 구분). */
export function passRate(ds: DecisionRow[]): number | null {
  if (ds.length === 0) return null
  const { byDecision } = decisionCounts(ds)
  return (byDecision.pass + byDecision.warn) / ds.length
}

/** 시간 순(오래된 것 → 최신) 최종 결정 열. API 는 최신순으로 주므로 뒤집는다. n 개만 남긴다. */
export function decisionTrend(ds: DecisionRow[], n = 20): Decision[] {
  return ds.slice(0, n).map((d) => d.effective_decision).reverse()
}

export interface Violation { rule: string; count: number }

/** 자주 위반된 규칙 상위 top. 승인 전이라 참고용(enforced=false)인 위반과 사유 문자열(규칙 이름이 없음)은 세지 않는다. */
export function topViolations(ds: DecisionRow[], top = 5): Violation[] {
  const c = new Map<string, number>()
  for (const d of ds) {
    for (const r of d.reasons) {
      const o = r as { rule?: unknown; enforced?: unknown }
      if (!o || typeof o !== 'object' || typeof o.rule !== 'string' || o.enforced === false) continue
      c.set(o.rule, (c.get(o.rule) ?? 0) + 1)
    }
  }
  return [...c.entries()].map(([rule, count]) => ({ rule, count })).sort((a, b) => b.count - a.count || a.rule.localeCompare(b.rule)).slice(0, top)
}
