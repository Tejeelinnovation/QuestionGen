import React from 'react';
import type { AIQuotaModelEntry, AIQuotaSnapshot } from '../../api/aiQuota';
import { MOTION, getStaggerDelay } from '../../lib/motion';
import { AIQuotaRing } from './AIQuotaRing';
import {
  formatCompactTokens,
  formatFeatureLabel,
  formatPercentLeft,
  formatResetCountdown,
  getModelStatusBadgeClass,
  getModelStatusLabel,
} from './quotaHelpers';
import {
  Activity,
  ArrowRightLeft,
  Info,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
  Zap,
} from 'lucide-react';

interface AIQuotaMeterMobileProps {
  snapshot: AIQuotaSnapshot;
  isRefreshing: boolean;
  isMutating: boolean;
  onRefresh: () => void;
  onResetCooldowns: () => void;
  onOpenCalibrate: (model: AIQuotaModelEntry) => void;
}

export const AIQuotaMeterMobile: React.FC<AIQuotaMeterMobileProps> = ({
  snapshot,
  isRefreshing,
  isMutating,
  onRefresh,
  onResetCooldowns,
  onOpenCalibrate,
}) => {
  const { summary, models, feature_breakdown, last_switch } = snapshot;

  return (
    <div className="space-y-3.5 pb-6">
      {/* ── Compact Mobile Hero Card (Directly inspired by user screenshot) ── */}
      <div
        style={getStaggerDelay(0, true)}
        className={`animate-card-enter ${MOTION.touch.card.className} bg-forest text-white rounded-card p-4 shadow-card space-y-3`}
      >
        <div className="flex items-center justify-between gap-2 border-b border-white/15 pb-2.5">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="w-2 h-2 rounded-full bg-lime animate-pulse shrink-0" />
            <Activity className="w-4 h-4 text-lime shrink-0" />
            <span className="font-heading font-bold text-sm truncate">Gemini Models</span>
            <span className="font-mono text-[9px] text-lime/90 uppercase">Live</span>
          </div>
          <span className="pill pill-lime text-[10px] font-bold shrink-0">
            {snapshot.active_model_display}
          </span>
        </div>

        {/* Row 1: Daily RPD Limit + Ring */}
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="text-xs font-heading font-semibold text-white">Daily limit (RPD)</div>
            <div className="text-[11px] text-white/75 font-mono">
              Resets in {formatResetCountdown(snapshot.daily_reset_in_seconds)} • {summary.active_rpd_used}/
              {summary.active_rpd_limit}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="font-heading font-bold text-sm text-white">
              {formatPercentLeft(summary.active_rpd_remaining_pct)} left
            </span>
            <AIQuotaRing remainingPct={summary.active_rpd_remaining_pct} size={28} strokeWidth={3} onDark />
          </div>
        </div>

        {/* Row 2: 1-Min Burst RPM + Ring */}
        <div className="flex items-center justify-between gap-3 pt-1 border-t border-white/10">
          <div>
            <div className="text-xs font-heading font-semibold text-white">1m burst limit (RPM)</div>
            <div className="text-[11px] text-white/75 font-mono">
              {summary.active_rpm_reset_in_seconds > 0
                ? `Resets in ${summary.active_rpm_reset_in_seconds}s`
                : 'Window clear'}{' '}
              • {summary.active_rpm_used}/{summary.active_rpm_limit}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="font-heading font-bold text-sm text-lime">
              {formatPercentLeft(summary.active_rpm_remaining_pct)} left
            </span>
            <AIQuotaRing remainingPct={summary.active_rpm_remaining_pct} size={28} strokeWidth={3} onDark />
          </div>
        </div>

        {last_switch && (
          <div className="rounded-sm bg-ember/30 border border-ember/40 px-2.5 py-2 text-[11px] flex items-center gap-1.5">
            <ArrowRightLeft className="w-3.5 h-3.5 text-lime shrink-0" />
            <span className="truncate">
              Switched: {last_switch.from_model} → {last_switch.to_model}
            </span>
          </div>
        )}
      </div>

      {/* ── Quick Stats + Action Row ── */}
      <div className="grid grid-cols-3 gap-2">
        <div className="p-2.5 rounded-card bg-surface border border-border text-center">
          <div className="text-[10px] font-mono text-ink/55">CALLS</div>
          <div className="font-heading font-bold text-lg text-ink">{summary.total_calls_today}</div>
        </div>
        <div className="p-2.5 rounded-card bg-surface border border-border text-center">
          <div className="text-[10px] font-mono text-ink/55">429 HITS</div>
          <div
            className={`font-heading font-bold text-lg ${
              summary.total_rate_limited_today > 0 ? 'text-ember' : 'text-ink'
            }`}
          >
            {summary.total_rate_limited_today}
          </div>
        </div>
        <div className="p-2.5 rounded-card bg-surface border border-border text-center">
          <div className="text-[10px] font-mono text-ink/55">TOKENS</div>
          <div className="font-heading font-bold text-lg text-ink">
            {formatCompactTokens(summary.total_tokens_today)}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={isRefreshing}
          onClick={onRefresh}
          className="flex-1 min-h-[42px] px-3 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center justify-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-60"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
          <span>Refresh</span>
        </button>
        <button
          type="button"
          disabled={isMutating}
          onClick={onResetCooldowns}
          className="flex-1 min-h-[42px] px-3 py-2 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold inline-flex items-center justify-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-50"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          <span>Clear Cooldowns</span>
        </button>
      </div>

      {/* ── Horizontal Scrollable Feature Usage Chips ── */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar">
        {feature_breakdown.map((feat) => (
          <div
            key={feat.key}
            className="px-3 py-1.5 rounded-pill bg-surface border border-border text-[11px] whitespace-nowrap shrink-0 flex items-center gap-1.5"
          >
            <span className="text-ink/75">{feat.label}:</span>
            <span className="font-mono font-bold text-forest">{feat.calls_today}</span>
          </div>
        ))}
      </div>

      {/* ── Single-Column Model Stack ── */}
      <div className="space-y-2.5">
        <div className="text-[11px] font-mono text-ink/60 px-0.5 uppercase">
          Model Priority Stack ({models.length})
        </div>

        {models.map((m, idx) => (
          <div
            key={m.model_name}
            style={getStaggerDelay(idx, true)}
            className={`animate-card-enter ${MOTION.touch.card.className} p-3.5 rounded-card border space-y-2.5 ${
              m.is_active_now ? 'bg-forest/5 border-forest/40' : 'bg-surface border-border'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="font-heading font-bold text-sm text-ink truncate">
                  #{m.priority_rank} {m.display_name}
                </div>
                <div className="font-mono text-[10px] text-ink/55 truncate">{m.model_name}</div>
              </div>
              <span className={`pill text-[10px] shrink-0 ${getModelStatusBadgeClass(m.status)}`}>
                {getModelStatusLabel(m)}
              </span>
            </div>

            <div className="flex items-center justify-between gap-2 pt-2 border-t border-border/50">
              <div className="flex items-center gap-2.5">
                <AIQuotaRing remainingPct={m.rpd_remaining_pct} size={32} strokeWidth={3} />
                <div>
                  <div className="font-heading font-bold text-xs text-ink">
                    {formatPercentLeft(m.rpd_remaining_pct)} left ({m.rpd_remaining})
                  </div>
                  <div className="font-mono text-[10px] text-ink/60">
                    {m.rpd_used}/{m.rpd_limit} RPD • {m.rpm_used}/{m.rpm_limit} RPM
                    {m.rpm_used > 0 && m.rpm_reset_in_seconds > 0
                      ? ` (${m.rpm_reset_in_seconds}s)`
                      : ''}
                  </div>
                </div>
              </div>

              <button
                type="button"
                onClick={() => onOpenCalibrate(m)}
                className="px-3 py-1.5 rounded-pill border border-border bg-bg text-ink text-xs font-heading font-semibold inline-flex items-center gap-1 active:scale-95 transition-transform duration-100 cursor-pointer shrink-0"
              >
                <SlidersHorizontal className="w-3 h-3 text-forest" />
                <span>Calibrate</span>
              </button>
            </div>

            {m.last_feature && (
              <div className="text-[10px] text-ink/55 font-mono">
                Last: {formatFeatureLabel(m.last_feature)}
              </div>
            )}
          </div>
        ))}
      </div>

      {snapshot.groq && (
        <div className="rounded-card border border-border bg-surface p-3.5 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <Zap className={`w-3.5 h-3.5 shrink-0 ${snapshot.groq.configured ? 'text-forest' : 'text-ink/50'}`} />
              <span className="font-heading font-bold text-xs text-ink truncate">Lane-2 Groq Pool</span>
            </div>
            <span
              className={`pill text-[9px] font-bold shrink-0 ${
                snapshot.groq.configured
                  ? snapshot.groq.status === 'ACTIVE' || snapshot.groq.status === 'SWITCHED'
                    ? 'pill-forest'
                    : 'pill-ember'
                  : 'pill-muted'
              }`}
            >
              {snapshot.groq.configured
                ? `${snapshot.groq.status} • ${formatPercentLeft(snapshot.groq.tpd_remaining_pct)} TPD`
                : 'Dual Gemini'}
            </span>
          </div>
          <div className="font-mono text-[10px] text-ink/60">
            {snapshot.groq.configured
              ? `${snapshot.groq.active_model_display} • ${snapshot.groq.calls_today}/${snapshot.groq.rpd_limit} RPD (${formatPercentLeft(snapshot.groq.rpd_remaining_pct)} left)`
              : 'Using secondary Gemini model automatically'}
          </div>

          {snapshot.groq.configured && snapshot.groq.last_switch && (
            <div className="rounded-sm bg-forest/5 border border-forest/20 px-2.5 py-1.5 text-[10px] text-ink/80 flex items-center gap-1.5">
              <ArrowRightLeft className="w-3 h-3 text-forest shrink-0" />
              <span className="truncate">
                Rotated: <span className="font-mono font-semibold">{snapshot.groq.last_switch.from_model}</span> →{' '}
                <span className="font-mono font-semibold text-forest">{snapshot.groq.last_switch.to_model}</span> ({snapshot.groq.last_switch.reason})
              </span>
            </div>
          )}

          {snapshot.groq.configured && snapshot.groq.models && snapshot.groq.models.length > 0 && (
            <div className="space-y-1.5 pt-1.5 border-t border-border/50">
              {snapshot.groq.models.map((gm) => (
                <div
                  key={gm.model_name}
                  className={`rounded-sm border p-2 space-y-1 ${
                    gm.is_active_now ? 'border-forest/40 bg-forest/5' : 'border-border/70 bg-bg/40'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-[10px]">
                    <span className={`font-heading truncate ${gm.is_active_now ? 'font-bold text-forest' : 'font-semibold text-ink'}`}>
                      #{gm.priority_rank} {gm.display_name}
                    </span>
                    <span
                      className={`pill text-[8px] px-1.5 py-0 shrink-0 ${
                        gm.status === 'ACTIVE'
                          ? 'pill-forest'
                          : gm.status === 'EXHAUSTED' || gm.status === 'RATE_LIMITED'
                          ? 'pill-ember'
                          : 'pill-muted'
                      }`}
                    >
                      {gm.cooldown_remaining_sec > 0
                        ? gm.cooldown_remaining_sec > 300
                          ? 'DAILY CAP'
                          : `${gm.cooldown_remaining_sec}s CD`
                        : gm.status}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-[10px] font-mono text-ink/65">
                    <span>{gm.rpd_used}/{gm.rpd_limit} RPD</span>
                    <span>{formatCompactTokens(gm.tpm_used)}/{formatCompactTokens(gm.tpm_limit)} 1m</span>
                    <span className="font-bold text-forest">{formatPercentLeft(gm.tpd_remaining_pct)} TPD</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="rounded-card border border-border bg-surface-muted/70 p-3 text-[11px] text-ink/70 flex items-start gap-2">
        <Info className="w-3.5 h-3.5 text-forest shrink-0 mt-0.5" />
        <span>{snapshot.tracking_note}</span>
      </div>
    </div>
  );
};
