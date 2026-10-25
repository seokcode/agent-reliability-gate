import type { Comparison, IndexFile } from './types'

// 서비스 워커가 /data/* 를 NetworkFirst 로 캐시하므로, 오프라인이어도 마지막으로 받은 응답이 돌아온다.
// 응답이 캐시에서 왔는지는 알 수 없어, 마지막 성공 시각을 localStorage 에 기록해 '마지막으로 받은 시각'을 보여 준다.
const KEY = 'arg:lastFetch'

function remember(file: string) {
  try {
    const m = JSON.parse(localStorage.getItem(KEY) ?? '{}')
    m[file] = new Date().toISOString()
    localStorage.setItem(KEY, JSON.stringify(m))
  } catch {
    /* 저장소를 못 써도 화면은 동작해야 한다 */
  }
}

export function lastFetched(file: string): string | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? '{}')[file] ?? null
  } catch {
    return null
  }
}

async function getJson<T>(file: string): Promise<T> {
  const r = await fetch(`/data/${file}`, { cache: 'no-cache' })
  if (!r.ok) throw new Error(`${file}: HTTP ${r.status}`)
  const j = (await r.json()) as T
  // 오프라인이면 서비스 워커가 캐시에서 돌려준 것이므로 '받은 시각'을 갱신하지 않는다.
  if (navigator.onLine) remember(file)
  return j
}

export const loadIndex = () => getJson<IndexFile>('index.json')
export const loadComparison = (file: string) => getJson<Comparison>(file)
