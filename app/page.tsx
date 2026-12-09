'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { BrandMark } from '@/components/brand-mark'
import { useAuth } from '@/contexts/auth-context'

export default function RootPage() {
  const router = useRouter()
  const { isAuthenticated, isLoading } = useAuth()

  useEffect(() => {
    if (isLoading) return
    if (isAuthenticated) {
      router.replace('/dashboard')
    } else {
      router.replace('/login')
    }
  }, [isAuthenticated, isLoading, router])

  return (
    <div className="min-h-screen flex items-center justify-center bg-background text-foreground px-4">
      <div className="surface-card px-6 py-5 flex items-center gap-3.5">
        <BrandMark subtitle="Loading workspace…" />
        <div
          className="w-4 h-4 rounded-full border-2 border-border border-t-primary animate-spin ml-2"
          aria-hidden="true"
        />
      </div>
    </div>
  )
}
