import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App, { MetricsTable } from './App'
import type { Comparison } from './types'

vi.mock('virtual:pwa-register/react', () => ({
  useRegisterSW: () => ({ needRefresh: [false, vi.fn()], offlineReady: [false, vi.fn()], updateServiceWorker: vi.fn() }),
}))

const run = (id: string, model: string, prompt: string) => ({
  run_id: id, ref: id, dataset: { id: 'ci', version: 'draft', digest: 'x', n_cases: 24 }, agent: { model, prompt_id: prompt },
  evaluator: { runner: 'deepeval', judge_model: 'solar-pro4' }, repeats: 3, metrics: [], usage: {},
})
const DATA: Comparison = {
  schema_version: '0.1-draft', base: run('base', 'solar-mini4', 'ci_terse'), head: run('head', 'solar-mini4', 'ci_full'),
  comparison: {
    base_run_id: 'base', head_run_id: 'head', comparability: { comparable: true, reasons: [] }, report_mode: 'report_only',
    advisory: ['비용이 올랐는데 정확도는 하락 → 검토 권고'],
    delta: [
      { name: 'correctness', base: 0.94, head: 0.86, change: -8.3, change_kind: 'pp', within_noise: false },
      { name: 'cost', base: null, head: null, change: null, change_kind: 'abs', within_noise: null },
    ],
  },
  cases_diff: [
    { case_id: 'oom_killed_002', base_correct_rate: 1, head_correct_rate: 0.33, base_label: 'oom_killed', head_label: 'dependency_conflict', changed: true, direction: 'worse',
      trace_base: { trace_id: 'a', url: 'http://lf/a', observed: true }, trace_head: { trace_id: 'b', url: 'http://lf/b', observed: true }, human_review: null },
    { case_id: 'permission_denied_001', base_correct_rate: 1, head_correct_rate: 1, base_label: 'permission_denied', head_label: 'permission_denied', changed: false, direction: null,
      trace_base: null, trace_head: null, human_review: { status: 'provisional', provisional_score: 1 } },
  ],
  summary: { changed_cases: 1, worse: 1, better: 0, human_pending: 0, human_provisional: 1 },
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
    ok: true,
    json: async () => (url.endsWith('index.json')
      ? { comparisons: [{ id: 'cmp', file: 'cmp.json', title: 'base vs head', created_at: '', base: '', head: '' }] }
      : DATA),
  })))
})
afterEach(() => vi.unstubAllGlobals())

describe('MetricsTable', () => {
  it('renders null cost as 가격 미등록 and a worse verdict', () => {
    render(<MetricsTable data={DATA} />)
    expect(screen.getAllByText('— (가격 미등록)', { selector: 'td' })).toHaveLength(2) // base, head 모두 null
    expect(screen.getByText('악화')).toBeInTheDocument()
  })
})

describe('App case paging', () => {
  const many = Array.from({ length: 23 }, (_, i) => ({
    case_id: `test_failure_${String(i + 1).padStart(3, '0')}`, base_correct_rate: 1, head_correct_rate: 0, base_label: 'a', head_label: 'b',
    changed: true, direction: 'worse' as const, trace_base: null, trace_head: null, human_review: null,
  }))
  it('moves 10 cases at a time with previous/next and resets to page 1 when the filter changes', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
      ok: true,
      json: async () => (url.endsWith('index.json')
        ? { comparisons: [{ id: 'cmp', file: 'cmp.json', title: 't', created_at: '', base: '', head: '' }] }
        : { ...DATA, cases_diff: many }),
    })))
    render(<App />)
    await waitFor(() => expect(screen.getByText('test_failure_001')).toBeInTheDocument())
    expect(screen.getByText(/1–10 \/ 23건 · 1\/3쪽/)).toBeInTheDocument()
    expect(screen.queryByText('test_failure_011')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '이전 10건' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: '다음 10건' }))
    expect(screen.getByText('test_failure_011')).toBeInTheDocument()
    expect(screen.queryByText('test_failure_001')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '다음 10건' }))
    expect(screen.getByText(/21–23 \/ 23건 · 3\/3쪽/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '다음 10건' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: '이전 10건' }))
    expect(screen.getByText('test_failure_011')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('케이스 필터'), 'all')
    expect(screen.getByText(/1–10 \/ 23건 · 1\/3쪽/)).toBeInTheDocument()
  })
})

describe('App', () => {
  it('loads the comparison, lists advisory, and shows changed cases first with trace links', async () => {
    render(<App />)
    await waitFor(() => expect(screen.getByText('oom_killed_002')).toBeInTheDocument())
    expect(screen.getByText('비용이 올랐는데 정확도는 하락 → 검토 권고')).toBeInTheDocument()
    expect(screen.queryByText('permission_denied_001')).not.toBeInTheDocument() // 기본 필터 = 바뀐 케이스
    expect(screen.getAllByRole('link', { name: /base|head/ })).toHaveLength(2)
    await userEvent.selectOptions(screen.getByLabelText('케이스 필터'), 'human')
    expect(screen.getByText('permission_denied_001')).toBeInTheDocument()
    expect(screen.getByText(/임시 판단\(최종 결정 대기\)/, { selector: 'span' })).toBeInTheDocument()
  })

  it('shows an error when the index cannot be loaded', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => ({}) })))
    render(<App />)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('불러오지 못했습니다'))
  })
})
