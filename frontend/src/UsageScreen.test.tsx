import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import UsageScreen from './UsageScreen'
import { api } from './api'
import type { UsageResponse } from './api'

const RESP = (over: Partial<UsageResponse> = {}): UsageResponse => ({
  group_by: ['team', 'agent'], runs_considered: 3, skipped_runs: 0, limit: 500, note: '',
  groups: [
    { key: { team: 'platform', agent: 'triage' }, runs: 2, calls: 144, tokens: 3000, cost_usd: 1.0, cost_status: 'measured', cost_unknown_runs: 0 },
    { key: { team: 'search', agent: 'ranker' }, runs: 1, calls: 72, tokens: 500, cost_usd: null, cost_status: 'unknown', cost_unknown_runs: 1 },
  ],
  ...over,
})

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'usage').mockResolvedValue(RESP())
})
afterEach(() => vi.restoreAllMocks())

describe('UsageScreen', () => {
  it('팀·에이전트별 토큰과 비용을 보여 주고, 가격을 모르는 비용은 0원이 아니라 "모름"으로 보인다', async () => {
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByText('platform')).toBeInTheDocument()
    expect(screen.getByText('3,000')).toBeInTheDocument()
    expect(screen.getByText('$1.000000')).toBeInTheDocument()
    expect(screen.getByText('모름')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('$0.000000')
    expect(screen.getByText(/가격이 등록되지 않은 모델의 실행이 섞여/)).toBeInTheDocument()
  })

  it('합계 숫자 카드를 보여 준다(토큰 합, 가격 미등록이면 비용은 하한)', async () => {
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByText('3,500 tok')).toBeInTheDocument()
    expect(screen.getByText('≥ $1.00')).toBeInTheDocument()
  })

  it('토큰을 에이전트와 판정(메인+교차)으로 나눠 보여 준다', async () => {
    vi.spyOn(api, 'usage').mockResolvedValue(RESP({ groups: [{ key: { team: 'x', agent: 'y' }, runs: 1, calls: 72, tokens: 1500, agent_tokens: 500, judge_tokens: 1000, cost_usd: null, cost_status: 'unknown', cost_unknown_runs: 1 }] }))
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByText('에이전트 500 · 판정 1,000')).toBeInTheDocument()
  })

  it('판정 토큰을 모르면 에이전트 토큰은 보이고 판정은 모름으로 보인다', async () => {
    vi.spyOn(api, 'usage').mockResolvedValue(RESP({ groups: [{ key: { team: 'x', agent: 'y' }, runs: 1, calls: 72, tokens: null, agent_tokens: 500, judge_tokens: null, cost_usd: null, cost_status: 'unknown', cost_unknown_runs: 1 }] }))
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByText('에이전트 500 · 판정 모름')).toBeInTheDocument()
  })

  it('일부만 아는 비용은 하한으로 표시한다', async () => {
    vi.spyOn(api, 'usage').mockResolvedValue(RESP({ groups: [{ key: { team: 'x', agent: 'y' }, runs: 2, calls: 10, tokens: 10, cost_usd: 0.5, cost_status: 'partial', cost_unknown_runs: 1 }] }))
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByText(/\$0\.500000 \(하한\)/)).toBeInTheDocument()
  })

  it('묶는 기준을 바꾸면 그 기준으로 다시 요청한다', async () => {
    render(<UsageScreen slug="p1" />)
    await screen.findByText('platform')
    expect(api.usage).toHaveBeenCalledWith('p1', 'team,agent')
    await userEvent.selectOptions(screen.getByLabelText('묶는 기준'), 'model')
    await waitFor(() => expect(api.usage).toHaveBeenCalledWith('p1', 'model'))
  })

  it('집계할 실행이 없으면 태그 사용법을 안내한다', async () => {
    vi.spyOn(api, 'usage').mockResolvedValue(RESP({ groups: [], runs_considered: 0 }))
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByText(/집계할 성공한 실행이 없습니다/)).toBeInTheDocument()
  })

  it('요청이 실패하면 오류를 알린다', async () => {
    vi.spyOn(api, 'usage').mockRejectedValue(new Error('HTTP 403'))
    render(<UsageScreen slug="p1" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 403')
  })
})
