import { useState, useEffect, useRef, useCallback } from 'react';
import {
  papersApi,
  type AsyncGenerationJob,
  type SelectQuestionsConstraints,
} from '../api/papers';
import type { QuestionPreview } from '../types';

interface UseAsyncPaperGenerationOptions {
  paperId: number;
  onCompleted: (questions: QuestionPreview[], constraints: SelectQuestionsConstraints) => void;
  onError: (message: string) => void;
}

export function useAsyncPaperGeneration({
  paperId,
  onCompleted,
  onError,
}: UseAsyncPaperGenerationOptions) {
  const [activeJob, setActiveJob] = useState<AsyncGenerationJob | null>(null);
  const lastConstraintsRef = useRef<SelectQuestionsConstraints | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const mountedRef = useRef<boolean>(true);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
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
        const job = await papersApi.getGenerationJobStatus(paperId, jobId);
        if (!mountedRef.current) return;
        setActiveJob(job);

        if (job.status === 'COMPLETED') {
          stopPolling();
          const questions = job.questions || [];
          if (questions.length === 0) {
            setActiveJob({
              ...job,
              status: 'FAILED',
              error_message: 'No questions were generated from the PDF. Try adjusting your rubric.',
            });
            return;
          }
          if (lastConstraintsRef.current) {
            onCompleted(questions, lastConstraintsRef.current);
          }
        } else if (job.status === 'FAILED') {
          stopPolling();
          onError(job.error_message || 'Async paper generation failed.');
        }
      } catch (err: any) {
        if (!mountedRef.current) return;
        // Keep polling across transient hiccups unless 404/403
        const status = err?.response?.status;
        if (status === 404 || status === 403 || status === 401) {
          stopPolling();
          const msg = err?.response?.data?.detail || 'Lost access to generation job.';
          setActiveJob((prev) => (prev ? { ...prev, status: 'FAILED', error_message: msg } : null));
          onError(msg);
        }
      }
    },
    [paperId, onCompleted, onError, stopPolling]
  );

  const startGeneration = useCallback(
    async (constraints: SelectQuestionsConstraints) => {
      stopPolling();
      lastConstraintsRef.current = constraints;
      const job = await papersApi.startAsyncGeneration(paperId, constraints);
      if (!mountedRef.current) return;
      setActiveJob(job);

      if (job.status === 'COMPLETED') {
        onCompleted(job.questions || [], constraints);
        return;
      }

      pollTimerRef.current = window.setInterval(() => {
        void pollStatus(job.job_id);
      }, 4500);
    },
    [paperId, pollStatus, stopPolling, onCompleted]
  );

  const retryGeneration = useCallback(async () => {
    if (!lastConstraintsRef.current) return;
    try {
      await startGeneration(lastConstraintsRef.current);
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Could not restart generation.';
      onError(msg);
    }
  }, [startGeneration, onError]);

  const dismissJob = useCallback(() => {
    stopPolling();
    setActiveJob(null);
  }, [stopPolling]);

  return {
    activeJob,
    isRunningAsync: Boolean(
      activeJob && (activeJob.status === 'QUEUED' || activeJob.status === 'RUNNING')
    ),
    startGeneration,
    retryGeneration,
    dismissJob,
  };
}
