// ARG brand symbol: two gate pillars (primary) with a rising pass-through line (accent).
type BrandProps = { size?: number; title?: string }

export default function Brand({ size = 28, title }: BrandProps) {
  // Accessible when titled (role="img"), decorative otherwise (aria-hidden).
  const a11y = title ? { role: 'img' as const } : { 'aria-hidden': true as const }
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      strokeLinecap="round"
      strokeLinejoin="round"
      xmlns="http://www.w3.org/2000/svg"
      {...a11y}
    >
      {title ? <title>{title}</title> : null}
      {/* Gate pillars inherit text color via currentColor */}
      <path d="M9 5 V27 M23 5 V27" stroke="currentColor" strokeWidth="2.5" />
      {/* Rising pass-through line/arrow in brand accent */}
      <path d="M6 24 L26 8" stroke="var(--accent)" strokeWidth="2.5" />
      <path d="M19 8 H26 V15" stroke="var(--accent)" strokeWidth="2.5" />
    </svg>
  )
}
