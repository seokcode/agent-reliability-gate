import { describe, expect, it } from 'vitest'
import { crossJudgeText } from './ApiApp'

describe('crossJudgeText (#262)', () => {
  it('shows off when no cross judge ran', () => {
    expect(crossJudgeText({ runner: 'deepeval' })).toBe('꺼짐')
  })
  it('says the model could not be called instead of looking enabled', () => {
    expect(crossJudgeText({ runner: 'deepeval', judge_cross_model: 'gpt-6-luna', cross_status: 'unavailable' }))
      .toBe('gpt-6-luna · 호출 불가(게이트웨이에 모델 없음)')
  })
  it('flags a same-provider cross judge', () => {
    expect(crossJudgeText({ runner: 'deepeval', judge_cross_model: 'solar-mini4', cross_status: 'ok', judge_cross_same_provider: true }))
      .toBe('solar-mini4 · 같은 제공사(독립성 약함)')
  })
})
