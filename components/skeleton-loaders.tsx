'use client'

export function DashboardSkeleton() {
  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6 animate-pulse">
      <div className="h-14 bg-muted rounded-md w-full" />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="h-28 bg-card border border-border rounded-lg" />
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-card border border-border rounded-lg h-72" />
        <div className="bg-card border border-border rounded-lg h-72" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-card border border-border rounded-lg h-72" />
        <div className="bg-card border border-border rounded-lg h-72" />
      </div>
    </div>
  )
}

export function KPICardSkeleton() {
  return <div className="h-28 bg-card border border-border rounded-lg animate-pulse" />
}

export function AnalyzeSkeleton() {
  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6 animate-pulse">
      <div className="h-14 bg-muted rounded-md w-2/3" />
      <div className="h-44 bg-card border border-border rounded-lg" />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="h-40 bg-card border border-border rounded-lg" />
        <div className="h-40 bg-card border border-border rounded-lg" />
      </div>
    </div>
  )
}

export function ReportsSkeleton() {
  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6 animate-pulse">
      <div className="h-14 bg-muted rounded-md w-1/3" />
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {[1, 2, 3, 4, 5, 6].map((i) => (
          <div key={i} className="h-56 bg-card border border-border rounded-lg" />
        ))}
      </div>
    </div>
  )
}

export function HistorySkeleton() {
  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6 animate-pulse">
      <div className="h-14 bg-muted rounded-md w-1/3" />
      <div className="bg-card border border-border rounded-lg h-80" />
    </div>
  )
}
