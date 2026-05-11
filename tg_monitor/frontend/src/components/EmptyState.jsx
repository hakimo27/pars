export default function EmptyState({ icon = '·', title, hint, action }) {
  return (
    <div className="text-center py-10 px-6">
      <div className="text-4xl text-ink-600 mb-2">{icon}</div>
      {title && <div className="text-sm font-medium text-ink-200">{title}</div>}
      {hint && <div className="text-2xs text-ink-400 mt-1 max-w-sm mx-auto">{hint}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
