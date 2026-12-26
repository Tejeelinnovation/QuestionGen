import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  FileSpreadsheet,
  LayoutGrid,
  List,
  RefreshCw,
  Search,
} from 'lucide-react';
import { useAuth } from '../../auth/AuthContext';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { useBatchResults } from '../../hooks/useBatchResults';
import { useToast } from '../../context/ToastContext';
import { CustomSelect } from '../../components/ui/custom-select';
import { Skeleton, SkeletonTable } from '../../components/ui/skeleton';
import { BatchResultsRosterPageTablet } from '../tablet/attempts/BatchResultsRosterPageTablet';
import { BatchResultsRosterPageMobile } from '../mobile/attempts/BatchResultsRosterPageMobile';
import type { BatchRosterRow } from '../../api/batchRoster';

const StatusPill: React.FC<{ row: BatchRosterRow }> = ({ row }) => {
  if (row.failed_grading_jobs > 0) {
    return <span className="pill pill-ember text-[11px] font-semibold">Grading Failed</span>;
  }
  if (row.needs_review_count > 0) {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill text-[11px] font-semibold bg-amber-100 text-amber-800 border border-amber-300">
        <AlertTriangle className="w-3 h-3" />
        Review ({row.needs_review_count})
      </span>
    );
  }
  switch (row.status) {
    case 'EVALUATED':
      return <span className="pill pill-forest text-[11px] font-semibold">Evaluated</span>;
    case 'SUBMITTED':
      return <span className="pill pill-grape text-[11px] font-semibold">Submitted</span>;
    case 'IN_PROGRESS':
      return <span className="pill pill-ember text-[11px] font-semibold">In Progress</span>;
    default:
      return <span className="pill pill-muted text-[11px] font-semibold">Not Started</span>;
  }
};

const BatchResultsRosterDesktop: React.FC = () => {
  const { batchId = '' } = useParams<{ batchId: string }>();
  const { dashboardPath } = useAuth();
  const toast = useToast();
  const state = useBatchResults(batchId);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const toggleGroup = (key: string) =>
    setCollapsed((prev) => ({ ...prev, [key]: !prev[key] }));

  const onExport = async () => {
    try {
      await state.exportGradebook();
      toast.success('Combined gradebook exported (.xlsx).');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to export combined gradebook.');
    }
  };

  if (state.isLoading && !state.roster) {
    return (
      <div className="max-w-6xl mx-auto py-8 space-y-6 font-body">
        <Skeleton className="h-8 w-72" radius="sm" />
        <div className="bg-surface border border-border rounded-card p-6 shadow-card">
          <SkeletonTable rows={8} />
        </div>
      </div>
    );
  }

  if (state.error || !state.roster) {
    return (
      <div className="max-w-2xl mx-auto p-8 space-y-4 font-body">
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-sm">
          {state.error || 'Exam results not found.'}
        </div>
        <Link to={dashboardPath} className="text-xs font-heading font-semibold text-forest hover:underline">
          ← Return to Dashboard
        </Link>
      </div>
    );
  }

  const { roster } = state;
  const s = roster.summary;
  const hasFilters = Boolean(state.tier || state.setFilter || state.needsReviewOnly || state.search || state.statusFilter !== 'ALL');

  const renderRow = (r: BatchRosterRow) => (
    <tr key={`${r.delivery_id}-${r.student_id}`} className="border-t border-border/60 hover:bg-bg/60 transition-colors">
      <td className="px-4 py-3 text-xs font-mono text-ink/60">{r.roll_number || '—'}</td>
      <td className="px-4 py-3">
        <div className="font-heading font-semibold text-sm text-ink">{r.full_name}</div>
        <div className="text-[11px] font-mono text-ink/50">@{r.student_username}</div>
      </td>
      <td className="px-4 py-3">
        <span className="inline-flex items-center px-2.5 py-0.5 rounded-pill text-[11px] font-heading font-semibold bg-forest/10 text-forest border border-forest/20">
          {r.track_label}
        </span>
      </td>
      {roster.is_tiered && (
        <td className="px-4 py-3 text-xs font-mono text-ink/75">{r.set_label}</td>
      )}
      <td className="px-4 py-3"><StatusPill row={r} /></td>
      <td className="px-4 py-3 text-right font-mono text-sm font-bold text-ink">
        {r.score !== null ? (
          <span>
            {r.score} <span className="text-xs font-normal text-ink/50">/ {r.max_score}</span>
          </span>
        ) : (
          <span className="text-ink/40">—</span>
        )}
      </td>
      <td className="px-4 py-3 text-right">
        {r.attempt_id ? (
          <Link
            to={`/attempts/${r.attempt_id}/grade`}
            className="inline-flex items-center px-3 py-1.5 rounded-pill text-xs font-heading font-semibold bg-forest text-white hover:bg-forest-dark transition-colors"
          >
            {r.needs_review_count > 0 || r.ungraded_count > 0 ? 'Review & Grade' : 'View / Edit'}
          </Link>
        ) : (
          <span className="text-[11px] text-ink/40">Pending attempt</span>
        )}
      </td>
    </tr>
  );

  return (
    <div className="max-w-6xl mx-auto pb-16 font-body space-y-6">
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4 border-b border-border pb-4">
        <div className="space-y-1.5">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-pill bg-surface border border-border text-xs font-semibold text-forest">
            <span className="w-2 h-2 rounded-full bg-forest" />
            {roster.is_tiered ? 'Unified Multi-Track Results Hub' : 'Unified Random Versions Results Hub'}
          </div>
          <h1 className="font-heading font-bold text-3xl text-ink tracking-tight">
            {roster.paper_title}
          </h1>
          <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-ink/65">
            {roster.class_name && <span>{roster.class_name}</span>}
            {roster.class_name && <span>•</span>}
            <span>{roster.available_tracks.length} {roster.is_tiered ? 'Tracks' : 'Versions'}</span>
            <span>•</span>
            <span>{roster.delivery_count} Distributed Sets</span>
            <span>•</span>
            <span>{roster.total_marks} Total Marks</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={onExport}
            disabled={state.isExporting}
            className="px-3.5 py-2 text-xs font-heading font-semibold rounded-pill border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span>{state.isExporting ? 'Exporting...' : 'Export Combined (.xlsx)'}</span>
          </button>
          <button
            onClick={state.refresh}
            disabled={state.isLoading}
            className="px-3.5 py-2 text-xs font-heading font-semibold rounded-pill border border-border bg-surface text-ink hover:bg-bg cursor-pointer flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${state.isLoading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
          <Link
            to={dashboardPath}
            className="px-3.5 py-2 text-xs font-heading font-semibold rounded-pill bg-surface-muted border border-border text-ink hover:bg-ink hover:text-white transition-colors"
          >
            ← Dashboard
          </Link>
        </div>
      </div>

      {/* Clickable KPI Strip */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {[
          { label: 'Assigned', val: s.total_students_assigned, cls: 'text-ink', onClick: () => state.resetFilters() },
          { label: 'Submitted', val: s.submitted_count + s.evaluated_count, cls: 'text-grape', onClick: () => state.jumpToStatus('SUBMITTED', true) },
          { label: 'Evaluated', val: s.evaluated_count, cls: 'text-forest', onClick: () => state.jumpToStatus('EVALUATED', true) },
          { label: 'Needs Review', val: s.needs_review_count + s.failed_grading_jobs_count, cls: s.needs_review_count > 0 ? 'text-amber-700' : 'text-ink/50', onClick: () => state.jumpToStatus('NEEDS_REVIEW', true) },
          { label: 'Not Started', val: s.not_started_count, cls: 'text-ink/60', onClick: () => state.jumpToStatus('NOT_STARTED', true) },
        ].map((kpi) => (
          <button
            key={kpi.label}
            type="button"
            onClick={kpi.onClick}
            className="text-left bg-surface border border-border rounded-card p-4 shadow-card hover:border-forest transition-all cursor-pointer"
          >
            <div className="text-[11px] font-mono uppercase tracking-wider text-ink/50">{kpi.label}</div>
            <div className={`font-heading font-bold text-2xl mt-1 ${kpi.cls}`}>{kpi.val}</div>
          </button>
        ))}
      </div>

      {/* Smart Filter Bar */}
      <div className="bg-surface border border-border rounded-card p-4 shadow-card flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-ink/40 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={state.search}
            onChange={(e) => state.setSearch(e.target.value)}
            placeholder="Search student, roll no., or track..."
            className="w-full pl-9 pr-3 py-2 text-xs rounded-pill border border-border bg-bg focus:outline-none focus:border-forest"
          />
        </div>

        <CustomSelect
          value={state.tier || '__ALL__'}
          onChange={(v) => state.setTier(v === '__ALL__' ? '' : v)}
          className="w-[175px]"
          triggerClassName="rounded-pill py-1.5 text-xs font-heading font-semibold"
          options={[
            { value: '__ALL__', label: roster.is_tiered ? 'All Tracks' : 'All Versions' },
            ...roster.available_tracks.map((t) => ({
              value: t.proficiency_tier !== null ? String(t.proficiency_tier) : t.label,
              label: t.label,
            })),
          ]}
        />

        {roster.is_tiered && roster.available_sets.length > 1 && (
          <CustomSelect
            value={state.setFilter || '__ALL__'}
            onChange={(v) => state.setSetFilter(v === '__ALL__' ? '' : v)}
            searchable={false}
            className="w-[130px]"
            triggerClassName="rounded-pill py-1.5 text-xs font-heading font-semibold"
            options={[
              { value: '__ALL__', label: 'All Sets' },
              ...roster.available_sets.map((lbl) => ({ value: lbl, label: lbl })),
            ]}
          />
        )}

        <CustomSelect
          value={state.needsReviewOnly ? 'NEEDS_REVIEW' : state.statusFilter}
          onChange={(v) => {
            if (v === 'NEEDS_REVIEW') {
              state.setNeedsReviewOnly(true);
              state.setStatusFilter('ALL');
            } else {
              state.setNeedsReviewOnly(false);
              state.setStatusFilter(v);
            }
          }}
          searchable={false}
          className="w-[155px]"
          triggerClassName="rounded-pill py-1.5 text-xs font-heading font-semibold"
          options={[
            { value: 'ALL', label: 'All Statuses' },
            { value: 'NEEDS_REVIEW', label: 'Needs Review' },
            { value: 'UNGRADED', label: 'Ungraded' },
            { value: 'EVALUATED', label: 'Evaluated' },
            { value: 'SUBMITTED', label: 'Submitted' },
            { value: 'NOT_STARTED', label: 'Not Started' },
          ]}
        />

        <CustomSelect
          value={state.sort}
          onChange={(v) => state.setSort(v as any)}
          searchable={false}
          className="w-[155px]"
          triggerClassName="rounded-pill py-1.5 text-xs font-heading font-semibold"
          options={[
            { value: 'roll_number', label: 'Roll No.' },
            { value: 'name', label: 'Name (A → Z)' },
            { value: 'score', label: 'Highest Score' },
            { value: 'track', label: roster.is_tiered ? 'Track' : 'Version' },
          ]}
        />

        <div className="inline-flex rounded-pill bg-bg p-1 border border-border ml-auto">
          <button
            type="button"
            onClick={() => state.setViewMode('grouped')}
            className={`px-3 py-1 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1 cursor-pointer ${
              state.viewMode === 'grouped' ? 'bg-forest text-white' : 'text-ink/70'
            }`}
          >
            <LayoutGrid className="w-3.5 h-3.5" />
            <span>Grouped</span>
          </button>
          <button
            type="button"
            onClick={() => state.setViewMode('flat')}
            className={`px-3 py-1 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1 cursor-pointer ${
              state.viewMode === 'flat' ? 'bg-forest text-white' : 'text-ink/70'
            }`}
          >
            <List className="w-3.5 h-3.5" />
            <span>All Students</span>
          </button>
        </div>

        {hasFilters && (
          <button
            type="button"
            onClick={state.resetFilters}
            className="text-xs font-heading font-semibold text-ember hover:underline cursor-pointer"
          >
            Reset
          </button>
        )}
      </div>

      {/* Results Area */}
      {roster.rows.length === 0 ? (
        <div className="bg-surface border border-border rounded-card p-10 text-center text-sm text-ink/60">
          No students match the selected filters.
        </div>
      ) : state.viewMode === 'grouped' ? (
        <div className="space-y-3">
          {roster.groups.map((grp) => {
            const isClosed = Boolean(collapsed[grp.key]);
            return (
              <div key={grp.key} className="bg-surface border border-border rounded-card shadow-card overflow-hidden">
                <button
                  type="button"
                  onClick={() => toggleGroup(grp.key)}
                  className="w-full px-5 py-3.5 flex items-center justify-between gap-4 bg-bg/50 hover:bg-bg transition-colors cursor-pointer"
                >
                  <div className="flex items-center gap-3">
                    {isClosed ? <ChevronRight className="w-4 h-4 text-ink/60" /> : <ChevronDown className="w-4 h-4 text-ink/60" />}
                    <span className="font-heading font-bold text-base text-ink">{grp.label}</span>
                    {roster.is_tiered && grp.sets.length > 0 && (
                      <span className="text-[11px] font-mono text-ink/55">{grp.sets.join(', ')}</span>
                    )}
                    {grp.needs_review > 0 && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill text-[11px] font-semibold bg-amber-100 text-amber-800 border border-amber-300">
                        <AlertTriangle className="w-3 h-3" />
                        {grp.needs_review} to review
                      </span>
                    )}
                  </div>
                  <div className="text-xs font-mono text-ink/65">
                    {grp.evaluated}/{grp.assigned} evaluated
                  </div>
                </button>
                {!isClosed && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse">
                      <thead className="bg-surface text-[11px] font-mono uppercase text-ink/50 border-t border-border/60">
                        <tr>
                          <th className="px-4 py-2.5">Roll</th>
                          <th className="px-4 py-2.5">Student</th>
                          <th className="px-4 py-2.5">{roster.is_tiered ? 'Track' : 'Version'}</th>
                          {roster.is_tiered && <th className="px-4 py-2.5">Set</th>}
                          <th className="px-4 py-2.5">Status</th>
                          <th className="px-4 py-2.5 text-right">Score</th>
                          <th className="px-4 py-2.5 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody>{grp.rows.map(renderRow)}</tbody>
                    </table>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="bg-surface border border-border rounded-card shadow-card overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead className="bg-bg/60 text-[11px] font-mono uppercase text-ink/50">
              <tr>
                <th className="px-4 py-3">Roll</th>
                <th className="px-4 py-3">Student</th>
                <th className="px-4 py-3">{roster.is_tiered ? 'Track' : 'Version'}</th>
                {roster.is_tiered && <th className="px-4 py-3">Set</th>}
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Score</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody>{roster.rows.map(renderRow)}</tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export const BatchResultsRosterPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') return <BatchResultsRosterPageMobile />;
  if (breakpoint === 'tablet') return <BatchResultsRosterPageTablet />;
  return <BatchResultsRosterDesktop />;
};
