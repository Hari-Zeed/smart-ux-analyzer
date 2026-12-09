'use client'

import dynamic from 'next/dynamic'
import { Suspense, useCallback, useEffect, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { AlertTriangle, CheckCircle2, Download, Eye, Search, Share2, TrendingUp, Zap } from 'lucide-react'
import { AnalyzeInputSection } from '@/components/analyze-input-section'
import { KPICard } from '@/components/kpi-card'
import { PageHeader } from '@/components/page-header'
import { getDataSourceMeta, getSuggestionSourceMeta } from '@/components/ai-insights'
import { AnalysisTransparencyPanels } from '@/components/analysis-transparency'
import { Button } from '@/components/ui/button'
import { analyzeUrl, ApiError, type AnalysisResult } from '@/lib/api'
import { downloadReportPdf } from '@/lib/db-api'
import { useAuth } from '@/contexts/auth-context'

const CircularProgress = dynamic(
  () => import('@/components/circular-progress').then((m) => ({ default: m.CircularProgress })),
  { loading: () => <div className="h-56 bg-muted/40 rounded-md animate-pulse" /> },
)

const AIInsights = dynamic(
  () => import('@/components/ai-insights').then((m) => ({ default: m.AIInsights })),
  { loading: () => <div className="h-72 bg-muted/40 rounded-md animate-pulse" /> },
)

const HeatmapVisualization = dynamic(
  () => import('@/components/heatmap-visualization').then((m) => ({ default: m.HeatmapVisualization })),
  { loading: () => <div className="h-72 bg-muted/40 rounded-md animate-pulse" /> },
)

function scoreLabel(score: number): string {
  if (score >= 90) return 'Excellent'
  if (score >= 75) return 'Good'
  if (score >= 60) return 'Fair'
  if (score >= 40) return 'Needs Work'
  return 'Poor'
}

function scoreSublabel(score: number): string {
  if (score >= 90) return 'Strong baseline across evaluated checks'
  if (score >= 75) return 'Healthy baseline with clear optimization areas'
  if (score >= 60) return 'Moderate UX and technical gaps identified'
  if (score >= 40) return 'Significant structural issues detected'
  return 'Critical issues found across core checks'
}

function barColor(value: number): string {
  if (value >= 80) return 'bg-primary'
  if (value >= 60) return 'bg-amber-500'
  return 'bg-red-500'
}

const ANALYSIS_STAGES = [
  'Validating public destination & fetching HTML document…',
  'Inspecting DOM landmarks, accessibility, SEO, and internal assets…',
  'Requesting PageSpeed Insights telemetry & assembling recommendations…',
]

function ResultsSkeleton({ stageIndex }: { stageIndex: number }) {
  return (
    <div className="space-y-6" aria-live="polite" aria-busy="true">
      <div className="surface-card p-5 space-y-3">
        <p className="text-xs font-semibold uppercase tracking-wider text-primary">
          Running Audit
        </p>
        <div className="space-y-2">
          {ANALYSIS_STAGES.map((stage, idx) => (
            <div key={stage} className="flex items-center gap-2.5 text-xs">
              <span
                className={`w-2 h-2 rounded-full flex-shrink-0 ${
                  idx < stageIndex
                    ? 'bg-primary'
                    : idx === stageIndex
                    ? 'bg-primary animate-pulse'
                    : 'bg-border'
                }`}
              />
              <span className={idx <= stageIndex ? 'text-foreground font-medium' : 'text-muted-foreground'}>
                {stage}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
        {[...Array(4)].map((_, i) => (
          <div key={i} className="h-28 bg-card border border-border rounded-lg" />
        ))}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 animate-pulse">
        <div className="h-72 bg-card border border-border rounded-lg" />
        <div className="h-72 bg-card border border-border rounded-lg lg:col-span-2" />
      </div>
    </div>
  )
}

function ErrorBanner({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 p-4 rounded-lg bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-300"
    >
      <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
      <div className="flex-1 text-xs">
        <p className="font-semibold text-sm">Analysis Failed</p>
        <p className="mt-0.5 opacity-90">{message}</p>
      </div>
      <button
        type="button"
        onClick={onDismiss}
        className="text-xs font-medium underline hover:opacity-80 cursor-pointer"
      >
        Dismiss
      </button>
    </div>
  )
}

export default function AnalyzePage() {
  const searchParams = useSearchParams()
  const router = useRouter()
  const { user } = useAuth()
  const [isLoading, setIsLoading] = useState(false)
  const [stageIndex, setStageIndex] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<AnalysisResult | null>(null)
  const [analyzedUrl, setAnalyzedUrl] = useState('')
  const [isDownloading, setIsDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [copiedShare, setCopiedShare] = useState(false)

  useEffect(() => {
    if (!isLoading) {
      setStageIndex(0)
      return
    }
    const t1 = setTimeout(() => setStageIndex(1), 900)
    const t2 = setTimeout(() => setStageIndex(2), 2200)
    return () => {
      clearTimeout(t1)
      clearTimeout(t2)
    }
  }, [isLoading])

  const handleAnalyze = useCallback(
    async (url: string) => {
      setError(null)
      if (!url.trim()) {
        setError('Please enter a URL to analyze.')
        return
      }
      if (!/^https?:\/\//i.test(url.trim())) {
        setError('URL must start with http:// or https://')
        return
      }

      setIsLoading(true)
      setResult(null)
      setDownloadError(null)

      try {
        const userId = user ? String(user.id) : 'guest'
        const data = await analyzeUrl(url, userId)
        setResult(data)
        setAnalyzedUrl(url)
      } catch (err) {
        if (err instanceof ApiError) {
          setError(err.message)
        } else {
          setError('An unexpected error occurred. Please try again.')
        }
      } finally {
        setIsLoading(false)
      }
    },
    [user],
  )

  useEffect(() => {
    const urlParam = searchParams.get('url')
    if (urlParam) {
      handleAnalyze(urlParam)
    }
  }, [searchParams, handleAnalyze])

  const handleReset = () => {
    setResult(null)
    setError(null)
    setAnalyzedUrl('')
    setDownloadError(null)
  }

  const handleDownloadPdf = async () => {
    if (!result) return
    setIsDownloading(true)
    setDownloadError(null)
    try {
      await downloadReportPdf(result.id)
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Failed to download PDF report.')
    } finally {
      setIsDownloading(false)
    }
  }

  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      {!result && (
        <>
          <PageHeader
            title="Website Analysis"
            description="Audit any public website URL for UX structure, accessibility, SEO signals, and PageSpeed telemetry."
          />

          {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

          <AnalyzeInputSection
            onAnalyze={handleAnalyze}
            isLoading={isLoading}
            error={error}
            initialUrl={searchParams.get('url') ?? ''}
          />
        </>
      )}

      {isLoading && <ResultsSkeleton stageIndex={stageIndex} />}

      {result && !isLoading && (
        <>
          <PageHeader
            title="Analysis Results"
            description={
              analyzedUrl
                ? `Target URL: ${analyzedUrl}`
                : 'Audit results persisted to database'
            }
            badge={
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 text-xs font-medium">
                <CheckCircle2 className="w-3.5 h-3.5" />
                Saved to DB (Report #{result.id})
              </span>
            }
            actions={
              <>
                <Button variant="outline" onClick={() => router.push(`/reports/${result.id}`)}>
                  View Saved Report &rarr;
                </Button>
                <Button onClick={handleReset}>New Analysis</Button>
              </>
            }
          />

          {/* Summary KPI Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <KPICard
              title="UX Score"
              value={result.ux_score}
              unit="/100"
              icon={Zap}
              trend={
                result.score_breakdown?.ux_score?.basis === 'measured_only_html_unavailable'
                  ? 'PageSpeed only (no HTML)'
                  : result.data_source === 'pagespeed'
                  ? 'Measured + HTML heuristics'
                  : 'HTML heuristic estimate'
              }
              note={
                result.score_breakdown?.ux_score?.basis === 'measured_only_html_unavailable'
                  ? 'HTML heuristics unavailable; re-weighted from measured PageSpeed only.'
                  : undefined
              }
              color="primary"
            />
            <KPICard
              title="Accessibility"
              value={result.accessibility}
              unit="/100"
              icon={Eye}
              trend={result.data_source === 'pagespeed' ? 'Measured (Lighthouse)' : 'HTML static audit'}
              color="accent"
            />
            <KPICard
              title="Performance"
              value={result.performance}
              unit="/100"
              icon={TrendingUp}
              trend={result.data_source === 'pagespeed' ? 'Measured (PageSpeed)' : 'HTML timing estimate'}
              note={
                result.data_source === 'pagespeed'
                  ? 'Single-run load/audit score — not full-site defect proof.'
                  : 'Estimated from HTML transfer speed & payload size only.'
              }
              color="emerald"
            />
            <KPICard
              title="SEO"
              value={result.seo}
              unit="/100"
              icon={Search}
              trend={
                result.score_breakdown?.seo?.basis === 'measured_lighthouse_html_unavailable'
                  ? 'Measured (Lighthouse only)'
                  : result.data_source === 'pagespeed'
                  ? 'Measured + HTML audit'
                  : 'HTML SEO audit'
              }
              color="amber"
            />
          </div>

          {/* Overall Gauge + Simulated Attention Wireframe */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <Suspense fallback={<div className="h-72 bg-card border border-border rounded-lg animate-pulse" />}>
              <section className="surface-card p-6 flex flex-col justify-between">
                <h2 className="text-sm font-semibold text-foreground text-center">
                  Overall UX Score
                </h2>

                <div className="py-4 flex justify-center">
                  <CircularProgress
                    value={result.ux_score}
                    label={scoreLabel(result.ux_score)}
                    sublabel={scoreSublabel(result.ux_score)}
                    size={184}
                  />
                </div>

                <div className="pt-4 border-t border-border space-y-2.5">
                  <div className="flex justify-between text-xs">
                    <span className="text-muted-foreground">Category breakdown</span>
                    <span className="font-semibold text-foreground tabular-metrics">
                      {result.ux_score}/100
                    </span>
                  </div>
                  {[
                    { label: 'Accessibility', value: result.accessibility },
                    { label: 'Performance', value: result.performance },
                    { label: 'SEO', value: result.seo },
                  ].map((item) => (
                    <div key={item.label} className="flex items-center gap-2.5">
                      <span className="text-xs text-muted-foreground w-24 flex-shrink-0">
                        {item.label}
                      </span>
                      <div className="flex-1 h-1.5 bg-muted rounded-full overflow-hidden">
                        <div
                          className={`h-full rounded-full transition-all duration-500 ${barColor(item.value)}`}
                          style={{ width: `${item.value}%` }}
                        />
                      </div>
                      <span className="text-xs font-medium text-foreground w-8 text-right tabular-metrics">
                        {item.value}
                      </span>
                    </div>
                  ))}
                </div>
              </section>
            </Suspense>

            <Suspense fallback={<div className="h-72 bg-card border border-border rounded-lg lg:col-span-2 animate-pulse" />}>
              <section className="surface-card p-6 lg:col-span-2">
                <HeatmapVisualization key={result.id} uxScore={result.ux_score} report={result} />
              </section>
            </Suspense>
          </div>

          <AnalysisTransparencyPanels result={result} />

          {/* Recommendations */}
          <Suspense fallback={<div className="h-72 bg-card border border-border rounded-lg animate-pulse" />}>
            {(() => {
              const sugMeta = getSuggestionSourceMeta(result.suggestion_source)
              const dataMeta = getDataSourceMeta(result.data_source)
              return (
                <section className="surface-card p-6 space-y-4">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center flex-wrap gap-2">
                      <h2 className="text-sm font-semibold text-foreground flex items-center gap-2">
                        <Zap className="w-4 h-4 text-primary" />
                        {sugMeta.heading}
                      </h2>
                      <span className={`px-2 py-0.5 rounded text-xs font-medium ${sugMeta.badgeClass}`}>
                        {sugMeta.badge}
                      </span>
                      <span className={`px-2 py-0.5 rounded text-xs font-medium ${dataMeta.badgeClass}`}>
                        {dataMeta.label}
                      </span>
                    </div>
                    <span className="px-2.5 py-0.5 rounded bg-accent text-accent-foreground border border-primary/25 text-xs font-semibold tabular-metrics">
                      {result.suggestions?.length ?? 0}
                    </span>
                  </div>
                  <AIInsights
                    suggestions={result.suggestions}
                    suggestionSource={result.suggestion_source}
                    hasReport={true}
                    reportId={result.id}
                    reportUrl={result.url}
                  />
                </section>
              )
            })()}
          </Suspense>

          {downloadError && (
            <ErrorBanner message={downloadError} onDismiss={() => setDownloadError(null)} />
          )}

          {/* Export Actions */}
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <Button onClick={handleDownloadPdf} disabled={isDownloading} size="lg">
              <Download className="w-4 h-4" />
              <span>{isDownloading ? 'Downloading PDF…' : 'Download PDF Report'}</span>
            </Button>

            <Button
              variant="outline"
              size="lg"
              onClick={() => {
                if (navigator.share) {
                  navigator.share({ title: 'Smart UX Analysis', text: analyzedUrl })
                } else {
                  navigator.clipboard?.writeText(analyzedUrl)
                  setCopiedShare(true)
                  setTimeout(() => setCopiedShare(false), 2000)
                }
              }}
            >
              <Share2 className="w-4 h-4" />
              <span>{copiedShare ? 'URL Copied' : 'Share URL'}</span>
            </Button>

            <Button variant="ghost" size="lg" onClick={handleReset}>
              Analyze another site &rarr;
            </Button>
          </div>
        </>
      )}
    </div>
  )
}
