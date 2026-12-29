'use client';

import { useEffect, useState } from 'react';
import { AlertTriangle, ArrowLeft, Boxes, RefreshCw, ShieldCheck, Truck, XCircle } from 'lucide-react';
import Link from 'next/link';
import Sidebar from '@/components/Sidebar';
import { API_BASE } from '@/lib/api';

interface InsightDetails {
  critical_items: { sku: string; name: string; quantity: number }[];
  delayed_trucks: { id: string; location: string; delayed_hours: number }[];
  fleet_health: { avg_health_score: number; total_trucks: number; active_trucks: number; delayed_trucks: number };
  stock: { total_skus: number; total_units: number; healthy_skus: number; low_stock_count: number };
}

interface AiInsight {
  insight_text: string;
  severity: 'high' | 'medium' | 'low';
  details?: InsightDetails;
}

const SEVERITY_STYLES = {
  high: {
    container: 'border-red-500/70 bg-red-500/10 text-red-800',
    icon: <AlertTriangle className="h-7 w-7 animate-pulse" aria-hidden="true" />,
    label: 'Critical Alert',
    labelClasses: 'text-red-700',
  },
  medium: {
    container: 'border-amber-600/50 bg-amber-500/10 text-amber-800',
    icon: <AlertTriangle className="h-7 w-7" aria-hidden="true" />,
    label: 'Delay Risk',
    labelClasses: 'text-amber-700',
  },
  low: {
    container: 'border-emerald-700/20 bg-emerald-500/10 text-emerald-900',
    icon: <ShieldCheck className="h-7 w-7" aria-hidden="true" />,
    label: 'All Clear',
    labelClasses: 'text-emerald-700',
  },
} as const;

interface HealthBarProps {
  label: string;
  value: number;
  caption: string;
  barClasses: string;
}

function HealthBar({ label, value, caption, barClasses }: HealthBarProps) {
  const clamped = Math.min(100, Math.max(0, value));
  const rounded = Math.round(clamped);

  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <span className="text-xs font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300">{label}</span>
        <span className="font-mono text-sm font-bold text-emerald-950 dark:text-white">{rounded}%</span>
      </div>
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-emerald-950/10 dark:bg-slate-700/40"
        role="progressbar"
        aria-valuenow={rounded}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label}
      >
        <div
          className={`h-full rounded-full transition-all duration-1000 ${barClasses}`}
          style={{ width: `${clamped}%` }}
        />
      </div>
      <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">{caption}</p>
    </div>
  );
}

export default function AiInsightsPage() {
  const [insight, setInsight] = useState<AiInsight | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    const fetchData = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/ai-insight`, {
          signal: controller.signal,
          cache: 'no-store',
        });
        if (!response.ok) {
          throw new Error(`AI insight API responded with status ${response.status}`);
        }
        const data = (await response.json()) as AiInsight;
        setInsight(data);
        setLastUpdated(new Date());
        setError(null);
      } catch (fetchError) {
        if (!controller.signal.aborted) {
          console.error('AI insight fetch failed:', fetchError);
          setError('Unable to load AI insights. Ensure the Nexus Engine is running on port 8000.');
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
  }, [refreshKey]);

  const details = insight?.details;
  const style = SEVERITY_STYLES[insight?.severity ?? 'low'];
  const fleetHealth = details?.fleet_health;
  const stock = details?.stock;
  const stockHealthPct = stock && stock.total_skus > 0
    ? (stock.healthy_skus / stock.total_skus) * 100
    : 0;

  return (
    <div className="flex min-h-screen text-emerald-950 dark:text-white font-sans">
      <Sidebar />
      <main className="ml-[280px] min-w-0 flex-1">
        <div className="mx-auto max-w-7xl p-8">
          <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="mb-6 text-2xl font-bold">AI Insights</h1>
              <Link
                href="/"
                className="inline-flex items-center gap-2 text-sm font-semibold text-emerald-800 dark:text-emerald-300 transition-colors hover:text-emerald-950 dark:text-white"
              >
                <ArrowLeft size={16} /> Back to Dashboard
              </Link>
            </div>
            <div className="flex items-center gap-4">
              <span className="inline-flex items-center gap-2 text-xs text-emerald-800 dark:text-emerald-300" aria-live="polite">
                <RefreshCw className="h-3.5 w-3.5 animate-[spin_8s_linear_infinite]" aria-hidden="true" />
                {lastUpdated
                  ? `Auto-refresh · Updated ${lastUpdated.toLocaleTimeString()}`
                  : 'Auto-refresh every 15 seconds'}
              </span>
              <button
                type="button"
                onClick={() => {
                  setLoading(true);
                  setRefreshKey((key) => key + 1);
                }}
                disabled={loading}
                aria-busy={loading}
                className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-emerald-800/20 bg-emerald-800/10 px-3 py-2 text-sm font-semibold text-emerald-900 transition-colors hover:bg-emerald-800/15 disabled:cursor-wait disabled:opacity-60"
              >
                <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
                Refresh Analysis
              </button>
            </div>
          </header>

          {error && (
            <div className="mb-6 flex items-center gap-3 rounded-lg border border-red-700/20 bg-red-500/10 p-4 text-red-800">
              <XCircle className="h-5 w-5 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {loading && !error && (
            <div className="space-y-6" role="status" aria-label="Loading AI insights">
              <div className="h-40 animate-pulse rounded-xl border border-emerald-950/10 dark:border-slate-700/60 bg-white/35 dark:bg-slate-900/60 backdrop-blur-md" />
              <div className="h-64 animate-pulse rounded-xl border border-emerald-950/10 dark:border-slate-700/60 bg-white/35 dark:bg-slate-900/60 backdrop-blur-md" />
              <span className="sr-only">Loading AI insights…</span>
            </div>
          )}

          {!loading && !error && insight && (
            <div className="space-y-6">
              <section
                className={`flex items-start gap-4 rounded-xl border p-8 backdrop-blur-md ${style.container}`}
              >
                {style.icon}
                <div>
                  <p className={`mb-2 text-xs font-bold uppercase tracking-[0.16em] ${style.labelClasses}`}>
                    {style.label}
                  </p>
                  <h2 className="text-2xl font-bold leading-snug tracking-tight md:text-3xl" aria-live="polite">
                    {insight.insight_text}
                  </h2>
                </div>
              </section>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <section className="h-full rounded-xl border border-emerald-950/10 dark:border-slate-700/60 bg-white/35 dark:bg-slate-900/60 p-6 backdrop-blur-md">
                  <h3 className="mb-4 text-lg font-bold text-emerald-950 dark:text-white">Detailed Analysis</h3>
                  <div className="space-y-6">
                    <div>
                      <h4 className="mb-2 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300">
                        <Boxes className="h-4 w-4" aria-hidden="true" /> Critical Inventory Items
                      </h4>
                      {details && details.critical_items.length > 0 ? (
                        <ul className="space-y-2">
                          {details.critical_items.map((item) => (
                            <li
                              key={item.sku}
                              className="flex items-center justify-between gap-3 rounded-lg border border-red-700/20 bg-red-500/10 px-3 py-2 text-sm"
                            >
                              <span className="font-mono font-bold text-emerald-950 dark:text-white">{item.sku}</span>
                              <span className="text-slate-600 dark:text-slate-400">{item.name}</span>
                              <span className="font-mono font-bold text-red-700">{item.quantity} left</span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="rounded-lg bg-emerald-500/10 px-3 py-2 text-sm text-emerald-900">
                          All stock levels are healthy.
                        </p>
                      )}
                    </div>

                    <div>
                      <h4 className="mb-2 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300">
                        <Truck className="h-4 w-4" aria-hidden="true" /> Delayed Trucks
                      </h4>
                      {details && details.delayed_trucks.length > 0 ? (
                        <ul className="space-y-2">
                          {details.delayed_trucks.map((truck) => (
                            <li
                              key={truck.id}
                              className="flex items-center justify-between gap-3 rounded-lg border border-amber-700/20 bg-amber-500/10 px-3 py-2 text-sm"
                            >
                              <span className="font-mono font-bold text-emerald-950 dark:text-white">{truck.id}</span>
                              <span className="text-slate-600 dark:text-slate-400">{truck.location}</span>
                              <span className="font-mono font-bold text-amber-700">
                                {truck.delayed_hours}h delayed
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="rounded-lg bg-emerald-500/10 px-3 py-2 text-sm text-emerald-900">
                          No trucks are currently delayed.
                        </p>
                      )}
                    </div>
                  </div>
                </section>

                <section className="h-full rounded-xl border border-emerald-950/10 dark:border-slate-700/60 bg-white/35 dark:bg-slate-900/60 p-6 backdrop-blur-md">
                  <h3 className="mb-6 text-lg font-bold text-emerald-950 dark:text-white">
                    Fleet Health vs. Stock Levels
                  </h3>
                  <div className="space-y-8">
                    <HealthBar
                      label="Fleet Health"
                      value={fleetHealth?.avg_health_score ?? 0}
                      caption={
                        fleetHealth
                          ? `${fleetHealth.active_trucks} of ${fleetHealth.total_trucks} trucks active · ${fleetHealth.delayed_trucks} delayed`
                          : 'No fleet data.'
                      }
                      barClasses={
                        (fleetHealth?.avg_health_score ?? 0) >= 80
                          ? 'bg-gradient-to-r from-emerald-600 to-lime-500'
                          : 'bg-gradient-to-r from-amber-600 to-orange-400'
                      }
                    />
                    <HealthBar
                      label="Stock Levels"
                      value={stockHealthPct}
                      caption={
                        stock
                          ? `${stock.healthy_skus} of ${stock.total_skus} SKUs above 20 units · ${stock.total_units.toLocaleString()} units total`
                          : 'No stock data.'
                      }
                      barClasses={
                        stockHealthPct >= 80
                          ? 'bg-gradient-to-r from-emerald-600 to-lime-500'
                          : 'bg-gradient-to-r from-amber-600 to-orange-400'
                      }
                    />
                  </div>
                </section>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}