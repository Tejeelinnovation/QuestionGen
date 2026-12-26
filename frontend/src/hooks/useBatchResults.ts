import { useState, useEffect, useCallback } from 'react';
import { batchRosterApi, type BatchResultsRoster, type BatchRosterQuery } from '../api/batchRoster';

export function useBatchResults(batchId: string) {
  const [roster, setRoster] = useState<BatchResultsRoster | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isExporting, setIsExporting] = useState(false);

  const [tier, setTier] = useState<string>('');
  const [setFilter, setSetFilter] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [needsReviewOnly, setNeedsReviewOnly] = useState<boolean>(false);
  const [search, setSearch] = useState<string>('');
  const [sort, setSort] = useState<'roll_number' | 'name' | 'score' | 'track'>('roll_number');
  const [viewMode, setViewMode] = useState<'grouped' | 'flat'>('grouped');

  const fetchRoster = useCallback(async () => {
    if (!batchId) return;
    setIsLoading(true);
    setError(null);
    try {
      const q: BatchRosterQuery = {
        tier: tier || undefined,
        set: setFilter || undefined,
        status: statusFilter !== 'ALL' ? statusFilter : undefined,
        needs_review: needsReviewOnly || undefined,
        search: search.trim() || undefined,
        sort,
      };
      const data = await batchRosterApi.getBatchResults(batchId, q);
      setRoster(data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to load combined exam results.');
    } finally {
      setIsLoading(false);
    }
  }, [batchId, tier, setFilter, statusFilter, needsReviewOnly, search, sort]);

  useEffect(() => {
    const t = setTimeout(() => {
      fetchRoster();
    }, search ? 200 : 0);
    return () => clearTimeout(t);
  }, [fetchRoster, search]);

  const handleExport = useCallback(async () => {
    if (!batchId) return;
    setIsExporting(true);
    try {
      await batchRosterApi.exportBatchGradebook(batchId, sort);
    } finally {
      setIsExporting(false);
    }
  }, [batchId, sort]);

  const resetFilters = useCallback(() => {
    setTier('');
    setSetFilter('');
    setStatusFilter('ALL');
    setNeedsReviewOnly(false);
    setSearch('');
  }, []);

  const jumpToStatus = useCallback((nextStatus: string, forceFlat = false) => {
    setTier('');
    setSetFilter('');
    setNeedsReviewOnly(nextStatus === 'NEEDS_REVIEW');
    setStatusFilter(nextStatus === 'NEEDS_REVIEW' ? 'ALL' : nextStatus);
    if (forceFlat) setViewMode('flat');
  }, []);

  return {
    roster,
    isLoading,
    error,
    isExporting,
    tier,
    setTier,
    setFilter,
    setSetFilter,
    statusFilter,
    setStatusFilter,
    needsReviewOnly,
    setNeedsReviewOnly,
    search,
    setSearch,
    sort,
    setSort,
    viewMode,
    setViewMode,
    refresh: fetchRoster,
    exportGradebook: handleExport,
    resetFilters,
    jumpToStatus,
  };
}
