'use client';

import Link from 'next/link';
import axios from 'axios';
import { useEffect, useState } from 'react';
import './styles.css';
import AiInsightCard from '@/components/ui/AiInsightCard';
import { API_BASE } from '@/lib/api';

const DEFAULT_CARDS = [
  {
    id: 'active-fleet',
    title: 'Active Fleet',
    description: '12 trucks enroute across 3 hubs.',
    label: 'Status',
    href: '/fleet',
    keys: ['active_fleet', 'activeFleet', 'active_trucks', 'activeTrucks', 'active_units'],
    format: (value) => `${value} trucks currently active.`,
  },
  {
    id: 'efficiency-rate',
    title: 'Efficiency Rate',
    description: '98.5% on-time delivery score.',
    label: 'Performance',
    keys: ['efficiency_rate', 'efficiencyRate', 'on_time_rate', 'onTimeRate'],
    format: (value) => `${value}% on-time delivery score.`,
  },
  {
    id: 'inventory-health',
    title: 'Inventory Health',
    description: 'Low stock alerts for SKU-102 & FUEL-D2.',
    label: 'Stock',
    href: '/inventory',
    keys: ['inventory_health', 'inventoryHealth', 'inventory_status', 'inventoryStatus'],
    format: (value) => String(value),
  },
  {
    id: 'ai-predictions',
    title: 'AI Predictions',
    description: 'Traffic congestion expected on Route B.',
    label: 'Intelligence',
    keys: ['ai_predictions', 'aiPredictions', 'prediction', 'predictions'],
    format: (value) => String(value),
  },
  {
    id: 'critical-alerts',
    title: 'Critical Alerts',
    description: 'Driver fatigue warning: Mike Ross.',
    label: 'Safety',
    keys: ['critical_alerts', 'criticalAlerts', 'alert_count', 'alertCount'],
    format: (value) => typeof value === 'number' ? `${value} critical alerts.` : String(value),
  },
  {
    id: 'revenue-today',
    title: 'Revenue Today',
    description: '$4,250 generated from completed deliveries.',
    label: 'Finance',
    keys: ['revenue_today', 'revenueToday', 'revenue'],
    format: (value) => typeof value === 'number'
      ? `$${value.toLocaleString()} generated today.`
      : String(value),
  },
];

const getValue = (value) => {
  if (value && typeof value === 'object') {
    return value.description ?? value.message ?? value.value ?? value.count ?? value.total ?? value.rate;
  }
  return value;
};

const mapDashboardStats = (payload) => {
  const collection = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.cards)
      ? payload.cards
      : Array.isArray(payload?.stats)
        ? payload.stats
        : null;

  if (collection) {
    const cards = collection
      .filter((item) => item && typeof item === 'object')
      .map((item, index) => {
        const fallback = DEFAULT_CARDS[index];
        const title = item.title ?? item.name ?? fallback?.title ?? `Metric ${index + 1}`;
        const value = getValue(item);

        return {
          id: item.id ?? item.key ?? `${title}-${index}`,
          title,
          label: item.label ?? fallback?.label ?? 'Metric',
          href: item.href ?? fallback?.href,
          description: item.description
            ?? (value !== undefined ? String(value) : fallback?.description ?? 'No details available.'),
        };
      });

    return cards.length > 0 ? cards : DEFAULT_CARDS;
  }

  const stats = payload?.dashboard_stats ?? payload?.dashboardStats ?? payload?.data ?? payload;
  if (!stats || typeof stats !== 'object') return DEFAULT_CARDS;

  return DEFAULT_CARDS.map((card) => {
    const key = card.keys.find((candidate) => stats[candidate] !== undefined);
    if (!key) return card;

    const value = getValue(stats[key]);
    if (value === undefined || value === null) return card;

    const description = stats[`${key}_description`] ?? card.format(value);
    return { ...card, description };
  });
};

export default function MagicBento({
  textAutoHide = true,
  enableBorderGlow = true,
}) {
  const [cards, setCards] = useState(DEFAULT_CARDS);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();

    axios
      .get(`${API_BASE}/api/dashboard-stats`, {
        signal: controller.signal,
      })
      .then((response) => setCards(mapDashboardStats(response.data)))
      .catch((error) => {
        if (!axios.isCancel(error)) setCards(DEFAULT_CARDS);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, []);

  return (
    <div className="card-grid bento-section">
      {(loading ? DEFAULT_CARDS : cards).map((card) => {
        const cardClassName = [
          'magic-bento-card',
          'dark:bg-slate-900/70 dark:border-slate-700/60',
          textAutoHide && 'magic-bento-card--text-autohide',
          enableBorderGlow && 'magic-bento-card--border-glow',
        ]
          .filter(Boolean)
          .join(' ');

        const finalCardClassName = `${cardClassName} p-6 ${card.href ? 'cursor-pointer hover:scale-[1.02] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-700' : ''} ${loading ? 'animate-pulse' : ''}`;

        const isAiInsightCard = card.id === 'ai-predictions' || card.title === 'AI Predictions';

        const cardBody = (
          <>
            <div className="magic-bento-card__header">
              <div className="magic-bento-card__label text-xs uppercase tracking-wider text-emerald-800 dark:text-emerald-300 font-bold mb-4">
                {loading ? <span className="inline-block h-3 w-20 rounded bg-emerald-900/10" /> : card.label}
              </div>
            </div>
            {isAiInsightCard ? (
              <AiInsightCard />
            ) : (
              <div className="magic-bento-card__content">
                <h2 className="magic-bento-card__title text-xl font-semibold text-emerald-950 dark:text-white">
                  {loading ? <span className="inline-block h-5 w-32 rounded bg-emerald-900/10" /> : card.title}
                </h2>
                <p className="magic-bento-card__description text-sm text-slate-600 dark:text-slate-400 leading-relaxed mt-2">
                  {loading ? <span className="inline-block h-4 w-40 rounded bg-emerald-900/10" /> : card.description}
                </p>
              </div>
            )}
          </>
        );

        return card.href ? (
          <Link key={card.title} href={card.href} className={finalCardClassName}>
            {cardBody}
          </Link>
        ) : (
          <article key={card.title} className={finalCardClassName}>
            {cardBody}
          </article>
        );
      })}
    </div>
  );
}