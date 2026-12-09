'use client'

import dynamic from 'next/dynamic'
import { Suspense, useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import Link from 'next/link'
import { ArrowRight, Eye, Globe, Search, TrendingUp, Zap } from 'lucide-react'
import { KPICard } from '@/components/kpi-card'
import { PageHeader } from '@/components/page-header'
import { Button } from '@/components/ui/button'
import { fetchReports } from '@/lib/db-api'
import { useAuth } from '@/contexts/auth-context'
import type { AnalysisResult } from '@/lib/api'
import { AIInsights, getDataSourceMeta, getSuggestionSourceMeta } from '@/components/ai-insights'

const CircularProgress = dynamic(
  () => import('@/components/circular-progress').then((mod) => ({ default: mod.CircularProgress })),
  { loading: () => <div className="h-56 bg-muted/40 rounded-md animate-pulse" /> },
)

const HeatmapVisualization = dynamic(
  () => import('@/components/heatmap-visualization').then((mod) => ({ default: mod.HeatmapVisualization })),
  { loading: () => <div className="h-72 bg-muted/40 rounded-md animate-pulse" /> },
)

function formatDate(dateStr: string): string {
  if (!dateStr) return 'Recently'
  try {
    const d = new Date(dateStr)
    if (isNaN(d.getTime())) return dateStr
    const now = new Date()
    const diffMs = now.getTime() - d.getTime()
    const diffMins = Math.floor(diffMs / (1000 * 60))
    const diffHours = Math.floor(diffMs / (1000 * 60 * 60))
    const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))

    if (diffMins < 2) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    if (diffHours < 24) return `${diffHours}h ago`
    if (diffDays < 7) return `${diffDays}d ago`
    return d.toLocaleDateString()
  } catch {
    return dateStr
  }
}

function scoreLabel(score: number): string {
  if (score >= 90) return 'Excellent'
  if (score >= 75) return 'Good'
  if (score >= 60) return 'Fair'
  if (score >= 40) return 'Needs Work'
  return 'Poor'
}

function scoreBadgeClass(score: number): string {
  if (score >= 80) return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
  if (score >= 60) return 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/30'
  return 'bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/30'
}

export default function DashboardPage() {
  const router = useRouter()
  const { user } = useAuth()
  const [ctaUrl, setCtaUrl] = useState('')
  const [reports, setReports] = useState<AnalysisResult[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function loadData() {
      setLoading(true)
      const userId = user ? String(user.id) : undefined
      const data = await fetchReports(userId)
      setReports(data)
      setLoading(false)
    }
    loadData()
  }, [user])

  const handleQuickAnalyze = (e: React.FormEvent) => {
    e.preventDefault()
    const trimmed = ctaUrl.trim()
    if (!trimmed) {
      router.push('/analyze')
      return
    }
    router.push(`/analyze?url=${encodeURIComponent(trimmed)}`)
  }

  const total = reports.length
  const avgUx = total > 0 ? Math.round(reports.reduce((acc, r) => acc + r.ux_score, 0) / total) : 0
  const avgAcc = total > 0 ? Math.round(reports.reduce((acc, r) => acc + r.accessibility, 0) / total) : 0
  const avgPerf = total > 0 ? Math.round(reports.reduce((acc, r) => acc + r.performance, 0) / total) : 0
  const avgSeo = total > 0 ? Math.round(reports.reduce((acc, r) => acc + r.seo, 0) / total) : 0
  const latestReport = reports.length > 0 ? reports[0] : null

  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      <PageHeader
        title="Dashboard"
        description={`Welcome back, ${user?.name || 'User'}. Monitor saved website audits and launch new UX analyses.`}
        actions={
          <Link href="/analyze">
            <Button size="lg">
              Analyze Website
              <ArrowRight className="w-4 h-4" />
            </Button>
          </Link>
        }
      />

      {/* Quick URL Launch Bar */}
      <section className="surface-card p-4 sm:p-5" aria-label="Quick URL analysis">
        <form onSubmit={handleQuickAnalyze} className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center">
          <div className="relative flex-1">
            <Globe className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <label htmlFor="dashboard-url-input" className="sr-only">
              Website URL to analyze
            </label>
            <input
              id="dashboard-url-input"
              type="url"
              value={ctaUrl}
              onChange={(e) => setCtaUrl(e.target.value)}
              placeholder="Enter website URL to inspect (e.g. https://example.com)"
              autoComplete="url"
              autoCapitalize="none"
              spellCheck={false}
              className="w-full h-10 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary"
            />
          </div>
          <Button id="dashboard-analyze-btn" type="submit" size="lg" variant="secondary" className="border">
            <Zap className="w-4 h-4 text-primary" />
            <span>Start Audit</span>
          </Button>
        </form>
      </section>

      {/* Summary KPI Cards — Real User Report Aggregates */}
      <section aria-label="Score overview" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KPICard
          title="UX Score"
          value={total > 0 ? avgUx : '--'}
          unit={total > 0 ? '/100' : ''}
          icon={Zap}
          trend={total === 1 ? '1 saved analysis' : total > 1 ? `${total} saved analyses` : 'No data yet'}
          color="primary"
          chartData={reports.length > 0 ? reports.slice(0, 7).map((r) => r.ux_score).reverse() : undefined}
        />
        <KPICard
          title="Accessibility Score"
          value={total > 0 ? avgAcc : '--'}
          unit={total > 0 ? '/100' : ''}
          icon={Eye}
          trend={total === 1 ? '1 saved report' : total > 1 ? `Avg across ${total} reports` : 'No data yet'}
          color="accent"
          chartData={reports.length > 0 ? reports.slice(0, 7).map((r) => r.accessibility).reverse() : undefined}
        />
        <KPICard
          title="SEO Score"
          value={total > 0 ? avgSeo : '--'}
          unit={total > 0 ? '/100' : ''}
          icon={Search}
          trend={total === 1 ? '1 saved report' : total > 1 ? `Avg across ${total} reports` : 'No data yet'}
          color="emerald"
          chartData={reports.length > 0 ? reports.slice(0, 7).map((r) => r.seo).reverse() : undefined}
        />
        <KPICard
          title="Performance Index"
          value={total > 0 ? avgPerf : '--'}
          unit={total > 0 ? '/100' : ''}
          icon={TrendingUp}
          trend={total === 1 ? '1 saved report' : total > 1 ? `Avg across ${total} reports` : 'No data yet'}
          note={
            total > 0
              ? 'PageSpeed/HTML load signal — not proof the site is defect-free.'
              : undefined
          }
          color="amber"
          chartData={reports.length > 0 ? reports.slice(0, 7).map((r) => r.performance).reverse() : undefined}
        />
      </section>

      {/* Recent Analyses Table + Latest Report Snapshot */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <section className="lg:col-span-2 surface-card overflow-hidden flex flex-col">
          <div className="px-5 py-4 border-b border-border flex items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-foreground">Recent Analyses</h2>
              <p className="text-xs text-muted-foreground mt-0.5">
                Saved website audits ordered by most recent run
              </p>
            </div>
            <Link href="/reports" className="text-xs font-medium text-primary hover:underline flex-shrink-0">
              View All ({total}) &rarr;
            </Link>
          </div>

          {loading ? (
            <div className="p-5 space-y-3">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-11 bg-muted/50 rounded-md animate-pulse" />
              ))}
            </div>
          ) : reports.length === 0 ? (
            <div className="py-12 px-6 text-center space-y-3 my-auto">
              <Globe className="w-8 h-8 mx-auto text-muted-foreground/50" />
              <div className="space-y-1">
                <p className="text-sm font-medium text-foreground">No analyses recorded yet</p>
                <p className="text-xs text-muted-foreground max-w-sm mx-auto">
                  Submit a public URL above or open the Website Analysis workflow to generate your first saved report.
                </p>
              </div>
              <div className="pt-1">
                <Link href="/analyze">
                  <Button size="sm">Analyze Website</Button>
                </Link>
              </div>
            </div>
          ) : (
            <div
              className="overflow-x-auto"
              tabIndex={0}
              role="region"
              aria-label="Recent website analyses"
            >
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-border bg-muted/40">
                    <th className="px-5 py-2.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                      Website
                    </th>
                    <th className="px-4 py-2.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                      Source
                    </th>
                    <th className="px-4 py-2.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                      UX Score
                    </th>
                    <th className="px-4 py-2.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground whitespace-nowrap">
                      Analyzed
                    </th>
                    <th className="px-5 py-2.5 text-right text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                      Report
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {reports.slice(0, 6).map((item) => {
                    const sourceMeta = getDataSourceMeta(item.data_source)
                    return (
                      <tr
                        key={item.id}
                        className="hover:bg-muted/35 transition-colors"
                      >
                        <td className="px-5 py-3 text-sm font-medium text-foreground max-w-[220px] truncate">
                          <Link href={`/reports/${item.id}`} className="hover:text-primary transition-colors">
                            {item.url}
                          </Link>
                        </td>
                        <td className="px-4 py-3 text-xs whitespace-nowrap">
                          <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${sourceMeta.badgeClass}`}>
                            {item.data_source === 'pagespeed' ? 'PageSpeed' : 'HTML-Only'}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs whitespace-nowrap">
                          <span className={`inline-flex items-center px-2 py-0.5 rounded border font-medium tabular-metrics ${scoreBadgeClass(item.ux_score)}`}>
                            {item.ux_score}/100
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap tabular-metrics">
                          {formatDate(item.created_at)}
                        </td>
                        <td className="px-5 py-3 text-right whitespace-nowrap">
                          <Link
                            href={`/reports/${item.id}`}
                            className="text-xs font-medium text-primary hover:underline"
                          >
                            #{item.id} &rarr;
                          </Link>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="surface-card p-5 flex flex-col justify-between">
          <div>
            <h2 className="text-sm font-semibold text-foreground">Latest Snapshot</h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              Most recent saved UX evaluation
            </p>
          </div>

          <div className="py-4 flex justify-center">
            <Suspense fallback={<div className="h-48 w-48 rounded-full bg-muted animate-pulse" />}>
              <CircularProgress
                value={latestReport ? latestReport.ux_score : 0}
                label={latestReport ? scoreLabel(latestReport.ux_score) : 'No Data'}
                sublabel={latestReport ? latestReport.url : 'Run an analysis to populate metrics'}
                size={176}
              />
            </Suspense>
          </div>

          <div className="pt-4 border-t border-border space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span className="text-muted-foreground">Total Reports Saved</span>
              <span className="font-semibold text-foreground tabular-metrics">{total}</span>
            </div>
            <Link href={latestReport ? `/reports/${latestReport.id}` : '/reports'} className="block">
              <Button variant="outline" className="w-full" size="sm">
                {latestReport ? `Open Report #${latestReport.id}` : 'View Reports'}
              </Button>
            </Link>
          </div>
        </section>
      </div>

      {/* Recommendations + UX Priority & Conceptual Attention Model */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {(() => {
          const sugMeta = getSuggestionSourceMeta(latestReport?.suggestion_source)
          return (
            <section className="surface-card p-5 space-y-4">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center flex-wrap gap-2">
                  <h2 className="text-sm font-semibold text-foreground">
                    {latestReport ? sugMeta.heading : 'Recommendations'}
                  </h2>
                  {latestReport && (
                    <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${sugMeta.badgeClass}`}>
                      {sugMeta.badge}
                    </span>
                  )}
                </div>
                {latestReport && (
                  <span className="text-xs text-muted-foreground truncate max-w-[200px]" title={latestReport.url}>
                    {latestReport.url}
                  </span>
                )}
              </div>

              <div className={(latestReport?.suggestions?.length ?? 0) > 0 ? 'max-h-[420px] overflow-y-auto pr-1' : ''}>
                <AIInsights
                  suggestions={latestReport?.suggestions}
                  suggestionSource={latestReport?.suggestion_source}
                  hasReport={Boolean(latestReport)}
                  reportId={latestReport?.id}
                  reportUrl={latestReport?.url}
                />
              </div>
            </section>
          )
        })()}

        <section className="surface-card p-5">
          <Suspense fallback={<div className="h-72 bg-muted/40 rounded-md animate-pulse" />}>
            <HeatmapVisualization
              key={latestReport?.id ?? 'none'}
              uxScore={latestReport ? latestReport.ux_score : avgUx}
              report={latestReport}
            />
          </Suspense>
        </section>
      </div>
    </div>
  )
}
