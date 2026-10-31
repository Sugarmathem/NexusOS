interface SkeletonProps {
  className?: string;
}

export function Skeleton({ className = '' }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800 ${className}`}
    />
  );
}

/**
 * Matches the truck/Bento card grid: place inside the same grid classes
 * (`grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3`) so there is no
 * layout shift when real cards replace it.
 */
export function SkeletonCard({ className = '' }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={`h-full rounded-xl border border-slate-200 bg-white/35 p-6 backdrop-blur-md dark:border-slate-700/60 dark:bg-slate-900/60 ${className}`}
    >
      <div className="mb-4 flex items-start justify-between gap-3">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-6 w-16 rounded-md" />
      </div>
      <div className="space-y-3">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-3/4" />
      </div>
      <Skeleton className="mt-6 h-9 w-full rounded-lg" />
    </div>
  );
}

/**
 * Matches the inventory table row height/columns (SKU, Name, Quantity).
 * Pass `bg-white/25 dark:bg-slate-800/40` for alternating-row skeletons.
 */
export function SkeletonRow({ className = '' }: SkeletonProps) {
  return (
    <div aria-hidden="true" className={`flex items-center gap-4 px-4 py-3 ${className}`}>
      <Skeleton className="h-4 w-28 shrink-0" />
      <Skeleton className="h-4 flex-1" />
      <Skeleton className="h-6 w-16 shrink-0 rounded-md" />
    </div>
  );
}