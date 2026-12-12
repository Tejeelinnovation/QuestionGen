import React, { useState, useEffect } from 'react';
import { aiQuotaApi, type AIQuotaSnapshot } from '../../api/aiQuota';
import { AIQuotaRing } from './AIQuotaRing';
import { formatResetCountdown } from './quotaHelpers';
import { Gauge, ArrowRight, ArrowRightLeft } from 'lucide-react';

interface AIQuotaSummaryStripProps {
  variant?: 'desktop' | 'tablet' | 'mobile';
  onOpenMeter: () => void;
}

export const AIQuotaSummaryStrip: React.FC<AIQuotaSummaryStripProps> = ({
  variant = 'desktop',
  onOpenMeter,
}) => {
  const [snapshot, setSnapshot] = useState<AIQuotaSnapshot | null>(null);

  useEffect(() => {
    let mounted = true;
    aiQuotaApi
      .getQuota()
      .then((data) => {
        if (mounted) setSnapshot(data);
      })
      .catch(() => {
        // Non-blocking overview widget
      });
    return () => {
      mounted = false;
    };
  }, []);

  if (!snapshot) return null;

  const { summary } = snapshot;
  const statusPillClass =
    snapshot.health_status === 'CRITICAL' || snapshot.health_status === 'UNCONFIGURED'
      ? 'pill-ember'
      : snapshot.health_status === 'SWITCHED'
      ? 'pill-grape'
      : 'pill-forest';

  const statusText =
    snapshot.health_status === 'UNCONFIGURED'
      ? 'No Key'
      : snapshot.health_status === 'SWITCHED'
      ? 'Switched Model'
      : snapshot.health_status === 'CRITICAL'
      ? 'Low Quota'
      : 'Active';

  if (variant === 'mobile') {
    return (
      <button
        type="button"
        id="superadmin-mobile-ai-quota-card"
        onClick={onOpenMeter}
        className="w-full text-left p-3.5 rounded-card bg-surface border border-border shadow-card flex items-center justify-between gap-3 active:scale-[0.99] transition-transform duration-100 cursor-pointer"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <AIQuotaRing remainingPct={summary.active_rpd_remaining_pct} size={34} strokeWidth={3.5} />
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="font-heading font-bold text-xs text-ink truncate">
                {snapshot.active_model_display}
              </span>
              <span className={`pill text-[9px] py-0 px-1.5 ${statusPillClass}`}>{statusText}</span>
            </div>
            <div className="font-mono text-[10px] text-ink/60 truncate">
              {Math.round(summary.active_rpd_remaining_pct)}% left • Resets in{' '}
              {formatResetCountdown(snapshot.daily_reset_in_seconds)}
            </div>
          </div>
        </div>
        <ArrowRight className="w-4 h-4 text-forest shrink-0" />
      </button>
    );
  }

  if (variant === 'tablet') {
    return (
      <div className="p-4 rounded-card bg-surface border border-border shadow-card flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-9 h-9 rounded-card bg-forest text-white flex items-center justify-center shrink-0">
            <Gauge className="w-4 h-4 text-lime" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="font-heading font-bold text-sm text-ink truncate">
                AI Model: {snapshot.active_model_display}
              </span>
              <span className={`pill text-[10px] py-0.5 px-2 ${statusPillClass}`}>{statusText}</span>
            </div>
            <p className="text-[11px] font-mono text-ink/60 truncate">
              Daily: {Math.round(summary.active_rpd_remaining_pct)}% left ({summary.active_rpd_remaining}/
              {summary.active_rpd_limit}) • Resets in {formatResetCountdown(snapshot.daily_reset_in_seconds)}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <AIQuotaRing remainingPct={summary.active_rpd_remaining_pct} size={36} strokeWidth={3.5} />
          <button
            type="button"
            onClick={onOpenMeter}
            className="min-h-[40px] px-3.5 py-1.5 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer"
          >
            <span>Open Meter</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    );
  }

  // Desktop inline telemetry strip
  return (
    <div className="rounded-card bg-surface border border-border px-4 py-3 shadow-card flex flex-wrap items-center justify-between gap-4">
      <div className="flex items-center gap-3 min-w-0">
        <div className="w-9 h-9 rounded-card bg-forest text-white flex items-center justify-center shrink-0">
          <Gauge className="w-4 h-4 text-lime" />
        </div>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-heading font-bold text-sm text-ink">
              Gemini Active: {snapshot.active_model_display}
            </span>
            <span className={`pill text-[10px] py-0.5 px-2 ${statusPillClass}`}>{statusText}</span>
            {snapshot.last_switch && (
              <span className="text-[11px] font-mono text-ember hidden xl:inline-flex items-center gap-1">
                <ArrowRightLeft className="w-3 h-3" />
                from {snapshot.last_switch.from_model}
              </span>
            )}
          </div>
          <div className="text-xs font-mono text-ink/60">
            Resets in {formatResetCountdown(snapshot.daily_reset_in_seconds)} (PT) • {summary.total_calls_today} calls today
          </div>
        </div>
      </div>

      <div className="flex items-center gap-5">
        <div className="flex items-center gap-2">
          <AIQuotaRing remainingPct={summary.active_rpd_remaining_pct} size={32} strokeWidth={3} />
          <div className="text-xs">
            <div className="font-heading font-bold text-ink">
              {Math.round(summary.active_rpd_remaining_pct)}% left
            </div>
            <div className="font-mono text-[10px] text-ink/60">Daily RPD</div>
          </div>
        </div>

        <div className="flex items-center gap-2 border-l border-border pl-4">
          <AIQuotaRing remainingPct={summary.active_rpm_remaining_pct} size={32} strokeWidth={3} />
          <div className="text-xs">
            <div className="font-heading font-bold text-ink">
              {Math.round(summary.active_rpm_remaining_pct)}% left
            </div>
            <div className="font-mono text-[10px] text-ink/60">1m RPM</div>
          </div>
        </div>

        <button
          type="button"
          id="superadmin-desktop-open-ai-quota-btn"
          onClick={onOpenMeter}
          className="px-3.5 py-2 rounded-pill bg-forest text-white hover:bg-forest/90 text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer"
        >
          <span>AI Quota Meter</span>
          <ArrowRight className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
};
