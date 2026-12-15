import React, { useEffect, useState } from 'react';
import type { AsyncPdfInspectionJob } from '../../../api/papers';
import { useBreakpoint } from '../../../hooks/useBreakpoint';
import { Clock, FileSearch, Image as ImageIcon, Loader2, ScanText, X } from 'lucide-react';

interface PdfInspectionProgressProps {
  job: AsyncPdfInspectionJob;
  onCancel?: () => void;
  isCancelling?: boolean;
}

export const PdfInspectionProgress: React.FC<PdfInspectionProgressProps> = ({
  job,
  onCancel,
  isCancelling = false,
}) => {
  const breakpoint = useBreakpoint();
  const totalPages = Math.max(1, job.total_pages || 1);
  const processedPages = Math.min(totalPages, Math.max(0, job.processed_pages || 0));
  const pct =
    job.status === 'COMPLETED'
      ? 100
      : processedPages === 0
        ? 0
        : Math.min(99, Math.round((processedPages / totalPages) * 100));

  const [displayEta, setDisplayEta] = useState<number>(job.eta_seconds || 0);

  useEffect(() => {
    setDisplayEta(Math.max(0, job.eta_seconds || 0));
  }, [job.eta_seconds, job.processed_pages, job.status]);

  useEffect(() => {
    if (job.status !== 'RUNNING' && job.status !== 'QUEUED') return;
    const timer = window.setInterval(() => {
      setDisplayEta((prev) => (prev > 1 ? prev - 1 : prev));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [job.status]);

  const formatEta = (sec: number) => {
    if (processedPages === 0 && !sec) return 'Measuring speed...';
    if (sec <= 0) return 'Finishing...';
    if (sec < 60) return `~${sec}s left`;
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `~${m}m ${s}s left`;
  };

  const renderCancelBtn = (compact = false) =>
    onCancel ? (
      <button
        type="button"
        disabled={isCancelling}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          onCancel();
        }}
        className={`rounded-pill border border-white/25 bg-white/15 text-white hover:bg-ember hover:border-ember font-heading font-semibold inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-60 shrink-0 ${
          compact ? 'px-2.5 py-1 text-[10px]' : 'px-3 py-1 text-[11px]'
        }`}
      >
        <X className="w-3 h-3" />
        <span>{isCancelling ? 'Stopping...' : 'Cancel Scan'}</span>
      </button>
    ) : null;

  // Mobile: compact high-contrast card
  if (breakpoint === 'mobile') {
    return (
      <div className="p-3.5 rounded-card bg-forest text-white shadow-card space-y-2.5 text-left">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Loader2 className="w-4 h-4 text-lime animate-spin shrink-0" />
            <span className="font-heading font-bold text-xs truncate">
              Scanning PDF ({pct}%)
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="font-mono text-[10px] text-lime">
              {processedPages}/{totalPages} pgs
            </span>
            {renderCancelBtn(true)}
          </div>
        </div>

        <div className="h-2 w-full rounded-pill bg-ink/30 overflow-hidden">
          <div
            className="h-full rounded-pill bg-lime transition-all duration-300"
            style={{ width: `${pct}%` }}
          />
        </div>

        <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-white/80">
          <span className="truncate">{job.current_stage}</span>
          <span className="shrink-0">{formatEta(displayEta)}</span>
        </div>

        <div className="flex items-center gap-3 text-[10px] font-mono text-white/75 pt-1 border-t border-white/15">
          <span>Diagrams: {job.figures_found}</span>
          {job.ocr_pages_count > 0 && <span>OCR Pages: {job.ocr_pages_count}</span>}
        </div>
      </div>
    );
  }

  // Tablet: balanced 2-column card
  if (breakpoint === 'tablet') {
    return (
      <div className="rounded-lg border border-forest/35 bg-surface p-4 shadow-card space-y-3 text-left">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-card bg-forest text-white flex items-center justify-center shrink-0">
              <Loader2 className="w-4 h-4 text-lime animate-spin" />
            </div>
            <div className="min-w-0">
              <div className="font-heading font-bold text-xs text-ink truncate">
                Deep Page-by-Page Scan Running: {job.filename}
              </div>
              <div className="font-mono text-[10px] text-ink/65 truncate">{job.current_stage}</div>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="pill pill-forest text-[11px] font-bold">{pct}%</span>
            {onCancel && (
              <button
                type="button"
                disabled={isCancelling}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  onCancel();
                }}
                className="px-3 py-1 rounded-pill border border-border bg-bg text-ink/80 hover:bg-ember hover:text-white hover:border-ember text-[11px] font-heading font-semibold inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-60"
              >
                <X className="w-3 h-3" />
                <span>{isCancelling ? 'Stopping...' : 'Cancel'}</span>
              </button>
            )}
          </div>
        </div>

        <div className="h-2 w-full rounded-pill bg-surface-muted overflow-hidden">
          <div
            className="h-full rounded-pill bg-forest transition-all duration-300"
            style={{ width: `${pct}%` }}
          />
        </div>

        <div className="grid grid-cols-2 gap-2.5 text-[11px] font-mono">
          <div className="p-2 rounded-card bg-bg border border-border flex items-center justify-between">
            <span className="text-ink/60">Pages</span>
            <span className="font-bold text-ink">{processedPages} / {totalPages}</span>
          </div>
          <div className="p-2 rounded-card bg-bg border border-border flex items-center justify-between">
            <span className="text-ink/60">Figures / ETA</span>
            <span className="font-bold text-forest">{job.figures_found} • {formatEta(displayEta)}</span>
          </div>
        </div>
      </div>
    );
  }

  // Desktop: full structured scanner panel
  return (
    <div className="rounded-lg border border-border bg-surface shadow-card overflow-hidden text-left">
      <div className="bg-forest text-white px-4 py-3 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <Loader2 className="w-4 h-4 text-lime animate-spin shrink-0" />
          <div className="min-w-0">
            <div className="font-heading font-bold text-xs text-white flex items-center gap-2">
              <span className="truncate">Full-Accuracy Background PDF Scan: {job.filename}</span>
              <span className="pill pill-lime text-[10px] py-0 px-2 font-bold shrink-0">
                {totalPages} Pages
              </span>
            </div>
            <p className="font-mono text-[11px] text-white/75 truncate">{job.current_stage}</p>
          </div>
        </div>
        <div className="flex items-center gap-2.5 shrink-0">
          <span className="font-heading font-bold text-base text-lime">{pct}%</span>
          {renderCancelBtn(false)}
        </div>
      </div>

      <div className="p-4 space-y-3">
        <div className="h-2 w-full rounded-pill bg-surface-muted overflow-hidden">
          <div
            className="h-full rounded-pill bg-forest transition-all duration-300"
            style={{ width: `${pct}%` }}
          />
        </div>

        <div className="grid grid-cols-3 gap-3 text-xs">
          <div className="p-2.5 rounded-card bg-bg border border-border">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <FileSearch className="w-3 h-3 text-forest" />
              <span>Pages Scanned</span>
            </div>
            <div className="font-heading font-bold text-sm text-ink mt-0.5">
              {processedPages} / {totalPages}
            </div>
          </div>

          <div className="p-2.5 rounded-card bg-bg border border-border">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              {job.ocr_pages_count > 0 ? (
                <ScanText className="w-3 h-3 text-forest" />
              ) : (
                <ImageIcon className="w-3 h-3 text-forest" />
              )}
              <span>Diagrams &amp; OCR</span>
            </div>
            <div className="font-heading font-bold text-sm text-forest mt-0.5">
              {job.figures_found} figures{job.ocr_pages_count > 0 ? ` • ${job.ocr_pages_count} OCR` : ''}
            </div>
          </div>

          <div className="p-2.5 rounded-card bg-bg border border-border">
            <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
              <Clock className="w-3 h-3 text-ember" />
              <span>Estimated Time</span>
            </div>
            <div className="font-heading font-bold text-sm text-ink mt-0.5">
              {formatEta(displayEta)}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
