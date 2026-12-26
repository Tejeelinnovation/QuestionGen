import React, { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertTriangle, ChevronDown, ChevronRight, FileSpreadsheet, Search } from 'lucide-react';
import { useAuth } from '../../../auth/AuthContext';
import { useBatchResults } from '../../../hooks/useBatchResults';
import { useToast } from '../../../context/ToastContext';
import { CustomSelect } from '../../../components/ui/custom-select';
import type { BatchRosterRow } from '../../../api/batchRoster';

export const BatchResultsRosterPageMobile: React.FC = () => {
  const { batchId = '' } = useParams<{ batchId: string }>();
  const { dashboardPath } = useAuth();
  const toast = useToast();
  const state = useBatchResults(batchId);
  const [openKey, setOpenKey] = useState<string | null>(null);

  if (state.isLoading && !state.roster) {
    return <div className="p-4 text-xs text-ink/60 font-body">Loading results...</div>;
  }
  if (state.error || !state.roster) {
    return (
      <div className="p-4 space-y-3 font-body">
        <div className="p-3 rounded-card border border-ember/30 bg-ember/10 text-ember text-xs">{state.error || 'Not found.'}</div>
        <Link to={dashboardPath} className="text-xs font-heading font-semibold text-forest">← Dashboard</Link>
      </div>
    );
  }

  const { roster } = state;
  const s = roster.summary;

  const renderCard = (r: BatchRosterRow) => (
    <div key={`${r.delivery_id}-${r.student_id}`} className="bg-surface border border-border rounded-card p-3 flex items-center justify-between gap-2">
      <div className="min-w-0 space-y-0.5">
        <div className="font-heading font-bold text-sm text-ink truncate">{r.full_name}</div>
        <div className="flex items-center gap-1.5 flex-wrap text-[10px]">
          <span className="px-2 py-0.5 rounded-pill bg-forest/10 text-forest font-semibold">
            {r.track_label}{roster.is_tiered ? ` · ${r.set_label}` : ''}
          </span>
          {r.needs_review_count > 0 && (
            <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-pill bg-amber-100 text-amber-800 font-semibold">
              <AlertTriangle className="w-2.5 h-2.5" /> Review
            </span>
          )}
        </div>
        <div className="text-[11px] font-mono text-ink/55">
          {r.status}{r.score !== null ? ` · ${r.score}/${r.max_score}` : ''}
        </div>
      </div>
      {r.attempt_id ? (
        <Link to={`/attempts/${r.attempt_id}/grade`} className="px-3 py-1.5 rounded-pill bg-forest text-white text-xs font-heading font-semibold shrink-0">
          {r.needs_review_count > 0 ? 'Review' : 'Open'}
        </Link>
      ) : (
        <span className="text-xs text-ink/40 shrink-0">—</span>
      )}
    </div>
  );

  return (
    <div className="p-4 pb-24 space-y-3 font-body">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <h1 className="font-heading font-bold text-lg text-ink truncate">{roster.paper_title}</h1>
          <p className="text-[11px] font-mono text-ink/60">{roster.available_tracks.length} {roster.is_tiered ? 'Tracks' : 'Versions'} · {s.evaluated_count}/{s.total_students_assigned} graded</p>
        </div>
        <button
          onClick={() => state.exportGradebook().then(() => toast.success('Exported.')).catch(() => toast.error('Export failed.'))}
          className="px-3 py-1.5 rounded-pill border border-emerald-300 bg-emerald-50 text-emerald-800 text-[11px] font-heading font-semibold shrink-0 flex items-center gap-1"
        >
          <FileSpreadsheet className="w-3.5 h-3.5" /> Excel
        </button>
      </div>

      <div className="flex gap-2 overflow-x-auto pb-1">
        {[
          { label: `All (${s.total_students_assigned})`, active: state.statusFilter === 'ALL' && !state.needsReviewOnly, onClick: () => state.resetFilters() },
          { label: `Review (${s.needs_review_count + s.failed_grading_jobs_count})`, active: state.needsReviewOnly, onClick: () => state.jumpToStatus('NEEDS_REVIEW', true) },
          { label: `Graded (${s.evaluated_count})`, active: state.statusFilter === 'EVALUATED', onClick: () => state.jumpToStatus('EVALUATED', true) },
          { label: `Pending (${s.not_started_count})`, active: state.statusFilter === 'NOT_STARTED', onClick: () => state.jumpToStatus('NOT_STARTED', true) },
        ].map((chip) => (
          <button
            key={chip.label}
            onClick={chip.onClick}
            className={`px-3 py-1 rounded-pill text-[11px] font-heading font-semibold whitespace-nowrap border ${
              chip.active ? 'bg-forest text-white border-forest' : 'bg-surface text-ink border-border'
            }`}
          >
            {chip.label}
          </button>
        ))}
      </div>

      <div className="relative">
        <Search className="w-3.5 h-3.5 text-ink/40 absolute left-3 top-1/2 -translate-y-1/2" />
        <input
          value={state.search}
          onChange={(e) => state.setSearch(e.target.value)}
          placeholder="Search student or track..."
          className="w-full pl-8 pr-3 py-2 text-xs rounded-pill border border-border bg-surface"
        />
      </div>

      <div className="grid grid-cols-2 gap-2">
        <CustomSelect
          value={state.tier || '__ALL__'}
          onChange={(v) => state.setTier(v === '__ALL__' ? '' : v)}
          triggerClassName="rounded-pill py-1.5 text-xs"
          options={[
            { value: '__ALL__', label: roster.is_tiered ? 'All Tracks' : 'All Versions' },
            ...roster.available_tracks.map((t) => ({ value: t.proficiency_tier !== null ? String(t.proficiency_tier) : t.label, label: t.label })),
          ]}
        />
        <button
          onClick={() => state.setViewMode(state.viewMode === 'grouped' ? 'flat' : 'grouped')}
          className="px-3 py-1.5 rounded-pill border border-border bg-surface text-xs font-heading font-semibold text-ink"
        >
          {state.viewMode === 'grouped' ? 'All Students' : 'By Track'}
        </button>
      </div>

      {state.viewMode === 'grouped' ? (
        <div className="space-y-2">
          {roster.groups.map((grp) => {
            const isOpen = openKey === grp.key || roster.groups.length === 1;
            return (
              <div key={grp.key} className="space-y-1.5">
                <button
                  onClick={() => setOpenKey(isOpen ? null : grp.key)}
                  className="w-full flex items-center justify-between px-3 py-2.5 rounded-card bg-bg border border-border text-xs font-heading font-bold text-ink"
                >
                  <span className="inline-flex items-center gap-1">
                    {isOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                    {grp.label}
                  </span>
                  <span className="font-mono text-ink/60">{grp.evaluated}/{grp.assigned}</span>
                </button>
                {isOpen && <div className="space-y-1.5">{grp.rows.map(renderCard)}</div>}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="space-y-1.5">{roster.rows.map(renderCard)}</div>
      )}
    </div>
  );
};
