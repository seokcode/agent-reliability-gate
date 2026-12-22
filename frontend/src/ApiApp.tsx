// API 모드 화면: 프로젝트 선택 → 비교 목록·결정(release decision) 배지 → 데이터셋·정책 승인 → 실행 상태 → 사람 검토 큐.
// 지표 표와 케이스 표는 정적 데모 화면(App.tsx)의 컴포넌트를 그대로 쓴다.
import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, getToken, setToken, authMe, authLogout, type ComparisonRow, type DatasetRow, type Decision, type DecisionRow, type PolicyRow, type Project, type QueueRow, type QueueItemRow, type RunRow, type ScoreConfigRow, type PanelCatalog, type PanelData } from './api'
import { CasesTable, MetricsTable } from './App'
import { modelVersionText, promptVersionText } from './format'
import LoginScreen from './LoginScreen'
import ChangePasswordScreen from './ChangePasswordScreen'
import ApiKeysScreen from './ApiKeysScreen'
import UsageScreen from './UsageScreen'
import AuditScreen from './AuditScreen'
import PolicyScreen from './PolicyScreen'
import LlmScreen from './LlmScreen'
import NotificationsScreen from './NotificationsScreen'
import { NewComparisonForm, NewRunForm } from './RunForms'
import Brand from './Brand'
import { Callout, EmptyLine, KpiCard, KpiGrid, PageHeader, Panel, RankBars, Split, StatusTiles, Steps } from './layout'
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

export function DecisionBadge({ d, mode, requiresApproval }: { d: Decision; mode?: 'enforce' | 'observe'; requiresApproval?: boolean }) {
  return (
    <>
      <span className={`pill tone-${TONE[d]}`} data-decision={d}>{DECISION_LABEL[d]}</span>
      {mode === 'observe' && <span className="pill tone-muted" data-mode="observe" title="관찰 모드: 결정은 기록만 하고 병합을 막지 않는다">관찰, 차단 안 함</span>}
      {requiresApproval && mode !== 'observe' && <span className="pill tone-warn" data-approval="required" title="팀 정책: approver 승인 전에는 통과하지 않는다">승인 대기</span>}
    </>
  )
}

// 결정 칩 설명(대시보드 결정 분포 범례의 title).
const DECISION_HINT: Record<Decision, string> = {
  pass: '회귀 없음', warn: '주의 필요(차단 아님)', fail: '기준 넘는 회귀 → 차단', not_ready: '근거 부족 → 차단',
}
// 결정 사유: {rule, message, enforced, severity, kind, downgraded_from}. enforced=false 는 승인 전이라 아직 차단에 쓰이지 않는 규칙이다.
// kind(#330) 표시는 PR 코멘트(arg/policy.py KIND_LABEL)와 같다. 위반(violation)과 kind 가 없는 예전 결정은 붙이지 않는다.
const KIND_LABEL: Record<string, string> = { not_comparable: '(비교 불가) ', not_measured: '(미측정) ', approval: '(승인 부재) ', input: '(형식 오류) ', inconclusive: '(근거 부족) ' }
export function reasonText(r: unknown): string {
  if (typeof r === 'string') return r
  const o = r as { message?: string; severity?: string; enforced?: boolean; kind?: string; downgraded_from?: string }
  if (!o || typeof o.message !== 'string') return JSON.stringify(r)
  const label = (KIND_LABEL[o.kind ?? ''] ?? '') + (o.downgraded_from ? '(fail 에서 낮춤) ' : '')
  return `[${o.severity ?? '-'}${o.enforced === false ? ', 승인 전이라 참고용' : ''}] ${label}${o.message}`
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
      <div className="info-cards">
        <div className="info-card">
          <h3 className="info-card-title">개발·로컬</h3>
          <ul>
            <li><code>scripts/make_dev_tokens.py</code> 실행</li>
            <li><code>scripts/secrets/tokens.env</code>에 역할별 생성</li>
            <li><code>ARG_E2E_TOKEN_ADMIN=</code> 뒤 값을 붙여넣기</li>
          </ul>
        </div>
        <div className="info-card">
          <h3 className="info-card-title">체험(배포 아님)</h3>
          <ul>
            <li><code>scripts/try_it.py</code> 실행</li>
            <li>임시 토큰을 <code>.try_it/tokens.env</code>에 저장</li>
          </ul>
        </div>
        <div className="info-card">
          <h3 className="info-card-title">클러스터 설치</h3>
          <ul>
            <li>운영자가 발급한 토큰을 전달받기</li>
            <li>이 화면은 토큰을 발급하지 않음</li>
          </ul>
        </div>
      </div>
      <p className="note">자세한 순서: <code>docs/getting-started.md</code>. 토큰은 이 탭의 sessionStorage 에만 저장됩니다.</p>
    </section>
  )
}

// ARG 소개 + 흐름 그림(#102). 로그인 화면과 빈 상태에서 공통으로 쓴다.
// 핵심 오해 해소: 웹은 "리뷰·승인 콘솔"이지 프로젝트/실행을 만들거나 GitHub 레포를 연결하는 곳이 아니다.
// 데이터는 CI(GitHub Actions)가 평가를 돌려 API 로 업로드하면 들어온다.
const FLOW_STEPS: [string, string][] = [
  ['CI 평가', 'base·head 평가'],
  ['API 업로드', '결과 JSON 업로드'],
  ['웹 비교·승인', '비교하고 승인'],
  ['PR 게이트', '통과 / 차단'],
]

export function OnboardingGuide() {
  return (
    <section className="help onboarding" aria-labelledby="about-arg-h">
      <h2 id="about-arg-h">ARG 란?</h2>
      <p className="lead">AI 모델·프롬프트 변경이 품질 회귀 없을 때만 릴리스되도록 막는 게이트입니다.</p>
      <FlowDiagram />
      <Callout title="리뷰·승인 콘솔">결과를 읽고 승인하는 화면입니다. 프로젝트·실행은 여기서 만들지 않습니다.</Callout>
    </section>
  )
}

// 단계 흐름도(2026-11-14 재설계): 번호 원 + 제목 + 한 줄 설명 카드 4개. role=img 계약은 그대로(ApiApp.test.tsx 가 /데이터 흐름/ 으로 찾는다).
export function FlowDiagram() {
  const label = FLOW_STEPS.map(([t]) => t).join(' → ')
  return (
    <div className="flow-steps" role="img" aria-label={`데이터 흐름: ${label}`}>
      {FLOW_STEPS.map(([title, desc], i) => (
        <div key={title} className="flow-step" aria-hidden="true">
          <span className="num">{i + 1}</span>
          <span className="flow-title">{title}</span>
          <span className="flow-desc">{desc}</span>
        </div>
      ))}
    </div>
  )
}

// 빈 프로젝트일 때 "데이터는 이렇게 들어옵니다" 안내(#102): CI 코멘트, API 업로드, 데모 시드.
export function DataIntakeHelp() {
  return (
    <section className="help" aria-labelledby="intake-h">
      <h2 id="intake-h">데이터는 이렇게 들어옵니다</h2>
      <div className="info-cards">
        <div className="info-card">
          <h3 className="info-card-title">CI 평가·코멘트</h3>
          <ul>
            <li>GitHub Actions(<code>arg.yml</code>)가 비교</li>
            <li>PR에 점수 코멘트·commit status</li>
            <li>승인 전은 <code>not_ready</code></li>
          </ul>
        </div>
        <div className="info-card">
          <h3 className="info-card-title">API 업로드</h3>
          <ul>
            <li>실행: <code>POST /v1/projects/&#123;slug&#125;/runs</code></li>
            <li>비교: <code>POST /v1/projects/&#123;slug&#125;/comparisons</code></li>
          </ul>
        </div>
        <div className="info-card">
          <h3 className="info-card-title">데모로 보기</h3>
          <ul>
            <li><code>scripts/demo_seed.py</code> 실행</li>
            <li>실행→비교→결정→승인 레코드 생성</li>
          </ul>
        </div>
      </div>
      <p className="note">전체 순서: <code>docs/getting-started.md</code>.</p>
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
        <p className="lead">리뷰·승인 콘솔이라 프로젝트는 여기서 만들지 않습니다.<br />처음 설치 직후라면 비어 있는 게 정상입니다.</p>
        <div className="info-cards">
          <div className="info-card">
            <h3 className="info-card-title">① 프로젝트 만들기</h3>
            <ul>
              <li>관리자 토큰으로 <code>POST /projects</code></li>
            </ul>
          </div>
          <div className="info-card">
            <h3 className="info-card-title">② 멤버 추가</h3>
            <ul>
              <li><code>POST /projects/&#123;slug&#125;/members</code></li>
              <li>등록해야 목록에 보임</li>
            </ul>
          </div>
          <div className="info-card">
            <h3 className="info-card-title">③ 다음 순서</h3>
            <ul>
              <li>데이터셋 → 정책 → 실행</li>
              <li>전체 예시: <code>docs/getting-started.md</code></li>
            </ul>
          </div>
        </div>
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
  const dsRows = ds.data ?? [], poRows = po.data ?? []
  const okDs = dsRows.filter((d) => d.approved).length, okPo = poRows.filter((x) => x.thresholds_approved).length
  const total = dsRows.length + poRows.length, ok = okDs + okPo
  const ready = dsRows.length > 0 && poRows.length > 0 && ok === total
  return (
    <div className="stack">
      <PageHeader eyebrow="APPROVALS" title="승인 상태" desc="데이터셋·정책이 모두 승인돼야 결정이 나옵니다." />
      <Err msg={ds.error || po.error || msg} />
      <Loading show={(!ds.data && !ds.error) || (!po.data && !po.error)} />
      <Callout tone={ready ? 'good' : 'accent'}
        title={ready ? `승인 ${ok}/${total} 완료 — 결정을 계산할 수 있습니다` : `승인 ${ok}/${total} — 미승인이 있으면 결정이 판정 불가(not_ready)로 CI 를 막습니다`} />
      <Split>
        <Panel title="데이터셋" id="appr-ds" aside={`${okDs}/${dsRows.length} 승인`}>
          {dsRows.length === 0 && ds.data ? <EmptyLine>등록된 데이터셋이 없습니다. <code>POST /v1/projects/&#123;slug&#125;/datasets</code></EmptyLine> : (
            <ul className="item-list">
              {dsRows.map((d) => (
                <li key={d.id} className="item">
                  <div className="item-main">
                    <span className="item-title"><code>{d.name}@{d.version}</code></span>
                    <span className="item-meta">{d.n_cases}건 · <code title={d.digest}>{d.digest.slice(0, 12)}</code></span>
                  </div>
                  <div className="item-actions">
                    {d.approved ? <span className="pill tone-good">승인됨 · {d.approved_by}</span> : <span className="pill tone-warn">미승인</span>}
                    {!d.approved && canApprove && <button className="btn-primary" onClick={() => approve('ds', d.id)}>승인</button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="정책 기준값" id="appr-po" aside={`${okPo}/${poRows.length} 승인`}>
          {poRows.length === 0 && po.data ? <EmptyLine>등록된 정책이 없습니다. '정책' 화면에서 템플릿을 골라 만드세요.</EmptyLine> : (
            <ul className="item-list">
              {poRows.map((x) => (
                <li key={x.id} className="item">
                  <div className="item-main">
                    <span className="item-title"><code>{x.name}@{x.version}</code></span>
                  </div>
                  <div className="item-actions">
                    {x.thresholds_approved ? <span className="pill tone-good">승인됨 · {x.thresholds_approved_by}</span> : <span className="pill tone-warn">미승인</span>}
                    {!x.thresholds_approved && canApprove && <button className="btn-primary" onClick={() => approve('po', x.id)}>승인</button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </Split>
    </div>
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
  const rows = runs.data ?? []
  const rc = runStatusCounts(rows)
  return (
    <div className="stack">
      <PageHeader eyebrow="RUNS" title="평가 실행" desc="CI·API 로 요청된 평가 실행의 상태입니다."
        actions={<button onClick={runs.reload}>새로고침</button>} />
      {canRun && <NewRunForm slug={slug} onDone={() => { runs.reload(); onChange() }} />}
      <Err msg={runs.error || msg} />
      <Loading show={!runs.data && !runs.error} />
      <KpiGrid compact>
        <KpiCard label="전체" tone="muted" value={`${rows.length}건`} />
        <KpiCard label="성공" tone="good" value={`${rc.succeeded}건`} />
        <KpiCard label="진행 중" tone="warn" value={`${rc.queued + rc.running}건`} />
        <KpiCard label="실패·중단" tone="bad" value={`${rc.failed + rc.timed_out + rc.cancelled}건`} />
      </KpiGrid>
      <Panel title="실행 목록" id="runs-list" flush aside={`최근 ${rows.length}건`}>
        {runs.data?.length === 0 ? (
          <EmptyLine>실행 기록이 없습니다. 위 '새 실행' 또는 <code>POST /v1/projects/&#123;slug&#125;/runs</code> 로 요청합니다(데이터셋이 먼저 등록되어 있어야 합니다).</EmptyLine>
        ) : (
          <table className="cases">
            <thead><tr><th>ref</th><th>모델 / 프롬프트</th><th>실행 방식</th><th>상태</th><th></th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><span className={r.ref === 'head' ? 'ref-chip head' : 'ref-chip'}>{r.ref}</span></td>
                  <td>{r.model} / {r.prompt_id}<div className="muted">{[r.prompt && (r.prompt.linked ? `프롬프트 v${r.prompt.version}(저장소)` : '프롬프트 버전 정보 없음'), r.versions?.agent ? `모델 ${modelVersionText(r.versions.agent)}` : '모델 버전 기록 없음', r.requested_by && `요청: ${r.requested_by}`, (r.finished_at || r.started_at) && new Date((r.finished_at || r.started_at)!).toLocaleString('ko-KR')].filter(Boolean).join(' · ')}</div></td>
                  <td>{r.external ? 'CI 업로드' : r.executor === 'k8s' ? '클러스터 Job' : r.executor ?? '—'}</td>
                  <td><span className={`pill tone-${r.status === 'succeeded' ? 'good' : r.status === 'running' || r.status === 'queued' ? 'warn' : 'bad'}`}>{r.status}</span>{r.error && <div className="muted">{r.error}</div>}</td>
                  <td>
                    {canRun && (r.status === 'running' || r.status === 'queued') && <button onClick={() => act(() => api.cancelRun(slug, r.id))}>취소</button>}
                    {canRun && ['failed', 'timed_out', 'cancelled'].includes(r.status) && <button onClick={() => act(() => api.retryRun(slug, r.id))}>재시도</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  )
}

function RunSummary({ tag, r }: { tag: 'base' | 'head'; r: Comparison['base'] }) {
  return (
    <div>
      <span className={tag === 'head' ? 'ref-chip head' : 'ref-chip'}>{tag}</span>
      <dl>
        <dt>모델</dt><dd>{r.agent.model}</dd>
        <dt>프롬프트</dt><dd>{promptVersionText(r.versions?.prompt, r.agent.prompt_id)}</dd>
        <dt>모델 버전</dt><dd>{modelVersionText(r.versions?.agent)}{r.versions?.judge ? ` · 판정 ${modelVersionText(r.versions.judge)}` : ''}</dd>
        <dt>반복</dt><dd>{r.repeats}회</dd>
        <dt>판정</dt><dd>{r.evaluator.judge_model ?? '—'}</dd>
        <dt>교차 판정</dt><dd>{crossJudgeText(r.evaluator)}</dd>
      </dl>
    </div>
  )
}

// 교차 판정 상태(#262). 게이트웨이에 모델이 없으면 unavailable — 켜진 것처럼 보이지 않게 그대로 적는다.
export function crossJudgeText(ev: Comparison['base']['evaluator']): string {
  if (!ev.judge_cross_model) return '꺼짐'
  const status = ev.cross_status === 'unavailable' ? ' · 호출 불가(게이트웨이에 모델 없음)'
    : ev.cross_status === 'skipped_no_targets' ? ' · 대상 없음' : ''
  const same = ev.judge_cross_same_provider ? ' · 같은 제공사(독립성 약함)' : ''
  return `${ev.judge_cross_model}${status}${same}`
}

function Comparisons({ slug, role, cmps, cmpId, setCmpId }: {
  slug: string; role: string; cmps: { data: ComparisonRow[] | null; error: string; reload: () => void }; cmpId: string; setCmpId: (id: string) => void
}) {
  const selected = cmps.data?.find((c) => c.id === cmpId) ?? cmps.data?.[0]
  return (
    <div className="stack">
      <PageHeader eyebrow="COMPARE" title="비교와 release 결정"
        desc="같은 데이터셋으로 돌린 base·head 를 비교해 release 를 판정합니다."
        actions={(cmps.data?.length ?? 0) > 0 && (
          <label>비교 선택 <select aria-label="비교 선택" value={selected?.id} onChange={(e) => setCmpId(e.target.value)}>
            {cmps.data!.map((c) => <option key={c.id} value={c.id}>{cmpLabel(c)}</option>)}
          </select></label>
        )} />
      {role !== 'viewer' && <NewComparisonForm slug={slug} onDone={(id) => { setCmpId(id); cmps.reload() }} />}
      <Err msg={cmps.error} />
      <Loading show={!cmps.data && !cmps.error} />
      {cmps.data?.length === 0 && (
        <Panel><EmptyLine>비교 기록이 없습니다. base·head 실행이 모두 <strong>성공</strong>한 뒤 <code>POST /v1/projects/&#123;slug&#125;/comparisons</code> 로 만듭니다(실행 상태는 '실행' 탭).</EmptyLine></Panel>
      )}
      {selected && <ComparisonView key={selected.id} slug={slug} row={selected} role={role} />}
    </div>
  )
}

function ComparisonView({ slug, row, role }: { slug: string; row: ComparisonRow; role: string }) {
  const cmp = useAsync(() => api.comparison(slug, row.id), [slug, row.id])
  const dec = useAsync<DecisionRow[]>(() => api.decisions(slug, row.id), [slug, row.id])
  const pol = useAsync<PolicyRow[]>(() => api.policies(slug), [slug])
  const [policyId, setPolicyId] = useState('')
  const [msg, setMsg] = useState('')
  const result = cmp.data?.result
  const res = result as Comparison | undefined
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
  const controls = (
    <>
      {role !== 'viewer' && (pol.data?.length ?? 0) > 0 && (
        <>
          <select aria-label="정책 선택" value={policyId} onChange={(e) => setPolicyId(e.target.value)}>
            {pol.data!.map((x) => <option key={x.id} value={x.id}>{x.name}@{x.version}</option>)}
          </select>
          <button className="btn-primary" onClick={decide}>결정 계산</button>
        </>
      )}
      {latest && !latest.overridden_by && (latest.decision === 'fail' || latest.decision === 'warn') && canOverride &&
        <button onClick={() => override(latest)}>예외 승인</button>}
    </>
  )
  return (
    <div className="stack">
      <Err msg={cmp.error || dec.error || msg} />
      <Loading show={!cmp.data && !cmp.error} />
      <Split ratio="2-3">
        <Panel title="Release 결정" id="cmp-decision" aside={controls}>
          <div className="decision-big">
            {latest ? <DecisionBadge d={latest.effective_decision} mode={latest.mode} requiresApproval={latest.requires_approval && !latest.overridden_by} /> : <span className="muted">아직 없음</span>}
            {latest?.improvement?.applied && <p className="item-meta">{latest.improvement.label}: {(latest.improvement.reasons ?? []).join('; ')}</p>}
            {latest?.overridden_by && <p className="item-meta">예외 승인: {latest.overridden_by}</p>}
          </div>
          {latest && latest.reasons.length > 0 && (
            <Callout tone={latest.effective_decision === 'pass' ? 'good' : 'bad'} title={`사유 ${latest.reasons.length}건`}>
              <ul>{latest.reasons.slice(0, 3).map((r, i) => <li key={i}>{reasonText(r)}</li>)}</ul>
              {latest.reasons.length > 3 && (
                <details><summary>나머지 {latest.reasons.length - 3}건</summary>
                  <ul>{latest.reasons.slice(3).map((r, i) => <li key={i}>{reasonText(r)}</li>)}</ul></details>
              )}
            </Callout>
          )}
        </Panel>
        <Panel title="base → head" id="cmp-vs">
          {res ? (
            <div className="vs">
              <RunSummary tag="base" r={res.base} />
              <span className="vs-arrow" aria-hidden="true">→</span>
              <RunSummary tag="head" r={res.head} />
            </div>
          ) : <EmptyLine>결과를 불러오는 중…</EmptyLine>}
        </Panel>
      </Split>
      {res && !res.comparison.comparability.comparable && (
        <Callout tone="bad" title="비교 조건 경고">{res.comparison.comparability.reasons.join(' · ')}</Callout>
      )}
      {res && <Panel title="지표 비교" id="cmp-metrics" flush><MetricsTable data={res} /></Panel>}
      {res && <Panel className="cases-panel"><CasesTable cases={res.cases_diff} /></Panel>}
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
    <div className="stack">
      <PageHeader eyebrow="REVIEW" title="사람 검토 큐" desc="애매한 케이스를 나눠 검토하고 점수를 남깁니다. 점수는 최종 결정이 아니라 검토 기록입니다." />
      <Steps steps={['큐 선택', '실행에서 후보 채우기', '잡고(claim) 점수 남기기']} />
      <Err msg={msg} />
      <Split ratio="2-3">
        <Panel title="큐" id="rev-queues" aside={
          <>
            <input aria-label="새 큐 이름" value={newName} placeholder="새 큐 이름" onChange={(e) => setNewName(e.target.value)} />
            <button onClick={createQueue} disabled={!newName.trim()}>큐 만들기</button>
          </>}>
          <label className="item-meta">검토 큐{' '}
            <select aria-label="검토 큐" value={qid} onChange={(e) => loadItems(e.target.value)}>
              <option value="">큐 선택…</option>
              {(queues.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name} (대기 {x.pending} · 완료 {x.completed})</option>)}
            </select>
          </label>
          <ul className="item-list">
            {(queues.data ?? []).map((x) => {
              const n = x.pending + x.completed
              return (
                <li key={x.id}>
                  <button type="button" className={x.id === qid ? 'item selected' : 'item'} onClick={() => loadItems(x.id)} aria-pressed={x.id === qid}>
                    <span className="item-main">
                      <span className="item-title">{x.name}</span>
                      <span className="item-meta">대기 {x.pending} · 완료 {x.completed}</span>
                      <span className="progress" aria-hidden="true"><span style={{ width: `${n ? (x.completed / n) * 100 : 0}%` }} /></span>
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
          {queues.data?.length === 0 && <EmptyLine>큐가 없습니다. 오른쪽 위에서 새로 만드세요.</EmptyLine>}
          <p className="item-meta">큐 생성·채우기는 승인자(approver) 권한이 필요합니다.</p>
        </Panel>
        <Panel title={selected ? `선택한 큐: ${selected.name}` : '선택한 큐'} id="rev-items" aside={selected && (
          <>
            <select aria-label="후보를 가져올 실행" value={runId} onChange={(e) => setRunId(e.target.value)}>
              <option value="">실행 선택…</option>
              {done.map((r) => <option key={r.id} value={r.id}>{r.ref} · {r.model} / {r.prompt_id}</option>)}
            </select>
            <button onClick={populate} disabled={!runId}>채우기</button>
          </>)}>
          {!selected ? <EmptyLine>큐를 선택하거나 새로 만드세요.</EmptyLine> : (
            <>
              <p className="item-meta">점수 척도: {queueCfg ? `${queueCfg.name} (${queueCfg.data_type})` : '없음 — 맞음(1)/틀림(0)으로 기록'}</p>
              <ul className="item-list">
                {items.map((it) => <QueueItemView key={it.id} it={it} cfg={queueCfg} onClaim={() => claim(it.id)} onComplete={(v) => complete(it, queueCfg, v)} />)}
              </ul>
              {items.length === 0 && <EmptyLine>아이템이 없습니다. 위에서 실행을 골라 후보를 채우세요.</EmptyLine>}
            </>
          )}
        </Panel>
      </Split>
    </div>
  )
}

// 큐 아이템 한 줄: 상태에 따라 claim/점수 입력/완료 표시를 보여 준다.
function QueueItemView({ it, cfg, onClaim, onComplete }: {
  it: QueueItemRow; cfg: ScoreConfigRow | null; onClaim: () => void; onComplete: (value: unknown) => void
}) {
  const [val, setVal] = useState('')
  if (it.status === 'completed') {
    return (
      <li className="item">
        <div className="item-main">
          <span className="item-title"><code>{it.case_id}</code></span>
          {(it.completed_by || it.note) && <span className="item-meta">{it.completed_by && `by ${it.completed_by}`}{it.note && ` · ${it.note}`}</span>}
        </div>
        <div className="item-actions"><span className="pill tone-good">완료</span></div>
      </li>
    )
  }
  return (
    <li className="item">
      <div className="item-main">
        <span className="item-title"><code>{it.case_id}</code></span>
        {it.priority != null && <span className="item-meta">우선도 {it.priority.toFixed(3)}</span>}
      </div>
      <div className="item-actions">
        {it.in_progress && it.locked_by
          ? <span className="pill tone-warn">검토 중 · {it.locked_by}</span>
          : <button onClick={onClaim}>잡기(claim)</button>}
        {it.in_progress && (cfg ? <ScoreInput cfg={cfg} value={val} onChange={setVal} onSubmit={() => onComplete(coerce(cfg, val))} />
          : (<><button onClick={() => onComplete(1)}>맞음</button> <button onClick={() => onComplete(0)}>틀림</button></>))}
      </div>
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
  const blocked = dc.enforcedBlocked      // #348: 관찰 모드 결정은 병합을 막지 않았으므로 차단 건수에서 뺀다
  const recent = ds.slice(0, 20).reverse()
  const latestIdx = recent.length - 1
  return (
    <div className="stack">
      <PageHeader eyebrow="OVERVIEW" title="대시보드"
        desc={<>최근 실행 {rs.length}건 · release 결정 {ds.length}건 요약. 서버 지표(CPU·지연 등)는 여기서 보여 주지 않습니다.</>}
        actions={<button onClick={() => { runs.reload(); decisions.reload() }}>새로고침</button>} />
      <Err msg={runs.error || decisions.error} />
      {loading && <p className="muted">불러오는 중…</p>}
      <KpiGrid>
        <KpiCard label="release 통과율" testId="pass-rate" value={rate === null ? '—' : `${Math.round(rate * 100)}%`}
          sub={rate === null ? '아직 결정이 없습니다' : `통과·경고 ${dc.byDecision.pass + dc.byDecision.warn} / 전체 ${dc.total}`} />
        <KpiCard label="예외 승인" testId="overridden" value={`${dc.overridden}건`} sub="실패를 사유와 함께 통과시킨 결정" />
        <KpiCard label="최근 실행" tone="muted" value={`${rs.length}건`} sub={`성공 ${rc.succeeded} · 실패 ${rc.failed + rc.timed_out}`} />
        <KpiCard label="차단된 결정" tone={blocked > 0 ? 'bad' : 'good'} value={`${blocked}건`}
          sub={dc.observed > 0 ? `실패 + 판정 불가 + 승인 대기 · 관찰 모드 ${dc.observed}건 중 막았을 결정 ${dc.observedWouldBlock}건 별도` : '실패 + 판정 불가 + 승인 대기'} />
      </KpiGrid>
      <Split>
        <Panel title="결정 분포" id="dash-dist" aside={`전체 ${dc.total}건`}>
          <div className="stackbar" aria-hidden="true">
            {DECISIONS.map((d) => dc.byDecision[d] > 0 &&
              <span key={d} className={`tone-${TONE[d]}`} style={{ width: `${(dc.byDecision[d] / Math.max(1, dc.total)) * 100}%` }} />)}
          </div>
          <ul className="stackbar-legend" aria-label="결정 분포">
            {DECISIONS.map((d) => <li key={d} title={DECISION_HINT[d]}><DecisionBadge d={d} /> {dc.byDecision[d]}건</li>)}
          </ul>
        </Panel>
        <Panel title="최근 결정 추이" id="dash-trend" className="tip-host" aside="칸에 마우스를 올리면 상세 · 왼쪽이 오래된 것 · 최대 20건">
          {trend.length === 0 ? <EmptyLine>아직 결정이 없습니다. 비교 탭에서 결정을 계산하면 여기에 쌓입니다.</EmptyLine> : (
            <>
              <div className="timeline" role="img" aria-label={`최근 결정 ${trend.length}건: ${trend.map((d) => DECISION_LABEL[d]).join(', ')}`}>
                {recent.map((row, i) => {
                  const d = row.effective_decision
                  const side = i < 5 ? ' tip-left' : i >= recent.length - 5 && recent.length > 10 ? ' tip-right' : ''
                  return (
                    <span key={row.id ?? i} className={`cell tone-${TONE[d]}${i === latestIdx ? ' latest' : ''}${side}`} tabIndex={0}>
                      <span className="tip" role="tooltip">
                        <span className="tip-title">{i + 1}번째 · {DECISION_LABEL[d]}{i === latestIdx ? ' (최신)' : ''}</span>
                        {row.created_at && <span className="tip-meta">{new Date(row.created_at).toLocaleString('ko-KR')}</span>}
                        {row.decision !== d && <span className="tip-meta">원래 판정: {DECISION_LABEL[row.decision]}</span>}
                        {row.mode === 'observe' && <span className="tip-meta">관찰 모드: 병합을 막지 않음</span>}
                        {row.overridden_by && <span className="tip-meta">예외 승인 · {row.overridden_by}{row.override_reason ? ` — ${row.override_reason}` : ''}</span>}
                        {row.reasons.length === 0 ? <span className="tip-meta">사유 없음</span> : (
                          <ul>{row.reasons.slice(0, 3).map((r, k) => <li key={k}>{reasonText(r)}</li>)}{row.reasons.length > 3 && <li>외 {row.reasons.length - 3}건</li>}</ul>
                        )}
                      </span>
                    </span>
                  )
                })}
              </div>
              <div className="timeline-foot"><span>오래된 결정</span><span>최신 ▲</span></div>
            </>
          )}
        </Panel>
      </Split>
      <Split>
        <Panel title="자주 위반된 규칙" id="dash-top" aside="상위 5">
          {top.length === 0 ? <EmptyLine>강제된 위반이 없습니다(승인 전 참고용 위반은 세지 않습니다).</EmptyLine>
            : <RankBars items={top.map((v) => ({ name: v.rule, count: v.count }))} />}
        </Panel>
        <Panel title="실행 상태" id="dash-runs" aside={`최근 ${rs.length}건`}>
          <StatusTiles items={RUN_STATUSES.map((st) => ({ key: st, count: rc[st],
            chip: <span className={`pill tone-${st === 'succeeded' ? 'good' : st === 'running' || st === 'queued' ? 'warn' : 'bad'}`}>{st}</span> }))} />
        </Panel>
      </Split>
    </div>
  )
}

// 관측(#96): Grafana 역할을 웹이 흡수한다. ARG API 프록시(/v1/observability/*)로 고정 패널을 받아 SVG 로 그린다.
// Prometheus 를 직접 보지 않는다(프록시가 인증·경계를 담당). Prometheus 미구성이면 안내만 보여 준다.
function Observability() {
  const cat = useAsync<PanelCatalog>(() => api.obsPanels(), [])
  const [range, setRange] = useState('1h')
  useEffect(() => { if (cat.data?.default_range) setRange(cat.data.default_range) }, [cat.data])
  return (
    <div className="stack">
      <PageHeader eyebrow="OBSERVABILITY" title="관측" desc="ARG API 요청률·지연·에러율과 게이트 지표(Prometheus, Grafana 없이)."
        actions={cat.data?.configured && (
          <label>기간{' '}
            <select aria-label="기간" value={range} onChange={(e) => setRange(e.target.value)}>
              {cat.data.ranges.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
        )} />
      <Err msg={cat.error} />
      {cat.data && !cat.data.configured && (
        <Panel><EmptyLine>관측이 구성되지 않았습니다(배포에서 <code>observability.prometheus.enabled=true</code>로 켜세요).</EmptyLine></Panel>
      )}
      {cat.data?.configured && (
        <div className="panel-grid" aria-label="패널">
          {cat.data.panels.map((p) => <PanelView key={p.id} id={p.id} range={range} />)}
        </div>
      )}
    </div>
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
  // 덱 팔레트 기반 계열색(청록·골드·빨강·초록·블루그레이). 어두운 면(#1b2943) 위에서 모두 대비 5:1 이상.
  const colors = ['#4bacc6', '#e8a200', '#e57a76', '#3dbb82', '#93a6c2']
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

type Tab = 'dashboard' | 'comparisons' | 'runs' | 'policies' | 'approvals' | 'review' | 'observability' | 'usage' | 'keys' | 'audit' | 'llm' | 'notifications'
const NAV_ITEMS: [Tab, string][] = [['dashboard', '대시보드'], ['comparisons', '비교·결정'], ['runs', '실행'], ['policies', '정책'], ['approvals', '승인'], ['review', '사람 검토'], ['observability', '관측'], ['usage', '사용량'], ['keys', 'API 키']]
const AUDIT_ITEM: [Tab, string] = ['audit', '감사 기록']     // approver 이상만(API 도 approver 이상만 허용)
const LLM_ITEM: [Tab, string] = ['llm', '모델 설정']        // 플랫폼 관리자만(프로젝트 역할과 무관)
const NOTIFY_ITEM: [Tab, string] = ['notifications', '알림']     // 플랫폼 관리자만(API 도 플랫폼 관리자만 허용)
const TAB_TITLE: Record<Tab, string> = { dashboard: '대시보드', comparisons: '비교·결정', runs: '실행', policies: '정책', approvals: '승인', review: '사람 검토', observability: '관측', usage: '사용량', keys: 'API 키', audit: '감사 기록', llm: '모델 설정', notifications: '알림' }

export default function ApiApp() {
  // 인증 상태: 토큰(CI용)이 있으면 즉시 'in', 없으면 세션 쿠키를 확인한다.
  // 'change': 임시 비밀번호로 로그인해 비밀번호를 먼저 바꿔야 하는 상태(#313). 이 동안은 다른 화면을 열지 않는다.
  const [auth, setAuth] = useState<'checking' | 'in' | 'out' | 'change'>(getToken() ? 'in' : 'checking')
  useEffect(() => {
    if (auth !== 'checking') return
    let live = true
    authMe().then((me) => { if (live) setAuth(!me ? 'out' : me.must_change_password ? 'change' : 'in') })
    return () => { live = false }
  }, [auth])
  const authed = auth === 'in'
  // 관리자 메뉴 표시 여부: 서버가 플랫폼 관리자에게만 열어 주는 읽기 API 가 성공하는지로 판단한다(실패하면 숨긴다).
  const admin = useAsync<boolean>(() => (authed ? api.llmKinds().then((k) => Array.isArray(k), () => false) : Promise.resolve(false)), [auth])
  const isAdmin = authed && admin.data === true
  const projects = useAsync<Project[]>(() => (authed ? api.projects() : Promise.resolve([])), [auth])
  const [slug, setSlug] = useState('')
  const [tab, setTab] = useState<Tab>('comparisons')   // 기본 탭은 기존 동작 유지(비교·결정)
  const [cmpId, setCmpId] = useState('')
  const proj = useAsync<Project | null>(() => (slug ? api.project(slug) : Promise.resolve(null)), [slug])
  const cmps = useAsync<ComparisonRow[]>(() => (slug ? api.comparisons(slug) : Promise.resolve([])), [slug])
  const role = proj.data?.my_role ?? 'viewer'
  const platformAdmin = proj.data?.role_source === 'platform'

  useEffect(() => { if (!slug && projects.data?.[0]) setSlug(projects.data[0].slug) }, [projects.data, slug])
  // 감사 탭을 연 채로 권한이 낮은 프로젝트로 바꾸면 빈 화면이 되지 않게 기본 화면으로
  useEffect(() => { if (tab === 'audit' && proj.data && !(role === 'approver' || role === 'admin')) setTab('comparisons') }, [tab, role, proj.data])
  // 관리자 화면을 연 채로 다른 계정으로 다시 로그인한 경우도 같다
  useEffect(() => { if (tab === 'llm' && admin.data === false) setTab('comparisons') }, [tab, admin.data])

  useEffect(() => { if (tab === 'notifications' && proj.data && !platformAdmin) setTab('comparisons') }, [tab, platformAdmin, proj.data])

  if (auth === 'checking') return <p role="status" className="muted">세션 확인 중…</p>
  const logout = async () => { setToken(''); try { await authLogout() } catch { /* 쿠키 없더라도 로그아웃 처리 */ } setSlug(''); setAuth('out') }
  if (auth === 'out') return <LoginScreen onAuthed={(me) => setAuth(me.must_change_password ? 'change' : 'in')} />
  if (auth === 'change') return <ChangePasswordScreen onDone={() => setAuth('in')} onLogout={logout} />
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
            <SideNav items={[...NAV_ITEMS, ...(role === 'approver' || role === 'admin' ? [AUDIT_ITEM] : []), ...(isAdmin ? [LLM_ITEM] : []), ...(platformAdmin ? [NOTIFY_ITEM] : [])]} value={tab} onChange={setTab} />
          </nav>
        )}
        <div className="sidebar-foot">
          <span className="role-chip" title="내 역할">{role}</span>
          <button className="btn-ghost" onClick={logout}>로그아웃</button>
        </div>
      </aside>

      <div className="content">
        {!slug && <PageHeader eyebrow="ARG" title="ARG · Agent Reliability Gate" desc="결과를 읽고 승인하는 리뷰·승인 콘솔" />}
        <main id="main" tabIndex={-1}>
          <Err msg={projects.error || proj.error} />
          {projects.data?.length === 0 && !projects.error && <NoProjectsHelp />}
          {projects.data?.length === 0 && !projects.error && (
            // 프로젝트가 없어도 CI/머신용 API 키는 발급·관리할 수 있다(계정 수준 기능).
            <details className="keys-standalone">
              <summary>API 키 관리 (CI·자동화용)</summary>
              <ApiKeysScreen embedded />
            </details>
          )}
          {projects.data?.length === 0 && !projects.error && isAdmin && (
            <details className="keys-standalone">
              <summary>모델·제공사 설정 (플랫폼 관리자)</summary>
              <LlmScreen embedded />
            </details>
          )}
          {slug && (
            <section aria-label={TAB_TITLE[tab]}>
              {tab === 'dashboard' && <Dashboard slug={slug} />}
              {tab === 'comparisons' && <Comparisons slug={slug} role={role} cmps={cmps} cmpId={cmpId} setCmpId={setCmpId} />}
              {tab === 'runs' && <Runs slug={slug} role={role} onChange={cmps.reload} />}
              {tab === 'policies' && <PolicyScreen slug={slug} role={role} />}
              {tab === 'approvals' && <Approvals slug={slug} role={role} />}
              {tab === 'review' && <Review slug={slug} />}
              {tab === 'observability' && <Observability />}
              {tab === 'usage' && <UsageScreen slug={slug} />}
              {tab === 'keys' && <ApiKeysScreen />}
              {tab === 'audit' && (role === 'approver' || role === 'admin') && <AuditScreen slug={slug} />}
              {tab === 'llm' && isAdmin && <LlmScreen />}
              {tab === 'notifications' && platformAdmin && <NotificationsScreen />}
            </section>
          )}
        </main>
        <footer className="muted">모든 데이터는 ARG API 에서 읽습니다. 서비스 워커는 API 응답을 캐시하지 않습니다.</footer>
      </div>
    </div>
  )
}
