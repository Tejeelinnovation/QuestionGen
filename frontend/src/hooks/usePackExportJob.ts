import { useCallback, useEffect, useRef, useState } from 'react';
import { papersApi } from '../api/papers';
import { useToast } from '../context/ToastContext';
import type { PaperExportJobStatusResponse } from '../types';

export interface StartPackOptions {
  format?: 'pdf' | 'docx';
  batchId?: string;
  versionIds?: number[];
  tiers?: number[];
  includeKeys?: boolean;
  includeDrafts?: boolean;
  linesPerMark?: number;
  lineStyle?: 'dotted' | 'dashed' | 'solid';
}

export function usePackExportJob(paperId: number) {
  const toast = useToast();
  const [exportJob, setExportJob] = useState<PaperExportJobStatusResponse | null>(null);
  const [isExporting, setIsExporting] = useState(false);
  const cancelledRef = useRef(false);
  const activeJobIdRef = useRef<string | null>(null);

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
    };
  }, []);

  const startPackExport = useCallback(
    async (options?: StartPackOptions) => {
      if (isExporting) return;
      cancelledRef.current = false;
      setIsExporting(true);

      try {
        const init = await papersApi.startPackExportJob(paperId, options);
        activeJobIdRef.current = init.job_id;
        setExportJob(init);

        while (!cancelledRef.current) {
          await new Promise((r) => setTimeout(r, 1100));
          if (cancelledRef.current) break;

          const latest = await papersApi.getPackExportJobStatus(paperId, init.job_id);
          setExportJob(latest);

          if (latest.status === 'COMPLETED') {
            await papersApi.downloadPackExportJobFile(
              paperId,
              latest.job_id,
              latest.filename
            );
            toast.success(
              `Downloaded ${latest.filename || 'Print_Pack.zip'} (${latest.completed_items} files).`
            );
            break;
          }

          if (latest.status === 'FAILED') {
            toast.error(latest.error_message || 'Failed to build Print Pack ZIP.');
            break;
          }

          if (latest.status === 'CANCELLED') {
            toast.info('Print Pack export cancelled.');
            break;
          }
        }
      } catch (err: any) {
        if (!cancelledRef.current) {
          toast.error(err?.response?.data?.detail || 'Failed to bundle Print Pack ZIP.');
        }
      } finally {
        activeJobIdRef.current = null;
        setIsExporting(false);
      }
    },
    [isExporting, paperId, toast]
  );

  const cancelPackExport = useCallback(async () => {
    const jid = activeJobIdRef.current;
    cancelledRef.current = true;
    if (jid) {
      try {
        await papersApi.cancelPackExportJob(paperId, jid);
      } catch {
        // Ignore transient errors
      }
    }
    setExportJob(null);
    setIsExporting(false);
  }, [paperId]);

  return {
    exportJob,
    isExporting,
    startPackExport,
    cancelPackExport,
  };
}
