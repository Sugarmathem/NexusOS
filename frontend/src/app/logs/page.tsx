'use client';

import { useEffect, useState } from 'react';
import { ArrowLeft, ClipboardCheck, RefreshCw, XCircle } from 'lucide-react';
import Link from 'next/link';
import Sidebar from '@/components/Sidebar';
import EmptyState from '@/components/ui/EmptyState';
import { API_BASE } from '@/lib/api';

interface AuditLogEntry {
  timestamp: string;
  action: string;
  id: string;
  data: Record<string, unknown>;
}

const getActionBadge = (action: string) => {
  switch (action.toUpperCase()) {
    case 'TRUCK_STATUS_CHANGE':
      return 'bg-blue-500/10 border-blue-700/20 text-blue-800';
    case 'INVENTORY_DECREMENT':
      return 'bg-amber-500/10 border-amber-700/20 text-amber-800';
    default:
      return 'bg-slate-500/10 border-slate-700/20 text-slate-700';
  }
};

const formatDetails = (data: Record<string, unknown>) =>
  Object.entries(data ?? {})
    .map(([key, value]) => `${key}: ${String(value)}`)
    .join(' · ');

export default function LogsPage() {
  const [logEntries, setLogEntries] = useState<AuditLogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    const fetchData = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/logs`, {
          signal: controller.signal,
          cache: 'no-store',
        });
        if (!response.ok) {
          throw new Error(`Logs API responded with status ${response.status}`);
        }
        const data = (await response.json()) as AuditLogEntry[];
        setLogEntries(Array.isArray(data) ? data : []);
        setLastUpdated(new Date());
        setError(null);
      } catch (fetchError) {
        if (!controller.signal.aborted) {
          console.error('Logs fetch failed:', fetchError);
          setError('Unable to load audit logs. Ensure the Nexus Engine is running on port 8000.');
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };

    void fetchData();
    const interval = window.setInterval(fetchData, 15000);

    return () => {
      controller.abort();
      window.clearInterval(interval);
    };
  }, []);

  return (
    <div className="flex min-h-screen text-emerald-950 dark:text-white font-sans">
      <Sidebar />
      <main className="ml-[280px] min-w-0 flex-1">
        <div className="mx-auto max-w-7xl p-8">
          <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="mb-6 text-2xl font-bold">Audit Trail</h1>
              <Link
                href="/"
                className="inline-flex items-center gap-2 text-sm font-semibold text-emerald-800 dark:text-emerald-300 transition-colors hover:text-emerald-950 dark:text-white"
              >
                <ArrowLeft size={16} /> Back to Dashboard
              </Link>
            </div>
            <span className="inline-flex items-center gap-2 text-xs text-emerald-800 dark:text-emerald-300" aria-live="polite">
              <RefreshCw className="h-3.5 w-3.5 animate-[spin_8s_linear_infinite]" aria-hidden="true" />
              {lastUpdated
                ? `Auto-refresh · Updated ${lastUpdated.toLocaleTimeString()}`
                : 'Auto-refresh every 15 seconds'}
            </span>
          </header>

          {loading && (
            <div
              className="overflow-hidden rounded-xl border border-emerald-950/10 dark:border-slate-700/60 bg-white/35 dark:bg-slate-900/60 backdrop-blur-md"
              role="status"
              aria-label="Loading audit logs"
            >
              {Array.from({ length: 5 }).map((_, index) => (
                <div
                  key={index}
                  className={`flex items-center gap-4 px-4 py-4 ${index % 2 === 0 ? 'bg-white/25 dark:bg-slate-800/40' : ''}`}
                >
                  <div className="h-4 w-40 animate-pulse rounded bg-emerald-950/15" />
                  <div className="h-4 w-44 animate-pulse rounded bg-emerald-950/10" />
                  <div className="h-4 w-20 animate-pulse rounded bg-emerald-950/15" />
                  <div className="h-4 flex-1 animate-pulse rounded bg-emerald-950/10" />
                  <span className="sr-only">Loading audit logs…</span>
                </div>
              ))}
            </div>
          )}

          {error && (
            <div className="mb-6 flex items-center gap-3 rounded-lg border border-red-700/20 bg-red-500/10 p-4 text-red-800">
              <XCircle className="h-5 w-5 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {!loading && !error && logEntries.length === 0 && (
            <EmptyState
              icon={<ClipboardCheck />}
              title="System Clean"
              description="No recent actions recorded."
            />
          )}

          {!loading && !error && logEntries.length > 0 && (
            <div className="overflow-hidden rounded-xl border border-emerald-950/10 dark:border-slate-700/60 bg-white/35 dark:bg-slate-900/60 backdrop-blur-md">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] font-mono text-sm">
                  <thead>
                    <tr className="border-b border-emerald-950/10 dark:border-slate-700/60 text-left text-xs uppercase tracking-wider text-emerald-800 dark:text-emerald-300">
                      <th scope="col" className="px-4 py-3">Timestamp</th>
                      <th scope="col" className="px-4 py-3">Action</th>
                      <th scope="col" className="px-4 py-3">Entity ID</th>
                      <th scope="col" className="px-4 py-3">Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {logEntries.map((entry, index) => (
                      <tr
                        key={`${entry.timestamp}-${entry.id}-${index}`}
                        className={`border-b border-emerald-950/5 transition-colors last:border-b-0 hover:bg-emerald-500/5 ${index % 2 === 0 ? 'bg-white/25 dark:bg-slate-800/40' : 'bg-transparent'}`}
                      >
                        <td className="whitespace-nowrap px-4 py-3 text-slate-600 dark:text-slate-400">
                          {new Date(entry.timestamp).toLocaleString()}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-flex whitespace-nowrap rounded-md border px-2 py-1 text-xs font-bold ${getActionBadge(entry.action)}`}
                          >
                            {entry.action}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 font-bold text-emerald-950 dark:text-white">{entry.id}</td>
                        <td className="px-4 py-3 text-slate-600 dark:text-slate-400">{formatDetails(entry.data)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}