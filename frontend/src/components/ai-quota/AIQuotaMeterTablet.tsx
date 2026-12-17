import React from 'react';
import type { AIQuotaModelEntry, AIQuotaSnapshot } from '../../api/aiQuota';
import { MOTION, getStaggerDelay } from '../../lib/motion';
import { AIQuotaRing } from './AIQuotaRing';
import {
  formatCompactTokens,
  formatFeatureLabel,
  formatPercentLeft,
  formatRelativeTime,
  formatResetCountdown,
  getModelStatusBadgeClass,
  getModelStatusLabel,
} from './quotaHelpers';
import {
  Activity,
  ArrowRightLeft,
  Clock,
  Info,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
  Zap,
} from 'lucide-react';

interface AIQuotaMeterTabletProps {
  snapshot: AIQuotaSnapshot;
  isRefreshing: boolean;
  isMutating: boolean;
  onRefresh: () => void;
  onResetCooldowns: () => void;
  onOpenCalibrate: (model: AIQuotaModelEntry) => void;
}

export const AIQuotaMeterTablet: React.FC<AIQuotaMeterTabletProps> = ({
  snapshot,
  isRefreshing,
  isMutating,
  onRefresh,
  onResetCooldowns,
  onOpenCalibrate,
}) => {
  const { summary, models, feature_breakdown, last_switch } = snapshot;

  return (
    <div className="space-y-6">
      {/* ── Tablet Header & Touch Actions ── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-forest font-semibold">
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill bg-forest/10 border border-forest/25 text-forest text-[10px] font-bold">
              <span className="w-1.5 h-1.5 rounded-full bg-forest animate-pulse" />
              LIVE
            </span>
            <Activity className="w-3.5 h-3.5" />
            <span>AI Quota Meter • Tablet ({snapshot.quota_date_pt})</span>
          </div>
          <h2 className="font-heading font-bold text-xl text-ink mt-0.5">
            Gemini API Capacity &amp; Models
          </h2>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={isMutating}
            onClick={onResetCooldowns}
            className="min-h-[44px] px-4 py-2 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-50"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Clear Cooldowns</span>
          </button>
          <button
            type="button"
            disabled={isRefreshing}
            onClick={onRefresh}
            className="min-h-[44px] px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* ── 2-Column Top Bento Overview ── */}
      <div className="grid grid-cols-2 gap-4 items-stretch">
        {/* Col 1: Active Model Dark Forest Card */}
        <div
          style={getStaggerDelay(0)}
          className={`animate-card-enter ${MOTION.touch.card.className} bg-forest text-white rounded-card p-5 shadow-card flex flex-col justify-between gap-4`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="pill pill-lime text-[10px] uppercase font-bold">Active Model</span>
            <span className="font-mono text-[11px] text-white/80 flex items-center gap-1">
              <Clock className="w-3 h-3 text-lime" />
              {formatResetCountdown(snapshot.daily_reset_in_seconds)}
            </span>
          </div>

          <div>
            <h3 className="font-heading font-bold text-xl text-white leading-tight">
              {snapshot.active_model_display}
            </h3>
            <p className="font-mono text-[11px] text-white/70 truncate">{snapshot.active_model}</p>
          </div>

          <div className="grid grid-cols-2 gap-2.5 pt-2 border-t border-white/15">
            <div className="bg-ink/20 rounded-card p-2.5 flex items-center justify-between gap-1.5">
              <div>
                <div className="text-[10px] text-white/75">Daily Left</div>
                <div className="font-heading font-bold text-base text-white">
                  {formatPercentLeft(summary.active_rpd_remaining_pct)}
                </div>
              </div>
              <AIQuotaRing remainingPct={summary.active_rpd_remaining_pct} size={34} strokeWidth={3.5} onDark />
            </div>
            <div className="bg-ink/20 rounded-card p-2.5 flex items-center justify-between gap-1.5">
              <div>
                <div className="text-[10px] text-white/75">
                  1m Burst{summary.active_rpm_reset_in_seconds > 0 ? ` (${summary.active_rpm_reset_in_seconds}s)` : ''}
                </div>
                <div className="font-heading font-bold text-base text-lime">
                  {formatPercentLeft(summary.active_rpm_remaining_pct)}
                </div>
              </div>
              <AIQuotaRing remainingPct={summary.active_rpm_remaining_pct} size={34} strokeWidth={3.5} onDark />
            </div>
          </div>
        </div>

        {/* Col 2: Counters & Feature Chips */}
        <div
          style={getStaggerDelay(1)}
          className={`animate-card-enter ${MOTION.touch.card.className} bg-surface border border-border rounded-card p-5 shadow-card flex flex-col justify-between gap-3`}
        >
          <div className="grid grid-cols-3 gap-2 border-b border-border pb-3">
            <div>
              <span className="text-[10px] font-mono text-ink/55 block">CALLS</span>
              <span className="font-heading font-bold text-2xl text-ink">{summary.total_calls_today}</span>
            </div>
            <div>
              <span className="text-[10px] font-mono text-ink/55 block">429/503</span>
              <span
                className={`font-heading font-bold text-2xl ${
                  summary.total_rate_limited_today > 0 ? 'text-ember' : 'text-ink'
                }`}
              >
                {summary.total_rate_limited_today}
              </span>
            </div>
            <div>
              <span className="text-[10px] font-mono text-ink/55 block">TOKENS</span>
              <span className="font-heading font-bold text-2xl text-ink">
                {formatCompactTokens(summary.total_tokens_today)}
              </span>
            </div>
          </div>

          <div className="space-y-2">
            <span className="text-[11px] font-heading font-semibold text-ink/70">Usage Breakdown</span>
            <div className="grid grid-cols-2 gap-1.5">
              {feature_breakdown.map((feat) => (
                <div
                  key={feat.key}
                  className="px-2.5 py-1.5 rounded-sm bg-bg border border-border flex items-center justify-between text-[11px]"
                >
                  <span className="truncate text-ink/80">{feat.label}</span>
                  <span className="font-mono font-bold text-forest">{feat.calls_today}</span>
                </div>
              ))}
            </div>
          </div>

          {last_switch && (
            <div className="rounded-sm bg-ember/10 border border-ember/25 px-2.5 py-1.5 text-[11px] text-ember flex items-center gap-1.5">
              <ArrowRightLeft className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">
                Switched: {last_switch.from_model} → {last_switch.to_model}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* ── 2-Column Model Cards Grid (Touch-Optimized) ── */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <span className="font-mono text-xs font-semibold uppercase tracking-wider text-ink/60">
            // Priority Fallback Chain ({models.length} Models)
          </span>
          <span className="text-xs text-ink/55">
            Pool Left: {summary.aggregate_rpd_remaining} / {summary.aggregate_rpd_limit}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-4">
          {models.map((m, idx) => (
            <div
              key={m.model_name}
              style={getStaggerDelay(idx)}
              className={`animate-card-enter ${MOTION.touch.card.className} rounded-card p-4 shadow-card border flex flex-col justify-between gap-3 ${
                m.is_active_now ? 'bg-forest/5 border-forest/40' : 'bg-surface border-border'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-[10px] font-bold text-ink/50">#{m.priority_rank}</span>
                    <span className="font-heading font-bold text-sm text-ink truncate">{m.display_name}</span>
                  </div>
                  <div className="font-mono text-[10px] text-ink/55 truncate">{m.model_name}</div>
                </div>
                <span className={`pill text-[10px] shrink-0 ${getModelStatusBadgeClass(m.status)}`}>
                  {getModelStatusLabel(m)}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-2.5 py-2 border-y border-border/60">
                <div className="flex items-center gap-2">
                  <AIQuotaRing remainingPct={m.rpd_remaining_pct} size={34} strokeWidth={3.5} />
                  <div>
                    <div className="font-heading font-bold text-xs text-ink">
                      {formatPercentLeft(m.rpd_remaining_pct)} left
                    </div>
                    <div className="font-mono text-[10px] text-ink/60">
                      {m.rpd_used}/{m.rpd_limit} RPD
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <AIQuotaRing remainingPct={m.rpm_remaining_pct} size={34} strokeWidth={3.5} />
                  <div>
                    <div className="font-heading font-bold text-xs text-ink">
                      {formatPercentLeft(m.rpm_remaining_pct)} left
                    </div>
                    <div className="font-mono text-[10px] text-ink/60">
                      {m.rpm_used}/{m.rpm_limit} RPM
                      {m.rpm_used > 0 && m.rpm_reset_in_seconds > 0
                        ? ` (${m.rpm_reset_in_seconds}s)`
                        : ''}
                    </div>
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-between gap-2 text-[11px]">
                <div className="text-ink/65 truncate">
                  <span>{formatFeatureLabel(m.last_feature)}</span> •{' '}
                  <span className="font-mono">{formatRelativeTime(m.last_called_at)}</span>
                </div>
                <button
                  type="button"
                  onClick={() => onOpenCalibrate(m)}
                  className="min-h-[38px] px-3 py-1 rounded-pill border border-border bg-bg text-ink hover:border-forest/50 font-heading font-semibold text-xs inline-flex items-center gap-1 active:scale-95 transition-transform duration-100 cursor-pointer shrink-0"
                >
                  <SlidersHorizontal className="w-3.5 h-3.5 text-forest" />
                  <span>Calibrate</span>
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {snapshot.groq && (
        <div className="rounded-card border border-border bg-surface p-4 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <Zap className={`w-4 h-4 shrink-0 ${snapshot.groq.configured ? 'text-forest' : 'text-ink/50'}`} />
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-heading font-bold text-xs text-ink truncate">
                    Lane-2 Groq Pool (Auto-Rotation)
                  </span>
                  <span
                    className={`pill text-[9px] font-bold ${
                      snapshot.groq.configured
                        ? snapshot.groq.status === 'ACTIVE' || snapshot.groq.status === 'SWITCHED'
                          ? 'pill-forest'
                          : 'pill-ember'
                        : 'pill-muted'
                    }`}
                  >
                    {snapshot.groq.configured
                      ? `${snapshot.groq.active_model_display} • ${snapshot.groq.status}`
                      : 'Dual-Gemini Fallback'}
                  </span>
                </div>
                <div className="font-mono text-[10px] text-ink/60 truncate mt-0.5">
                  {snapshot.groq.configured
                    ? `${snapshot.groq.calls_today}/${snapshot.groq.rpd_limit} RPD (${formatPercentLeft(snapshot.groq.rpd_remaining_pct)} left) • ${formatCompactTokens(snapshot.groq.total_tokens_today)}/${formatCompactTokens(snapshot.groq.tpd_limit)} TPD`
                    : 'Set GROQ_API_KEY for 3-model Groq rotation'}
                </div>
              </div>
            </div>
            {snapshot.groq.configured && (
              <div className="flex items-center gap-2 shrink-0">
                <AIQuotaRing remainingPct={snapshot.groq.tpd_remaining_pct} size={32} strokeWidth={3} />
                <div className="text-right">
                  <div className="font-mono text-[11px] font-bold text-ink">
                    {formatPercentLeft(snapshot.groq.tpd_remaining_pct)} TPD
                  </div>
                  <div className="font-mono text-[9px] text-ink/55">
                    {snapshot.groq.rpd_remaining ?? snapshot.groq.rpd_limit} RPD left
                  </div>
                </div>
              </div>
            )}
          </div>

          {snapshot.groq.configured && snapshot.groq.last_switch && (
            <div className="rounded-sm bg-forest/5 border border-forest/20 px-3 py-1.5 text-[11px] text-ink/80 flex items-center gap-1.5">
              <ArrowRightLeft className="w-3.5 h-3.5 text-forest shrink-0" />
              <span className="truncate">
                Groq rotation: <span className="font-mono font-semibold">{snapshot.groq.last_switch.from_model}</span> →{' '}
                <span className="font-mono font-semibold text-forest">{snapshot.groq.last_switch.to_model}</span> ({snapshot.groq.last_switch.reason})
              </span>
            </div>
          )}

          {snapshot.groq.configured && snapshot.groq.models && snapshot.groq.models.length > 0 && (
            <div className="grid grid-cols-3 gap-2.5 pt-2 border-t border-border/60">
              {snapshot.groq.models.map((gm) => (
                <div
                  key={gm.model_name}
                  className={`rounded-card border p-2.5 space-y-1.5 ${
                    gm.is_active_now ? 'border-forest/40 bg-forest/5' : 'border-border bg-bg/40'
                  }`}
                >
                  <div className="flex items-start justify-between gap-1.5">
                    <div className="min-w-0">
                      <div className="font-heading font-bold text-[11px] text-ink truncate">
                        #{gm.priority_rank} {gm.display_name}
                      </div>
                      <div className="font-mono text-[9px] text-ink/55 truncate">{gm.model_name}</div>
                    </div>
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
                  <div className="flex items-center justify-between text-[10px] font-mono text-ink/70 pt-1 border-t border-border/50">
                    <span>{gm.rpd_used}/{gm.rpd_limit} RPD</span>
                    <span>{formatCompactTokens(gm.tpm_used)}/{formatCompactTokens(gm.tpm_limit)} 1m</span>
                    <span className="font-bold text-forest">{formatPercentLeft(gm.tpd_remaining_pct)}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="rounded-card border border-border bg-surface-muted/70 px-3.5 py-2.5 text-[11px] text-ink/70 flex items-start gap-2">
        <Info className="w-4 h-4 text-forest shrink-0 mt-0.5" />
        <span>{snapshot.tracking_note}</span>
      </div>
    </div>
  );
};
