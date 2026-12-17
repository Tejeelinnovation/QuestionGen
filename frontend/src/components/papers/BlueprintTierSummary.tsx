import React, { useMemo } from 'react';
import { CheckCircle2, Layers } from 'lucide-react';
import { getProficiencyLabel } from '../../constants/proficiencyTiers';
import type { PaperVersionSummary } from '../../types';

interface BlueprintTierSummaryProps {
  versions: PaperVersionSummary[];
}

/**
 * Compact tier & readiness breakdown rendered inside the Blueprint Overview column
 * so the left sidebar remains informative and visually balanced alongside tiered sets.
 */
export const BlueprintTierSummary: React.FC<BlueprintTierSummaryProps> = ({ versions }) => {
  const stats = useMemo(() => {
    const finalizedCount = versions.filter((v) => v.status === 'FINALIZED').length;
    const draftCount = versions.length - finalizedCount;
    const tierMap = new Map<number, number>();
    for (const v of versions) {
      if (typeof v.proficiency_tier === 'number' && v.proficiency_tier >= 1) {
        tierMap.set(v.proficiency_tier, (tierMap.get(v.proficiency_tier) || 0) + 1);
      }
    }
    const tiers = Array.from(tierMap.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([tier, count]) => ({
        tier,
        label: getProficiencyLabel(tier),
        count,
      }));
    const sampleMarks = versions[0]?.total_marks;
    const sampleQuestions = versions[0]?.question_count;
    return { finalizedCount, draftCount, tiers, sampleMarks, sampleQuestions };
  }, [versions]);

  if (versions.length === 0) return null;

  return (
    <div className="pt-3 border-t border-border/80 space-y-3">
      <div className="flex items-center justify-between text-[11px] font-mono">
        <span className="text-ink/55 uppercase">Set Readiness</span>
        <span className="font-semibold text-forest inline-flex items-center gap-1">
          <CheckCircle2 className="w-3 h-3" />
          {stats.finalizedCount}/{versions.length} Finalized
        </span>
      </div>

      {stats.sampleMarks !== undefined && (
        <div className="grid grid-cols-2 gap-2 text-center">
          <div className="bg-bg p-2.5 rounded-card border border-border/70">
            <div className="text-[10px] font-mono uppercase text-ink/50">Total Marks</div>
            <div className="font-heading font-bold text-base text-ink">{stats.sampleMarks}</div>
          </div>
          <div className="bg-bg p-2.5 rounded-card border border-border/70">
            <div className="text-[10px] font-mono uppercase text-ink/50">Questions / Set</div>
            <div className="font-heading font-bold text-base text-ink">{stats.sampleQuestions}</div>
          </div>
        </div>
      )}

      {stats.tiers.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-[10px] font-mono uppercase text-ink/55 flex items-center gap-1">
            <Layers className="w-3 h-3 text-forest" />
            <span>Active Learning Tiers ({stats.tiers.length})</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {stats.tiers.map((t) => (
              <span
                key={t.tier}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill bg-bg border border-border text-[10px] font-mono text-ink/80"
              >
                <strong className="text-forest">#{t.tier}</strong>
                <span>{t.label}</span>
                <span className="text-ink/50">({t.count})</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
