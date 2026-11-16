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

describe('App model·prompt version display', () => {
  it('shows 기록 없음 for results without version records (old results), never guessing a version', async () => {
    render(<App />)
    await waitFor(() => expect(screen.getByText('oom_killed_002')).toBeInTheDocument())
    expect(screen.getAllByText(/ci_terse · 기록 없음|ci_full · 기록 없음/)).toHaveLength(2)
  })

  it('shows prompt version, response identifier and gateway model when the result has version records', async () => {
    const versions = (v: number) => ({
      agent: { requested: 'solar-mini4', response_models: ['solar-mini4'], response_model_counts: { 'solar-mini4': 72 }, response_model_missing_calls: 0,
        gateway_model_names: ['openai/solar-mini4'], gateway_model_ids: ['h'], gateway_versions: ['1.104.0'], status: 'alias_only' as const, mixed: false },
      judge: null, cross: null,
      prompt: { id: `ci@v${v}`, name: 'ci', version: v, source: 'registry' as const, digest: `d${v}` }, judge_prompt: null,
    })
    const withV = { ...DATA, base: { ...DATA.base, versions: versions(2) }, head: { ...DATA.head, versions: { ...versions(3), prompt: { id: 'ci', name: 'ci', version: null, source: 'file' as const, digest: 'd9' } } } }
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
      ok: true,
      json: async () => (url.endsWith('index.json') ? { comparisons: [{ id: 'cmp', file: 'cmp.json', title: 't', created_at: '', base: '', head: '' }] } : withV),
    })))
    render(<App />)
    await waitFor(() => expect(screen.getByText('ci · v2 · 저장소 · 지문 d2')).toBeInTheDocument())
    expect(screen.getByText('ci · 버전 정보 없음 · 파일 · 지문 d9')).toBeInTheDocument()
    expect(screen.getAllByText(/solar-mini4 · 응답 solar-mini4×72 · 게이트웨이 openai\/solar-mini4 \(별칭만 확인/)).toHaveLength(2)
  })
})
