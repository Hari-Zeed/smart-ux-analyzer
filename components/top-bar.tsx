'use client'

import { Menu, Moon, Settings, Sun } from 'lucide-react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useTheme } from '@/components/theme-provider'

interface TopBarProps {
  onOpenMobileMenu?: () => void
}

const ROUTE_TITLES: Array<{ prefix: string; label: string }> = [
  { prefix: '/dashboard', label: 'Dashboard' },
  { prefix: '/analyze', label: 'Website Analysis' },
  { prefix: '/reports/', label: 'Report Details' },
  { prefix: '/reports', label: 'Reports' },
  { prefix: '/history', label: 'Analysis History' },
  { prefix: '/profile', label: 'Account Profile' },
  { prefix: '/settings', label: 'Workspace Settings' },
]

export function TopBar({ onOpenMobileMenu }: TopBarProps) {
  const { isDarkMode, toggleTheme } = useTheme()
  const pathname = usePathname()

  const currentSection =
    ROUTE_TITLES.find((r) => pathname === r.prefix || pathname.startsWith(r.prefix))?.label ??
    'Smart UX'

  return (
    <header className="h-14 border-b border-border bg-card/90 backdrop-blur-sm px-4 sm:px-6 flex items-center justify-between gap-3 flex-shrink-0">
      <div className="flex items-center gap-2.5 min-w-0">
        {onOpenMobileMenu && (
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Open navigation menu"
            className="md:hidden inline-flex items-center justify-center w-9 h-9 rounded-md border border-border bg-background text-foreground hover:bg-muted transition-colors"
          >
            <Menu className="w-4 h-4" />
          </button>
        )}
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-xs font-medium text-muted-foreground hidden sm:inline">
            Smart UX
          </span>
          <span className="text-muted-foreground/50 hidden sm:inline">/</span>
          <span className="text-sm font-medium text-foreground truncate">
            {currentSection}
          </span>
        </div>
      </div>

      {/* Active Workspace Controls */}
      <div className="flex items-center gap-2 flex-shrink-0">
        <button
          type="button"
          onClick={toggleTheme}
          id="theme-toggle-btn"
          aria-label={`Switch to ${isDarkMode ? 'light' : 'dark'} mode`}
          title={`Switch to ${isDarkMode ? 'light' : 'dark'} mode`}
          className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-border bg-background text-foreground hover:bg-muted transition-colors cursor-pointer"
        >
          {isDarkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>

        <Link
          href="/settings"
          aria-label="Settings"
          title="Settings"
          className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-border bg-background text-foreground hover:bg-muted transition-colors"
        >
          <Settings className="w-4 h-4" />
        </Link>
      </div>
    </header>
  )
}
