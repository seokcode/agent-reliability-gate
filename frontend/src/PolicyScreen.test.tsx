import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PolicyScreen from './PolicyScreen'
import { formToSpec, specToForm } from './policyForm'
import { setToken, type PolicyCatalog, type PolicySpec } from './api'

const CAT: PolicyCatalog = {
  metrics: [
    { metric: 'correctness', label: '정답률', help: 'h', threshold_key: 'max_drop_pp', default: 3, min: 0, max: 100, step: 0.5, unit_label: '%p 하락' },
    { metric: 'cost', label: '비용', help: 'h', threshold_key: 'max_increase_pct', default: 50, min: 0, max: 1000, step: 5, unit_label: '% 증가' },
  ],
  checks: [{ name: 'pii_synthetic', metric: 'pii_exposure', label: '개인정보 노출', help: 'h', unit: 'count', direction: 'lower_is_better', threshold_key: 'max_value', default: 0, file: 'checks/pii_synthetic.yaml' }],
  starters: [{ id: 'basic', label: '기본', help: 'h', mode: 'enforce', on_warn: 'pass', checks: ['pii_synthetic'], rules: [{ metric: 'correctness', max_drop_pp: 3 }] }],
}

let posted: { path: string; body: { spec?: PolicySpec; yaml?: string } }[]

beforeEach(() => {
  posted = []
  setToken('t')
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url, 'http://x').pathname
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    const json = (v: unknown) => new Response(JSON.stringify(v), { status: 200, headers: { 'Content-Type': 'application/json' } })
    if (init?.method === 'POST') posted.push({ path, body })
    if (path.endsWith('/policy-catalog')) return json(CAT)
    if (path.endsWith('/policy-check')) return json({ ok: true, spec: body.spec ?? { version: 1, name: 'from-file', rules: [{ metric: 'cost', max_increase_pct: 7 }] }, error: null })
    if (path.endsWith('/policies') && init?.method === 'POST') return json({ id: 'p1', name: body.spec.name, version: 1, spec: body.spec, thresholds_approved: false })
    return json([])
  }))
})
afterEach(() => { vi.unstubAllGlobals(); setToken('') })

describe('정책 작성 화면', () => {
  it('템플릿을 고르고 이름·기준만 바꿔 저장한다', async () => {
    render(<PolicyScreen slug="p1" role="evaluator" />)
    await userEvent.click(await screen.findByRole('button', { name: /기본/ }))
    expect(screen.getByRole('button', { name: '저장' })).toBeDisabled()        // 이름 없음
    await userEvent.type(screen.getByLabelText('정책 이름'), 'My Team!')           // 허용하지 않는 글자는 들어가지 않는다
    const drop = screen.getByLabelText('정답률 기준')
    await userEvent.clear(drop)
    await userEvent.type(drop, '2')
    await userEvent.click(screen.getByRole('button', { name: '저장' }))
    await waitFor(() => expect(posted.some((p) => p.path.endsWith('/policies'))).toBe(true))
    const spec = posted.find((p) => p.path.endsWith('/policies'))!.body.spec!
    expect(spec.name).toBe('myteam')
    expect(spec.rules).toEqual([{ metric: 'correctness', max_drop_pp: 2 }, { metric: 'pii_exposure', max_value: 0, required: true }])
    expect(spec.declared_metrics?.pii_exposure.check).toBe('pii_synthetic')
  })

  it('YAML 파일을 올리면 화면에 채운다', async () => {
    render(<PolicyScreen slug="p1" role="evaluator" />)
    await userEvent.upload(await screen.findByLabelText('정책 파일'), new File(['version: 1'], 'p.yaml', { type: 'text/yaml' }))
    expect(await screen.findByLabelText('비용 기준')).toHaveValue(7)
    expect(screen.getByLabelText('정책 이름')).toHaveValue('from-file')
  })

  it('화면이 모르는 항목은 수정해도 남긴다', () => {
    const spec: PolicySpec = {
      version: 1, name: 'default', small_drop: { enabled: true }, approval: { thresholds_approved: true },
      rules: [{ metric: 'correctness', max_drop_pp: 3 }, { metric: 'evidence_combined', min_value: 0.2, optional: true }, { metric: 'cost', max_increase_pct: 50, optional: true, when_missing: 'warn', severity: 'warn' }],
    }
    const out = formToSpec(specToForm(spec, CAT), CAT)
    const { approval, ...rest } = spec
    void approval
    expect(out.small_drop).toEqual(rest.small_drop)
    expect(out.approval).toBeUndefined()
    expect(out.rules).toEqual(expect.arrayContaining(spec.rules))
    expect(out.rules).toHaveLength(3)
  })
})
