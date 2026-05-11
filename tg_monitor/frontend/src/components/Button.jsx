const VARIANTS = {
  primary: 'bg-brand-600 hover:bg-brand-500 text-white shadow-glow-brand',
  secondary: 'bg-ink-800 hover:bg-ink-700 text-ink-100 border border-ink-700',
  ghost: 'text-ink-300 hover:text-ink-100 hover:bg-ink-800/60',
  danger: 'bg-rose-700 hover:bg-rose-600 text-white',
  success: 'bg-emerald-700 hover:bg-emerald-600 text-white',
  warning: 'bg-amber-700 hover:bg-amber-600 text-white',
}

const SIZES = {
  xs: 'px-2 py-0.5 text-2xs',
  sm: 'px-2.5 py-1 text-xs',
  md: 'px-3 py-1.5 text-sm',
  lg: 'px-4 py-2 text-sm',
}

export default function Button({
  children, onClick, type = 'button', disabled, busy,
  variant = 'secondary', size = 'md', className = '', icon, ...rest
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled || busy}
      className={`inline-flex items-center justify-center gap-1.5 rounded-md font-medium
                  transition-all disabled:opacity-50 disabled:cursor-not-allowed
                  ${VARIANTS[variant] || VARIANTS.secondary}
                  ${SIZES[size] || SIZES.md} ${className}`}
      {...rest}
    >
      {busy ? <span className="inline-block w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" /> : icon}
      {children}
    </button>
  )
}
