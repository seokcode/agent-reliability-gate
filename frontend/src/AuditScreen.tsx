import { useEffect, useState } from 'react'
import { api } from './api'
import type { AuditRow } from './api'

const PAGE = 50
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** 감사 기록(approver 이상, 읽기 전용): 승인·결정·예외 승인·실행 상태 변화 등 누가 언제 무엇을 했는지. */
export default function AuditScreen({ slug }: { slug: string }) {
  const [rows, setRows] = useState<AuditRow[] | null>(null)
  const [error, setError] = useState('')
  const [offset, setOffset] = useState(0)
  const [filter, setFilter] = useState('')

  useEffect(() => {
    let live = true
    setRows(null)
    api.audit(slug, PAGE, offset).then((r) => { if (live) { setRows(r); setError('') } }).catch((e) => live && setError(errText(e)))
    return () => { live = false }
  }, [slug, offset])

  const shown = (rows ?? []).filter((r) => !filter || r.action.includes(filter) || r.actor.includes(filter))
  return (
    <section aria-labelledby="audit-h">
      <h2 id="audit-h">감사 기록</h2>
      <p className="muted">승인·결정·예외 승인·실행 상태 변화를 시간 역순으로 보여 줍니다. 비밀값·응답 본문은 기록하지 않습니다.</p>
      {error && <p role="alert" className="error">{error}</p>}
      <label>거르기 <input aria-label="동작 또는 주체로 거르기" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="예: decision, override, carol" /></label>
      {!rows && !error && <p role="status" className="muted">불러오는 중…</p>}
      <div className="scroll"><table className="cases">
        <thead><tr><th>시각</th><th>주체</th><th>동작</th><th>대상</th><th>내용</th></tr></thead>
        <tbody>
          {shown.map((r) => (
            <tr key={r.id}>
              <td className="nowrap">{new Date(r.at).toLocaleString('ko-KR')}</td>
              <td>{r.actor}</td>
              <td><code>{r.action}</code></td>
              <td>{r.target_type}{r.target_id ? ` · ${r.target_id.slice(0, 8)}` : ''}</td>
              <td className="muted">{r.detail ? Object.entries(r.detail).map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`).join(' · ') : ''}</td>
            </tr>
          ))}
          {rows && shown.length === 0 && <tr><td colSpan={5} className="muted">{filter ? '이 쪽에서 맞는 기록이 없습니다(거르기는 지금 쪽에만 적용).' : '기록이 없습니다.'}</td></tr>}
        </tbody>
      </table></div>
      <div className="pager">
        <button onClick={() => setOffset(Math.max(0, offset - PAGE))} disabled={offset === 0}>이전</button>
        <button onClick={() => setOffset(offset + PAGE)} disabled={!rows || rows.length < PAGE}>다음</button>
      </div>
    </section>
  )
}
