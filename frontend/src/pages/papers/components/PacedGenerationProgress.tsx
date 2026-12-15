import React, { useEffect, useState } from 'react';
import type { AsyncGenerationJob } from '../../../api/papers';
import { useBreakpoint } from '../../../hooks/useBreakpoint';
import { AlertCircle, Clock, FileText, Layers, Loader2, RefreshCw, Sparkles, X } from 'lucide-react';

interface PacedGenerationProgressProps {
  job: AsyncGenerationJob;
  sourceMode?: string;
  onRetry: () => void;
  onDismissError?: () => void;
  onCancel?: () => void;
  isCancelling?: boolean;
}

export const PacedGenerationProgress: React.FC<PacedGenerationProgressProps> = ({
  job,
  sourceMode,
  onRetry,
  onDismissError,
  onCancel,
  isCancelling = false,
}) => {
  const breakpoint = useBreakpoint();
  const isTiered = job.mode === 'tiered';
  const effectiveSource = job.source_mode || sourceMode || (job.total_pages > 0 ? 'pdf' : 'syllabus');
  const isPdf = effectiveSource === 'pdf';

  const totalUnits = Math.max(1, job.total_chunks || 1);
  const completedUnits = Math.min(totalUnits, Math.max(0, job.completed_chunks || 0));
  const rawPct =
    job.status === 'COMPLETED'
      ? 100
      : completedUnits === 0
        ? 0
        : Math.min(99, Math.round((completedUnits / totalUnits) * 100));

  const [displayEta, setDisplayEta] = useState<number>(job.eta_seconds || 0);

  useEffect(() => {
    setDisplayEta(Math.max(0, job.eta_seconds || 0));
  }, [job.eta_seconds, job.completed_chunks, job.status]);

  useEffect(() => {
    if (job.status !== 'QUEUED' && job.status !== 'RUNNING') return;
    const timer = window.setInterval(() => {
      setDisplayEta((prev) => (prev > 1 ? prev - 1 : prev));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [job.status]);

  const formatEta = (sec: number) => {
    if (completedUnits === 0 && !sec) return 'Calibrating...';
    if (sec <= 0) return 'Finalizing...';
    if (sec < 60) return `~${sec}s left`;
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `~${m}m ${s}s left`;
  };

  const headingTitle = isTiered
    ? isPdf
      ? 'Multi-Tier PDF Paper & Set Generation'
      : 'Multi-Tier Syllabus Paper & Set Generation'
    : 'Paced Large-PDF Paper Generation';

  const metricOneLabel = isTiered ? 'Active Tier & Set' : 'Active Pages';
  const metricTwoLabel = isTiered ? 'Sets Created' : 'Questions Drafted';
  const metricTwoUnit = isTiered
    ? `${job.questions_drafted} set${job.questions_drafted === 1 ? '' : 's'}`
    : `${job.questions_drafted} questions`;
  const metricThreeSub = isTiered
    ? isPdf
      ? 'Live elapsed speed (0 PDF re-scans)'
      : 'Live elapsed speed (Question Bank + AI)'
    : 'Paced to protect Gemini RPM';
  const footerNote = isTiered
    ? isPdf
      ? 'Generating calibrated question sets from your scanned PDF chunks and paraphrasing each tier safely. You can cancel anytime without losing your uploaded PDF.'
      : 'Pulling calibrated questions from your Curriculum Question Bank and building distinct paraphrased sets per tier. Cancel anytime to adjust your rubric.'
    : 'This intentionally paces Gemini calls across all PDF sections so no pages are skipped and your API quota stays healthy. Cancel anytime without losing your uploaded PDF.';

  if (job.status === 'FAILED') {
    return (
      <div className="rounded-card border border-ember/40 bg-ember/10 p-4 space-y-3">
        <div className="flex items-start gap-2.5 text-ember">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <div className="space-y-1 text-xs">
            <div className="font-heading font-bold text-sm text-ink">
              {isTiered ? 'Multi-Tier Generation Interrupted' : 'Paced PDF Generation Interrupted'}
            </div>
            <p className="text-ink/80">{job.error_message || 'An unexpected error interrupted generation.'}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRetry}
            className="px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Retry Generation</span>
          </button>
          {onDismissError && (
            <button
              type="button"
              onClick={onDismissError}
              className="px-3.5 py-2 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold active:scale-95 transition-transform duration-100 cursor-pointer"
            >
              Adjust Rubric
            </button>
          )}
        </div>
      </div>
    );
  }

  const renderCancelBtn = (darkBg: boolean) =>
    onCancel ? (
      <button
        type="button"
        disabled={isCancelling}
        onClick={onCancel}
        className={`px-3 py-1 rounded-pill text-[11px] font-heading font-semibold inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-60 shrink-0 ${
          darkBg
            ? 'border border-white/25 bg-white/15 text-white hover:bg-ember hover:border-ember'
            : 'border border-border bg-bg text-ink/80 hover:bg-ember hover:text-white hover:border-ember'
        }`}
      >
        <X className="w-3 h-3" />
        <span>{isCancelling ? 'Stopping...' : 'Cancel'}</span>
      </button>
    ) : null;

  // Mobile layout: ultra-compact single-column card with live bar
  if (breakpoint === 'mobile') {
    return (
      <div className="p-3.5 rounded-card bg-forest text-white shadow-card space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Loader2 className="w-4 h-4 text-lime animate-spin shrink-0" />
            <span className="font-heading font-bold text-xs truncate">
              {isTiered ? `Tiered Sets (${rawPct}%)` : `AI Generation (${rawPct}%)`}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="font-mono text-[10px] text-lime">
              {completedUnits}/{totalUnits} steps
            </span>
            {renderCancelBtn(true)}
          </div>
        </div>

        <div className="h-2 w-full rounded-pill bg-ink/30 overflow-hidden">
          <div
            className="h-full rounded-pill bg-lime transition-all duration-300"
            style={{ width: `${rawPct}%` }}
          />
        </div>

        <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-white/80">
          <span className="truncate">
            {job.current_stage || (isTiered ? 'Building tier sets...' : 'Processing PDF chunks...')}
          </span>
          <span className="shrink-0">{formatEta(displayEta)}</span>
        </div>
      </div>
    );
  }

  // Tablet layout: 2-column compact progress card
  if (breakpoint === 'tablet') {
    return (
      <div className="rounded-lg border border-forest/30 bg-surface p-5 shadow-card space-y-4">
        <div className="flex items-center justify-between gap-3 border-b border-border pb-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-card bg-forest text-white flex items-center justify-center shrink-0">
              <Loader2 className="w-4 h-4 text-lime animate-spin" />
            </div>
            <div className="min-w-0">
              <h4 className="font-heading font-bold text-sm text-ink truncate">
                {headingTitle}
              </h4>
              <p className="text-[11px] font-mono text-ink/60 truncate">
                {job.current_stage || 'Preparing question batches...'}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="pill pill-forest text-xs font-bold">{rawPct}%</span>
            {renderCancelBtn(false)}
          </div>
        </div>

        <div className="h-2.5 w-full rounded-pill bg-surface-muted overflow-hidden">
          <div
            className="h-full rounded-pill bg-forest transition-all duration-300"
            style={{ width: `${rawPct}%` }}
          />
        </div>

        <div className="grid grid-cols-2 gap-3 text-xs">
          <div className="p-2.5 rounded-card bg-bg border border-border flex items-center justify-between gap-2">
            <span className="text-ink/60 shrink-0">{metricOneLabel}</span>
            <span className="font-mono font-bold text-ink truncate">
              {completedUnits}/{totalUnits} {job.current_page_range ? `(${job.current_page_range})` : ''}
            </span>
          </div>
          <div className="p-2.5 rounded-card bg-bg border border-border flex items-center justify-between gap-2">
            <span className="text-ink/60 shrink-0">{metricTwoLabel} &amp; ETA</span>
            <span className="font-mono font-bold text-forest shrink-0">
              {metricTwoUnit} • {formatEta(displayEta)}
            </span>
          </div>
        </div>
      </div>
    );
  }

  // Desktop layout: Rich forest header strip + 3-column metrics
  return (
    <div className="rounded-lg border border-border bg-surface shadow-card overflow-hidden">
      <div className="bg-forest text-white px-5 py-3.5 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <Loader2 className="w-4 h-4 text-lime animate-spin shrink-0" />
          <div className="min-w-0">
            <div className="font-heading font-bold text-sm text-white flex items-center gap-2 flex-wrap">
              <span>{headingTitle}</span>
              {isPdf && job.total_pages > 0 ? (
                <span className="pill pill-lime text-[10px] py-0 px-2 font-bold">
                  {job.total_pages} Pages
                </span>
              ) : (
                <span className="pill pill-lime text-[10px] py-0 px-2 font-bold">
                  Curriculum Syllabus
                </span>
              )}
            </div>
            <p className="font-mono text-[11px] text-white/75 truncate">
              {job.current_stage || 'Preparing question batches...'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <div className="font-heading font-bold text-xl text-lime">{rawPct}%</div>
          {renderCancelBtn(true)}
        </div>
      </div>

      <div className="p-5 space-y-4">
        <div className="h-2.5 w-full rounded-pill bg-surface-muted overflow-hidden">
          <div
            className="h-full rounded-pill bg-forest transition-all duration-300"
            style={{ width: `${rawPct}%` }}
          />
        </div>

        <div className="grid grid-cols-3 gap-4">
          <div className="p-3 rounded-card bg-bg border border-border space-y-0.5">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              {isTiered ? (
                <Layers className="w-3 h-3 text-forest" />
              ) : (
                <FileText className="w-3 h-3 text-forest" />
              )}
              <span>{metricOneLabel}</span>
            </div>
            <div className="font-heading font-bold text-sm text-ink truncate">
              {job.current_page_range || (isTiered ? 'Preparing tiers...' : 'Full Document')}
            </div>
            <div className="font-mono text-[10px] text-ink/60">
              Step {Math.min(totalUnits, completedUnits + (rawPct < 100 ? 1 : 0))} of {totalUnits}
            </div>
          </div>

          <div className="p-3 rounded-card bg-bg border border-border space-y-0.5">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <Sparkles className="w-3 h-3 text-forest" />
              <span>{metricTwoLabel}</span>
            </div>
            <div className="font-heading font-bold text-sm text-forest">
              {metricTwoUnit}
            </div>
            <div className="font-mono text-[10px] text-ink/60">
              {isTiered ? 'Tier-calibrated & unique' : 'Auto-deduplicated'}
            </div>
          </div>

          <div className="p-3 rounded-card bg-bg border border-border space-y-0.5">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <Clock className="w-3 h-3 text-ember" />
              <span>Estimated Remaining</span>
            </div>
            <div className="font-heading font-bold text-sm text-ink">
              {formatEta(displayEta)}
            </div>
            <div className="font-mono text-[10px] text-ink/60">{metricThreeSub}</div>
          </div>
        </div>

        <p className="text-[11px] text-ink/65">{footerNote}</p>
      </div>
    </div>
  );
};
