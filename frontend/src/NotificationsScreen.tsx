// 알림 채널 설정(#323): 웹훅 URL 을 붙여 넣어 Slack·Discord·Google Chat 을 연동한다. 플랫폼 관리자용.
// URL 은 비밀값이라 저장 뒤에는 서버가 다시 내려주지 않는다(수정할 때 새로 입력).
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, api, type NotificationChannel, type NotificationMeta } from './api'
import { EmptyLine, PageHeader, Panel, Split } from './layout'

const errText = (e: unknown) => (e instanceof ApiError ? `${e.message} (HTTP ${e.status})` : e instanceof Error ? e.message : String(e))
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))
const POLLS = 20

interface Form { id: string | null; kind: string; name: string; url: string; events: string[] }
type Msg = { tone: 'good' | 'bad'; text: string } | null

export default function NotificationsScreen({ pollMs = 1000 }: { pollMs?: number }) {
  const [meta, setMeta] = useState<NotificationMeta | null>(null)
  const [rows, setRows] = useState<NotificationChannel[] | null>(null)
  const [form, setForm] = useState<Form | null>(null)
  const [loadError, setLoadError] = useState('')
  const [msg, setMsg] = useState<Msg>(null)
  const [busy, setBusy] = useState(false)

  const blank = (m: NotificationMeta): Form => ({ id: null, kind: m.kinds[0]?.kind ?? '', name: '', url: '', events: m.events.map((e) => e.event) })
  const reload = useCallback(() => api.notificationChannels().then(setRows), [])

  useEffect(() => {
    let live = true
    Promise.all([api.notificationMeta(), api.notificationChannels()]).then(([m, c]) => {
      if (!live) return
      setMeta(m); setRows(c); setForm(blank(m))
    }).catch((e) => { if (live) setLoadError(errText(e)) })
    return () => { live = false }
  }, [])

  const kindLabel = (k: string) => meta?.kinds.find((x) => x.kind === k)?.label ?? k
  const eventLabel = (ev: string) => meta?.events.find((x) => x.event === ev)?.label ?? ev

  // 버튼 동작 공통: 중복 클릭을 막고, 오류는 한 곳에 보여 준다.
  const act = async (fn: () => Promise<void>) => {
    setBusy(true); setMsg(null)
    try { await fn() } catch (e) { setMsg({ tone: 'bad', text: errText(e) }) } finally { setBusy(false) }
  }

  // 서버는 요청 안에서 보내지 않는다: 대기열에 넣고 결과가 나올 때까지 조회한다.
  const sendTest = async (ch: NotificationChannel) => {
    setMsg({ tone: 'good', text: `${ch.name}: 테스트 전송 중…` })
    const queued = await api.testNotificationChannel(ch.id)
    let d = queued
    for (let i = 0; i < POLLS && d.status === 'pending'; i++) {
      await sleep(pollMs)
      d = (await api.notificationDeliveries(ch.id)).find((x) => x.id === queued.id) ?? d
    }
    await reload()
    if (d.status === 'sent') setMsg({ tone: 'good', text: `${ch.name}: 테스트 전송 성공 (HTTP ${d.http_status})` })
    else if (d.status === 'pending') setMsg({ tone: 'bad', text: `${ch.name}: 아직 전송되지 않았습니다. 잠시 뒤 '마지막 전송'을 확인하세요.` })
    else setMsg({ tone: 'bad', text: `${ch.name}: 테스트 전송 실패: ${d.error ?? '원인을 알 수 없습니다'}` })
  }

  const save = (thenTest: boolean) => act(async () => {
    if (!form || !meta) return
    const saved = form.id
      ? await api.updateNotificationChannel(form.id, { name: form.name.trim(), events: form.events, ...(form.url.trim() ? { url: form.url.trim() } : {}) })
      : await api.createNotificationChannel({ kind: form.kind, name: form.name.trim(), url: form.url.trim(), events: form.events })
    setForm(blank(meta))
    await reload()
    if (thenTest) await sendTest(saved)
    else setMsg({ tone: 'good', text: `${saved.name} 저장했습니다.` })
  })

  const onSubmit = (e: FormEvent) => { e.preventDefault(); void save(false) }

  const remove = (ch: NotificationChannel) => {
    if (!window.confirm(`알림 채널 '${ch.name}' 을 삭제할까요? 대기 중인 알림도 함께 지워집니다.`)) return
    void act(async () => {
      await api.deleteNotificationChannel(ch.id)
      if (form?.id === ch.id && meta) setForm(blank(meta))
      await reload()
    })
  }

  const ready = !!form && !!form.name.trim() && (!!form.id || !!form.url.trim())
  const prefix = meta?.kinds.find((k) => k.kind === form?.kind)?.url_prefix ?? ''

  return (
    <div className="stack">
      <PageHeader eyebrow="NOTIFICATIONS" title="알림" desc="웹훅 URL 을 붙여 넣으면 게이트 판정을 Slack·Discord·Google Chat 으로 알립니다." />
      {loadError && <p role="alert" className="error">{loadError}</p>}
      {msg && <p role={msg.tone === 'bad' ? 'alert' : 'status'} className={`policy-msg tone-${msg.tone}`}>{msg.text}</p>}
      {meta && form && (
        <Split ratio="2-3">
          <Panel title={form.id ? '채널 수정' : '채널 추가'} id="notify-form">
            <form onSubmit={onSubmit} aria-labelledby="notify-form">
              <div className="field">
                <label htmlFor="notify-kind">종류</label>
                <select id="notify-kind" value={form.kind} disabled={!!form.id} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
                  {meta.kinds.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor="notify-name">이름</label>
                <input id="notify-name" type="text" required maxLength={80} value={form.name} placeholder="예: 운영 알림"
                  onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </div>
              <div className="field">
                <label htmlFor="notify-url">웹훅 URL</label>
                <input id="notify-url" type="url" required={!form.id} autoComplete="off" spellCheck={false} value={form.url}
                  placeholder={`${prefix}…`} aria-describedby="notify-url-help" onChange={(e) => setForm({ ...form, url: e.target.value })} />
                <span id="notify-url-help" className="note">
                  {form.id ? '바꿀 때만 입력합니다. 비워 두면 기존 URL 을 유지합니다.' : '암호화해 저장하며 다시 표시하지 않습니다.'}
                </span>
              </div>
              <fieldset className="notify-events">
                <legend>받을 이벤트</legend>
                <ul className="check-list">
                  {meta.events.map((ev) => (
                    <li key={ev.event}><label>
                      <input type="checkbox" checked={form.events.includes(ev.event)}
                        onChange={() => setForm({ ...form, events: form.events.includes(ev.event) ? form.events.filter((x) => x !== ev.event) : [...form.events, ev.event] })} />
                      <span>{ev.label}</span>
                    </label></li>
                  ))}
                </ul>
              </fieldset>
              <button type="submit" className="btn-primary" disabled={busy || !ready}>저장</button>
              <button type="button" disabled={busy || !ready} onClick={() => void save(true)}>저장하고 테스트 전송</button>
              {form.id && <button type="button" disabled={busy} onClick={() => setForm(blank(meta))}>취소</button>}
            </form>
          </Panel>
          <Panel title="등록된 채널" id="notify-list" flush={!!rows?.length}>
            {!rows?.length ? <EmptyLine>등록된 알림 채널이 없습니다.</EmptyLine> : (
              <div className="scroll">
                <table className="cases">
                  <thead><tr><th>이름</th><th>종류</th><th>URL</th><th>이벤트</th><th>마지막 전송</th><th>켜짐</th><th>작업</th></tr></thead>
                  <tbody>
                    {rows.map((ch) => (
                      <tr key={ch.id}>
                        <td>{ch.name}</td>
                        <td className="nowrap">{kindLabel(ch.kind)}</td>
                        <td><code>{ch.url_masked}</code></td>
                        <td>{ch.events.length ? ch.events.map((ev) => <div key={ev}>{eventLabel(ev)}</div>) : <span className="muted">없음</span>}</td>
                        <td>
                          {!ch.last_delivery ? <span className="muted">전송 기록 없음</span> : (
                            <>
                              <span className={`pill ${ch.last_delivery.status === 'ok' ? 'tone-good' : 'tone-bad'}`}>{ch.last_delivery.status === 'ok' ? '성공' : '실패'}</span>
                              {ch.last_delivery.at && <div className="nowrap muted">{new Date(ch.last_delivery.at).toLocaleString('ko-KR')}</div>}
                              {ch.last_delivery.error && <div className="muted">{ch.last_delivery.error}</div>}
                            </>
                          )}
                        </td>
                        <td>
                          <input type="checkbox" aria-label={`${ch.name} 알림 켜기`} checked={ch.enabled} disabled={busy}
                            onChange={() => void act(async () => { await api.updateNotificationChannel(ch.id, { enabled: !ch.enabled }); await reload() })} />
                        </td>
                        <td className="nowrap">
                          <button type="button" aria-label={`${ch.name} 테스트 전송`} disabled={busy} onClick={() => void act(() => sendTest(ch))}>테스트</button>
                          <button type="button" aria-label={`${ch.name} 수정`} disabled={busy}
                            onClick={() => { setMsg(null); setForm({ id: ch.id, kind: ch.kind, name: ch.name, url: '', events: ch.events }) }}>수정</button>
                          <button type="button" aria-label={`${ch.name} 삭제`} disabled={busy} onClick={() => remove(ch)}>삭제</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </Split>
      )}
    </div>
  )
}
