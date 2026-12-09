// ─────────────────────────────────────────────
// API types — mirror the FastAPI response models
// ─────────────────────────────────────────────

import { getToken, notifyAuthExpired } from './auth'

export interface Suggestion {
  title: string
  description?: string
  priority?: 'High' | 'Medium' | 'Low' | string
  category?: 'UX' | 'Accessibility' | 'SEO' | 'Performance' | string
  explanation?: string
  suggested_improvement?: string
  improvement?: string
}

export interface CoreWebVitals {
  lcp?: string | null
  fcp?: string | null
  cls?: string | null
  tbt?: string | null
  inp?: string | null
  ttfb?: string | null
  speed_index?: string | null
}

export interface ResourceIssue {
  url: string
  kind: string
  status: number
}

export interface ScoreBreakdownEntry {
  score: number
  available?: boolean
  basis: string
  formula?: string
  note?: string
  ux_heuristics?: number | null
  subscores?: {
    total: number
    cta: number
    navigation: number
    headings: number
    content: number
    readability: number
  } | null
  html_seo_score?: number | null
  psi_seo_score?: number | null
}

export interface ScoreBreakdown {
  ux_score?: ScoreBreakdownEntry
  performance?: ScoreBreakdownEntry
  accessibility?: ScoreBreakdownEntry
  seo?: ScoreBreakdownEntry
}

export interface DiagnosticsSummary {
  page_type?: 'empty_html' | 'csr_js_shell' | 'static_or_ssr_html' | 'bot_challenge' | 'http_error' | 'fetch_error' | 'parse_error' | string
  render_mode_note?: string
  html_available?: boolean
  html_inspection_status?: string
  html_inspection_reason?: string | null
  http_status?: number | null
  final_url?: string | null
  content_type?: string | null
  byte_size?: number
  redirect_count?: number
  is_empty_html?: boolean
  is_likely_csr?: boolean
  response_time_seconds?: number
  html_size_bytes?: number
  title_length?: number
  meta_description_length?: number
  has_meta_description?: boolean
  has_canonical?: boolean
  canonical_url?: string | null
  robots_content?: string | null
  is_noindex?: boolean
  is_nofollow?: boolean
  has_og_tags?: boolean
  has_og_image?: boolean
  has_schema?: boolean
  has_viewport_meta?: boolean
  has_lang_attr?: boolean
  h1_count?: number
  h2_count?: number
  skipped_heading_levels?: string[]
  word_count?: number
  main_content_word_count?: number
  num_images?: number
  num_images_missing_alt?: number
  num_images_empty_alt?: number
  total_form_controls?: number
  inputs_missing_label?: number
  inputs_missing_label_hidden?: number
  buttons_missing_name?: number
  buttons_missing_name_hidden?: number
  control_visibility_unverified?: boolean
  num_cta_elements?: number
  nav_elements?: number
  has_main_landmark?: boolean
  has_skip_links?: boolean
  internal_link_count?: number
  external_link_count?: number
  empty_or_placeholder_links?: number
  generic_anchor_links?: number
  external_script_count?: number
  resources_checked?: number
  resources_unverified?: number
  broken_internal_links?: ResourceIssue[]
  missing_assets?: ResourceIssue[]
}

export interface AnalysisResult {
  id: number
  user_id?: string
  url: string
  ux_score: number        // 0-100
  accessibility: number   // 0-100
  performance: number     // 0-100
  seo: number             // 0-100
  core_web_vitals?: CoreWebVitals
  suggestions: Suggestion[]
  data_source?: 'pagespeed' | 'html_only' | string
  suggestion_source?: 'claude_ai' | 'rule_based_fallback' | 'rule_based_unconfigured' | string
  score_breakdown?: ScoreBreakdown | null
  diagnostics?: DiagnosticsSummary | null
  limitations?: string[]
  created_at: string
}

// ─────────────────────────────────────────────
// Error class so callers can distinguish API
// errors from unexpected network failures
// ─────────────────────────────────────────────

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status?: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

// ─────────────────────────────────────────────
// Get dynamic backend URL strictly from NEXT_PUBLIC_API_URL
// ─────────────────────────────────────────────

export function getBackendUrl(): string {
  const url = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'
  return url.replace(/\/+$/, '')
}

export const BACKEND_URL = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/+$/, '')

// ─────────────────────────────────────────────
// analyzeUrl — POST /analyze
// ─────────────────────────────────────────────

export async function analyzeUrl(url: string, _userId?: string): Promise<AnalysisResult> {
  const trimmed = url.trim()
  if (!trimmed) {
    throw new ApiError('Please enter a URL to analyze.')
  }
  if (!/^https?:\/\//i.test(trimmed)) {
    throw new ApiError('URL must start with http:// or https://')
  }

  const token = getToken()
  if (!token) {
    throw new ApiError('Authentication required. Please sign in again.', 401)
  }

  const backendBase = getBackendUrl()
  const targetEndpoint = `${backendBase}/analyze`

  // 60-second timeout controller (Render cold-starts + PageSpeed API runs up to 45s)
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 60_000)

  let response: Response
  try {
    response = await fetch(targetEndpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': `Bearer ${token}`,
      },
      body: JSON.stringify({ url: trimmed }),
      signal: controller.signal,
    })
  } catch (err: unknown) {
    clearTimeout(timeoutId)

    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new ApiError(
        'Request timed out (60s). The target website or backend server is taking too long to respond.',
      )
    }
    if (err instanceof Error && err.message === 'NEXT_PUBLIC_API_URL is not set') {
      throw new ApiError('NEXT_PUBLIC_API_URL is not configured in environment variables.')
    }
    throw new ApiError(
      `Cannot connect to analyzer backend (${backendBase}). Please verify the backend service is running and CORS is enabled.`,
    )
  } finally {
    clearTimeout(timeoutId)
  }

  let body: unknown
  try {
    body = await response.json()
  } catch {
    throw new ApiError(`Server returned an invalid non-JSON response (HTTP ${response.status}).`)
  }

  if (!response.ok) {
    if (response.status === 401) {
      notifyAuthExpired()
    }
    const detail =
      typeof body === 'object' && body !== null && 'error' in body
        ? String((body as Record<string, unknown>).error)
        : typeof body === 'object' && body !== null && 'detail' in body
        ? String((body as Record<string, unknown>).detail)
        : `HTTP ${response.status}`
    throw new ApiError(detail, response.status)
  }

  if (typeof body === 'object' && body !== null) {
    const record = body as Record<string, unknown>
    return {
      ...(record as unknown as AnalysisResult),
      suggestions: Array.isArray(record.suggestions) ? (record.suggestions as Suggestion[]) : [],
    }
  }
  return body as AnalysisResult
}
