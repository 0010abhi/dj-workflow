import { useState } from 'react'

export function Stars(props: { value: number; onChange: (v: number) => void; small?: boolean }) {
  const [hover, setHover] = useState<number | null>(null)
  const shown = hover ?? props.value
  return (
    <span className={`stars ${props.small ? 'small' : ''}`} onMouseLeave={() => setHover(null)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          className={n <= shown ? 'on' : ''}
          onMouseEnter={() => setHover(n)}
          // clicking the current rating clears it
          onClick={() => props.onChange(n === props.value ? 0 : n)}
          aria-label={`${n} star${n > 1 ? 's' : ''}`}
        >
          ★
        </button>
      ))}
    </span>
  )
}
