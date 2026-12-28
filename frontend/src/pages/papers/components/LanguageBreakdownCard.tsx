import React from 'react';
import { Globe, AlertTriangle } from 'lucide-react';
import type { LanguageReport } from '../../../types';

interface LanguageBreakdownCardProps {
  report?: LanguageReport | null;
  compact?: boolean;
}

const SEGMENT_COLORS = [
  'bg-forest',
  'bg-indigo-600',
  'bg-ember',
  'bg-grape',
  'bg-amber-500',
];

const DOT_COLORS = [
  'bg-forest',
  'bg-indigo-600',
  'bg-ember',
  'bg-grape',
  'bg-amber-500',
];

export const LanguageBreakdownCard: React.FC<LanguageBreakdownCardProps> = ({
  report,
  compact = false,
}) => {
  if (!report || !Array.isArray(report.breakdown) || report.breakdown.length === 0) {
    return null;
  }

  const hasAmbiguity = Array.isArray(report.ambiguous_groups) && report.ambiguous_groups.length > 0;

  return (
    <div
      className={`rounded-card border border-border bg-bg/60 ${
        compact ? 'p-3 space-y-2' : 'p-3.5 space-y-2.5'
      }`}
    >
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="inline-flex items-center gap-1.5 text-xs font-heading font-semibold text-ink">
          <Globe className="w-3.5 h-3.5 text-forest shrink-0" />
          <span>Detected Language Content</span>
        </div>
        <span className="text-[10px] font-mono text-ink/55 uppercase tracking-wider">
          Default: {report.breakdown[0]?.label || 'English'}
        </span>
      </div>

      {/* Stacked percentage bar */}
      <div className="w-full h-2 rounded-pill overflow-hidden bg-surface border border-border/60 flex">
        {report.breakdown.map((item, idx) => (
          <div
            key={`${item.code}-${idx}`}
            className={`${SEGMENT_COLORS[idx % SEGMENT_COLORS.length]} h-full transition-all`}
            style={{ width: `${Math.max(item.percent, 2)}%` }}
            title={`${item.label}: ${item.percent}%`}
          />
        ))}
      </div>

      {/* Percentage chips */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        {report.breakdown.map((item, idx) => (
          <div
            key={`${item.code}-chip-${idx}`}
            className="inline-flex items-center gap-1.5 text-[11px] font-body text-ink"
          >
            <span
              className={`w-2 h-2 rounded-full shrink-0 ${DOT_COLORS[idx % DOT_COLORS.length]}`}
            />
            <span className="font-semibold">{item.label}</span>
            {item.native_label && item.native_label !== item.label && (
              <span className="text-ink/50 text-[10px]">({item.native_label})</span>
            )}
            <span className="font-mono font-bold text-ink/80">{item.percent}%</span>
          </div>
        ))}
      </div>

      {hasAmbiguity && (
        <div className="flex items-start gap-1.5 rounded-card border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-800">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{report.ambiguous_groups[0].reason} You can pick the exact language in Stage 02.</span>
        </div>
      )}
    </div>
  );
};
