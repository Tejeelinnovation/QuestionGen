import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  Download,
  FileDown,
  Layers,
  Loader2,
  Send,
  Square,
} from 'lucide-react';
import { papersApi } from '../../../api/papers';
import { useToast } from '../../../context/ToastContext';
import { useBreakpoint } from '../../../hooks/useBreakpoint';
import { usePackExportJob } from '../../../hooks/usePackExportJob';
import { ExportPackProgressBanner } from './ExportPackProgressBanner';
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
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [exportFormat, setExportFormat] = useState<'pdf' | 'docx'>('pdf');
  const [includeKeysInPack, setIncludeKeysInPack] = useState<boolean>(true);
  const [downloadingSingleKey, setDownloadingSingleKey] = useState<string | null>(null);
  const [isFinalizingAll, setIsFinalizingAll] = useState(false);
  const [batches, setBatches] = useState<PaperDeliveryBatchItem[]>([]);
  const [expandedBatchKey, setExpandedBatchKey] = useState<string | null>(null);
  const { exportJob, isExporting: isExportingZip, startPackExport, cancelPackExport } =
    usePackExportJob(paperId);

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

  const visibleIds = useMemo(() => filteredVersions.map((v) => v.id), [filteredVersions]);

  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedIds.includes(id));

  const toggleVersionSelection = (versionId: number) => {
    setSelectedIds((prev) =>
      prev.includes(versionId) ? prev.filter((id) => id !== versionId) : [...prev, versionId]
    );
  };

  const toggleSelectVisible = () => {
    if (allVisibleSelected) {
      setSelectedIds((prev) => prev.filter((id) => !visibleIds.includes(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...visibleIds])));
    }
  };

  const handleDownloadPack = async () => {
    if (isExportingZip || versions.length === 0) return;
    const targetIds = selectedIds.length > 0 ? selectedIds : visibleIds;
    if (targetIds.length === 0) return;
    await startPackExport({
      format: exportFormat,
      versionIds: targetIds,
      includeKeys: includeKeysInPack,
      includeDrafts: true,
    });
  };

  const handleDownloadSinglePdf = async (
    versionId: number,
    target: 'paper' | 'answer-key'
  ) => {
    const key = `${versionId}-${target}`;
    if (downloadingSingleKey !== null) return;
    setDownloadingSingleKey(key);
    try {
      await papersApi.exportVersionPdf(paperId, versionId, { target });
      toast.success(target === 'answer-key' ? 'Downloaded Answer Key PDF.' : 'Downloaded Question Paper PDF.');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to export PDF.');
    } finally {
      setDownloadingSingleKey(null);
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
          {versions.length > 0 && (
            <button
              type="button"
              disabled={isExportingZip || (selectedIds.length === 0 && visibleIds.length === 0)}
              onClick={handleDownloadPack}
              className="px-3.5 py-1.5 rounded-pill border border-forest bg-forest/10 text-forest hover:bg-forest hover:text-white font-heading font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-60 transition-colors"
            >
              {isExportingZip ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Download className="w-3.5 h-3.5" />
              )}
              <span>
                {isExportingZip
                  ? 'Bundling ZIP...'
                  : selectedIds.length > 0
                  ? `Download Selected (${selectedIds.length}) ${exportFormat.toUpperCase()} .zip`
                  : selectedTierFilter !== 'ALL'
                  ? `Download Tier (${visibleIds.length}) ${exportFormat.toUpperCase()} .zip`
                  : `Download All (${visibleIds.length}) ${exportFormat.toUpperCase()} .zip`}
              </span>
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

      {/* Bulk Export Options & Multi-Select Toolbar (Responsive across Desktop / Tablet / Mobile) */}
      {versions.length > 0 && (
        <div className="bg-surface-muted/50 border border-border rounded-card p-2.5 sm:p-3 flex flex-wrap items-center justify-between gap-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={toggleSelectVisible}
              className="px-2.5 py-1.5 rounded-pill border border-border bg-surface text-ink hover:border-forest font-heading font-semibold text-[11px] inline-flex items-center gap-1.5 cursor-pointer min-h-[34px]"
            >
              {allVisibleSelected ? (
                <CheckSquare className="w-3.5 h-3.5 text-forest" />
              ) : (
                <Square className="w-3.5 h-3.5 text-ink/50" />
              )}
              <span>
                {allVisibleSelected
                  ? `Unselect Visible (${visibleIds.length})`
                  : `Select Visible (${visibleIds.length})`}
              </span>
            </button>

            {selectedIds.length > 0 && (
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className="px-2.5 py-1 rounded-pill text-[11px] font-heading font-semibold text-ember hover:underline cursor-pointer"
              >
                Clear ({selectedIds.length} selected)
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="inline-flex items-center border border-border rounded-pill overflow-hidden bg-surface">
              {(['pdf', 'docx'] as const).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => setExportFormat(fmt)}
                  className={`px-2.5 py-1 text-[11px] font-heading font-semibold uppercase cursor-pointer transition-colors ${
                    exportFormat === fmt
                      ? 'bg-forest text-white'
                      : 'text-ink/70 hover:bg-surface-muted'
                  }`}
                >
                  {fmt}
                </button>
              ))}
            </div>

            <label className="inline-flex items-center gap-1.5 text-[11px] font-heading font-medium text-ink/80 cursor-pointer">
              <input
                type="checkbox"
                checked={includeKeysInPack}
                onChange={(e) => setIncludeKeysInPack(e.target.checked)}
                className="accent-forest"
              />
              <span>Include Answer Keys</span>
            </label>
          </div>
        </div>
      )}

      {/* Live Low-RAM Export Progress Banner */}
      <ExportPackProgressBanner
        job={exportJob}
        isExporting={isExportingZip}
        onCancel={() => void cancelPackExport()}
      />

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
          const isChecked = selectedIds.includes(v.id);

          return (
            <div
              key={v.id}
              style={getStaggerDelay(Math.min(idx, 12), breakpoint === 'mobile')}
              className={`animate-card-enter bg-surface border rounded-card shadow-card hover:border-forest flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
                isChecked ? 'border-forest ring-1 ring-forest/20' : 'border-border'
              } ${
                breakpoint === 'mobile' ? 'p-3.5' : 'p-4 sm:p-5'
              } ${breakpoint === 'desktop' ? MOTION.hoverLift.className : MOTION.touch.card.className}`}
            >
              <div className="flex items-start gap-3 min-w-0">
                <button
                  type="button"
                  onClick={() => toggleVersionSelection(v.id)}
                  aria-label={`Select Version ${v.version_label} for bulk download`}
                  className="mt-1 p-1 rounded hover:bg-surface-muted text-forest shrink-0 cursor-pointer"
                >
                  {isChecked ? (
                    <CheckSquare className="w-4 h-4 text-forest" />
                  ) : (
                    <Square className="w-4 h-4 text-ink/35" />
                  )}
                </button>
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
              </div>

              <div className="flex flex-wrap items-center gap-1.5 sm:gap-2 self-end sm:self-auto shrink-0">
                <button
                  type="button"
                  disabled={downloadingSingleKey !== null}
                  onClick={() => void handleDownloadSinglePdf(v.id, 'paper')}
                  className="px-2.5 py-1.5 rounded-pill border border-border bg-bg text-ink hover:border-forest hover:text-forest font-heading font-semibold text-xs inline-flex items-center gap-1 cursor-pointer disabled:opacity-55 min-h-[34px]"
                  title="Download this question paper directly as PDF"
                >
                  {downloadingSingleKey === `${v.id}-paper` ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-forest" />
                  ) : (
                    <FileDown className="w-3.5 h-3.5 text-forest" />
                  )}
                  <span>PDF</span>
                </button>
                <button
                  type="button"
                  disabled={downloadingSingleKey !== null}
                  onClick={() => void handleDownloadSinglePdf(v.id, 'answer-key')}
                  className="px-2.5 py-1.5 rounded-pill border border-border bg-bg text-ink/80 hover:border-emerald-600 hover:text-emerald-700 font-heading font-semibold text-xs inline-flex items-center gap-1 cursor-pointer disabled:opacity-55 min-h-[34px]"
                  title="Download teacher Answer Key PDF for this set"
                >
                  {downloadingSingleKey === `${v.id}-answer-key` ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-emerald-700" />
                  ) : (
                    <Download className="w-3.5 h-3.5 text-emerald-700" />
                  )}
                  <span>Key PDF</span>
                </button>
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
                          disabled={isExportingZip}
                          onClick={() =>
                            void startPackExport({
                              format: exportFormat,
                              batchId: b.batch_id || undefined,
                              includeKeys: includeKeysInPack,
                            })
                          }
                          className="px-3 py-1 rounded-pill border border-border bg-bg text-ink text-[11px] font-heading font-semibold hover:border-forest inline-flex items-center gap-1 cursor-pointer disabled:opacity-55"
                        >
                          <Download className="w-3 h-3 text-forest" />
                          <span>{exportFormat.toUpperCase()} .zip</span>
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
