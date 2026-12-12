import React, { useState, useEffect } from 'react';
import type { AIQuotaModelEntry, UpdateAIQuotaPayload } from '../../api/aiQuota';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { X, SlidersHorizontal, RotateCcw, Loader2, Check } from 'lucide-react';

interface AIQuotaCalibrateModalProps {
  model: AIQuotaModelEntry | null;
  isOpen: boolean;
  isSaving: boolean;
  onClose: () => void;
  onSave: (payload: UpdateAIQuotaPayload) => Promise<void>;
}

export const AIQuotaCalibrateModal: React.FC<AIQuotaCalibrateModalProps> = ({
  model,
  isOpen,
  isSaving,
  onClose,
  onSave,
}) => {
  const breakpoint = useBreakpoint();
  const [rpmLimit, setRpmLimit] = useState<string>('15');
  const [rpdLimit, setRpdLimit] = useState<string>('1000');
  const [baselineOffset, setBaselineOffset] = useState<string>('0');
  const [errorText, setErrorText] = useState<string | null>(null);

  useEffect(() => {
    if (model && isOpen) {
      setRpmLimit(String(model.rpm_limit));
      setRpdLimit(String(model.rpd_limit));
      setBaselineOffset(String(model.baseline_used_offset ?? 0));
      setErrorText(null);
    }
  }, [model, isOpen]);

  if (!isOpen || !model) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsedRpm = Number.parseInt(rpmLimit, 10);
    const parsedRpd = Number.parseInt(rpdLimit, 10);
    const parsedOffset = Number.parseInt(baselineOffset, 10);

    if (!Number.isFinite(parsedRpm) || parsedRpm < 1) {
      setErrorText('RPM limit must be at least 1.');
      return;
    }
    if (!Number.isFinite(parsedRpd) || parsedRpd < 1) {
      setErrorText('Daily limit (RPD) must be at least 1.');
      return;
    }
    if (!Number.isFinite(parsedOffset) || parsedOffset < 0) {
      setErrorText('External usage offset cannot be negative.');
      return;
    }

    setErrorText(null);
    await onSave({
      model_name: model.model_name,
      rpm_limit: parsedRpm,
      rpd_limit: parsedRpd,
      baseline_used_offset: parsedOffset,
    });
  };

  const handleResetToday = async () => {
    setErrorText(null);
    await onSave({
      action: 'reset_today',
      model_name: model.model_name,
    });
  };

  // Breakpoint-specific container geometry (Drawer on Desktop, Modal on Tablet, Full Sheet on Mobile)
  const wrapperClass =
    breakpoint === 'desktop'
      ? 'fixed inset-0 z-50 flex justify-end bg-ink/40'
      : breakpoint === 'tablet'
      ? 'fixed inset-0 z-50 flex items-center justify-center p-6 bg-ink/45'
      : 'fixed inset-0 z-50 flex flex-col justify-end bg-ink/50';

  const panelClass =
    breakpoint === 'desktop'
      ? 'w-full max-w-md bg-surface border-l border-border h-full flex flex-col justify-between shadow-float p-6 overflow-y-auto'
      : breakpoint === 'tablet'
      ? 'w-full max-w-lg bg-surface border border-border rounded-lg shadow-float p-6 space-y-5 max-h-[90vh] overflow-y-auto'
      : 'w-full bg-surface border-t border-border rounded-t-lg shadow-float p-5 space-y-4 max-h-[92vh] overflow-y-auto';

  return (
    <div className={wrapperClass} role="dialog" aria-modal="true" aria-labelledby="ai-calibrate-title">
      <div className={panelClass}>
        <div className="space-y-5">
          {/* Header */}
          <div className="flex items-start justify-between border-b border-border pb-3.5">
            <div className="space-y-1">
              <div className="inline-flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-forest font-semibold">
                <SlidersHorizontal className="w-3.5 h-3.5" />
                <span>Calibrate Quota &amp; Tier</span>
              </div>
              <h3 id="ai-calibrate-title" className="font-heading font-bold text-lg text-ink">
                {model.display_name}
              </h3>
              <p className="text-[11px] font-mono text-ink/60">{model.model_name}</p>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="p-2 rounded-card border border-border bg-bg text-ink/70 hover:text-ink active:scale-95 transition-transform duration-100 cursor-pointer"
              aria-label="Close calibration"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {errorText && (
            <div className="p-3 rounded-card bg-ember/10 border border-ember/30 text-xs text-ember font-medium">
              {errorText}
            </div>
          )}

          {/* Live Server Counter Snapshot */}
          <div className="p-3.5 rounded-card bg-bg border border-border grid grid-cols-2 gap-3 text-xs">
            <div>
              <span className="text-ink/55 block text-[11px]">Backend Calls Today</span>
              <span className="font-heading font-bold text-base text-ink">{model.tracked_calls_today}</span>
            </div>
            <div>
              <span className="text-ink/55 block text-[11px]">Rate-Limited (429/503)</span>
              <span className="font-heading font-bold text-base text-ember">{model.requests_rate_limited}</span>
            </div>
          </div>

          <form id="ai-calibrate-form" onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="cal-rpm" className="block text-xs font-heading font-semibold text-ink">
                Requests Per Minute (RPM Limit)
              </label>
              <input
                id="cal-rpm"
                type="number"
                min={1}
                value={rpmLimit}
                onChange={(e) => setRpmLimit(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-card border border-border bg-surface text-sm font-mono text-ink focus:outline-none focus:border-forest transition-colors duration-100"
              />
              <p className="text-[11px] text-ink/55">
                Free Tier default: 10–15 RPM depending on model.
              </p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="cal-rpd" className="block text-xs font-heading font-semibold text-ink">
                Requests Per Day (RPD Limit)
              </label>
              <input
                id="cal-rpd"
                type="number"
                min={1}
                value={rpdLimit}
                onChange={(e) => setRpdLimit(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-card border border-border bg-surface text-sm font-mono text-ink focus:outline-none focus:border-forest transition-colors duration-100"
              />
              <p className="text-[11px] text-ink/55">
                Free Tier default: 250–1,000 RPD (resets midnight Pacific Time).
              </p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="cal-offset" className="block text-xs font-heading font-semibold text-ink">
                External AI Studio Usage Offset (Calls Today)
              </label>
              <input
                id="cal-offset"
                type="number"
                min={0}
                value={baselineOffset}
                onChange={(e) => setBaselineOffset(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-card border border-border bg-surface text-sm font-mono text-ink focus:outline-none focus:border-forest transition-colors duration-100"
              />
              <p className="text-[11px] text-ink/55">
                Add calls made outside this server (e.g. AI Studio or GitHub Worker) so "% left" stays synced.
              </p>
            </div>
          </form>
        </div>

        {/* Footer Actions */}
        <div className="pt-4 mt-5 border-t border-border flex flex-wrap items-center justify-between gap-2.5">
          <button
            type="button"
            disabled={isSaving}
            onClick={handleResetToday}
            className="px-3.5 py-2 rounded-pill border border-border bg-bg text-ink/80 hover:text-ember hover:border-ember/40 text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-50"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Reset Today's Count</span>
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={isSaving}
              onClick={onClose}
              className="px-4 py-2 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold active:scale-95 transition-transform duration-100 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              form="ai-calibrate-form"
              disabled={isSaving}
              className="px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold hover:bg-forest/90 inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer disabled:opacity-60"
            >
              {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
              <span>Save Changes</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
