import { afterEach, expect, test, vi } from 'vitest'

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules() })

async function load(value: string) {
  vi.stubEnv('VITE_ARG_API_URL', value)
  vi.resetModules()
  return import('./api')
}

test('"/" 는 같은 출처의 API 를 쓰는 콘솔 모드다(어느 호스트에서나 같은 이미지)', async () => {
  const m = await load('/')
  expect(m.API_MODE).toBe(true)
  expect(m.API_URL).toBe('')
})

test('주소를 주면 그 주소를 쓰고, 비우면 정적 데모 모드다', async () => {
  expect(await load('http://127.0.0.1:18000/')).toMatchObject({ API_MODE: true, API_URL: 'http://127.0.0.1:18000' })
  expect(await load('')).toMatchObject({ API_MODE: false, API_URL: '' })
})
