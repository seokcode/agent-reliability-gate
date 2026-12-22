import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ApiApp, { DecisionBadge, reasonText } from './ApiApp'
import { setToken } from './api'

describe('결정 사유 표시(#329·#330)', () => {
  it('비교 불가·미측정·위반·낮춘 경고를 구분해 보인다', () => {
    const r = (extra: object) => reasonText({ severity: 'fail', enforced: true, message: 'm', ...extra })
    expect(r({ kind: 'not_comparable' })).toBe('[fail] (비교 불가) m')
    expect(r({ kind: 'not_measured' })).toBe('[fail] (미측정) m')
    expect(r({ kind: 'violation' })).toBe('[fail] m')
    expect(r({ severity: 'warn', kind: 'inconclusive' })).toBe('[warn] (근거 부족) m')
    expect(r({ severity: 'warn', kind: 'violation', downgraded_from: 'fail' })).toBe('[warn] (fail 에서 낮춤) m')
    expect(r({})).toBe('[fail] m')
  })
})

// 사이드바 네비(#123): 화면 전환은 nav 랜드마크('화면 구역') 안의 항목 버튼으로 한다.
// nav 로 스코프해 본문의 동명 버튼(예: '승인')과 섞이지 않게 한다. nav 는 프로젝트 로드 후에 그려지므로 기다린다.
const navEl = () => screen.findByRole('navigation', { name: '화면 구역' })
const goTo = async (name: string) => userEvent.click(await within(await navEl()).findByRole('button', { name }))

vi.mock('virtual:pwa-register/react', () => ({
  useRegisterSW: () => ({ needRefresh: [false, vi.fn()], offlineReady: [false, vi.fn()], updateServiceWorker: vi.fn() }),
}))

const RUN = (id: string) => ({ run_id: id, ref: id, dataset: { id: 'ci', version: '1', digest: 'x', n_cases: 24 }, agent: { model: 'm', prompt_id: 'p' },
  evaluator: { runner: 'deepeval' }, repeats: 3, metrics: [], usage: {} })
const RESULT = {
  schema_version: '0.1-draft', base: RUN('base'), head: RUN('head'),
  comparison: { base_run_id: 'b', head_run_id: 'h', comparability: { comparable: true, reasons: [] }, report_mode: 'report_only', advisory: [],
    delta: [{ name: 'correctness', base: 0.94, head: 0.86, change: -8.3, change_kind: 'pp', within_noise: false }] },
  cases_diff: [], summary: { changed_cases: 0, worse: 0, better: 0, human_pending: 0, human_provisional: 0 },
}

let decisions: unknown[]
let calls: { method: string; url: string; auth: string | null }[]
let approved: boolean
let queues: Array<{ id: string; name: string; description: string | null; score_config_ids: string[]; created_at: string; pending: number; completed: number }>
let queueItems: Array<{ id: string; queue_id: string; run_id: string; case_id: string; status: string; priority: number | null; locked_by: string | null; locked_at: string | null; in_progress: boolean; completed_by: string | null; completed_at: string | null; score: number | null; note: string | null }>

function route(method: string, path: string) {
  if (path === '/v1/projects') return [{ id: 'p', slug: 'p1', name: '프로젝트 1' }]
  if (path === '/v1/projects/p1') return { id: 'p', slug: 'p1', name: '프로젝트 1', my_role: 'approver' }
  if (path === '/v1/projects/p1/comparisons') return [{ id: 'c1aaaaaa-0000', base_run_id: 'b', head_run_id: 'h', created_at: '2026-10-25T00:00:00Z', comparable: true }]
  if (path === '/v1/projects/p1/comparisons/c1aaaaaa-0000') return { id: 'c1aaaaaa-0000', result: RESULT }
  if (path === '/v1/projects/p1/comparisons/c1aaaaaa-0000/decisions') return decisions
  if (path === '/v1/projects/p1/policies') return [{ id: 'pol1', name: 'default', version: '1', thresholds_approved: approved, thresholds_approved_by: approved ? 'carol' : null }]
  if (path === '/v1/projects/p1/datasets') return [{ id: 'ds1', name: 'ci', version: '1', digest: 'abcdef0123456789', n_cases: 24, approved, approved_by: approved ? 'carol' : null }]
  if (path === '/v1/projects/p1/comparisons/c1aaaaaa-0000/decision' && method === 'POST') {
    const d = { id: 'd1', comparison_id: 'c1', decision: 'not_ready', effective_decision: 'not_ready', reasons: ['데이터셋 지문이 승인되지 않았다'], overridden_by: null, override_reason: null, created_at: '' }
    decisions = [d]
    return { ...d, exit_code: 1, approved: {} }
  }
  if (path === '/v1/projects/p1/datasets/ds1/approve' && method === 'POST') { approved = true; return { id: 'ds1' } }
  // 관측(#96)
  if (path === '/v1/observability/panels' && method === 'GET') return { configured: true, panels: [{ id: 'request_rate', title: '요청률(경로별)', unit: 'rps' }], ranges: ['15m', '1h'], default_range: '1h' }
  if (path.startsWith('/v1/observability/panels/request_rate')) return { panel: 'request_rate', title: '요청률(경로별)', unit: 'rps', range: '1h', step: 30, series: [{ label: '/v1/projects', points: [[1000, '0.5'], [1030, '0.8']] }] }
  // 사람 검토 큐(#56) / 점수 척도(#55)
  if (path === '/v1/projects/p1/score-configs' && method === 'GET') return []
  if (path === '/v1/projects/p1/runs') return [{ id: 'run1', ref: 'head', model: 'm', prompt_id: 'p', status: 'succeeded', error: null, started_at: null, finished_at: null }]
  if (path === '/v1/projects/p1/queues' && method === 'GET') return queues
  if (path === '/v1/projects/p1/queues' && method === 'POST') {
    const q = { id: 'q1', name: '회귀 검토', description: null, score_config_ids: [], created_at: '', pending: 0, completed: 0 }
    queues = [q]; return q
  }
  if (path === '/v1/projects/p1/queues/q1/populate' && method === 'POST') {
    queueItems = [{ id: 'i1', queue_id: 'q1', run_id: 'run1', case_id: 'case-A', status: 'pending', priority: 0.9,
      locked_by: null, locked_at: null, in_progress: false, completed_by: null, completed_at: null, score: null, note: null }]
    queues = [{ ...queues[0], pending: 1 }]
    return { added: 1, skipped: 0 }
  }
  if (path === '/v1/projects/p1/queues/q1/items' && method === 'GET') return queueItems
  if (path === '/v1/projects/p1/queues/q1/items/i1/claim' && method === 'POST') {
    queueItems = [{ ...queueItems[0], locked_by: 'carol', in_progress: true }]
    return queueItems[0]
  }
  if (path === '/v1/projects/p1/queues/q1/items/i1/complete' && method === 'POST') {
    queueItems = [{ ...queueItems[0], status: 'completed', completed_by: 'carol', in_progress: false, locked_by: null, score: 1 }]
    queues = [{ ...queues[0], pending: 0, completed: 1 }]
    return queueItems[0]
  }
  throw new Error(`unmocked ${method} ${path}`)
}

beforeEach(() => {
  decisions = []; calls = []; approved = false; queues = []; queueItems = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = new URL(url, 'http://api.test')
    calls.push({ method: init.method ?? 'GET', url: u.pathname, auth: (init.headers as Record<string, string>)?.Authorization ?? null })
    // 세션 엔드포인트(/auth/*): 토큰이 있으면 ApiApp 이 호출하지 않지만, 토큰이 없는 테스트에선 authMe 가 호출된다.
    if (u.pathname === '/auth/me') return { ok: false, status: 401, json: async () => ({ detail: '인증 필요' }) }
    if (u.pathname === '/auth/logout') return { ok: true, status: 200, json: async () => ({ ok: true }) }
    try {
      return { ok: true, status: 200, json: async () => route(init.method ?? 'GET', u.pathname) }
    } catch {
      return { ok: false, status: 404, json: async () => ({ detail: '없음' }) }
    }
  }))
  setToken('tok-123456')
  vi.stubGlobal('prompt', vi.fn(() => '승인 근거 문서'))
})
afterEach(() => { vi.unstubAllGlobals(); setToken('') })

describe('ApiApp', () => {
  it('세션이 없으면 로그인 화면을 보여 주고, 토큰 입력 대신 API 키 탭 안내가 있다(#113)', async () => {
    setToken('')
    render(<ApiApp />)
    // authMe 가 401 → 로그인 화면. 아이디/비밀번호 폼이 보인다.
    expect(await screen.findByRole('button', { name: '로그인' })).toBeInTheDocument()
    // 로그인 화면에서 'API 토큰 로그인' 보조 경로는 제거됐다(사람은 아이디/비번, CI 토큰은 로그인 후 'API 키' 탭에서 발급).
    expect(screen.queryByText('API 토큰으로 로그인 (CI·자동화용)')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('API 토큰')).not.toBeInTheDocument()
    expect(screen.getByText(/API 키/)).toBeInTheDocument()   // 안내 문구
  })

  it('sends the bearer token and never calls upstream (gateway/trace) services directly', async () => {
    render(<ApiApp />)
    await waitFor(() => expect(screen.getByText('비교와 release 결정')).toBeInTheDocument())
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((c) => c.url.startsWith('/v1/') && c.auth === 'Bearer tok-123456')).toBe(true)
  })

  it('shows not_ready after computing a decision with unapproved data, then lets an approver approve the dataset', async () => {
    render(<ApiApp />)
    await waitFor(() => expect(screen.getByRole('button', { name: '결정 계산' })).toBeInTheDocument(), { timeout: 5000 })   // 프로젝트→비교→정책 요청이 이어져 부하 때는 1초를 넘긴다
    await userEvent.click(screen.getByRole('button', { name: '결정 계산' }))
    await waitFor(() => expect(document.querySelector('[data-decision="not_ready"]')).not.toBeNull())
    expect(screen.getByText('데이터셋 지문이 승인되지 않았다')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '예외 승인' })).not.toBeInTheDocument() // not_ready 는 예외 승인 대상이 아니다
    await goTo('승인')
    // nav 의 '승인' 항목과 본문의 승인 버튼(데이터셋·정책 각 1개)이 이름이 같으므로 본문(main)으로 스코프하고,
    // 첫 번째(데이터셋 승인)를 집는다.
    const mainEl = within(document.getElementById('main') as HTMLElement)
    await waitFor(() => expect(mainEl.getAllByRole('button', { name: '승인' }).length).toBeGreaterThan(0))
    await userEvent.click(mainEl.getAllByRole('button', { name: '승인' })[0])
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/datasets/ds1/approve'))).toBe(true))
  })

  it('renders the four decision values with distinct labels', async () => {
    const { DECISION_LABEL } = await import('./ApiApp')
    expect(Object.keys(DECISION_LABEL).sort()).toEqual(['fail', 'not_ready', 'pass', 'warn'])
    expect(new Set(Object.values(DECISION_LABEL)).size).toBe(4)
  })

  it('shows API errors to the user', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ detail: '인증이 필요하다' }) })))
    render(<ApiApp />)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('인증이 필요하다'))
  })

  it('관측 탭이 패널을 Prometheus 프록시에서 받아 그린다(#96)', async () => {
    render(<ApiApp />)
    await goTo('관측')
    expect(await screen.findByRole('heading', { name: '요청률(경로별)' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('img', { name: /최근 추이/ })).toBeInTheDocument())
    expect(calls.some((c) => c.url.startsWith('/v1/observability/panels/request_rate'))).toBe(true)
  })

  it('사람 검토 탭에서 큐를 만들고 실행 후보를 채운 뒤 케이스를 잡아 완료한다(#56)', async () => {
    render(<ApiApp />)
    await goTo('사람 검토')
    await userEvent.type(screen.getByLabelText('새 큐 이름'), '회귀 검토')
    await userEvent.click(screen.getByRole('button', { name: '큐 만들기' }))
    await waitFor(() => expect(screen.getByLabelText('검토 큐')).toHaveTextContent('회귀 검토'))
    await userEvent.selectOptions(screen.getByLabelText('검토 큐'), 'q1')
    await userEvent.selectOptions(await screen.findByLabelText('후보를 가져올 실행'), 'run1')
    await userEvent.click(screen.getByRole('button', { name: '채우기' }))
    await userEvent.click(await screen.findByRole('button', { name: '잡기(claim)' }))
    await userEvent.click(await screen.findByRole('button', { name: '맞음' }))
    await waitFor(() => expect(screen.getByText('완료')).toBeInTheDocument())
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/queues/q1/items/i1/complete'))).toBe(true)
  })
})

describe('빈 상태 안내(#20)', () => {
  it('API 키 탭이 토큰을 얻는 방법을 알려 준다(로그인 화면에서 이전됨, #113)', async () => {
    render(<ApiApp />)   // 상단 setToken('tok-123456') 로 인증된 상태
    await goTo('API 키')
    expect(await screen.findByRole('heading', { name: '토큰이 없나요?' })).toBeInTheDocument()
    expect(screen.getByText(/make_dev_tokens\.py/)).toBeInTheDocument()
    expect(screen.getByText(/try_it\.py/)).toBeInTheDocument()
  })

  it('로그인 화면이 ARG 소개와 흐름 그림을 함께 보여 준다(#102)', async () => {
    setToken('')
    render(<ApiApp />)
    expect(await screen.findByRole('heading', { name: 'ARG 란?' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /데이터 흐름/ })).toBeInTheDocument()
    expect(screen.getByText(/리뷰·승인 콘솔/)).toBeInTheDocument()                     // 웹에서 프로젝트를 만들지 않는다는 오해 해소
    expect(screen.getByRole('button', { name: '로그인' })).toBeInTheDocument()         // 안내가 로그인 폼을 가리지 않는다
  })

  it('프로젝트가 하나도 없으면 만드는 방법을 알려 주고 이 화면이 콘솔임을 밝힌다', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ ok: true, status: 200, json: async () => (url.endsWith('/v1/projects') ? [] : url.endsWith('/v1/keys') ? [] : {}) })))
    render(<ApiApp />)
    await waitFor(() => expect(screen.getByRole('heading', { name: '접근할 수 있는 프로젝트가 없습니다' })).toBeInTheDocument())
    expect(screen.getAllByText(/리뷰·승인 콘솔/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/POST \/v1\/projects/).length).toBeGreaterThan(0)
  })

  it('빈 프로젝트 상태에서 ARG 소개·흐름 그림과 데이터 유입 안내(CI·API·demo_seed)를 보여 준다(#102)', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ ok: true, status: 200, json: async () => (url.endsWith('/v1/projects') ? [] : url.endsWith('/v1/keys') ? [] : {}) })))
    render(<ApiApp />)
    await screen.findByRole('heading', { name: 'ARG 란?' })
    expect(screen.getByRole('img', { name: /데이터 흐름/ })).toBeInTheDocument()   // CI 평가 → API 업로드 → 웹 비교·승인 → PR 게이트
    expect(screen.getByRole('heading', { name: '데이터는 이렇게 들어옵니다' })).toBeInTheDocument()
    expect(screen.getByText(/arg\.yml/)).toBeInTheDocument()                        // CI 코멘트
    expect(screen.getByText(/scripts\/demo_seed\.py/)).toBeInTheDocument()          // 데모 시드 링크
    expect(screen.getAllByText(/POST \/v1\/projects\/\{slug\}\/runs/).length).toBeGreaterThan(0)  // API 업로드
  })

  it('API 오류일 때는 빈 상태 안내 대신 오류를 보여 준다', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ detail: '인증이 필요하다' }) })))
    render(<ApiApp />)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('인증이 필요하다'))
    expect(screen.queryByRole('heading', { name: '접근할 수 있는 프로젝트가 없습니다' })).not.toBeInTheDocument()
  })

  it('프로젝트는 있고 비교가 없으면 비교 탭이 만드는 방법을 알려 준다', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const path = new URL(url, 'http://api.test').pathname
      const body = path === '/v1/projects' ? [{ id: 'p', slug: 'p1', name: '프로젝트 1' }] : path === '/v1/projects/p1' ? { id: 'p', slug: 'p1', name: '프로젝트 1', my_role: 'viewer' } : []
      return { ok: true, status: 200, json: async () => body }
    }))
    render(<ApiApp />)
    await waitFor(() => expect(screen.getByText(/비교 기록이 없습니다/)).toBeInTheDocument())
    expect(screen.getByText(/POST \/v1\/projects\/\{slug\}\/comparisons/)).toBeInTheDocument()
  })

  it('데이터가 있으면 빈 상태 안내를 내지 않는다', async () => {
    render(<ApiApp />)                           // 기본 mock: 비교 1건, 데이터셋 1건 — 비교 탭은 데이터가 있어 안내가 없다
    await screen.findByLabelText('비교 선택')                                   // 비교 목록이 실제로 로드된 뒤에 확인한다
    expect(screen.queryByText(/비교 기록이 없습니다/)).not.toBeInTheDocument()
  })
})

describe('대시보드(#15)', () => {
  const decision = (id: string, d: string, extra: object = {}) => ({ id, comparison_id: 'c', decision: d, effective_decision: d, reasons: [], overridden_by: null, override_reason: null, created_at: '', ...extra })
  const stub = (decisions: unknown[], runs: unknown[]) => vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = new URL(url, 'http://api.test').pathname
    const body = path === '/v1/projects' ? [{ id: 'p', slug: 'p1', name: '프로젝트 1' }]
      : path === '/v1/projects/p1' ? { id: 'p', slug: 'p1', name: '프로젝트 1', my_role: 'viewer' }
      : path === '/v1/projects/p1/decisions' ? decisions : path === '/v1/projects/p1/runs' ? runs : []
    return { ok: true, status: 200, json: async () => body }
  }))

  it('결정·실행을 요약해 통과율·예외 승인·위반 규칙을 보여 준다', async () => {
    stub([
      decision('1', 'fail', { reasons: [{ rule: 'metric.correctness', enforced: true, message: 'x' }] }),
      decision('2', 'pass', { decision: 'fail', overridden_by: 'carol' }),
      decision('3', 'warn'),
      decision('4', 'not_ready', { reasons: [{ rule: 'approval.dataset', enforced: true }] }),
    ], [{ id: 'r1', ref: 'head', model: 'm', prompt_id: 'p', status: 'succeeded', error: null, started_at: null, finished_at: null }])
    render(<ApiApp />)
    await goTo('대시보드')
    await waitFor(() => expect(screen.getByTestId('pass-rate')).toHaveTextContent('50%'))       // (pass 1 + warn 1) / 4
    expect(screen.getByTestId('overridden')).toHaveTextContent('1건')
    expect(screen.getByText('metric.correctness')).toBeInTheDocument()
    expect(screen.getByText('approval.dataset')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /최근 결정 4건/ })).toBeInTheDocument()
    expect(screen.getByText(/서버 지표\(CPU·지연 등\)는 여기서 보여 주지 않습니다/)).toBeInTheDocument()   // 범위 밖임을 화면에 밝힌다
  })

  it('결정이 없으면 0% 가 아니라 — 와 안내를 보여 준다', async () => {
    stub([], [])
    render(<ApiApp />)
    await goTo('대시보드')
    await waitFor(() => expect(screen.getByTestId('pass-rate')).toHaveTextContent('—'))
    expect(screen.getByText('아직 결정이 없습니다', { selector: 'p' })).toBeInTheDocument()
    expect(screen.getByText(/강제된 위반이 없습니다/)).toBeInTheDocument()
  })

  it('API 오류를 알려 준다', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const path = new URL(url, 'http://api.test').pathname
      if (path === '/v1/projects') return { ok: true, status: 200, json: async () => [{ id: 'p', slug: 'p1', name: 'P' }] }
      if (path === '/v1/projects/p1/decisions') return { ok: false, status: 500, json: async () => ({ detail: '서버 오류' }) }
      return { ok: true, status: 200, json: async () => (path === '/v1/projects/p1' ? { id: 'p', slug: 'p1', name: 'P', my_role: 'viewer' } : []) }
    }))
    render(<ApiApp />)
    await goTo('대시보드')
    await waitFor(() => expect(screen.getAllByRole('alert').some((e) => /서버 오류/.test(e.textContent ?? ''))).toBe(true))
  })
})

describe('접근성·내비게이션(#31 첫 조각, #123 사이드바)', () => {
  it('viewer 에게는 감사 기록 탭이 없다', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const path = new URL(url, 'http://api.test').pathname
      if (path === '/v1/projects') return { ok: true, status: 200, json: async () => [{ id: 'p', slug: 'p1', name: 'P' }] }
      return { ok: true, status: 200, json: async () => (path === '/v1/projects/p1' ? { id: 'p', slug: 'p1', name: 'P', my_role: 'viewer' } : []) }
    }))
    render(<ApiApp />)
    const navNode = await navEl()
    await waitFor(() => expect(document.querySelector('.role-chip')?.textContent).toBe('viewer'))
    expect(within(navNode).queryByRole('button', { name: '감사 기록' })).toBeNull()
  })

  it.each([['platform', true], ['member', false]])('알림 탭은 플랫폼 관리자에게만 보인다(#323): role_source=%s', async (source, visible) => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const path = new URL(url, 'http://api.test').pathname
      if (path === '/v1/projects') return { ok: true, status: 200, json: async () => [{ id: 'p', slug: 'p1', name: 'P' }] }
      return { ok: true, status: 200, json: async () => (path === '/v1/projects/p1' ? { id: 'p', slug: 'p1', name: 'P', my_role: 'admin', role_source: source } : []) }
    }))
    render(<ApiApp />)
    const navNode = await navEl()
    await waitFor(() => expect(document.querySelector('.role-chip')?.textContent).toBe('admin'))
    expect(within(navNode).queryByRole('button', { name: '알림' }) !== null).toBe(visible)
  })

  it('사이드바가 nav 랜드마크 안의 항목 버튼으로 구성되고 현재 화면을 aria-current 로 표시한다', async () => {
    render(<ApiApp />)
    const navNode = await navEl()
    await waitFor(() => expect(document.querySelector('.role-chip')?.textContent).toBe('approver'))      // 역할을 받은 뒤에
    const items = await within(navNode).findAllByRole('button')
    expect(items.map((t) => t.textContent)).toEqual(['대시보드', '비교·결정', '실행', '정책', '승인', '사람 검토', '관측', '사용량', 'API 키', '감사 기록'])
    const current = items.find((t) => t.getAttribute('aria-current') === 'page')!
    expect(current).toHaveTextContent('비교·결정')                                 // 기본 화면은 기존 동작 그대로
    expect(navNode).toHaveAttribute('aria-label', '화면 구역')
  })

  it('위/아래 화살표·Home·End 로 항목을 옮기고 포커스가 따라간다(끝에서 순환)', async () => {
    render(<ApiApp />)
    const navNode = await navEl()
    await waitFor(() => expect(document.querySelector('.role-chip')?.textContent).toBe('approver'))
    const first = (await within(navNode).findAllByRole('button'))[0]
    first.focus()
    await userEvent.keyboard('{ArrowDown}')                                          // 대시보드 → 비교·결정
    const cur = () => within(navNode).getAllByRole('button').find((t) => t.getAttribute('aria-current') === 'page')!
    expect(cur()).toHaveTextContent('비교·결정')
    expect(within(navNode).getByRole('button', { name: '비교·결정' })).toHaveFocus()
    await userEvent.keyboard('{End}')
    expect(cur()).toHaveTextContent('감사 기록')                                     // approver 는 마지막에 감사 기록 탭이 있다
    await userEvent.keyboard('{ArrowDown}')                                          // 마지막 → 처음으로 순환
    expect(cur()).toHaveTextContent('대시보드')
    await userEvent.keyboard('{ArrowUp}')                                            // 처음 → 마지막
    expect(cur()).toHaveTextContent('감사 기록')
    await userEvent.keyboard('{Home}')
    expect(cur()).toHaveTextContent('대시보드')
  })

  it('본문으로 건너뛰기 링크가 main 을 가리킨다', async () => {
    render(<ApiApp />)
    const skip = await screen.findByRole('link', { name: '본문으로 건너뛰기' })
    expect(skip).toHaveAttribute('href', '#main')
    expect(document.getElementById('main')).not.toBeNull()
  })

  it('데이터를 기다리는 동안 탭마다 같은 로딩 문구를 보여 주고 오류일 때는 보이지 않는다', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const path = new URL(url, 'http://api.test').pathname
      if (path === '/v1/projects') return { ok: true, status: 200, json: async () => [{ id: 'p', slug: 'p1', name: 'P' }] }
      if (path === '/v1/projects/p1') return { ok: true, status: 200, json: async () => ({ id: 'p', slug: 'p1', name: 'P', my_role: 'viewer' }) }
      await gate                                                                      // 나머지는 풀어 줄 때까지 대기
      return { ok: true, status: 200, json: async () => [] }
    }))
    render(<ApiApp />)
    await goTo('실행')
    expect(await screen.findAllByRole('status')).not.toHaveLength(0)
    expect(screen.getAllByRole('status')[0]).toHaveTextContent('불러오는 중…')
    release()
    await waitFor(() => expect(screen.queryByText('불러오는 중…')).not.toBeInTheDocument())
  })
})

describe('화면 구성(2026-11-14 재설계)', () => {
  it('실행 탭: 새로고침 버튼은 제목 머리 안에 있고 본문 패널에는 없다', async () => {
    render(<ApiApp />)
    await goTo('실행')
    const btn = await screen.findByRole('button', { name: '새로고침' })
    expect(btn.closest('.page-head')).not.toBeNull()
    const inPanel = Array.from(document.querySelectorAll('.panel button')).filter((b) => b.textContent === '새로고침')
    expect(inPanel).toHaveLength(0)
  })

  it('탭마다 페이지 제목(h1)은 하나뿐이다', async () => {
    render(<ApiApp />)
    await goTo('대시보드')
    await screen.findByTestId('pass-rate')
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  })

  it('대시보드는 맨 위에 숫자 카드 4칸을 보여 주고 세로 밑줄 목록을 쓰지 않는다', async () => {
    render(<ApiApp />)
    await goTo('대시보드')
    await screen.findByTestId('pass-rate')
    expect(document.querySelectorAll('.kpi')).toHaveLength(4)
    for (const label of ['release 통과율', '예외 승인', '최근 실행', '차단된 결정']) expect(screen.getByText(label)).toBeInTheDocument()
    expect(document.querySelector('ul.plain')).toBeNull()
  })

  it('승인 탭은 데이터셋·정책을 카드로 나눠 보여 주고 세로 밑줄 목록을 쓰지 않는다', async () => {
    render(<ApiApp />)
    await goTo('승인')
    expect(await screen.findByRole('heading', { name: '데이터셋' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '정책 기준값' })).toBeInTheDocument()
    expect(document.querySelector('ul.plain')).toBeNull()
  })
})

describe('관찰 모드 배지(#348)', () => {
  it('observe 결정은 FAIL 옆에 "관찰, 차단 안 함" 배지를 붙이고, enforce 나 mode 없는 응답에는 붙이지 않는다', () => {
    const { container, unmount } = render(<DecisionBadge d="fail" mode="observe" />)
    expect(container.querySelector('[data-decision="fail"]')).toHaveTextContent('실패')
    expect(screen.getByText('관찰, 차단 안 함')).toBeInTheDocument()
    unmount()
    const enforced = render(<DecisionBadge d="fail" mode="enforce" />)
    expect(screen.queryByText('관찰, 차단 안 함')).toBeNull()
    enforced.unmount()
    render(<DecisionBadge d="fail" />)
    expect(screen.queryByText('관찰, 차단 안 함')).toBeNull()
  })

  it('observe 면 승인 대기 배지를 붙이지 않는다(병합을 막지 않으므로)', () => {
    render(<DecisionBadge d="warn" mode="observe" requiresApproval />)
    expect(screen.queryByText('승인 대기')).toBeNull()
    expect(screen.getByText('관찰, 차단 안 함')).toBeInTheDocument()
  })
})
