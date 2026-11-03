import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ApiKeysScreen from './ApiKeysScreen'
import { api } from './api'

// ApiKeysScreen -> ApiApp -> App 이 PWA 가상 모듈을 가져온다. 다른 시험처럼 막아 두지 않으면 Windows 에서 파일 전체가 실패한다(#162).
vi.mock('virtual:pwa-register/react', () => ({
  useRegisterSW: () => ({ needRefresh: [false, vi.fn()], offlineReady: [false, vi.fn()], updateServiceWorker: vi.fn() }),
}))

const KEY = (over = {}) => ({
  id: 'k1', subject: 'alice', masked: 'arg_…abcd', scope: 'project', created_by: 'alice',
  created_at: '2026-10-25T00:00:00Z', last_used_at: null, expires_at: null, revoked_at: null, active: true, ...over,
})

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'listKeys').mockResolvedValue([KEY()])
  vi.spyOn(api, 'createKey').mockResolvedValue({ ...KEY({ id: 'k2', masked: 'arg_…wxyz' }), token: 'arg_0123456789abcdef', warning: '한 번만' })
  vi.spyOn(api, 'revokeKey').mockResolvedValue(KEY({ revoked_at: '2026-10-26T00:00:00Z', active: false }))
})
afterEach(() => vi.restoreAllMocks())

describe('ApiKeysScreen', () => {
  it('마스킹된 키만 목록에 보이고 전체 토큰은 안 보인다', async () => {
    render(<ApiKeysScreen />)
    expect(await screen.findByText('arg_…abcd')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('arg_0123456789abcdef')
    expect(screen.getByText('사용 기록 없음')).toBeInTheDocument()
    expect(screen.getByText('만료 없음')).toBeInTheDocument()
  })

  it('키를 생성하면 전체 토큰을 1회 보여 주고, 닫으면 사라진다', async () => {
    render(<ApiKeysScreen />)
    await screen.findByText('arg_…abcd')
    await userEvent.type(screen.getByLabelText(/이름/), 'ci-key')
    await userEvent.click(screen.getByRole('button', { name: '키 생성' }))
    // 전체 토큰 1회 표시
    expect(await screen.findByText('arg_0123456789abcdef')).toBeInTheDocument()
    expect(api.createKey).toHaveBeenCalledWith({ name: 'ci-key', expires_in_days: undefined })
    // 닫으면 토큰이 DOM 에서 사라진다(어디에도 보관 안 함)
    await userEvent.click(screen.getByRole('button', { name: '닫기(완료)' }))
    await waitFor(() => expect(screen.queryByText('arg_0123456789abcdef')).not.toBeInTheDocument())
  })

  it('만료일을 입력하면 expires_in_days 로 전달된다', async () => {
    render(<ApiKeysScreen />)
    await screen.findByText('arg_…abcd')
    await userEvent.type(screen.getByLabelText(/이름/), 'exp')
    await userEvent.type(screen.getByLabelText(/만료/), '30')
    await userEvent.click(screen.getByRole('button', { name: '키 생성' }))
    await screen.findByText('arg_0123456789abcdef')
    expect(api.createKey).toHaveBeenCalledWith({ name: 'exp', expires_in_days: 30 })
  })

  it('폐기는 확인을 거쳐 revokeKey 를 호출하고 목록을 갱신한다', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<ApiKeysScreen />)
    await screen.findByText('arg_…abcd')
    const row = screen.getByText('arg_…abcd').closest('tr')!
    await userEvent.click(within(row).getByRole('button', { name: '폐기: arg_…abcd' }))
    expect(window.confirm).toHaveBeenCalled()
    await waitFor(() => expect(api.revokeKey).toHaveBeenCalledWith('k1'))
    expect(api.listKeys).toHaveBeenCalledTimes(2)   // 초기 + 폐기 후 갱신
  })

  it('확인을 취소하면 폐기하지 않는다', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<ApiKeysScreen />)
    await screen.findByText('arg_…abcd')
    const row = screen.getByText('arg_…abcd').closest('tr')!
    await userEvent.click(within(row).getByRole('button', { name: '폐기: arg_…abcd' }))
    expect(api.revokeKey).not.toHaveBeenCalled()
  })
})
