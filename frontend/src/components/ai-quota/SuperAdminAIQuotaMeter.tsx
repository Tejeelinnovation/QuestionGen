import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { aiQuotaApi, type AIQuotaModelEntry, type AIQuotaSnapshot, type UpdateAIQuotaPayload } from '../../api/aiQuota';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { useToast } from '../../context/ToastContext';
import { Skeleton } from '../ui/skeleton';
import { AIQuotaMeterDesktop } from './AIQuotaMeterDesktop';
import { AIQuotaMeterTablet } from './AIQuotaMeterTablet';
import { AIQuotaMeterMobile } from './AIQuotaMeterMobile';
import { AIQuotaCalibrateModal } from './AIQuotaCalibrateModal';
import { AlertCircle, RefreshCw } from 'lucide-react';

interface SuperAdminAIQuotaMeterProps {
  variant?: 'desktop' | 'tablet' | 'mobile';
}

export const SuperAdminAIQuotaMeter: React.FC<SuperAdminAIQuotaMeterProps> = ({ variant }) => {
  const detectedBreakpoint = useBreakpoint();
  const activeBreakpoint = variant ?? detectedBreakpoint;
  const toast = useToast();

  const [snapshot, setSnapshot] = useState<AIQuotaSnapshot | null>(null);
  const [syncedAtMs, setSyncedAtMs] = useState<number>(() => Date.now());
  const [nowTickMs, setNowTickMs] = useState<number>(() => Date.now());
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isMutating, setIsMutating] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [calibratingModel, setCalibratingModel] = useState<AIQuotaModelEntry | null>(null);
  const expirySyncTriggeredRef = useRef<number>(0);

  const applyNewSnapshot = useCallback((data: AIQuotaSnapshot) => {
    const ts = Date.now();
    setSnapshot(data);
    setSyncedAtMs(ts);
    setNowTickMs(ts);
    expirySyncTriggeredRef.current = 0;
  }, []);

  const loadSnapshot = useCallback(async (background = false) => {
    if (background) {
      setIsRefreshing(true);
    } else {
      setIsLoading(true);
    }
    setErrorMessage(null);
    try {
      const data = await aiQuotaApi.getQuota();
      applyNewSnapshot(data);
    } catch (err: any) {
      setErrorMessage(
        err.response?.data?.detail || 'Failed to load AI model quota telemetry from backend.'
      );
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, [applyNewSnapshot]);

  // Initial fetch + fast 5s live background sync + 1s local countdown ticker
  useEffect(() => {
    void loadSnapshot(false);

    const pollId = window.setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        void loadSnapshot(true);
      }
    }, 5000);

    const tickId = window.setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        setNowTickMs(Date.now());
      }
    }, 1000);

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        void loadSnapshot(true);
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      window.clearInterval(pollId);
      window.clearInterval(tickId);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [loadSnapshot]);

  const elapsedSec = Math.max(0, Math.floor((nowTickMs - syncedAtMs) / 1000));

  // Automatically trigger an immediate backend sync when a 1-min RPM window or cooldown reaches 0s
  useEffect(() => {
    if (!snapshot || elapsedSec <= 0 || expirySyncTriggeredRef.current === syncedAtMs) {
      return;
    }
    const rpmJustCleared = snapshot.models.some(
      (m) => m.rpm_used > 0 && m.rpm_reset_in_seconds > 0 && m.rpm_reset_in_seconds - elapsedSec <= 0
    );
    const cooldownJustCleared = snapshot.models.some(
      (m) => m.cooldown_remaining_sec > 0 && m.cooldown_remaining_sec - elapsedSec <= 0
    );
    if (rpmJustCleared || cooldownJustCleared) {
      expirySyncTriggeredRef.current = syncedAtMs;
      void loadSnapshot(true);
    }
  }, [snapshot, elapsedSec, syncedAtMs, loadSnapshot]);

  // Compute live countdown-adjusted snapshot for smooth 1-second UI updates
  const liveSnapshot = useMemo<AIQuotaSnapshot | null>(() => {
    if (!snapshot) return null;

    const liveModels = snapshot.models.map((m) => {
      const nextRpmReset =
        m.rpm_used > 0 && m.rpm_reset_in_seconds > 0
          ? Math.max(0, m.rpm_reset_in_seconds - elapsedSec)
          : 0;
      const nextCooldown =
        m.cooldown_remaining_sec > 0 ? Math.max(0, m.cooldown_remaining_sec - elapsedSec) : 0;
      return {
        ...m,
        rpm_reset_in_seconds: nextRpmReset,
        cooldown_remaining_sec: nextCooldown,
      };
    });

    const activeLive = liveModels.find((m) => m.is_active_now) || liveModels[0];

    const liveGroq = snapshot.groq
      ? {
          ...snapshot.groq,
          cooldown_remaining_sec:
            snapshot.groq.cooldown_remaining_sec > 0
              ? Math.max(0, snapshot.groq.cooldown_remaining_sec - elapsedSec)
              : 0,
          models: snapshot.groq.models?.map((gm) => ({
            ...gm,
            rpm_reset_in_seconds:
              gm.rpm_used > 0 && gm.rpm_reset_in_seconds > 0
                ? Math.max(0, gm.rpm_reset_in_seconds - elapsedSec)
                : 0,
            tpm_reset_in_seconds:
              gm.tpm_used > 0 && gm.tpm_reset_in_seconds > 0
                ? Math.max(0, gm.tpm_reset_in_seconds - elapsedSec)
                : 0,
            cooldown_remaining_sec:
              gm.cooldown_remaining_sec > 0
                ? Math.max(0, gm.cooldown_remaining_sec - elapsedSec)
                : 0,
          })),
        }
      : undefined;

    return {
      ...snapshot,
      daily_reset_in_seconds: Math.max(0, snapshot.daily_reset_in_seconds - elapsedSec),
      summary: {
        ...snapshot.summary,
        active_rpm_reset_in_seconds: activeLive ? activeLive.rpm_reset_in_seconds : 0,
      },
      models: liveModels,
      groq: liveGroq,
    };
  }, [snapshot, elapsedSec]);

  const handleResetCooldowns = async () => {
    setIsMutating(true);
    try {
      const updated = await aiQuotaApi.updateQuota({ action: 'reset_cooldowns' });
      applyNewSnapshot(updated);
      toast.success('All model cooldown locks cleared.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Could not clear cooldowns.');
    } finally {
      setIsMutating(false);
    }
  };

  const handleSaveCalibration = async (payload: UpdateAIQuotaPayload) => {
    setIsMutating(true);
    try {
      const updated = await aiQuotaApi.updateQuota(payload);
      applyNewSnapshot(updated);
      setCalibratingModel(null);
      toast.success(
        payload.action === 'reset_today'
          ? 'Daily usage counter reset for model.'
          : 'AI quota settings updated.'
      );
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to save quota configuration.');
    } finally {
      setIsMutating(false);
    }
  };

  if (isLoading && !liveSnapshot) {
    return (
      <div className="space-y-4" aria-label="Loading AI quota telemetry">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5">
            <Skeleton className="h-52 w-full" radius="card" />
          </div>
          <div className="lg:col-span-7">
            <Skeleton className="h-52 w-full" radius="card" />
          </div>
        </div>
        <Skeleton className="h-64 w-full" radius="lg" />
      </div>
    );
  }

  if (errorMessage && !liveSnapshot) {
    return (
      <div className="rounded-card border border-ember/30 bg-ember/10 p-5 text-sm text-ember space-y-3">
        <div className="flex items-center gap-2 font-heading font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{errorMessage}</span>
        </div>
        <button
          type="button"
          onClick={() => void loadSnapshot(false)}
          className="px-3.5 py-1.5 rounded-pill bg-ember text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  if (!liveSnapshot) return null;

  return (
    <>
      {errorMessage && (
        <div className="mb-4 rounded-card border border-ember/30 bg-ember/10 px-4 py-2.5 text-xs text-ember font-medium flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {activeBreakpoint === 'mobile' ? (
        <AIQuotaMeterMobile
          snapshot={liveSnapshot}
          isRefreshing={isRefreshing}
          isMutating={isMutating}
          onRefresh={() => void loadSnapshot(true)}
          onResetCooldowns={handleResetCooldowns}
          onOpenCalibrate={(model) => setCalibratingModel(model)}
        />
      ) : activeBreakpoint === 'tablet' ? (
        <AIQuotaMeterTablet
          snapshot={liveSnapshot}
          isRefreshing={isRefreshing}
          isMutating={isMutating}
          onRefresh={() => void loadSnapshot(true)}
          onResetCooldowns={handleResetCooldowns}
          onOpenCalibrate={(model) => setCalibratingModel(model)}
        />
      ) : (
        <AIQuotaMeterDesktop
          snapshot={liveSnapshot}
          isRefreshing={isRefreshing}
          isMutating={isMutating}
          onRefresh={() => void loadSnapshot(true)}
          onResetCooldowns={handleResetCooldowns}
          onOpenCalibrate={(model) => setCalibratingModel(model)}
        />
      )}

      <AIQuotaCalibrateModal
        model={calibratingModel}
        isOpen={calibratingModel !== null}
        isSaving={isMutating}
        onClose={() => setCalibratingModel(null)}
        onSave={handleSaveCalibration}
      />
    </>
  );
};
