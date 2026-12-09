'use client'

import { useEffect, useState } from 'react'
import { BarChart2, CheckCircle2, Mail, Phone, Save, Shield, User } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { useAuth } from '@/contexts/auth-context'
import {
  fetchUserProfile,
  fetchUserStats,
  syncUserProfileToBackend,
  type UserStats,
} from '@/lib/db-api'

export default function ProfilePage() {
  const { user, refreshUser } = useAuth()
  const [profile, setProfile] = useState({
    id: '',
    name: '',
    email: '',
    phone: '',
  })
  const [stats, setStats] = useState<UserStats>({
    total_analyses: 0,
    avg_ux: 0,
    avg_accessibility: 0,
    avg_performance: 0,
    avg_seo: 0,
  })
  const [savedSuccess, setSavedSuccess] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function loadProfile() {
      if (!user) return
      const uid = String(user.id)
      setLoading(true)
      const [remoteProfile, s] = await Promise.all([
        fetchUserProfile(uid),
        fetchUserStats(uid),
      ])
      setProfile({
        id: uid,
        name: remoteProfile?.name || user.name || '',
        email: user.email || remoteProfile?.email || '',
        phone: remoteProfile?.phone || '',
      })
      setStats(s)
      setLoading(false)
    }
    loadProfile()
  }, [user])

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!user) return
    const uid = String(user.id)
    setSaving(true)
    setSaveError(null)
    setSavedSuccess(false)

    try {
      const updated = await syncUserProfileToBackend(uid, {
        name: profile.name,
        email: user.email || profile.email,
        phone: profile.phone,
      })
      if (!updated) {
        setSaveError('Failed to save profile changes. Please try again.')
        return
      }
      await refreshUser()
      setSavedSuccess(true)
      setTimeout(() => setSavedSuccess(false), 3000)
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : 'Failed to save profile changes.')
    } finally {
      setSaving(false)
    }
  }

  const initials = profile.name
    ? profile.name
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : 'U'

  return (
    <div className="max-w-5xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      <PageHeader
        title="Profile"
        description="Manage your account details and review cumulative analysis statistics."
      />

      {savedSuccess && (
        <div
          role="status"
          className="flex items-center gap-2.5 p-3.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-medium"
        >
          <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
          <span>Profile updated successfully in SQLite database!</span>
        </div>
      )}

      {saveError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2.5 p-3.5 rounded-lg bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-300 text-xs font-medium"
        >
          <span>{saveError}</span>
          <button
            type="button"
            onClick={() => setSaveError(null)}
            className="underline hover:opacity-80 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Account Overview */}
        <section className="surface-card p-6 flex flex-col items-center text-center space-y-3 md:col-span-1">
          <div className="w-16 h-16 rounded-full bg-accent text-accent-foreground border border-border flex items-center justify-center text-xl font-semibold">
            {initials}
          </div>
          <div className="min-w-0 w-full">
            <h2 className="font-semibold text-base text-foreground truncate">
              {profile.name || 'User Profile'}
            </h2>
            <p className="text-xs text-muted-foreground truncate mt-0.5">
              {profile.email || 'No email set'}
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-muted border border-border text-muted-foreground text-xs font-medium tabular-metrics">
            <Shield className="w-3.5 h-3.5 text-primary" />
            User ID: {profile.id.substring(0, 12)}
          </span>
        </section>

        {/* User Stats Summary */}
        <section className="surface-card p-6 md:col-span-2 flex flex-col justify-between space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-sm text-foreground flex items-center gap-2">
              <BarChart2 className="w-4 h-4 text-primary" />
              Analysis Statistics
            </h2>
            <span className="text-xs text-muted-foreground">Account totals</span>
          </div>

          {loading ? (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 animate-pulse">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="h-20 bg-muted/50 rounded-md" />
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="surface-subcard p-4 text-center">
                <p className="text-2xl font-semibold text-primary tabular-metrics">
                  {stats.total_analyses}
                </p>
                <p className="text-[11px] text-muted-foreground font-medium uppercase tracking-wider mt-1">
                  Total Runs
                </p>
              </div>
              <div className="surface-subcard p-4 text-center">
                <p className="text-2xl font-semibold text-foreground tabular-metrics">
                  {stats.avg_ux}
                </p>
                <p className="text-[11px] text-muted-foreground font-medium uppercase tracking-wider mt-1">
                  Avg UX
                </p>
              </div>
              <div className="surface-subcard p-4 text-center">
                <p className="text-2xl font-semibold text-foreground tabular-metrics">
                  {stats.avg_performance}
                </p>
                <p className="text-[11px] text-muted-foreground font-medium uppercase tracking-wider mt-1">
                  Avg Perf
                </p>
              </div>
              <div className="surface-subcard p-4 text-center">
                <p className="text-2xl font-semibold text-foreground tabular-metrics">
                  {stats.avg_seo}
                </p>
                <p className="text-[11px] text-muted-foreground font-medium uppercase tracking-wider mt-1">
                  Avg SEO
                </p>
              </div>
            </div>
          )}
        </section>
      </div>

      {/* Edit Profile Form */}
      <form onSubmit={handleSave} className="surface-card overflow-hidden">
        <div className="px-6 py-4 border-b border-border bg-muted/30">
          <h2 className="text-sm font-semibold text-foreground">Profile Information</h2>
        </div>

        <div className="p-6 space-y-5 max-w-2xl">
          <div className="space-y-1.5">
            <label htmlFor="profile-name" className="block text-sm font-medium text-foreground">
              Full Name
            </label>
            <div className="relative">
              <User className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="profile-name"
                type="text"
                value={profile.name}
                onChange={(e) => setProfile({ ...profile, name: e.target.value })}
                className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary"
                placeholder="Alex Morgan"
                autoComplete="name"
                required
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="profile-email" className="block text-sm font-medium text-foreground">
              Email Address
            </label>
            <div className="relative">
              <Mail className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="profile-email"
                type="email"
                value={profile.email}
                disabled
                readOnly
                className="w-full h-10 pl-9 pr-3 rounded-md bg-muted/60 border border-border text-sm text-muted-foreground cursor-not-allowed"
              />
            </div>
            <p className="text-xs text-muted-foreground">
              Account email is verified for login and cannot be changed without email verification.
            </p>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="profile-phone" className="block text-sm font-medium text-foreground">
              Phone Number
            </label>
            <div className="relative">
              <Phone className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="profile-phone"
                type="tel"
                value={profile.phone}
                onChange={(e) => setProfile({ ...profile, phone: e.target.value })}
                className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary"
                placeholder="+1 (555) 234-5678"
                autoComplete="tel"
              />
            </div>
          </div>

          <div className="pt-2">
            <Button type="submit" disabled={saving} size="lg">
              <Save className="w-4 h-4" />
              <span>{saving ? 'Saving…' : 'Save Profile'}</span>
            </Button>
          </div>
        </div>
      </form>
    </div>
  )
}
