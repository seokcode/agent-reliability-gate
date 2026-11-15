import { useEffect, useState } from 'react'
import { api } from './api'
import type { DatasetRow, RunRow } from './api'

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** 새 평가 실행(evaluator 이상). 'CI 결과 업로드용 예약'이면 클러스터 Job 을 띄우지 않고 실행 레코드만 만든다. */
export function NewRunForm({ slug, onDone }: { slug: string; onDone: () => void }) {
  const [datasets, setDatasets] = useState<DatasetRow[] | null>(null)
  const [datasetId, setDatasetId] = useState('')
  const [ref, setRef] = useState<'base' | 'head' | 'adhoc'>('head')
  const [model, setModel] = useState('')
  const [promptId, setPromptId] = useState('')
  const [repeats, setRepeats] = useState(3)
  const [judge, setJudge] = useState('')
  const [execute, setExecute] = useState(true)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    api.datasets(slug).then((d) => { if (live) { setDatasets(d); setDatasetId((cur) => cur || d[0]?.id || '') } }).catch((e) => live && setMsg(errText(e)))
    return () => { live = false }
  }, [slug])

  const valid = datasetId && model.trim() && promptId.trim() && repeats >= 1 && repeats <= 10
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!valid) return
    setBusy(true)
    try {
      const r = await api.createRun(slug, { dataset_id: datasetId, ref, model: model.trim(), prompt_id: promptId.trim(), repeats, judge: judge.trim() || null, execute })
      const head = execute ? '요청함 — 상태는 아래 목록에서 확인합니다' : `예약함 — CI 가 POST /v1/projects/${slug}/runs/${r.id}/result 로 결과를 올립니다(예약한 사람 또는 approver 만)`
      setMsg(r.warnings?.length ? `${head} · 주의: ${r.warnings.join(' · ')}` : head)
      onDone()
    } catch (err) { setMsg(errText(err)) } finally { setBusy(false) }
  }

  if (datasets && datasets.length === 0) return <p className="muted">데이터셋이 없어 실행을 만들 수 없습니다. 먼저 데이터셋을 등록하세요(API <code>POST /v1/projects/{slug}/datasets</code>).</p>
  return (
    <form className="run-form" onSubmit={submit} aria-label="새 실행">
      <h3>새 실행</h3>
      <label>데이터셋 <select aria-label="데이터셋" value={datasetId} onChange={(e) => setDatasetId(e.target.value)}>
        {(datasets ?? []).map((d) => <option key={d.id} value={d.id}>{d.name}@{d.version} ({d.n_cases}건){d.approved ? '' : ' · 미승인'}</option>)}
      </select></label>
      <label>ref <select aria-label="ref" value={ref} onChange={(e) => setRef(e.target.value as typeof ref)}>
        <option value="base">base</option><option value="head">head</option><option value="adhoc">adhoc</option>
      </select></label>
      <label>모델 <input aria-label="모델" value={model} onChange={(e) => setModel(e.target.value)} placeholder="예: solar-mini4" required /></label>
      <label>프롬프트 <input aria-label="프롬프트" value={promptId} onChange={(e) => setPromptId(e.target.value)} placeholder="예: ci_full" required /></label>
      <label>반복 <input aria-label="반복" type="number" min={1} max={10} value={repeats} onChange={(e) => setRepeats(Number(e.target.value))} /></label>
      <label>판정 모델 <input aria-label="판정 모델" value={judge} onChange={(e) => setJudge(e.target.value)} placeholder="비우면 기본값" /></label>
      <label className="check"><input type="checkbox" checked={!execute} onChange={(e) => setExecute(!e.target.checked)} /> CI 결과 업로드용으로 예약(클러스터에서 실행하지 않음)</label>
      <button type="submit" disabled={!valid || busy}>{execute ? '실행 요청' : '예약'}</button>
      {msg && <p role="status" className="muted">{msg}</p>}
    </form>
  )
}

/** 같은 데이터셋의 성공한 base·head 실행으로 비교를 만든다(evaluator 이상). */
export function NewComparisonForm({ slug, onDone }: { slug: string; onDone: (id: string) => void }) {
  const [runs, setRuns] = useState<RunRow[] | null>(null)
  const [base, setBase] = useState('')
  const [head, setHead] = useState('')
  const [msg, setMsg] = useState('')

  useEffect(() => {
    let live = true
    api.runs(slug).then((r) => { if (live) setRuns(r.filter((x) => x.status === 'succeeded')) }).catch((e) => live && setMsg(errText(e)))
    return () => { live = false }
  }, [slug])

  const label = (r: RunRow) => `${r.ref} · ${r.model} / ${r.prompt_id} · ${r.finished_at ? new Date(r.finished_at).toLocaleString('ko-KR') : r.id.slice(0, 8)}`
  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!base || !head || base === head) return
    try { const c = await api.createComparison(slug, base, head); setMsg(''); onDone(c.id) } catch (err) { setMsg(errText(err)) }
  }
  if (runs && runs.length < 2) return <p className="muted">비교하려면 성공한 실행이 2개 이상 필요합니다.</p>
  return (
    <form className="cmp-form" onSubmit={create} aria-label="비교 만들기">
      <label>base <select aria-label="base 실행" value={base} onChange={(e) => setBase(e.target.value)}>
        <option value="">선택</option>{(runs ?? []).map((r) => <option key={r.id} value={r.id}>{label(r)}</option>)}
      </select></label>
      <label>head <select aria-label="head 실행" value={head} onChange={(e) => setHead(e.target.value)}>
        <option value="">선택</option>{(runs ?? []).map((r) => <option key={r.id} value={r.id}>{label(r)}</option>)}
      </select></label>
      <button type="submit" disabled={!base || !head || base === head}>비교 만들기</button>
      {msg && <p role="alert" className="muted">{msg}</p>}
    </form>
  )
}
