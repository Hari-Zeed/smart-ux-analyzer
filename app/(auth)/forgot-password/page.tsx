'use client'

import { useState } from 'react'
import Link from 'next/link'
import { AlertTriangle, ArrowRight, Check, CheckCircle2, KeyRound, Lock, Mail } from 'lucide-react'
import { apiForgotPassword, apiResetPassword } from '@/lib/auth'
import { AuthShell } from '@/components/auth-shell'

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)
  const [statusMessage, setStatusMessage] = useState('')
  const [emailDeliveryConfigured, setEmailDeliveryConfigured] = useState(true)
  const [resetToken, setResetToken] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [resetDone, setResetDone] = useState(false)
  const [resetLoading, setResetLoading] = useState(false)
  const [resetError, setResetError] = useState('')

  async function handleSendReset(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    if (!email.trim()) return setError('Please enter your email address.')
    setIsLoading(true)
    try {
      const data = await apiForgotPassword(email.trim())
      setStatusMessage(data.message || 'Request submitted.')
      setEmailDeliveryConfigured(data.email_delivery_configured !== false)
      setSent(true)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to process password reset request.')
    } finally {
      setIsLoading(false)
    }
  }

  async function handleReset(e: React.FormEvent) {
    e.preventDefault()
    setResetError('')
    if (!resetToken.trim()) return setResetError('Please enter your reset token.')
    if (newPassword.length < 6) return setResetError('Password must be at least 6 characters.')
    if (newPassword !== confirmPassword) return setResetError('Passwords do not match.')
    setResetLoading(true)
    try {
      await apiResetPassword(resetToken.trim(), newPassword)
      setResetDone(true)
    } catch (err: unknown) {
      setResetError(err instanceof Error ? err.message : 'Reset failed.')
    } finally {
      setResetLoading(false)
    }
  }

  const headerProps = resetDone
    ? {
        title: 'Password updated',
        subtitle: 'Your password has been reset. You can now sign in with your new credentials.',
        icon: (
          <div className="w-10 h-10 rounded-md bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="w-5 h-5" />
          </div>
        ),
        error: '',
      }
    : sent
    ? {
        title: emailDeliveryConfigured ? 'Check your email' : 'Email delivery unavailable',
        subtitle: statusMessage || (
          <>
            If an account exists for <strong className="text-foreground font-medium">{email}</strong>, reset instructions have been sent.
          </>
        ),
        icon: (
          <div
            className={`w-10 h-10 rounded-md border flex items-center justify-center ${
              emailDeliveryConfigured
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-400'
                : 'bg-amber-500/10 border-amber-500/30 text-amber-600 dark:text-amber-400'
            }`}
          >
            {emailDeliveryConfigured ? <CheckCircle2 className="w-5 h-5" /> : <AlertTriangle className="w-5 h-5" />}
          </div>
        ),
        error: resetError,
      }
    : {
        title: 'Reset password',
        subtitle: 'Enter your account email and we will send a single-use reset token when SMTP is configured.',
        icon: (
          <div className="w-10 h-10 rounded-md bg-accent border border-border flex items-center justify-center text-primary">
            <Mail className="w-5 h-5" />
          </div>
        ),
        error,
      }

  return (
    <AuthShell
      title={headerProps.title}
      subtitle={headerProps.subtitle}
      icon={headerProps.icon}
      error={headerProps.error}
      footer={
        <p className="text-center text-sm text-muted-foreground">
          Remembered your password?{' '}
          <Link href="/login" className="text-primary font-medium hover:underline">
            Sign in
          </Link>
        </p>
      }
    >
      {!sent && (
        <form onSubmit={handleSendReset} className="space-y-4" noValidate>
          <div className="space-y-1.5">
            <label htmlFor="fp-email" className="block text-sm font-medium text-foreground">
              Email address
            </label>
            <div className="relative">
              <Mail className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="fp-email"
                type="email"
                className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                autoCapitalize="none"
                spellCheck={false}
                required
              />
            </div>
          </div>

          <button
            id="fp-submit"
            type="submit"
            disabled={isLoading}
            className="w-full h-10 rounded-md bg-primary text-primary-foreground text-sm font-medium inline-flex items-center justify-center gap-2 hover:opacity-90 disabled:opacity-50 transition-opacity cursor-pointer"
          >
            {isLoading ? (
              <span className="w-4 h-4 rounded-full border-2 border-primary-foreground/30 border-t-primary-foreground animate-spin" />
            ) : (
              <>
                <span>Send reset link</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </form>
      )}

      {sent && !resetDone && (
        <>
          {!emailDeliveryConfigured ? (
            <div className="space-y-4">
              <div className="flex items-start gap-2.5 rounded-md border border-amber-500/30 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-200 leading-relaxed">
                <span className="px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-500/30 font-semibold text-[10px] tracking-wide flex-shrink-0">
                  UNAVAILABLE
                </span>
                <span>
                  Email delivery is unavailable because SMTP is not configured on this server.
                  Please contact an administrator for password recovery assistance.
                </span>
              </div>
              <Link
                href="/login"
                className="w-full h-10 rounded-md bg-primary text-primary-foreground text-sm font-medium inline-flex items-center justify-center hover:opacity-90 transition-opacity"
              >
                Back to sign in
              </Link>
            </div>
          ) : (
            <form onSubmit={handleReset} className="space-y-4" noValidate>
              <div className="space-y-1.5">
                <label htmlFor="fp-token" className="block text-sm font-medium text-foreground">
                  Reset token
                </label>
                <div className="relative">
                  <KeyRound className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    id="fp-token"
                    type="text"
                    className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
                    placeholder="Paste your reset token"
                    value={resetToken}
                    onChange={(e) => setResetToken(e.target.value)}
                    required
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="fp-newpw" className="block text-sm font-medium text-foreground">
                  New password
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    id="fp-newpw"
                    type="password"
                    className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
                    placeholder="Minimum 6 characters"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    autoComplete="new-password"
                    required
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="fp-confirm" className="block text-sm font-medium text-foreground">
                  Confirm new password
                </label>
                <div className="relative">
                  <Check className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    id="fp-confirm"
                    type="password"
                    className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
                    placeholder="Confirm new password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    autoComplete="new-password"
                    required
                  />
                </div>
              </div>

              <button
                id="fp-reset-submit"
                type="submit"
                disabled={resetLoading}
                className="w-full h-10 rounded-md bg-primary text-primary-foreground text-sm font-medium inline-flex items-center justify-center gap-2 hover:opacity-90 disabled:opacity-50 transition-opacity cursor-pointer"
              >
                {resetLoading ? (
                  <span className="w-4 h-4 rounded-full border-2 border-primary-foreground/30 border-t-primary-foreground animate-spin" />
                ) : (
                  <>
                    <Check className="w-4 h-4" />
                    <span>Reset password</span>
                  </>
                )}
              </button>
            </form>
          )}
        </>
      )}

      {resetDone && (
        <Link
          href="/login"
          className="w-full h-10 rounded-md bg-primary text-primary-foreground text-sm font-medium inline-flex items-center justify-center gap-2 hover:opacity-90 transition-opacity"
        >
          <span>Back to sign in</span>
          <ArrowRight className="w-4 h-4" />
        </Link>
      )}
    </AuthShell>
  )
}
