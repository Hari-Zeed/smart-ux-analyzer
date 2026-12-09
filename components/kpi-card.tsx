'use client'

import { LucideIcon } from 'lucide-react'
import { memo } from 'react'

interface KPICardProps {
  title: string
  value: string | number
  unit?: string
  icon: LucideIcon
  trend?: string
  note?: string
  color?: 'primary' | 'accent' | 'emerald' | 'amber'
  chartData?: number[]
}

function KPICardComponent({
  title,
  value,
  unit,
  icon: Icon,
  trend,
  note,
  chartData,
}: KPICardProps) {
  const hasChartData = Array.isArray(chartData) && chartData.length >= 2
  const maxValue = hasChartData ? Math.max(...chartData, 1) : 1
  const lowerTrend = (trend || '').toLowerCase()

  const trendColor =
    lowerTrend.includes('↑') ||
    lowerTrend.includes('measured') ||
    lowerTrend.includes('saved') ||
    lowerTrend.includes('avg')
      ? 'text-emerald-700 dark:text-emerald-400'
      : lowerTrend.includes('estimate') ||
        lowerTrend.includes('html') ||
        lowerTrend.includes('no data') ||
        lowerTrend.includes('audit')
      ? 'text-amber-700 dark:text-amber-400'
      : 'text-red-700 dark:text-red-400'

  return (
    <div className="surface-card p-5 flex flex-col justify-between">
      <div className={`flex items-start justify-between gap-3 ${hasChartData ? 'mb-4' : ''}`}>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium text-muted-foreground tracking-wide uppercase truncate">
            {title}
          </p>
          <div className="flex items-baseline gap-1.5 mt-2">
            <span className="text-3xl font-semibold tracking-tight text-foreground tabular-metrics">
              {value}
            </span>
            {unit && (
              <span className="text-xs font-medium text-muted-foreground tabular-metrics">
                {unit}
              </span>
            )}
          </div>
          {trend && (
            <p className={`text-xs font-medium mt-2 truncate ${trendColor}`}>
              {trend}
            </p>
          )}
          {note && (
            <p className="text-[11px] text-muted-foreground leading-snug mt-1">
              {note}
            </p>
          )}
        </div>

        <div
          className="w-9 h-9 rounded-md bg-accent text-accent-foreground border border-border flex items-center justify-center flex-shrink-0"
          aria-hidden="true"
        >
          <Icon className="w-4 h-4" />
        </div>
      </div>

      {/* Mini chart only when real multi-point history data is supplied */}
      {hasChartData && (
        <div
          className="h-10 flex items-end gap-1.5 pt-2 border-t border-border/60"
          aria-label={`${title} history trend`}
        >
          {chartData!.map((point, idx) => (
            <div
              key={idx}
              className="flex-1 rounded-t-[2px] bg-primary transition-all duration-300"
              style={{
                height: `${Math.max(10, (point / maxValue) * 100)}%`,
                opacity: 0.45 + (point / maxValue) * 0.55,
              }}
              title={`${point}`}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export const KPICard = memo(KPICardComponent)
