'use client'

import React, { useEffect, useRef, useState } from 'react'
import { X, AlertTriangle, Loader2 } from 'lucide-react'
import { useAuth } from '@/contexts/auth-context'
import { useTheme } from '@/components/theme-provider'

interface GoogleSignInModalProps {
  isOpen: boolean
  onClose: () => void
  onSuccess?: () => void
}

declare global {
  interface Window {
    google?: any
  }
}

export default function GoogleSignInModal({ isOpen, onClose, onSuccess }: GoogleSignInModalProps) {
  const { loginWithGoogle } = useAuth()
  const { isDarkMode } = useTheme()
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState('')
  const [gisLoaded, setGisLoaded] = useState(false)
  const dialogRef = useRef<HTMLDialogElement | null>(null)
  const pressedOutsideRef = useRef(false)

  // Load Google Identity Services SDK script
  useEffect(() => {
    if (typeof window === 'undefined') return

    if (window.google?.accounts?.id) {
      setGisLoaded(true)
      return
    }

    const existing = document.querySelector('script[src="https://accounts.google.com/gsi/client"]')
    if (existing) {
      const timer = setInterval(() => {
        if (window.google?.accounts?.id) {
          setGisLoaded(true)
          clearInterval(timer)
        }
      }, 150)
      return () => clearInterval(timer)
    }

    const script = document.createElement('script')
    script.src = 'https://accounts.google.com/gsi/client'
    script.async = true
    script.defer = true
    script.onload = () => setGisLoaded(true)
    script.onerror = () => {
      setError('Could not load Google Sign-In SDK. Check your network connection.')
    }
    document.head.appendChild(script)
  }, [])

  // Synchronize native top-layer <dialog>
  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (isOpen && !dialog.open) {
      dialog.showModal()
    } else if (!isOpen && dialog.open) {
      dialog.close()
    }
  }, [isOpen])

  // Initialize Google GIS button when open & ready
  useEffect(() => {
    if (!gisLoaded || !isOpen || typeof window === 'undefined' || !window.google?.accounts?.id) return

    const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID || ''
    if (!clientId) {
      setError('Google Sign-In is not configured (NEXT_PUBLIC_GOOGLE_CLIENT_ID is missing).')
      return
    }

    try {
      window.google.accounts.id.initialize({
        client_id: clientId,
        callback: handleGoogleGsiResponse,
        auto_select: false,
        cancel_on_tap_outside: true,
      })

      const btnContainer = document.getElementById('gsi-button-container')
      if (btnContainer) {
        btnContainer.innerHTML = ''
        window.google.accounts.id.renderButton(btnContainer, {
          theme: isDarkMode ? 'filled_black' : 'outline',
          size: 'large',
          width: 320,
          text: 'continue_with',
          shape: 'rectangular',
        })
      }
    } catch {
      setError('Failed to initialize Google Sign-In.')
    }
  }, [gisLoaded, isOpen, isDarkMode])

  async function handleGoogleGsiResponse(response: any) {
    if (!response?.credential || typeof response.credential !== 'string') {
      setError('Google Sign-In did not return a valid credential token.')
      return
    }
    setIsLoading(true)
    setError('')
    try {
      await loginWithGoogle(response.credential)
      if (onSuccess) onSuccess()
      onClose()
    } catch (err: any) {
      setError(err?.message || 'Failed to authenticate with Google Account.')
    } finally {
      setIsLoading(false)
    }
  }

  function isOutsideDialogBounds(e: React.PointerEvent<HTMLDialogElement>, dialog: HTMLDialogElement) {
    const rect = dialog.getBoundingClientRect()
    return (
      e.clientX < rect.left ||
      e.clientX > rect.right ||
      e.clientY < rect.top ||
      e.clientY > rect.bottom
    )
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="google-signin-title"
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onPointerDown={(e) => {
        if (dialogRef.current) {
          pressedOutsideRef.current = isOutsideDialogBounds(e, dialogRef.current)
        }
      }}
      onPointerUp={(e) => {
        if (dialogRef.current && pressedOutsideRef.current && isOutsideDialogBounds(e, dialogRef.current)) {
          onClose()
        }
        pressedOutsideRef.current = false
      }}
      className="m-auto w-[calc(100%-2rem)] max-w-md rounded-lg bg-card text-card-foreground border border-border p-0 shadow-lg backdrop:bg-black/50 backdrop:backdrop-blur-[2px]"
    >
      <div className="p-6 space-y-5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-md border border-border bg-background flex items-center justify-center flex-shrink-0">
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">
                <path d="M17.64 9.2a10.34 10.34 0 00-.16-1.84H9v3.48h4.84A4.14 4.14 0 0112.07 13v2.22h2.77C16.4 13.67 17.64 11.6 17.64 9.2z" fill="#4285F4" />
                <path d="M9 18c2.43 0 4.47-.8 5.96-2.18L12.19 13a5.43 5.43 0 01-3.19.89 5.4 5.4 0 01-5.08-3.72H.89v2.3A9 9 0 009 18z" fill="#34A853" />
                <path d="M3.92 10.17A5.4 5.4 0 013.63 9a5.4 5.4 0 01.29-1.17V5.53H.89A9 9 0 000 9a9 9 0 00.89 3.47l3.03-2.3z" fill="#FBBC05" />
                <path d="M9 3.58a4.86 4.86 0 013.44 1.35l2.58-2.58A8.63 8.63 0 009 0 9 9 0 00.89 5.53L3.92 7.83A5.4 5.4 0 019 3.58z" fill="#EA4335" />
              </svg>
            </div>
            <div>
              <h1 id="google-signin-title" className="text-base font-semibold text-foreground">
                Sign in with Google
              </h1>
              <p className="text-xs text-muted-foreground mt-0.5">
                Use a verified Google account to access Smart UX
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            autoFocus
            className="inline-flex items-center justify-center w-8 h-8 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-xs text-red-700 dark:text-red-300"
          >
            <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex justify-center py-2 min-h-[44px]">
          <div id="gsi-button-container" className="flex justify-center" />
        </div>

        {isLoading && (
          <div className="flex items-center justify-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="w-4 h-4 animate-spin text-primary" />
            <span>Verifying Google token…</span>
          </div>
        )}
      </div>
    </dialog>
  )
}
