'use client'

import { useState } from 'react'
import { AlertCircle, ArrowRight, Globe, Loader2, ShieldCheck } from 'lucide-react'

interface AnalyzeInputSectionProps {
  onAnalyze: (url: string) => void
  isLoading?: boolean
  error?: string | null
  initialUrl?: string
}

export function AnalyzeInputSection({
  onAnalyze,
  isLoading = false,
  error = null,
  initialUrl = '',
}: AnalyzeInputSectionProps) {
  const [url, setUrl] = useState(initialUrl)

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!isLoading) {
      onAnalyze(url)
    }
  }

  return (
    <div className="surface-card p-6 space-y-6">
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div className="space-y-1.5">
          <label
            htmlFor="analyze-url-input"
            className="block text-sm font-medium text-foreground"
          >
            Website URL
          </label>
          <p id="analyze-url-help" className="text-xs text-muted-foreground">
            Enter a full public HTTP or HTTPS URL (for example, <span className="font-mono">https://example.com</span>).
          </p>

          <div className="flex flex-col sm:flex-row gap-3 pt-1">
            <div className="relative flex-1">
              <Globe className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="analyze-url-input"
                name="url"
                type="url"
                placeholder="https://example.com"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                disabled={isLoading}
                autoComplete="url"
                autoCapitalize="none"
                spellCheck={false}
                aria-invalid={Boolean(error)}
                aria-describedby={error ? 'analyze-url-error analyze-url-help' : 'analyze-url-help'}
                className={`w-full h-11 pl-9 pr-3.5 rounded-md bg-input border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 disabled:opacity-50 disabled:cursor-not-allowed transition-colors ${
                  error ? 'border-red-500/60 focus:ring-red-500/30' : 'border-border focus:border-primary'
                }`}
              />
            </div>

            <button
              id="analyze-now-btn"
              type="submit"
              disabled={isLoading}
              className="h-11 px-5 rounded-md bg-primary text-primary-foreground text-sm font-medium inline-flex items-center justify-center gap-2 hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed transition-opacity cursor-pointer flex-shrink-0"
            >
              {isLoading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Analyzing…</span>
                </>
              ) : (
                <>
                  <span>Run Analysis</span>
                  <ArrowRight className="w-4 h-4" />
                </>
              )}
            </button>
          </div>

          {error && (
            <div
              id="analyze-url-error"
              role="alert"
              className="flex items-center gap-2 text-xs font-medium text-red-700 dark:text-red-300 pt-1"
            >
              <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" />
              <span>{error}</span>
            </div>
          )}
        </div>
      </form>

      {/* Honest Scope Overview */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-4 border-t border-border">
        <div className="surface-subcard p-3.5 space-y-1">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <ShieldCheck className="w-3.5 h-3.5 text-primary flex-shrink-0" />
            <span>PageSpeed Telemetry</span>
          </div>
          <p className="text-xs text-muted-foreground leading-relaxed">
            Captures Lighthouse performance, accessibility, SEO, and Core Web Vitals when returned.
          </p>
        </div>

        <div className="surface-subcard p-3.5 space-y-1">
          <div className="text-xs font-semibold text-foreground">
            Static HTML &amp; Link Probe
          </div>
          <p className="text-xs text-muted-foreground leading-relaxed">
            Inspects headings, forms, image alt text, canonical/robots tags, and sampled same-origin assets.
          </p>
        </div>

        <div className="surface-subcard p-3.5 space-y-1">
          <div className="text-xs font-semibold text-foreground">
            Transparent Provenance
          </div>
          <p className="text-xs text-muted-foreground leading-relaxed">
            Every saved report clearly labels PageSpeed vs. HTML-only scores and Claude AI vs. rule-based output.
          </p>
        </div>
      </div>
    </div>
  )
}
