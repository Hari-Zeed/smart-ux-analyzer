import { getBackendUrl } from './api'

export interface AuthUser {
  id: number
  name: string
  email: string
  profile_image?: string | null
  created_at: string
}

const TOKEN_KEY = 'ux_auth_token'
const USER_KEY  = 'ux_auth_user'
export const AUTH_EXPIRED_EVENT = 'ux-auth-expired'

// ─── Token helpers ────────────────────────────────────────────────────────────

export function getToken(): string | null {
  if (typeof window === 'undefined') return null
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearAuth(): void {
  if (typeof window === 'undefined') return
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

export function notifyAuthExpired(): void {
  clearAuth()
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
  }
}

export function getCachedUser(): AuthUser | null {
  if (typeof window === 'undefined') return null
  const raw = localStorage.getItem(USER_KEY)
  if (!raw) return null
  try { return JSON.parse(raw) } catch { return null }
}

export function cacheUser(user: AuthUser): void {
  localStorage.setItem(USER_KEY, JSON.stringify(user))
}

// ─── Auth API calls ───────────────────────────────────────────────────────────

async function authFetch(path: string, body: unknown) {
  const targetUrl = `${getBackendUrl()}${path}`

  let res: Response
  try {
    res = await fetch(targetUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    throw new Error(`Could not connect to backend server at ${getBackendUrl()}.`)
  }

  let data: any
  try {
    data = await res.json()
  } catch {
    throw new Error(`Server returned non-JSON response (HTTP ${res.status}).`)
  }

  if (!res.ok) {
    throw new Error(data.error ?? data.detail ?? `Request failed with HTTP ${res.status}`)
  }

  return data
}

export async function apiRegister(name: string, email: string, password: string): Promise<AuthUser> {
  const data = await authFetch('/auth/register', { name, email, password })
  setToken(data.access_token)
  cacheUser(data.user)
  return data.user
}

export async function apiLogin(email: string, password: string): Promise<AuthUser> {
  const data = await authFetch('/auth/login', { email, password })
  setToken(data.access_token)
  cacheUser(data.user)
  return data.user
}

export async function apiSocialLogin(idToken: string): Promise<AuthUser> {
  const data = await authFetch('/auth/social-login', { id_token: idToken })
  setToken(data.access_token)
  cacheUser(data.user)
  return data.user
}

export async function apiGetMe(): Promise<AuthUser | null> {
  const token = getToken()
  if (!token) return null
  const targetUrl = `${getBackendUrl()}/auth/me`
  try {
    const res = await fetch(targetUrl, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      if (res.status === 401) clearAuth()
      return null
    }
    const user = await res.json()
    cacheUser(user)
    return user
  } catch {
    return null
  }
}

export async function apiForgotPassword(email: string): Promise<{ message: string; email_delivery_configured?: boolean }> {
  return authFetch('/auth/forgot-password', { email })
}

export async function apiResetPassword(token: string, newPassword: string): Promise<string> {
  const data = await authFetch('/auth/reset-password', { token, new_password: newPassword })
  return data.message
}
