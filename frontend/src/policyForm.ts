// 정책 작성 화면의 값 <-> 서버 정책 spec(평평한 version 1) 변환. 화면이 모르는 항목은 지우지 않고 그대로 둔다.
import type { CatalogCheck, CatalogMetric, PolicyCatalog, PolicySpec, SpecRule, Starter } from './api'

export type Level = 'fail' | 'require_approval' | 'warn'
export type Missing = 'fail' | 'warn' | 'not_ready' | 'skip'
export interface RuleForm { on: boolean; threshold: number; severity: Level; missing: Missing }
export interface PolicyForm {
  name: string
  mode: 'enforce' | 'observe'
  onWarn: 'pass' | 'require_approval'
  rules: Record<string, RuleForm>
  checks: string[]
  models: string[]
  modelAction: Level
  base: PolicySpec
}

const KEYS = ['max_drop_pp', 'max_increase_pct', 'min_value', 'max_value'] as const

/** 화면에서 고칠 수 있는 규칙: 목록에 있는 지표이고 기준 종류가 목록과 같은 것 */
const managedRule = (r: SpecRule, metrics: CatalogMetric[]) => metrics.some((m) => m.metric === r.metric && r[m.threshold_key] !== undefined)

/** 선택한 검사로 선언된 지표(목록에 있는 템플릿만) */
const knownDeclared = (spec: PolicySpec, checks: CatalogCheck[]) =>
  Object.entries(spec.declared_metrics ?? {}).filter(([m, d]) => checks.some((c) => c.name === d.check && c.metric === m))

export function specToForm(spec: PolicySpec, cat: PolicyCatalog): PolicyForm {
  const rules: Record<string, RuleForm> = {}
  for (const m of cat.metrics) {
    const r = (spec.rules ?? []).find((x) => x.metric === m.metric && x[m.threshold_key] !== undefined)
    rules[m.metric] = r
      ? { on: true, threshold: Number(r[m.threshold_key]), severity: (r.severity ?? 'fail') as Level,
          missing: r.optional ? ((r.when_missing ?? 'skip') as Missing) : 'fail' }
      : { on: false, threshold: m.default, severity: 'fail', missing: 'warn' }
  }
  return {
    name: spec.name ?? '',
    mode: spec.mode ?? 'enforce',
    onWarn: spec.on_warn ?? 'pass',
    rules,
    checks: knownDeclared(spec, cat.checks).map(([, d]) => d.check as string),
    models: spec.allowed_models?.models ?? [],
    modelAction: (spec.allowed_models?.on_violation ?? 'require_approval') as Level,
    base: spec,
  }
}

export function starterForm(s: Starter, cat: PolicyCatalog, name = ''): PolicyForm {
  const picked = cat.checks.filter((c) => s.checks.includes(c.name))
  return specToForm({
    version: 1, name, mode: s.mode, on_warn: s.on_warn,
    rules: [...s.rules, ...picked.map((c) => ({ metric: c.metric, [c.threshold_key]: c.default, required: true }))],
    declared_metrics: Object.fromEntries(picked.map((c) => [c.metric, { unit: c.unit, direction: c.direction, check: c.name }])),
  }, cat)
}

/** 같은 지표를 쓰는 검사는 하나만 켤 수 있다 */
export function toggleCheck(form: PolicyForm, name: string, cat: PolicyCatalog): PolicyForm {
  if (form.checks.includes(name)) return { ...form, checks: form.checks.filter((c) => c !== name) }
  const metric = cat.checks.find((c) => c.name === name)?.metric
  const rest = form.checks.filter((n) => cat.checks.find((c) => c.name === n)?.metric !== metric)
  return { ...form, checks: [...rest, name] }
}

export function formToSpec(form: PolicyForm, cat: PolicyCatalog): PolicySpec {
  const base = form.base
  const oldChecks = knownDeclared(base, cat.checks).map(([m]) => m)
  const picked = cat.checks.filter((c) => form.checks.includes(c.name))
  const oldRules = base.rules ?? []
  // 화면이 모르는 규칙은 그대로 둔다
  const kept = oldRules.filter((r) => !managedRule(r, cat.metrics) && !oldChecks.includes(r.metric))
  const built: SpecRule[] = []
  for (const m of cat.metrics) {
    const f = form.rules[m.metric]
    if (!f?.on) continue
    const old: Partial<SpecRule> = { ...oldRules.find((r) => r.metric === m.metric) }
    for (const k of KEYS) delete old[k]
    delete old.severity; delete old.optional; delete old.when_missing
    if (f.missing !== 'fail') delete old.required
    built.push({
      ...old, metric: m.metric, [m.threshold_key]: f.threshold,
      ...(f.severity === 'fail' ? {} : { severity: f.severity }),
      ...(f.missing === 'fail' ? {} : { optional: true, when_missing: f.missing }),
    })
  }
  for (const c of picked) {
    const old = oldRules.find((r) => r.metric === c.metric)
    built.push(old ?? { metric: c.metric, [c.threshold_key]: c.default, required: true })
  }
  const declared = { ...(base.declared_metrics ?? {}) }
  for (const m of oldChecks) delete declared[m]
  for (const c of picked) declared[c.metric] = { ...base.declared_metrics?.[c.metric], unit: c.unit, direction: c.direction, check: c.name }

  const spec: PolicySpec = { ...base, version: 1, name: form.name, mode: form.mode, on_warn: form.onWarn, rules: [...built, ...kept] }
  delete spec.approval      // 승인은 서버 기록이 원본이다
  delete spec.resolved      // 이전 해석 지문은 내용이 바뀌면 맞지 않는다
  if (Object.keys(declared).length) spec.declared_metrics = declared
  else delete spec.declared_metrics
  if (form.models.length) spec.allowed_models = { ...base.allowed_models, models: form.models, on_violation: form.modelAction }
  else delete spec.allowed_models
  return spec
}

const LEVEL_TEXT: Record<Level, string> = { fail: '차단', require_approval: '승인 대기', warn: '경고' }

/** 저장 전에 보여주는 평문 요약 */
export function summarize(form: PolicyForm, cat: PolicyCatalog): string[] {
  const out = cat.metrics.filter((m) => form.rules[m.metric]?.on).map((m) => {
    const f = form.rules[m.metric]
    return `${LEVEL_TEXT[f.severity]}: ${m.label} ${f.threshold}${m.unit_label} 초과`
  })
  for (const c of cat.checks.filter((x) => form.checks.includes(x.name))) out.push(`차단: ${c.label} 위반`)
  if (form.models.length) out.push(`${LEVEL_TEXT[form.modelAction]}: 허용 목록(${form.models.length}개) 밖의 모델`)
  if (form.mode === 'observe') out.push('관찰 모드: 결과를 기록만 하고 병합을 막지 않음')
  else if (form.onWarn === 'require_approval') out.push('경고가 나면 승인 전에는 통과하지 않음')
  return out
}

export const NAME_PATTERN = /^[a-z0-9][a-z0-9_-]{1,39}$/

export function formProblems(form: PolicyForm, cat: PolicyCatalog, isNew: boolean): string[] {
  const out: string[] = []
  if (!form.name) out.push('정책 이름을 적어 주세요.')
  else if (isNew && !NAME_PATTERN.test(form.name)) out.push('이름은 소문자·숫자·-·_ 로 2~40자입니다.')
  if (!formToSpec(form, cat).rules.length) out.push('규칙을 하나 이상 켜 주세요.')
  for (const m of cat.metrics) {
    const f = form.rules[m.metric]
    if (f?.on && !(Number.isFinite(f.threshold) && f.threshold >= m.min && f.threshold <= m.max)) out.push(`${m.label} 기준은 ${m.min}~${m.max} 사이입니다.`)
  }
  return out
}
