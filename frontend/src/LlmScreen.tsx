// 모델·제공사 설정(#324). 플랫폼 관리자 전용이며 권한 검사는 서버(/v1/llm/*)가 한다.
// 저장된 키는 다시 받지 않는다: 입력칸은 보낼 때만 값을 갖고, 목록에는 마스크와 지문만 보인다.
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, api, type LlmKind, type LlmModelRow, type LlmProviderRow, type LlmRole, type LlmRoles, type LlmTestResult } from './api'
import { Callout, EmptyLine, PageHeader, Panel, Split } from './layout'

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e))
const patterns = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)

const ROLES: { role: LlmRole; name: string; hint: string }[] = [
  { role: 'main_judge', name: '메인 판정', hint: '지정만 저장합니다. 아직 평가 실행에는 적용되지 않습니다.' },
  { role: 'cross_judge', name: '교차 판정', hint: '다음 실행부터 적용됩니다. 지정이 없거나 제공사가 꺼져 있으면 배포 설정(evalJob.crossJudge)을 씁니다.' },
  { role: 'default_agent', name: '기본 에이전트', hint: '지정만 저장합니다. 아직 평가 실행에는 적용되지 않습니다.' },
]

// arg/judges.py 의 _PREFIX_PROVIDER 와 같은 표: 모델 이름 접두어로 계열을 추정한다(게이트웨이 별칭은 알 수 없다).
const FAMILY_PREFIX: [string, string][] = [
  ['solar-', 'Upstage'], ['syn-', 'Upstage'], ['gpt-', 'OpenAI'], ['o1', 'OpenAI'], ['o3', 'OpenAI'],
  ['claude-', 'Anthropic'], ['gemini-', 'Google'], ['gemma', 'Google'],
]
const familyOf = (modelId: string) => {
  const m = modelId.toLowerCase().split('/').pop() ?? ''
  return FAMILY_PREFIX.find(([prefix]) => m.startsWith(prefix))?.[1]
}

function crossWarning(main: string, cross: string, models: LlmModelRow[]): string | null {
  if (!cross) return null
  if (!main) return '메인 판정 모델이 지정되지 않아 계열을 비교할 수 없습니다.'
  const family = familyOf(cross)
  if (family && family === familyOf(main)) return `메인 판정 모델과 같은 계열(${family})입니다. 교차 판정은 다른 계열 모델을 권장합니다.`
  const provider = (id: string) => models.find((m) => m.model_id === id)
  const a = provider(main), b = provider(cross)
  if (a && b && a.provider_id === b.provider_id) return `메인 판정 모델과 같은 제공사 연결(${b.provider})입니다. 판정 독립성이 약할 수 있습니다.`
  return null
}

interface Data { kinds: LlmKind[]; providers: LlmProviderRow[]; models: LlmModelRow[]; roles: LlmRoles }

export default function LlmScreen({ embedded = false }: { embedded?: boolean }) {
  const [data, setData] = useState<Data | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    try {
      const [kinds, providers, models, roles] = await Promise.all([api.llmKinds(), api.llmProviders(), api.llmModels(), api.llmRoles()])
      if (![kinds, providers, models].every(Array.isArray) || !roles || typeof roles !== 'object') {
        throw new Error('서버 응답 형식이 올바르지 않습니다. API 서버 버전을 확인하세요.')
      }
      setData({ kinds, providers, models, roles })
      setError('')
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) setData(null)     // 권한이 없어지면 이전에 읽은 값도 치운다
      setError(errMsg(e))
    }
  }, [])
  useEffect(() => { void load() }, [load])

  return (
    <div className="stack">
      {!embedded && <PageHeader eyebrow="MODELS" title="모델·제공사 설정" desc="모델 제공사를 연결하고 평가에 쓸 모델을 고릅니다. 플랫폼 관리자 전용입니다." />}
      {error && <p role="alert" className="error">{error}</p>}
      {!data ? (!error && <p className="muted" role="status">불러오는 중…</p>) : (
        <>
          <Callout title="평가 게이트웨이에는 아직 반영되지 않습니다">
            여기서 등록한 키는 연결 테스트와 모델 조회에만 쓰입니다. 평가가 호출하는 LiteLLM 게이트웨이에는 같은 모델이 따로 등록되어 있어야 합니다.
          </Callout>
          {notice && <p className="note" role="status">{notice}</p>}
          <Split ratio="2-3">
            <Panel title="제공사 추가" id="llm-new">
              <AddProvider kinds={data.kinds} onSaved={(name) => {
                setNotice(`${name} 제공사를 꺼진 상태로 저장했습니다. 연결 테스트 후 '켜기'를 누르세요.`)
                void load()
              }} />
            </Panel>
            <Panel title="등록된 제공사" id="llm-providers">
              {data.providers.length === 0 ? <EmptyLine>등록된 제공사가 없습니다.</EmptyLine> : (
                <ul className="item-list">
                  {data.providers.map((p) => (
                    <ProviderItem key={p.id} p={p} kindLabel={data.kinds.find((k) => k.kind === p.kind)?.label ?? p.kind}
                      onChanged={load} onNotice={setNotice} />
                  ))}
                </ul>
              )}
            </Panel>
          </Split>
          <Panel title="용도별 모델" id="llm-roles">
            <Roles roles={data.roles} models={data.models} onChanged={load} />
          </Panel>
          <Panel title="사용 가능한 모델" id="llm-models" flush={data.models.length > 0} aside={`${data.models.length}개`}>
            {data.models.length === 0 ? <EmptyLine>모델이 없습니다. 제공사를 연결 테스트한 뒤 켜면 여기에 나타납니다.</EmptyLine> : (
              <div className="scroll">
                <table className="cases" aria-label="사용 가능한 모델">
                  <thead><tr><th>모델 ID</th><th>제공사</th><th>종류</th></tr></thead>
                  <tbody>
                    {data.models.map((m) => (
                      <tr key={`${m.provider_id}/${m.model_id}`}><td><code>{m.model_id}</code></td><td>{m.provider}</td><td>{m.kind}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  )
}

function AddProvider({ kinds, onSaved }: { kinds: LlmKind[]; onSaved: (name: string) => void }) {
  const [kind, setKind] = useState('')
  const [name, setName] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [key, setKey] = useState('')
  const [allow, setAllow] = useState('')
  const [deny, setDeny] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const selected = kinds.find((k) => k.kind === kind) ?? kinds[0]

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!selected) return
    setSaving(true)
    setError('')
    try {
      // 항상 꺼진 상태로 만든다. 켤 때 외부 전송 확인을 받는다.
      await api.createLlmProvider({
        kind: selected.kind, name: name.trim(), base_url: baseUrl.trim() || null, api_key: key, enabled: false,
        allow_patterns: patterns(allow), deny_patterns: patterns(deny),
      })
      onSaved(name.trim())
      setName(''); setBaseUrl(''); setKey(''); setAllow(''); setDeny('')
    } catch (err) {
      setError(errMsg(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} aria-label="제공사 추가">
      <div className="field">
        <label htmlFor="llm-kind">제공사 종류</label>
        <select id="llm-kind" value={selected?.kind ?? ''} onChange={(e) => setKind(e.target.value)}>
          {kinds.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
        </select>
      </div>
      <div className="field">
        <label htmlFor="llm-name">이름</label>
        <input id="llm-name" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="예: openai-main" />
      </div>
      <div className="field">
        <label htmlFor="llm-url">Base URL</label>
        <input id="llm-url" type="url" required={selected?.base_url_required} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)}
          placeholder={selected?.default_base_url ? `비우면 ${selected.default_base_url}` : 'https://…'} />
      </div>
      <div className="field">
        <label htmlFor="llm-key">API 키</label>
        <input id="llm-key" type="password" autoComplete="new-password" required maxLength={2000} value={key}
          onChange={(e) => setKey(e.target.value)} aria-describedby="llm-key-help" />
        <span id="llm-key-help" className="item-meta">암호화해 저장하며 다시 보여 주지 않습니다.</span>
      </div>
      <div className="field">
        <label htmlFor="llm-allow">허용 패턴(쉼표, 선택)</label>
        <input id="llm-allow" value={allow} onChange={(e) => setAllow(e.target.value)} placeholder="예: gpt-*" aria-describedby="llm-pattern-help" />
        <span id="llm-pattern-help" className="item-meta">비우면 제공사의 모든 모델을 씁니다. 새 모델은 연결 테스트를 다시 하면 나타납니다.</span>
      </div>
      <div className="field">
        <label htmlFor="llm-deny">차단 패턴(쉼표, 선택)</label>
        <input id="llm-deny" value={deny} onChange={(e) => setDeny(e.target.value)} placeholder="예: *-preview" />
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <button type="submit" className="btn-primary btn-block" disabled={saving || !selected}>{saving ? '저장 중…' : '제공사 추가'}</button>
    </form>
  )
}

function ProviderItem({ p, kindLabel, onChanged, onNotice }: {
  p: LlmProviderRow; kindLabel: string; onChanged: () => Promise<void>; onNotice: (msg: string) => void
}) {
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState<LlmTestResult | null>(null)
  const [newKey, setNewKey] = useState<string | null>(null)     // null: 키 교체 입력칸이 닫혀 있다
  const [error, setError] = useState('')

  async function act(fn: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await fn(); await onChanged() } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const test = () => act(async () => {
    setResult(null)
    setTesting(true)
    try { setResult(await api.testLlmProvider(p.id)) } finally { setTesting(false) }
  })
  const toggle = () => {
    if (!p.enabled && !window.confirm(`${p.name} 제공사를 켤까요?\n\n${p.external_transfer_notice}`)) return
    void act(async () => { await api.updateLlmProvider(p.id, { enabled: !p.enabled }) })
  }
  const replaceKey = (e: FormEvent) => {
    e.preventDefault()
    if (!newKey) return
    void act(async () => {
      await api.updateLlmProvider(p.id, { api_key: newKey })
      setNewKey(null)
      setResult(null)
      onNotice(`${p.name} 의 키를 바꿨습니다. 연결 테스트를 다시 하세요.`)
    })
  }
  const remove = () => {
    if (!window.confirm(`${p.name} 제공사를 삭제할까요? 저장한 키가 지워지고, 이 제공사의 모델을 쓰는 용도 지정이 해제됩니다.`)) return
    void act(async () => {
      const { cleared_roles } = await api.deleteLlmProvider(p.id)
      const names = cleared_roles.map((r) => ROLES.find((x) => x.role === r)?.name ?? r).join(', ')
      onNotice(`${p.name} 제공사를 삭제했습니다.${names ? ` 용도 지정이 해제되었습니다: ${names}` : ''}`)
    })
  }

  return (
    <li className="item">
      <div className="item-main">
        <span className="item-title">{p.name} <span className={`pill ${p.enabled ? 'tone-good' : 'tone-warn'}`}>{p.enabled ? '켜짐' : '꺼짐'}</span></span>
        <span className="item-meta">{kindLabel} · {p.base_url}</span>
        <span className="item-meta">API 키 •••••••• (지문 {p.key_fingerprint})</span>
        {(p.allow_patterns.length > 0 || p.deny_patterns.length > 0) && (
          <span className="item-meta">허용 {p.allow_patterns.join(', ') || '전체'} · 차단 {p.deny_patterns.join(', ') || '없음'}</span>
        )}
        <span className="item-meta">
          {p.last_test_status === 'ok' ? `마지막 테스트 성공 · 모델 ${p.models.length}개`
            : p.last_test_status === 'error' ? `마지막 테스트 실패 · ${p.last_test_error}` : '연결 테스트 전'}
        </span>
      </div>
      <div className="item-actions">
        <button type="button" aria-label={`연결 테스트: ${p.name}`} disabled={busy} onClick={test}>{testing ? '테스트 중…' : '연결 테스트'}</button>
        <button type="button" aria-label={`${p.enabled ? '끄기' : '켜기'}: ${p.name}`} disabled={busy} onClick={toggle}>{p.enabled ? '끄기' : '켜기'}</button>
        <button type="button" aria-label={`키 교체: ${p.name}`} aria-expanded={newKey !== null} disabled={busy}
          onClick={() => setNewKey(newKey === null ? '' : null)}>키 교체</button>
        <button type="button" aria-label={`삭제: ${p.name}`} disabled={busy} onClick={remove}>삭제</button>
      </div>
      {newKey !== null && (
        <form onSubmit={replaceKey} className="field-row" style={{ flexBasis: '100%' }}>
          <div className="field">
            <label htmlFor={`llm-key-${p.id}`}>{p.name} 새 API 키</label>
            <input id={`llm-key-${p.id}`} type="password" autoComplete="new-password" required maxLength={2000} autoFocus
              value={newKey} onChange={(e) => setNewKey(e.target.value)} />
          </div>
          <button type="submit" className="btn-primary" disabled={busy || !newKey}>새 키 저장</button>
        </form>
      )}
      {result && (result.ok
        ? <p role="status" className="note" style={{ flexBasis: '100%' }}>연결 성공 · 모델 {result.models.length}개</p>
        : <p role="alert" className="error" style={{ flexBasis: '100%' }}>연결 실패: {result.error}</p>)}
      {error && <p role="alert" className="error" style={{ flexBasis: '100%' }}>{error}</p>}
    </li>
  )
}

function Roles({ roles, models, onChanged }: { roles: LlmRoles; models: LlmModelRow[]; onChanged: () => Promise<void> }) {
  const [drafts, setDrafts] = useState<Partial<Record<LlmRole, string>>>({})
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')
  const value = (r: LlmRole) => drafts[r] ?? roles[r]?.model_id ?? ''
  // 서버는 모델 ID 만 받고, 같은 ID 가 여러 제공사에 있으면 이름순 첫 번째를 쓴다. 목록도 그 순서라 첫 항목만 남긴다.
  const options = models.filter((m, i) => models.findIndex((x) => x.model_id === m.model_id) === i)
  const warning = crossWarning(value('main_judge'), value('cross_judge'), options)

  async function save(role: LlmRole, name: string) {
    const modelId = value(role)
    setBusy(true)
    setMsg('')
    setError('')
    try {
      const warnings = modelId ? (await api.setLlmRole(role, modelId)).warnings : (await api.clearLlmRole(role), [])
      await onChanged()
      setDrafts((d) => ({ ...d, [role]: undefined }))
      setMsg([`${name} 모델 지정을 ${modelId ? '저장' : '해제'}했습니다.`, ...warnings].join(' '))
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      {ROLES.map(({ role, name, hint }) => {
        const saved = roles[role]?.model_id
        const id = `llm-role-${role}`
        return (
          <div key={role} className="field">
            <label htmlFor={id}>{name} 모델</label>
            <div className="field-row">
              <select id={id} value={value(role)} aria-describedby={`${id}-help`}
                onChange={(e) => setDrafts((d) => ({ ...d, [role]: e.target.value }))}>
                <option value="">지정 안 함</option>
                {saved && !options.some((m) => m.model_id === saved) && <option value={saved}>{saved} (현재 목록에 없음)</option>}
                {options.map((m) => <option key={m.model_id} value={m.model_id}>{m.model_id} · {m.provider}</option>)}
              </select>
              <button type="button" aria-label={`저장: ${name} 모델`} disabled={busy || value(role) === (saved ?? '')}
                onClick={() => save(role, name)}>저장</button>
            </div>
            <span id={`${id}-help`} className="item-meta">{hint}</span>
            {role === 'cross_judge' && (
              <div role="status">{warning && <p className="note">⚠ {warning}</p>}</div>
            )}
          </div>
        )
      })}
      {msg && <p role="status" className="note">{msg}</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </>
  )
}
