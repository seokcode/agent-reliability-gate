// 정책 작성·수정 화면: 시작 템플릿을 고르고 체크·선택·숫자 입력만으로 정책을 만든다. 저장하면 새 버전이 생기고 승인 화면에서 승인한다.
import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, type PolicyCatalog, type PolicyRow, type PolicySpec } from './api'
import { EmptyLine, PageHeader, Panel, Split } from './layout'
import { formProblems, formToSpec, specToForm, starterForm, summarize, toggleCheck, type Level, type Missing, type PolicyForm, type RuleForm } from './policyForm'

const errText = (e: unknown) => (e instanceof ApiError ? `${e.message} (HTTP ${e.status})` : e instanceof Error ? e.message : String(e))
// 설명 문구의 `명령` 표기는 코드 글꼴로 보여 준다.
const withCode = (s: string) => s.split('`').map((t, i) => (i % 2 ? <code key={i}>{t}</code> : t))
const LEVELS: [Level, string][] = [['fail', '차단'], ['require_approval', '승인 대기'], ['warn', '경고']]
const MISSING: [Missing, string][] = [['fail', '차단'], ['warn', '경고'], ['not_ready', '판정 불가'], ['skip', '건너뜀']]

export default function PolicyScreen({ slug, role }: { slug: string; role: string }) {
  const [cat, setCat] = useState<PolicyCatalog | null>(null)
  const [rows, setRows] = useState<PolicyRow[]>([])
  const [models, setModels] = useState<string[]>([])
  const [form, setForm] = useState<PolicyForm | null>(null)
  const [isNew, setIsNew] = useState(true)
  const [msg, setMsg] = useState<{ tone: 'good' | 'bad'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const canEdit = role !== 'viewer'

  const reload = useCallback(() => api.policies(slug).then(setRows), [slug])
  useEffect(() => {
    let live = true
    setForm(null); setMsg(null)
    Promise.all([api.policyCatalog(slug), api.policies(slug), api.runs(slug).catch(() => [])]).then(([c, p, runs]) => {
      if (!live) return
      setCat(c); setRows(p); setModels([...new Set(runs.map((r) => r.model).filter(Boolean))] as string[])
    }).catch((e) => { if (live) setMsg({ tone: 'bad', text: errText(e) }) })
    return () => { live = false }
  }, [slug])

  const open = (next: PolicyForm, fresh: boolean) => { setForm(next); setIsNew(fresh); setMsg(null) }

  const upload = async (file: File | undefined) => {
    if (!file || !cat) return
    try {
      const r = await api.checkPolicy(slug, { yaml: await file.text() })
      if (!r.ok || !r.spec) { setMsg({ tone: 'bad', text: `${file.name}: ${r.error}` }); return }
      open(specToForm(r.spec, cat), !rows.some((x) => x.name === r.spec!.name))
      setMsg({ tone: 'good', text: `${file.name} 을 불러왔습니다. 확인한 뒤 저장하세요.` })
    } catch (e) { setMsg({ tone: 'bad', text: errText(e) }) }
  }

  const save = async () => {
    if (!form || !cat) return
    setBusy(true)
    try {
      const spec = formToSpec(form, cat)
      const checked = await api.checkPolicy(slug, { spec })
      if (!checked.ok) { setMsg({ tone: 'bad', text: checked.error ?? '검증 실패' }); return }
      const saved = await api.createPolicy(slug, spec)
      await reload()
      setForm(specToForm(saved.spec as PolicySpec, cat)); setIsNew(false)
      setMsg({ tone: 'good', text: `${saved.name}@${saved.version} 저장됨. '승인' 화면에서 승인하면 결정에 쓸 수 있습니다.` })
    } catch (e) { setMsg({ tone: 'bad', text: errText(e) }) } finally { setBusy(false) }
  }

  const setRule = (metric: string, patch: Partial<RuleForm>) =>
    setForm((f) => f && { ...f, rules: { ...f.rules, [metric]: { ...f.rules[metric], ...patch } } })
  const problems = form && cat ? formProblems(form, cat, isNew) : []
  const modelChoices = form ? [...new Set([...form.models, ...models])] : []
  const selected = cat && form ? cat.checks.filter((c) => form.checks.includes(c.name)) : []

  return (
    <div className="stack">
      <PageHeader eyebrow="POLICY" title="정책" desc="템플릿을 고르고 선택만으로 차단·경고 기준을 정합니다." />
      {msg && <p role={msg.tone === 'bad' ? 'alert' : 'status'} className={`policy-msg tone-${msg.tone}`}>{msg.text}</p>}
      <Split>
        <Panel title="새로 만들기" id="pol-new">
          <div className="choice-grid">
            {cat?.starters.map((s) => (
              <button key={s.id} type="button" className="choice" disabled={!canEdit} onClick={() => open(starterForm(s, cat), true)}>
                <strong>{s.label}</strong><span className="muted">{s.help}</span>
              </button>
            ))}
          </div>
          {canEdit && (
            <label className="upload">YAML 파일 올리기
              <input type="file" accept=".yaml,.yml,.json" aria-label="정책 파일" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
            </label>
          )}
        </Panel>
        <Panel title="등록된 정책" id="pol-list" aside={`${rows.length}개`}>
          {rows.length === 0 ? <EmptyLine>등록된 정책이 없습니다. 템플릿을 골라 시작하세요.</EmptyLine> : (
            <ul className="item-list policy-list">
              {rows.map((x) => (
                <li key={x.id} className="item">
                  <div className="item-main"><span className="item-title"><code>{x.name}@{x.version}</code></span></div>
                  <div className="item-actions">
                    <span className={`pill tone-${x.thresholds_approved ? 'good' : 'warn'}`}>{x.thresholds_approved ? '승인됨' : '미승인'}</span>
                    {canEdit && cat && <button type="button" aria-label={`${x.name}@${x.version} 수정`} onClick={() => open(specToForm(x.spec as PolicySpec, cat), false)}>수정</button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </Split>

      {form && cat && (
        <>
          <Panel title={isNew ? '새 정책' : `${form.name} 수정 (저장하면 새 버전)`} id="pol-edit" aside={
            <button type="button" className="btn-primary" disabled={!canEdit || busy || problems.length > 0} onClick={save}>저장</button>}>
            <div className="policy-fields">
              <label>이름 <input aria-label="정책 이름" value={form.name} disabled={!isNew} placeholder="my-team"
                onChange={(e) => setForm({ ...form, name: e.target.value.toLowerCase().replace(/[^a-z0-9_-]/g, '') })} /></label>
              <label>모드 <select aria-label="모드" value={form.mode} onChange={(e) => setForm({ ...form, mode: e.target.value as PolicyForm['mode'] })}>
                <option value="enforce">차단 적용</option><option value="observe">관찰만</option></select></label>
              <label>경고가 나면 <select aria-label="경고가 나면" value={form.onWarn} onChange={(e) => setForm({ ...form, onWarn: e.target.value as PolicyForm['onWarn'] })}>
                <option value="pass">통과</option><option value="require_approval">승인 대기</option></select></label>
            </div>
            <ul className="plain-summary" aria-label="정책 요약">{summarize(form, cat).map((s) => <li key={s}>{s}</li>)}</ul>
            {problems.map((p) => <p key={p} role="alert" className="policy-msg tone-bad">{p}</p>)}
          </Panel>

          <Panel title="지표 규칙" id="pol-rules" flush>
            <div className="scroll">
              <table className="policy-rules">
                <thead><tr><th>사용</th><th>지표</th><th>기준</th><th>넘으면</th><th>값이 없으면</th></tr></thead>
                <tbody>
                  {cat.metrics.map((m) => {
                    const f = form.rules[m.metric]
                    return (
                      <tr key={m.metric} className={f.on ? '' : 'off'}>
                        <td><input type="checkbox" aria-label={`${m.label} 사용`} checked={f.on} onChange={(e) => setRule(m.metric, { on: e.target.checked })} /></td>
                        <td><strong>{m.label}</strong><span className="muted rule-help">{m.help}</span></td>
                        <td className="nowrap"><input type="number" aria-label={`${m.label} 기준`} disabled={!f.on} min={m.min} max={m.max} step={m.step}
                          value={Number.isFinite(f.threshold) ? f.threshold : ''} onChange={(e) => setRule(m.metric, { threshold: e.target.value === '' ? NaN : Number(e.target.value) })} /> {m.unit_label}</td>
                        <td><select aria-label={`${m.label} 넘으면`} disabled={!f.on} value={f.severity} onChange={(e) => setRule(m.metric, { severity: e.target.value as Level })}>
                          {LEVELS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></td>
                        <td><select aria-label={`${m.label} 값이 없으면`} disabled={!f.on} value={f.missing} onChange={(e) => setRule(m.metric, { missing: e.target.value as Missing })}>
                          {MISSING.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </Panel>

          <Split>
            <Panel title="안전 검사" id="pol-checks" aside="위반 1건이면 차단">
              <ul className="check-list">
                {cat.checks.map((c) => (
                  <li key={c.name}><label>
                    <input type="checkbox" checked={form.checks.includes(c.name)} onChange={() => setForm(toggleCheck(form, c.name, cat))} />
                    <span><strong>{c.label}</strong> <span className="muted">{withCode(c.help)}</span></span>
                  </label></li>
                ))}
              </ul>
              {selected.length > 0 && (
                <details className="ci-hint">
                  <summary>CI 에 추가할 명령 (없으면 값이 없어 차단됩니다)</summary>
                  <pre>{selected.map((c) => `arg checks apply result.json --check ${c.file} --out result.json`).join('\n')}</pre>
                </details>
              )}
            </Panel>
            <Panel title="허용 모델" id="pol-models" aside={form.models.length ? `${form.models.length}개` : '제한 없음'}>
              {modelChoices.length === 0 ? <EmptyLine>실행 기록이 생기면 모델을 고를 수 있습니다.</EmptyLine> : (
                <ul className="check-list">
                  {modelChoices.map((m) => (
                    <li key={m}><label>
                      <input type="checkbox" checked={form.models.includes(m)}
                        onChange={() => setForm({ ...form, models: form.models.includes(m) ? form.models.filter((x) => x !== m) : [...form.models, m] })} />
                      <code>{m}</code>
                    </label></li>
                  ))}
                </ul>
              )}
              {form.models.length > 0 && (
                <label>목록 밖이면 <select aria-label="목록 밖이면" value={form.modelAction} onChange={(e) => setForm({ ...form, modelAction: e.target.value as Level })}>
                  {LEVELS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
              )}
            </Panel>
          </Split>
        </>
      )}
    </div>
  )
}
