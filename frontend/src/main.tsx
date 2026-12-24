import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import ApiApp from './ApiApp.tsx'
import { API_MODE } from './api.ts'

// VITE_ARG_API_URL 이 있으면("/" 는 같은 출처) API 모드, 없으면 정적 JSON 데모 모드(오프라인 시연용)다.
createRoot(document.getElementById('root')!).render(
  <StrictMode>{API_MODE ? <ApiApp /> : <App />}</StrictMode>,
)
