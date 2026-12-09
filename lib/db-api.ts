import { getBackendUrl, ApiError, AnalysisResult } from './api'
import { getToken, notifyAuthExpired } from './auth'

function handleUnauthorized(res: Response): void {
  if (res.status === 401) {
    notifyAuthExpired()
  }
}

function getAuthHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra || {}) }
  const token = getToken()
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  return headers
}

export interface UserProfileResponse {
  id: string
  name: string
  email: string
  phone: string
  created_at: string
}

export interface UserStats {
  total_analyses: number
  avg_ux: number
  avg_accessibility: number
  avg_performance: number
  avg_seo: number
}

// ─────────────────────────────────────────────
// Reports API
// ─────────────────────────────────────────────

export async function fetchReports(userId?: string): Promise<AnalysisResult[]> {
  if (!getToken()) return []
  const baseUrl = getBackendUrl()
  const url = new URL(`${baseUrl}/reports`)
  if (userId) {
    url.searchParams.append('user_id', userId)
  }

  try {
    const res = await fetch(url.toString(), { headers: getAuthHeaders() })
    handleUnauthorized(res)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    return Array.isArray(data)
      ? data.map((item) => ({
          ...item,
          suggestions: Array.isArray(item?.suggestions) ? item.suggestions : [],
        }))
      : []
  } catch {
    return []
  }
}

export async function fetchReportById(id: number | string): Promise<AnalysisResult | null> {
  if (!getToken()) return null
  const url = `${getBackendUrl()}/reports/${id}`
  try {
    const res = await fetch(url, { headers: getAuthHeaders() })
    handleUnauthorized(res)
    if (!res.ok) return null
    const item = await res.json()
    return item && typeof item === 'object'
      ? { ...item, suggestions: Array.isArray(item.suggestions) ? item.suggestions : [] }
      : null
  } catch {
    return null
  }
}

export async function deleteReport(id: number): Promise<boolean> {
  if (!getToken()) return false
  const url = `${getBackendUrl()}/reports/${id}`
  try {
    const res = await fetch(url, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    })
    handleUnauthorized(res)
    return res.ok
  } catch {
    return false
  }
}

export function getReportPdfUrl(id: number): string {
  return `${getBackendUrl()}/reports/${id}/pdf`
}

export async function downloadReportPdf(id: number, filename?: string): Promise<void> {
  const pdfUrl = getReportPdfUrl(id)
  try {
    const res = await fetch(pdfUrl, { headers: getAuthHeaders() })
    handleUnauthorized(res)
    if (!res.ok) throw new Error(`PDF download failed (HTTP ${res.status})`)

    const blob = await res.blob()
    const downloadUrl = window.URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = downloadUrl
    a.download = filename || `ux-report-${id}.pdf`
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(downloadUrl)
  } catch {
    throw new ApiError('Failed to download PDF report.')
  }
}

// ─────────────────────────────────────────────
// Profile & Stats API
// ─────────────────────────────────────────────

export async function fetchUserProfile(userId: string): Promise<UserProfileResponse | null> {
  if (!getToken()) return null
  const url = `${getBackendUrl()}/profile/${userId}`
  try {
    const res = await fetch(url, { headers: getAuthHeaders() })
    handleUnauthorized(res)
    if (!res.ok) return null
    return await res.json()
  } catch {
    return null
  }
}

export async function syncUserProfileToBackend(
  userId: string,
  data: { name: string; email: string; phone: string }
): Promise<UserProfileResponse | null> {
  if (!getToken()) return null
  const url = `${getBackendUrl()}/profile/${userId}`
  try {
    const res = await fetch(url, {
      method: 'PUT',
      headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(data),
    })
    handleUnauthorized(res)
    if (!res.ok) return null
    return await res.json()
  } catch {
    return null
  }
}

export async function fetchUserStats(userId: string): Promise<UserStats> {
  if (!getToken()) {
    return {
      total_analyses: 0,
      avg_ux: 0,
      avg_accessibility: 0,
      avg_performance: 0,
      avg_seo: 0,
    }
  }
  const url = `${getBackendUrl()}/stats/${userId}`
  try {
    const res = await fetch(url, { headers: getAuthHeaders() })
    handleUnauthorized(res)
    if (!res.ok) throw new Error()
    return await res.json()
  } catch {
    return {
      total_analyses: 0,
      avg_ux: 0,
      avg_accessibility: 0,
      avg_performance: 0,
      avg_seo: 0,
    }
  }
}

// ─────────────────────────────────────────────
// User Settings API (Backend DB Driven)
// ─────────────────────────────────────────────

export interface UserSettingsResponse {
  user_id: string
  dark_mode: boolean
  auto_analysis: boolean
  data_sharing: boolean
}

export async function fetchBackendSettings(userId: string): Promise<UserSettingsResponse> {
  if (!getToken()) {
    return { user_id: userId, dark_mode: true, auto_analysis: false, data_sharing: false }
  }
  const url = `${getBackendUrl()}/settings/${userId}`
  try {
    const res = await fetch(url, { headers: getAuthHeaders() })
    handleUnauthorized(res)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return await res.json()
  } catch {
    return { user_id: userId, dark_mode: true, auto_analysis: false, data_sharing: false }
  }
}

export async function updateBackendSettings(
  userId: string,
  settings: { dark_mode?: boolean; auto_analysis?: boolean; data_sharing?: boolean }
): Promise<UserSettingsResponse> {
  if (!getToken()) {
    return {
      user_id: userId,
      dark_mode: settings.dark_mode ?? true,
      auto_analysis: settings.auto_analysis ?? false,
      data_sharing: settings.data_sharing ?? false,
    }
  }
  const url = `${getBackendUrl()}/settings/update`
  try {
    const current = await fetchBackendSettings(userId)
    if (!getToken()) {
      return {
        user_id: userId,
        dark_mode: settings.dark_mode ?? current.dark_mode,
        auto_analysis: settings.auto_analysis ?? current.auto_analysis,
        data_sharing: settings.data_sharing ?? current.data_sharing,
      }
    }
    const payload = {
      user_id: userId,
      dark_mode: settings.dark_mode ?? current.dark_mode,
      auto_analysis: settings.auto_analysis ?? current.auto_analysis,
      data_sharing: settings.data_sharing ?? current.data_sharing,
    }

    const res = await fetch(url, {
      method: 'POST',
      headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    })
    handleUnauthorized(res)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return await res.json()
  } catch {
    return {
      user_id: userId,
      dark_mode: settings.dark_mode ?? true,
      auto_analysis: settings.auto_analysis ?? false,
      data_sharing: settings.data_sharing ?? false,
    }
  }
}
