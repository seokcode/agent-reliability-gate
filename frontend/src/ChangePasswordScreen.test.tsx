import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ChangePasswordScreen from './ChangePasswordScreen'
import ApiApp from './ApiApp'
import { setToken } from './api'

// ApiApp 이 App 을 거쳐 PWA 모듈을 가져오므로 다른 화면 테스트와 같이 가짜로 바꾼다.
vi.mock('virtual:pwa-register/react', () => ({
  useRegisterSW: () => ({ needRefresh: [false, vi.fn()], offlineReady: [false, vi.fn()], updateServiceWorker: vi.fn() }),
}))

// 비밀번호 변경 화면(#313): 임시 비밀번호로 로그인하면 다른 화면 대신 이 화면만 열리고, 서버 사유가 그대로 보인다.
type Call = { method: string; path: string; body: unknown }
let calls: Call[]
let patchResult: { ok: boolean; status: number; json: unknown }
let meResult: { ok: boolean; status: number; json: unknown }

beforeEach(() => {
  calls = []
  patchResult = { ok: true, status: 200, json: { ok: true } }
  meResult = { ok: true, status: 200, json: { subject: 'admin', email: 'admin', platform_admin: true, must_change_password: true } }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = new URL(url, 'http://api.test')
    calls.push({ method: init.method ?? 'GET', path: u.pathname, body: init.body ? JSON.parse(String(init.body)) : undefined })
    if (u.pathname === '/auth/me') return { ok: meResult.ok, status: meResult.status, json: async () => meResult.json }
    if (u.pathname === '/auth/password') return { ok: patchResult.ok, status: patchResult.status, json: async () => patchResult.json }
    if (u.pathname === '/auth/logout') return { ok: true, status: 200, json: async () => ({ ok: true }) }
    return { ok: true, status: 200, json: async () => [] }
  }))
  setToken('')
})
afterEach(() => { vi.unstubAllGlobals(); setToken('') })

describe('ChangePasswordScreen', () => {
  it('새 비밀번호가 짧거나 서로 다르면 제출할 수 없고 이유를 보여 준다', async () => {
    const user = userEvent.setup()
    render(<ChangePasswordScreen onDone={() => {}} onLogout={() => {}} />)
    const submit = screen.getByRole('button', { name: '비밀번호 변경' })
    expect(submit).toBeDisabled()
    await user.type(screen.getByLabelText(/현재\(임시\) 비밀번호/), 'temporary-pass-1')
    await user.type(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/), 'short')
    expect(screen.getByText('8자 이상이어야 합니다.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/))
    await user.type(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/), 'brand-new-pass-2')
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'brand-new-pass-X')
    expect(screen.getByText('새 비밀번호가 서로 다릅니다.')).toBeInTheDocument()
    expect(submit).toBeDisabled()
    expect(calls.some((c) => c.path === '/auth/password')).toBe(false)
  })

  it('현재 비밀번호와 같은 새 비밀번호는 제출할 수 없다', async () => {
    const user = userEvent.setup()
    render(<ChangePasswordScreen onDone={() => {}} onLogout={() => {}} />)
    await user.type(screen.getByLabelText(/현재\(임시\) 비밀번호/), 'same-password-1')
    await user.type(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/), 'same-password-1')
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'same-password-1')
    expect(screen.getByRole('button', { name: '비밀번호 변경' })).toBeDisabled()
  })

  it('성공하면 PATCH /auth/password 로 현재·새 비밀번호를 보내고 onDone 을 부른다', async () => {
    const user = userEvent.setup()
    const onDone = vi.fn()
    render(<ChangePasswordScreen onDone={onDone} onLogout={() => {}} />)
    await user.type(screen.getByLabelText(/현재\(임시\) 비밀번호/), 'temporary-pass-1')
    await user.type(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/), 'brand-new-pass-2')
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'brand-new-pass-2')
    await user.click(screen.getByRole('button', { name: '비밀번호 변경' }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    const sent = calls.find((c) => c.path === '/auth/password')
    expect(sent?.method).toBe('PATCH')
    expect(sent?.body).toEqual({ current_password: 'temporary-pass-1', new_password: 'brand-new-pass-2' })
  })

  it('서버가 거부하면 사유를 보여 주고 onDone 을 부르지 않는다', async () => {
    patchResult = { ok: false, status: 403, json: { detail: '현재 비밀번호가 올바르지 않다' } }
    const user = userEvent.setup()
    const onDone = vi.fn()
    render(<ChangePasswordScreen onDone={onDone} onLogout={() => {}} />)
    await user.type(screen.getByLabelText(/현재\(임시\) 비밀번호/), 'wrong-current')
    await user.type(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/), 'brand-new-pass-2')
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'brand-new-pass-2')
    await user.click(screen.getByRole('button', { name: '비밀번호 변경' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('현재 비밀번호가 올바르지 않다')
    expect(onDone).not.toHaveBeenCalled()
  })

  it('로그아웃 버튼이 있다', async () => {
    const user = userEvent.setup()
    const onLogout = vi.fn()
    render(<ChangePasswordScreen onDone={() => {}} onLogout={onLogout} />)
    await user.click(screen.getByRole('button', { name: '로그아웃' }))
    expect(onLogout).toHaveBeenCalled()
  })
})

describe('ApiApp 변경 필수 상태', () => {
  it('세션의 must_change_password 가 true 이면 앱 대신 비밀번호 변경 화면만 열린다', async () => {
    render(<ApiApp />)
    expect(await screen.findByRole('heading', { name: '비밀번호를 변경하세요' })).toBeInTheDocument()
    expect(screen.queryByText('프로젝트')).not.toBeInTheDocument()
    expect(calls.some((c) => c.path.startsWith('/v1/'))).toBe(false)      // 변경 전에는 API 도 부르지 않는다
  })

  it('변경이 끝나면 앱으로 들어간다', async () => {
    const user = userEvent.setup()
    render(<ApiApp />)
    await screen.findByRole('heading', { name: '비밀번호를 변경하세요' })
    await user.type(screen.getByLabelText(/현재\(임시\) 비밀번호/), 'temporary-pass-1')
    await user.type(screen.getByLabelText(/새 비밀번호 \(최소 8자\)/), 'brand-new-pass-2')
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'brand-new-pass-2')
    await user.click(screen.getByRole('button', { name: '비밀번호 변경' }))
    await waitFor(() => expect(screen.queryByRole('heading', { name: '비밀번호를 변경하세요' })).not.toBeInTheDocument())
    await waitFor(() => expect(calls.some((c) => c.path === '/v1/projects')).toBe(true))
  })

  it('must_change_password 가 없는 세션은 변경 화면 없이 앱이 열린다', async () => {
    meResult = { ok: true, status: 200, json: { subject: 'alice', email: 'alice@x.io', platform_admin: false } }
    render(<ApiApp />)
    await waitFor(() => expect(calls.some((c) => c.path === '/v1/projects')).toBe(true))
    expect(screen.queryByRole('heading', { name: '비밀번호를 변경하세요' })).not.toBeInTheDocument()
  })
})
