import type { AIQuotaModelEntry } from '../../api/aiQuota';

/** Format remaining percentage without masking small deductions as 100%. */
export function formatPercentLeft(pct: number | undefined | null): string {
  const val = Math.max(0, Math.min(100, Number(pct ?? 0)));
  if (val >= 100) return '100%';
  if (val > 99) return `${val.toFixed(1)}%`;
  if (val > 0 && val < 1) return `${val.toFixed(1)}%`;
  return `${Math.round(val)}%`;
}

/** Format countdown seconds into compact human-readable duration (e.g. '14h 22m' or '45s'). */
export function formatResetCountdown(totalSeconds: number | undefined | null): string {
  const sec = Math.max(0, Math.floor(totalSeconds ?? 0));
  if (sec === 0) return 'Ready';
  if (sec < 60) return `${sec}s`;
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `${hours}h ${remMins}m` : `${hours}h`;
}

/** Compact number formatting for token totals (e.g. 1.4M, 42.5K, 800). */
export function formatCompactTokens(tokens: number | undefined | null): string {
  const n = Math.max(0, Number(tokens ?? 0));
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

export function formatRelativeTime(isoDate: string | null | undefined): string {
  if (!isoDate) return 'No calls yet';
  const dt = new Date(isoDate);
  if (Number.isNaN(dt.getTime())) return 'No calls yet';
  const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  return dt.toLocaleDateString();
}

export function getModelStatusBadgeClass(status: AIQuotaModelEntry['status']): string {
  switch (status) {
    case 'ACTIVE':
      return 'pill-forest';
    case 'COOLDOWN':
    case 'RATE_LIMITED':
    case 'EXHAUSTED':
      return 'pill-ember';
    case 'UNCONFIGURED':
      return 'pill-muted';
    default:
      return 'bg-surface-muted border border-border text-ink/70';
  }
}

export function getModelStatusLabel(model: AIQuotaModelEntry): string {
  if (model.status === 'COOLDOWN' && model.cooldown_remaining_sec > 0) {
    return `Cooldown (${model.cooldown_remaining_sec}s)`;
  }
  if (model.status === 'ACTIVE') return 'Active';
  if (model.status === 'RATE_LIMITED') return 'Rate Limited';
  if (model.status === 'EXHAUSTED') return 'Daily Limit Hit';
  if (model.status === 'UNCONFIGURED') return 'No Key';
  return 'Standby';
}

export function getQuotaStrokeColorClass(remainingPct: number, onDark = false): string {
  if (remainingPct <= 15) return 'text-ember';
  if (remainingPct <= 40) return onDark ? 'text-lime' : 'text-ember';
  return onDark ? 'text-lime' : 'text-forest';
}

export function formatFeatureLabel(featureKey?: string): string {
  switch (featureKey) {
    case 'paper_generation':
      return 'Paper Creation';
    case 'pdf_diagram_vision':
      return 'PDF Vision & OCR';
    case 'pyq_extraction':
      return 'PYQ Analysis';
    case 'content_ingestion':
      return 'Dataset Ingestion';
    default:
      return featureKey ? featureKey.replace(/_/g, ' ') : '—';
  }
}
