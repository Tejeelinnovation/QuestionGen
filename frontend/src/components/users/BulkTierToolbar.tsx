import React, { useState } from 'react';
import { Award, Check, Loader2, X } from 'lucide-react';
import { usersApi } from '../../api/users';
import { useToast } from '../../context/ToastContext';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import {
  DEFAULT_PROFICIENCY_TIER,
  PROFICIENCY_TIERS,
} from '../../constants/proficiencyTiers';
import { CustomSelect } from '../ui/custom-select';

interface BulkTierToolbarProps {
  selectedStudentIds: number[];
  onClearSelection: () => void;
  onTierApplied: () => void;
}

export const BulkTierToolbar: React.FC<BulkTierToolbarProps> = ({
  selectedStudentIds,
  onClearSelection,
  onTierApplied,
}) => {
  const breakpoint = useBreakpoint();
  const toast = useToast();
  const [targetTier, setTargetTier] = useState<number>(DEFAULT_PROFICIENCY_TIER);
  const [isApplying, setIsApplying] = useState(false);

  if (selectedStudentIds.length === 0) return null;

  const handleApply = async () => {
    if (isApplying) return;
    setIsApplying(true);
    try {
      const res = await usersApi.bulkUpdateTier(selectedStudentIds, targetTier);
      toast.success(
        `Assigned ${res.updated_count} student${res.updated_count === 1 ? '' : 's'} to ${
          PROFICIENCY_TIERS.find((t) => t.tier === targetTier)?.label || 'Tier'
        }.`
      );
      onClearSelection();
      onTierApplied();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to update learning tiers.');
    } finally {
      setIsApplying(false);
    }
  };

  const options = PROFICIENCY_TIERS.map((t) => ({
    value: String(t.tier),
    label: `${t.tier}/10 — ${t.label}`,
  }));

  if (breakpoint === 'mobile') {
    return (
      <div className="p-3 rounded-card bg-forest text-white shadow-card space-y-2.5 animate-fade-in">
        <div className="flex items-center justify-between gap-2 text-xs">
          <span className="font-heading font-semibold flex items-center gap-1.5">
            <Award className="w-3.5 h-3.5 text-lime" />
            <span>{selectedStudentIds.length} Selected</span>
          </span>
          <button
            type="button"
            onClick={onClearSelection}
            disabled={isApplying}
            className="text-white/75 hover:text-white p-1 cursor-pointer"
            aria-label="Clear selection"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex-1 text-ink">
            <CustomSelect
              value={String(targetTier)}
              onChange={(val) => setTargetTier(Number(val) || DEFAULT_PROFICIENCY_TIER)}
              disabled={isApplying}
              options={options}
              className="w-full"
            />
          </div>
          <button
            type="button"
            onClick={handleApply}
            disabled={isApplying}
            className="px-3.5 py-2 rounded-pill bg-lime text-ink font-heading font-bold text-xs flex items-center gap-1.5 shrink-0 min-h-[38px] cursor-pointer disabled:opacity-60"
          >
            {isApplying ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
            <span>Apply</span>
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-2.5 rounded-card bg-surface border border-forest/35 shadow-xs flex flex-wrap items-center justify-between gap-2 text-xs animate-fade-in">
      <div className="flex items-center gap-2 font-heading font-semibold text-forest">
        <Award className="w-3.5 h-3.5 shrink-0" />
        <span>{selectedStudentIds.length} student{selectedStudentIds.length === 1 ? '' : 's'} selected</span>
      </div>
      <div className="flex items-center gap-2 flex-1 sm:flex-initial justify-end">
        <div className="min-w-[170px]">
          <CustomSelect
            value={String(targetTier)}
            onChange={(val) => setTargetTier(Number(val) || DEFAULT_PROFICIENCY_TIER)}
            disabled={isApplying}
            options={options}
            className="w-full"
          />
        </div>
        <button
          type="button"
          onClick={handleApply}
          disabled={isApplying}
          className="px-3 py-1.5 rounded-pill bg-forest text-white hover:bg-forest/90 font-heading font-semibold text-xs flex items-center gap-1 cursor-pointer disabled:opacity-60 shrink-0"
        >
          {isApplying ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
          <span>Apply Tier</span>
        </button>
        <button
          type="button"
          onClick={onClearSelection}
          disabled={isApplying}
          className="p-1.5 rounded-pill border border-border text-ink/60 hover:text-ink hover:bg-surface-muted cursor-pointer"
          title="Clear selection"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
};
