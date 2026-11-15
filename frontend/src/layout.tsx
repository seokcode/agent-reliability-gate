// 화면 구성 공통 부품(2026-11-14, plan/2026-11-14_웹콘솔-화면구성-재설계-계획.md). 색은 index.css 토큰만 쓴다.
import type { ReactNode } from 'react'

export type Tone = 'accent' | 'good' | 'warn' | 'bad' | 'muted'

export function PageHeader({ eyebrow, title, desc, actions }: { eyebrow: string; title: string; desc?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-head">
      <div className="page-head-text">
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        {desc && <p className="page-desc">{desc}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  )
}

export function Panel({ title, id, aside, flush, className, children }: {
  title?: string; id?: string; aside?: ReactNode; flush?: boolean; className?: string; children: ReactNode
}) {
  return (
    <section className={['panel', flush ? 'flush' : '', className ?? ''].join(' ').trim()} aria-labelledby={title && id ? id : undefined}>
      {(title || aside) && (
        <div className="panel-head">
          {title && <h2 id={id}>{title}</h2>}
          {aside && <div className="panel-aside">{aside}</div>}
        </div>
      )}
      <div className="panel-body">{children}</div>
    </section>
  )
}

export function Split({ ratio = '1-1', children }: { ratio?: '1-1' | '2-3' | '3-2'; children: ReactNode }) {
  return <div className={`split split-${ratio}`}>{children}</div>
}

export function KpiGrid({ compact, children }: { compact?: boolean; children: ReactNode }) {
  return <div className={compact ? 'kpi-grid compact' : 'kpi-grid'}>{children}</div>
}

export function KpiCard({ label, value, sub, tone = 'accent', testId }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone; testId?: string }) {
  return (
    <div className={`kpi tone-${tone}`}>
      <p className="kpi-label">{label}</p>
      <p className="kpi-value" data-testid={testId}>{value}</p>
      {sub !== undefined && <p className="kpi-sub">{sub}</p>}
    </div>
  )
}

export function StatusTiles({ items }: { items: { key: string; chip: ReactNode; count: number }[] }) {
  return (
    <div className="tiles">
      {items.map((it) => (
        <div key={it.key} className={it.count === 0 ? 'tile zero' : 'tile'}>
          {it.chip}<span className="tile-count">{it.count}</span>
        </div>
      ))}
    </div>
  )
}

export function RankBars({ items }: { items: { name: string; count: number }[] }) {
  const max = Math.max(1, ...items.map((i) => i.count))
  return (
    <ol className="rank">
      {items.map((i) => (
        <li key={i.name}>
          <code title={i.name}>{i.name}</code>
          <span className="rank-track" aria-hidden="true"><span className="rank-fill" style={{ width: `${(i.count / max) * 100}%` }} /></span>
          <span className="rank-count">{i.count}건</span>
        </li>
      ))}
    </ol>
  )
}

export function Steps({ steps }: { steps: string[] }) {
  return (
    <ol className="steps">
      {steps.map((s, i) => <li key={s}><span className="num">{i + 1}</span>{s}</li>)}
    </ol>
  )
}

export function Callout({ tone = 'accent', title, children }: { tone?: 'accent' | 'good' | 'bad'; title: ReactNode; children?: ReactNode }) {
  return (
    <div className={`callout tone-${tone}`}>
      <p className="callout-title">{title}</p>
      {children && <div className="callout-body">{children}</div>}
    </div>
  )
}

export function EmptyLine({ children }: { children: ReactNode }) {
  return <p className="empty-line">{children}</p>
}
