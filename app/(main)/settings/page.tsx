'use client'

import { useEffect, useState } from 'react'
import { CheckCircle2, Eye, Lock, Shield, Zap } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { useAuth } from '@/contexts/auth-context'
import { apiForgotPassword } from '@/lib/auth'
import { useTheme } from '@/components/theme-provider'
import { fetchBackendSettings, updateBackendSettings } from '@/lib/db-api'

export default function SettingsPage() {
  const { user } = useAuth()
  const { isDarkMode, toggleTheme } = useTheme()
  const [settings, setSettings] = useState({
    autoAnalysis: false,
    dataSharing: false,
  })
  const [savedSuccess, setSavedSuccess] = useState(false)
  const [resetNotice, setResetNotice] = useState('')

  useEffect(() => {
    async function loadSettings() {
      if (!user) return
      const backendSettings = await fetchBackendSettings(String(user.id))
      setSettings({
        autoAnalysis: backendSettings.auto_analysis,
        dataSharing: backendSettings.data_sharing,
      })
    }
    loadSettings()
  }, [user])

  const handleToggle = async (key: 'darkMode' | 'autoAnalysis' | 'dataSharing') => {
    if (key === 'darkMode') {
      toggleTheme()
      return
    }
    if (!user) return

    const nextValue = !settings[key]
    setSettings((prev) => ({ ...prev, [key]: nextValue }))

    await updateBackendSettings(String(user.id), {
      dark_mode: isDarkMode,
      auto_analysis: key === 'autoAnalysis' ? nextValue : settings.autoAnalysis,
      data_sharing: key === 'dataSharing' ? nextValue : settings.dataSharing,
    })

    setSavedSuccess(true)
    setTimeout(() => setSavedSuccess(false), 2500)
  }

  const handleSave = async () => {
    if (!user) return
    await updateBackendSettings(String(user.id), {
      dark_mode: isDarkMode,
      auto_analysis: settings.autoAnalysis,
      data_sharing: settings.dataSharing,
    })
    setSavedSuccess(true)
    setTimeout(() => setSavedSuccess(false), 3000)
  }

  const handlePasswordResetRequest = async () => {
    if (!user?.email) return
    try {
      const res = await apiForgotPassword(user.email)
      setResetNotice(res.message)
    } catch (err) {
      setResetNotice(err instanceof Error ? err.message : 'Unable to request password reset.')
    }
  }

  const settingGroups = [
    {
      title: 'Display',
      icon: Eye,
      items: [
        {
          id: 'darkMode' as const,
          label: 'Dark Mode',
          description: 'Use the dark slate color scheme across the workspace',
          checked: isDarkMode,
        },
      ],
    },
    {
      title: 'Analysis',
      icon: Zap,
      items: [
        {
          id: 'autoAnalysis' as const,
          label: 'Auto-Analysis',
          description: 'Save preference for scheduled automated site re-checks',
          checked: settings.autoAnalysis,
        },
      ],
    },
    {
      title: 'Privacy',
      icon: Lock,
      items: [
        {
          id: 'dataSharing' as const,
          label: 'Data Sharing',
          description: 'Allow sharing anonymized telemetry with integrated analytics',
          checked: settings.dataSharing,
        },
      ],
    },
  ]

  return (
    <div className="max-w-4xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      <PageHeader
        title="Settings"
        description="Configure appearance and persisted workspace preferences."
      />

      {savedSuccess && (
        <div
          role="status"
          className="flex items-center gap-2.5 p-3.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-medium"
        >
          <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
          <span>Settings updated in SQLite database!</span>
        </div>
      )}

      <div className="space-y-4">
        {settingGroups.map((group) => {
          const Icon = group.icon
          return (
            <section key={group.title} className="surface-card overflow-hidden">
              <div className="px-6 py-3.5 border-b border-border bg-muted/30 flex items-center gap-2.5">
                <Icon className="w-4 h-4 text-primary" />
                <h2 className="text-sm font-semibold text-foreground">{group.title}</h2>
              </div>

              <div className="divide-y divide-border">
                {group.items.map((item) => (
                  <div
                    key={item.id}
                    className="px-6 py-4 flex items-center justify-between gap-4"
                  >
                    <div className="space-y-0.5 min-w-0">
                      <p id={`label-${item.id}`} className="text-sm font-medium text-foreground">
                        {item.label}
                      </p>
                      <p className="text-xs text-muted-foreground">{item.description}</p>
                    </div>

                    <button
                      type="button"
                      role="switch"
                      aria-checked={item.checked}
                      aria-labelledby={`label-${item.id}`}
                      onClick={() => handleToggle(item.id)}
                      className={`relative inline-flex h-6 w-11 flex-shrink-0 items-center rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 cursor-pointer ${
                        item.checked
                          ? 'bg-primary border-primary'
                          : 'bg-muted border-border'
                      }`}
                    >
                      <span
                        className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                          item.checked ? 'translate-x-6' : 'translate-x-1'
                        }`}
                      />
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )
        })}

        {/* Account Security */}
        <section className="surface-card overflow-hidden">
          <div className="px-6 py-3.5 border-b border-border bg-muted/30 flex items-center gap-2.5">
            <Shield className="w-4 h-4 text-primary" />
            <h2 className="text-sm font-semibold text-foreground">Account</h2>
          </div>

          <div className="p-6 space-y-4 max-w-xl">
            <div className="space-y-1.5">
              <label htmlFor="settings-email" className="block text-sm font-medium text-foreground">
                Verified Email
              </label>
              <input
                id="settings-email"
                type="email"
                value={user?.email || ''}
                disabled
                readOnly
                className="w-full h-10 px-3 rounded-md bg-muted/60 border border-border text-sm text-muted-foreground cursor-not-allowed"
              />
            </div>

            <div className="space-y-2">
              <Button variant="outline" size="sm" onClick={handlePasswordResetRequest}>
                Reset Password
              </Button>
              {resetNotice && (
                <p className="text-xs text-muted-foreground leading-relaxed">{resetNotice}</p>
              )}
            </div>
          </div>
        </section>
      </div>

      <div>
        <Button onClick={handleSave} size="lg">
          Save Settings
        </Button>
      </div>
    </div>
  )
}
