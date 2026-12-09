'use client'

import { use, useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ArrowLeft, Calendar, Download, Eye, Globe, Search, TrendingUp, Zap } from 'lucide-react'
import { CircularProgress } from '@/components/circular-progress'
import { KPICard } from '@/components/kpi-card'
import { PageHeader } from '@/components/page-header'
import { AIInsights, getDataSourceMeta, getSuggestionSourceMeta } from '@/components/ai-insights'
import { AnalysisTransparencyPanels } from '@/components/analysis-transparency'
import { HeatmapVisualization } from '@/components/heatmap-visualization'
import { Button } from '@/components/ui/button'
import { downloadReportPdf, fetchReportById } from '@/lib/db-api'
import type { AnalysisResult } from '@/lib/api'

export default function ReportDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const resolvedParams = use(params)
  const reportId = resolvedParams.id
  const router = useRouter()

  const [report, setReport] = useState<AnalysisResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [isDownloading, setIsDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  useEffect(() => {
    async function loadReport() {
      setLoading(true)
      const data = await fetchReportById(reportId)
      setReport(data)
      setLoading(false)
    }
    loadReport()
  }, [reportId])

  const handleDownload = async () => {
    if (!report) return
    setIsDownloading(true)
    setDownloadError(null)
    try {
      await downloadReportPdf(report.id)
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Failed to download PDF report.')
    } finally {
      setIsDownloading(false)
    }
  }

  if (loading) {
    return (
      <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6 animate-pulse">
        <div className="h-14 bg-muted rounded-md w-2/3" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-28 bg-card border border-border rounded-lg" />
          ))}
        </div>
        <div className="h-80 bg-card border border-border rounded-lg" />
      </div>
    )
  }

  if (!report) {
    return (
      <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8">
        <div className="surface-card p-10 text-center max-w-lg mx-auto space-y-3">
          <h1 className="text-lg font-semibold text-foreground">Report Not Found</h1>
          <p className="text-xs text-muted-foreground">
            The requested report #{reportId} could not be found or is unavailable for this account.
          </p>
          <div className="pt-2">
            <Link href="/reports">
              <Button variant="outline">&larr; Back to Reports</Button>
            </Link>
          </div>
        </div>
      </div>
    )
  }

  const sugMeta = getSuggestionSourceMeta(report.suggestion_source)
  const dataMeta = getDataSourceMeta(report.data_source)

  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      <PageHeader
        title={`Report #${report.id}`}
        leading={
          <button
            type="button"
            onClick={() => router.back()}
            aria-label="Go back"
            title="Back"
            className="inline-flex items-center justify-center w-9 h-9 rounded-md border border-border bg-card text-foreground hover:bg-muted transition-colors cursor-pointer"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
        }
        badge={
          <div className="flex flex-wrap items-center gap-1.5">
            <span className={`px-2 py-0.5 rounded text-xs font-medium ${dataMeta.badgeClass}`}>
              {dataMeta.label}
            </span>
            <span className={`px-2 py-0.5 rounded text-xs font-medium ${sugMeta.badgeClass}`}>
              {sugMeta.badge}
            </span>
          </div>
        }
        actions={
          <Button onClick={handleDownload} disabled={isDownloading} size="lg">
            <Download className="w-4 h-4" />
            <span>{isDownloading ? 'Downloading…' : 'Download PDF Report'}</span>
          </Button>
        }
      />

      {/* Target URL & Timestamp Metadata Strip */}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-muted-foreground -mt-2">
        <span className="flex items-center gap-1.5 min-w-0">
          <Globe className="w-3.5 h-3.5 text-primary flex-shrink-0" />
          <a
            href={report.url}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-foreground hover:text-primary underline underline-offset-2 truncate"
          >
            {report.url}
          </a>
        </span>
        <span className="flex items-center gap-1.5 tabular-metrics">
          <Calendar className="w-3.5 h-3.5 flex-shrink-0" />
          <span>{report.created_at}</span>
        </span>
      </div>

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

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KPICard
          title="UX Score"
          value={report.ux_score}
          unit="/100"
          icon={Zap}
          trend={
            report.score_breakdown?.ux_score?.basis === 'measured_only_html_unavailable'
              ? 'PageSpeed only (no HTML)'
              : report.data_source === 'pagespeed'
              ? 'Measured + HTML heuristics'
              : 'HTML heuristic estimate'
          }
          note={
            report.score_breakdown?.ux_score?.basis === 'measured_only_html_unavailable'
              ? 'HTML heuristics unavailable; re-weighted from measured PageSpeed only.'
              : undefined
          }
          color="primary"
        />
        <KPICard
          title="Accessibility"
          value={report.accessibility}
          unit="/100"
          icon={Eye}
          trend={report.data_source === 'pagespeed' ? 'Measured (Lighthouse)' : 'HTML static audit'}
          color="accent"
        />
        <KPICard
          title="Performance"
          value={report.performance}
          unit="/100"
          icon={TrendingUp}
          trend={report.data_source === 'pagespeed' ? 'Measured (PageSpeed)' : 'HTML timing estimate'}
          note={
            report.data_source === 'pagespeed'
              ? 'Single-run load/audit score — not full-site defect proof.'
              : 'Estimated from HTML transfer speed & payload size only.'
          }
          color="emerald"
        />
        <KPICard
          title="SEO"
          value={report.seo}
          unit="/100"
          icon={Search}
          trend={
            report.score_breakdown?.seo?.basis === 'measured_lighthouse_html_unavailable'
              ? 'Measured (Lighthouse only)'
              : report.data_source === 'pagespeed'
              ? 'Measured + HTML audit'
              : 'HTML SEO audit'
          }
          color="amber"
        />
      </div>

      {/* Overall Score + Attention Wireframe */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <section className="surface-card p-6 flex flex-col items-center justify-center">
          <h2 className="text-sm font-semibold text-foreground mb-4">Overall UX Score</h2>
          <CircularProgress
            value={report.ux_score}
            label={report.ux_score >= 75 ? 'Good' : 'Needs Work'}
            sublabel="Saved analysis snapshot"
            size={184}
          />
        </section>

        <section className="surface-card p-6 lg:col-span-2">
          <HeatmapVisualization key={report.id} uxScore={report.ux_score} report={report} />
        </section>
      </div>

      {/* Core Web Vitals, Score Basis, Diagnostics & Limitations */}
      <AnalysisTransparencyPanels result={report} />

      {/* Recommendations */}
      <section className="surface-card p-6 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center flex-wrap gap-2">
            <h2 className="text-sm font-semibold text-foreground flex items-center gap-2">
              <Zap className="w-4 h-4 text-primary" />
              {sugMeta.heading} ({report.suggestions?.length ?? 0})
            </h2>
            <span className={`px-2 py-0.5 rounded text-xs font-medium ${sugMeta.badgeClass}`}>
              {sugMeta.badge}
            </span>
            <span className={`px-2 py-0.5 rounded text-xs font-medium ${dataMeta.badgeClass}`}>
              {dataMeta.label}
            </span>
          </div>
        </div>
        <AIInsights
          suggestions={report.suggestions}
          suggestionSource={report.suggestion_source}
          hasReport={true}
          reportId={report.id}
          reportUrl={report.url}
        />
      </section>
    </div>
  )
}
