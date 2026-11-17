// 콘솔 로그인 화면(#83, #113): 아이디(또는 이메일)/비밀번호 세션 로그인.
// API 토큰(CI·자동화용)은 사람이 웹에서 붙여넣는 흐름이 아니라, 로그인 후 'API 키' 탭에서 발급한다 — 로그인 화면에서 제거(#113).
import { useId, useState, type FormEvent } from 'react'
import { authLogin, type Me } from './api'
import { OnboardingGuide } from './ApiApp'
import Brand from './Brand'
import './index.css'

export default function LoginScreen({ onAuthed }: { onAuthed: (me: Me) => void }) {
  const id = useId()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    try { onAuthed(await authLogin(email.trim(), password)) }
    catch (err) { setError(err instanceof Error ? err.message : String(err)); setBusy(false) }
  }

  return (
    <div className="login-page">
      <div className="login-grid">
        <section className="login-intro" aria-labelledby="brand-h">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true"><Brand size={30} /></span>
            <div>
              <h1 id="brand-h">Agent Reliability Gate</h1>
              <p className="muted">AI 모델·프롬프트 변경을 품질 회귀 없이 릴리스하도록 막는 게이트</p>
            </div>
          </div>
          <OnboardingGuide />
        </section>

        <section className="login-panel" aria-labelledby="login-h">
          <div className="auth-card">
            <h2 id="login-h">로그인</h2>
            <p className="muted auth-sub">계정으로 로그인하세요.</p>
            <form onSubmit={submit} aria-describedby={error ? `${id}-err` : undefined}>
              <div className="field">
                <label htmlFor={`${id}-email`}>아이디 또는 이메일</label>
                <input id={`${id}-email`} type="text" autoComplete="username" autoFocus placeholder="admin"
                       required value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor={`${id}-pw`}>비밀번호</label>
                <div className="input-affix">
                  <input id={`${id}-pw`} type={showPw ? 'text' : 'password'} autoComplete="current-password"
                         placeholder="••••••••" required value={password} onChange={(e) => setPassword(e.target.value)} />
                  <button type="button" className="affix-btn" aria-pressed={showPw}
                          aria-label={showPw ? '비밀번호 숨기기' : '비밀번호 표시'} onClick={() => setShowPw((v) => !v)}>
                    {showPw ? '숨기기' : '표시'}
                  </button>
                </div>
              </div>
              {error && <p id={`${id}-err`} role="alert" className="error">{error}</p>}
              <button type="submit" className="btn-primary btn-block" disabled={busy || !email || !password}>
                {busy ? '로그인 중…' : '로그인'}
              </button>
            </form>
            <p className="note auth-hint">
              CI·자동화용 API 토큰은 로그인 후 <strong>API 키</strong> 탭에서 발급합니다.
            </p>
          </div>
        </section>
      </div>
    </div>
  )
}
