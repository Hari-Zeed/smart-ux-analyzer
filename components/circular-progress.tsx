'use client'

import { useId } from 'react'

interface CircularProgressProps {
  value: number
  max?: number
  size?: number
  strokeWidth?: number
  label?: string
  sublabel?: string
  color?: 'primary' | 'accent' | 'emerald'
}

export function CircularProgress({
  value,
  max = 100,
  size = 192,
  strokeWidth = 10,
  label,
  sublabel,
}: CircularProgressProps) {
  const gaugeId = useId()
  const clampedValue = Math.max(0, Math.min(max, Number.isFinite(value) ? value : 0))
  const radius = (size - strokeWidth) / 2
  const circumference = radius * 2 * Math.PI
  const strokeDashoffset = circumference - (clampedValue / max) * circumference

  const strokeClass =
    clampedValue >= 75
      ? 'text-primary'
      : clampedValue >= 50
      ? 'text-amber-600 dark:text-amber-400'
      : clampedValue > 0
      ? 'text-red-600 dark:text-red-400'
      : 'text-muted-foreground/40'

  return (
    <div className="flex flex-col items-center justify-center text-center">
      <div className="relative" style={{ width: size, height: size }}>
        <svg
          width={size}
          height={size}
          viewBox={`0 0 ${size} ${size}`}
          className="-rotate-90"
          role="img"
          aria-labelledby={gaugeId}
        >
          <title id={gaugeId}>Score {Math.round(clampedValue)} out of {max}</title>

          {/* Track circle */}
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="var(--border)"
            strokeWidth={strokeWidth}
          />

          {/* Progress arc */}
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="currentColor"
            strokeWidth={strokeWidth}
            strokeDasharray={circumference}
            strokeDashoffset={strokeDashoffset}
            strokeLinecap="round"
            className={`${strokeClass} transition-[stroke-dashoffset] duration-700 ease-out`}
          />
        </svg>

        {/* Center score readout */}
        <div className="absolute inset-0 flex flex-col items-center justify-center px-4">
          <div className="text-4xl font-semibold tracking-tight text-foreground tabular-metrics">
            {Math.round(clampedValue)}
          </div>
          {label && (
            <div className="text-xs font-medium text-muted-foreground mt-1">
              {label}
            </div>
          )}
        </div>
      </div>

      {sublabel && (
        <p className="text-xs text-muted-foreground mt-3 max-w-[240px] truncate" title={sublabel}>
          {sublabel}
        </p>
      )}
    </div>
  )
}
