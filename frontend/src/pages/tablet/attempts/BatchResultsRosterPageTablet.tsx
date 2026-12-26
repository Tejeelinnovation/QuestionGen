import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertTriangle, ChevronDown, ChevronRight, FileSpreadsheet, RefreshCw, Search } from 'lucide-react';
import { useAuth } from '../../../auth/AuthContext';
import { useBatchResults } from '../../../hooks/useBatchResults';
import { useToast } from '../../../context/ToastContext';
import { CustomSelect } from '../../../components/ui/custom-select';
import type { BatchRosterRow } from '../../../api/batchRoster';

export const BatchResultsRosterPageTablet: React.FC = () => {
  const { batchId = '' } = useParams<{ batchId: string }>();
  const { dashboardPath } = useAuth();
  const toast = useToast();
  const state = useBatchResults(batchId);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  if (state.isLoading && !state.roster) {
    return <div className="p-6 text-sm text-ink/60 font-body">Loading combined exam results...</div>;
  }
  if (state.error || !state.roster) {
    return (
      <div className="p-6 space-y-3 font-body">
        <div className="p-4 rounded-card border border-ember/30 bg-ember/10 text-ember text-sm">{state.error || 'Not found.'}</div>
        <Link to={dashboardPath} className="text-xs font-heading font-semibold text-forest">← Dashboard</Link>
      </div>
    );
  }

  const { roster } = state;
  const s = roster.summary;

  const renderCard = (r: BatchRosterRow) => (
    <div key={`${r.delivery_id}-${r.student_id}`} className="bg-surface border border-border rounded-card p-3.5 flex items-center justify-between gap-3">
      <div className="min-w-0 space-y-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-heading font-bold text-sm text-ink truncate">{r.full_name}</span>
          <span className="px-2 py-0.5 rounded-pill text-[10px] font-heading font-semibold bg-forest/10 text-forest">
            {r.track_label}{roster.is_tiered ? ` · ${r.set_label}` : ''}
          </span>
          {r.needs_review_count > 0 && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill text-[10px] font-semibold bg-amber-100 text-amber-800">
              <AlertTriangle className="w-3 h-3" /> Review
            </span>
          )}
        </div>
        <div className="text-[11px] font-mono text-ink/55">
          {r.roll_number ? `#${r.roll_number} · ` : ''}{r.status}
          {r.score !== null ? ` · ${r.score}/${r.max_score}` : ''}
        </div>
      </div>
      {r.attempt_id ? (
        <Link
          to={`/attempts/${r.attempt_id}/grade`}
          className="px-3 py-1.5 rounded-pill bg-forest text-white text-xs font-heading font-semibold shrink-0"
        >
          {r.needs_review_count > 0 ? 'Review' : 'Open'}
        </Link>
      ) : (
        <span className="text-[11px] text-ink/40 shrink-0">—</span>
      )}
    </div>
  );

  return (
    <div className="p-5 pb-20 space-y-4 font-body max-w-4xl mx-auto">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="font-heading font-bold text-2xl text-ink">{roster.paper_title}</h1>
          <p className="text-xs font-mono text-ink/60">
            {roster.available_tracks.length} {roster.is_tiered ? 'Tracks' : 'Versions'} · {roster.delivery_count} Sets · {roster.total_marks} Marks
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            onClick={() => state.exportGradebook().then(() => toast.success('Gradebook exported.')).catch(() => toast.error('Export failed.'))}
            className="px-3 py-1.5 rounded-pill border border-emerald-300 bg-emerald-50 text-emerald-800 text-xs font-heading font-semibold flex items-center gap-1"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" /> .xlsx
          </button>
          <button onClick={state.refresh} className="p-2 rounded-pill border border-border bg-surface">
            <RefreshCw className={`w-3.5 h-3.5 ${state.isLoading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-4 gap-2.5">
        {[
          { label: 'Assigned', val: s.total_students_assigned, action: () => state.resetFilters() },
          { label: 'Submitted', val: s.submitted_count + s.evaluated_count, action: () => state.jumpToStatus('SUBMITTED', true) },
          { label: 'Evaluated', val: s.evaluated_count, action: () => state.jumpToStatus('EVALUATED', true) },
          { label: 'Review', val: s.needs_review_count + s.failed_grading_jobs_count, action: () => state.jumpToStatus('NEEDS_REVIEW', true) },
        ].map((k) => (
          <button key={k.label} onClick={k.action} className="bg-surface border border-border rounded-card p-3 text-left">
            <div className="text-[10px] font-mono uppercase text-ink/50">{k.label}</div>
            <div className="font-heading font-bold text-xl text-ink">{k.val}</div>
          </button>
        ))}
      </div>

      <div className="grid grid-cols-3 gap-2">
        <div className="relative col-span-3">
          <Search className="w-4 h-4 text-ink/40 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={state.search}
            onChange={(e) => state.setSearch(e.target.value)}
            placeholder="Search student or track..."
            className="w-full pl-9 pr-3 py-2 text-xs rounded-pill border border-border bg-surface"
          />
        </div>
        <CustomSelect
          value={state.tier || '__ALL__'}
          onChange={(v) => state.setTier(v === '__ALL__' ? '' : v)}
          triggerClassName="rounded-pill py-1.5 text-xs"
          options={[
            { value: '__ALL__', label: roster.is_tiered ? 'All Tracks' : 'All Versions' },
            ...roster.available_tracks.map((t) => ({ value: t.proficiency_tier !== null ? String(t.proficiency_tier) : t.label, label: t.label })),
          ]}
        />
        <CustomSelect
          value={state.needsReviewOnly ? 'NEEDS_REVIEW' : state.statusFilter}
          onChange={(v) => {
            state.setNeedsReviewOnly(v === 'NEEDS_REVIEW');
            state.setStatusFilter(v === 'NEEDS_REVIEW' ? 'ALL' : v);
          }}
          searchable={false}
          triggerClassName="rounded-pill py-1.5 text-xs"
          options={[
            { value: 'ALL', label: 'All Statuses' },
            { value: 'NEEDS_REVIEW', label: 'Needs Review' },
            { value: 'EVALUATED', label: 'Evaluated' },
            { value: 'NOT_STARTED', label: 'Not Started' },
          ]}
        />
        <button
          onClick={() => state.setViewMode(state.viewMode === 'grouped' ? 'flat' : 'grouped')}
          className="px-3 py-1.5 rounded-pill border border-border bg-surface text-xs font-heading font-semibold text-ink"
        >
          {state.viewMode === 'grouped' ? 'View All' : 'Group by Track'}
        </button>
      </div>

      {state.viewMode === 'grouped' ? (
        <div className="space-y-3">
          {roster.groups.map((grp) => (
            <div key={grp.key} className="space-y-2">
              <button
                onClick={() => setCollapsed((p) => ({ ...p, [grp.key]: !p[grp.key] }))}
                className="w-full flex items-center justify-between px-3 py-2 rounded-card bg-bg border border-border text-xs font-heading font-bold text-ink"
              >
                <span className="inline-flex items-center gap-1.5">
                  {collapsed[grp.key] ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  {grp.label}
                </span>
                <span className="font-mono text-ink/60">{grp.evaluated}/{grp.assigned}</span>
              </button>
              {!collapsed[grp.key] && <div className="grid grid-cols-2 gap-2.5">{grp.rows.map(renderCard)}</div>}
            </div>
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-2.5">{roster.rows.map(renderCard)}</div>
      )}
    </div>
  );
};
