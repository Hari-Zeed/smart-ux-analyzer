import type { Suggestion } from './api'

export type RecommendationPriority = 'High' | 'Medium' | 'Low'
export type RecommendationCategory = 'UX' | 'Accessibility' | 'SEO' | 'Performance'

export interface NormalizedRecommendation {
  title: string
  priority: RecommendationPriority
  category: RecommendationCategory
  explanation: string
  suggestedImprovement: string
  sourceLabel: string
}

export interface RecommendationSummary {
  items: NormalizedRecommendation[]
  total: number
  byPriority: Record<RecommendationPriority, number>
  byCategory: Record<RecommendationCategory, number>
}

export function normalizePriority(raw?: unknown): RecommendationPriority {
  if (typeof raw !== 'string') return 'Medium'
  const lower = raw.trim().toLowerCase()
  if (lower === 'high') return 'High'
  if (lower === 'low') return 'Low'
  return 'Medium'
}

export function inferRecommendationCategory(
  title: string,
  description: string,
  explicitCategory?: unknown,
): RecommendationCategory {
  if (typeof explicitCategory === 'string') {
    const clean = explicitCategory.trim().toLowerCase()
    if (clean === 'ux') return 'UX'
    if (clean === 'accessibility' || clean === 'a11y') return 'Accessibility'
    if (clean === 'seo') return 'SEO'
    if (clean === 'performance' || clean === 'perf') return 'Performance'
  }

  const text = `${title} ${description}`.toLowerCase()

  // Explicit UX / IA / conversion checks before generic "button" or "link" keyword overlap
  if (
    text.includes('call-to-action') ||
    text.includes('cta') ||
    text.includes('navigation clutter') ||
    text.includes('broken internal link') ||
    text.includes('spa limits static') ||
    text.includes('empty or minimal html')
  ) {
    return 'UX'
  }

  if (
    text.includes('alt text') ||
    text.includes('alt attribute') ||
    text.includes('label all form') ||
    text.includes('form control') ||
    text.includes('accessible name') ||
    text.includes('screen reader') ||
    text.includes('aria') ||
    text.includes('lang attribute') ||
    text.includes('document language') ||
    text.includes('heading level') ||
    text.includes('contrast')
  ) {
    return 'Accessibility'
  }

  if (
    text.includes('seo') ||
    text.includes('title') ||
    text.includes('meta description') ||
    text.includes('canonical') ||
    text.includes('open graph') ||
    text.includes('og:') ||
    text.includes('schema') ||
    text.includes('structured data') ||
    text.includes('noindex') ||
    text.includes('h1') ||
    text.includes('viewport')
  ) {
    return 'SEO'
  }

  if (
    text.includes('performance') ||
    text.includes('lcp') ||
    text.includes('cls') ||
    text.includes('tbt') ||
    text.includes('inp') ||
    text.includes('core web vitals') ||
    text.includes('load speed') ||
    text.includes('total blocking time') ||
    text.includes('layout shift') ||
    text.includes('compression') ||
    text.includes('missing css, js')
  ) {
    return 'Performance'
  }

  return 'UX'
}

const ACTION_STARTER =
  /^(?:Add|Apply|Avoid|Break|Complete|Consider|Declare|Defer|Enable|Ensure|Fix|Improve|Keep|Lengthen|Minimize|Optimize|Prevent|Reduce|Remove|Reserve|Restore|Run|Shorten|Simplify|Update|Use|Verify|Write)\b/i

export function splitExplanationAndImprovement(
  title: string,
  description: string,
  explicitExplanation?: string,
  explicitImprovement?: string,
): { explanation: string; suggestedImprovement: string } {
  const cleanExpl = (explicitExplanation || '').trim()
  const cleanImpr = (explicitImprovement || '').trim()
  if (cleanExpl && cleanImpr) {
    return { explanation: cleanExpl, suggestedImprovement: cleanImpr }
  }

  const cleanDesc = description.trim()
  if (!cleanDesc) {
    return {
      explanation: cleanExpl || 'No detailed explanation was provided for this finding.',
      suggestedImprovement:
        cleanImpr || (title ? `Address: ${title}.` : 'Review this area and apply standard remediation.'),
    }
  }

  // Split sentences conservatively on ". " / "! " / "? " without breaking "e.g." / "i.e."
  const sentences = cleanDesc
    .split(/(?<!e\.g)(?<!i\.e)(?<=[.!?])\s+/)
    .map((s) => s.trim())
    .filter(Boolean)

  if (sentences.length >= 2) {
    const actionIdx = sentences.findIndex((s, i) => i > 0 && ACTION_STARTER.test(s))
    if (actionIdx > 0) {
      return {
        explanation: cleanExpl || sentences.slice(0, actionIdx).join(' '),
        suggestedImprovement: cleanImpr || sentences.slice(actionIdx).join(' '),
      }
    }
  }

  // Keep full description as explanation when no separate imperative action sentence exists
  return {
    explanation: cleanExpl || cleanDesc,
    suggestedImprovement:
      cleanImpr ||
      (title && title.toLowerCase() !== cleanDesc.toLowerCase()
        ? `${title}.`
        : 'Verify this element in the page HTML/CSS and apply remediation.'),
  }
}

export function getShortSourceLabel(suggestionSource?: string): string {
  if (suggestionSource === 'claude_ai') return 'Claude AI'
  if (suggestionSource === 'rule_based_unconfigured') return 'Rule-Based (AI Not Configured)'
  return 'Rule-Based Fallback (AI Unavailable)'
}

export function normalizeRecommendation(
  raw: Suggestion | Record<string, unknown>,
  suggestionSource?: string,
): NormalizedRecommendation {
  const rec = (raw && typeof raw === 'object' ? raw : {}) as Suggestion & Record<string, unknown>
  const title =
    typeof rec.title === 'string' && rec.title.trim()
      ? rec.title.trim()
      : 'Recommendation'
  const description = typeof rec.description === 'string' ? rec.description : ''
  const priority = normalizePriority(rec.priority)
  const category = inferRecommendationCategory(title, description, rec.category)
  const explicitExpl = typeof rec.explanation === 'string' ? rec.explanation : ''
  const explicitImpr =
    typeof rec.suggested_improvement === 'string'
      ? rec.suggested_improvement
      : typeof rec.improvement === 'string'
      ? rec.improvement
      : ''

  const { explanation, suggestedImprovement } = splitExplanationAndImprovement(
    title,
    description,
    explicitExpl,
    explicitImpr,
  )

  return {
    title,
    priority,
    category,
    explanation,
    suggestedImprovement,
    sourceLabel: getShortSourceLabel(suggestionSource),
  }
}

export function summarizeRecommendations(
  rawSuggestions?: unknown[] | null,
  suggestionSource?: string,
): RecommendationSummary {
  const safeList = Array.isArray(rawSuggestions) ? rawSuggestions : []
  const items = safeList
    .filter((entry) => entry && typeof entry === 'object')
    .map((entry) => normalizeRecommendation(entry as Record<string, unknown>, suggestionSource))

  const byPriority: Record<RecommendationPriority, number> = {
    High: 0,
    Medium: 0,
    Low: 0,
  }
  const byCategory: Record<RecommendationCategory, number> = {
    UX: 0,
    Accessibility: 0,
    SEO: 0,
    Performance: 0,
  }

  for (const item of items) {
    byPriority[item.priority] += 1
    byCategory[item.category] += 1
  }

  return {
    items,
    total: items.length,
    byPriority,
    byCategory,
  }
}
