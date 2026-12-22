import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Check, ClipboardPlus, Clock, FileText, XCircle } from 'lucide-react';
import { FRIENDLY_TIERS, type TierRequest } from '../../api/tierRequests';
import { CustomSelect } from '../../components/ui/custom-select';
import { getStaggerDelay, MOTION } from '../../lib/motion';
import { useTeacherRequests } from './useTeacherRequests';

const FILTERS = [
  { key: 'OPEN', label: 'Open Queue' },
  { key: 'PENDING', label: 'Pending' },
  { key: 'IN_EVALUATION', label: 'In Evaluation' },
  { key: 'APPROVED', label: 'Approved' },
  { key: 'REJECTED', label: 'Rejected' },
  { key: 'ALL', label: 'All' },
];

export const TeacherRequestsDesktop: React.FC = () => {
  const navigate = useNavigate();
  const {
    requests,
    selected,
    setSelectedId,
    statusFilter,
    setStatusFilter,
    loading,
    submitting,
    approve,
    reject,
    allowExam,
  } = useTeacherRequests();

  const [targetTier, setTargetTier] = useState<number>(3);
  const [comment, setComment] = useState('');
  const [cooldownDays, setCooldownDays] = useState<number>(7);

  useEffect(() => {
    if (selected) {
      setTargetTier(selected.requested_tier);
      setComment('');
      setCooldownDays(7);
    }
  }, [selected?.id, selected?.requested_tier]);

  const buildCustomEvalUrl = (req: TierRequest) =>
    `/papers/custom-eval?requestId=${req.id}&studentId=${req.student}&subject=${encodeURIComponent(req.subject)}&targetTier=${req.requested_tier}`;

  return (
    <div className="max-w-7xl mx-auto px-6 py-8 space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-heading text-4xl font-bold tracking-tight text-ink">
            Student Track Requests
          </h1>
          <p className="text-ink/60 mt-1">
            Review only requests routed to your assigned class & subject. Conduct custom evaluation exams or decide anytime.
          </p>
        </div>
        <Link
          to="/papers/custom-eval"
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-pill bg-forest text-white text-sm font-heading font-semibold active:scale-95 transition-transform duration-100"
        >
          <ClipboardPlus className="w-4 h-4" />
          New Custom Eval Paper
        </Link>
      </div>

      {/* Filter Pills */}
      <div className="flex flex-wrap gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setStatusFilter(f.key)}
            className={`px-4 py-1.5 rounded-pill text-xs font-heading font-semibold transition-colors cursor-pointer ${
              statusFilter === f.key
                ? 'bg-ink text-white'
                : 'bg-surface border border-border text-ink/70 hover:text-ink'
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>


      <div className="grid grid-cols-12 gap-6 items-start">
        {/* Left List */}
        <div className="col-span-5 space-y-3">
          {loading ? (
            [1, 2, 3].map((i) => <div key={i} className="h-24 rounded-card bg-surface border border-border animate-pulse" />)
          ) : requests.length === 0 ? (
            <div className="p-8 rounded-card bg-surface border border-border text-center text-sm text-ink/55">
              No requests in this view.
            </div>
          ) : (
            requests.map((req, idx) => (
              <button
                key={req.id}
                type="button"
                style={getStaggerDelay(idx)}
                onClick={() => setSelectedId(req.id)}
                className={`animate-card-enter w-full text-left p-4 rounded-card border transition-all cursor-pointer ${MOTION.hoverLift.className} ${
                  selected?.id === req.id
                    ? 'bg-surface border-forest ring-1 ring-forest/30'
                    : 'bg-surface border-border hover:border-ink/30'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-heading font-bold text-ink">{req.student_name}</p>
                    <p className="text-xs text-ink/55">
                      {req.class_name || 'No class'} · {req.subject}
                    </p>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-pill text-[11px] font-semibold ${
                      req.request_type === 'DOWNGRADE_REVIEW'
                        ? 'bg-ember/15 text-ember'
                        : req.request_type === 'HIGHER_TIER_CHALLENGE'
                          ? 'bg-grape/15 text-grape'
                          : 'bg-lime/70 text-ink'
                    }`}
                  >
                    {req.request_type === 'DOWNGRADE_REVIEW'
                      ? 'Support Review'
                      : req.request_type === 'HIGHER_TIER_CHALLENGE'
                        ? 'Challenge'
                        : 'Eligible'}
                  </span>
                </div>
                <div className="mt-3 flex items-center justify-between text-xs">
                  <span className="text-ink/70">
                    {req.current_label} → <strong className="text-forest">{req.requested_label}</strong>
                  </span>
                  <span className="font-mono text-ink/50">{req.status_display}</span>
                </div>
              </button>
            ))
          )}
        </div>

        {/* Right Detail Panel */}
        <div className="col-span-7">
          {!selected ? (
            <div className="p-12 rounded-lg bg-surface border border-border text-center text-ink/50 text-sm">
              Select a request on the left to review exams and make a decision.
            </div>
          ) : (
            <div className="bg-surface border border-border rounded-lg p-6 space-y-6">
              <div className="flex items-start justify-between gap-4 border-b border-border pb-4">
                <div>
                  <span className="text-xs font-mono uppercase tracking-wider text-ink/50">
                    {selected.request_type_display} · Routed via {selected.routing_source || 'ASSIGNED'}
                  </span>
                  <h2 className="font-heading text-2xl font-bold mt-1">{selected.student_name}</h2>
                  <p className="text-sm text-ink/60">
                    {selected.class_name || 'Unassigned Class'} · {selected.subject} · Currently{' '}
                    <strong>{selected.current_label}</strong> (Tier {selected.current_tier}) → Requested{' '}
                    <strong className="text-forest">{selected.requested_label}</strong> (Tier {selected.requested_tier})
                  </p>
                </div>
                <Link
                  to={buildCustomEvalUrl(selected)}
                  className="shrink-0 inline-flex items-center gap-1.5 px-4 py-2 rounded-pill bg-ink text-white text-xs font-heading font-semibold"
                >
                  <ClipboardPlus className="w-3.5 h-3.5" />
                  Conduct Custom Exam
                </Link>
              </div>

              {selected.student_note && (
                <div className="p-4 rounded-card bg-bg/60 text-sm text-ink/80">
                  <p className="text-xs font-semibold uppercase text-ink/50 mb-1">Student Note</p>
                  {selected.student_note}
                </div>
              )}

              {/* Evaluation Exams Attached */}
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h3 className="font-heading text-sm font-bold flex items-center gap-1.5">
                    <FileText className="w-4 h-4 text-forest" />
                    Evaluation Exams ({selected.evaluation_exams.length})
                  </h3>
                </div>
                {selected.evaluation_exams.length === 0 ? (
                  <p className="text-xs text-ink/50 border border-dashed border-border rounded-card p-4">
                    No evaluation exams attached yet. You can approve/reject now or assign one or more custom exams first.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {selected.evaluation_exams.map((ex) => (
                      <div key={ex.delivery_id} className="flex items-center justify-between p-3 rounded-card border border-border bg-bg/40 text-sm">
                        <div>
                          <p className="font-semibold">{ex.paper_title}</p>
                          <p className="text-xs text-ink/55">
                            {ex.version_tier_label ? `Track: ${ex.version_tier_label}` : 'Custom Mix'} ·{' '}
                            {ex.attempt_status || 'Not Started'}
                          </p>
                        </div>
                        <div className="text-right">
                          {ex.percentage !== null ? (
                            <span className="font-heading font-bold text-forest">
                              {ex.score}/{ex.max_score} ({ex.percentage}%)
                            </span>
                          ) : (
                            <span className="text-xs text-ink/50">Pending</span>
                          )}
                          {ex.attempt_id && (
                            <div>
                              <Link
                                to={`/attempts/${ex.attempt_id}/grade`}
                                className="text-xs font-semibold text-ember hover:underline"
                              >
                                View / Grade
                              </Link>
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Decision Controls */}
              {(selected.status === 'PENDING' || selected.status === 'IN_EVALUATION') && (
                <div className="border-t border-border pt-5 space-y-4">
                  <div className="grid grid-cols-2 gap-4">
                    <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                      New Tier (if approving — any tier)
                      <div className="mt-1">
                        <CustomSelect
                          value={targetTier}
                          onChange={(val) => setTargetTier(Number(val))}
                          options={FRIENDLY_TIERS.map((t) => ({
                            value: String(t.tier),
                            label: `Tier ${t.tier} — ${t.label}`,
                          }))}
                          triggerClassName="px-3 py-2.5 text-sm bg-bg/40"
                        />
                      </div>
                    </label>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                      Cooldown Days (if rejecting)
                      <div className="mt-1 flex items-center gap-2">
                        <Clock className="w-4 h-4 text-ink/40" />
                        <input
                          type="number"
                          min={0}
                          max={365}
                          value={cooldownDays}
                          onChange={(e) => setCooldownDays(Math.max(0, Number(e.target.value)))}
                          className="w-full px-3 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink"
                        />
                      </div>
                    </label>
                  </div>

                  <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                    Feedback / Comment
                    <textarea
                      rows={2}
                      value={comment}
                      onChange={(e) => setComment(e.target.value)}
                      placeholder="Explain your decision to the student."
                      className="mt-1 w-full px-3 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink"
                    />
                  </label>

                  {!selected.can_approve && selected.request_type === 'HIGHER_TIER_CHALLENGE' && (
                    <div className="p-3.5 rounded-card bg-grape/10 border border-grape/30 text-xs text-ink/80">
                      <strong className="text-grape">Challenge exam required before approval.</strong>{' '}
                      {selected.evaluation_exams.length === 0
                        ? `Allow ${selected.student_name} to take the Tier ${selected.requested_tier} (${selected.requested_label}) exam first, or reject with a cooldown.`
                        : `Waiting for ${selected.student_name} to complete and for you to grade at least one assigned challenge exam before approving.`}
                    </div>
                  )}

                  <div className="flex flex-wrap gap-3">
                    {selected.can_approve ? (
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => void approve(selected.id, targetTier, comment)}
                        className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-pill bg-forest text-white text-sm font-heading font-semibold active:scale-95 transition-transform duration-100 disabled:opacity-50 cursor-pointer"
                      >
                        <Check className="w-4 h-4" />
                        Approve to {FRIENDLY_TIERS.find((t) => t.tier === targetTier)?.label}
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={async () => {
                          const outcome = await allowExam(selected);
                          if (outcome === 'CUSTOM') navigate(buildCustomEvalUrl(selected));
                        }}
                        className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-pill bg-forest text-white text-sm font-heading font-semibold active:scale-95 transition-transform duration-100 disabled:opacity-50 cursor-pointer"
                      >
                        <ClipboardPlus className="w-4 h-4" />
                        {selected.source_paper_has_target_version
                          ? `Allow & Assign Tier ${selected.requested_tier} Exam`
                          : `Assign Custom Tier ${selected.requested_tier} Exam`}
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void reject(selected.id, cooldownDays, comment)}
                      className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-pill border border-ember text-ember text-sm font-heading font-semibold hover:bg-ember/10 active:scale-95 transition-transform duration-100 disabled:opacity-50 cursor-pointer"
                    >
                      <XCircle className="w-4 h-4" />
                      Reject ({cooldownDays}d cooldown)
                    </button>
                  </div>
                </div>
              )}

              {(selected.status === 'APPROVED' || selected.status === 'REJECTED') && (
                <div className="p-4 rounded-card bg-bg/60 border border-border text-sm space-y-1">
                  <p className="font-semibold">
                    Decision: {selected.status_display}
                    {selected.decision_label ? ` → ${selected.decision_label}` : ''}
                  </p>
                  {selected.teacher_comment && <p className="text-ink/70">{selected.teacher_comment}</p>}
                  {selected.cooldown_until && (
                    <p className="text-xs text-ember">
                      Cooldown active until {new Date(selected.cooldown_until).toLocaleDateString()} ({selected.cooldown_days} days)
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
