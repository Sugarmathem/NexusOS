'use client';

import { useEffect, useState } from 'react';
import { AlertTriangle, RefreshCw, ShieldCheck } from 'lucide-react';

import { API_BASE } from '@/lib/api';

interface AiInsight {
  insight_text: string;
  severity: 'high' | 'medium' | 'low';
}

const SEVERITY_STYLES = {
  high: {
    container: 'border-red-500/70 bg-red-500/10 text-red-800 shadow-[0_0_24px_-6px_rgba(220,38,38,0.45)]',
    icon: <AlertTriangle className="h-5 w-5 animate-pulse" aria-hidden="true" />,
    label: 'Critical Alert',
    labelClasses: 'text-red-700',
  },
  medium: {
    container: 'border-amber-600/50 bg-amber-500/10 text-amber-800',
    icon: <AlertTriangle className="h-5 w-5" aria-hidden="true" />,
    label: 'Delay Risk',
    labelClasses: 'text-amber-700',
  },
  low: {
    container: 'border-emerald-700/20 bg-emerald-500/10 text-emerald-900',
    icon: <ShieldCheck className="h-5 w-5" aria-hidden="true" />,
    label: 'All Clear',
    labelClasses: 'text-emerald-700',
  },
} as const;

export default function AiInsightCard() {
  const [insight, setInsight] = useState<AiInsight | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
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
        setError(null);
      } catch (fetchError) {
        if (!controller.signal.aborted) {
          console.error('AI insight fetch failed:', fetchError);
          setError('AI analysis unavailable. Ensure the Nexus Engine is running.');
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };

    void fetchData();
    return () => controller.abort();
  }, [refreshKey]);

  const style = SEVERITY_STYLES[insight?.severity ?? 'low'];

  return (
    <div
      className={`flex h-full w-full flex-col justify-between gap-4 rounded-xl border p-4 backdrop-blur-md transition-all duration-300 ${style.container}`}
    >
      <div className="flex items-center gap-2">
        {loading ? (
          <RefreshCw className="h-5 w-5 animate-spin" aria-hidden="true" />
        ) : (
          style.icon
        )}
        <span className={`text-xs font-bold uppercase tracking-wider ${style.labelClasses}`}>
          {loading ? 'Analyzing…' : error ? 'AI Insight' : style.label}
        </span>
      </div>

      {error ? (
        <p className="text-sm font-medium">{error}</p>
      ) : (
        <p className="text-sm font-semibold leading-relaxed" aria-live="polite">
          {loading
            ? <span className="inline-block h-4 w-full max-w-[220px] animate-pulse rounded bg-black/10" />
            : insight?.insight_text}
        </p>
      )}

      <button
        type="button"
        onClick={() => {
          setLoading(true);
          setRefreshKey((key) => key + 1);
        }}
        disabled={loading}
        aria-busy={loading}
        className="inline-flex min-h-9 w-fit items-center gap-2 self-start rounded-lg border border-black/10 px-3 py-2 text-xs font-bold transition-colors hover:bg-black/5 disabled:cursor-wait disabled:opacity-60"
      >
        <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
        Refresh Analysis
      </button>
    </div>
  );
}