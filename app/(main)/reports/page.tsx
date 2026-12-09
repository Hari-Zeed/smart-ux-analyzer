'use client'

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { ArrowRight, Download, FileText, Globe, Search } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { getDataSourceMeta, getSuggestionSourceMeta } from '@/components/ai-insights'
import { downloadReportPdf, fetchReports } from '@/lib/db-api'
import { useAuth } from '@/contexts/auth-context'
import type { AnalysisResult } from '@/lib/api'

function scorePillClass(score: number): string {
  if (score >= 80) return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
  if (score >= 60) return 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/30'
  return 'bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/30'
}

export default function ReportsPage() {
  const [reports, setReports] = useState<AnalysisResult[]>([])
  const [loading, setLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [sourceFilter, setSourceFilter] = useState<'all' | 'pagespeed' | 'html_only'>('all')
  const [downloadingId, setDownloadingId] = useState<number | null>(null)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const { user } = useAuth()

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

  const filteredReports = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return reports.filter((report) => {
      const matchesQuery = !q || report.url.toLowerCase().includes(q) || String(report.id).includes(q)
      const isPsi = report.data_source === 'pagespeed'
      const matchesSource =
        sourceFilter === 'all' ||
        (sourceFilter === 'pagespeed' && isPsi) ||
        (sourceFilter === 'html_only' && !isPsi)
      return matchesQuery && matchesSource
    })
  }, [reports, searchQuery, sourceFilter])

  const handleDownload = async (e: React.MouseEvent, id: number) => {
    e.stopPropagation()
    e.preventDefault()
    setDownloadingId(id)
    setDownloadError(null)
    try {
      await downloadReportPdf(id)
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Failed to download PDF report.')
    } finally {
      setDownloadingId(null)
    }
  }

  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      <PageHeader
        title="Reports"
        description="Saved UX, accessibility, performance, and SEO reports persisted in the database."
        actions={
          <Link href="/analyze">
            <Button size="lg">
              <Globe className="w-4 h-4" />
              <span>New Report</span>
            </Button>
          </Link>
        }
      />

      {reports.length > 0 && (
        <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
          <search className="relative flex-1 max-w-md">
            <Search className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <label htmlFor="reports-search-input" className="sr-only">
              Filter saved reports by URL or ID
            </label>
            <input
              id="reports-search-input"
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter reports by URL or ID…"
              className="w-full h-9 pl-9 pr-3 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary"
            />
          </search>

          <div
            className="inline-flex gap-1 p-1 bg-card border border-border rounded-md self-start sm:self-auto"
            role="group"
            aria-label="Filter by measurement source"
          >
            {(
              [
                ['all', 'All Sources'],
                ['pagespeed', 'PageSpeed'],
                ['html_only', 'HTML-Only'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setSourceFilter(key)}
                aria-pressed={sourceFilter === key}
                className={`px-2.5 py-1 rounded text-xs font-medium transition-colors cursor-pointer ${
                  sourceFilter === key
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {downloadError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 p-4 rounded-lg bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-300 text-xs font-medium"
        >
          <span>{downloadError}</span>
          <button
            type="button"
            onClick={() => setDownloadError(null)}
            className="underline hover:opacity-80 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-56 bg-card border border-border rounded-lg animate-pulse" />
          ))}
        </div>
      ) : filteredReports.length === 0 ? (
        <div className="surface-card p-10 text-center max-w-lg mx-auto space-y-3">
          <FileText className="w-10 h-10 mx-auto text-muted-foreground/45" />
          <h2 className="text-base font-semibold text-foreground">
            {reports.length === 0 ? 'No Reports Found' : 'No Matching Reports'}
          </h2>
          <p className="text-xs text-muted-foreground leading-relaxed">
            {reports.length === 0
              ? 'You have not generated any UX reports yet. Run a website audit to save your first report.'
              : 'No saved reports match the current URL search or source filter.'}
          </p>
          {reports.length === 0 && (
            <div className="pt-2">
              <Link href="/analyze">
                <Button>
                  Analyze a Website <ArrowRight className="w-4 h-4" />
                </Button>
              </Link>
            </div>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredReports.map((report) => {
            const dataMeta = getDataSourceMeta(report.data_source)
            const sugMeta = getSuggestionSourceMeta(report.suggestion_source)

            return (
              <article
                key={report.id}
                className="surface-card-interactive p-5 flex flex-col justify-between gap-4"
              >
                <div className="space-y-4">
                  {/* Top row: Report ID & Overall UX Score */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-muted-foreground tabular-metrics">
                        Report #{report.id}
                      </p>
                      <a
                        href={report.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="block text-sm font-semibold text-foreground hover:text-primary transition-colors truncate mt-0.5"
                        title={report.url}
                      >
                        {report.url}
                      </a>
                    </div>
                    <span
                      className={`px-2.5 py-1 rounded border text-xs font-semibold tabular-metrics flex-shrink-0 ${scorePillClass(report.ux_score)}`}
                    >
                      UX {report.ux_score}
                    </span>
                  </div>

                  {/* Provenance Badges */}
                  <div className="flex flex-wrap gap-1.5">
                    <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${dataMeta.badgeClass}`}>
                      {report.data_source === 'pagespeed' ? 'PageSpeed + HTML' : 'HTML-Only'}
                    </span>
                    <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${sugMeta.badgeClass}`}>
                      {sugMeta.isAi ? 'Claude AI' : 'Rule-Based'}
                    </span>
                  </div>

                  {/* Sub-score Strip */}
                  <div className="grid grid-cols-3 gap-2 text-center surface-subcard p-2.5">
                    <div>
                      <p className="text-[11px] text-muted-foreground">A11y</p>
                      <p className="text-sm font-semibold text-foreground tabular-metrics mt-0.5">
                        {report.accessibility}
                      </p>
                    </div>
                    <div className="border-x border-border">
                      <p className="text-[11px] text-muted-foreground">Perf</p>
                      <p className="text-sm font-semibold text-foreground tabular-metrics mt-0.5">
                        {report.performance}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-muted-foreground">SEO</p>
                      <p className="text-sm font-semibold text-foreground tabular-metrics mt-0.5">
                        {report.seo}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="space-y-3 pt-2 border-t border-border">
                  <p className="text-[11px] text-muted-foreground tabular-metrics">{report.created_at}</p>
                  <div className="flex gap-2">
                    <Link href={`/reports/${report.id}`} className="flex-1">
                      <Button variant="outline" size="sm" className="w-full">
                        View Report
                      </Button>
                    </Link>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={(e) => handleDownload(e, report.id)}
                      disabled={downloadingId === report.id}
                      title="Download PDF"
                      className="border"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>{downloadingId === report.id ? '…' : 'PDF'}</span>
                    </Button>
                  </div>
                </div>
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}
