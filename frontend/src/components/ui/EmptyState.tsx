import type { ReactNode } from 'react';

interface EmptyStateProps {
  icon: ReactNode;
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}

export default function EmptyState({ icon, title, description, actionLabel, onAction }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-slate-200 bg-white/35 p-12 text-center backdrop-blur-md dark:border-slate-700/60 dark:bg-slate-900/60">
      {/* Large icon — 48px+ */}
      <div className="text-slate-400 [&>svg]:h-12 [&>svg]:w-12 dark:text-slate-500" aria-hidden="true">
        {icon}
      </div>
      <h3 className="text-lg font-bold text-slate-700 dark:text-slate-200">{title}</h3>
      <p className="max-w-sm text-sm text-slate-500 dark:text-slate-400">{description}</p>
      {actionLabel && onAction && (
        <button
          type="button"
          onClick={onAction}
          className="mt-2 inline-flex min-h-10 items-center gap-2 rounded-lg border border-emerald-800/20 bg-emerald-800/10 px-4 py-2 text-sm font-semibold text-emerald-900 transition-colors hover:bg-emerald-800/15 dark:border-emerald-400/20 dark:bg-emerald-400/10 dark:text-emerald-300 dark:hover:bg-emerald-400/15"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}