import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, ChevronDown, ChevronUp, Download, Layers, Loader2, Send } from 'lucide-react';
import { papersApi } from '../../../api/papers';
import { useToast } from '../../../context/ToastContext';
import { useBreakpoint } from '../../../hooks/useBreakpoint';
import { getProficiencyLabel } from '../../../constants/proficiencyTiers';
import { ProficiencyBadge } from '../../../components/users/ProficiencyBadge';
import { getStaggerDelay, MOTION } from '../../../lib/motion';
import type { Paper, PaperDeliveryBatchItem, PaperVersionSummary } from '../../../types';

interface TieredVersionsBrowserProps {
  paperId: number;
  versions: PaperVersionSummary[];
  canCreatePaper: boolean;
  onPaperUpdated: (updated: Paper) => void;
}

export const TieredVersionsBrowser: React.FC<TieredVersionsBrowserProps> = ({
  paperId,
  versions,
  canCreatePaper,
  onPaperUpdated,
}) => {
  const breakpoint = useBreakpoint();
  const toast = useToast();
  const [selectedTierFilter, setSelectedTierFilter] = useState<'ALL' | 'LEGACY' | number>('ALL');
  const [isFinalizingAll, setIsFinalizingAll] = useState(false);
  const [isExportingZip, setIsExportingZip] = useState(false);
  const [batches, setBatches] = useState<PaperDeliveryBatchItem[]>([]);
  const [expandedBatchKey, setExpandedBatchKey] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    papersApi
      .getPaperDeliverySummary(paperId)
      .then((res) => {
        if (!cancelled) setBatches(res.batches || []);
      })
      .catch(() => {
        // Non-fatal if teacher lacks access or offline
      });
    return () => {
      cancelled = true;
    };
  }, [paperId]);

  const tierGroups = useMemo(() => {
    const map = new Map<number, PaperVersionSummary[]>();
    let legacyCount = 0;
    for (const v of versions) {
      if (typeof v.proficiency_tier === 'number' && v.proficiency_tier >= 1) {
        const list = map.get(v.proficiency_tier) || [];
        list.push(v);
        map.set(v.proficiency_tier, list);
      } else {
        legacyCount += 1;
      }
    }
    const orderedTiers = Array.from(map.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([tier, items]) => ({
        tier,
        label: getProficiencyLabel(tier),
        count: items.length,
        draftCount: items.filter((i) => i.status === 'DRAFT').length,
      }));
    return { orderedTiers, legacyCount };
  }, [versions]);

  const hasTieredVersions = tierGroups.orderedTiers.length > 0;

  const filteredVersions = useMemo(() => {
    if (selectedTierFilter === 'ALL') return versions;
    if (selectedTierFilter === 'LEGACY') {
      return versions.filter((v) => !v.proficiency_tier);
    }
    return versions.filter((v) => v.proficiency_tier === selectedTierFilter);
  }, [versions, selectedTierFilter]);

  const draftCountInScope = useMemo(
    () => filteredVersions.filter((v) => v.status === 'DRAFT').length,
    [filteredVersions]
  );

  const finalizedIdsInScope = useMemo(
    () => filteredVersions.filter((v) => v.status === 'FINALIZED').map((v) => v.id),
    [filteredVersions]
  );

  const handleDownloadScopedZip = async () => {
    if (isExportingZip || finalizedIdsInScope.length === 0) return;
    setIsExportingZip(true);
    try {
      await papersApi.exportTieredZip(paperId, {
        versionIds: finalizedIdsInScope,
        includeKeys: true,
      });
      toast.success('Downloaded Print Pack (.zip) with Answer Keys.');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to download print pack ZIP.');
    } finally {
      setIsExportingZip(false);
    }
  };

  const handleFinalizeAll = async () => {
    if (isFinalizingAll || draftCountInScope === 0) return;
    setIsFinalizingAll(true);
    try {
      const targetTier = typeof selectedTierFilter === 'number' ? selectedTierFilter : undefined;
      const res = await papersApi.finalizeAllVersions(paperId, targetTier);
      onPaperUpdated(res.paper);
      toast.success(
        `Finalized ${res.finalized_count} draft set${res.finalized_count === 1 ? '' : 's'} cleanly.`
      );
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to finalize draft versions.');
    } finally {
      setIsFinalizingAll(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Header + Bulk Finalize Action */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/80 pb-3">
        <div>
          <h2 className="font-heading font-bold text-lg sm:text-xl text-ink flex items-center gap-2">
            <span>Generated Version Blueprints</span>
            {hasTieredVersions && (
              <span className="pill pill-grape text-[10px]">
                {tierGroups.orderedTiers.length} Tier{tierGroups.orderedTiers.length === 1 ? '' : 's'}
              </span>
            )}
          </h2>
          <p className="text-xs text-ink/60">
            Distinct tier calibrations, paraphrased sets &amp; examination shifts
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasTieredVersions && (
            <Link
              to={`/papers/${paperId}/deliver-tiered`}
              className="px-3.5 py-1.5 rounded-pill bg-ember text-white hover:bg-ember/90 font-heading font-semibold text-xs inline-flex items-center gap-1.5 shadow-xs transition-colors"
            >
              <span>Assign / Print by Tier →</span>
            </Link>
          )}
          {finalizedIdsInScope.length > 0 && hasTieredVersions && (
            <button
              type="button"
              disabled={isExportingZip}
              onClick={handleDownloadScopedZip}
              className="px-3 py-1.5 rounded-pill border border-border bg-surface text-ink hover:border-forest font-heading font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-60 transition-colors"
            >
              {isExportingZip ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin text-forest" />
              ) : (
                <Download className="w-3.5 h-3.5 text-forest" />
              )}
              <span>Print Pack (.zip)</span>
            </button>
          )}
          {canCreatePaper && draftCountInScope > 0 && (
            <button
              type="button"
              disabled={isFinalizingAll}
              onClick={handleFinalizeAll}
              className="px-3 py-1.5 rounded-pill bg-forest text-white hover:bg-forest/90 font-heading font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-60"
            >
              {isFinalizingAll ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="w-3.5 h-3.5 text-lime" />
              )}
              <span>Finalize {draftCountInScope} Draft{draftCountInScope === 1 ? '' : 's'}</span>
            </button>
          )}
          <span className="pill pill-forest text-xs">
            {filteredVersions.length} {filteredVersions.length === 1 ? 'Set' : 'Sets'}
          </span>
        </div>
      </div>

      {/* Tier Filter Pills (scrollable cleanly across Mobile/Tablet/Desktop) */}
      {hasTieredVersions && (
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
          <button
            type="button"
            onClick={() => setSelectedTierFilter('ALL')}
            className={`px-3 py-1.5 rounded-pill border text-xs font-heading font-semibold whitespace-nowrap cursor-pointer transition-colors ${
              selectedTierFilter === 'ALL'
                ? 'bg-forest text-white border-forest'
                : 'bg-surface border-border text-ink/75 hover:border-forest'
            }`}
          >
            All ({versions.length})
          </button>

          {tierGroups.orderedTiers.map((tg) => (
            <button
              key={tg.tier}
              type="button"
              onClick={() => setSelectedTierFilter(tg.tier)}
              className={`px-3 py-1.5 rounded-pill border text-xs font-heading font-semibold whitespace-nowrap inline-flex items-center gap-1.5 cursor-pointer transition-colors ${
                selectedTierFilter === tg.tier
                  ? 'bg-forest text-white border-forest'
                  : 'bg-surface border-border text-ink/75 hover:border-forest'
              }`}
            >
              <Layers className="w-3 h-3" />
              <span>
                #{tg.tier} {tg.label}
              </span>
              <span className="font-mono text-[10px] opacity-80">({tg.count})</span>
            </button>
          ))}

          {tierGroups.legacyCount > 0 && (
            <button
              type="button"
              onClick={() => setSelectedTierFilter('LEGACY')}
              className={`px-3 py-1.5 rounded-pill border text-xs font-heading font-semibold whitespace-nowrap cursor-pointer transition-colors ${
                selectedTierFilter === 'LEGACY'
                  ? 'bg-forest text-white border-forest'
                  : 'bg-surface border-border text-ink/75 hover:border-forest'
              }`}
            >
              Standard ({tierGroups.legacyCount})
            </button>
          )}
        </div>
      )}

      {/* Version Cards */}
      <div className="space-y-3">
        {filteredVersions.map((v, idx) => {
          const isFinal = v.status === 'FINALIZED';
          const hasTier = typeof v.proficiency_tier === 'number' && v.proficiency_tier >= 1;
          const isMaster = hasTier && (v.variant_index || 1) === 1;

          return (
            <div
              key={v.id}
              style={getStaggerDelay(Math.min(idx, 12), breakpoint === 'mobile')}
              className={`animate-card-enter bg-surface border border-border rounded-card shadow-card hover:border-forest flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
                breakpoint === 'mobile' ? 'p-3.5' : 'p-4 sm:p-5'
              } ${breakpoint === 'desktop' ? MOTION.hoverLift.className : MOTION.touch.card.className}`}
            >
              <div className="space-y-1.5 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-heading font-bold text-base sm:text-lg text-ink">
                    Version {v.version_label}
                  </span>
                  {hasTier && (
                    <ProficiencyBadge
                      tier={v.proficiency_tier}
                      label={v.proficiency_label}
                      showOrder
                      compact
                    />
                  )}
                  {hasTier && (
                    <span className="pill pill-muted text-[10px]">
                      {isMaster ? 'Master Set' : `Paraphrased Set #${v.variant_index}`}
                    </span>
                  )}
                  <span
                    className={`pill text-[10px] ${
                      isFinal ? 'pill-forest' : 'pill-ember'
                    }`}
                  >
                    {v.status}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-3 text-xs text-ink/70 font-mono">
                  <span>
                    Total Marks: <strong className="text-forest">{v.total_marks}</strong>
                  </span>
                  <span>•</span>
                  <span>
                    Questions: <strong className="text-ink">{v.question_count}</strong>
                  </span>
                  <span>•</span>
                  <span className="text-ink/50">
                    {new Date(v.created_at).toLocaleDateString()}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2 self-end sm:self-auto shrink-0">
                {isFinal && (
                  <Link
                    to={`/papers/${paperId}/versions/${v.id}/deliver`}
                    className="px-3.5 py-1.5 rounded-pill bg-ember text-white font-heading font-semibold text-xs hover:bg-ember/90 transition-colors"
                  >
                    Deliver →
                  </Link>
                )}
                <Link
                  to={`/papers/${paperId}/versions/${v.id}`}
                  className="px-3.5 py-1.5 rounded-pill bg-surface-muted border border-border text-ink font-heading font-semibold text-xs hover:bg-forest hover:text-white hover:border-forest transition-colors"
                >
                  Open Version →
                </Link>
              </div>
            </div>
          );
        })}

        {versions.length === 0 && (
          <div className="bg-surface border-2 border-dashed border-border rounded-card p-10 text-center space-y-3">
            <span className="pill pill-forest text-xs">Awaiting First Version</span>
            <h3 className="font-heading font-bold text-lg text-ink">
              No versions created yet for this paper
            </h3>
            <p className="text-xs text-ink/70 max-w-sm mx-auto">
              Configure questions or multi-tier paraphrased sets to build your first exam versions.
            </p>
            <Link
              to={`/papers/${paperId}/configure`}
              className="inline-block mt-2 px-5 py-2 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90"
            >
              Configure Questions Now →
            </Link>
          </div>
        )}
      </div>

      {/* Dispatched Class Batches & Tier Breakdown */}
      {batches.length > 0 && (
        <div className="pt-4 border-t border-border/80 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="font-heading font-bold text-base text-ink flex items-center gap-2">
                <Send className="w-4 h-4 text-forest" />
                <span>Dispatched Class Batches &amp; Tier Results</span>
              </h3>
              <p className="text-[11px] text-ink/60">
                Grouped online assignments and print packs for this paper
              </p>
            </div>
            <span className="pill pill-muted text-[10px]">
              {batches.length} Batch{batches.length === 1 ? '' : 'es'}
            </span>
          </div>

          <div className="space-y-2.5">
            {batches.map((b) => {
              const isOpen = expandedBatchKey === b.batch_key;
              return (
                <div
                  key={b.batch_key}
                  className="bg-surface border border-border rounded-card p-4 shadow-card space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`pill text-[10px] ${
                            b.mode === 'ONLINE' ? 'pill-lime' : 'pill-muted'
                          }`}
                        >
                          {b.mode}
                        </span>
                        {b.target_class_name && (
                          <span className="pill pill-grape text-[10px]">
                            Class {b.target_class_name}
                          </span>
                        )}
                        <span className="text-[11px] font-mono text-ink/65">
                          {b.deliveries_count} set{b.deliveries_count === 1 ? '' : 's'} •{' '}
                          {b.mode === 'ONLINE'
                            ? `${b.assigned_students_total} student(s) • ${b.attempts_submitted_total} submitted`
                            : 'Print Batch'}
                        </span>
                      </div>

                      {b.tiers.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {b.tiers.map((t) => (
                            <span
                              key={t.tier}
                              className="inline-flex items-center gap-1 text-[10px] font-mono px-2 py-0.5 rounded-pill bg-bg border border-border text-ink/80"
                            >
                              <strong className="text-forest">#{t.tier}</strong> {t.label} (
                              {t.sets_count} set{t.sets_count === 1 ? '' : 's'}
                              {b.mode === 'ONLINE' ? `, ${t.students_count} st` : ''})
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      {b.batch_id && (
                        <button
                          type="button"
                          onClick={() =>
                            void papersApi.exportTieredZip(paperId, {
                              batchId: b.batch_id || undefined,
                              includeKeys: true,
                            })
                          }
                          className="px-3 py-1 rounded-pill border border-border bg-bg text-ink text-[11px] font-heading font-semibold hover:border-forest inline-flex items-center gap-1 cursor-pointer"
                        >
                          <Download className="w-3 h-3 text-forest" />
                          <span>.zip</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedBatchKey(isOpen ? null : b.batch_key)
                        }
                        className="px-3 py-1 rounded-pill bg-surface-muted border border-border text-ink text-[11px] font-heading font-semibold hover:border-forest inline-flex items-center gap-1 cursor-pointer"
                      >
                        <span>{isOpen ? 'Hide Sets' : 'View Sets'}</span>
                        {isOpen ? (
                          <ChevronUp className="w-3 h-3" />
                        ) : (
                          <ChevronDown className="w-3 h-3" />
                        )}
                      </button>
                    </div>
                  </div>

                  {isOpen && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-2 border-t border-border/60">
                      {b.deliveries.map((d) => (
                        <div
                          key={d.id}
                          className="rounded-card bg-bg border border-border p-2.5 flex items-center justify-between gap-2 text-xs"
                        >
                          <div className="min-w-0">
                            <div className="font-heading font-semibold text-ink truncate">
                              Set {d.version_label}
                              {d.proficiency_tier ? ` (#${d.proficiency_tier} ${d.proficiency_label})` : ''}
                            </div>
                            <div className="text-[10px] font-mono text-ink/60">
                              {d.mode === 'ONLINE'
                                ? `${d.assigned_students_count} student(s) • ${d.attempts_submitted_count} submitted`
                                : 'Print sheet ready'}
                            </div>
                          </div>
                          {d.mode === 'ONLINE' ? (
                            <Link
                              to={`/deliveries/${d.id}/results`}
                              className="px-2.5 py-1 rounded-pill bg-ember text-white text-[11px] font-heading font-semibold hover:bg-ember/90 shrink-0"
                            >
                              Roster →
                            </Link>
                          ) : (
                            <Link
                              to={`/papers/${paperId}/versions/${d.paper_version}/print`}
                              className="px-2.5 py-1 rounded-pill bg-forest text-white text-[11px] font-heading font-semibold hover:bg-forest/90 shrink-0"
                            >
                              Print →
                            </Link>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
