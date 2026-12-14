import React from 'react';
import type { AsyncGenerationJob } from '../../../api/papers';
import { useBreakpoint } from '../../../hooks/useBreakpoint';
import { AlertCircle, Clock, FileText, Loader2, RefreshCw, Sparkles } from 'lucide-react';

interface PacedGenerationProgressProps {
  job: AsyncGenerationJob;
  onRetry: () => void;
  onDismissError?: () => void;
}

export const PacedGenerationProgress: React.FC<PacedGenerationProgressProps> = ({
  job,
  onRetry,
  onDismissError,
}) => {
  const breakpoint = useBreakpoint();
  const totalChunks = Math.max(1, job.total_chunks || 1);
  const completedChunks = Math.min(totalChunks, Math.max(0, job.completed_chunks || 0));
  const rawPct =
    job.status === 'COMPLETED'
      ? 100
      : Math.min(96, Math.round((completedChunks / totalChunks) * 100));

  if (job.status === 'FAILED') {
    return (
      <div className="rounded-card border border-ember/40 bg-ember/10 p-4 space-y-3">
        <div className="flex items-start gap-2.5 text-ember">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <div className="space-y-1 text-xs">
            <div className="font-heading font-bold text-sm text-ink">
              Paced PDF Generation Interrupted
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

  // Mobile layout: ultra-compact single-column card with live bar
  if (breakpoint === 'mobile') {
    return (
      <div className="p-3.5 rounded-card bg-forest text-white shadow-card space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Loader2 className="w-4 h-4 text-lime animate-spin shrink-0" />
            <span className="font-heading font-bold text-xs truncate">
              Paced AI Generation ({rawPct}%)
            </span>
          </div>
          <span className="font-mono text-[10px] text-lime shrink-0">
            {completedChunks}/{totalChunks} batches
          </span>
        </div>

        <div className="h-2 w-full rounded-pill bg-ink/30 overflow-hidden">
          <div
            className="h-full rounded-pill bg-lime transition-all duration-300"
            style={{ width: `${Math.max(8, rawPct)}%` }}
          />
        </div>

        <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-white/80">
          <span className="truncate">{job.current_stage || 'Processing PDF chunks...'}</span>
          <span className="shrink-0">~{job.eta_seconds}s left</span>
        </div>
      </div>
    );
  }

  // Tablet layout: 2-column compact progress card
  if (breakpoint === 'tablet') {
    return (
      <div className="rounded-lg border border-forest/30 bg-surface p-5 shadow-card space-y-4">
        <div className="flex items-center justify-between gap-3 border-b border-border pb-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-card bg-forest text-white flex items-center justify-center shrink-0">
              <Loader2 className="w-4 h-4 text-lime animate-spin" />
            </div>
            <div>
              <h4 className="font-heading font-bold text-sm text-ink">
                Paced Multi-Page PDF Generation Running
              </h4>
              <p className="text-[11px] font-mono text-ink/60">
                {job.current_stage || 'Reading document chunks safely...'}
              </p>
            </div>
          </div>
          <span className="pill pill-forest text-xs font-bold">{rawPct}%</span>
        </div>

        <div className="h-2.5 w-full rounded-pill bg-surface-muted overflow-hidden">
          <div
            className="h-full rounded-pill bg-forest transition-all duration-300"
            style={{ width: `${Math.max(6, rawPct)}%` }}
          />
        </div>

        <div className="grid grid-cols-2 gap-3 text-xs">
          <div className="p-2.5 rounded-card bg-bg border border-border flex items-center justify-between">
            <span className="text-ink/60">Batch / Section</span>
            <span className="font-mono font-bold text-ink">
              {completedChunks}/{totalChunks} {job.current_page_range ? `(${job.current_page_range})` : ''}
            </span>
          </div>
          <div className="p-2.5 rounded-card bg-bg border border-border flex items-center justify-between">
            <span className="text-ink/60">Drafted &amp; ETA</span>
            <span className="font-mono font-bold text-forest">
              {job.questions_drafted} Qs • ~{job.eta_seconds}s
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
            <div className="font-heading font-bold text-sm text-white flex items-center gap-2">
              <span>Paced Large-PDF Paper Generation</span>
              {job.total_pages > 0 && (
                <span className="pill pill-lime text-[10px] py-0 px-2 font-bold">
                  {job.total_pages} Pages
                </span>
              )}
            </div>
            <p className="font-mono text-[11px] text-white/75 truncate">
              {job.current_stage || 'Preparing PDF page chunks...'}
            </p>
          </div>
        </div>

        <div className="font-heading font-bold text-xl text-lime shrink-0">{rawPct}%</div>
      </div>

      <div className="p-5 space-y-4">
        <div className="h-2.5 w-full rounded-pill bg-surface-muted overflow-hidden">
          <div
            className="h-full rounded-pill bg-forest transition-all duration-300"
            style={{ width: `${Math.max(5, rawPct)}%` }}
          />
        </div>

        <div className="grid grid-cols-3 gap-4">
          <div className="p-3 rounded-card bg-bg border border-border space-y-0.5">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <FileText className="w-3 h-3 text-forest" />
              <span>Active Pages</span>
            </div>
            <div className="font-heading font-bold text-sm text-ink truncate">
              {job.current_page_range || 'Full Document'}
            </div>
            <div className="font-mono text-[10px] text-ink/60">
              Batch {Math.min(totalChunks, completedChunks + 1)} of {totalChunks}
            </div>
          </div>

          <div className="p-3 rounded-card bg-bg border border-border space-y-0.5">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <Sparkles className="w-3 h-3 text-forest" />
              <span>Questions Drafted</span>
            </div>
            <div className="font-heading font-bold text-sm text-forest">
              {job.questions_drafted} questions
            </div>
            <div className="font-mono text-[10px] text-ink/60">Auto-deduplicated</div>
          </div>

          <div className="p-3 rounded-card bg-bg border border-border space-y-0.5">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <Clock className="w-3 h-3 text-ember" />
              <span>Estimated Remaining</span>
            </div>
            <div className="font-heading font-bold text-sm text-ink">
              ~{job.eta_seconds} seconds
            </div>
            <div className="font-mono text-[10px] text-ink/60">Paced to protect Gemini RPM</div>
          </div>
        </div>

        <p className="text-[11px] text-ink/65">
          This intentionally paces Gemini calls across all PDF sections so no pages are skipped and your API quota stays healthy. Keep this tab open until completion.
        </p>
      </div>
    </div>
  );
};
