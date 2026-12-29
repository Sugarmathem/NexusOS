'use client';

import { useEffect, useState } from 'react';
import axios from 'axios';
import { AlertTriangle, ArrowLeft, Check, Clock, LoaderCircle, Package, RefreshCw, Truck, X, XCircle } from 'lucide-react';
import Link from 'next/link';
import Sidebar from '@/components/Sidebar';
import HoldButton from '@/components/HoldButton';
import PixelCard from '@/components/PixelCard';
import SpecularButton from '@/components/SpecularButton';
import SearchBar from '@/components/ui/SearchBar';
import ExportButton from '@/components/ui/ExportButton';
import { SkeletonCard } from '@/components/ui/Skeleton';
import EmptyState from '@/components/ui/EmptyState';
import { API_BASE } from '@/lib/api';

interface TruckData {
  id: string;
  driver: string;
  status: 'Enroute' | 'Loading' | 'Delivered' | 'Delayed' | 'DELIVERED';
  location: string;
  eta_minutes: number;
  cargo_weight_lbs: number;
  health_score: number;
  cargo_list: { sku: string; quantity: number }[];
}

interface InventoryChange {
  sku: string;
  name: string;
  decremented: number;
  remaining: number;
}

interface DeliveryResponse {
  updated_truck: TruckData;
  inventory_changes: InventoryChange[];
}

const getStatusColor = (status: string) => {
  switch (status.toUpperCase()) {
    case 'ENROUTE': return 'text-blue-700 bg-blue-500/10 border-blue-700/20';
    case 'LOADING': return 'text-amber-800 bg-amber-500/10 border-amber-700/20';
    case 'DELIVERED': return 'text-green-800 bg-green-500/10 border-green-700/20';
    case 'DELAYED': return 'text-red-700 bg-red-500/10 border-red-700/20';
    default: return 'text-gray-700 bg-gray-500/10 border-gray-700/20';
  }
};

export default function FleetPage() {
  const [trucks, setTrucks] = useState<TruckData[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [updatingTruckIds, setUpdatingTruckIds] = useState<string[]>([]);
  const [confirmingTruck, setConfirmingTruck] = useState<TruckData | null>(null);
  const [actionNotice, setActionNotice] = useState<{
    type: 'success' | 'error';
    message: string;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    const fetchData = async () => {
      try {
        const searchParams = new URLSearchParams();
        if (searchQuery) searchParams.set('search', searchQuery);
        const queryString = searchParams.toString();

        const response = await axios.get<TruckData[]>(
          `${API_BASE}/api/trucks${queryString ? `?${queryString}` : ''}`,
          { signal: controller.signal },
        );
        setTrucks((currentTrucks) =>
          JSON.stringify(currentTrucks) === JSON.stringify(response.data)
            ? currentTrucks
            : response.data,
        );
        setLastUpdated(new Date());
        setError(null);
      } catch (fetchError) {
        if (!controller.signal.aborted) {
          console.error('Backend Connection Failed:', fetchError);
          setError('Unable to connect to Nexus Engine. Ensure the Python server is running on port 8000.');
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

  const markAsDelivered = async (truck: TruckData) => {
    const previousStatus = truck.status;
    const previousEta = truck.eta_minutes;

    setActionNotice(null);
    setUpdatingTruckIds((ids) => [...ids, truck.id]);
    setTrucks((currentTrucks) => currentTrucks.map((item) =>
      item.id === truck.id ? { ...item, status: 'DELIVERED', eta_minutes: 0 } : item,
    ));

    try {
      const response = await axios.patch<DeliveryResponse>(
        `${API_BASE}/api/trucks/${encodeURIComponent(truck.id)}/status`,
        { status: 'DELIVERED' },
      );
      const deliveredSkus = (response.data.inventory_changes ?? [])
        .map((change) => change.sku);
      setActionNotice({
        type: 'success',
        message: deliveredSkus.length > 0
          ? `${truck.id} Delivered. Stock updated for ${deliveredSkus.join(', ')}.`
          : `${truck.id} Delivered.`,
      });
      setConfirmingTruck(null);
    } catch (requestError) {
      setTrucks((currentTrucks) => currentTrucks.map((item) =>
        item.id === truck.id
          ? { ...item, status: previousStatus, eta_minutes: previousEta }
          : item,
      ));
      setActionNotice({
        type: 'error',
        message: `Could not update ${truck.id}. ${axios.isAxiosError(requestError) ? requestError.response?.data?.detail ?? 'Check the Nexus Engine connection and try again.' : 'Please try again.'}`,
      });
      setConfirmingTruck(null);
    } finally {
      setUpdatingTruckIds((ids) => ids.filter((id) => id !== truck.id));
    }
  };

  return (
    <div className="flex min-h-screen text-emerald-950 dark:text-white font-sans">
      <Sidebar />
      {confirmingTruck && (
        <div
          className="fixed inset-0 z-[100] grid place-items-center bg-slate-950/45 p-6 backdrop-blur-lg"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !updatingTruckIds.includes(confirmingTruck.id)) {
              setConfirmingTruck(null);
            }
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !updatingTruckIds.includes(confirmingTruck.id)) {
              setConfirmingTruck(null);
            }
          }}
        >
          <PixelCard
            variant="blue"
            gap={9}
            speed={35}
            colors="#dcfce7,#86efac,#22c55e"
            noFocus
            className="confirm-pixel-card"
            style={{
              '--pixel-card-border': 'rgb(20 83 45 / 28%)',
              '--pixel-card-background': 'rgb(246 248 244 / 94%)',
              '--pixel-card-active-color': 'rgb(34 197 94 / 18%)',
            }}
          >
            <section
              role="alertdialog"
              aria-modal="true"
              aria-labelledby="delivery-confirm-title"
              aria-describedby="delivery-confirm-warning"
              className="confirm-pixel-card__content w-full p-8"
            >
              <p className="mb-3 text-xs font-bold uppercase tracking-[0.16em] text-emerald-700">
                Irreversible action
              </p>
              <h2 id="delivery-confirm-title" className="mb-4 text-2xl font-bold tracking-tight text-emerald-950 dark:text-white">
                Mark {confirmingTruck.id} as delivered?
              </h2>
              <p id="delivery-confirm-warning" className="mt-3 mb-6 text-sm leading-relaxed text-slate-600 dark:text-slate-400">
                This action cannot be undone. Hold the confirm button until its progress completes.
              </p>
              <div className="mt-8 flex flex-wrap items-center justify-end gap-3">
                <SpecularButton
                  size="md"
                  radius={14}
                  tint="#ffffff"
                  tintOpacity={0.5}
                  blur={8}
                  textColor="#173b2c"
                  lineColor="#ffffff"
                  baseColor="#668276"
                  intensity={1}
                  shineSize={12}
                  shineFade={30}
                  thickness={1.3}
                  followMouse
                  proximity={250}
                  autoAnimate={false}
                  disabled={updatingTruckIds.includes(confirmingTruck.id)}
                  onClick={() => setConfirmingTruck(null)}
                >
                  Cancel
                </SpecularButton>
                <HoldButton
                  size="md"
                  radius={14}
                  backgroundColor="#173b2c"
                  fillColor="#15803d"
                  textColor="#f5f5f5"
                  fillTextColor="#ffffff"
                  holdTime={2000}
                  releaseTime={200}
                  wave
                  waveAmplitude={6}
                  glow
                  resetAfter={0}
                  disabled={updatingTruckIds.includes(confirmingTruck.id)}
                  doneLabel="Delivered"
                  onHold={() => void markAsDelivered(confirmingTruck)}
                >
                  Hold to confirm
                </HoldButton>
              </div>
            </section>
          </PixelCard>
        </div>
      )}
      <main className="ml-[280px] min-w-0 flex-1">
        <div className="mx-auto max-w-7xl p-8">
          <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="mb-6 text-2xl font-bold">Active Fleet</h1>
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

          {actionNotice && (
            <div
              role={actionNotice.type === 'error' ? 'alert' : 'status'}
              className={`fixed right-6 top-6 z-50 flex max-w-sm items-start gap-3 rounded-lg border p-4 shadow-lg backdrop-blur-md ${actionNotice.type === 'error' ? 'border-red-700/20 bg-red-50/95 text-red-800' : 'border-emerald-700/20 bg-emerald-50/95 text-emerald-900'}`}
            >
              <span className="flex-1 text-sm font-medium">{actionNotice.message}</span>
              <button
                type="button"
                onClick={() => setActionNotice(null)}
                aria-label="Dismiss notification"
                className="-mr-1 -mt-1 rounded p-1 hover:bg-black/5"
              >
                <X size={16} />
              </button>
            </div>
          )}

          {loading && (
            <div
              className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3"
              role="status"
              aria-label="Loading fleet"
            >
              {Array.from({ length: 6 }).map((_, index) => (
                <SkeletonCard key={index} />
              ))}
              <span className="sr-only">Loading fleet</span>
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
                placeholder="Search trucks by ID, driver, or location…"
                onSearch={setSearchQuery}
              />
              <ExportButton data={trucks} filename="nexus_fleet_export.csv" />
            </div>
          )}

          {!loading && !error && trucks.length === 0 && (
            <EmptyState
              icon={<Truck />}
              title="No Active Fleets"
              description="All trucks are currently delivered or inactive."
            />
          )}

          {!loading && !error && (
            <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
              {trucks.map((truck) => {
                const isDelayed = truck.status.toUpperCase() === 'DELAYED';
                const isDelivered = truck.status.toUpperCase() === 'DELIVERED';
                const isUpdating = updatingTruckIds.includes(truck.id);

                return (
                  <article
                    key={truck.id}
                    className={`group relative h-full overflow-hidden rounded-xl border bg-white/35 dark:bg-slate-900/60 p-6 backdrop-blur-md transition-all duration-300 ${isDelayed ? 'border-red-500/70' : 'border-emerald-950/10 dark:border-slate-700/60 hover:border-emerald-700/35'}`}
                  >
                    {isDelayed && <div aria-hidden="true" className="pointer-events-none absolute inset-0 z-20 animate-pulse rounded-xl border-2 border-red-500" />}
                    <div className="pointer-events-none absolute inset-0 bg-gradient-to-br from-emerald-500/10 to-lime-500/5 opacity-0 transition-opacity group-hover:opacity-100" />
                    <div className="relative z-10">
                      <div className="mb-4 flex items-start justify-between gap-3">
                        <div>
                          <h2 className="text-xl font-semibold text-emerald-950 dark:text-white">
                            <Link
                              href={`/trucks/${encodeURIComponent(truck.id)}`}
                              className="rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-700"
                            >
                              {truck.id}
                            </Link>
                          </h2>
                          <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-400">{truck.driver}</p>
                        </div>
                        <span className={`flex items-center gap-1 rounded-md border px-2 py-1 text-xs font-bold ${getStatusColor(truck.status)}`}>
                          {truck.status.toUpperCase()}
                        </span>
                      </div>

                      <dl className="space-y-3 text-sm">
                        <div className="flex justify-between gap-3">
                          <dt className="flex items-center gap-2 text-slate-600 dark:text-slate-400"><Clock className="h-4 w-4" /> ETA</dt>
                          <dd className={`${isDelivered ? 'text-slate-500' : 'text-emerald-950 dark:text-white'} font-mono`}>
                            {truck.eta_minutes > 0 ? `${truck.eta_minutes} MIN` : 'ARRIVED'}
                          </dd>
                        </div>
                        <div className="flex justify-between gap-3">
                          <dt className="flex items-center gap-2 text-slate-600 dark:text-slate-400"><Package className="h-4 w-4" /> Cargo</dt>
                          <dd className="font-mono text-emerald-950 dark:text-white">{truck.cargo_weight_lbs.toLocaleString()} lbs</dd>
                        </div>
                        <div className="flex justify-between gap-3">
                          <dt className="flex items-center gap-2 text-slate-600 dark:text-slate-400"><AlertTriangle className="h-4 w-4" /> Location</dt>
                          <dd className="max-w-[150px] truncate text-emerald-950 dark:text-white" title={truck.location}>{truck.location}</dd>
                        </div>
                      </dl>

                      <div className="mt-6 h-1 w-full overflow-hidden rounded-full bg-emerald-950/10 dark:bg-slate-700/40">
                        <div
                          className="h-full bg-gradient-to-r from-emerald-600 to-lime-500 transition-all duration-1000"
                          style={{ width: `${Math.min(100, Math.max(0, truck.health_score))}%` }}
                        />
                      </div>

                      {!isDelivered && (
                        <button
                          type="button"
                          disabled={isUpdating}
                          aria-busy={isUpdating}
                          onClick={() => {
                            setActionNotice(null);
                            setConfirmingTruck(truck);
                          }}
                          className="mt-5 inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-emerald-800/20 bg-emerald-800/10 px-3 py-2 text-sm font-semibold text-emerald-900 transition-colors hover:bg-emerald-800/15 disabled:cursor-wait disabled:opacity-60"
                        >
                          {isUpdating
                            ? <><LoaderCircle className="h-4 w-4 animate-spin" /> Updating...</>
                            : <><Check className="h-4 w-4" /> Mark as Delivered</>}
                        </button>
                      )}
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