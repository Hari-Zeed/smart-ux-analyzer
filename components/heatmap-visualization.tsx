'use client'

import { Info, Layers, MousePointerClick, MoveHorizontal, ArrowDownUp } from 'lucide-react'
import { useId, useMemo, useRef, useState } from 'react'
import type { AnalysisResult } from '@/lib/api'
import { summarizeRecommendations, type RecommendationSummary } from '@/lib/recommendations'

interface HeatmapVisualizationProps {
  /** UX score 0-100. */
  uxScore?: number
  /** Saved report object powering the real-data UX Priority Model & structural diagram. */
  report?: AnalysisResult | null
}

type WireframeMode = 'click' | 'move' | 'scroll'

interface ConceptualZone {
  id: string
  label: string
  signalText: string
  findingsCount: number
  x: string
  y: string
  size: string
  intensity: number
}

interface DepthBand {
  id: string
  label: string
  detail: string
  findingsCount: number
  top: string
  height: string
  intensity: number
}

const MODES: Array<{ id: WireframeMode; label: string; icon: typeof MousePointerClick }> = [
  { id: 'click', label: 'Click', icon: MousePointerClick },
  { id: 'move', label: 'Move', icon: MoveHorizontal },
  { id: 'scroll', label: 'Scroll', icon: ArrowDownUp },
]

function buildConceptualOverlay(
  mode: WireframeMode,
  uxScore: number,
  summary: RecommendationSummary,
  report?: AnalysisResult | null,
): {
  modeTitle: string
  modeExplanation: string
  spots: ConceptualZone[]
  bands: DepthBand[]
} {
  const diag = report?.diagnostics ?? null
  const hasReport = Boolean(report)
  const totalFindings = summary.total
  const htmlUnavailable = Boolean(
    diag &&
      (diag.html_available === false ||
        (diag.html_inspection_status && diag.html_inspection_status !== 'ok') ||
        diag.is_empty_html),
  )

  if (htmlUnavailable) {
    if (mode === 'click') {
      return {
        modeTitle: 'Click & Control Surface (HTML Unavailable)',
        modeExplanation:
          'Direct HTML inspection did not return inspectable markup, so click-zone findings and structural hotspots are suppressed.',
        spots: [],
        bands: [],
      }
    }
    if (mode === 'move') {
      return {
        modeTitle: 'Hierarchy & Reading Scan (HTML Unavailable)',
        modeExplanation:
          'Heading hierarchy, copy density, and image scan markers are suppressed because target HTML was blocked, empty, or unparseable.',
        spots: [],
        bands: [],
      }
    }
    return {
      modeTitle: 'Fold Depth & Performance Signals',
      modeExplanation:
        'HTML structure and metadata bands are marked unavailable because static HTML could not be inspected; only verified PageSpeed telemetry is shown.',
      spots: [],
      bands: [
        {
          id: 'scroll-top',
          label: 'Above the Fold · Measured Telemetry',
          detail:
            report?.data_source === 'pagespeed'
              ? `Perf ${report.performance}/100 (PageSpeed)`
              : 'PageSpeed unavailable',
          findingsCount: summary.byCategory.Performance,
          top: '14%',
          height: '28%',
          intensity: report?.data_source === 'pagespeed' ? Math.round(30 + (100 - (report?.performance ?? 0)) * 0.4) : 0,
        },
        {
          id: 'scroll-mid',
          label: 'Mid-Page · HTML Structure & Controls',
          detail: 'Unavailable (HTML inspection failed)',
          findingsCount: 0,
          top: '44%',
          height: '28%',
          intensity: 0,
        },
        {
          id: 'scroll-low',
          label: 'Lower Document · SEO & Schema Tags',
          detail: 'Unavailable (HTML inspection failed)',
          findingsCount: 0,
          top: '74%',
          height: '24%',
          intensity: 0,
        },
      ],
    }
  }

  // Zero-findings rule: never fabricate issue hotspots when there are no findings
  if (!hasReport || totalFindings === 0) {
    if (mode === 'click') {
      return {
        modeTitle: 'Click & Control Surface',
        modeExplanation: hasReport
          ? 'Zero interactive CTA, form, or broken-link issues were triggered in this report.'
          : 'Analyze a website to inspect interactive controls and CTA findings.',
        spots: [],
        bands: [],
      }
    }
    if (mode === 'move') {
      return {
        modeTitle: 'Hierarchy & Reading Scan',
        modeExplanation: hasReport
          ? 'Zero heading-hierarchy, title, or copy-scan issues were triggered in this report.'
          : 'Analyze a website to inspect heading structure and content hierarchy.',
        spots: [],
        bands: [],
      }
    }
    return {
      modeTitle: 'Fold Depth & Metadata Readiness',
      modeExplanation: hasReport
        ? 'Zero Core Web Vital, asset, or document metadata warnings were triggered in this report.'
        : 'Analyze a website to inspect load readiness and metadata completeness.',
      spots: [],
      bands: hasReport
        ? [
            {
              id: 'scroll-top',
              label: 'First Paint & CWV',
              detail: report?.data_source === 'pagespeed' ? `Perf ${report.performance}/100 (PageSpeed)` : `Perf ${report?.performance ?? uxScore}/100 (HTML est.)`,
              findingsCount: 0,
              top: '14%',
              height: '28%',
              intensity: 0,
            },
            {
              id: 'scroll-mid',
              label: 'Body Content & Assets',
              detail: `${diag?.main_content_word_count ?? diag?.word_count ?? 0} main words · ${diag?.num_images ?? 0} imgs`,
              findingsCount: 0,
              top: '44%',
              height: '28%',
              intensity: 0,
            },
            {
              id: 'scroll-low',
              label: 'Metadata & Footer',
              detail: diag ? `Canonical: ${diag.has_canonical ? 'Yes' : 'No'} · Schema: ${diag.has_schema ? 'Yes' : 'No'}` : 'Saved report snapshot',
              findingsCount: 0,
              top: '74%',
              height: '24%',
              intensity: 0,
            },
          ]
        : [],
    }
  }

  // Count specific real finding subsets strictly from report.suggestions (zero fabricated counts)
  const navIssues = summary.items.filter((i) => {
    const t = i.title.toLowerCase()
    return t.includes('navigation') || t.includes('broken internal') || t.includes('clutter')
  }).length

  const ctaIssues = summary.items.filter((i) => {
    const t = i.title.toLowerCase()
    return t.includes('call-to-action') || t.includes('cta') || t.includes('spa') || t.includes('empty')
  }).length

  const formBtnIssues = summary.items.filter((i) => {
    const t = i.title.toLowerCase()
    return t.includes('label') || t.includes('button')
  }).length

  const seoHeadingsIssues = summary.items.filter((i) => {
    const t = i.title.toLowerCase()
    return t.includes('title') || t.includes('h1') || t.includes('heading') || t.includes('meta description') || t.includes('noindex')
  }).length

  const imageAltIssues = summary.items.filter((i) => i.title.toLowerCase().includes('alt')).length
  const perfCount = summary.byCategory.Performance
  const seoMetaCount = summary.items.filter((i) => {
    const t = i.title.toLowerCase()
    return t.includes('canonical') || t.includes('open graph') || t.includes('schema') || t.includes('language')
  }).length

  if (mode === 'click') {
    const zones: ConceptualZone[] = []
    if (navIssues > 0 || (diag?.nav_elements ?? 0) > 0 || (diag?.external_link_count ?? 0) > 50) {
      const weight = Math.min(95, 45 + navIssues * 25 + ((diag?.external_link_count ?? 0) > 100 ? 15 : 0))
      zones.push({
        id: 'click-nav',
        label: 'Navigation & Links',
        signalText: `${(diag?.internal_link_count ?? 0) + (diag?.external_link_count ?? 0)} links · ${navIssues} finding${navIssues === 1 ? '' : 's'}`,
        findingsCount: navIssues,
        x: '76%',
        y: '14%',
        size: `${navIssues > 0 ? 86 : 62}px`,
        intensity: navIssues > 0 ? weight : 35,
      })
    }
    if (ctaIssues > 0 || (diag?.num_cta_elements ?? 0) > 0) {
      zones.push({
        id: 'click-cta',
        label: 'Primary CTA Zone',
        signalText: `${diag?.num_cta_elements ?? 0} CTA · ${ctaIssues} finding${ctaIssues === 1 ? '' : 's'}`,
        findingsCount: ctaIssues,
        x: '28%',
        y: '68%',
        size: `${ctaIssues > 0 ? 96 : 68}px`,
        intensity: ctaIssues > 0 ? 88 : 38,
      })
    }
    if (formBtnIssues > 0 || (diag?.total_form_controls ?? 0) > 0 || zones.length === 0) {
      zones.push({
        id: 'click-controls',
        label: 'Forms & Buttons',
        signalText: `${diag?.inputs_missing_label ?? 0} unlabeled · ${diag?.buttons_missing_name ?? 0} unnamed btn`,
        findingsCount: formBtnIssues,
        x: '72%',
        y: '54%',
        size: `${formBtnIssues > 0 ? 94 : 66}px`,
        intensity: formBtnIssues > 0 ? 86 : 36,
      })
    }
    return {
      modeTitle: 'Click & Interactive Control Findings',
      modeExplanation:
        'Maps interactive control findings (CTAs, links, forms, and button accessibility) onto a conceptual structural diagram.',
      spots: zones,
      bands: [],
    }
  }

  if (mode === 'move') {
    const totalWords = diag?.main_content_word_count ?? diag?.word_count ?? 0
    const zones: ConceptualZone[] = [
      {
        id: 'move-title',
        label: 'Title & Page Context',
        signalText: `Title ${diag?.title_length ?? 0}ch · Meta ${diag?.meta_description_length ?? 0}ch`,
        findingsCount: summary.items.filter((i) => i.title.toLowerCase().includes('title') || i.title.toLowerCase().includes('meta')).length,
        x: '42%',
        y: '14%',
        size: '88px',
        intensity: summary.items.some((i) => i.title.toLowerCase().includes('title') || i.title.toLowerCase().includes('meta')) ? 78 : 34,
      },
      {
        id: 'move-headings',
        label: 'Heading Hierarchy',
        signalText: `H1: ${diag?.h1_count ?? 0} · H2: ${diag?.h2_count ?? 0}`,
        findingsCount: seoHeadingsIssues,
        x: '30%',
        y: '39%',
        size: `${seoHeadingsIssues > 0 ? 104 : 74}px`,
        intensity: seoHeadingsIssues > 0 ? 84 : 36,
      },
      {
        id: 'move-copy',
        label: 'Main Copy Density',
        signalText: `${totalWords} main words`,
        findingsCount: imageAltIssues,
        x: '32%',
        y: '58%',
        size: '84px',
        intensity: totalWords < 60 ? 72 : 34,
      },
      {
        id: 'move-media',
        label: 'Images & Alt Coverage',
        signalText: `${diag?.num_images ?? 0} imgs (${diag?.num_images_missing_alt ?? 0} missing alt)`,
        findingsCount: imageAltIssues,
        x: '74%',
        y: '48%',
        size: `${imageAltIssues > 0 ? 92 : 66}px`,
        intensity: imageAltIssues > 0 ? 82 : 32,
      },
    ]

    return {
      modeTitle: 'Move & Content Scan Hierarchy',
      modeExplanation:
        'Illustrates conceptual top-to-left reading flow weighted by actual title, heading, copy-density, and alt-text findings.',
      spots: zones,
      bands: [],
    }
  }

  // scroll mode
  const topFindings = perfCount + ctaIssues
  const midFindings = summary.byCategory.UX + summary.byCategory.Accessibility - ctaIssues
  const lowFindings = seoMetaCount

  return {
    modeTitle: 'Scroll Depth, Performance & Metadata Bands',
    modeExplanation:
      'Compares First-Paint/CWV performance signals, body/accessibility checks, and lower document SEO tags across vertical zones.',
    spots: [],
    bands: [
      {
        id: 'scroll-top',
        label: 'Above the Fold · First Paint & CWV',
        detail: `${report?.data_source === 'pagespeed' ? `Perf ${report.performance}/100` : `HTML Est ${report?.performance ?? uxScore}/100`} · ${Math.max(0, topFindings)} finding${Math.max(0, topFindings) === 1 ? '' : 's'}`,
        findingsCount: Math.max(0, topFindings),
        top: '14%',
        height: '28%',
        intensity: topFindings > 0 ? 82 : Math.round(30 + (100 - (report?.performance ?? uxScore)) * 0.4),
      },
      {
        id: 'scroll-mid',
        label: 'Mid-Page · Structure & Controls',
        detail: `${diag?.main_content_word_count ?? diag?.word_count ?? 0} main words · ${Math.max(0, midFindings)} UX/A11y finding${Math.max(0, midFindings) === 1 ? '' : 's'}`,
        findingsCount: Math.max(0, midFindings),
        top: '44%',
        height: '28%',
        intensity: midFindings > 0 ? 74 : 28,
      },
      {
        id: 'scroll-low',
        label: 'Lower Document · SEO & Schema Tags',
        detail: `Canonical: ${diag?.has_canonical ? 'Yes' : 'No'} · Schema: ${diag?.has_schema ? 'Yes' : 'No'} · ${lowFindings} SEO tag issue${lowFindings === 1 ? '' : 's'}`,
        findingsCount: lowFindings,
        top: '74%',
        height: '24%',
        intensity: lowFindings > 0 ? 70 : 24,
      },
    ],
  }
}

export function HeatmapVisualization({ uxScore = 50, report }: HeatmapVisualizationProps) {
  const [activeTab, setActiveTab] = useState<WireframeMode>('click')
  const baseId = useId()
  const tabRefs = useRef<Record<WireframeMode, HTMLButtonElement | null>>({
    click: null,
    move: null,
    scroll: null,
  })

  const effectiveScore = report?.ux_score ?? uxScore
  const diag = report?.diagnostics ?? null
  const htmlUnavailable = Boolean(
    diag &&
      (diag.html_available === false ||
        (diag.html_inspection_status && diag.html_inspection_status !== 'ok') ||
        diag.is_empty_html),
  )
  const summary = useMemo(
    () => summarizeRecommendations(report?.suggestions, report?.suggestion_source),
    [report?.suggestions, report?.suggestion_source],
  )
  const conceptual = useMemo(
    () => buildConceptualOverlay(activeTab, effectiveScore, summary, report),
    [activeTab, effectiveScore, summary, report],
  )

  function handleTabKeyDown(e: React.KeyboardEvent<HTMLButtonElement>, currentIdx: number) {
    let nextIdx: number | null = null
    if (e.key === 'ArrowRight') nextIdx = (currentIdx + 1) % MODES.length
    else if (e.key === 'ArrowLeft') nextIdx = (currentIdx - 1 + MODES.length) % MODES.length
    else if (e.key === 'Home') nextIdx = 0
    else if (e.key === 'End') nextIdx = MODES.length - 1

    if (nextIdx !== null) {
      e.preventDefault()
      const nextMode = MODES[nextIdx].id
      setActiveTab(nextMode)
      tabRefs.current[nextMode]?.focus()
    }
  }

  return (
    <div className="space-y-6">
      {/* Part 1: Real-Data UX Priority Model */}
      <section className="space-y-3" aria-label="UX Priority Model">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-primary" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-foreground">UX Priority Model</h3>
          </div>
          <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-accent text-accent-foreground border border-primary/25 tabular-metrics">
            {report ? `${summary.total} Report Finding${summary.total === 1 ? '' : 's'}` : 'No Saved Report'}
          </span>
        </div>

        {/* Severity Grouping */}
        <div className="grid grid-cols-3 gap-2.5">
          <div className="surface-subcard p-3">
            <p className="text-[11px] text-muted-foreground font-medium">High Priority</p>
            <p className="text-lg font-semibold text-red-700 dark:text-red-400 tabular-metrics mt-0.5">
              {report ? summary.byPriority.High : '--'}
            </p>
          </div>
          <div className="surface-subcard p-3">
            <p className="text-[11px] text-muted-foreground font-medium">Medium Priority</p>
            <p className="text-lg font-semibold text-amber-700 dark:text-amber-400 tabular-metrics mt-0.5">
              {report ? summary.byPriority.Medium : '--'}
            </p>
          </div>
          <div className="surface-subcard p-3">
            <p className="text-[11px] text-muted-foreground font-medium">Low Priority</p>
            <p className="text-lg font-semibold text-primary tabular-metrics mt-0.5">
              {report ? summary.byPriority.Low : '--'}
            </p>
          </div>
        </div>

        {/* Category Breakdown — 2 columns on mobile/narrow cards, 4 columns only on xl to avoid truncation */}
        <div className="grid grid-cols-2 xl:grid-cols-4 gap-2">
          {(
            [
              ['UX', summary.byCategory.UX, report?.ux_score],
              ['Accessibility', summary.byCategory.Accessibility, report?.accessibility],
              ['SEO', summary.byCategory.SEO, report?.seo],
              ['Performance', summary.byCategory.Performance, report?.performance],
            ] as const
          ).map(([label, count, scoreVal]) => (
            <div key={label} className="surface-subcard px-3 py-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[11px] font-medium text-foreground">{label}</p>
                <p className="text-[11px] text-muted-foreground tabular-metrics">
                  {report ? `${count} issue${count === 1 ? '' : 's'}` : 'Not analyzed'}
                </p>
              </div>
              {report && typeof scoreVal === 'number' && (
                <span className="text-xs font-semibold text-foreground tabular-metrics flex-shrink-0">
                  {scoreVal}
                </span>
              )}
            </div>
          ))}
        </div>

        <p className="text-xs text-muted-foreground leading-relaxed bg-muted/40 border border-border rounded-md px-3 py-2">
          Visual element coordinates and real visitor behavior are not available because this analyzer evaluates static HTML and PageSpeed telemetry rather than rendering the website in a real user browser.
        </p>
      </section>

      {/* Part 2: Structure-Aware Conceptual Attention Blueprint */}
      <section className="space-y-3 pt-4 border-t border-border" aria-label="Illustrative Conceptual Model">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2 flex-wrap">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Illustrative Attention Model
            </h4>
            <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-muted text-muted-foreground border border-border">
              Simulated Wireframe
            </span>
            <span
              className="inline-flex items-center text-muted-foreground"
              title="Illustrative model — not live visitor tracking."
            >
              <Info className="w-3.5 h-3.5" aria-hidden="true" />
            </span>
          </div>

          <div
            className="inline-flex gap-1 p-1 bg-background rounded-md border border-border"
            role="tablist"
            aria-label="Conceptual visualization mode"
          >
            {MODES.map((tab, idx) => {
              const Icon = tab.icon
              const selected = activeTab === tab.id
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[tab.id] = el
                  }}
                  id={`${baseId}-tab-${tab.id}`}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-controls={`${baseId}-panel-${tab.id}`}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => setActiveTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 ${
                    selected
                      ? 'bg-primary text-primary-foreground'
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  <Icon className="w-3 h-3" aria-hidden="true" />
                  <span>{tab.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        {/* Exact Required Disclaimer Banner */}
        <div className="flex items-center justify-between flex-wrap gap-2 text-[11px] text-muted-foreground px-1">
          <span className="font-medium text-foreground">
            Illustrative model &mdash; not live visitor tracking.
          </span>
          <span className="tabular-metrics">
            {report
              ? `UX Score ${effectiveScore}/100 · ${summary.total} finding${summary.total === 1 ? '' : 's'}`
              : 'No active report'}
          </span>
        </div>

        {/* Data-Linked Structural Blueprint */}
        <div
          id={`${baseId}-panel-${activeTab}`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-${activeTab}`}
          data-wireframe-mode={activeTab}
          className="relative rounded-md overflow-hidden border border-border bg-muted/40 dark:bg-background/80"
        >
          <div className="relative w-full min-h-[240px] flex flex-col justify-between overflow-hidden">
            {/* Finding-Linked Radial Warning Glows (Only rendered when actual findings > 0) */}
            {activeTab !== 'scroll' &&
              conceptual.spots
                .filter((spot) => spot.findingsCount > 0)
                .map((spot) => {
                  const fill =
                    spot.intensity >= 80
                      ? 'rgba(220, 38, 38, 0.34)'
                      : spot.intensity >= 60
                      ? 'rgba(217, 119, 6, 0.30)'
                      : 'rgba(25, 122, 101, 0.24)'
                  return (
                    <div
                      key={spot.id}
                      data-hotspot-id={spot.id}
                      data-intensity={spot.intensity}
                      title={`${spot.label}: ${spot.signalText}`}
                      aria-hidden="true"
                      className="absolute rounded-full pointer-events-none z-0"
                      style={{
                        left: spot.x,
                        top: spot.y,
                        width: spot.size,
                        height: spot.size,
                        transform: 'translate(-50%, -50%)',
                        background: `radial-gradient(circle, ${fill} 0%, transparent 72%)`,
                        filter: 'blur(10px)',
                      }}
                    />
                  )
                })}

            {/* Move Mode Scan-Path Vector (Background Layer Only) */}
            {activeTab === 'move' && conceptual.spots.length > 0 && (
              <svg
                className="absolute inset-0 w-full h-full pointer-events-none z-0 opacity-60"
                viewBox="0 0 100 100"
                preserveAspectRatio="none"
                data-mode-marker="move"
                aria-hidden="true"
              >
                <polyline
                  points="14,18 42,22 30,48 74,44 34,68"
                  fill="none"
                  stroke="var(--primary)"
                  strokeWidth="0.9"
                  strokeDasharray="2 2"
                  strokeOpacity="0.7"
                />
              </svg>
            )}

            {/* Top Header / Nav Summary Bar */}
            <div className="relative z-10 min-h-10 bg-card border-b border-border px-3 sm:px-4 py-2 flex items-center justify-between gap-2 text-[11px]">
              <div className="flex items-center gap-2 min-w-0">
                <span className="w-2.5 h-2.5 rounded-sm bg-primary/40 border border-primary/50 flex-shrink-0" />
                <span className="font-medium text-foreground truncate">
                  {htmlUnavailable
                    ? `HTML Inspection Unavailable (${diag?.html_inspection_status ?? 'empty'})`
                    : diag
                    ? diag.nav_elements && diag.nav_elements > 0
                      ? `Header/Nav (${diag.nav_elements} nav · ${(diag.internal_link_count ?? 0) + (diag.external_link_count ?? 0)} links)`
                      : `Minimal Header (0 <nav> · ${(diag.internal_link_count ?? 0) + (diag.external_link_count ?? 0)} links)`
                    : report
                    ? 'Page Header (legacy record)'
                    : 'Structural Preview'}
                </span>
              </div>
              <span className="px-1.5 py-0.5 rounded bg-muted text-muted-foreground text-[10px] font-medium flex-shrink-0 tabular-metrics">
                {htmlUnavailable ? 'HTML N/A' : diag ? (diag.has_lang_attr ? 'lang OK' : 'no lang') : 'Static HTML'}
              </span>
            </div>

            {activeTab === 'scroll' ? (
              /* Scroll Mode Vertical Depth Bands — Flow Stack (No Overlap on Mobile/Tablet/Desktop) */
              <div className="relative z-10 flex-1 flex flex-col gap-2 p-3 sm:p-4" data-mode-marker="scroll">
                {conceptual.bands.map((band) => {
                  const alpha = band.findingsCount > 0 ? Math.min(0.28, (band.intensity / 100) * 0.30) : 0.08
                  const borderTint = band.findingsCount > 0 ? 'border-amber-500/50' : 'border-primary/35'
                  const tintRgb = band.findingsCount > 0 ? '217, 119, 6' : '25, 122, 101'
                  return (
                    <div
                      key={band.id}
                      data-scroll-band={band.id}
                      data-intensity={band.intensity}
                      className={`rounded-md border border-dashed ${borderTint} px-3 py-2.5 flex flex-wrap items-center justify-between gap-2`}
                      style={{
                        background: `linear-gradient(180deg, rgba(${tintRgb}, ${alpha}) 0%, rgba(${tintRgb}, ${alpha * 0.35}) 100%)`,
                      }}
                    >
                      <span className="px-2 py-0.5 rounded bg-card/95 border border-border text-[10px] font-medium text-foreground">
                        {band.label}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-card/95 border border-border text-[10px] font-medium text-muted-foreground tabular-metrics">
                        {band.detail}
                      </span>
                    </div>
                  )
                })}
              </div>
            ) : (
              <>
                {/* Body Area Reflecting Real H1 / Copy / Controls / Images (Responsive 1-col mobile, 12-col >=sm) */}
                <div className="relative z-10 flex-1 p-3 sm:p-4 grid grid-cols-1 sm:grid-cols-12 gap-3 sm:gap-4 items-start sm:items-center">
                  <div className="sm:col-span-7 space-y-2.5 min-w-0">
                    <div className="inline-flex flex-wrap items-center gap-1.5 px-2.5 py-1 rounded bg-card border border-border text-[10px] font-medium text-foreground tabular-metrics max-w-full">
                      <span>
                        {htmlUnavailable
                          ? 'Headings & Copy: Unavailable (HTML failed or blocked)'
                          : diag
                          ? `H1: ${diag.h1_count ?? 0} · H2: ${diag.h2_count ?? 0} · ${diag.main_content_word_count ?? diag.word_count ?? 0} main words`
                          : 'Heading & Copy Layer'}
                      </span>
                    </div>
                    <div className="space-y-1.5 py-0.5">
                      <div className="h-2.5 w-4/5 bg-foreground/15 rounded" />
                      <div className="h-2 w-3/5 bg-muted-foreground/20 rounded" />
                    </div>
                    <div className="inline-flex flex-wrap items-center gap-1.5 px-2.5 py-1 rounded bg-card border border-border text-[10px] font-medium text-muted-foreground tabular-metrics max-w-full">
                      <span>
                        {htmlUnavailable
                          ? 'Controls & CTAs: Unavailable (no HTML)'
                          : diag
                          ? `CTAs: ${diag.num_cta_elements ?? 0} · Unlabeled inputs: ${diag.inputs_missing_label ?? 0}${
                              (diag.inputs_missing_label_hidden ?? 0) > 0
                                ? ` (${diag.inputs_missing_label_hidden} hidden excl.)`
                                : ''
                            }`
                          : 'Interactive controls'}
                      </span>
                      {!htmlUnavailable && diag?.control_visibility_unverified && (
                        <span className="text-[9px] text-amber-700 dark:text-amber-400">
                          · CSS unverified
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="sm:col-span-5 bg-card border border-border rounded-md p-3 flex flex-col justify-between gap-2 text-[10px] text-muted-foreground">
                    <span className="font-medium text-foreground">Media &amp; SEO Box</span>
                    <div className="tabular-metrics leading-snug space-y-0.5">
                      {htmlUnavailable ? (
                        <p>HTML tags unavailable (not treated as missing)</p>
                      ) : (
                        <>
                          <p>{diag ? `${diag.num_images ?? 0} images (${diag.num_images_missing_alt ?? 0} no alt)` : 'Static audit signals'}</p>
                          {diag && <p>Canonical: {diag.has_canonical ? 'Yes' : 'No'}</p>}
                        </>
                      )}
                    </div>
                  </div>
                </div>

                {/* Zero-Findings / Unavailable-HTML Honest State (Zero Fabricated Hotspots) */}
                {report && (htmlUnavailable || summary.total === 0) && (
                  <div
                    data-zero-findings="true"
                    className="relative z-10 px-3 sm:px-4 pb-2 flex justify-center"
                  >
                    <span className="px-2.5 py-1 rounded bg-card/95 border border-border text-[11px] font-medium text-primary shadow-xs text-center">
                      {htmlUnavailable
                        ? `0 structural hotspots — HTML inspection unavailable (${diag?.html_inspection_status ?? 'empty'})`
                        : '0 warning hotspots — evaluated static checks triggered no issues'}
                    </span>
                  </div>
                )}

                {/* Dedicated Non-Overlapping Zone Strip for Click & Move Markers */}
                {activeTab === 'click' ? (
                  <div
                    data-mode-marker="click"
                    className="relative z-10 border-t border-border/70 bg-card/75 px-3 sm:px-4 py-2.5 flex flex-wrap items-center gap-2"
                  >
                    {conceptual.spots.map((spot) => (
                      <div
                        key={`marker-${spot.id}`}
                        className="inline-flex items-center gap-1.5 px-2 py-1 rounded bg-background/90 border border-border text-[10px] font-medium text-foreground shadow-2xs"
                        title={spot.signalText}
                      >
                        <span
                          className={`w-2 h-2 rounded-full flex-shrink-0 ${
                            spot.findingsCount > 0
                              ? 'bg-red-600 dark:bg-red-400'
                              : 'bg-primary'
                          }`}
                        />
                        <span>
                          {spot.label} ({spot.findingsCount})
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div
                    data-mode-marker="move"
                    className="relative z-10 border-t border-border/70 bg-card/75 px-3 sm:px-4 py-2.5 flex flex-wrap items-center gap-2"
                  >
                    {conceptual.spots.map((spot) => (
                      <div
                        key={`badge-${spot.id}`}
                        className="inline-flex items-center gap-1.5 px-2 py-1 rounded bg-background/90 border border-border text-[10px] font-medium text-foreground shadow-2xs"
                        title={`${spot.label}: ${spot.signalText}`}
                      >
                        <span
                          className={`w-2 h-2 rounded-full flex-shrink-0 ${
                            spot.findingsCount > 0
                              ? 'bg-amber-600 dark:bg-amber-400'
                              : 'bg-primary'
                          }`}
                        />
                        <span className="text-muted-foreground">{spot.label}:</span>
                        <span className="tabular-metrics">{spot.signalText}</span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </div>

        {/* Consistent Visual Legend & Honest Explanation */}
        <div className="space-y-1.5">
          <div className="flex justify-between text-[11px] font-medium text-muted-foreground">
            <span>0 triggered findings / neutral</span>
            <span>Multiple triggered findings</span>
          </div>
          <div className="h-2 rounded-full bg-gradient-to-r from-primary/25 via-amber-500/65 to-red-600/75 border border-border" />
          <p className="text-xs text-muted-foreground leading-relaxed pt-0.5">
            <strong className="text-foreground font-medium">{conceptual.modeTitle}:</strong>{' '}
            {conceptual.modeExplanation} Illustrative model &mdash; not live visitor tracking (not live click tracking; static UX score {effectiveScore}/100).
          </p>
        </div>
      </section>
    </div>
  )
}
