import React, { useState, useEffect, useCallback } from 'react';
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
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isMutating, setIsMutating] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [calibratingModel, setCalibratingModel] = useState<AIQuotaModelEntry | null>(null);

  const loadSnapshot = useCallback(async (background = false) => {
    if (background) {
      setIsRefreshing(true);
    } else {
      setIsLoading(true);
    }
    setErrorMessage(null);
    try {
      const data = await aiQuotaApi.getQuota();
      setSnapshot(data);
    } catch (err: any) {
      setErrorMessage(
        err.response?.data?.detail || 'Failed to load AI model quota telemetry from backend.'
      );
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadSnapshot(false);
    const intervalId = window.setInterval(() => {
      loadSnapshot(true);
    }, 30000);
    return () => window.clearInterval(intervalId);
  }, [loadSnapshot]);

  const handleResetCooldowns = async () => {
    setIsMutating(true);
    try {
      const updated = await aiQuotaApi.updateQuota({ action: 'reset_cooldowns' });
      setSnapshot(updated);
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
      setSnapshot(updated);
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

  if (isLoading && !snapshot) {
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

  if (errorMessage && !snapshot) {
    return (
      <div className="rounded-card border border-ember/30 bg-ember/10 p-5 text-sm text-ember space-y-3">
        <div className="flex items-center gap-2 font-heading font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{errorMessage}</span>
        </div>
        <button
          type="button"
          onClick={() => loadSnapshot(false)}
          className="px-3.5 py-1.5 rounded-pill bg-ember text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 active:scale-95 transition-transform duration-100 cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  if (!snapshot) return null;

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
          snapshot={snapshot}
          isRefreshing={isRefreshing}
          isMutating={isMutating}
          onRefresh={() => loadSnapshot(true)}
          onResetCooldowns={handleResetCooldowns}
          onOpenCalibrate={(model) => setCalibratingModel(model)}
        />
      ) : activeBreakpoint === 'tablet' ? (
        <AIQuotaMeterTablet
          snapshot={snapshot}
          isRefreshing={isRefreshing}
          isMutating={isMutating}
          onRefresh={() => loadSnapshot(true)}
          onResetCooldowns={handleResetCooldowns}
          onOpenCalibrate={(model) => setCalibratingModel(model)}
        />
      ) : (
        <AIQuotaMeterDesktop
          snapshot={snapshot}
          isRefreshing={isRefreshing}
          isMutating={isMutating}
          onRefresh={() => loadSnapshot(true)}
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
