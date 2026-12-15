import { useState, useEffect, useRef, useCallback } from 'react';
import { papersApi, type AsyncPdfInspectionJob } from '../api/papers';
import type { PdfInspectionResult } from '../types';
import { extractApiErrorMessage } from '../utils/errorUtils';

interface UseAsyncPdfInspectionOptions {
  onCompleted: (result: PdfInspectionResult) => void;
  onError: (message: string) => void;
  onCancelled?: () => void;
}

export function useAsyncPdfInspection({
  onCompleted,
  onError,
  onCancelled,
}: UseAsyncPdfInspectionOptions) {
  const [inspectJob, setInspectJob] = useState<AsyncPdfInspectionJob | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [isCancelling, setIsCancelling] = useState<boolean>(false);
  const pollRef = useRef<number | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);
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
      uploadAbortRef.current?.abort();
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
        } else if (job.status === 'CANCELLED') {
          stopPolling();
          setInspectJob(null);
          onCancelled?.();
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
    [onCancelled, onCompleted, onError, stopPolling]
  );

  const startInspection = useCallback(
    async (file: File) => {
      stopPolling();
      uploadAbortRef.current?.abort();
      const controller = new AbortController();
      uploadAbortRef.current = controller;
      setUploadProgress(0);
      setIsCancelling(false);

      try {
        const job = await papersApi.inspectPdfAsync(file, {
          signal: controller.signal,
          onUploadProgress: (pct) => {
            if (mountedRef.current) setUploadProgress(pct);
          },
        });
        if (!mountedRef.current) return;
        uploadAbortRef.current = null;
        setUploadProgress(100);
        setInspectJob(job);

        if (job.status === 'COMPLETED' && job.result) {
          onCompleted(job.result);
          return;
        }

        pollRef.current = window.setInterval(() => {
          void pollStatus(job.job_id);
        }, 2500);
      } catch (err: any) {
        uploadAbortRef.current = null;
        if (!mountedRef.current) return;
        if (err?.code === 'ERR_CANCELED' || err?.name === 'CanceledError' || err?.name === 'AbortError') {
          setInspectJob(null);
          setUploadProgress(0);
          onCancelled?.();
          return;
        }
        const msg = extractApiErrorMessage(err, 'Failed to start PDF inspection.');
        setInspectJob(null);
        setUploadProgress(0);
        onError(msg);
      }
    },
    [onCancelled, onCompleted, onError, pollStatus, stopPolling]
  );

  const cancelInspection = useCallback(async () => {
    if (isCancelling) return;
    setIsCancelling(true);
    stopPolling();

    // Abort in-flight upload immediately if still streaming bytes
    if (uploadAbortRef.current) {
      uploadAbortRef.current.abort();
      uploadAbortRef.current = null;
    }

    const activeId = inspectJob?.job_id;
    if (activeId) {
      try {
        await papersApi.cancelInspectionJob(activeId);
      } catch {
        // Non-fatal if job already ended
      }
    }

    if (mountedRef.current) {
      setInspectJob(null);
      setUploadProgress(0);
      setIsCancelling(false);
      onCancelled?.();
    }
  }, [inspectJob?.job_id, isCancelling, onCancelled, stopPolling]);

  const resetInspectionJob = useCallback(() => {
    stopPolling();
    uploadAbortRef.current?.abort();
    uploadAbortRef.current = null;
    setInspectJob(null);
    setUploadProgress(0);
    setIsCancelling(false);
  }, [stopPolling]);

  return {
    inspectJob,
    uploadProgress,
    isCancelling,
    isScanningAsync: Boolean(
      inspectJob && (inspectJob.status === 'QUEUED' || inspectJob.status === 'RUNNING')
    ),
    startInspection,
    cancelInspection,
    resetInspectionJob,
  };
}
