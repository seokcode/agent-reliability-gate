// API 모드 화면: 프로젝트 선택 → 비교 목록·결정(release decision) 배지 → 데이터셋·정책 승인 → 실행 상태 → 사람 검토 큐.
// 지표 표와 케이스 표는 정적 데모 화면(App.tsx)의 컴포넌트를 그대로 쓴다.
import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, getToken, setToken, authMe, authLogout, type ComparisonRow, type DatasetRow, type Decision, type DecisionRow, type PolicyRow, type Project, type QueueRow, type QueueItemRow, type RunRow, type ScoreConfigRow, type PanelCatalog, type PanelData } from './api'
import { CasesTable, MetricsTable } from './App'
import LoginScreen from './LoginScreen'
import ApiKeysScreen from './ApiKeysScreen'
import UsageScreen from './UsageScreen'
import AuditScreen from './AuditScreen'
import { NewComparisonForm, NewRunForm } from './RunForms'
import Brand from './Brand'
import { DECISIONS, RUN_STATUSES, decisionCounts, decisionTrend, passRate, runStatusCounts, topViolations } from './dashboard'
import type { Comparison } from './types'
import './index.css'

const sideLabel = (s?: { model: string | null; prompt_id: string | null }) => (s?.model ? `${s.model}/${s.prompt_id}` : '?')
/** 비교 목록 라벨: 무엇을 무엇과 비교했는지(모델/프롬프트), 데이터셋, 시각. 예전 응답(base/head 없음)은 시각·id 로 */
export function cmpLabel(c: ComparisonRow): string {
  const when = new Date(c.created_at).toLocaleString('ko-KR')
  if (!c.base || !c.head) return `${when} · ${c.id.slice(0, 8)}`
  const ds = c.base.dataset === c.head.dataset ? c.base.dataset : `${c.base.dataset} ≠ ${c.head.dataset}`
  return `${sideLabel(c.base)} → ${sideLabel(c.head)} · ${ds}${c.comparable === false ? ' · 비교 불가' : ''} · ${when}`
}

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

// 데이터를 기다리는 동안의 공통 문구(탭마다 같은 모양). 오류가 있으면 보이지 않는다.
export function Loading({ show }: { show: boolean }) {
  return show ? <p className="muted" role="status">불러오는 중…</p> : null
}

// 좌측 사이드바 네비게이션(#123): 라우트성 전환이라 WAI-ARIA 탭 대신 nav + aria-current 패턴을 쓴다.
// 접근성: 세로 방향 화살표(Up/Down)·Home·End 로 항목 사이를 이동하고 포커스가 따라간다(기존 가로 탭의 키보드 UX를 세로로 포팅).
export function SideNav<T extends string>({ items, value, onChange }: { items: [T, string][]; value: T; onChange: (v: T) => void }) {
  const onKey = (e: React.KeyboardEvent<HTMLButtonElement>, i: number) => {
    const last = items.length - 1
    const next = e.key === 'ArrowDown' ? (i === last ? 0 : i + 1) : e.key === 'ArrowUp' ? (i === 0 ? last : i - 1) : e.key === 'Home' ? 0 : e.key === 'End' ? last : -1
    if (next < 0) return
    e.preventDefault()
    onChange(items[next][0])
    document.getElementById(`nav-${items[next][0]}`)?.focus()
  }
  return (
    <ul className="nav-list">
      {items.map(([k, label], i) => (
        <li key={k}>
          <button id={`nav-${k}`} className="nav-item" aria-current={value === k ? 'page' : undefined}
            onClick={() => onChange(k)} onKeyDown={(e) => onKey(e, i)}>{label}</button>
        </li>
      ))}
    </ul>
  )
}

function Err({ msg }: { msg: string }) {
  return msg ? <p className="error" role="alert">{msg}</p> : null
}

// 토큰을 어디서 얻는지 화면에서 알려 준다(#20). 값은 어디에도 쓰지 않고 위치와 명령만 안내한다.
export function TokenHelp() {
  return (
    <section className="help" aria-labelledby="token-help-h">
      <h2 id="token-help-h">토큰이 없나요?</h2>
      <ul className="plain">
        <li><strong>개발·로컬 설치</strong>: 저장소에서 <code>python scripts/make_dev_tokens.py</code> 를 실행하면 <code>scripts/secrets/tokens.env</code> 에 역할별 토큰이 만들어집니다(<code>ARG_E2E_TOKEN_ADMIN=</code> 뒤의 문자열을 붙여 넣으세요).</li>
        <li><strong>체험(배포 아님)</strong>: <code>python scripts/try_it.py</code> 가 임시 토큰을 만들고 <code>.try_it/tokens.env</code> 에 저장합니다.</li>
        <li><strong>클러스터 설치</strong>: 운영자가 만든 토큰 Secret 의 해시에 대응하는 토큰을 운영자에게 받으세요. 이 화면은 토큰을 발급하지 않습니다.</li>
      </ul>
      <p className="note">자세한 순서는 저장소의 <code>docs/getting-started.md</code> 를 보세요. 토큰은 이 브라우저 탭의 sessionStorage 에만 저장됩니다.</p>
    </section>
  )
}

// ARG 소개 + 흐름 그림(#102). 로그인 화면과 빈 상태에서 공통으로 쓴다.
// 핵심 오해 해소: 웹은 "리뷰·승인 콘솔"이지 프로젝트/실행을 만들거나 GitHub 레포를 연결하는 곳이 아니다.
// 데이터는 CI(GitHub Actions)가 평가를 돌려 API 로 업로드하면 들어온다.
const FLOW_STEPS: [string, string][] = [
  ['CI 평가', 'GitHub Actions 가 base·head 를 같은 데이터셋으로 평가'],
  ['API 업로드', '평가 결과 JSON 을 ARG API 에 올림'],
  ['웹 비교·승인', '이 콘솔에서 품질 변화를 비교하고 승인'],
  ['PR 게이트', 'PR 에 점수 코멘트와 commit status 로 릴리스를 막거나 통과'],
]

export function OnboardingGuide() {
  return (
    <section className="help onboarding" aria-labelledby="about-arg-h">
      <h2 id="about-arg-h">ARG 란?</h2>
      <p>
        ARG(Agent Reliability Gate)는 <strong>AI 모델·프롬프트를 바꿀 때 품질 회귀가 없을 때만 릴리스되도록 막는 게이트</strong>입니다.
        코드 CI 가 테스트로 머지를 막듯, ARG 는 AI 품질 회귀로 릴리스를 막습니다. 이 웹 화면은 결과를 읽고 승인하는{' '}
        <strong>리뷰·승인 콘솔</strong>이며, 프로젝트·데이터셋·실행을 여기서 만들거나 GitHub 레포를 연결하지는 않습니다.
        데이터는 아래 흐름처럼 CI 와 API 를 통해 들어옵니다.
      </p>
      <FlowDiagram />
    </section>
  )
}

// 의존성 없는 SVG 흐름도: 네 단계를 화살표로 잇는다. 설명은 foreignObject 안 HTML 로 실제 줄바꿈한다(글자수 자르기 금지).
export function FlowDiagram() {
  const W = 760, H = 150, bw = 160, bh = 58, gap = (W - bw * FLOW_STEPS.length) / (FLOW_STEPS.length - 1)
  const label = FLOW_STEPS.map(([t]) => t).join(' → ')
  return (
    <svg className="flow" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`데이터 흐름: ${label}`}>
      <defs>
        <marker id="flow-arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 Z" fill="currentColor" />
        </marker>
      </defs>
      {FLOW_STEPS.map(([title, desc], i) => {
        const x = i * (bw + gap)
        return (
          <g key={title}>
            <rect x={x} y={14} width={bw} height={bh} rx={10} className="flow-box" />
            <text x={x + bw / 2} y={47} textAnchor="middle" className="flow-title">{title}</text>
            <foreignObject x={x} y={bh + 20} width={bw} height={H - bh - 22}>
              <div className="flow-desc">{desc}</div>
            </foreignObject>
            {i < FLOW_STEPS.length - 1 && (
              <line x1={x + bw + 2} y1={43} x2={x + bw + gap - 2} y2={43} className="flow-line" markerEnd="url(#flow-arrow)" />
            )}
          </g>
        )
      })}
    </svg>
  )
}

// 빈 프로젝트일 때 "데이터는 이렇게 들어옵니다" 안내(#102): CI 코멘트, API 업로드, 데모 시드.
export function DataIntakeHelp() {
  return (
    <section className="help" aria-labelledby="intake-h">
      <h2 id="intake-h">데이터는 이렇게 들어옵니다</h2>
      <ul className="plain">
        <li>
          <strong>CI 평가·코멘트</strong>: GitHub Actions 워크플로(<code>.github/workflows/arg.yml</code>)가 평가 결과를 비교해
          PR 에 점수 코멘트와 <code>arg/gate</code> commit status 를 남깁니다. 승인 전에는 <code>not_ready</code> 로 표시됩니다.
        </li>
        <li>
          <strong>API 업로드</strong>: 평가 실행은 <code>POST /v1/projects/&#123;slug&#125;/runs</code>, 결과 비교는{' '}
          <code>POST /v1/projects/&#123;slug&#125;/comparisons</code> 로 올립니다. API 문서는 서버의 <code>/docs</code>.
        </li>
        <li>
          <strong>데모로 한 바퀴 보기</strong>: <code>python scripts/demo_seed.py</code> 는 실행 중인 ARG API 에 실제 평가 fixture 를 올려
          실행 → 비교 → 결정 → 승인 → 사람 검토까지 진짜 레코드를 만듭니다. 그다음 이 콘솔에서 비교·결정을 읽을 수 있습니다.
        </li>
      </ul>
      <p className="note">전체 순서와 예시는 저장소의 <code>docs/getting-started.md</code> 를 보세요.</p>
    </section>
  )
}

// 프로젝트가 하나도 없을 때의 안내(#20, #102). 이 화면은 리뷰·승인 콘솔이라 프로젝트를 만들지 않는다는 점과 데이터가 들어오는 방법을 알려 준다.
export function NoProjectsHelp({ role }: { role?: string }) {
  return (
    <>
      <OnboardingGuide />
      <section className="help" aria-labelledby="no-projects-h">
        <h2 id="no-projects-h">접근할 수 있는 프로젝트가 없습니다</h2>
        <p>이 화면은 <strong>리뷰·승인 콘솔</strong>이며 프로젝트·데이터셋·정책·실행은 여기서 만들지 않습니다(생성 화면은 아직 없습니다). 처음 설치한 직후에는 비어 있는 것이 정상입니다.</p>
        <ul className="plain">
          <li><strong>프로젝트 만들기</strong>: 플랫폼 관리자 토큰으로 <code>POST /v1/projects</code> (본문 <code>{'{'}"slug": "my-project", "name": "내 프로젝트"{'}'}</code>). API 문서는 서버의 <code>/docs</code>.</li>
          <li><strong>멤버 추가</strong>: <code>POST /v1/projects/&#123;slug&#125;/members</code> 로 이 토큰의 사용자(subject)를 역할과 함께 등록해야 목록에 나타납니다.</li>
          <li>그다음 데이터셋 → 정책 → 실행 순서입니다. 전체 순서와 예시는 <code>docs/getting-started.md</code>.</li>
        </ul>
        {role === 'viewer' && <p className="note">현재 토큰은 읽기 전용(viewer)입니다.</p>}
      </section>
      <DataIntakeHelp />
    </>
  )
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
      <Loading show={(!ds.data && !ds.error) || (!po.data && !po.error)} />
      <h3>데이터셋</h3>
      <ul className="plain">
        {(ds.data ?? []).map((d) => (
          <li key={d.id}>
            <code>{d.name}@{d.version}</code> · {d.n_cases}건 · <code title={d.digest}>{d.digest.slice(0, 12)}</code>{' '}
            {d.approved ? <span className="pill tone-good">승인됨 · {d.approved_by}</span> : <span className="pill tone-warn">미승인</span>}{' '}
            {!d.approved && canApprove && <button onClick={() => approve('ds', d.id)}>승인</button>}
          </li>
        ))}
        {ds.data?.length === 0 && <li className="muted">등록된 데이터셋이 없습니다. <code>POST /v1/projects/&#123;slug&#125;/datasets</code> 로 이름·버전·digest·건수를 등록하세요. 등록 뒤 승인자가 승인해야 결정이 <code>not_ready</code> 를 벗어납니다.</li>}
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
        {po.data?.length === 0 && <li className="muted">등록된 정책이 없습니다. <code>POST /v1/projects/&#123;slug&#125;/policies</code> 로 정책(예: 저장소의 <code>policies/default.yaml</code>)을 등록하세요. 기준값은 승인자가 승인해야 적용됩니다.</li>}
      </ul>
    </section>
  )
}

function Runs({ slug, role, onChange }: { slug: string; role: string; onChange: () => void }) {
  const runs = useAsync<RunRow[]>(() => api.runs(slug), [slug])
  const [msg, setMsg] = useState('')
  const canRun = role !== 'viewer'
  const act = async (fn: () => Promise<unknown>) => {
    try {
      const r = (await fn()) as RunRow | undefined
      // 외부(CI) 실행을 다시 예약하면 새 실행 id 로 결과를 올려야 한다
      setMsg(r?.external && r.status === 'running' ? `다시 예약함 — CI 는 새 실행 ${r.id} 에 결과를 올려야 합니다(/runs/${r.id}/result)` : '')
      runs.reload(); onChange()
    } catch (e) { setMsg(errText(e)) }
  }
  return (
    <section aria-labelledby="runs-h">
      <h2 id="runs-h">평가 실행</h2>
      {canRun && <NewRunForm slug={slug} onDone={() => { runs.reload(); onChange() }} />}
      <Err msg={runs.error || msg} />
      <Loading show={!runs.data && !runs.error} />
      <table className="cases">
        <thead><tr><th>ref</th><th>모델 / 프롬프트</th><th>실행 방식</th><th>상태</th><th></th></tr></thead>
        <tbody>
          {(runs.data ?? []).map((r) => (
            <tr key={r.id}>
              <td>{r.ref}</td>
              <td>{r.model} / {r.prompt_id}<div className="muted">{[r.requested_by && `요청: ${r.requested_by}`, (r.finished_at || r.started_at) && new Date((r.finished_at || r.started_at)!).toLocaleString('ko-KR')].filter(Boolean).join(' · ')}</div></td>
              <td>{r.external ? 'CI 업로드' : r.executor === 'k8s' ? '클러스터 Job' : r.executor ?? '—'}</td>
              <td><span className={`pill tone-${r.status === 'succeeded' ? 'good' : r.status === 'running' || r.status === 'queued' ? 'warn' : 'bad'}`}>{r.status}</span>{r.error && <div className="muted">{r.error}</div>}</td>
              <td>
                {canRun && (r.status === 'running' || r.status === 'queued') && <button onClick={() => act(() => api.cancelRun(slug, r.id))}>취소</button>}
                {canRun && ['failed', 'timed_out', 'cancelled'].includes(r.status) && <button onClick={() => act(() => api.retryRun(slug, r.id))}>재시도</button>}
              </td>
            </tr>
          ))}
          {runs.data?.length === 0 && <tr><td colSpan={5} className="muted">실행 기록이 없습니다. 위 '새 실행' 또는 <code>POST /v1/projects/&#123;slug&#125;/runs</code> 로 요청합니다(데이터셋이 먼저 등록되어 있어야 합니다).</td></tr>}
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
      <Loading show={!cmp.data && !cmp.error} />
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
  const queues = useAsync<QueueRow[]>(() => api.queues(slug), [slug])
  const configs = useAsync<ScoreConfigRow[]>(() => api.scoreConfigs(slug), [slug])
  const [qid, setQid] = useState('')
  const [items, setItems] = useState<QueueItemRow[]>([])
  const [msg, setMsg] = useState('')
  const [newName, setNewName] = useState('')
  const [runId, setRunId] = useState('')
  const done = (runs.data ?? []).filter((r) => r.status === 'succeeded')
  const selected = (queues.data ?? []).find((x) => x.id === qid) ?? null
  const cfgById = (id: string) => (configs.data ?? []).find((c) => c.id === id) ?? null

  const loadItems = useCallback(async (id: string) => {
    setQid(id)
    if (!id) { setItems([]); return }
    try { setItems(await api.queueItems(slug, id)); setMsg('') } catch (e) { setItems([]); setMsg(errText(e)) }
  }, [slug])

  const createQueue = async () => {
    if (!newName.trim()) return
    try { await api.createQueue(slug, { name: newName.trim() }); setNewName(''); queues.reload(); setMsg('') }
    catch (e) { setMsg(errText(e)) }
  }
  const populate = async () => {
    if (!qid || !runId) return
    try { const r = await api.populateQueue(slug, qid, runId); setMsg(`${r.added}건 추가, ${r.skipped}건 건너뜀`); await loadItems(qid); queues.reload() }
    catch (e) { setMsg(errText(e)) }
  }
  const claim = async (iid: string) => {
    try { await api.claimItem(slug, qid, iid); await loadItems(qid); setMsg('') } catch (e) { setMsg(errText(e)) }
  }
  const complete = async (it: QueueItemRow, cfg: ScoreConfigRow | null, value: unknown) => {
    try {
      await api.completeItem(slug, qid, it.id, cfg ? { config_id: cfg.id, score_value: value } : { score_value: value })
      await loadItems(qid); queues.reload(); setMsg('')
    } catch (e) { setMsg(errText(e)) }
  }

  // 큐에 붙은 첫 점수 척도(없으면 0/1 불리언처럼 '맞음/틀림'으로 받는다)
  const queueCfg = selected && selected.score_config_ids.length > 0 ? cfgById(selected.score_config_ids[0]) : null

  return (
    <section aria-labelledby="rev-h">
      <h2 id="rev-h">사람 검토 큐</h2>
      <p className="note">검토 대상을 큐로 쌓아 두고 여러 사람이 나눠 처리합니다. 큐를 고르고, 실행의 후보를 채운 뒤, 케이스를 잡아(claim) 점수를 남깁니다. 점수는 최종 결정이 아니라 검토자의 기록입니다.</p>
      <Err msg={msg} />

      <div className="filters" style={{ gap: '0.5rem', alignItems: 'end' }}>
        <label>큐
          <select aria-label="검토 큐" value={qid} onChange={(e) => loadItems(e.target.value)}>
            <option value="">큐 선택…</option>
            {(queues.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name} (대기 {x.pending} · 완료 {x.completed})</option>)}
          </select>
        </label>
        <label>새 큐
          <input aria-label="새 큐 이름" value={newName} placeholder="예: 회귀 검토" onChange={(e) => setNewName(e.target.value)} />
        </label>
        <button onClick={createQueue} disabled={!newName.trim()}>큐 만들기</button>
      </div>
      <p className="muted" style={{ fontSize: '0.85em' }}>큐 생성·채우기는 승인자(approver) 권한이 필요합니다.</p>

      {selected && (
        <>
          <div className="filters" style={{ gap: '0.5rem', alignItems: 'end' }}>
            <label>실행에서 후보 채우기
              <select aria-label="후보를 가져올 실행" value={runId} onChange={(e) => setRunId(e.target.value)}>
                <option value="">실행 선택…</option>
                {done.map((r) => <option key={r.id} value={r.id}>{r.ref} · {r.model} / {r.prompt_id}</option>)}
              </select>
            </label>
            <button onClick={populate} disabled={!runId}>채우기</button>
          </div>
          <p className="muted" style={{ fontSize: '0.85em' }}>
            점수 척도: {queueCfg ? `${queueCfg.name} (${queueCfg.data_type})` : '없음 — 맞음(1)/틀림(0)으로 기록'}
          </p>

          <ul className="plain">
            {items.map((it) => <QueueItemView key={it.id} it={it} cfg={queueCfg} onClaim={() => claim(it.id)} onComplete={(v) => complete(it, queueCfg, v)} />)}
            {items.length === 0 && <li className="muted">이 큐에 아이템이 없습니다. 위에서 실행을 골라 후보를 채우세요.</li>}
          </ul>
        </>
      )}
      {!selected && <p className="muted">큐를 선택하거나 새로 만드세요.</p>}
    </section>
  )
}

// 큐 아이템 한 줄: 상태에 따라 claim/점수 입력/완료 표시를 보여 준다.
function QueueItemView({ it, cfg, onClaim, onComplete }: {
  it: QueueItemRow; cfg: ScoreConfigRow | null; onClaim: () => void; onComplete: (value: unknown) => void
}) {
  const [val, setVal] = useState('')
  if (it.status === 'completed') {
    return <li><code>{it.case_id}</code> <span className="pill tone-good">완료</span> {it.completed_by && <span className="muted">by {it.completed_by}</span>}{it.note && <span className="muted"> · {it.note}</span>}</li>
  }
  return (
    <li>
      <code>{it.case_id}</code>{' '}
      {it.priority != null && <span className="muted">우선도 {it.priority.toFixed(3)} · </span>}
      {it.in_progress && it.locked_by
        ? <span className="pill tone-warn">검토 중 · {it.locked_by}</span>
        : <button onClick={onClaim}>잡기(claim)</button>}
      {it.in_progress && (
        <span style={{ marginLeft: '0.5rem' }}>
          {cfg ? <ScoreInput cfg={cfg} value={val} onChange={setVal} onSubmit={() => onComplete(coerce(cfg, val))} />
            : (<><button onClick={() => onComplete(1)}>맞음</button> <button onClick={() => onComplete(0)}>틀림</button></>)}
        </span>
      )}
    </li>
  )
}

// 척도 타입별 입력: numeric=숫자, categorical=select, boolean=맞음/틀림
function ScoreInput({ cfg, value, onChange, onSubmit }: { cfg: ScoreConfigRow; value: string; onChange: (v: string) => void; onSubmit: () => void }) {
  if (cfg.data_type === 'categorical') {
    return (
      <>
        <select aria-label="점수" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">선택…</option>
          {(cfg.categories ?? []).map((c) => <option key={String(c.value)} value={String(c.value)}>{c.label}</option>)}
        </select>{' '}
        <button onClick={onSubmit} disabled={!value}>완료</button>
      </>
    )
  }
  if (cfg.data_type === 'boolean') {
    return <><button onClick={() => { onChange('1'); onSubmit() }}>맞음</button> <button onClick={() => { onChange('0'); onSubmit() }}>틀림</button></>
  }
  return (
    <>
      <input aria-label="점수" type="number" step="any" value={value} onChange={(e) => onChange(e.target.value)}
        min={cfg.min_value ?? undefined} max={cfg.max_value ?? undefined} style={{ width: '6rem' }} />{' '}
      <button onClick={onSubmit} disabled={value === ''}>완료</button>
    </>
  )
}

// 입력 문자열을 척도 타입에 맞는 값으로 바꾼다(categorical 은 문자열 그대로, numeric/boolean 은 숫자).
function coerce(cfg: ScoreConfigRow, value: string): unknown {
  if (cfg.data_type === 'categorical') return value
  const n = Number(value)
  return Number.isNaN(n) ? value : n
}


// 앱 도메인 지표 요약(#15): 최근 실행 상태, release 결정 추이, 자주 위반된 규칙. 인프라 시계열(CPU·지연 등)은 다루지 않는다.
// 데이터는 기존 실행 목록과 읽기 전용 결정 목록 API 에서만 읽는다(최근 100건 기준).
export function Dashboard({ slug }: { slug: string }) {
  const runs = useAsync<RunRow[]>(() => api.runs(slug), [slug])
  const decisions = useAsync<DecisionRow[]>(() => api.projectDecisions(slug, 100), [slug])
  const rs = runs.data ?? []
  const ds = decisions.data ?? []
  const rc = runStatusCounts(rs)
  const dc = decisionCounts(ds)
  const rate = passRate(ds)
  const trend = decisionTrend(ds, 20)
  const top = topViolations(ds, 5)
  const loading = !runs.data && !decisions.data && !runs.error && !decisions.error
  return (
    <section aria-labelledby="dash-h">
      <h2 id="dash-h">대시보드</h2>
      <p className="note">이 프로젝트의 <strong>최근 실행 {rs.length}건</strong>과 <strong>최근 release 결정 {ds.length}건</strong>(각각 최대 50·100건)을 요약합니다. 서버 지표(CPU·지연 등)는 여기서 보여 주지 않습니다.</p>
      <Err msg={runs.error || decisions.error} />
      {loading && <p className="muted">불러오는 중…</p>}
      <div className="runs" aria-label="요약">
        <div className="run">
          <h3>release 통과율</h3>
          <p className="big" data-testid="pass-rate">{rate === null ? '—' : `${Math.round(rate * 100)}%`}</p>
          <p className="muted">{rate === null ? '아직 결정이 없습니다' : `통과·경고 ${dc.byDecision.pass + dc.byDecision.warn} / 전체 ${dc.total} (경고는 차단하지 않아 통과로 셈)`}</p>
        </div>
        <div className="run">
          <h3>예외 승인</h3>
          <p className="big" data-testid="overridden">{dc.overridden}건</p>
          <p className="muted">승인된 실패를 사유와 함께 통과시킨 결정(통과율에 포함됨)</p>
        </div>
      </div>
      <h3>결정 분포</h3>
      <ul className="plain" aria-label="결정 분포">
        {DECISIONS.map((d) => (
          <li key={d}>
            <DecisionBadge d={d} /> {dc.byDecision[d]}건
            <span className="bar" aria-hidden="true"><span className={`bar-fill tone-${TONE[d]}`} style={{ width: `${dc.total ? (dc.byDecision[d] / dc.total) * 100 : 0}%` }} /></span>
          </li>
        ))}
      </ul>
      <h3>최근 결정 추이 <span className="muted">(왼쪽이 오래된 것, 최대 20건)</span></h3>
      {trend.length === 0 ? <p className="muted">아직 결정이 없습니다. 비교 탭에서 결정을 계산하면 여기에 쌓입니다.</p> : (
        <div className="trend" role="img" aria-label={`최근 결정 ${trend.length}건: ${trend.map((d) => DECISION_LABEL[d]).join(', ')}`}>
          {trend.map((d, i) => <span key={i} className={`dot tone-${TONE[d]}`} title={DECISION_LABEL[d]} />)}
        </div>
      )}
      <h3>자주 위반된 규칙 (상위 5)</h3>
      {top.length === 0 ? <p className="muted">강제된 위반이 없습니다(승인 전 참고용 위반은 세지 않습니다).</p> : (
        <ul className="plain">{top.map((v) => <li key={v.rule}><code>{v.rule}</code> · {v.count}건</li>)}</ul>
      )}
      <h3>실행 상태</h3>
      <ul className="plain" aria-label="실행 상태">
        {RUN_STATUSES.map((st) => <li key={st}><span className={`pill tone-${st === 'succeeded' ? 'good' : st === 'running' || st === 'queued' ? 'warn' : 'bad'}`}>{st}</span> {rc[st]}건</li>)}
      </ul>
    </section>
  )
}

// 관측(#96): Grafana 역할을 웹이 흡수한다. ARG API 프록시(/v1/observability/*)로 고정 패널을 받아 SVG 로 그린다.
// Prometheus 를 직접 보지 않는다(프록시가 인증·경계를 담당). Prometheus 미구성이면 안내만 보여 준다.
function Observability() {
  const cat = useAsync<PanelCatalog>(() => api.obsPanels(), [])
  const [range, setRange] = useState('1h')
  useEffect(() => { if (cat.data?.default_range) setRange(cat.data.default_range) }, [cat.data])
  return (
    <section aria-labelledby="obs-h">
      <h2 id="obs-h">관측</h2>
      <p className="note">ARG API가 내보내는 지표를 Prometheus가 수집하고, 이 화면이 질의해 보여 줍니다(Grafana 없이). 서버 요청률·지연·에러율과 게이트 도메인 지표입니다.</p>
      <Err msg={cat.error} />
      {cat.data && !cat.data.configured && (
        <p className="muted">관측이 구성되지 않았습니다(배포에서 <code>observability.prometheus.enabled=true</code>로 켜세요).</p>
      )}
      {cat.data?.configured && (
        <>
          <label>기간{' '}
            <select aria-label="기간" value={range} onChange={(e) => setRange(e.target.value)}>
              {cat.data.ranges.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
          <div className="panel-grid" aria-label="패널">
            {cat.data.panels.map((p) => <PanelView key={p.id} id={p.id} range={range} />)}
          </div>
        </>
      )}
    </section>
  )
}

function PanelView({ id, range }: { id: string; range: string }) {
  const panel = useAsync<PanelData>(() => api.obsPanel(id, range), [id, range])
  const d = panel.data
  return (
    <div className="card">
      <h3>{d?.title ?? id}</h3>
      <Err msg={panel.error} />
      {d && <Sparklines series={d.series} unit={d.unit} />}
      {d && d.series.length === 0 && <p className="muted">데이터가 아직 없습니다.</p>}
    </div>
  )
}

// 의존성 없는 최소 SVG 라인차트. 여러 시리즈를 겹쳐 그리고 범례를 단다.
// 유효한 숫자 포인트만 사용한다(Prometheus 가 빈 구간에 NaN/null 을 주면 좌표가 NaN 이 되어 path 가 깨지므로 방어).
function Sparklines({ series, unit }: { series: PanelData['series']; unit: string }) {
  const W = 260, H = 70, PAD = 4
  // 각 시리즈를 유효 숫자 포인트만 남긴 형태로 정규화
  const clean = series
    .map((s) => ({ label: s.label, points: s.points.filter(([t, v]) => Number.isFinite(Number(t)) && Number.isFinite(Number(v))) as [number, number][] }))
    .filter((s) => s.points.length > 0)
  const all = clean.flatMap((s) => s.points.map(([, v]) => v))
  if (all.length === 0) return <p className="muted">데이터 없음</p>
  const max = Math.max(...all, unit === 'ratio' ? 1 : 0), min = Math.min(...all, 0)
  const span = max - min || 1
  const colors = ['#2563eb', '#dc2626', '#16a34a', '#d97706', '#7c3aed']
  const line = (pts: [number, number][]) => {
    const xs = pts.map(([t]) => t), tmin = Math.min(...xs), tmax = Math.max(...xs), trange = tmax - tmin || 1
    const coord = (t: number, v: number) => {
      const x = PAD + ((t - tmin) / trange) * (W - 2 * PAD)
      const y = H - PAD - ((v - min) / span) * (H - 2 * PAD)
      return [x, y] as const
    }
    if (pts.length === 1) {
      // 점 하나면 선을 못 그리니 가로 기준선을 그린다(NaN 방지 + 시각적 의미)
      const [, y] = coord(pts[0][0], pts[0][1])
      return `M${PAD},${y.toFixed(1)} L${(W - PAD).toFixed(1)},${y.toFixed(1)}`
    }
    return pts.map(([t, v], i) => {
      const [x, y] = coord(t, v)
      return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
    }).join(' ')
  }
  const fmt = (n: number) => unit === 'ratio' ? `${(n * 100).toFixed(1)}%` : unit === 's' ? `${n.toFixed(3)}s` : unit === 'rps' ? `${n.toFixed(2)}/s` : `${n}`
  return (
    <>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label={`최근 추이, 최대 ${fmt(max)}`} preserveAspectRatio="none">
        {clean.map((s, i) => (
          <path key={s.label} d={line(s.points)} fill="none" stroke={colors[i % colors.length]} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
        ))}
      </svg>
      <div className="panel-max">최대 {fmt(max)}</div>
      <div className="panel-legend">
        {clean.slice(0, 6).map((s, i) => (
          <span key={s.label} className="lg" title={s.label}>
            <span className="dot-sw" style={{ background: colors[i % colors.length] }} aria-hidden="true" />
            <span className="lbl">{s.label}</span>
          </span>
        ))}
      </div>
    </>
  )
}

type Tab = 'dashboard' | 'comparisons' | 'runs' | 'approvals' | 'review' | 'observability' | 'usage' | 'keys' | 'audit'
const NAV_ITEMS: [Tab, string][] = [['dashboard', '대시보드'], ['comparisons', '비교·결정'], ['runs', '실행'], ['approvals', '승인'], ['review', '사람 검토'], ['observability', '관측'], ['usage', '사용량'], ['keys', 'API 키']]
const AUDIT_ITEM: [Tab, string] = ['audit', '감사 기록']     // approver 이상만(API 도 approver 이상만 허용)
const TAB_TITLE: Record<Tab, string> = { dashboard: '대시보드', comparisons: '비교·결정', runs: '실행', approvals: '승인', review: '사람 검토', observability: '관측', usage: '사용량', keys: 'API 키', audit: '감사 기록' }

export default function ApiApp() {
  // 인증 상태: 토큰(CI용)이 있으면 즉시 'in', 없으면 세션 쿠키를 확인한다.
  const [auth, setAuth] = useState<'checking' | 'in' | 'out'>(getToken() ? 'in' : 'checking')
  useEffect(() => {
    if (auth !== 'checking') return
    let live = true
    authMe().then((me) => { if (live) setAuth(me ? 'in' : 'out') })
    return () => { live = false }
  }, [auth])
  const authed = auth === 'in'
  const projects = useAsync<Project[]>(() => (authed ? api.projects() : Promise.resolve([])), [auth])
  const [slug, setSlug] = useState('')
  const [tab, setTab] = useState<Tab>('comparisons')   // 기본 탭은 기존 동작 유지(비교·결정)
  const [cmpId, setCmpId] = useState('')
  const proj = useAsync<Project | null>(() => (slug ? api.project(slug) : Promise.resolve(null)), [slug])
  const cmps = useAsync<ComparisonRow[]>(() => (slug ? api.comparisons(slug) : Promise.resolve([])), [slug])
  const role = proj.data?.my_role ?? 'viewer'

  useEffect(() => { if (!slug && projects.data?.[0]) setSlug(projects.data[0].slug) }, [projects.data, slug])
  // 감사 탭을 연 채로 권한이 낮은 프로젝트로 바꾸면 빈 화면이 되지 않게 기본 화면으로
  useEffect(() => { if (tab === 'audit' && proj.data && !(role === 'approver' || role === 'admin')) setTab('comparisons') }, [tab, role, proj.data])

  if (auth === 'checking') return <p role="status" className="muted">세션 확인 중…</p>
  if (auth === 'out') return <LoginScreen onAuthed={() => setAuth('in')} />
  const logout = async () => { setToken(''); try { await authLogout() } catch { /* 쿠키 없더라도 로그아웃 처리 */ } setSlug(''); setAuth('out') }
  const selected = cmps.data?.find((c) => c.id === cmpId) ?? cmps.data?.[0]
  const hasProjects = (projects.data?.length ?? 0) > 0
  return (
    <div className="app-shell">
      <a className="skip" href="#main">본문으로 건너뛰기</a>
      <aside className="sidebar">
        <div className="sidebar-brand">
          <Brand size={30} title="ARG" />
          <div className="sidebar-brand-text">
            <strong>ARG</strong>
            <span className="muted">Agent Reliability Gate</span>
          </div>
        </div>
        {hasProjects && (
          <div className="sidebar-project">
            <label>프로젝트 <select aria-label="프로젝트 선택" value={slug} onChange={(e) => setSlug(e.target.value)}>
              {projects.data!.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
            </select></label>
          </div>
        )}
        {slug && (
          <nav className="sidebar-nav" aria-label="화면 구역">
            <SideNav items={role === 'approver' || role === 'admin' ? [...NAV_ITEMS, AUDIT_ITEM] : NAV_ITEMS} value={tab} onChange={setTab} />
          </nav>
        )}
        <div className="sidebar-foot">
          <span className="role-chip" title="내 역할">{role}</span>
          <button className="btn-ghost" onClick={logout}>로그아웃</button>
        </div>
      </aside>

      <div className="content">
        <header className="content-head">
          <div>
            <h1>{slug ? TAB_TITLE[tab] : 'ARG · Agent Reliability Gate'}</h1>
            <p className="muted">모델·프롬프트 변경의 품질·비용·지연 변화와 release 결정. 내 역할: <strong>{role}</strong></p>
          </div>
        </header>
        <main id="main" tabIndex={-1}>
          <Err msg={projects.error || proj.error} />
          {projects.data?.length === 0 && !projects.error && <NoProjectsHelp />}
          {projects.data?.length === 0 && !projects.error && (
            // 프로젝트가 없어도 CI/머신용 API 키는 발급·관리할 수 있다(계정 수준 기능).
            <details className="keys-standalone">
              <summary>API 키 관리 (CI·자동화용)</summary>
              <ApiKeysScreen />
            </details>
          )}
          {slug && (
            <section aria-label={TAB_TITLE[tab]}>
              {tab === 'dashboard' && <Dashboard slug={slug} />}
              {tab === 'comparisons' && (
                <section aria-labelledby="cmp-h">
                  <h2 id="cmp-h">비교와 release 결정</h2>
                  {role !== 'viewer' && <NewComparisonForm slug={slug} onDone={(id) => { setCmpId(id); cmps.reload() }} />}
                  <Err msg={cmps.error} />
                  <Loading show={!cmps.data && !cmps.error} />
                  {cmps.data?.length === 0 && <p className="muted">비교 기록이 없습니다. 같은 데이터셋으로 base·head 실행이 모두 <strong>성공</strong>한 뒤 <code>POST /v1/projects/&#123;slug&#125;/comparisons</code> 로 만듭니다(실행 상태는 '실행' 탭).</p>}
                  {(cmps.data?.length ?? 0) > 0 && (
                    <label>비교 선택 <select aria-label="비교 선택" value={selected?.id} onChange={(e) => setCmpId(e.target.value)}>
                      {cmps.data!.map((c) => <option key={c.id} value={c.id}>{cmpLabel(c)}</option>)}
                    </select></label>
                  )}
                  {selected && <ComparisonView key={selected.id} slug={slug} row={selected} role={role} />}
                </section>
              )}
              {tab === 'runs' && <Runs slug={slug} role={role} onChange={cmps.reload} />}
              {tab === 'approvals' && <Approvals slug={slug} role={role} />}
              {tab === 'review' && <Review slug={slug} />}
              {tab === 'observability' && <Observability />}
              {tab === 'usage' && <UsageScreen slug={slug} />}
              {tab === 'keys' && <ApiKeysScreen />}
              {tab === 'audit' && (role === 'approver' || role === 'admin') && <AuditScreen slug={slug} />}
            </section>
          )}
        </main>
        <footer className="muted">모든 데이터는 ARG API 에서 읽습니다. 서비스 워커는 API 응답을 캐시하지 않습니다.</footer>
      </div>
    </div>
  )
}
