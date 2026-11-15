import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { NewComparisonForm, NewRunForm } from './RunForms'
import AuditScreen from './AuditScreen'
import { api } from './api'
import type { AuditRow, DatasetRow, RunRow } from './api'

const DS: DatasetRow[] = [{ id: 'd1', name: 'ci', version: 'v1', digest: 'abcd', n_cases: 24, approved: false, approved_by: null }]
const run = (id: string, over: Partial<RunRow> = {}): RunRow => ({ id, ref: 'head', model: 'm', prompt_id: 'p', status: 'succeeded', error: null, started_at: null, finished_at: null, ...over })

beforeEach(() => vi.restoreAllMocks())
afterEach(() => vi.restoreAllMocks())

describe('NewRunForm', () => {
  it('기본은 클러스터 실행을 요청한다', async () => {
    vi.spyOn(api, 'datasets').mockResolvedValue(DS)
    const create = vi.spyOn(api, 'createRun').mockResolvedValue({ ...run('r1', { status: 'running' }), warnings: [] })
    const done = vi.fn()
    render(<NewRunForm slug="p1" onDone={done} />)
    await screen.findByRole('option', { name: /ci@v1 \(24건\) · 미승인/ })
    await userEvent.type(screen.getByLabelText('모델'), 'solar-mini4')
    await userEvent.type(screen.getByLabelText('프롬프트'), 'ci_full')
    await userEvent.click(screen.getByRole('button', { name: '실행 요청' }))
    await waitFor(() => expect(done).toHaveBeenCalled())
    expect(create).toHaveBeenCalledWith('p1', expect.objectContaining({ dataset_id: 'd1', model: 'solar-mini4', prompt_id: 'ci_full', repeats: 3, execute: true, judge: null }))
  })

  it('CI 결과 업로드용 예약은 execute=false 로 보내고 업로드 주소를 알려 준다', async () => {
    vi.spyOn(api, 'datasets').mockResolvedValue(DS)
    const create = vi.spyOn(api, 'createRun').mockResolvedValue({ ...run('r9', { status: 'running', executor: 'ci' }), warnings: [] })
    render(<NewRunForm slug="p1" onDone={() => {}} />)
    await screen.findByRole('option', { name: /ci@v1/ })
    await userEvent.type(screen.getByLabelText('모델'), 'm')
    await userEvent.type(screen.getByLabelText('프롬프트'), 'p')
    await userEvent.click(screen.getByLabelText(/CI 결과 업로드용으로 예약/))
    await userEvent.click(screen.getByRole('button', { name: '예약' }))
    expect(await screen.findByText(/runs\/r9\/result/)).toBeInTheDocument()
    expect(create.mock.calls[0][1].execute).toBe(false)
  })

  it('데이터셋이 없으면 폼 대신 안내를 보인다', async () => {
    vi.spyOn(api, 'datasets').mockResolvedValue([])
    render(<NewRunForm slug="p1" onDone={() => {}} />)
    expect(await screen.findByText(/데이터셋이 없어 실행을 만들 수 없습니다/)).toBeInTheDocument()
  })
})

describe('NewComparisonForm', () => {
  it('성공한 실행만 고를 수 있고 같은 실행끼리는 만들 수 없다', async () => {
    vi.spyOn(api, 'runs').mockResolvedValue([run('a', { ref: 'base' }), run('b'), run('c', { status: 'failed' })])
    const create = vi.spyOn(api, 'createComparison').mockResolvedValue({ id: 'cmp1', base_run_id: 'a', head_run_id: 'b', created_at: '', comparable: true })
    const done = vi.fn()
    render(<NewComparisonForm slug="p1" onDone={done} />)
    const baseSel = await screen.findByLabelText('base 실행')
    expect(screen.getAllByRole('option').filter((o) => o.textContent?.includes('failed')).length).toBe(0)
    await userEvent.selectOptions(baseSel, 'a')
    await userEvent.selectOptions(screen.getByLabelText('head 실행'), 'a')
    expect(screen.getByRole('button', { name: '비교 만들기' })).toBeDisabled()
    await userEvent.selectOptions(screen.getByLabelText('head 실행'), 'b')
    await userEvent.click(screen.getByRole('button', { name: '비교 만들기' }))
    await waitFor(() => expect(done).toHaveBeenCalledWith('cmp1'))
    expect(create).toHaveBeenCalledWith('p1', 'a', 'b')
  })
})

describe('AuditScreen', () => {
  const ROWS: AuditRow[] = [
    { id: '1', at: '2026-11-15T09:00:00Z', actor: 'carol', action: 'decision.override', target_type: 'decision', target_id: 'd123456789', detail: { reason: '긴급 배포 승인' } },
    { id: '2', at: '2026-11-15T08:00:00Z', actor: 'system', action: 'run.reconcile_failed', target_type: 'run', target_id: 'r1', detail: { executor_status: 'failed' } },
  ]
  it('누가 무엇을 했는지 보여 주고 거를 수 있다', async () => {
    vi.spyOn(api, 'audit').mockResolvedValue(ROWS)
    render(<AuditScreen slug="p1" />)
    expect(await screen.findByText('decision.override')).toBeInTheDocument()
    expect(screen.getByText(/reason=긴급 배포 승인/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('동작 또는 주체로 거르기'), 'system')
    expect(screen.queryByText('decision.override')).not.toBeInTheDocument()
    expect(screen.getByText('run.reconcile_failed')).toBeInTheDocument()
  })

  it('권한이 없으면 오류를 보여 준다', async () => {
    vi.spyOn(api, 'audit').mockRejectedValue(new Error('403 권한 없음'))
    render(<AuditScreen slug="p1" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('403')
  })
})

describe('cmpLabel', () => {
  it('무엇을 무엇과 비교했는지와 비교 불가를 보여 준다', async () => {
    const { cmpLabel } = await import('./ApiApp')
    const c = { id: 'abcdef123', base_run_id: 'a', head_run_id: 'b', created_at: '2026-11-15T09:00:00Z', comparable: false,
      base: { model: 'solar-pro4', prompt_id: 'ci_full', dataset: 'ci', ref: 'base' }, head: { model: 'solar-mini4', prompt_id: 'ci_full', dataset: 'ci', ref: 'head' } }
    expect(cmpLabel(c)).toMatch(/^solar-pro4\/ci_full → solar-mini4\/ci_full · ci · 비교 불가 · /)
    expect(cmpLabel({ ...c, base: undefined, head: undefined })).toMatch(/abcdef12$/)
  })
})
