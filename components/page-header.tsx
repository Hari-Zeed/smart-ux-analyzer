import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

interface PageHeaderProps {
  title: string
  description?: string
  actions?: ReactNode
  badge?: ReactNode
  leading?: ReactNode
  className?: string
}

export function PageHeader({
  title,
  description,
  actions,
  badge,
  leading,
  className,
}: PageHeaderProps) {
  return (
    <header
      className={cn(
        'flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between border-b border-border pb-5',
        className,
      )}
    >
      <div className="flex items-start gap-3 min-w-0">
        {leading && <div className="mt-0.5 flex-shrink-0">{leading}</div>}
        <div className="min-w-0 space-y-1">
          <div className="flex items-center flex-wrap gap-2.5">
            <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-foreground">
              {title}
            </h1>
            {badge}
          </div>
          {description && (
            <p className="text-sm text-muted-foreground leading-relaxed break-words">
              {description}
            </p>
          )}
        </div>
      </div>

      {actions && (
        <div className="flex items-center flex-wrap gap-2.5 flex-shrink-0">
          {actions}
        </div>
      )}
    </header>
  )
}
