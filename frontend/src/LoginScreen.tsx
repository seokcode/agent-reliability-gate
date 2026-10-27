// 콘솔 로그인 화면(#83): 이메일/비밀번호 세션 로그인 + API 토큰(기계·CI용) 보조 옵션.
import { useId, useState, type FormEvent } from 'react'
import { authLogin, setToken } from './api'
import { OnboardingGuide, TokenHelp } from './ApiApp'
import './index.css'

export default function LoginScreen({ onAuthed }: { onAuthed: () => void }) {
  const id = useId()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [token, setTok] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    try { await authLogin(email.trim(), password); onAuthed() }
    catch (err) { setError(err instanceof Error ? err.message : String(err)); setBusy(false) }
  }

  return (
    <div className="app">
      <header><div><h1>ARG · Agent Reliability Gate</h1><p className="muted">계정으로 로그인하세요.</p></div></header>
      <main id="main">
        <OnboardingGuide />
        <div className="auth">
          <form className="auth-card" onSubmit={submit} aria-describedby={error ? `${id}-err` : undefined}>
            <div className="field">
              <label htmlFor={`${id}-email`}>이메일</label>
              <input id={`${id}-email`} type="email" autoComplete="username" placeholder="you@example.com" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor={`${id}-pw`}>비밀번호</label>
              <input id={`${id}-pw`} type="password" autoComplete="current-password" placeholder="••••••••" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            {error && <p id={`${id}-err`} role="alert" className="error">{error}</p>}
            <button type="submit" className="btn-primary" disabled={busy || !email || !password}>{busy ? '로그인 중…' : '로그인'}</button>
          </form>

          <details className="auth-alt">
            <summary>API 토큰으로 로그인 (CI·자동화용)</summary>
            <div className="auth-alt-body">
              <p className="muted" style={{ marginTop: 0 }}>사람 로그인이 아니라 CI/자동화가 쓰는 키입니다. 로그인 후 설정에서 발급할 수 있습니다.</p>
              <form onSubmit={(e) => { e.preventDefault(); setToken(token); onAuthed() }}>
                <div className="field">
                  <label htmlFor={`${id}-tok`}>API 토큰</label>
                  <input id={`${id}-tok`} type="password" autoComplete="off" placeholder="arg_..." value={token} onChange={(e) => setTok(e.target.value)} />
                </div>
                <button type="submit" className="btn-primary" disabled={!token}>연결</button>
              </form>
              <TokenHelp />
            </div>
          </details>
        </div>
      </main>
    </div>
  )
}
