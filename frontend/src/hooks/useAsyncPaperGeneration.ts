import { useState, useEffect, useRef, useCallback } from 'react';
import {
  papersApi,
  type AsyncGenerationJob,
  type SelectQuestionsConstraints,
  type TierGenerationConfig,
} from '../api/papers';
import type { QuestionPreview } from '../types';

interface UseAsyncPaperGenerationOptions {
  paperId: number;
  onCompleted: (questions: QuestionPreview[], constraints: SelectQuestionsConstraints) => void;
  onTieredCompleted?: (job: AsyncGenerationJob) => void;
  onError: (message: string) => void;
  onCancelled?: () => void;
}

export function useAsyncPaperGeneration({
  paperId,
  onCompleted,
  onTieredCompleted,
  onError,
  onCancelled,
}: UseAsyncPaperGenerationOptions) {
  const [activeJob, setActiveJob] = useState<AsyncGenerationJob | null>(null);
  const [isCancelling, setIsCancelling] = useState<boolean>(false);
  const lastConstraintsRef = useRef<SelectQuestionsConstraints | null>(null);
  const lastTieredRef = useRef<{
    tier_configs: TierGenerationConfig[];
    auto_finalize: boolean;
    constraints: SelectQuestionsConstraints;
  } | null>(null);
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
          if (job.mode === 'tiered') {
            onTieredCompleted?.(job);
            return;
          }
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
        } else if (job.status === 'CANCELLED') {
          stopPolling();
          setActiveJob(null);
          onCancelled?.();
        }
      } catch (err: any) {
        if (!mountedRef.current) return;
        const status = err?.response?.status;
        if (status === 404 || status === 403 || status === 401) {
          stopPolling();
          const msg = err?.response?.data?.detail || 'Lost access to generation job.';
          setActiveJob((prev) => (prev ? { ...prev, status: 'FAILED', error_message: msg } : null));
          onError(msg);
        }
      }
    },
    [paperId, onCancelled, onCompleted, onTieredCompleted, onError, stopPolling]
  );

  const startGeneration = useCallback(
    async (constraints: SelectQuestionsConstraints) => {
      stopPolling();
      setIsCancelling(false);
      lastTieredRef.current = null;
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
      }, 2500);
    },
    [paperId, pollStatus, stopPolling, onCompleted]
  );

  const startTieredGeneration = useCallback(
    async (payload: {
      tier_configs: TierGenerationConfig[];
      auto_finalize?: boolean;
      constraints: SelectQuestionsConstraints;
    }) => {
      stopPolling();
      setIsCancelling(false);
      lastConstraintsRef.current = null;
      lastTieredRef.current = {
        tier_configs: payload.tier_configs,
        auto_finalize: payload.auto_finalize ?? true,
        constraints: payload.constraints,
      };
      const job = await papersApi.startTieredGeneration(paperId, payload);
      if (!mountedRef.current) return;
      setActiveJob(job);

      if (job.status === 'COMPLETED') {
        onTieredCompleted?.(job);
        return;
      }

      pollTimerRef.current = window.setInterval(() => {
        void pollStatus(job.job_id);
      }, 2500);
    },
    [paperId, pollStatus, stopPolling, onTieredCompleted]
  );

  const cancelGeneration = useCallback(async () => {
    const activeId = activeJob?.job_id;
    if (!activeId || isCancelling) return;
    setIsCancelling(true);
    stopPolling();
    try {
      await papersApi.cancelGenerationJob(paperId, activeId);
    } catch {
      // Non-fatal if job already finished
    }
    if (mountedRef.current) {
      setActiveJob(null);
      setIsCancelling(false);
      onCancelled?.();
    }
  }, [activeJob?.job_id, isCancelling, onCancelled, paperId, stopPolling]);

  const retryGeneration = useCallback(async () => {
    try {
      if (lastTieredRef.current) {
        await startTieredGeneration(lastTieredRef.current);
      } else if (lastConstraintsRef.current) {
        await startGeneration(lastConstraintsRef.current);
      }
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Could not restart generation.';
      onError(msg);
    }
  }, [startGeneration, startTieredGeneration, onError]);

  const dismissJob = useCallback(() => {
    stopPolling();
    setActiveJob(null);
    setIsCancelling(false);
  }, [stopPolling]);

  return {
    activeJob,
    isCancelling,
    isRunningAsync: Boolean(
      activeJob && (activeJob.status === 'QUEUED' || activeJob.status === 'RUNNING')
    ),
    startGeneration,
    startTieredGeneration,
    cancelGeneration,
    retryGeneration,
    dismissJob,
  };
}
