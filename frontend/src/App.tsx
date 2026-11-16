import { useEffect, useMemo, useState } from 'react'
import { useRegisterSW } from 'virtual:pwa-register/react'
import { lastFetched, loadComparison, loadIndex } from './data'
import { caseLabel, filterCases, paginate, fmtValue, humanStatusLabel, METRIC_LABEL, modelVersionText, pct, promptVersionText, verdict, type CaseFilter } from './format'
import type { CaseDiff, Comparison, IndexEntry, TraceRef } from './types'
import './index.css'

function useOnline(): boolean {
  const [on, setOn] = useState(navigator.onLine)
  useEffect(() => {
    const up = () => setOn(true)
    const down = () => setOn(false)
    window.addEventListener('online', up)
    window.addEventListener('offline', down)
    return () => {
      window.removeEventListener('online', up)
      window.removeEventListener('offline', down)
    }
  }, [])
  return on
}

export function MetricsTable({ data }: { data: Comparison }) {
  return (
    <table className="metrics">
      <thead>
        <tr>
          <th>지표</th>
          <th>Base</th>
          <th>Head</th>
          <th>변화</th>
          <th>판정</th>
        </tr>
      </thead>
      <tbody>
        {data.comparison.delta
          .filter((r) => r.base !== null || r.head !== null || r.name === 'cost')   // 값이 둘 다 없는 행(예: 판정을 끈 Evidence)은 숨김. 비용은 '가격 미등록'을 보여 줘야 해서 유지
          .map((r) => {
          const v = verdict(r)
          return (
            <tr key={r.name}>
              <th scope="row">{METRIC_LABEL[r.name] ?? r.name}</th>
              <td>{fmtValue(r.name, r.base)}</td>
              <td>{fmtValue(r.name, r.head)}</td>
              <td className={`tone-${v.tone}`}>{v.change}</td>
              <td>
                {v.note && <span className={`pill tone-${v.tone}`}>{v.note}</span>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function TraceLink({ t, tag }: { t: TraceRef | null; tag: string }) {
  if (!t) return <span className="muted">—</span>
  if (!t.url) return <span className="muted" title={t.trace_id}>{tag}</span>
  return (
    <a href={t.url} target="_blank" rel="noreferrer">
      {tag}
    </a>
  )
}

export function CasesTable({ cases }: { cases: CaseDiff[] }) {
  const [filter, setFilter] = useState<CaseFilter>('changed')
  const [label, setLabel] = useState('')
  const labels = useMemo(() => Array.from(new Set(cases.map((c) => caseLabel(c.case_id)))).sort(), [cases])
  const [page, setPage] = useState(0)
  useEffect(() => setPage(0), [cases])      // 다른 비교를 열면 첫 쪽부터
  const filtered = useMemo(() => filterCases(cases, filter, label), [cases, filter, label])
  const view = useMemo(() => paginate(filtered, page), [filtered, page])
  const rows = view.items
  return (
    <section aria-labelledby="cases-h">
      <h2 id="cases-h">케이스별 변화</h2>
      <div className="filters">
        <label>
          보기{' '}
          <select value={filter} onChange={(e) => { setFilter(e.target.value as CaseFilter); setPage(0) }} aria-label="케이스 필터">
            <option value="changed">바뀐 케이스</option>
            <option value="worse">악화한 케이스</option>
            <option value="human">사람 검토 대상</option>
            <option value="all">전체</option>
          </select>
        </label>
        <label>
          라벨{' '}
          <select value={label} onChange={(e) => { setLabel(e.target.value); setPage(0) }} aria-label="라벨 필터">
            <option value="">전체</option>
            {labels.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <span className="muted">{view.total}건</span>
      </div>
      <nav className="pager" aria-label="케이스 쪽 이동">
        <button type="button" onClick={() => setPage(view.page - 1)} disabled={view.page === 0}>
          이전 10건
        </button>
        <span className="muted" aria-live="polite">
          {view.from}–{view.to} / {view.total}건 · {view.page + 1}/{view.pages}쪽
        </span>
        <button type="button" onClick={() => setPage(view.page + 1)} disabled={view.page >= view.pages - 1}>
          다음 10건
        </button>
      </nav>
      <div className="scroll">
        <table className="cases">
          <thead>
            <tr>
              <th>케이스</th>
              <th>Base 답 (정답률)</th>
              <th>Head 답 (정답률)</th>
              <th>방향</th>
              <th>사람 검토</th>
              <th>Trace</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">해당하는 케이스가 없습니다.</td>
              </tr>
            )}
            {rows.map((c) => (
              <tr key={c.case_id}>
                <th scope="row"><code>{c.case_id}</code></th>
                <td>{c.base_label ?? '—'} ({pct(c.base_correct_rate)})</td>
                <td>{c.head_label ?? '—'} ({pct(c.head_correct_rate)})</td>
                <td>
                  {c.direction === 'worse' && <span className="pill tone-bad">악화</span>}
                  {c.direction === 'better' && <span className="pill tone-good">개선</span>}
                </td>
                <td>
                  {c.human_review ? (
                    <span title={c.human_review.note ?? ''}>
                      {humanStatusLabel(c.human_review.status)}
                      {c.human_review.provisional_score != null && ` · ${c.human_review.provisional_score}`}
                    </span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td className="links">
                  <TraceLink t={c.trace_base} tag="base" /> <TraceLink t={c.trace_head} tag="head" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function RunCard({ title, r }: { title: string; r: Comparison['base'] }) {
  return (
    <div className="run">
      <h3>{title}</h3>
      <dl>
        <dt>모델</dt><dd>{r.agent.model}</dd>
        <dt>프롬프트</dt><dd>{promptVersionText(r.versions?.prompt, r.agent.prompt_id)}</dd>
        <dt>모델 버전</dt><dd>{modelVersionText(r.versions?.agent)}{r.versions?.judge ? ` · 판정 ${modelVersionText(r.versions.judge)}` : ''}</dd>
        <dt>실행</dt><dd><code>{r.run_id}</code> · {r.repeats}회 반복</dd>
        <dt>판정 모델</dt><dd>{r.evaluator.judge_model ?? '—'}</dd>
      </dl>
    </div>
  )
}

export default function App() {
  const online = useOnline()
  const [index, setIndex] = useState<IndexEntry[]>([])
  const [selected, setSelected] = useState('')
  const [data, setData] = useState<Comparison | null>(null)
  const [error, setError] = useState('')
  const {
    needRefresh: [needRefresh],
    updateServiceWorker,
  } = useRegisterSW()

  useEffect(() => {
    loadIndex()
      .then((j) => {
        setIndex(j.comparisons)
        if (j.comparisons[0]) setSelected(j.comparisons[0].file)
      })
      .catch((e: Error) => setError(`비교 목록을 불러오지 못했습니다: ${e.message}`))
  }, [])

  useEffect(() => {
    if (!selected) return
    loadComparison(selected)
      .then((d) => {
        setData(d)
        setError('')
      })
      .catch((e: Error) => setError(`비교 결과를 불러오지 못했습니다: ${e.message}`))
  }, [selected])

  const last = selected ? lastFetched(selected) : null

  return (
    <div className="app">
      {!online && (
        <div className="banner offline" role="status">
          오프라인 — 마지막으로 받은 결과를 보여 줍니다{last ? ` (${new Date(last).toLocaleString('ko-KR')})` : ''}
        </div>
      )}
      {needRefresh && (
        <div className="banner update" role="status">
          새 버전이 있습니다.{' '}
          <button onClick={() => updateServiceWorker(true)}>새로고침</button>
        </div>
      )}
      <header>
        <div>
          <h1>ARG · Agent Reliability Gate</h1>
          <p className="muted">모델·프롬프트를 바꾸기 전(base)과 후(head)를 같은 케이스로 비교합니다. v0.1은 보고 전용(report-only)이며 차단하지 않습니다.</p>
        </div>
        {index.length > 0 && (
          <label className="picker">
            비교 선택
            <select value={selected} onChange={(e) => setSelected(e.target.value)} aria-label="비교 선택">
              {index.map((i) => (
                <option key={i.id} value={i.file}>
                  {i.title}
                </option>
              ))}
            </select>
          </label>
        )}
      </header>

      {error && <p className="error" role="alert">{error}</p>}
      {!data && !error && <p className="muted">불러오는 중…</p>}

      {data && (
        <main>
          <section className="runs" aria-label="비교 대상">
            <RunCard title="Base (변경 전)" r={data.base} />
            <RunCard title="Head (변경 후)" r={data.head} />
            <div className="run">
              <h3>비교 조건</h3>
              {data.comparison.comparability.comparable ? (
                <p><span className="pill tone-good">비교 가능</span> 데이터셋 {data.base.dataset.n_cases}건, 같은 판정 모델·반복 횟수</p>
              ) : (
                <>
                  <p><span className="pill tone-bad">비교 조건 경고</span></p>
                  <ul>{data.comparison.comparability.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                </>
              )}
            </div>
          </section>

          <section aria-labelledby="metrics-h">
            <h2 id="metrics-h">지표 비교</h2>
            <MetricsTable data={data} />
            <p className="note">허용 오차 = 반복 편차의 2배 또는 케이스 1건 분량 중 큰 값. 비용은 가격이 등록되지 않으면 0이 아니라 “가격 미등록”으로 표시합니다.</p>
          </section>

          <section aria-labelledby="adv-h">
            <h2 id="adv-h">권고</h2>
            <ul className="advisory">
              {data.comparison.advisory.map((a) => <li key={a}>{a}</li>)}
            </ul>
            {(data.summary.human_pending > 0 || data.summary.human_provisional > 0) && (
              <p className="human">
                사람 검토: 대기 <strong>{data.summary.human_pending}</strong>건 · 임시 판단(최종 결정 대기) <strong>{data.summary.human_provisional}</strong>건
              </p>
            )}
          </section>

          <CasesTable cases={data.cases_diff} />
        </main>
      )}
      <footer className="muted">결과는 정적 JSON(<code>/data</code>)에서 읽습니다. 자체 DB는 없습니다.</footer>
    </div>
  )
}
