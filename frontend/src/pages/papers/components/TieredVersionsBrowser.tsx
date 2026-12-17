import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronRight,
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
import { AnswerLinesSelector } from '../../../components/papers/AnswerLinesSelector';
import { getProficiencyLabel } from '../../../constants/proficiencyTiers';
import { ProficiencyBadge } from '../../../components/users/ProficiencyBadge';
import { formatFriendlyVersionName } from '../../../utils/versionLabelUtils';
import { getStaggerDelay, MOTION } from '../../../lib/motion';
import type { Paper, PaperDeliveryBatchItem, PaperVersionSummary } from '../../../types';

interface TieredVersionsBrowserProps {
  paperId: number;
  versions: PaperVersionSummary[];
  canCreatePaper: boolean;
  onPaperUpdated: (updated: Paper) => void;
}

interface TierBucket {
  key: string;
  tier: number | null;
  label: string;
  items: PaperVersionSummary[];
  draftCount: number;
  finalizedCount: number;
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
  const [expandedTierKeys, setExpandedTierKeys] = useState<Record<string, boolean>>({});
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [exportFormat, setExportFormat] = useState<'pdf' | 'docx'>('pdf');
  const [includeKeysInPack, setIncludeKeysInPack] = useState<boolean>(true);
  const [linesPerMark, setLinesPerMark] = useState<number>(2);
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
    const legacyItems: PaperVersionSummary[] = [];
    for (const v of versions) {
      if (typeof v.proficiency_tier === 'number' && v.proficiency_tier >= 1) {
        const list = map.get(v.proficiency_tier) || [];
        list.push(v);
        map.set(v.proficiency_tier, list);
      } else {
        legacyItems.push(v);
      }
    }

    const sortByVariant = (a: PaperVersionSummary, b: PaperVersionSummary) =>
      (a.variant_index || 1) - (b.variant_index || 1) || a.id - b.id;

    const orderedTiers: TierBucket[] = Array.from(map.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([tier, rawItems]) => {
        const items = [...rawItems].sort(sortByVariant);
        const draftCount = items.filter((i) => i.status === 'DRAFT').length;
        return {
          key: `tier-${tier}`,
          tier,
          label: getProficiencyLabel(tier),
          items,
          draftCount,
          finalizedCount: items.length - draftCount,
        };
      });

    const legacyBucket: TierBucket | null =
      legacyItems.length > 0
        ? {
            key: 'legacy',
            tier: null,
            label: 'Standard Papers',
            items: legacyItems,
            draftCount: legacyItems.filter((i) => i.status === 'DRAFT').length,
            finalizedCount: legacyItems.filter((i) => i.status !== 'DRAFT').length,
          }
        : null;

    return { orderedTiers, legacyBucket };
  }, [versions]);

  const hasTieredVersions = tierGroups.orderedTiers.length > 0;

  const visibleBuckets = useMemo(() => {
    const all: TierBucket[] = [
      ...tierGroups.orderedTiers,
      ...(tierGroups.legacyBucket ? [tierGroups.legacyBucket] : []),
    ];
    if (selectedTierFilter === 'ALL') return all;
    if (selectedTierFilter === 'LEGACY') {
      return all.filter((b) => b.tier === null);
    }
    return all.filter((b) => b.tier === selectedTierFilter);
  }, [tierGroups, selectedTierFilter]);

  const filteredVersions = useMemo(
    () => visibleBuckets.flatMap((b) => b.items),
    [visibleBuckets]
  );

  const draftCountInScope = useMemo(
    () => filteredVersions.filter((v) => v.status === 'DRAFT').length,
    [filteredVersions]
  );

  const visibleIds = useMemo(() => filteredVersions.map((v) => v.id), [filteredVersions]);

  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedIds.includes(id));

  const isBucketExpanded = (bucket: TierBucket): boolean => {
    if (!hasTieredVersions) return true;
    if (typeof selectedTierFilter === 'number' && bucket.tier === selectedTierFilter) {
      return expandedTierKeys[bucket.key] !== false;
    }
    if (visibleBuckets.length === 1 && bucket.items.length <= 5) {
      return expandedTierKeys[bucket.key] !== false;
    }
    return Boolean(expandedTierKeys[bucket.key]);
  };

  const toggleBucketExpanded = (bucketKey: string, currentlyOpen: boolean) => {
    setExpandedTierKeys((prev) => ({
      ...prev,
      [bucketKey]: !currentlyOpen,
    }));
  };

  const allExpanded =
    visibleBuckets.length > 0 && visibleBuckets.every((b) => isBucketExpanded(b));

  const toggleExpandAll = () => {
    const targetOpen = !allExpanded;
    setExpandedTierKeys((prev) => {
      const next = { ...prev };
      for (const b of visibleBuckets) {
        next[b.key] = targetOpen;
      }
      return next;
    });
  };

  const toggleVersionSelection = (versionId: number) => {
    setSelectedIds((prev) =>
      prev.includes(versionId) ? prev.filter((id) => id !== versionId) : [...prev, versionId]
    );
  };

  const toggleBucketSelection = (bucket: TierBucket) => {
    const bucketIds = bucket.items.map((i) => i.id);
    const allBucketSelected = bucketIds.length > 0 && bucketIds.every((id) => selectedIds.includes(id));
    if (allBucketSelected) {
      setSelectedIds((prev) => prev.filter((id) => !bucketIds.includes(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...bucketIds])));
    }
  };

  const toggleSelectVisible = () => {
    if (allVisibleSelected) {
      setSelectedIds((prev) => prev.filter((id) => !visibleIds.includes(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...visibleIds])));
    }
  };

  const handleDownloadPack = async (overrideIds?: number[]) => {
    if (isExportingZip || versions.length === 0) return;
    const targetIds = overrideIds || (selectedIds.length > 0 ? selectedIds : visibleIds);
    if (targetIds.length === 0) return;
    await startPackExport({
      format: exportFormat,
      versionIds: targetIds,
      includeKeys: includeKeysInPack,
      includeDrafts: true,
      linesPerMark,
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
      await papersApi.exportVersionPdf(paperId, versionId, {
        target,
        linesPerMark,
      });
      toast.success(
        target === 'answer-key'
          ? 'Downloaded Answer Key PDF.'
          : `Downloaded Question Paper PDF (${linesPerMark === 0 ? 'Compact' : `${linesPerMark} lines/mk`}).`
      );
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to export PDF.');
    } finally {
      setDownloadingSingleKey(null);
    }
  };

  const handleFinalizeTierOrScope = async (tierOverride?: number) => {
    if (isFinalizingAll) return;
    setIsFinalizingAll(true);
    try {
      const targetTier =
        tierOverride !== undefined
          ? tierOverride
          : typeof selectedTierFilter === 'number'
          ? selectedTierFilter
          : undefined;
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
            <span>Generated Question Sets</span>
            {hasTieredVersions && (
              <span className="pill pill-grape text-[10px]">
                {tierGroups.orderedTiers.length} Tier{tierGroups.orderedTiers.length === 1 ? '' : 's'}
              </span>
            )}
          </h2>
          <p className="text-xs text-ink/60">
            Grouped by learning tier — click any tier below to view and download its sets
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
              onClick={() => void handleDownloadPack()}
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
              onClick={() => void handleFinalizeTierOrScope()}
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
        </div>
      </div>

      {/* Bulk Export Options, Universal Answer Lines & Multi-Select Toolbar */}
      {versions.length > 0 && (
        <div className="bg-surface-muted/50 border border-border rounded-card p-2.5 sm:p-3 flex flex-col gap-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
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
                    ? `Unselect All (${visibleIds.length})`
                    : `Select All (${visibleIds.length})`}
                </span>
              </button>

              {hasTieredVersions && visibleBuckets.length > 1 && (
                <button
                  type="button"
                  onClick={toggleExpandAll}
                  className="px-2.5 py-1.5 rounded-pill border border-border bg-surface text-ink/80 hover:border-forest font-heading font-semibold text-[11px] inline-flex items-center gap-1 cursor-pointer min-h-[34px]"
                >
                  {allExpanded ? (
                    <>
                      <ChevronUp className="w-3.5 h-3.5 text-forest" />
                      <span>Collapse All Tiers</span>
                    </>
                  ) : (
                    <>
                      <ChevronDown className="w-3.5 h-3.5 text-forest" />
                      <span>Expand All Tiers</span>
                    </>
                  )}
                </button>
              )}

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

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border/60">
            <AnswerLinesSelector
              value={linesPerMark}
              onChange={setLinesPerMark}
              compact={breakpoint === 'mobile'}
            />
            <span className="text-[10px] text-ink/55 font-mono">
              Applied to every PDF download &amp; bulk ZIP below
            </span>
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
            All Tiers ({versions.length})
          </button>

          {tierGroups.orderedTiers.map((tg) => (
            <button
              key={tg.key}
              type="button"
              onClick={() => {
                if (tg.tier !== null) {
                  setSelectedTierFilter(tg.tier);
                  setExpandedTierKeys((prev) => ({ ...prev, [tg.key]: true }));
                }
              }}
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
              <span className="font-mono text-[10px] opacity-80">({tg.items.length})</span>
            </button>
          ))}

          {tierGroups.legacyBucket && (
            <button
              type="button"
              onClick={() => setSelectedTierFilter('LEGACY')}
              className={`px-3 py-1.5 rounded-pill border text-xs font-heading font-semibold whitespace-nowrap cursor-pointer transition-colors ${
                selectedTierFilter === 'LEGACY'
                  ? 'bg-forest text-white border-forest'
                  : 'bg-surface border-border text-ink/75 hover:border-forest'
              }`}
            >
              Standard ({tierGroups.legacyBucket.items.length})
            </button>
          )}
        </div>
      )}

      {/* Collapsible Tier Accordion Cards -> Responsive Set Grid Inside */}
      {versions.length === 0 ? (
        <div className="bg-surface border-2 border-dashed border-border rounded-card p-10 text-center space-y-3">
          <span className="pill pill-forest text-xs">Awaiting First Version</span>
          <h3 className="font-heading font-bold text-lg text-ink">
            No versions created yet for this paper
          </h3>
          <p className="text-xs text-ink/70 max-w-sm mx-auto">
            Configure questions or multi-tier sets to build your first exam versions.
          </p>
          <Link
            to={`/papers/${paperId}/configure`}
            className="inline-block mt-2 px-5 py-2 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90"
          >
            Configure Questions Now →
          </Link>
        </div>
      ) : (
        <div className="space-y-3">
          {visibleBuckets.map((bucket, bucketIdx) => {
            const isOpen = isBucketExpanded(bucket);
            const bucketIds = bucket.items.map((i) => i.id);
            const allBucketChecked =
              bucketIds.length > 0 && bucketIds.every((id) => selectedIds.includes(id));
            const someBucketChecked =
              !allBucketChecked && bucketIds.some((id) => selectedIds.includes(id));
            const sampleMarks = bucket.items[0]?.total_marks;
            const sampleQs = bucket.items[0]?.question_count;

            return (
              <div
                key={bucket.key}
                style={getStaggerDelay(Math.min(bucketIdx, 10), breakpoint === 'mobile')}
                className="animate-card-enter bg-surface border border-border rounded-card shadow-card overflow-hidden transition-colors hover:border-forest/60"
              >
                {/* Accordion Header (Compact summary for this Tier) */}
                {hasTieredVersions && (
                  <div className="p-3 sm:p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5 bg-surface">
                    <div className="flex items-start sm:items-center gap-2 sm:gap-2.5 min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => toggleBucketSelection(bucket)}
                        aria-label={`Select all sets in ${bucket.label}`}
                        className="mt-0.5 sm:mt-0 p-1 rounded hover:bg-surface-muted text-forest shrink-0 cursor-pointer"
                      >
                        {allBucketChecked ? (
                          <CheckSquare className="w-4 h-4 text-forest" />
                        ) : someBucketChecked ? (
                          <CheckSquare className="w-4 h-4 text-ember" />
                        ) : (
                          <Square className="w-4 h-4 text-ink/35" />
                        )}
                      </button>

                      <button
                        type="button"
                        onClick={() => toggleBucketExpanded(bucket.key, isOpen)}
                        className="flex items-start sm:items-center gap-2 sm:gap-2.5 min-w-0 flex-1 text-left cursor-pointer group"
                      >
                        <span className="mt-0.5 sm:mt-0 w-7 h-7 rounded-full bg-bg border border-border flex items-center justify-center text-ink/70 group-hover:border-forest group-hover:text-forest shrink-0 transition-colors">
                          {isOpen ? (
                            <ChevronDown className="w-4 h-4" />
                          ) : (
                            <ChevronRight className="w-4 h-4" />
                          )}
                        </span>

                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
                            {bucket.tier ? (
                              <ProficiencyBadge
                                tier={bucket.tier}
                                label={bucket.label}
                                showOrder
                                compact={breakpoint === 'mobile'}
                              />
                            ) : (
                              <span className="font-heading font-bold text-sm text-ink">
                                {bucket.label}
                              </span>
                            )}
                            <span className="pill pill-forest text-[10px]">
                              {bucket.items.length} Set{bucket.items.length === 1 ? '' : 's'}
                            </span>
                            {bucket.draftCount > 0 ? (
                              <span className="pill pill-ember text-[10px]">
                                {bucket.draftCount} Draft
                              </span>
                            ) : (
                              <span className="pill pill-muted text-[10px]">
                                All Finalized
                              </span>
                            )}
                          </div>
                          {sampleMarks !== undefined && (
                            <div className="text-[11px] font-mono text-ink/60">
                              {sampleMarks} Marks • {sampleQs} Questions per set
                            </div>
                          )}
                        </div>
                      </button>
                    </div>

                    {/* Tier-level Quick Actions */}
                    <div className="flex flex-wrap items-center justify-end gap-1.5 shrink-0 w-full sm:w-auto pt-2 sm:pt-0 border-t border-border/50 sm:border-t-0">
                      <button
                        type="button"
                        disabled={isExportingZip}
                        onClick={() => void handleDownloadPack(bucketIds)}
                        className="px-2.5 py-1.5 rounded-pill border border-border bg-bg text-ink hover:border-forest hover:text-forest font-heading font-semibold text-[11px] inline-flex items-center gap-1 cursor-pointer disabled:opacity-55 min-h-[32px]"
                        title={`Download all ${bucket.items.length} sets for ${bucket.label}`}
                      >
                        <Download className="w-3 h-3 text-forest" />
                        <span>Tier {exportFormat.toUpperCase()} .zip</span>
                      </button>

                      {canCreatePaper && bucket.draftCount > 0 && bucket.tier !== null && (
                        <button
                          type="button"
                          disabled={isFinalizingAll}
                          onClick={() => void handleFinalizeTierOrScope(bucket.tier!)}
                          className="px-2.5 py-1.5 rounded-pill bg-forest text-white hover:bg-forest/90 font-heading font-semibold text-[11px] inline-flex items-center gap-1 cursor-pointer disabled:opacity-55 min-h-[32px]"
                        >
                          <CheckCircle2 className="w-3 h-3 text-lime" />
                          <span>Finalize</span>
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() => toggleBucketExpanded(bucket.key, isOpen)}
                        className="px-3 py-1.5 rounded-pill bg-surface-muted border border-border text-ink font-heading font-semibold text-[11px] hover:border-forest cursor-pointer min-h-[32px]"
                      >
                        {isOpen ? 'Hide Sets' : `Open ${bucket.items.length} Sets`}
                      </button>
                    </div>
                  </div>
                )}

                {/* Expanded Sets Grid (2 columns on Desktop/Tablet, 1 on Mobile) */}
                {isOpen && (
                  <div
                    className={`${
                      hasTieredVersions ? 'border-t border-border/70 bg-bg/45 p-3 sm:p-4' : 'p-0'
                    }`}
                  >
                    <div
                      className={`grid gap-2.5 ${
                        breakpoint === 'mobile'
                          ? 'grid-cols-1'
                          : 'grid-cols-1 md:grid-cols-2'
                      }`}
                    >
                      {bucket.items.map((v) => {
                        const isFinal = v.status === 'FINALIZED';
                        const isChecked = selectedIds.includes(v.id);
                        const friendly = formatFriendlyVersionName(v);

                        return (
                          <div
                            key={v.id}
                            className={`bg-surface border rounded-card p-3.5 flex flex-col justify-between gap-3 transition-all ${
                              isChecked
                                ? 'border-forest ring-1 ring-forest/20'
                                : 'border-border hover:border-forest/70'
                            } ${breakpoint === 'desktop' ? MOTION.hoverLift.className : MOTION.touch.card.className}`}
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="flex items-start gap-2.5 min-w-0">
                                <button
                                  type="button"
                                  onClick={() => toggleVersionSelection(v.id)}
                                  aria-label={`Select ${friendly.displayName} for bulk download`}
                                  className="mt-0.5 p-0.5 rounded hover:bg-surface-muted text-forest shrink-0 cursor-pointer"
                                >
                                  {isChecked ? (
                                    <CheckSquare className="w-4 h-4 text-forest" />
                                  ) : (
                                    <Square className="w-4 h-4 text-ink/35" />
                                  )}
                                </button>
                                <div className="min-w-0 space-y-1">
                                  <div className="font-heading font-bold text-sm text-ink truncate">
                                    {friendly.displayName}
                                  </div>
                                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink/65 font-mono">
                                    <span>
                                      <strong className="text-forest">{v.total_marks}</strong> Marks
                                    </span>
                                    <span>•</span>
                                    <span>{v.question_count} Qs</span>
                                    <span>•</span>
                                    <span>{new Date(v.created_at).toLocaleDateString()}</span>
                                  </div>
                                </div>
                              </div>

                              <span
                                className={`pill text-[9px] shrink-0 ${
                                  isFinal ? 'pill-forest' : 'pill-ember'
                                }`}
                              >
                                {v.status}
                              </span>
                            </div>

                            <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-border/50">
                              <button
                                type="button"
                                disabled={downloadingSingleKey !== null}
                                onClick={() => void handleDownloadSinglePdf(v.id, 'paper')}
                                className="px-2.5 py-1 rounded-pill border border-border bg-bg text-ink hover:border-forest hover:text-forest font-heading font-semibold text-[11px] inline-flex items-center gap-1 cursor-pointer disabled:opacity-55 min-h-[32px]"
                                title={`Download ${friendly.displayName} PDF`}
                              >
                                {downloadingSingleKey === `${v.id}-paper` ? (
                                  <Loader2 className="w-3 h-3 animate-spin text-forest" />
                                ) : (
                                  <FileDown className="w-3 h-3 text-forest" />
                                )}
                                <span>PDF</span>
                              </button>
                              <button
                                type="button"
                                disabled={downloadingSingleKey !== null}
                                onClick={() => void handleDownloadSinglePdf(v.id, 'answer-key')}
                                className="px-2.5 py-1 rounded-pill border border-border bg-bg text-ink/80 hover:border-emerald-600 hover:text-emerald-700 font-heading font-semibold text-[11px] inline-flex items-center gap-1 cursor-pointer disabled:opacity-55 min-h-[32px]"
                                title={`Download ${friendly.displayName} Answer Key PDF`}
                              >
                                {downloadingSingleKey === `${v.id}-answer-key` ? (
                                  <Loader2 className="w-3 h-3 animate-spin text-emerald-700" />
                                ) : (
                                  <Download className="w-3 h-3 text-emerald-700" />
                                )}
                                <span>Key PDF</span>
                              </button>
                              {isFinal && (
                                <Link
                                  to={`/papers/${paperId}/versions/${v.id}/deliver`}
                                  className="px-2.5 py-1 rounded-pill bg-ember text-white font-heading font-semibold text-[11px] hover:bg-ember/90 transition-colors min-h-[32px] inline-flex items-center"
                                >
                                  Deliver →
                                </Link>
                              )}
                              <Link
                                to={`/papers/${paperId}/versions/${v.id}`}
                                className="ml-auto px-2.5 py-1 rounded-pill bg-surface-muted border border-border text-ink font-heading font-semibold text-[11px] hover:bg-forest hover:text-white hover:border-forest transition-colors min-h-[32px] inline-flex items-center"
                              >
                                Open →
                              </Link>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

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
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5">
                    <div className="min-w-0 space-y-1">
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

                    <div className="flex flex-wrap items-center justify-end gap-2 shrink-0 w-full sm:w-auto pt-2 sm:pt-0 border-t border-border/50 sm:border-t-0">
                      {b.batch_id && (
                        <button
                          type="button"
                          disabled={isExportingZip}
                          onClick={() =>
                            void startPackExport({
                              format: exportFormat,
                              batchId: b.batch_id || undefined,
                              includeKeys: includeKeysInPack,
                              linesPerMark,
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
                      {b.deliveries.map((d) => {
                        const friendly = formatFriendlyVersionName(d);
                        return (
                          <div
                            key={d.id}
                            className="rounded-card bg-bg border border-border p-2.5 flex items-center justify-between gap-2 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="font-heading font-semibold text-ink truncate">
                                {friendly.displayName}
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
                        );
                      })}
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
