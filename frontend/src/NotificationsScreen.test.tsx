import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import NotificationsScreen from './NotificationsScreen'
import { ApiError, api, type NotificationChannel, type NotificationDelivery } from './api'

const CHANNEL = (over: Partial<NotificationChannel> = {}): NotificationChannel => ({
  id: 'c1', kind: 'slack', name: 'ops', url_masked: 'https://hooks.slack.com/services/…', url_fingerprint: 'abcd1234',
  enabled: true, events: ['gate.fail'], last_delivery: null, ...over,
})
const DELIVERY = (over: Partial<NotificationDelivery> = {}): NotificationDelivery => ({
  id: 'd1', event: 'test', status: 'pending', attempts: 0, http_status: null, error: null, ...over,
})
const URL_ = 'https://hooks.slack.com/services/T/B/secret'

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'notificationMeta').mockResolvedValue({
    kinds: [
      { kind: 'slack', label: 'Slack', url_prefix: 'https://hooks.slack.com/services/' },
      { kind: 'discord', label: 'Discord', url_prefix: 'https://discord.com/api/webhooks/' },
      { kind: 'google_chat', label: 'Google Chat', url_prefix: 'https://chat.googleapis.com/v1/spaces/' },
    ],
    events: [{ event: 'gate.fail', label: '게이트 판정 실패' }, { event: 'gate.not_ready', label: '게이트 판정 불가(승인 필요)' }],
  })
  vi.spyOn(api, 'notificationChannels').mockResolvedValue([CHANNEL()])
  vi.spyOn(api, 'createNotificationChannel').mockResolvedValue(CHANNEL({ id: 'c2', name: 'team', kind: 'discord' }))
  vi.spyOn(api, 'updateNotificationChannel').mockResolvedValue(CHANNEL())
  vi.spyOn(api, 'deleteNotificationChannel').mockResolvedValue({ deleted: true })
  vi.spyOn(api, 'testNotificationChannel').mockResolvedValue(DELIVERY())
  vi.spyOn(api, 'notificationDeliveries').mockResolvedValue([DELIVERY({ status: 'sent', attempts: 1, http_status: 200 })])
})
afterEach(() => vi.restoreAllMocks())

const row = async () => (await screen.findByRole('cell', { name: 'ops' })).closest('tr')!

describe('NotificationsScreen', () => {
  it('목록에 마스킹된 URL, 구독 이벤트, 전송 기록 상태가 보인다', async () => {
    render(<NotificationsScreen />)
    const r = await row()
    expect(within(r).getByText('https://hooks.slack.com/services/…')).toBeInTheDocument()
    expect(within(r).getByText('게이트 판정 실패')).toBeInTheDocument()
    expect(within(r).getByText('전송 기록 없음')).toBeInTheDocument()
  })

  it('라벨로 입력해 채널을 추가하고, 저장 뒤 URL 입력칸을 비운다', async () => {
    render(<NotificationsScreen />)
    await row()
    await userEvent.selectOptions(screen.getByLabelText('종류'), 'discord')
    await userEvent.type(screen.getByLabelText('이름'), 'team')
    await userEvent.type(screen.getByLabelText('웹훅 URL'), 'https://discord.com/api/webhooks/1/x')
    await userEvent.click(screen.getByLabelText('게이트 판정 불가(승인 필요)'))      // 기본은 모두 선택: 하나를 끈다
    await userEvent.click(screen.getByRole('button', { name: '저장' }))
    expect(api.createNotificationChannel).toHaveBeenCalledWith({ kind: 'discord', name: 'team', url: 'https://discord.com/api/webhooks/1/x', events: ['gate.fail'] })
    await waitFor(() => expect(screen.getByLabelText('웹훅 URL')).toHaveValue(''))
    expect(api.testNotificationChannel).not.toHaveBeenCalled()
  })

  it('저장하고 테스트 전송: 결과를 기다려 HTTP 상태를 보여 준다', async () => {
    render(<NotificationsScreen pollMs={1} />)
    await row()
    await userEvent.type(screen.getByLabelText('이름'), 'team')
    await userEvent.type(screen.getByLabelText('웹훅 URL'), URL_)
    await userEvent.click(screen.getByRole('button', { name: '저장하고 테스트 전송' }))
    expect(await screen.findByText(/테스트 전송 성공 \(HTTP 200\)/)).toBeInTheDocument()
    expect(api.testNotificationChannel).toHaveBeenCalledWith('c2')
  })

  it('테스트 실패 사유를 그대로 알림(alert)으로 보여 준다. 키보드만으로 실행할 수 있다', async () => {
    vi.spyOn(api, 'notificationDeliveries').mockResolvedValue([DELIVERY({ status: 'failed', attempts: 1, http_status: 404, error: 'HTTP 404: no_service' })])
    render(<NotificationsScreen pollMs={1} />)
    await row()
    screen.getByRole('button', { name: 'ops 테스트 전송' }).focus()
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('테스트 전송 실패: HTTP 404: no_service')
  })

  it('서버의 한국어 오류를 보여 주고 입력은 지우지 않는다', async () => {
    vi.spyOn(api, 'createNotificationChannel').mockRejectedValue(new ApiError(422, '웹훅 URL 을 쓸 수 없다: 허용된 도메인이 아니다'))
    render(<NotificationsScreen />)
    await row()
    await userEvent.type(screen.getByLabelText('이름'), 'bad')
    await userEvent.type(screen.getByLabelText('웹훅 URL'), 'https://evil.example.com/x{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('허용된 도메인이 아니다')
    expect(screen.getByLabelText('이름')).toHaveValue('bad')
  })

  it('수정: URL 을 비워 두면 보내지 않는다(기존 URL 유지)', async () => {
    render(<NotificationsScreen />)
    await row()
    await userEvent.click(screen.getByRole('button', { name: 'ops 수정' }))
    expect(screen.getByLabelText('종류')).toBeDisabled()
    expect(screen.getByLabelText('웹훅 URL')).toHaveValue('')
    await userEvent.clear(screen.getByLabelText('이름'))
    await userEvent.type(screen.getByLabelText('이름'), 'ops2')
    await userEvent.click(screen.getByRole('button', { name: '저장' }))
    expect(api.updateNotificationChannel).toHaveBeenCalledWith('c1', { name: 'ops2', events: ['gate.fail'] })
  })

  it('켜기·끄기와 삭제(확인 후)', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
    render(<NotificationsScreen />)
    await row()
    await userEvent.click(screen.getByRole('checkbox', { name: 'ops 알림 켜기' }))
    expect(api.updateNotificationChannel).toHaveBeenCalledWith('c1', { enabled: false })
    await userEvent.click(screen.getByRole('button', { name: 'ops 삭제' }))
    expect(api.deleteNotificationChannel).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'ops 삭제' }))
    expect(api.deleteNotificationChannel).toHaveBeenCalledWith('c1')
    expect(confirm).toHaveBeenCalledTimes(2)
  })

  it('권한이 없으면 서버 메시지를 보여 준다', async () => {
    vi.spyOn(api, 'notificationChannels').mockRejectedValue(new ApiError(403, '플랫폼 관리자만 사용할 수 있다'))
    render(<NotificationsScreen />)
    expect(await screen.findByRole('alert')).toHaveTextContent('플랫폼 관리자만')
  })
})
