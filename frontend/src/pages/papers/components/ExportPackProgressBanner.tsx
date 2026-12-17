import React from 'react';
import { Loader2, PackageCheck, X } from 'lucide-react';
import type { PaperExportJobStatusResponse } from '../../../types';

interface ExportPackProgressBannerProps {
  job: PaperExportJobStatusResponse | null;
  isExporting: boolean;
  onCancel: () => void;
  variant?: 'surface' | 'dark';
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return 'Preparing...';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const ExportPackProgressBanner: React.FC<ExportPackProgressBannerProps> = ({
  job,
  isExporting,
  onCancel,
  variant = 'surface',
}) => {
  if (!isExporting && (!job || job.status !== 'COMPLETED')) return null;
  if (!job) return null;

  const pct = Math.max(0, Math.min(100, Number(job.progress_percent ?? 0)));
  const isDark = variant === 'dark';

  return (
    <div
      className={`rounded-card p-3 sm:p-3.5 border space-y-2 ${
        isDark
          ? 'bg-white/10 border-white/25 text-white'
          : 'bg-forest/5 border-forest/25 text-ink'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          {job.status === 'COMPLETED' ? (
            <PackageCheck className={`w-4 h-4 shrink-0 ${isDark ? 'text-lime' : 'text-forest'}`} />
          ) : (
            <Loader2 className={`w-4 h-4 animate-spin shrink-0 ${isDark ? 'text-lime' : 'text-forest'}`} />
          )}
          <div className="min-w-0">
            <div className="font-heading font-bold text-xs truncate">
              {job.current_stage || 'Bundling Print Pack (.zip)...'}
            </div>
            <div className={`text-[11px] font-mono ${isDark ? 'text-white/75' : 'text-ink/60'}`}>
              {job.completed_items}/{job.total_items} files • {job.export_format.toUpperCase()} •{' '}
              {formatBytes(job.file_size_bytes)}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <span className="font-mono font-bold text-xs">{pct}%</span>
          {isExporting && (
            <button
              type="button"
              onClick={onCancel}
              className={`px-2.5 py-1 rounded-pill text-[11px] font-heading font-semibold inline-flex items-center gap-1 cursor-pointer transition-colors ${
                isDark
                  ? 'bg-white/15 hover:bg-white/25 text-white'
                  : 'bg-surface border border-border hover:border-ember hover:text-ember text-ink'
              }`}
            >
              <X className="w-3 h-3" />
              <span>Cancel</span>
            </button>
          )}
        </div>
      </div>

      <div
        className={`w-full h-1.5 rounded-pill overflow-hidden ${
          isDark ? 'bg-white/15' : 'bg-border/60'
        }`}
      >
        <div
          className={`h-full transition-all duration-300 ${
            isDark ? 'bg-lime' : 'bg-forest'
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
};
