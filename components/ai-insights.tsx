'use client'

import Link from 'next/link'
import { AlertCircle, CheckCircle2, Eye, Gauge, Lightbulb, Search, Shield, TrendingUp, Zap } from 'lucide-react'
import type { Suggestion } from '@/lib/api'
import { summarizeRecommendations, type RecommendationCategory } from '@/lib/recommendations'

interface AIInsightsProps {
  suggestions?: Suggestion[] | null
  suggestionSource?: string
  hasReport?: boolean
  reportId?: number
  reportUrl?: string
}

export function getSuggestionSourceMeta(source?: string): {
  heading: string
  badge: string
  badgeClass: string
  isAi: boolean
} {
  if (source === 'claude_ai') {
    return {
      heading: 'AI-Powered Suggestions',
      badge: 'Claude AI',
      badgeClass: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30',
      isAi: true,
    }
  }
  if (source === 'rule_based_unconfigured') {
    return {
      heading: 'UX & SEO Recommendations',
      badge: 'Rule-Based (AI Not Configured)',
      badgeClass: 'bg-muted text-muted-foreground border border-border',
      isAi: false,
    }
  }
  return {
    heading: 'UX & SEO Recommendations',
    badge: 'Rule-Based Fallback (AI Unavailable)',
    badgeClass: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
    isAi: false,
  }
}

export function getDataSourceMeta(source?: string): {
  label: string
  badgeClass: string
} {
  if (source === 'pagespeed') {
    return {
      label: 'PageSpeed Insights + HTML',
      badgeClass: 'bg-accent text-accent-foreground border border-primary/25',
    }
  }
  return {
    label: 'HTML-Only Estimate',
    badgeClass: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
  }
}

function pickCategoryIcon(category: RecommendationCategory, title: string) {
  const lower = title.toLowerCase()
  if (category === 'Accessibility') return lower.includes('alt') || lower.includes('image') ? Eye : AlertCircle
  if (category === 'SEO') return Search
  if (category === 'Performance') return Gauge
  if (lower.includes('cta') || lower.includes('call') || lower.includes('button')) return Zap
  if (lower.includes('viewport') || lower.includes('mobile') || lower.includes('responsive')) return Shield
  if (lower.includes('navigation') || lower.includes('link') || lower.includes('clutter')) return TrendingUp
  return Lightbulb
}

const priorityConfig = {
  High: {
    container: 'bg-red-500/5 border-red-500/25',
    badge: 'bg-red-500/10 text-red-700 dark:text-red-300 border border-red-500/30',
    icon: 'text-red-600 dark:text-red-400',
    label: 'High Priority',
  },
  Medium: {
    container: 'bg-amber-500/5 border-amber-500/25',
    badge: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
    icon: 'text-amber-600 dark:text-amber-400',
    label: 'Medium Priority',
  },
  Low: {
    container: 'bg-background/60 border-border',
    badge: 'bg-accent text-accent-foreground border border-primary/25',
    icon: 'text-primary',
    label: 'Low Priority',
  },
}

export function AIInsights({
  suggestions,
  suggestionSource,
  hasReport = true,
  reportId,
  reportUrl,
}: AIInsightsProps) {
  const summary = summarizeRecommendations(suggestions, suggestionSource)
  const sourceMeta = getSuggestionSourceMeta(suggestionSource)

  if (!hasReport) {
    return (
      <div className="flex flex-col items-center justify-center py-8 text-center text-muted-foreground space-y-2">
        <Lightbulb className="w-7 h-7 opacity-50" />
        <p className="text-sm font-medium text-foreground">No analyses recorded yet</p>
        <p className="text-xs text-muted-foreground max-w-xs">
          Run your first website analysis to view prioritized UX, accessibility, SEO, and performance recommendations here.
        </p>
      </div>
    )
  }

  if (summary.total === 0) {
    return (
      <div className="surface-subcard p-5 space-y-3">
        <div className="flex items-start gap-3">
          <CheckCircle2 className="w-5 h-5 text-primary flex-shrink-0 mt-0.5" />
          <div className="space-y-1.5 min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-sm font-medium text-foreground">
                No actionable issues triggered for this report
              </p>
              <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${sourceMeta.badgeClass}`}>
                {sourceMeta.badge}
              </span>
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              {sourceMeta.isAi
                ? 'Claude AI returned 0 recommendation items for this analyzed snapshot. Check the Core Web Vitals and HTML diagnostics panels for detailed signal values.'
                : 'All evaluated static HTML and threshold checks passed without triggering automated rule-based warnings. Note that live browser visual layout, keyboard focus traversal, and WCAG color contrast require manual browser testing.'}
            </p>
            {(reportUrl || reportId) && (
              <div className="flex flex-wrap items-center gap-3 pt-1 text-xs">
                {reportId && (
                  <Link href={`/reports/${reportId}`} className="text-primary font-medium hover:underline">
                    Inspect full Report #{reportId} &rarr;
                  </Link>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {summary.items.map((item, idx) => {
        const Icon = pickCategoryIcon(item.category, item.title)
        const config = priorityConfig[item.priority]

        return (
          <article
            key={idx}
            className={`border rounded-md p-4 transition-colors ${config.container}`}
          >
            <div className="flex items-start gap-3">
              <Icon className={`w-4 h-4 mt-0.5 flex-shrink-0 ${config.icon}`} aria-hidden="true" />
              <div className="flex-1 min-w-0 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="font-semibold text-sm text-foreground">{item.title}</h4>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-muted text-foreground border border-border">
                      {item.category}
                    </span>
                    <span className={`text-[11px] font-medium px-2 py-0.5 rounded ${config.badge}`}>
                      {config.label}
                    </span>
                    <span className={`text-[11px] font-medium px-2 py-0.5 rounded ${sourceMeta.badgeClass}`}>
                      {sourceMeta.isAi ? 'Claude AI' : 'Rule-Based'}
                    </span>
                  </div>
                </div>

                <div className="space-y-1 text-xs leading-relaxed">
                  <p className="text-muted-foreground">
                    <strong className="text-foreground font-medium">Explanation:</strong>{' '}
                    {item.explanation}
                  </p>
                  <p className="text-foreground/90">
                    <strong className="text-primary font-medium">Suggested improvement:</strong>{' '}
                    {item.suggestedImprovement}
                  </p>
                </div>
              </div>
            </div>
          </article>
        )
      })}
    </div>
  )
}
