import { useState, useEffect, useRef, useCallback } from 'react';
import { papersApi, type AsyncPdfInspectionJob } from '../api/papers';
import type { PdfInspectionResult } from '../types';
import { extractApiErrorMessage } from '../utils/errorUtils';

interface UseAsyncPdfInspectionOptions {
  onCompleted: (result: PdfInspectionResult) => void;
  onError: (message: string) => void;
}

export function useAsyncPdfInspection({
  onCompleted,
  onError,
}: UseAsyncPdfInspectionOptions) {
  const [inspectJob, setInspectJob] = useState<AsyncPdfInspectionJob | null>(null);
  const pollRef = useRef<number | null>(null);
  const mountedRef = useRef<boolean>(true);

  const stopPolling = useCallback(() => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopPolling();
    };
  }, [stopPolling]);

  const pollStatus = useCallback(
    async (jobId: string) => {
      try {
        const job = await papersApi.getInspectionJobStatus(jobId);
        if (!mountedRef.current) return;
        setInspectJob(job);

        if (job.status === 'COMPLETED' && job.result) {
          stopPolling();
          onCompleted(job.result);
        } else if (job.status === 'FAILED') {
          stopPolling();
          onError(job.error_message || 'PDF scan failed.');
        }
      } catch (err: any) {
        if (!mountedRef.current) return;
        const code = err?.response?.status;
        if (code === 404 || code === 403 || code === 401) {
          stopPolling();
          const msg = extractApiErrorMessage(err, 'PDF inspection job is no longer available.');
          setInspectJob((prev) => (prev ? { ...prev, status: 'FAILED', error_message: msg } : null));
          onError(msg);
        }
      }
    },
    [onCompleted, onError, stopPolling]
  );

  const startInspection = useCallback(
    async (file: File) => {
      stopPolling();
      try {
        const job = await papersApi.inspectPdfAsync(file);
        if (!mountedRef.current) return;
        setInspectJob(job);

        if (job.status === 'COMPLETED' && job.result) {
          onCompleted(job.result);
          return;
        }

        pollRef.current = window.setInterval(() => {
          void pollStatus(job.job_id);
        }, 4500);
      } catch (err: any) {
        if (!mountedRef.current) return;
        const msg = extractApiErrorMessage(err, 'Failed to start PDF inspection.');
        setInspectJob(null);
        onError(msg);
      }
    },
    [onCompleted, onError, pollStatus, stopPolling]
  );

  const resetInspectionJob = useCallback(() => {
    stopPolling();
    setInspectJob(null);
  }, [stopPolling]);

  return {
    inspectJob,
    isScanningAsync: Boolean(
      inspectJob && (inspectJob.status === 'QUEUED' || inspectJob.status === 'RUNNING')
    ),
    startInspection,
    resetInspectionJob,
  };
}
