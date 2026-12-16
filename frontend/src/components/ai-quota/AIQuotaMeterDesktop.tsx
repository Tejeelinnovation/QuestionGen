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
  Cpu,
  Info,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
  Zap,
} from 'lucide-react';

interface AIQuotaMeterViewProps {
  snapshot: AIQuotaSnapshot;
  isRefreshing: boolean;
  isMutating: boolean;
  onRefresh: () => void;
  onResetCooldowns: () => void;
  onOpenCalibrate: (model: AIQuotaModelEntry) => void;
}

export const AIQuotaMeterDesktop: React.FC<AIQuotaMeterViewProps> = ({
  snapshot,
  isRefreshing,
  isMutating,
  onRefresh,
  onResetCooldowns,
  onOpenCalibrate,
}) => {
  const { summary, models, feature_breakdown, last_switch } = snapshot;
  const maxFeatureCalls = Math.max(1, ...feature_breakdown.map((f) => f.calls_today));

  return (
    <div className="space-y-6">
      {/* ── Top Control Header ── */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-forest font-semibold">
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-pill bg-forest/10 border border-forest/25 text-forest text-[10px] font-bold">
              <span className="w-1.5 h-1.5 rounded-full bg-forest animate-pulse" />
              LIVE
            </span>
            <Activity className="w-3.5 h-3.5" />
            <span>Gemini API Quota &amp; Fallback Telemetry</span>
            <span className="pill pill-muted text-[10px] py-0.5 px-2">
              Quota Date (PT): {snapshot.quota_date_pt}
            </span>
          </div>
          <h2 className="font-heading font-bold text-2xl text-ink tracking-tight">
            AI Model Usage &amp; Remaining Capacity
          </h2>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            type="button"
            id="ai-quota-reset-cooldowns-btn"
            disabled={isMutating}
            onClick={onResetCooldowns}
            className="px-3.5 py-2 rounded-pill border border-border bg-surface text-ink hover:border-ember/50 hover:text-ember text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-50"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Clear Cooldowns</span>
          </button>
          <button
            type="button"
            id="ai-quota-refresh-btn"
            disabled={isRefreshing}
            onClick={onRefresh}
            className="px-4 py-2 rounded-pill bg-forest text-white hover:bg-forest/90 text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
            <span>{isRefreshing ? 'Refreshing...' : 'Refresh Telemetry'}</span>
          </button>
        </div>
      </div>

      {/* ── Asymmetric 12-Col Bento Overview ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
        {/* Left 5 Cols: Primary Active Model Hero Card (Flat Forest Color Blocking) */}
        <div
          style={getStaggerDelay(0)}
          className={`lg:col-span-5 animate-card-enter ${MOTION.hoverLift.className} bg-forest text-white rounded-card p-6 shadow-card flex flex-col justify-between gap-5`}
        >
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="pill pill-lime text-[10px] uppercase tracking-wider font-bold">
                {snapshot.configured ? 'Active Model Now' : 'API Key Missing'}
              </span>
              <span className="font-mono text-xs text-white/75 flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-lime" />
                PT Reset: {formatResetCountdown(snapshot.daily_reset_in_seconds)}
              </span>
            </div>

            <div>
              <h3 className="font-heading font-bold text-2xl text-white leading-tight">
                {snapshot.active_model_display}
              </h3>
              <p className="font-mono text-xs text-white/70 mt-0.5">
                {snapshot.active_model} • Primary configured: {snapshot.configured_primary_model}
              </p>
            </div>
          </div>

          {/* Dual Screenshot-Inspired Quota Rings */}
          <div className="grid grid-cols-2 gap-3 pt-2 border-t border-white/15">
            <div className="bg-ink/20 rounded-card p-3.5 flex items-center justify-between gap-2">
              <div>
                <div className="text-[11px] text-white/75 font-medium">Daily Limit (RPD)</div>
                <div className="font-heading font-bold text-xl text-white mt-0.5">
                  {formatPercentLeft(summary.active_rpd_remaining_pct)} left
                </div>
                <div className="font-mono text-[10px] text-white/65 mt-0.5">
                  {summary.active_rpd_remaining} / {summary.active_rpd_limit} • Resets in{' '}
                  {formatResetCountdown(snapshot.daily_reset_in_seconds)}
                </div>
              </div>
              <AIQuotaRing remainingPct={summary.active_rpd_remaining_pct} size={42} strokeWidth={4} onDark />
            </div>

            <div className="bg-ink/20 rounded-card p-3.5 flex items-center justify-between gap-2">
              <div>
                <div className="text-[11px] text-white/75 font-medium">1-Min Window (RPM)</div>
                <div className="font-heading font-bold text-xl text-lime mt-0.5">
                  {formatPercentLeft(summary.active_rpm_remaining_pct)} left
                </div>
                <div className="font-mono text-[10px] text-white/65 mt-0.5">
                  {summary.active_rpm_used} / {summary.active_rpm_limit} reqs •{' '}
                  {summary.active_rpm_reset_in_seconds > 0
                    ? `Resets in ${summary.active_rpm_reset_in_seconds}s`
                    : 'Window clear'}
                </div>
              </div>
              <AIQuotaRing remainingPct={summary.active_rpm_remaining_pct} size={42} strokeWidth={4} onDark />
            </div>
          </div>

          {/* Last Auto-Switch Banner */}
          {last_switch ? (
            <div className="rounded-card bg-ember/25 border border-ember/40 px-3.5 py-2.5 text-xs flex items-start gap-2">
              <ArrowRightLeft className="w-4 h-4 text-lime shrink-0 mt-0.5" />
              <div className="space-y-0.5">
                <div className="font-heading font-semibold text-white">
                  Auto-Switched: {last_switch.from_model} → {last_switch.to_model}
                </div>
                <div className="text-[11px] text-white/80">
                  {last_switch.reason} • {formatRelativeTime(last_switch.timestamp)}
                </div>
              </div>
            </div>
          ) : (
            <div className="rounded-card bg-white/10 px-3.5 py-2 text-[11px] text-white/80 flex items-center gap-2">
              <Zap className="w-3.5 h-3.5 text-lime shrink-0" />
              <span>Running on primary priority chain with zero fallback switches this session.</span>
            </div>
          )}
        </div>

        {/* Right 7 Cols: Counters + Feature Usage Split */}
        <div className="lg:col-span-7 flex flex-col gap-4 justify-between">
          {/* 3 Asymmetric Summary Cards */}
          <div className="grid grid-cols-3 gap-4">
            <div
              style={getStaggerDelay(1)}
              className={`animate-card-enter ${MOTION.hoverLift.className} bg-surface border border-border rounded-card p-4 shadow-card flex flex-col justify-between`}
            >
              <span className="text-[11px] font-mono uppercase tracking-wider text-ink/55">
                Calls Today
              </span>
              <div className="font-heading font-bold text-3xl text-ink mt-2">
                {summary.total_calls_today}
              </div>
              <span className="text-[11px] text-forest font-medium mt-1">
                {summary.total_succeeded_today} succeeded
              </span>
            </div>

            <div
              style={getStaggerDelay(2)}
              className={`animate-card-enter ${MOTION.hoverLift.className} bg-surface border border-border rounded-card p-4 shadow-card flex flex-col justify-between`}
            >
              <span className="text-[11px] font-mono uppercase tracking-wider text-ink/55">
                Rate Limits (429/503)
              </span>
              <div
                className={`font-heading font-bold text-3xl mt-2 ${
                  summary.total_rate_limited_today > 0 ? 'text-ember' : 'text-ink'
                }`}
              >
                {summary.total_rate_limited_today}
              </div>
              <span className="text-[11px] text-ink/60 mt-1">
                Auto-rotates across {models.length} models
              </span>
            </div>

            <div
              style={getStaggerDelay(3)}
              className={`animate-card-enter ${MOTION.hoverLift.className} bg-surface border border-border rounded-card p-4 shadow-card flex flex-col justify-between`}
            >
              <span className="text-[11px] font-mono uppercase tracking-wider text-ink/55">
                Tokens Today
              </span>
              <div className="font-heading font-bold text-3xl text-ink mt-2">
                {formatCompactTokens(summary.total_tokens_today)}
              </div>
              <span className="text-[11px] text-ink/60 mt-1">
                Last: {formatFeatureLabel(summary.last_feature)} ({formatRelativeTime(summary.last_call_at)})
              </span>
            </div>
          </div>

          {/* Usage by System Feature Breakdown */}
          <div
            style={getStaggerDelay(4)}
            className="animate-card-enter bg-surface border border-border rounded-lg p-5 shadow-card space-y-3 flex-1 flex flex-col justify-center"
          >
            <div className="flex items-center justify-between border-b border-border/70 pb-2.5">
              <div className="flex items-center gap-2">
                <Cpu className="w-4 h-4 text-forest" />
                <h3 className="font-heading font-bold text-sm text-ink">
                  Requests by Feature (Today PT)
                </h3>
              </div>
              <span className="font-mono text-[11px] text-ink/55">
                Aggregate Pool Left: {summary.aggregate_rpd_remaining} / {summary.aggregate_rpd_limit} reqs (
                {formatPercentLeft(summary.aggregate_remaining_pct)})
              </span>
            </div>

            <div className="grid grid-cols-2 gap-x-6 gap-y-3 pt-1">
              {feature_breakdown.map((feat) => {
                const widthPct = feat.calls_today > 0 ? Math.max(8, Math.round((feat.calls_today / maxFeatureCalls) * 100)) : 0;
                return (
                  <div key={feat.key} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-ink">{feat.label}</span>
                      <span className="font-mono font-semibold text-ink/75">{feat.calls_today} calls</span>
                    </div>
                    <div className="h-2 w-full rounded-pill bg-surface-muted overflow-hidden">
                      <div
                        className="h-full rounded-pill bg-forest transition-all duration-300"
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* ── Fallback Priority Chain Table ── */}
      <div className="bg-surface border border-border rounded-lg p-6 shadow-card space-y-4">
        <div className="flex items-center justify-between border-b border-border pb-3">
          <div>
            <h3 className="font-heading font-bold text-lg text-ink">
              Fallback Priority Chain &amp; Per-Model Quotas
            </h3>
            <p className="text-xs text-ink/60 mt-0.5">
              Ordered by failover priority. Click Calibrate on any model to adjust Free/Paid limits or sync external usage.
            </p>
          </div>
          <span className="pill pill-muted text-[11px]">
            {models.length} Configured Models
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="border-b border-border text-ink/60 font-mono uppercase tracking-wider">
                <th className="py-3 px-3">Order &amp; Model</th>
                <th className="py-3 px-3">Status</th>
                <th className="py-3 px-3">1-Min RPM</th>
                <th className="py-3 px-3">Daily RPD Remaining</th>
                <th className="py-3 px-3">Tokens Today</th>
                <th className="py-3 px-3">Last Activity</th>
                <th className="py-3 px-3 text-right">Calibrate</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {models.map((m) => (
                <tr
                  key={m.model_name}
                  className={`hover:bg-bg/60 transition-colors ${m.is_active_now ? 'bg-forest/5' : ''}`}
                >
                  <td className="py-3.5 px-3">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] font-bold text-ink/50 w-5">
                        #{m.priority_rank}
                      </span>
                      <div>
                        <div className="font-heading font-semibold text-sm text-ink flex items-center gap-2">
                          <span>{m.display_name}</span>
                          {m.is_primary_configured && (
                            <span className="px-1.5 py-0.5 rounded-sm bg-forest/10 text-forest font-mono text-[10px] font-semibold">
                              Primary
                            </span>
                          )}
                        </div>
                        <div className="font-mono text-[11px] text-ink/55">{m.model_name}</div>
                      </div>
                    </div>
                  </td>
                  <td className="py-3.5 px-3">
                    <span className={`pill text-[10px] ${getModelStatusBadgeClass(m.status)}`}>
                      {getModelStatusLabel(m)}
                    </span>
                  </td>
                  <td className="py-3.5 px-3">
                    <div className="flex items-center gap-2.5">
                      <AIQuotaRing remainingPct={m.rpm_remaining_pct} size={30} strokeWidth={3} />
                      <div>
                        <div className="font-heading font-bold text-ink">
                          {formatPercentLeft(m.rpm_remaining_pct)} left
                        </div>
                        <div className="font-mono text-[10px] text-ink/60">
                          {m.rpm_used}/{m.rpm_limit} rpm
                          {m.rpm_used > 0 && m.rpm_reset_in_seconds > 0
                            ? ` • ${m.rpm_reset_in_seconds}s`
                            : ''}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td className="py-3.5 px-3">
                    <div className="flex items-center gap-2.5">
                      <AIQuotaRing remainingPct={m.rpd_remaining_pct} size={30} strokeWidth={3} />
                      <div className="min-w-[115px]">
                        <div className="font-heading font-bold text-ink">
                          {formatPercentLeft(m.rpd_remaining_pct)} left ({m.rpd_remaining})
                        </div>
                        <div className="font-mono text-[10px] text-ink/60">
                          {m.rpd_used} / {m.rpd_limit} used
                          {m.baseline_used_offset > 0 ? ` (+${m.baseline_used_offset} ext)` : ''}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td className="py-3.5 px-3 font-mono text-ink/80">
                    {formatCompactTokens(m.total_tokens)}
                  </td>
                  <td className="py-3.5 px-3">
                    <div className="text-ink/80 font-medium">{formatFeatureLabel(m.last_feature)}</div>
                    <div className="text-[10px] font-mono text-ink/50">
                      {formatRelativeTime(m.last_called_at)}
                    </div>
                    {m.last_error && (
                      <div className="text-[10px] text-ember truncate max-w-[180px]" title={m.last_error}>
                        {m.last_error}
                      </div>
                    )}
                  </td>
                  <td className="py-3.5 px-3 text-right">
                    <button
                      type="button"
                      id={`calibrate-model-${m.model_name}`}
                      onClick={() => onOpenCalibrate(m)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-pill border border-border bg-surface text-ink hover:bg-forest hover:text-white active:scale-95 transition-transform duration-100 font-heading font-semibold text-[11px] cursor-pointer"
                    >
                      <SlidersHorizontal className="w-3 h-3" />
                      <span>Calibrate</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* ── Lane-2 Paraphrase Accelerator (3-Model Groq Pool + Dual-Gemini Fallback) ── */}
      {snapshot.groq && (
        <div className="rounded-card border border-border bg-surface p-5 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3 min-w-0">
              <div
                className={`w-10 h-10 rounded-lg flex items-center justify-center shrink-0 ${
                  snapshot.groq.configured ? 'bg-forest/10 text-forest' : 'bg-surface-muted text-ink/60'
                }`}
              >
                <Zap className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-heading font-bold text-sm text-ink">
                    Lane-2 Set Paraphrasing Pool (Groq Auto-Rotation)
                  </span>
                  <span
                    className={`pill text-[10px] font-bold ${
                      snapshot.groq.configured
                        ? snapshot.groq.status === 'ACTIVE' || snapshot.groq.status === 'SWITCHED'
                          ? 'pill-forest'
                          : 'pill-ember'
                        : 'pill-muted'
                    }`}
                  >
                    {snapshot.groq.configured
                      ? `${snapshot.groq.active_model_display} • ${snapshot.groq.status}`
                      : 'Dual-Gemini Fallback (No GROQ_API_KEY)'}
                  </span>
                </div>
                <div className="text-xs text-ink/65 font-mono mt-0.5 truncate">
                  {snapshot.groq.configured
                    ? `Combined Pool: ${snapshot.groq.calls_today}/${snapshot.groq.rpd_limit} RPD (${formatPercentLeft(snapshot.groq.rpd_remaining_pct)} left) • ${formatCompactTokens(snapshot.groq.total_tokens_today)} / ${formatCompactTokens(snapshot.groq.tpd_limit)} TPD (${formatPercentLeft(snapshot.groq.tpd_remaining_pct)} left)`
                    : 'Add GROQ_API_KEY in Render env for 3-model parallel paraphrasing (600K TPD pool); spills automatically to Dual-Gemini.'}
                </div>
              </div>
            </div>

            {snapshot.groq.configured && (
              <div className="flex items-center gap-3 shrink-0">
                <AIQuotaRing remainingPct={snapshot.groq.tpd_remaining_pct} size={38} strokeWidth={3.5} />
                <div className="text-right">
                  <div className="font-heading font-bold text-xs text-ink">
                    {formatPercentLeft(snapshot.groq.tpd_remaining_pct)} Pool TPD left
                  </div>
                  <div className="font-mono text-[10px] text-ink/55">
                    {snapshot.groq.rpd_remaining ?? snapshot.groq.rpd_limit} RPD remaining
                  </div>
                </div>
              </div>
            )}
          </div>

          {snapshot.groq.configured && snapshot.groq.last_switch && (
            <div className="rounded-sm bg-forest/5 border border-forest/20 px-3 py-2 text-xs text-ink/80 flex items-center gap-2">
              <ArrowRightLeft className="w-3.5 h-3.5 text-forest shrink-0" />
              <span className="truncate">
                Groq rotation: <span className="font-mono font-semibold">{snapshot.groq.last_switch.from_model}</span> →{' '}
                <span className="font-mono font-semibold text-forest">{snapshot.groq.last_switch.to_model}</span> ({snapshot.groq.last_switch.reason})
              </span>
            </div>
          )}

          {snapshot.groq.models && snapshot.groq.models.length > 0 && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
              {snapshot.groq.models.map((gm) => (
                <div
                  key={gm.model_name}
                  className={`rounded-card border p-3.5 space-y-2 ${
                    gm.is_active_now ? 'border-forest/40 bg-forest/5' : 'border-border bg-bg/50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-heading font-bold text-xs text-ink truncate">
                        #{gm.priority_rank} {gm.display_name}
                      </div>
                      <div className="font-mono text-[10px] text-ink/55 truncate">{gm.model_name}</div>
                    </div>
                    <span
                      className={`pill text-[9px] shrink-0 ${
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

                  <div className="flex items-center justify-between text-[11px] font-mono text-ink/75 pt-1 border-t border-border/50">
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

      {/* ── Honest Scope Footer Note ── */}
      <div className="rounded-card border border-border bg-surface-muted/70 px-4 py-3 text-xs text-ink/75 flex items-start gap-2.5">
        <Info className="w-4 h-4 text-forest shrink-0 mt-0.5" />
        <span>{snapshot.tracking_note}</span>
      </div>
    </div>
  );
};
