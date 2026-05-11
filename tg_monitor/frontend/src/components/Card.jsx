export default function Card({ title, subtitle, actions, children, className = '', padded = true, scroll = false, maxH }) {
  return (
    <div className={`rounded-xl border border-ink-800 bg-ink-900/40 shadow-card overflow-hidden ${className}`}>
      {(title || actions) && (
        <div className="px-4 py-3 border-b border-ink-800/60 flex items-center gap-3">
          <div className="flex-1 min-w-0">
            {title && <div className="text-sm font-medium text-ink-100">{title}</div>}
            {subtitle && <div className="text-2xs text-ink-400 mt-0.5">{subtitle}</div>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </div>
      )}
      <div
        className={`${padded ? 'p-4' : ''} ${scroll ? 'overflow-auto' : ''}`}
        style={maxH ? { maxHeight: maxH } : undefined}
      >
        {children}
      </div>
    </div>
  )
}
