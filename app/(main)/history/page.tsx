'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ExternalLink, FileText, RotateCcw, Search, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/page-header'
import { getDataSourceMeta } from '@/components/ai-insights'
import { deleteReport, fetchReports } from '@/lib/db-api'
import { useAuth } from '@/contexts/auth-context'
import type { AnalysisResult } from '@/lib/api'

export default function HistoryPage() {
  const router = useRouter()
  const { user } = useAuth()
  const [historyData, setHistoryData] = useState<AnalysisResult[]>([])
  const [loading, setLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedItems, setSelectedItems] = useState<number[]>([])

  const loadData = async () => {
    setLoading(true)
    const userId = user ? String(user.id) : undefined
    const data = await fetchReports(userId)
    setHistoryData(data)
    setLoading(false)
  }

  useEffect(() => {
    loadData()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user])

  const filteredData = historyData.filter((item) =>
    item.url.toLowerCase().includes(searchQuery.toLowerCase()),
  )

  const toggleItem = (id: number) => {
    setSelectedItems((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    )
  }

  const toggleAll = () => {
    if (selectedItems.length === filteredData.length) {
      setSelectedItems([])
    } else {
      setSelectedItems(filteredData.map((item) => item.id))
    }
  }

  const handleDeleteSelected = async () => {
    if (!confirm(`Are you sure you want to delete ${selectedItems.length} selected report(s)?`)) return
    for (const id of selectedItems) {
      await deleteReport(id)
    }
    setSelectedItems([])
    loadData()
  }

  const handleDeleteSingle = async (id: number, e: React.MouseEvent) => {
    e.stopPropagation()
    if (!confirm('Delete this analysis report?')) return
    await deleteReport(id)
    setSelectedItems((prev) => prev.filter((item) => item !== id))
    loadData()
  }

  const getScoreTextClass = (score: number) => {
    if (score >= 85) return 'text-emerald-700 dark:text-emerald-400'
    if (score >= 70) return 'text-amber-700 dark:text-amber-400'
    return 'text-red-700 dark:text-red-400'
  }

  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6">
      <PageHeader
        title="History"
        description="Searchable log of previous website analyses stored in the SQLite database."
        actions={
          selectedItems.length > 0 ? (
            <Button variant="destructive" onClick={handleDeleteSelected}>
              <Trash2 className="w-4 h-4" />
              <span>Delete Selected ({selectedItems.length})</span>
            </Button>
          ) : undefined
        }
      />

      {/* Search Bar */}
      <search className="relative max-w-lg">
        <Search className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
        <label htmlFor="history-search-input" className="sr-only">
          Search analysis history by URL
        </label>
        <input
          id="history-search-input"
          type="search"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search analysis history by URL..."
          className="w-full h-10 pl-9 pr-3.5 rounded-md bg-input border border-border text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/40 focus:border-primary transition-colors"
        />
      </search>

      {/* History Table */}
      {loading ? (
        <div className="h-64 bg-card border border-border rounded-lg animate-pulse" />
      ) : filteredData.length === 0 ? (
        <div className="surface-card p-10 text-center max-w-lg mx-auto space-y-3">
          <FileText className="w-10 h-10 mx-auto text-muted-foreground/45" />
          <h2 className="text-base font-semibold text-foreground">No History Found</h2>
          <p className="text-xs text-muted-foreground">
            {searchQuery
              ? 'No results matched your search.'
              : "You haven't analyzed any websites yet."}
          </p>
        </div>
      ) : (
        <div className="surface-card overflow-hidden">
          <div
            className="overflow-x-auto"
            tabIndex={0}
            role="region"
            aria-label="Analysis history log"
          >
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-border bg-muted/40">
                  <th className="px-4 py-3 w-10">
                    <input
                      type="checkbox"
                      aria-label="Select all visible reports"
                      checked={selectedItems.length === filteredData.length && filteredData.length > 0}
                      onChange={toggleAll}
                      className="w-4 h-4 rounded border-border cursor-pointer"
                    />
                  </th>
                  <th className="px-4 py-3 text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                    Report ID
                  </th>
                  <th className="px-4 py-3 text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                    Website URL
                  </th>
                  <th className="px-4 py-3 text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                    Source
                  </th>
                  <th className="px-4 py-3 text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                    UX Score
                  </th>
                  <th className="px-4 py-3 text-[11px] font-medium text-muted-foreground uppercase tracking-wider whitespace-nowrap">
                    Date Analyzed
                  </th>
                  <th className="px-4 py-3 text-right text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filteredData.map((item) => {
                  const dataMeta = getDataSourceMeta(item.data_source)
                  const selected = selectedItems.includes(item.id)
                  return (
                    <tr
                      key={item.id}
                      className={`hover:bg-muted/35 transition-colors ${selected ? 'bg-accent/50' : ''}`}
                    >
                      <td className="px-4 py-3.5">
                        <input
                          type="checkbox"
                          aria-label={`Select report #${item.id}`}
                          checked={selected}
                          onChange={() => toggleItem(item.id)}
                          className="w-4 h-4 rounded border-border cursor-pointer"
                        />
                      </td>
                      <td className="px-4 py-3.5 text-xs font-semibold text-muted-foreground tabular-metrics whitespace-nowrap">
                        #{item.id}
                      </td>
                      <td className="px-4 py-3.5 text-sm font-medium text-foreground max-w-[260px] truncate">
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="hover:text-primary transition-colors inline-flex items-center gap-1.5 truncate"
                        >
                          <span className="truncate">{item.url}</span>
                          <ExternalLink className="w-3 h-3 text-muted-foreground flex-shrink-0" />
                        </a>
                      </td>
                      <td className="px-4 py-3.5 text-xs whitespace-nowrap">
                        <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${dataMeta.badgeClass}`}>
                          {item.data_source === 'pagespeed' ? 'PageSpeed' : 'HTML-Only'}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 text-xs whitespace-nowrap">
                        <div className="flex items-center gap-2">
                          <span className={`font-semibold tabular-metrics ${getScoreTextClass(item.ux_score)}`}>
                            {item.ux_score}/100
                          </span>
                          <div className="w-16 h-1.5 bg-muted rounded-full overflow-hidden">
                            <div
                              className={`h-full ${
                                item.ux_score >= 85
                                  ? 'bg-emerald-600 dark:bg-emerald-400'
                                  : item.ux_score >= 70
                                  ? 'bg-amber-500'
                                  : 'bg-red-500'
                              }`}
                              style={{ width: `${item.ux_score}%` }}
                            />
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-xs text-muted-foreground tabular-metrics whitespace-nowrap">
                        {item.created_at}
                      </td>
                      <td className="px-4 py-3.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            variant="secondary"
                            size="xs"
                            className="border"
                            onClick={() => router.push(`/analyze?url=${encodeURIComponent(item.url)}`)}
                            title="Re-analyze website"
                          >
                            <RotateCcw className="w-3 h-3" />
                            <span>Re-analyze</span>
                          </Button>
                          <Link href={`/reports/${item.id}`}>
                            <Button variant="outline" size="xs">
                              View
                            </Button>
                          </Link>
                          <Button
                            variant="destructive"
                            size="icon-xs"
                            onClick={(e) => handleDeleteSingle(item.id, e)}
                            aria-label={`Delete report #${item.id}`}
                            title="Delete"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
