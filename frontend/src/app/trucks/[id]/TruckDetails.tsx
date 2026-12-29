'use client';

import axios from 'axios';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { AlertTriangle, ArrowLeft, Clock, Package } from 'lucide-react';
import Sidebar from '@/components/Sidebar';
import { API_BASE } from '@/lib/api';

interface TruckData {
  id: string;
  driver: string;
  status: 'Enroute' | 'Loading' | 'Delivered' | 'Delayed' | 'DELIVERED';
  location: string;
  eta_minutes: number;
  cargo_weight_lbs: number;
  health_score: number;
}

interface TruckResponse {
  trucks?: TruckData[];
  data?: TruckData[];
}

const statusStyles: Record<string, string> = {
  ENROUTE: 'bg-blue-500/10 text-blue-700 border-blue-700/20',
  LOADING: 'bg-amber-500/10 text-amber-800 border-amber-700/20',
  DELIVERED: 'bg-emerald-700/10 text-emerald-800 border-emerald-700/20',
  DELAYED: 'bg-red-500/10 text-red-700 border-red-700/20',
};

export default function TruckDetails({ truckId }: { truckId: string }) {
  const [truck, setTruck] = useState<TruckData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    axios
      .get<TruckData[] | TruckResponse>(`${API_BASE}/api/trucks`, {
        signal: controller.signal,
      })
      .then(({ data }) => {
        const records = Array.isArray(data) ? data : data.trucks ?? data.data ?? [];
        const match = records.find((record) => String(record.id) === truckId);

        if (match) {
          setTruck(match);
        } else {
          setError(`Truck ${truckId} was not found.`);
        }
      })
      .catch((requestError) => {
        if (!axios.isCancel(requestError)) {
          setError('Unable to load truck details. Check the Nexus Engine connection.');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [truckId]);

  return (
    <div className="flex min-h-screen text-emerald-950 font-sans">
      <Sidebar />
      <main className="ml-[280px] min-w-0 flex-1">
        <div className="mx-auto max-w-5xl p-8">
          <Link
            href="/"
            className="mb-8 inline-flex items-center gap-2 text-sm font-semibold text-emerald-800 transition-colors hover:text-emerald-950"
          >
            <ArrowLeft size={16} /> Back to fleet
          </Link>

          <header className="mb-8">
            <p className="mb-2 text-xs font-bold uppercase tracking-widest text-emerald-800">
              Fleet record
            </p>
            <h1 className="text-3xl font-bold tracking-tight text-emerald-950 sm:text-4xl">
              {truck?.id ?? `Truck ${truckId}`}
            </h1>
          </header>

          {loading && (
            <div className="grid gap-4 sm:grid-cols-2" aria-label="Loading truck details">
              {Array.from({ length: 4 }, (_, index) => (
                <div
                  key={index}
                  className="h-32 animate-pulse rounded-xl border border-emerald-950/10 bg-white/40"
                />
              ))}
            </div>
          )}

          {error && !loading && (
            <div className="flex items-center gap-3 rounded-xl border border-red-700/20 bg-red-500/10 p-4 text-red-800">
              <AlertTriangle className="h-5 w-5 shrink-0" />
              <p>{error}</p>
            </div>
          )}

          {truck && !loading && (
            <>
              <section className="mb-6 rounded-xl border border-emerald-950/10 bg-white/40 p-6 backdrop-blur-md">
                <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <h2 className="text-xl font-semibold text-emerald-950">Truck details</h2>
                    <p className="mt-1 text-sm text-slate-600">Assigned driver: {truck.driver}</p>
                  </div>
                  <span className={`rounded-full border px-3 py-1 text-xs font-bold uppercase tracking-wide ${statusStyles[truck.status.toUpperCase()] ?? 'border-slate-500/20 bg-slate-500/10 text-slate-700'}`}>
                    {truck.status}
                  </span>
                </div>

                <dl className="grid gap-5 sm:grid-cols-2">
                  <div className="flex items-start gap-3">
                    <Clock className="mt-0.5 h-5 w-5 text-emerald-700" />
                    <div>
                      <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">ETA</dt>
                      <dd className="mt-1 font-mono text-emerald-950">
                        {truck.eta_minutes > 0 ? `${truck.eta_minutes} min` : 'Arrived'}
                      </dd>
                    </div>
                  </div>
                  <div className="flex items-start gap-3">
                    <Package className="mt-0.5 h-5 w-5 text-emerald-700" />
                    <div>
                      <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">Cargo weight</dt>
                      <dd className="mt-1 font-mono text-emerald-950">{truck.cargo_weight_lbs.toLocaleString()} lbs</dd>
                    </div>
                  </div>
                  <div className="flex items-start gap-3 sm:col-span-2">
                    <AlertTriangle className="mt-0.5 h-5 w-5 text-emerald-700" />
                    <div>
                      <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">Current location</dt>
                      <dd className="mt-1 text-emerald-950">{truck.location}</dd>
                    </div>
                  </div>
                </dl>
              </section>

              <section className="rounded-xl border border-emerald-950/10 bg-white/40 p-6 backdrop-blur-md">
                <div className="mb-3 flex items-center justify-between gap-4">
                  <h2 className="font-semibold text-emerald-950">Vehicle health</h2>
                  <span className="font-mono text-sm text-emerald-800">{truck.health_score}%</span>
                </div>
                <div
                  className="h-2 overflow-hidden rounded-full bg-emerald-950/10"
                  role="progressbar"
                  aria-label="Vehicle health"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.min(100, Math.max(0, truck.health_score))}
                >
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-emerald-700 to-lime-600 transition-all"
                    style={{ width: `${Math.min(100, Math.max(0, truck.health_score))}%` }}
                  />
                </div>
              </section>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
