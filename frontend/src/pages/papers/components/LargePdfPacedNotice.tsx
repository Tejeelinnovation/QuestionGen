import React from 'react';
import { Clock, Layers } from 'lucide-react';
import { useBreakpoint } from '../../../hooks/useBreakpoint';

interface LargePdfPacedNoticeProps {
  pageCount: number;
}

export const LargePdfPacedNotice: React.FC<LargePdfPacedNoticeProps> = ({ pageCount }) => {
  const breakpoint = useBreakpoint();
  if (!pageCount || pageCount <= 30) {
    return null;
  }

  const estChunks = Math.max(2, Math.ceil(pageCount / 18));
  const estSeconds = estChunks * 8;

  if (breakpoint === 'mobile') {
    return (
      <div className="p-3 rounded-card bg-surface border border-ember/35 space-y-1">
        <div className="flex items-center gap-1.5 text-ember font-heading font-semibold text-xs">
          <Clock className="w-3.5 h-3.5 shrink-0" />
          <span>Large PDF ({pageCount} pgs) • Paced Mode</span>
        </div>
        <p className="text-[11px] text-ink/75 leading-snug">
          All pages will be scanned in ~{estChunks} paced batches (~{estSeconds}s total) during paper generation so nothing gets skipped and AI quota stays safe.
        </p>
      </div>
    );
  }

  return (
    <div className="p-3.5 rounded-card bg-surface border border-ember/35 flex items-start gap-3">
      <div className="w-8 h-8 rounded-card bg-ember/15 text-ember flex items-center justify-center shrink-0">
        <Layers className="w-4 h-4" />
      </div>
      <div className="space-y-0.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-heading font-bold text-ink">
            Large PDF Detected ({pageCount} Pages) — Paced Multi-Batch Generation
          </span>
          <span className="pill pill-ember text-[10px] py-0.5 px-2">
            Takes ~{estSeconds}s+
          </span>
        </div>
        <p className="text-ink/70 leading-relaxed">
          To cover all {pageCount} pages without hitting Gemini rate limits, question generation runs in {estChunks} paced background chunks with live progress in the next step.
        </p>
      </div>
    </div>
  );
};
