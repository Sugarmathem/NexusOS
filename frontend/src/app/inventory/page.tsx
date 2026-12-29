'use client';

import { useEffect, useState } from 'react';
import { AlertTriangle, ArrowLeft, Boxes, RefreshCw, XCircle } from 'lucide-react';
import Link from 'next/link';
import Sidebar from '@/components/Sidebar';
import SearchBar from '@/components/ui/SearchBar';
import ExportButton from '@/components/ui/ExportButton';
import { SkeletonRow } from '@/components/ui/Skeleton';
import { API_BASE } from '@/lib/api';

interface InventoryItem {
  sku: string;
  name: string;
  quantity: number;
}

const getQuantityColor = (quantity: number) => {
  if (quantity > 50) return 'text-emerald-700';
  if (quantity >= 20) return 'text-amber-600';
  return 'text-red-600';
};

const getQuantityBadge = (quantity: number) => {
  if (quantity > 50) return { label: 'HEALTHY', classes: 'bg-emerald-500/10 border-emerald-700/20 text-emerald-800 dark:text-emerald-300' };
  if (quantity >= 20) return { label: 'LOW', classes: 'bg-amber-500/10 border-amber-700/20 text-amber-800' };
  return { label: 'CRITICAL', classes: 'bg-red-500/10 border-red-700/20 text-red-800' };
};

export default function InventoryPage() {
  const [inventoryItems, setInventoryItems] = useState<InventoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [searchQuery, setSearchQuery] = useState('');

  useEffect(() => {
    const controller = new AbortController();

    const fetchData = async () => {
      try {
        const searchParams = new URLSearchParams();
        if (searchQuery) searchParams.set('search', searchQuery);
        const queryString = searchParams.toString();

        const response = await fetch(
          `${API_BASE}/api/inventory${queryString ? `?${queryString}` : ''}`,
          { signal: controller.signal, cache: 'no-store' },
        );
        if (!response.ok) {
          throw new Error(`Inventory API responded with status ${response.status}`);
        }
        const data = (await response.json()) as InventoryItem[];
        setInventoryItems(data);
        setLastUpdated(new Date());
        setError(null);
      } catch (fetchError) {
        if (!controller.signal.aborted) {
          console.error('Inventory fetch failed:', fetchError);
          setError('Unable to load inventory. Ensure the Nexus Engine is running on port 8000.');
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
  }, [searchQuery]);

  const lowStockItems = inventoryItems.filter((item) => item.quantity < 20);

  return (
    <div className="flex min-h-screen text-emerald-950 dark:text-white font-sans">
      <Sidebar />
      <main className="ml-[280px] min-w-0 flex-1">
        <div className="mx-auto max-w-7xl p-8">
          <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="mb-6 text-2xl font-bold">Inventory</h1>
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

          {lowStockItems.length > 0 && (
            <div
              role="alert"
              className="mb-6 flex items-start gap-3 rounded-lg border border-red-700/20 bg-red-500/10 p-4 text-red-800"
            >
              <AlertTriangle className="h-5 w-5 shrink-0" />
              <div>
                <p className="text-sm font-bold uppercase tracking-wide">Low Stock Alert</p>
                <p className="mt-1 text-sm">
                  {lowStockItems
                    .map((item) => `${item.sku} · ${item.name} (${item.quantity} left)`)
                    .join(' · ')}
                </p>
              </div>
            </div>
          )}

          {loading && (
            <div
              className="overflow-hidden rounded-xl border border-slate-200 bg-white/35 backdrop-blur-md dark:border-slate-700/60 dark:bg-slate-900/60"
              role="status"
              aria-label="Loading inventory"
            >
              <div className="flex items-center gap-4 border-b border-slate-200 px-4 py-3 text-xs font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300 dark:border-slate-700/60">
                <span className="w-28">SKU</span>
                <span className="flex-1">Item Name</span>
                <span className="w-16 text-right">Qty</span>
              </div>
              {Array.from({ length: 6 }).map((_, index) => (
                <SkeletonRow key={index} className={index % 2 === 0 ? 'bg-white/25 dark:bg-slate-800/40' : ''} />
              ))}
              <span className="sr-only">Loading inventory…</span>
            </div>
          )}

          {error && (
            <div className="mb-6 flex items-center gap-3 rounded-lg border border-red-700/20 bg-red-500/10 p-4 text-red-800">
              <XCircle className="h-5 w-5 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {!loading && !error && (
            <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
              <SearchBar
                placeholder="Search inventory by SKU or name…"
                onSearch={setSearchQuery}
              />
              <ExportButton data={inventoryItems} filename="nexus_inventory_export.csv" />
            </div>
          )}

          {!loading && !error && (
            <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
              {inventoryItems.map((item) => {
                const badge = getQuantityBadge(item.quantity);

                return (
                  <article
                    key={item.sku}
                    className={`h-full rounded-xl border bg-white/35 dark:bg-slate-900/60 p-6 backdrop-blur-md transition-all duration-300 ${item.quantity < 20 ? 'border-red-500/70' : 'border-emerald-950/10 dark:border-slate-700/60 hover:border-emerald-700/35'}`}
                  >
                    <div className="mb-4 flex items-start justify-between gap-3">
                      <h2 className="font-mono text-lg font-bold text-emerald-950 dark:text-white">{item.sku}</h2>
                      <Boxes className="h-5 w-5 text-emerald-700" aria-hidden="true" />
                    </div>
                    <p className="text-sm text-slate-600 dark:text-slate-400">{item.name}</p>
                    <div className="mt-6 flex items-end justify-between gap-3">
                      <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                        In stock
                      </span>
                      <span className={`font-mono text-3xl font-bold ${getQuantityColor(item.quantity)}`}>
                        {item.quantity}
                      </span>
                    </div>
                    <div className={`mt-4 inline-flex rounded-md border px-2 py-1 text-xs font-bold ${badge.classes}`}>
                      {badge.label}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}