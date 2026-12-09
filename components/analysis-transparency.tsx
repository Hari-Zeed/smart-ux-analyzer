'use client'

import { Activity, AlertTriangle, CheckCircle2, FileWarning, Info, Layers, Link2Off } from 'lucide-react'
import type { AnalysisResult } from '@/lib/api'

interface AnalysisTransparencyPanelsProps {
  result: AnalysisResult
}

function formatBasisLabel(basis?: string): { text: string; className: string } {
  switch (basis) {
    case 'measured_lighthouse':
      return {
        text: 'Measured (Lighthouse)',
        className: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30',
      }
    case 'blended_lighthouse_and_html':
      return {
        text: 'Measured + HTML Audit',
        className: 'bg-accent text-accent-foreground border border-primary/25',
      }
    case 'measured_plus_html_heuristics':
      return {
        text: 'Measured + Heuristics',
        className: 'bg-accent text-accent-foreground border border-primary/25',
      }
    case 'csr_static_shell_estimate':
      return {
        text: 'CSR Shell Cap Estimate',
        className: 'bg-red-500/10 text-red-700 dark:text-red-300 border border-red-500/30',
      }
    case 'measured_lighthouse_html_unavailable':
      return {
        text: 'Measured (Lighthouse Only)',
        className: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30',
      }
    case 'measured_only_html_unavailable':
      return {
        text: 'PageSpeed Only (No HTML)',
        className: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
      }
    case 'html_unavailable':
      return {
        text: 'Unavailable (HTML Failed)',
        className: 'bg-red-500/10 text-red-700 dark:text-red-300 border border-red-500/30',
      }
    case 'empty_document':
      return {
        text: 'Empty HTML',
        className: 'bg-red-500/10 text-red-700 dark:text-red-300 border border-red-500/30',
      }
    case 'html_response_estimate':
    case 'html_heuristics_estimate':
      return {
        text: 'HTML Estimate',
        className: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
      }
    case 'html_static_audit':
      return {
        text: 'Static HTML Audit',
        className: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30',
      }
    default:
      return {
        text: basis ? basis.replace(/_/g, ' ') : 'Legacy Record',
        className: 'bg-muted text-muted-foreground border border-border',
      }
  }
}

export function AnalysisTransparencyPanels({ result }: AnalysisTransparencyPanelsProps) {
  const cwv = result.core_web_vitals || {}
  const breakdown = result.score_breakdown || null
  const diag = result.diagnostics || null
  const limitations = result.limitations || []
  const isPagespeed = result.data_source === 'pagespeed'

  const cwvMetrics = [
    { key: 'lcp', label: 'LCP', fullName: 'Largest Contentful Paint', value: cwv.lcp },
    { key: 'fcp', label: 'FCP', fullName: 'First Contentful Paint', value: cwv.fcp },
    { key: 'cls', label: 'CLS', fullName: 'Cumulative Layout Shift', value: cwv.cls },
    { key: 'tbt', label: 'TBT', fullName: 'Total Blocking Time', value: cwv.tbt },
    { key: 'inp', label: 'INP', fullName: 'Interaction to Next Paint', value: cwv.inp },
    { key: 'ttfb', label: 'TTFB', fullName: 'Time to First Byte', value: cwv.ttfb },
    { key: 'speed_index', label: 'SI', fullName: 'Speed Index', value: cwv.speed_index },
  ]

  const uxSub = breakdown?.ux_score?.subscores
  const brokenLinks = diag?.broken_internal_links || []
  const missingAssets = diag?.missing_assets || []
  const htmlUnavailable = Boolean(
    diag &&
      (diag.html_available === false ||
        (diag.html_inspection_status && diag.html_inspection_status !== 'ok') ||
        diag.is_empty_html),
  )

  return (
    <div className="space-y-6">
      {/* Critical Static-HTML / Rendering Alerts */}
      {(htmlUnavailable || diag?.is_likely_csr || diag?.is_noindex) && (
        <div className="space-y-3">
          {htmlUnavailable && (
            <div className="flex items-start gap-3 p-4 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-900 dark:text-amber-200">
              <AlertTriangle className="w-4 h-4 text-amber-700 dark:text-amber-400 flex-shrink-0 mt-0.5" />
              <div className="text-xs leading-relaxed space-y-1">
                <p className="font-semibold text-sm text-amber-800 dark:text-amber-300">
                  {diag?.html_inspection_status === 'bot_challenge'
                    ? 'HTML Inspection Blocked by Bot Protection / WAF Challenge'
                    : diag?.html_inspection_status === 'parse_error'
                    ? 'HTML Parsing Failed'
                    : diag?.html_inspection_status === 'http_error' || diag?.html_inspection_status === 'fetch_error'
                    ? 'HTML Inspection Failed (Target Markup Unavailable)'
                    : 'Empty or Unrenderable HTML Document'}
                </p>
                <p>
                  {diag?.html_inspection_reason ||
                    'The fetched response contained no meaningful body markup.'}{' '}
                  Missing-HTML element penalties and missing-tag recommendations were suppressed so failed retrieval is not reported as website defects.
                </p>
                <p className="text-[11px] opacity-85 tabular-metrics">
                  Status: {diag?.http_status ?? 'N/A'} &middot; Size: {diag?.byte_size ?? diag?.html_size_bytes ?? 0} bytes
                  {diag?.content_type ? ` · Type: ${diag.content_type}` : ''}
                  {typeof diag?.redirect_count === 'number' ? ` · Redirects: ${diag.redirect_count}` : ''}
                </p>
              </div>
            </div>
          )}

          {diag?.is_likely_csr && (
            <div className="flex items-start gap-3 p-4 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200">
              <FileWarning className="w-4 h-4 text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
              <div className="text-xs leading-relaxed">
                <p className="font-semibold text-sm text-amber-800 dark:text-amber-300">
                  JavaScript-Rendered SPA Shell Detected
                </p>
                <p className="mt-1">
                  Initial HTML appears to mount content dynamically via JavaScript ({diag.external_script_count ?? 0} external scripts, {diag.word_count ?? 0} static body words). Static HTML checks only reflect the pre-hydration shell; real rendered UI requires browser execution.
                </p>
              </div>
            </div>
          )}

          {diag?.is_noindex && (
            <div className="flex items-start gap-3 p-4 rounded-lg bg-red-500/10 border border-red-500/30 text-red-800 dark:text-red-200">
              <AlertTriangle className="w-4 h-4 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
              <div className="text-xs leading-relaxed">
                <p className="font-semibold text-sm text-red-700 dark:text-red-300">
                  Search Indexing Blocked (&quot;noindex&quot; Detected)
                </p>
                <p className="mt-1">
                  Meta robots directive ({diag.robots_content}) instructs search engines not to index this page.
                </p>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Core Web Vitals + Score Methodology */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Core Web Vitals Panel */}
        <section className="surface-card p-6 space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
              <Activity className="w-4 h-4 text-primary" />
              Core Web Vitals
            </h3>
            <span
              className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                isPagespeed
                  ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30'
                  : 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30'
              }`}
            >
              {isPagespeed ? 'Measured via PageSpeed' : 'Not Measured (HTML-Only Mode)'}
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {cwvMetrics.map((m) => {
              const hasValue = m.value !== undefined && m.value !== null && String(m.value).trim() !== ''
              return (
                <div
                  key={m.key}
                  className="surface-subcard p-3"
                  title={m.fullName}
                >
                  <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                    {m.label}
                  </p>
                  <p
                    className={`mt-1 tabular-metrics ${
                      hasValue ? 'text-sm font-semibold text-foreground' : 'text-xs text-muted-foreground'
                    }`}
                  >
                    {hasValue ? m.value : 'Not measured'}
                  </p>
                </div>
              )
            })}
          </div>

          {isPagespeed ? (
            <p className="text-xs text-muted-foreground leading-relaxed">
              PageSpeed Insights measures automated load and Lighthouse category signals for this single URL run &mdash; high scores do not verify interactive flows or prove the entire site is defect-free.
            </p>
          ) : (
            <p className="text-xs text-muted-foreground leading-relaxed">
              PageSpeed Insights did not return telemetry for this run. Performance reflects static HTML response time and payload size only.
            </p>
          )}
        </section>

        {/* Score Breakdown & Methodology Panel */}
        <section className="surface-card p-6 space-y-4">
          <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
            <Layers className="w-4 h-4 text-primary" />
            Score Basis &amp; Breakdown
          </h3>

          {breakdown ? (
            <div className="space-y-2.5">
              {(
                [
                  ['ux_score', 'UX Score'],
                  ['performance', 'Performance'],
                  ['accessibility', 'Accessibility'],
                  ['seo', 'SEO'],
                ] as const
              ).map(([key, label]) => {
                const item = breakdown[key]
                if (!item) return null
                const basis = formatBasisLabel(item.basis)
                return (
                  <div key={key} className="surface-subcard p-3 space-y-1">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-xs font-semibold text-foreground tabular-metrics">
                        {item.available === false && item.basis === 'html_unavailable'
                          ? `${label} (Unavailable)`
                          : `${label} (${item.score}/100)`}
                      </span>
                      <span className={`px-2 py-0.5 rounded text-[10px] font-medium ${basis.className}`}>
                        {basis.text}
                      </span>
                    </div>
                    {(item.note || item.formula) && (
                      <p className="text-xs text-muted-foreground leading-relaxed">
                        {item.note || item.formula}
                      </p>
                    )}
                  </div>
                )
              })}

              {uxSub && (
                <div className="pt-2 border-t border-border">
                  <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider mb-2 tabular-metrics">
                    UX Heuristics Sub-Scores ({uxSub.total}/100)
                  </p>
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-center">
                    {[
                      ['CTA', uxSub.cta, 25],
                      ['Nav', uxSub.navigation, 20],
                      ['Headings', uxSub.headings, 20],
                      ['Content', uxSub.content, 20],
                      ['A11y/Resp', uxSub.readability, 15],
                    ].map(([lbl, val, max]) => (
                      <div key={String(lbl)} className="surface-subcard p-2">
                        <p className="text-[10px] text-muted-foreground">{lbl}</p>
                        <p className="text-xs font-semibold text-foreground mt-0.5 tabular-metrics">
                          {val}/{max}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              Detailed score methodology breakdown is unavailable for legacy reports created before Phase 3.
            </p>
          )}
        </section>
      </div>

      {/* Technical Diagnostics & Resource Probe Findings */}
      {diag && (
        <section className="surface-card p-6 space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-primary" />
              HTML Diagnostics &amp; Sampled Link Checks
            </h3>
            <span className="text-xs text-muted-foreground">{diag.render_mode_note}</span>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            <div className="surface-subcard p-3">
              <p className="text-muted-foreground text-[11px]">Main Content Words</p>
              <p className="font-semibold text-foreground mt-1 tabular-metrics">
                {htmlUnavailable ? (
                  <span className="text-muted-foreground font-normal">Unavailable (HTML failed)</span>
                ) : (
                  <>
                    {diag.main_content_word_count ?? diag.word_count ?? 0}{' '}
                    <span className="text-[11px] text-muted-foreground font-normal">
                      ({diag.word_count ?? 0} total)
                    </span>
                  </>
                )}
              </p>
            </div>
            <div className="surface-subcard p-3">
              <p className="text-muted-foreground text-[11px]">Response / HTML Size</p>
              <p className="font-semibold text-foreground mt-1 tabular-metrics">
                {diag.response_time_seconds ?? 0}s &middot; {Math.round((diag.html_size_bytes ?? 0) / 1024)} KB
              </p>
            </div>
            <div className="surface-subcard p-3">
              <p className="text-muted-foreground text-[11px]">A11y Controls &amp; Lang</p>
              <p className="font-semibold text-foreground mt-1 tabular-metrics">
                {htmlUnavailable ? (
                  <span className="text-muted-foreground font-normal">Unavailable (no HTML)</span>
                ) : (
                  <>
                    Unlabeled: {diag.inputs_missing_label ?? 0} &middot; Empty Btn: {diag.buttons_missing_name ?? 0} &middot;{' '}
                    {diag.has_lang_attr ? 'lang OK' : 'no lang'}
                  </>
                )}
              </p>
              {!htmlUnavailable && ((diag.inputs_missing_label_hidden ?? 0) > 0 || (diag.buttons_missing_name_hidden ?? 0) > 0) && (
                <p className="text-[10px] text-muted-foreground mt-1 tabular-metrics">
                  Excluded HTML-hidden: {diag.inputs_missing_label_hidden ?? 0} input(s),{' '}
                  {diag.buttons_missing_name_hidden ?? 0} btn(s)
                </p>
              )}
              {!htmlUnavailable && diag.control_visibility_unverified && (
                <p className="text-[10px] text-muted-foreground mt-0.5">
                  Visibility unverified without computed CSS
                </p>
              )}
            </div>
            <div className="surface-subcard p-3">
              <p className="text-muted-foreground text-[11px]">Images Alt Check</p>
              <p className="font-semibold text-foreground mt-1 tabular-metrics">
                {htmlUnavailable ? (
                  <span className="text-muted-foreground font-normal">Unavailable (no HTML)</span>
                ) : (
                  <>
                    Missing alt: {diag.num_images_missing_alt ?? 0}{' '}
                    <span className="text-[11px] text-muted-foreground font-normal">
                      ({diag.num_images_empty_alt ?? 0} decorative)
                    </span>
                  </>
                )}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="surface-subcard p-3.5 space-y-1">
              <p className="font-semibold text-foreground">SEO &amp; Link Signals</p>
              {htmlUnavailable ? (
                <p className="text-muted-foreground">
                  Unavailable — static HTML tags (title, meta description, canonical, schema, links) could not be inspected for this response.
                </p>
              ) : (
                <>
                  <p className="text-muted-foreground tabular-metrics">
                    Title: {diag.title_length ?? 0}ch &middot; Meta desc: {diag.meta_description_length ?? 0}ch &middot; Canonical:{' '}
                    {diag.has_canonical ? 'Valid' : 'Missing'} &middot; Schema: {diag.has_schema ? 'Yes' : 'No'}
                  </p>
                  <p className="text-muted-foreground tabular-metrics">
                    Internal links: {diag.internal_link_count ?? 0} &middot; External: {diag.external_link_count ?? 0} &middot;
                    Placeholder links: {diag.empty_or_placeholder_links ?? 0}
                  </p>
                </>
              )}
            </div>

            <div className="surface-subcard p-3.5 space-y-1">
              <p className="font-semibold text-foreground flex items-center gap-1.5">
                <Link2Off className="w-3.5 h-3.5 text-primary" />
                Sampled Same-Origin Resource Check
              </p>
              <p className="text-muted-foreground tabular-metrics">
                Verified: {diag.resources_checked ?? 0} &middot; Unverified/timeout: {diag.resources_unverified ?? 0} &middot;
                Broken links: {brokenLinks.length} &middot; Missing assets: {missingAssets.length}
              </p>
              {(brokenLinks.length > 0 || missingAssets.length > 0) && (
                <ul className="mt-1.5 space-y-1 text-red-700 dark:text-red-300">
                  {[...brokenLinks, ...missingAssets].slice(0, 4).map((item, idx) => (
                    <li key={idx} className="truncate font-mono text-[11px]">
                      HTTP {item.status} ({item.kind}): {item.url}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </section>
      )}

      {/* Honest Scope & Limitations */}
      <section className="surface-card p-6 space-y-2.5">
        <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
          <Info className="w-4 h-4 text-primary" />
          Analysis Scope &amp; Limitations
        </h3>
        <ul className="space-y-1.5 text-xs text-muted-foreground list-disc list-inside leading-relaxed">
          {(limitations.length > 0
            ? limitations
            : [
                'Only static HTML (plus PageSpeed Insights when available) was inspected for this report.',
                'Interactive keyboard focus, live visual rendering without Lighthouse, and full-site multi-page crawling were not performed.',
              ]
          ).map((lim, i) => (
            <li key={i}>{lim}</li>
          ))}
        </ul>
      </section>
    </div>
  )
}
