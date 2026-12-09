'use client'

import type { ReactNode } from 'react'
import { Moon, Sun } from 'lucide-react'
import { BrandMark } from '@/components/brand-mark'
import { useTheme } from '@/components/theme-provider'

interface AuthShellProps {
  title: string
  subtitle: ReactNode
  icon?: ReactNode
  error?: string
  footer?: ReactNode
  children: ReactNode
}

export function AuthShell({
  title,
  subtitle,
  icon,
  error,
  footer,
  children,
}: AuthShellProps) {
  const { isDarkMode, toggleTheme } = useTheme()

  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col justify-between px-4 py-6 sm:px-6 lg:px-8">
      <div className="w-full max-w-md mx-auto flex items-center justify-between pt-1 pb-6">
        <BrandMark subtitle="Website Analytics" />
        <button
          type="button"
          onClick={toggleTheme}
          id="theme-toggle-btn"
          aria-label={`Switch to ${isDarkMode ? 'light' : 'dark'} mode`}
          title={`Switch to ${isDarkMode ? 'light' : 'dark'} mode`}
          className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-border bg-card text-foreground hover:bg-muted transition-colors"
        >
          {isDarkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>
      </div>

      <main className="w-full max-w-md mx-auto my-auto">
        <div className="surface-card p-6 sm:p-8 space-y-6">
          <div className="space-y-2">
            {icon && <div className="mb-3">{icon}</div>}
            <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-foreground">
              {title}
            </h1>
            <p className="text-sm text-muted-foreground leading-relaxed">{subtitle}</p>
          </div>

          {error && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-md border border-red-500/30 bg-red-500/10 px-3.5 py-2.5 text-xs sm:text-sm text-red-700 dark:text-red-300"
            >
              <span
                className="inline-flex w-4 h-4 rounded-full bg-red-500/20 text-red-600 dark:text-red-400 items-center justify-center text-[11px] font-bold flex-shrink-0 mt-0.5"
                aria-hidden="true"
              >
                !
              </span>
              <span className="leading-snug">{error}</span>
            </div>
          )}

          {children}

          {footer && <div className="pt-2 border-t border-border">{footer}</div>}
        </div>
      </main>

      <footer className="w-full max-w-md mx-auto pt-6 pb-2 text-center text-xs text-muted-foreground">
        Smart UX Analyzer &middot; Website UX, Accessibility &amp; SEO Audits
      </footer>
    </div>
  )
}
