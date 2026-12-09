'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { Check, Eye, EyeOff, Lock, Mail, User, UserPlus } from 'lucide-react'
import { useAuth } from '@/contexts/auth-context'
import { AuthShell } from '@/components/auth-shell'
import GoogleSignInModal from '@/components/google-sign-in-modal'

export default function SignupPage() {
  const router = useRouter()
  const { register, isAuthenticated, isLoading: authLoading } = useAuth()

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState('')
  const [mounted, setMounted] = useState(false)
  const [isGoogleModalOpen, setIsGoogleModalOpen] = useState(false)

  useEffect(() => {
    setMounted(true)
  }, [])

  useEffect(() => {
    if (!authLoading && isAuthenticated) router.replace('/dashboard')
  }, [authLoading, isAuthenticated, router])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    if (!name.trim()) return setError('Please enter your full name.')
    if (!email.trim()) return setError('Please enter your email address.')
    if (password.length < 6) return setError('Password must be at least 6 characters.')
    if (password !== confirm) return setError('Passwords do not match.')
    setIsLoading(true)
    try {
      await register(name.trim(), email.trim(), password)
      router.replace('/dashboard')
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Registration failed. Please try again.'
      setError(msg)
    } finally {
      setIsLoading(false)
    }
  }

  if (!mounted) return null

  const strengthLabel = password.length >= 10 ? 'Strong' : password.length >= 6 ? 'Medium' : 'Weak'
  const strengthWidth = password.length >= 10 ? 'w-full bg-emerald-600 dark:bg-emerald-400' : password.length >= 6 ? 'w-3/5 bg-amber-500' : 'w-1/3 bg-red-500'

  return (
    <AuthShell
      title="Create account"
      subtitle="Set up your workspace to run website UX, accessibility, and SEO audits."
      error={error}
      footer={
        <div className="space-y-2 text-center">
          <p className="text-sm text-muted-foreground">
            Already have an account?{' '}
            <Link href="/login" className="text-primary font-medium hover:underline">
              Sign in
            </Link>
          </p>
          <p className="text-xs text-muted-foreground">
            By creating an account, you agree to the workspace Terms of Service and Privacy Policy.
          </p>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div className="space-y-1.5">
          <label htmlFor="signup-name" className="block text-sm font-medium text-foreground">
            Full name
          </label>
          <div className="relative">
            <User className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-name"
              name="name"
              type="text"
              className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
              placeholder="Alex Morgan"
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoComplete="name"
              required
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="signup-email" className="block text-sm font-medium text-foreground">
            Email address
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-email"
              name="email"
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

        <div className="space-y-1.5">
          <label htmlFor="signup-password" className="block text-sm font-medium text-foreground">
            Password
          </label>
          <div className="relative">
            <Lock className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-password"
              name="password"
              type={showPw ? 'text' : 'password'}
              className="w-full h-10 pl-9 pr-10 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
              placeholder="At least 6 characters"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
              required
            />
            <button
              type="button"
              onClick={() => setShowPw((p) => !p)}
              aria-label={showPw ? 'Hide password' : 'Show password'}
              aria-pressed={showPw}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded text-muted-foreground hover:text-foreground transition-colors"
            >
              {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
            </button>
          </div>
          {password.length > 0 && (
            <div className="flex items-center gap-2 pt-1">
              <div className="flex-1 h-1.5 rounded-full bg-muted overflow-hidden">
                <div className={`h-full rounded-full transition-all duration-200 ${strengthWidth}`} />
              </div>
              <span className="text-[11px] font-medium text-muted-foreground w-12 text-right">
                {strengthLabel}
              </span>
            </div>
          )}
        </div>

        <div className="space-y-1.5">
          <label htmlFor="signup-confirm" className="block text-sm font-medium text-foreground">
            Confirm password
          </label>
          <div className="relative">
            <Check className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              id="signup-confirm"
              name="confirm"
              type={showPw ? 'text' : 'password'}
              className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
              placeholder="Re-enter password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              required
            />
          </div>
        </div>

        <button
          id="signup-submit"
          type="submit"
          disabled={isLoading}
          className="w-full h-10 rounded-md bg-primary text-primary-foreground text-sm font-medium inline-flex items-center justify-center gap-2 hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50 disabled:cursor-not-allowed transition-opacity cursor-pointer"
        >
          {isLoading ? (
            <span className="w-4 h-4 rounded-full border-2 border-primary-foreground/30 border-t-primary-foreground animate-spin" />
          ) : (
            <>
              <UserPlus className="w-4 h-4" />
              <span>Create account</span>
            </>
          )}
        </button>
      </form>

      <div className="relative flex items-center gap-3 my-1">
        <div className="flex-1 h-px bg-border" />
        <span className="text-xs text-muted-foreground">or continue with</span>
        <div className="flex-1 h-px bg-border" />
      </div>

      <button
        id="google-signup"
        type="button"
        onClick={() => setIsGoogleModalOpen(true)}
        disabled={isLoading}
        className="w-full h-10 rounded-md border border-border bg-background hover:bg-muted text-foreground text-sm font-medium inline-flex items-center justify-center gap-2.5 transition-colors disabled:opacity-50 cursor-pointer"
      >
        <svg width="16" height="16" viewBox="0 0 18 18" fill="none" aria-hidden="true">
          <path d="M17.64 9.2a10.34 10.34 0 00-.16-1.84H9v3.48h4.84A4.14 4.14 0 0112.07 13v2.22h2.77C16.4 13.67 17.64 11.6 17.64 9.2z" fill="#4285F4" />
          <path d="M9 18c2.43 0 4.47-.8 5.96-2.18L12.19 13a5.43 5.43 0 01-3.19.89 5.4 5.4 0 01-5.08-3.72H.89v2.3A9 9 0 009 18z" fill="#34A853" />
          <path d="M3.92 10.17A5.4 5.4 0 013.63 9a5.4 5.4 0 01.29-1.17V5.53H.89A9 9 0 000 9a9 9 0 00.89 3.47l3.03-2.3z" fill="#FBBC05" />
          <path d="M9 3.58a4.86 4.86 0 013.44 1.35l2.58-2.58A8.63 8.63 0 009 0 9 9 0 00.89 5.53L3.92 7.83A5.4 5.4 0 019 3.58z" fill="#EA4335" />
        </svg>
        <span>Sign up with Google</span>
      </button>

      <GoogleSignInModal
        isOpen={isGoogleModalOpen}
        onClose={() => setIsGoogleModalOpen(false)}
        onSuccess={() => router.replace('/dashboard')}
      />
    </AuthShell>
  )
}
