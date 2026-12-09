'use client'

import { Suspense, useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { Sidebar } from '@/components/sidebar'
import { TopBar } from '@/components/top-bar'
import { BrandMark } from '@/components/brand-mark'
import { DashboardSkeleton } from '@/components/skeleton-loaders'
import { useAuth } from '@/contexts/auth-context'

function AuthGate({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, isLoading } = useAuth()
  const router = useRouter()

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.replace('/login')
    }
  }, [isLoading, isAuthenticated, router])

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-foreground px-4">
        <div className="surface-card px-6 py-5 flex items-center gap-3.5">
          <BrandMark subtitle="Verifying session…" />
          <div
            className="w-4 h-4 rounded-full border-2 border-border border-t-primary animate-spin ml-2"
            aria-hidden="true"
          />
        </div>
      </div>
    )
  }

  if (!isAuthenticated) return null

  return <>{children}</>
}

export default function MainLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)

  return (
    <AuthGate>
      <div className="flex min-h-screen bg-background text-foreground">
        <Sidebar
          mobileOpen={mobileMenuOpen}
          onCloseMobile={() => setMobileMenuOpen(false)}
        />
        <div className="flex-1 min-w-0 flex flex-col">
          <TopBar onOpenMobileMenu={() => setMobileMenuOpen(true)} />
          <main className="flex-1 min-w-0">
            <Suspense fallback={<DashboardSkeleton />}>
              {children}
            </Suspense>
          </main>
        </div>
      </div>
    </AuthGate>
  )
}
