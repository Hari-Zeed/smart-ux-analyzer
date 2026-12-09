'use client'

import { cn } from '@/lib/utils'

interface BrandMarkProps {
  compact?: boolean
  className?: string
  subtitle?: string
}

export function BrandMark({ compact = false, className, subtitle }: BrandMarkProps) {
  return (
    <div className={cn('flex items-center gap-2.5 min-w-0', className)}>
      <div
        className="w-8 h-8 rounded-md bg-primary text-primary-foreground flex items-center justify-center flex-shrink-0 border border-primary/20"
        aria-hidden="true"
      >
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
          <rect x="2.25" y="2.25" width="13.5" height="13.5" rx="2.5" stroke="currentColor" strokeWidth="1.5" />
          <path d="M5.5 11.5V8.5M9 11.5V6M12.5 11.5V9.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
      </div>
      {!compact && (
        <div className="min-w-0 leading-tight">
          <span className="block font-semibold text-sm tracking-tight text-foreground truncate">
            Smart UX
          </span>
          {subtitle && (
            <span className="block text-[11px] text-muted-foreground truncate">
              {subtitle}
            </span>
          )}
        </div>
      )}
    </div>
  )
}
