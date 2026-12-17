import { useEffect, useState } from 'react';

export function formatElapsedClock(totalSec: number): string {
  const sec = Math.max(0, Math.floor(totalSec));
  const mins = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${mins}:${String(rem).padStart(2, '0')}`;
}

export function formatRemainingDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `~${s}s left`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `~${m}m ${rem}s left`;
}

interface UseLiveProgressTimingOptions {
  jobKey: string | number | undefined;
  status: string | undefined;
  etaSeconds: number | undefined;
  completedCount: number;
  totalCount: number;
}

export function useLiveProgressTiming({
  jobKey,
  status,
  etaSeconds,
  completedCount,
  totalCount,
}: UseLiveProgressTimingOptions) {
  const isRunning = status === 'QUEUED' || status === 'RUNNING';
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const [displayEta, setDisplayEta] = useState<number>(Math.max(0, etaSeconds || 0));

  useEffect(() => {
    setElapsedSeconds(0);
  }, [jobKey]);

  useEffect(() => {
    setDisplayEta(Math.max(0, etaSeconds || 0));
  }, [etaSeconds, completedCount, status]);

  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
      setDisplayEta((prev) => (prev > 1 ? prev - 1 : prev));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isRunning]);

  const backendEta = Math.max(0, etaSeconds || 0);
  const hasMeasuredEta = completedCount > 0 && backendEta > 0;
  const elapsedLabel = formatElapsedClock(elapsedSeconds);

  let primaryDisplay: string;
  if (status === 'COMPLETED') {
    primaryDisplay = 'Completed';
  } else if (hasMeasuredEta) {
    primaryDisplay = formatRemainingDuration(displayEta > 0 ? displayEta : backendEta);
  } else if (completedCount >= totalCount && totalCount > 0 && isRunning) {
    primaryDisplay = 'Finalizing...';
  } else {
    primaryDisplay = `${elapsedLabel} elapsed`;
  }

  return {
    elapsedSeconds,
    elapsedLabel,
    displayEta,
    hasMeasuredEta,
    metricLabel: hasMeasuredEta ? 'Estimated Remaining' : 'Elapsed Time',
    primaryDisplay,
    subtext: hasMeasuredEta
      ? `Elapsed ${elapsedLabel} • Live speed`
      : 'Counting live while measuring speed...',
  };
}
