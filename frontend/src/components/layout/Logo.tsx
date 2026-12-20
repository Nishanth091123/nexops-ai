export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div aria-hidden className="grid size-9 place-items-center rounded-card bg-gradient-to-br from-primary to-ai text-white shadow-lg shadow-primary/30">
        <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M4 18V6l8 12V6" />
          <path d="M16 6l4 6-4 6" />
        </svg>
      </div>
      {!compact && (
        <div className="leading-tight">
          <p className="text-lg font-semibold tracking-tight">PraganyaDesk AI</p>
          <p className="text-[11px] text-text-muted">Smart IT support, powered by AI</p>
        </div>
      )}
    </div>
  )
}
