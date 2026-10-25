// API 모드 화면: 프로젝트 선택 → 비교 목록·결정(release decision) 배지 → 데이터셋·정책 승인 → 실행 상태 → 사람 검토 큐.
// 지표 표와 케이스 표는 정적 데모 화면(App.tsx)의 컴포넌트를 그대로 쓴다.
import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, getToken, setToken, type ComparisonRow, type DatasetRow, type Decision, type DecisionRow, type PolicyRow, type Project, type ReviewQueue, type RunRow } from './api'
import { CasesTable, MetricsTable } from './App'
import type { Comparison } from './types'
import './index.css'

export const DECISION_LABEL: Record<Decision, string> = { pass: '통과', warn: '경고', fail: '실패', not_ready: '판정 불가(승인 필요)' }
const TONE: Record<Decision, string> = { pass: 'good', warn: 'warn', fail: 'bad', not_ready: 'warn' }

export function DecisionBadge({ d }: { d: Decision }) {
  return <span className={`pill tone-${TONE[d]}`} data-decision={d}>{DECISION_LABEL[d]}</span>
}

// 결정 사유: {rule, message, enforced, severity}. enforced=false 는 승인 전이라 아직 차단에 쓰이지 않는 규칙이다.
export function reasonText(r: unknown): string {
  if (typeof r === 'string') return r
  const o = r as { message?: string; severity?: string; enforced?: boolean }
  if (!o || typeof o.message !== 'string') return JSON.stringify(r)
  return `[${o.severity ?? '-'}${o.enforced === false ? ', 승인 전이라 참고용' : ''}] ${o.message}`
}

const errText = (e: unknown) => (e instanceof ApiError ? `${e.message} (HTTP ${e.status})` : e instanceof Error ? e.message : String(e))

function useAsync<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let live = true
    fn().then((d) => { if (live) { setData(d); setError('') } }).catch((e) => { if (live) setError(errText(e)) })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])
  return { data, error, reload: () => setTick((t) => t + 1) }
}

function Err({ msg }: { msg: string }) {
  return msg ? <p className="error" role="alert">{msg}</p> : null
}

function Approvals({ slug, role }: { slug: string; role: string }) {
  const ds = useAsync<DatasetRow[]>(() => api.datasets(slug), [slug])
  const po = useAsync<PolicyRow[]>(() => api.policies(slug), [slug])
  const [msg, setMsg] = useState('')
  const canApprove = role === 'approver' || role === 'admin'
  const approve = async (kind: 'ds' | 'po', id: string) => {
    const evidence = window.prompt('승인 근거(링크나 문서 이름)를 입력하세요')
    if (!evidence) return
    try {
      await (kind === 'ds' ? api.approveDataset(slug, id, evidence) : api.approveThresholds(slug, id, evidence))
      setMsg('')
      if (kind === 'ds') ds.reload()
      else po.reload()
    } catch (e) { setMsg(errText(e)) }
  }
  return (
    <section aria-labelledby="appr-h">
      <h2 id="appr-h">승인 상태</h2>
      <p className="note">데이터셋 지문과 정책 기준값이 모두 승인되기 전에는 결정이 <strong>판정 불가(not_ready)</strong>로 나오며 CI 를 막습니다.</p>
      <Err msg={ds.error || po.error || msg} />
      <h3>데이터셋</h3>
      <ul className="plain">
        {(ds.data ?? []).map((d) => (
          <li key={d.id}>
            <code>{d.name}@{d.version}</code> · {d.n_cases}건 · <code title={d.digest}>{d.digest.slice(0, 12)}</code>{' '}
            {d.approved ? <span className="pill tone-good">승인됨 · {d.approved_by}</span> : <span className="pill tone-warn">미승인</span>}{' '}
            {!d.approved && canApprove && <button onClick={() => approve('ds', d.id)}>승인</button>}
          </li>
        ))}
        {ds.data?.length === 0 && <li className="muted">등록된 데이터셋이 없습니다.</li>}
      </ul>
      <h3>정책 기준값</h3>
      <ul className="plain">
        {(po.data ?? []).map((x) => (
          <li key={x.id}>
            <code>{x.name}@{x.version}</code>{' '}
            {x.thresholds_approved ? <span className="pill tone-good">승인됨 · {x.thresholds_approved_by}</span> : <span className="pill tone-warn">미승인</span>}{' '}
            {!x.thresholds_approved && canApprove && <button onClick={() => approve('po', x.id)}>승인</button>}
          </li>
        ))}
        {po.data?.length === 0 && <li className="muted">등록된 정책이 없습니다.</li>}
      </ul>
    </section>
  )
}

function Runs({ slug, role, onChange }: { slug: string; role: string; onChange: () => void }) {
  const runs = useAsync<RunRow[]>(() => api.runs(slug), [slug])
  const [msg, setMsg] = useState('')
  const canRun = role !== 'viewer'
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); setMsg(''); runs.reload(); onChange() } catch (e) { setMsg(errText(e)) } }
  return (
    <section aria-labelledby="runs-h">
      <h2 id="runs-h">평가 실행</h2>
      <Err msg={runs.error || msg} />
      <table className="cases">
        <thead><tr><th>ref</th><th>모델 / 프롬프트</th><th>상태</th><th></th></tr></thead>
        <tbody>
          {(runs.data ?? []).map((r) => (
            <tr key={r.id}>
              <td>{r.ref}</td>
              <td>{r.model} / {r.prompt_id}</td>
              <td><span className={`pill tone-${r.status === 'succeeded' ? 'good' : r.status === 'running' || r.status === 'queued' ? 'warn' : 'bad'}`}>{r.status}</span>{r.error && <div className="muted">{r.error}</div>}</td>
              <td>
                {canRun && (r.status === 'running' || r.status === 'queued') && <button onClick={() => act(() => api.cancelRun(slug, r.id))}>취소</button>}
                {canRun && ['failed', 'timed_out', 'cancelled'].includes(r.status) && <button onClick={() => act(() => api.retryRun(slug, r.id))}>재시도</button>}
              </td>
            </tr>
          ))}
          {runs.data?.length === 0 && <tr><td colSpan={4} className="muted">실행 기록이 없습니다.</td></tr>}
        </tbody>
      </table>
      <button onClick={runs.reload}>새로고침</button>
    </section>
  )
}

function ComparisonView({ slug, row, role }: { slug: string; row: ComparisonRow; role: string }) {
  const cmp = useAsync(() => api.comparison(slug, row.id), [slug, row.id])
  const dec = useAsync<DecisionRow[]>(() => api.decisions(slug, row.id), [slug, row.id])
  const pol = useAsync<PolicyRow[]>(() => api.policies(slug), [slug])
  const [policyId, setPolicyId] = useState('')
  const [msg, setMsg] = useState('')
  const result = cmp.data?.result
  const latest = dec.data?.[0]
  const decide = async () => {
    try { await api.decide(slug, row.id, policyId || pol.data![0].id); setMsg(''); dec.reload() } catch (e) { setMsg(errText(e)) }
  }
  const override = async (d: DecisionRow) => {
    const reason = window.prompt('예외 승인 사유(10자 이상)')
    if (!reason) return
    try { await api.override(slug, d.id, reason); setMsg(''); dec.reload() } catch (e) { setMsg(errText(e)) }
  }
  const canOverride = role === 'approver' || role === 'admin'
  return (
    <div>
      <Err msg={cmp.error || dec.error || msg} />
      <p>
        Release 결정: {latest ? <DecisionBadge d={latest.effective_decision} /> : <span className="muted">아직 없음</span>}
        {latest?.overridden_by && <span className="muted"> · 예외 승인: {latest.overridden_by}</span>}{' '}
        {role !== 'viewer' && (pol.data?.length ?? 0) > 0 && (
          <>
            <select aria-label="정책 선택" value={policyId} onChange={(e) => setPolicyId(e.target.value)}>
              {pol.data!.map((x) => <option key={x.id} value={x.id}>{x.name}@{x.version}</option>)}
            </select>{' '}
            <button onClick={decide}>결정 계산</button>
          </>
        )}
        {latest && !latest.overridden_by && (latest.decision === 'fail' || latest.decision === 'warn') && canOverride &&
          <button onClick={() => override(latest)}>예외 승인</button>}
      </p>
      {latest && latest.reasons.length > 0 && (
        <ul className="advisory">{latest.reasons.map((r, i) => <li key={i}>{reasonText(r)}</li>)}</ul>
      )}
      {result && (
        <>
          {!(result as Comparison).comparison.comparability.comparable && (
            <p><span className="pill tone-bad">비교 조건 경고</span> {(result as Comparison).comparison.comparability.reasons.join(' · ')}</p>
          )}
          <MetricsTable data={result as Comparison} />
          <CasesTable cases={(result as Comparison).cases_diff} />
        </>
      )}
    </div>
  )
}

function Review({ slug }: { slug: string }) {
  const runs = useAsync<RunRow[]>(() => api.runs(slug), [slug])
  const [runId, setRunId] = useState('')
  const [q, setQ] = useState<ReviewQueue | null>(null)
  const [msg, setMsg] = useState('')
  const done = (runs.data ?? []).filter((r) => r.status === 'succeeded')
  const load = useCallback(async (id: string) => {
    setRunId(id)
    try { setQ(await api.reviewQueue(slug, id)); setMsg('') } catch (e) { setQ(null); setMsg(errText(e)) }
  }, [slug])
  const score = async (caseId: string, s: number) => {
    try { await api.review(slug, runId, caseId, s); await load(runId) } catch (e) { setMsg(errText(e)) }
  }
  return (
    <section aria-labelledby="rev-h">
      <h2 id="rev-h">사람 검토 큐</h2>
      <p className="note">사람이 먼저 봐야 할 케이스만 우선순위 순으로 보여 줍니다. 점수는 최종 결정이 아니라 검토자의 기록입니다.</p>
      <select aria-label="검토할 실행" value={runId} onChange={(e) => e.target.value && load(e.target.value)}>
        <option value="">실행 선택…</option>
        {done.map((r) => <option key={r.id} value={r.id}>{r.ref} · {r.model} / {r.prompt_id}</option>)}
      </select>
      <Err msg={msg} />
      {q && (
        <ul className="plain">
          {q.items.map((it) => (
            <li key={it.case_id}>
              <code>{it.case_id}</code> {it.reasons?.join(', ')}{' '}
              {it.reviewed ? <span className="pill tone-good">검토됨</span> : (
                <>
                  <button onClick={() => score(it.case_id, 1)}>맞음</button> <button onClick={() => score(it.case_id, 0)}>틀림</button>
                </>
              )}
            </li>
          ))}
          {q.items.length === 0 && <li className="muted">검토 대상이 없습니다.</li>}
        </ul>
      )}
    </section>
  )
}

type Tab = 'comparisons' | 'runs' | 'approvals' | 'review'
const TABS: [Tab, string][] = [['comparisons', '비교·결정'], ['runs', '실행'], ['approvals', '승인'], ['review', '사람 검토']]

export default function ApiApp() {
  const [token, setTok] = useState(getToken())
  const [draft, setDraft] = useState('')
  const projects = useAsync<Project[]>(() => (token ? api.projects() : Promise.resolve([])), [token])
  const [slug, setSlug] = useState('')
  const [tab, setTab] = useState<Tab>('comparisons')
  const [cmpId, setCmpId] = useState('')
  const proj = useAsync<Project | null>(() => (slug ? api.project(slug) : Promise.resolve(null)), [slug])
  const cmps = useAsync<ComparisonRow[]>(() => (slug ? api.comparisons(slug) : Promise.resolve([])), [slug])
  const role = proj.data?.my_role ?? 'viewer'

  useEffect(() => { if (!slug && projects.data?.[0]) setSlug(projects.data[0].slug) }, [projects.data, slug])

  if (!token) {
    return (
      <div className="app">
        <header><div><h1>ARG · Agent Reliability Gate</h1><p className="muted">API 토큰을 입력하세요. 토큰은 이 탭의 sessionStorage 에만 저장되며 탭을 닫으면 사라집니다(개발용; 운영은 OIDC 예정).</p></div></header>
        <form onSubmit={(e) => { e.preventDefault(); setToken(draft); setTok(draft) }}>
          <label>API 토큰 <input type="password" autoComplete="off" value={draft} onChange={(e) => setDraft(e.target.value)} /></label>{' '}
          <button type="submit" disabled={!draft}>연결</button>
        </form>
      </div>
    )
  }
  const selected = cmps.data?.find((c) => c.id === cmpId) ?? cmps.data?.[0]
  return (
    <div className="app">
      <header>
        <div><h1>ARG · Agent Reliability Gate</h1><p className="muted">모델·프롬프트 변경의 품질·비용·지연 변화와 release 결정을 봅니다. 내 역할: <strong>{role}</strong></p></div>
        <div className="picker">
          {(projects.data?.length ?? 0) > 0 && (
            <label>프로젝트 <select aria-label="프로젝트 선택" value={slug} onChange={(e) => setSlug(e.target.value)}>
              {projects.data!.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
            </select></label>
          )}{' '}
          <button onClick={() => { setToken(''); setTok(''); setSlug('') }}>연결 해제</button>
        </div>
      </header>
      <Err msg={projects.error || proj.error} />
      {projects.data?.length === 0 && <p className="muted">접근 가능한 프로젝트가 없습니다. 관리자에게 멤버 등록을 요청하세요.</p>}
      {slug && (
        <>
          <nav role="tablist" className="filters">
            {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{label}</button>)}
          </nav>
          <main>
            {tab === 'comparisons' && (
              <section aria-labelledby="cmp-h">
                <h2 id="cmp-h">비교와 release 결정</h2>
                <Err msg={cmps.error} />
                {cmps.data?.length === 0 && <p className="muted">비교 기록이 없습니다.</p>}
                {(cmps.data?.length ?? 0) > 0 && (
                  <label>비교 선택 <select aria-label="비교 선택" value={selected?.id} onChange={(e) => setCmpId(e.target.value)}>
                    {cmps.data!.map((c) => <option key={c.id} value={c.id}>{new Date(c.created_at).toLocaleString('ko-KR')} · {c.id.slice(0, 8)}</option>)}
                  </select></label>
                )}
                {selected && <ComparisonView key={selected.id} slug={slug} row={selected} role={role} />}
              </section>
            )}
            {tab === 'runs' && <Runs slug={slug} role={role} onChange={cmps.reload} />}
            {tab === 'approvals' && <Approvals slug={slug} role={role} />}
            {tab === 'review' && <Review slug={slug} />}
          </main>
        </>
      )}
      <footer className="muted">모든 데이터는 ARG API 에서 읽습니다. 서비스 워커는 API 응답을 캐시하지 않습니다.</footer>
    </div>
  )
}
