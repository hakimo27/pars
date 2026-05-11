export default function BrandMark({ size = 36 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" xmlns="http://www.w3.org/2000/svg" className="shrink-0">
      <defs>
        <linearGradient id="hex-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#818cf8" />
          <stop offset="100%" stopColor="#4338ca" />
        </linearGradient>
        <filter id="hex-glow">
          <feGaussianBlur stdDeviation="1.2" result="b" />
          <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
        </filter>
      </defs>
      {/* outer hex */}
      <polygon
        points="20,3 35,11 35,29 20,37 5,29 5,11"
        fill="url(#hex-grad)"
        filter="url(#hex-glow)"
      />
      {/* inner cell highlight */}
      <polygon
        points="20,9 30,14 30,26 20,31 10,26 10,14"
        fill="none" stroke="rgba(255,255,255,0.25)" strokeWidth="1"
      />
      {/* H mark */}
      <g fill="#fff">
        <rect x="14" y="13" width="2.4" height="14" rx="1" />
        <rect x="23.6" y="13" width="2.4" height="14" rx="1" />
        <rect x="14" y="19" width="12" height="2.2" rx="1" />
      </g>
    </svg>
  )
}
