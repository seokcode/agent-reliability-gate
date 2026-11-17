// 비밀번호 변경 화면(#313): 임시 비밀번호로 처음 로그인하면 다른 화면 대신 이 화면만 열린다. 변경 전에는 API 도 403 으로 막힌다.
import { useId, useState, type FormEvent } from 'react'
import { authChangePassword } from './api'
import Brand from './Brand'
import './index.css'

export const MIN_PASSWORD_CHARS = 8      // 서버(arg/api/passwords.py MIN_PASSWORD_CHARS)와 같은 값

export default function ChangePasswordScreen({ onDone, onLogout }: { onDone: () => void; onLogout: () => void }) {
  const id = useId()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const tooShort = next.length > 0 && next.length < MIN_PASSWORD_CHARS
  const mismatch = again.length > 0 && next !== again
  const ready = !!current && next.length >= MIN_PASSWORD_CHARS && next === again && next !== current

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready) return
    setBusy(true); setError('')
    try { await authChangePassword(current, next); onDone() }
    catch (err) { setError(err instanceof Error ? err.message : String(err)); setBusy(false) }
  }

  const type = showPw ? 'text' : 'password'
  return (
    <div className="login-page">
      <div className="login-grid">
        <section className="login-panel" aria-labelledby="pw-h">
          <div className="auth-card">
            <div className="brand">
              <span className="brand-mark" aria-hidden="true"><Brand size={30} /></span>
              <h2 id="pw-h">비밀번호를 변경하세요</h2>
            </div>
            <p className="muted auth-sub">임시 비밀번호로 로그인했습니다. 새 비밀번호로 바꾼 뒤에 사용할 수 있습니다.</p>
            <form onSubmit={submit} aria-describedby={error ? `${id}-err` : undefined}>
              <div className="field">
                <label htmlFor={`${id}-cur`}>현재(임시) 비밀번호</label>
                <input id={`${id}-cur`} type={type} autoComplete="current-password" autoFocus required
                       value={current} onChange={(e) => setCurrent(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor={`${id}-new`}>새 비밀번호 (최소 {MIN_PASSWORD_CHARS}자)</label>
                <input id={`${id}-new`} type={type} autoComplete="new-password" required aria-invalid={tooShort}
                       value={next} onChange={(e) => setNext(e.target.value)} />
                {tooShort && <p className="note" role="status">{MIN_PASSWORD_CHARS}자 이상이어야 합니다.</p>}
              </div>
              <div className="field">
                <label htmlFor={`${id}-again`}>새 비밀번호 확인</label>
                <div className="input-affix">
                  <input id={`${id}-again`} type={type} autoComplete="new-password" required aria-invalid={mismatch}
                         value={again} onChange={(e) => setAgain(e.target.value)} />
                  <button type="button" className="affix-btn" aria-pressed={showPw}
                          aria-label={showPw ? '비밀번호 숨기기' : '비밀번호 표시'} onClick={() => setShowPw((v) => !v)}>
                    {showPw ? '숨기기' : '표시'}
                  </button>
                </div>
                {mismatch && <p className="note" role="status">새 비밀번호가 서로 다릅니다.</p>}
              </div>
              {error && <p id={`${id}-err`} role="alert" className="error">{error}</p>}
              <button type="submit" className="btn-primary btn-block" disabled={busy || !ready}>
                {busy ? '변경 중…' : '비밀번호 변경'}
              </button>
            </form>
            <button type="button" className="btn-ghost btn-block" onClick={onLogout}>로그아웃</button>
          </div>
        </section>
      </div>
    </div>
  )
}
