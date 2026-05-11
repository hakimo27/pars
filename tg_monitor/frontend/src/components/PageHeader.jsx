import LiveDot from './LiveDot.jsx'

export default function PageHeader({ title, subtitle, badge, actions, children, live }) {
  return (
    <div className="flex items-start gap-4 flex-wrap pb-4 border-b border-ink-800/60 mb-4">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <h1 className="text-xl font-semibold text-ink-100 tracking-tight">{title}</h1>
          {badge && <span className="pill text-brand-300 border-brand-500/30 bg-brand-500/10">{badge}</span>}
          {live !== undefined && <LiveDot connected={live} />}
        </div>
        {subtitle && <p className="mt-0.5 text-sm text-ink-400">{subtitle}</p>}
        {children}
      </div>
      {actions && <div className="flex items-center gap-2 flex-wrap">{actions}</div>}
    </div>
  )
}
