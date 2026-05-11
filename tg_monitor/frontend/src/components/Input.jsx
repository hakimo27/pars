export function Input({ label, hint, error, className = '', ...rest }) {
  return (
    <label className="block">
      {label && <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1 font-medium">{label}</div>}
      <input
        {...rest}
        className={`w-full px-3 py-2 bg-ink-950 border rounded-md text-sm text-ink-100
                    placeholder:text-ink-500 focus:border-brand-500 focus:outline-none
                    transition-colors ${error ? 'border-rose-500/60' : 'border-ink-700'} ${className}`}
      />
      {hint && !error && <div className="text-2xs text-ink-500 mt-1">{hint}</div>}
      {error && <div className="text-2xs text-rose-400 mt-1">{error}</div>}
    </label>
  )
}

export function Select({ label, hint, children, className = '', ...rest }) {
  return (
    <label className="block">
      {label && <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1 font-medium">{label}</div>}
      <select
        {...rest}
        className={`w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100
                    focus:border-brand-500 focus:outline-none transition-colors ${className}`}
      >
        {children}
      </select>
      {hint && <div className="text-2xs text-ink-500 mt-1">{hint}</div>}
    </label>
  )
}

export function Textarea({ label, hint, error, className = '', ...rest }) {
  return (
    <label className="block">
      {label && <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1 font-medium">{label}</div>}
      <textarea
        {...rest}
        className={`w-full px-3 py-2 bg-ink-950 border rounded-md text-sm text-ink-100
                    placeholder:text-ink-500 focus:border-brand-500 focus:outline-none
                    transition-colors resize-y ${error ? 'border-rose-500/60' : 'border-ink-700'} ${className}`}
      />
      {hint && !error && <div className="text-2xs text-ink-500 mt-1">{hint}</div>}
      {error && <div className="text-2xs text-rose-400 mt-1">{error}</div>}
    </label>
  )
}
