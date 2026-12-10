import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LlmScreen from './LlmScreen'
import ApiApp from './ApiApp'
import { ApiError, api, setToken, type LlmProviderRow, type LlmRoles } from './api'

vi.mock('virtual:pwa-register/react', () => ({
  useRegisterSW: () => ({ needRefresh: [false, vi.fn()], offlineReady: [false, vi.fn()], updateServiceWorker: vi.fn() }),
}))

const SECRET = 'sk-very-secret-key-0001'
const NOTICE = '이 제공사를 켜면 평가 프롬프트와 응답이 해당 제공사로 전송됩니다.'
const PROVIDER = (over: Partial<LlmProviderRow> = {}): LlmProviderRow => ({
  id: 'p1', name: 'openai-main', kind: 'openai', base_url: 'https://api.openai.com', enabled: false, key_set: true,
  key_fingerprint: 'fp-ab12', allow_patterns: [], deny_patterns: [], models: [], last_test_status: null, last_test_error: null,
  last_test_at: null, external_transfer_notice: NOTICE, ...over,
})
const KINDS = [
  { kind: 'openai', label: 'OpenAI', default_base_url: 'https://api.openai.com', base_url_required: false },
  { kind: 'openai_compatible', label: 'OpenAI 호환(자체 서버)', default_base_url: null, base_url_required: true },
]
const model = (model_id: string, provider = 'openai-main', provider_id = 'p1') => ({ model_id, provider, provider_id, kind: 'openai' })
const NO_ROLES: LlmRoles = { main_judge: null, cross_judge: null, default_agent: null }

function mockApi() {
  vi.spyOn(api, 'llmKinds').mockResolvedValue(KINDS)
  vi.spyOn(api, 'llmProviders').mockResolvedValue([PROVIDER()])
  vi.spyOn(api, 'llmModels').mockResolvedValue([
    model('gpt-6-luna'), model('solar-mini4', 'upstage', 'p2'), model('solar-pro4', 'upstage', 'p2'),
  ])
  vi.spyOn(api, 'llmRoles').mockResolvedValue(NO_ROLES)
  vi.spyOn(api, 'createLlmProvider').mockResolvedValue(PROVIDER({ id: 'p9', name: 'gw' }))
  vi.spyOn(api, 'updateLlmProvider').mockResolvedValue(PROVIDER({ enabled: true }))
  vi.spyOn(api, 'deleteLlmProvider').mockResolvedValue({ deleted: true, cleared_roles: ['cross_judge'] })
  vi.spyOn(api, 'testLlmProvider').mockResolvedValue({ ok: true, status: 200, models: ['gpt-6-luna', 'gpt-6-mini'], error: null })
  vi.spyOn(api, 'setLlmRole').mockResolvedValue({ role: 'cross_judge', model_id: 'gpt-6-luna', provider: 'openai-main', warnings: [] })
  vi.spyOn(api, 'clearLlmRole').mockResolvedValue({ cleared: true })
}

const row = async () => (await screen.findByRole('button', { name: '연결 테스트: openai-main' })).closest('li')!

describe('LlmScreen', () => {
  beforeEach(() => { vi.restoreAllMocks(); mockApi() })
  afterEach(() => vi.restoreAllMocks())

  it('제공사 목록은 키를 마스킹과 지문으로만 보여 준다', async () => {
    render(<LlmScreen />)
    const li = await row()
    expect(within(li).getByText(/••••••••/)).toHaveTextContent('fp-ab12')
    expect(within(li).getByText('꺼짐')).toBeInTheDocument()
    expect(within(li).getByText(/https:\/\/api\.openai\.com/)).toBeInTheDocument()
  })

  it('추가하면 꺼진 상태로 저장하고 입력한 키를 화면에 남기지 않는다', async () => {
    render(<LlmScreen />)
    await row()
    await userEvent.selectOptions(screen.getByLabelText('제공사 종류'), 'openai_compatible')
    await userEvent.type(screen.getByLabelText('이름'), 'gw')
    expect(screen.getByLabelText('Base URL')).toBeRequired()
    await userEvent.type(screen.getByLabelText('Base URL'), 'https://gw.example.com')
    const key = screen.getByLabelText('API 키')
    expect(key).toHaveAttribute('type', 'password')
    await userEvent.type(screen.getByLabelText(/허용 패턴/), 'gpt-*, o3*')
    await userEvent.type(key, `${SECRET}{Enter}`)            // 키보드만으로 제출
    await waitFor(() => expect(api.createLlmProvider).toHaveBeenCalledWith({
      kind: 'openai_compatible', name: 'gw', base_url: 'https://gw.example.com', api_key: SECRET, enabled: false,
      allow_patterns: ['gpt-*', 'o3*'], deny_patterns: [],
    }))
    await waitFor(() => expect(key).toHaveValue(''))
    expect(document.body.innerHTML).not.toContain(SECRET)
    expect(api.llmProviders).toHaveBeenCalledTimes(2)
  })

  it('서버가 거부한 사유(SSRF 등)를 그대로 한국어로 알린다', async () => {
    vi.spyOn(api, 'createLlmProvider').mockRejectedValue(new ApiError(422, 'base URL 을 쓸 수 없다: https 만 허용한다'))
    render(<LlmScreen />)
    await row()
    await userEvent.type(screen.getByLabelText('이름'), 'bad')
    await userEvent.type(screen.getByLabelText('API 키'), 'k')
    await userEvent.click(screen.getByRole('button', { name: '제공사 추가' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('https 만 허용한다')
  })

  it('연결 테스트 성공 결과를 보여 주고 모델 목록을 다시 읽는다', async () => {
    render(<LlmScreen />)
    const li = await row()
    await userEvent.click(within(li).getByRole('button', { name: '연결 테스트: openai-main' }))
    expect(await within(li).findByRole('status')).toHaveTextContent('연결 성공 · 모델 2개')
    expect(api.testLlmProvider).toHaveBeenCalledWith('p1')
    await waitFor(() => expect(api.llmModels).toHaveBeenCalledTimes(2))
  })

  it('연결 테스트 실패 사유를 보여 준다', async () => {
    vi.spyOn(api, 'testLlmProvider').mockResolvedValue({ ok: false, status: null, models: [], error: '인증이 거부됐다(HTTP 401): 키를 확인한다' })
    render(<LlmScreen />)
    const li = await row()
    await userEvent.click(within(li).getByRole('button', { name: '연결 테스트: openai-main' }))
    expect(await within(li).findByRole('alert')).toHaveTextContent('연결 실패: 인증이 거부됐다(HTTP 401)')
  })

  it('켜기 전에 외부 전송을 확인받고, 취소하면 켜지 않는다', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<LlmScreen />)
    await row()
    await userEvent.click(screen.getByRole('button', { name: '켜기: openai-main' }))
    expect(confirm.mock.calls[0][0]).toContain(NOTICE)
    expect(api.updateLlmProvider).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await userEvent.click(screen.getByRole('button', { name: '켜기: openai-main' }))
    await waitFor(() => expect(api.updateLlmProvider).toHaveBeenCalledWith('p1', { enabled: true }))
  })

  it('끄기는 확인 없이 바로 반영한다', async () => {
    vi.spyOn(api, 'llmProviders').mockResolvedValue([PROVIDER({ enabled: true })])
    const confirm = vi.spyOn(window, 'confirm')
    render(<LlmScreen />)
    await row()
    await userEvent.click(screen.getByRole('button', { name: '끄기: openai-main' }))
    await waitFor(() => expect(api.updateLlmProvider).toHaveBeenCalledWith('p1', { enabled: false }))
    expect(confirm).not.toHaveBeenCalled()
  })

  it('키 교체는 빈 입력칸에서 시작하고 저장하면 입력칸이 사라진다', async () => {
    render(<LlmScreen />)
    await row()
    await userEvent.click(screen.getByRole('button', { name: '키 교체: openai-main' }))
    const input = screen.getByLabelText('openai-main 새 API 키')
    expect(input).toHaveValue('')
    expect(input).toHaveAttribute('type', 'password')
    await userEvent.type(input, `${SECRET}{Enter}`)
    await waitFor(() => expect(api.updateLlmProvider).toHaveBeenCalledWith('p1', { api_key: SECRET }))
    await waitFor(() => expect(screen.queryByLabelText('openai-main 새 API 키')).not.toBeInTheDocument())
    expect(document.body.innerHTML).not.toContain(SECRET)
  })

  it('삭제는 확인을 거치고 해제된 용도를 알려 준다', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<LlmScreen />)
    await row()
    await userEvent.click(screen.getByRole('button', { name: '삭제: openai-main' }))
    await waitFor(() => expect(api.deleteLlmProvider).toHaveBeenCalledWith('p1'))
    expect(await screen.findByText(/용도 지정이 해제되었습니다: 교차 판정/)).toBeInTheDocument()
  })

  it('켜진 제공사의 모델 목록을 보여 준다', async () => {
    render(<LlmScreen />)
    const table = await screen.findByRole('table', { name: '사용 가능한 모델' })
    expect(within(table).getByText('gpt-6-luna')).toBeInTheDocument()
    expect(within(table).getAllByText('upstage')).toHaveLength(2)
  })

  it('교차 판정이 메인과 같은 계열이면 저장 전에 경고하고, 다른 계열이면 경고가 없다', async () => {
    vi.spyOn(api, 'llmRoles').mockResolvedValue({ ...NO_ROLES, main_judge: { model_id: 'solar-pro4', provider: 'upstage', updated_by: 'root' } })
    render(<LlmScreen />)
    const cross = await screen.findByLabelText('교차 판정 모델')
    await userEvent.selectOptions(cross, 'solar-mini4')
    expect(screen.getByText(/같은 계열/)).toBeInTheDocument()
    await userEvent.selectOptions(cross, 'gpt-6-luna')
    expect(screen.queryByText(/같은 계열/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '저장: 교차 판정 모델' }))
    await waitFor(() => expect(api.setLlmRole).toHaveBeenCalledWith('cross_judge', 'gpt-6-luna'))
  })

  it('이름으로 계열을 알 수 없어도 같은 제공사 연결이면 경고한다', async () => {
    vi.spyOn(api, 'llmModels').mockResolvedValue([model('alias-a', 'gw', 'p3'), model('alias-b', 'gw', 'p3')])
    vi.spyOn(api, 'llmRoles').mockResolvedValue({ ...NO_ROLES, main_judge: { model_id: 'alias-a', provider: 'gw', updated_by: 'root' } })
    render(<LlmScreen />)
    await userEvent.selectOptions(await screen.findByLabelText('교차 판정 모델'), 'alias-b')
    expect(screen.getByText(/같은 제공사 연결/)).toBeInTheDocument()
  })

  it("'지정 안 함'을 저장하면 용도 지정을 해제한다", async () => {
    vi.spyOn(api, 'llmRoles').mockResolvedValue({ ...NO_ROLES, cross_judge: { model_id: 'gpt-6-luna', provider: 'openai-main', updated_by: 'root' } })
    render(<LlmScreen />)
    const cross = await screen.findByLabelText('교차 판정 모델')
    await waitFor(() => expect(cross).toHaveValue('gpt-6-luna'))
    await userEvent.selectOptions(cross, '')
    await userEvent.click(screen.getByRole('button', { name: '저장: 교차 판정 모델' }))
    await waitFor(() => expect(api.clearLlmRole).toHaveBeenCalledWith('cross_judge'))
  })

  it('403 이면 설정 화면을 열지 않고 안내만 보여 준다', async () => {
    vi.spyOn(api, 'llmProviders').mockRejectedValue(new ApiError(403, '플랫폼 관리자만 사용할 수 있다'))
    render(<LlmScreen />)
    expect(await screen.findByRole('alert')).toHaveTextContent('플랫폼 관리자만')
    expect(screen.queryByLabelText('API 키')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('교차 판정 모델')).not.toBeInTheDocument()
  })
})

describe('모델 설정 API 호출', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('본문 없는 쓰기 요청도 JSON Content-Type 을 보낸다(쿠키 세션의 CSRF 검사)', async () => {
    const fetchMock = vi.fn(async (_url: string, _init: RequestInit) => ({ ok: true, status: 200, json: async () => ({}) }))
    vi.stubGlobal('fetch', fetchMock)
    await api.testLlmProvider('p1')
    await api.deleteLlmProvider('p1')
    await api.clearLlmRole('cross_judge')
    expect(fetchMock.mock.calls.map(([u, i]) => [i.method, u, (i.headers as Record<string, string>)['Content-Type']])).toEqual([
      ['POST', '/v1/llm/providers/p1/test', 'application/json'],
      ['DELETE', '/v1/llm/providers/p1', 'application/json'],
      ['DELETE', '/v1/llm/roles/cross_judge', 'application/json'],
    ])
  })
})

describe('ApiApp 의 모델 설정 메뉴', () => {
  let paths: string[] = []
  // 서버는 /v1/llm/* 를 플랫폼 관리자에게만 열어 준다(그 외 403).
  const stub = (platformAdmin: boolean, projects: unknown[]) => vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = new URL(url, 'http://api.test').pathname
    paths.push(path)
    if (path.startsWith('/v1/llm/') && !platformAdmin) return { ok: false, status: 403, json: async () => ({ detail: '플랫폼 관리자만 사용할 수 있다' }) }
    let body: unknown = []
    if (path === '/v1/projects') body = projects
    else if (path === '/v1/projects/demo') body = { id: '1', slug: 'demo', name: 'Demo', my_role: 'admin' }
    else if (path === '/v1/llm/roles') body = NO_ROLES
    return { ok: true, status: 200, json: async () => body }
  }))
  const DEMO = [{ id: '1', slug: 'demo', name: 'Demo' }]

  beforeEach(() => { paths = []; setToken('tok-123456') })
  afterEach(() => { vi.unstubAllGlobals(); setToken('') })

  it('플랫폼 관리자에게는 메뉴가 보이고 열 수 있다', async () => {
    stub(true, DEMO)
    render(<ApiApp />)
    await userEvent.click(await screen.findByRole('button', { name: '모델 설정' }))
    expect(await screen.findByRole('heading', { name: '모델·제공사 설정' })).toBeInTheDocument()
  })

  it('일반 사용자에게는 프로젝트 admin 이어도 메뉴가 없다', async () => {
    stub(false, DEMO)
    render(<ApiApp />)
    await screen.findByRole('button', { name: '감사 기록' })
    await waitFor(() => expect(paths).toContain('/v1/llm/kinds'))
    expect(screen.queryByRole('button', { name: '모델 설정' })).not.toBeInTheDocument()
  })

  it('프로젝트가 없는 새 설치에서도 관리자는 설정할 수 있다', async () => {
    stub(true, [])
    render(<ApiApp />)
    expect(await screen.findByText('모델·제공사 설정 (플랫폼 관리자)')).toBeInTheDocument()
  })
})
