/** Логотип «СтартСтада»: голова коровы на фирменном зелёном скруглённом квадрате. */
export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-label="СтартСтада">
      <rect width="32" height="32" rx="9" fill="#5EC212" />
      {/* уши */}
      <ellipse cx="7.6" cy="13.2" rx="3.6" ry="2.3" fill="#fff" transform="rotate(-20 7.6 13.2)" />
      <ellipse cx="24.4" cy="13.2" rx="3.6" ry="2.3" fill="#fff" transform="rotate(20 24.4 13.2)" />
      {/* голова */}
      <path
        d="M10.2 9.2 Q16 6.6 21.8 9.2 Q24.4 10.8 24.2 14.8 Q23.9 19.8 20.6 22.4 L11.4 22.4 Q8.1 19.8 7.8 14.8 Q7.6 10.8 10.2 9.2 Z"
        fill="#fff"
      />
      {/* пятно */}
      <path d="M18.4 8.2 Q21.6 8 22 11 Q20.6 12.4 18.8 11.6 Q17.7 9.8 18.4 8.2 Z" fill="#141715" opacity="0.9" />
      {/* глаза */}
      <circle cx="12.4" cy="14.2" r="1.25" fill="#141715" />
      <circle cx="19.6" cy="14.2" r="1.25" fill="#141715" />
      {/* морда */}
      <ellipse cx="16" cy="20.6" rx="5.4" ry="3.9" fill="#DFF3CB" />
      <ellipse cx="13.9" cy="20.4" rx="1.05" ry="1.35" fill="#141715" />
      <ellipse cx="18.1" cy="20.4" rx="1.05" ry="1.35" fill="#141715" />
    </svg>
  )
}

export function LogoWordmark() {
  return (
    <span className="text-[17px] font-semibold tracking-tight text-ink">
      Старт<span className="text-brand">Стада</span>
    </span>
  )
}
