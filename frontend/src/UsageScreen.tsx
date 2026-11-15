import { useEffect, useState } from 'react'
import { api } from './api'
import type { UsageGroup, UsageResponse } from './api'
import { EmptyLine, KpiCard, KpiGrid, PageHeader, Panel } from './layout'

const GROUPS: [string, string][] = [['team,agent', '팀 · 에이전트'], ['team', '팀'], ['agent', '에이전트'], ['model', '모델']]
const COL: Record<string, string> = { team: '팀', agent: '에이전트', model: '모델' }

const num = (n: number) => n.toLocaleString('ko-KR')

function costCell(g: UsageGroup) {
  if (g.cost_usd === null) return <span className="muted" title="가격이 등록되지 않은 모델의 실행. 0원이 아닙니다.">모름</span>
  const v = `$${g.cost_usd.toFixed(6)}`
  return g.cost_status === 'partial' ? <span title="일부 실행의 비용을 몰라 실제 비용은 이보다 큽니다.">{v} (하한)</span> : <>{v}</>
}

/** 사용량(읽기 전용, #130): 저장된 실행 결과 요약을 팀·에이전트·모델별로 합산해 보여 준다. 한도·알림·차단은 하지 않는다. */
export default function UsageScreen({ slug }: { slug: string }) {
  const [group, setGroup] = useState('team,agent')
  const [data, setData] = useState<UsageResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    api.usage(slug, group)
      .then((d) => { if (live) setData(d) })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : String(e)) })
    return () => { live = false }
  }, [slug, group])

  const cols = data?.group_by ?? group.split(',')
  const g = data?.groups ?? []
  const sum = (f: (x: UsageGroup) => number | null) => g.reduce((acc, x) => acc + (f(x) ?? 0), 0)
  const anyUnknownTokens = g.some((x) => x.tokens === null)
  const anyUnknownCost = g.some((x) => x.cost_usd === null || x.cost_status === 'partial')
  const costKnown = sum((x) => x.cost_usd)
  return (
    <div className="stack">
      <PageHeader eyebrow="USAGE" title="토큰·비용 사용량" desc="성공한 실행의 에이전트·판정 호출 합계(읽기 전용, 한도·차단 없음)."
        actions={<label>묶는 기준 <select aria-label="묶는 기준" value={group} onChange={(e) => setGroup(e.target.value)}>
          {GROUPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select></label>} />
      {error && <p role="alert" className="err">{error}</p>}
      {!data && !error && <p role="status" className="muted">불러오는 중…</p>}
      {data && g.length > 0 && (
        <KpiGrid>
          <KpiCard label="실행" tone="muted" value={`${num(sum((x) => x.runs))}회`} />
          <KpiCard label="호출" tone="muted" value={`${num(sum((x) => x.calls))}회`} />
          <KpiCard label="토큰" value={`${num(sum((x) => x.tokens))}${anyUnknownTokens ? '+' : ''} tok`} />
          <KpiCard label="비용" tone={anyUnknownCost ? 'warn' : 'good'}
            value={anyUnknownCost ? (costKnown > 0 ? `≥ $${costKnown.toFixed(2)}` : '가격 미등록') : `$${costKnown.toFixed(2)}`}
            sub={anyUnknownCost ? '가격 미등록 모델 포함(하한)' : '전부 측정됨'} />
        </KpiGrid>
      )}
      {data && g.length === 0 && (
        <Panel><EmptyLine>집계할 성공한 실행이 없습니다. <code>arg run --team 팀 --agent 에이전트</code> 로 태그를 붙이면 팀·에이전트별로 묶입니다.</EmptyLine></Panel>
      )}
      {data && g.length > 0 && (
        <>
          <Panel title="묶음별 합계" id="usage-table" flush aside={`최근 성공 실행 ${num(data.runs_considered)}건 기준`}>
            <table className="metrics">
              <thead><tr>{cols.map((c) => <th key={c} scope="col">{COL[c] ?? c}</th>)}<th scope="col">실행</th><th scope="col">호출</th><th scope="col">토큰</th><th scope="col">비용</th></tr></thead>
              <tbody>
                {g.map((x) => (
                  <tr key={cols.map((c) => x.key[c]).join('|')}>
                    {cols.map((c) => <td key={c}>{x.key[c]}</td>)}
                    <td>{num(x.runs)}</td>
                    <td>{num(x.calls)}</td>
                    <td>{x.tokens === null ? <span className="muted">모름</span> : num(x.tokens)}
                      {x.agent_tokens != null && <div className="muted">에이전트 {num(x.agent_tokens)} · 판정 {x.judge_tokens != null ? num(x.judge_tokens) : '모름'}</div>}</td>
                    <td>{costCell(x)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
          <p className="note">
            최근 성공 실행 {num(data.runs_considered)}건 기준{data.runs_considered >= data.limit ? ` (상한 ${num(data.limit)}건에서 잘림)` : ''}
            {data.skipped_runs > 0 ? ` · 형식을 읽지 못해 건너뛴 실행 ${num(data.skipped_runs)}건` : ''}. {g.some((x) => x.cost_status !== 'measured') ? "비용이 '모름' 또는 '(하한)'인 행에는 가격이 등록되지 않은 모델의 실행이 섞여 있습니다." : ''}
          </p>
        </>
      )}
    </div>
  )
}
