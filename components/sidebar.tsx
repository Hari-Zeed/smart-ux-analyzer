'use client'

import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'
import {
  BarChart3,
  Clock,
  Globe,
  LayoutDashboard,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  User,
  X,
} from 'lucide-react'
import { BrandMark } from '@/components/brand-mark'
import { useAuth } from '@/contexts/auth-context'

interface SidebarProps {
  mobileOpen?: boolean
  onCloseMobile?: () => void
}

const MENU_ITEMS = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/analyze', label: 'Analyze', icon: Globe },
  { href: '/reports', label: 'Reports', icon: BarChart3 },
  { href: '/history', label: 'History', icon: Clock },
  { href: '/profile', label: 'Profile', icon: User },
  { href: '/settings', label: 'Settings', icon: Settings },
]

export function Sidebar({ mobileOpen = false, onCloseMobile }: SidebarProps) {
  const [collapsed, setCollapsed] = useState(false)
  const pathname = usePathname()
  const router = useRouter()
  const { user, logout } = useAuth()
  const drawerRef = useRef<HTMLDialogElement | null>(null)
  const pressedBackdropRef = useRef(false)

  useEffect(() => {
    const dialog = drawerRef.current
    if (!dialog) return
    if (mobileOpen && !dialog.open) {
      dialog.showModal()
    } else if (!mobileOpen && dialog.open) {
      dialog.close()
    }
  }, [mobileOpen])

  // Close mobile drawer automatically on route changes
  useEffect(() => {
    if (mobileOpen && onCloseMobile) {
      onCloseMobile()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname])

  function handleLogout() {
    if (onCloseMobile) onCloseMobile()
    logout()
    router.replace('/login')
  }

  const initials = user?.name
    ? user.name
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : 'U'

  const isActive = (href: string) =>
    href === '/reports'
      ? pathname === '/reports' || pathname.startsWith('/reports/')
      : pathname === href

  function renderNavBody(isCompact: boolean, isMobileDrawer: boolean) {
    return (
      <div className="flex flex-col h-full bg-sidebar text-sidebar-foreground">
        {/* Header / Brand */}
        <div
          className={`h-14 flex items-center border-b border-sidebar-border px-3.5 ${
            isCompact ? 'justify-center' : 'justify-between'
          }`}
        >
          {!isCompact && <BrandMark subtitle="Analytics Workspace" />}
          {isMobileDrawer ? (
            <button
              type="button"
              onClick={onCloseMobile}
              autoFocus
              aria-label="Close navigation menu"
              className="inline-flex items-center justify-center w-8 h-8 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setCollapsed((c) => !c)}
              aria-label={isCompact ? 'Expand sidebar' : 'Collapse sidebar'}
              title={isCompact ? 'Expand sidebar' : 'Collapse sidebar'}
              className="inline-flex items-center justify-center w-8 h-8 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors flex-shrink-0"
            >
              {isCompact ? (
                <PanelLeftOpen className="w-4 h-4" />
              ) : (
                <PanelLeftClose className="w-4 h-4" />
              )}
            </button>
          )}
        </div>

        {/* Navigation Links */}
        <nav className="flex-1 px-2.5 py-4 space-y-1 overflow-y-auto" aria-label="Primary navigation">
          {!isCompact && (
            <p className="px-2.5 pb-1.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              Workspace
            </p>
          )}
          {MENU_ITEMS.map((item) => {
            const Icon = item.icon
            const active = isActive(item.href)
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? 'page' : undefined}
                title={item.label}
                className={`flex items-center gap-3 px-2.5 py-2 rounded-md text-sm transition-colors ${
                  isCompact ? 'justify-center' : ''
                } ${
                  active
                    ? 'bg-sidebar-accent text-sidebar-accent-foreground font-medium'
                    : 'text-sidebar-foreground/85 hover:bg-muted hover:text-foreground'
                }`}
              >
                <Icon className="w-4 h-4 flex-shrink-0" />
                {!isCompact && <span className="truncate">{item.label}</span>}
              </Link>
            )
          })}
        </nav>

        {/* Account & Logout Footer */}
        <div className="p-2.5 border-t border-sidebar-border space-y-1">
          <Link
            href="/profile"
            title={user?.name || 'Profile'}
            className={`flex items-center gap-2.5 px-2.5 py-2 rounded-md hover:bg-muted transition-colors ${
              isCompact ? 'justify-center' : ''
            }`}
          >
            {user?.profile_image ? (
              <img
                src={user.profile_image}
                alt={user.name}
                className="w-7 h-7 rounded-full object-cover flex-shrink-0 border border-border"
              />
            ) : (
              <div className="w-7 h-7 rounded-full bg-accent text-accent-foreground border border-border flex items-center justify-center flex-shrink-0 font-semibold text-xs">
                {initials}
              </div>
            )}
            {!isCompact && (
              <div className="flex-1 min-w-0">
                <p className="text-xs font-medium text-foreground truncate">
                  {user?.name ?? 'Loading…'}
                </p>
                <p className="text-[11px] text-muted-foreground truncate">
                  {user?.email ?? ''}
                </p>
              </div>
            )}
          </Link>

          <button
            type="button"
            onClick={handleLogout}
            title="Logout"
            className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-md text-xs font-medium text-muted-foreground hover:bg-red-500/10 hover:text-red-700 dark:hover:text-red-300 transition-colors cursor-pointer ${
              isCompact ? 'justify-center' : ''
            }`}
          >
            <LogOut className="w-4 h-4 flex-shrink-0" />
            {!isCompact && <span>Logout</span>}
          </button>
        </div>
      </div>
    )
  }

  return (
    <>
      {/* Desktop / Tablet Persistent Rail */}
      <aside
        className={`hidden md:flex flex-col flex-shrink-0 h-screen sticky top-0 border-r border-sidebar-border bg-sidebar transition-[width] duration-200 z-30 ${
          collapsed ? 'w-16' : 'w-60'
        }`}
      >
        {renderNavBody(collapsed, false)}
      </aside>

      {/* Mobile Native Top-Layer Drawer */}
      <dialog
        ref={drawerRef}
        aria-label="Navigation menu"
        onCancel={(e) => {
          e.preventDefault()
          onCloseMobile?.()
        }}
        onPointerDown={(e) => {
          pressedBackdropRef.current = e.target === drawerRef.current
        }}
        onPointerUp={(e) => {
          if (pressedBackdropRef.current && e.target === drawerRef.current) {
            onCloseMobile?.()
          }
          pressedBackdropRef.current = false
        }}
        className="md:hidden m-0 h-dvh max-h-none w-72 max-w-[85vw] bg-sidebar text-sidebar-foreground border-r border-sidebar-border p-0 shadow-xl backdrop:bg-black/50 backdrop:backdrop-blur-[2px]"
      >
        {renderNavBody(false, true)}
      </dialog>
    </>
  )
}
