import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Check, ClipboardPlus, X, XCircle } from 'lucide-react';
import { FRIENDLY_TIERS } from '../../../api/tierRequests';
import { CustomSelect } from '../../../components/ui/custom-select';
import { useTeacherRequests } from '../../tiers/useTeacherRequests';

export const TeacherRequestsMobile: React.FC = () => {
  const navigate = useNavigate();
  const { requests, selected, setSelectedId, statusFilter, setStatusFilter, loading, submitting, approve, reject, allowExam } = useTeacherRequests();
  const [sheetOpen, setSheetOpen] = useState(false);
  const [targetTier, setTargetTier] = useState(3);
  const [cooldownDays, setCooldownDays] = useState(7);
  const [comment, setComment] = useState('');

  useEffect(() => {
    if (selected) {
      setTargetTier(selected.requested_tier);
      setCooldownDays(7);
      setComment('');
    }
  }, [selected?.id, selected?.requested_tier]);

  return (
    <div className="px-4 py-5 pb-24 space-y-4">
      <div className="flex items-center justify-between gap-2">
        <h1 className="font-heading text-2xl font-bold">Requests</h1>
        <Link to="/papers/custom-eval" className="px-3.5 py-2 rounded-pill bg-forest text-white text-xs font-semibold inline-flex items-center gap-1">
          <ClipboardPlus className="w-3.5 h-3.5" /> Custom Exam
        </Link>
      </div>

      <div className="flex gap-2 overflow-x-auto pb-1">
        {['OPEN', 'PENDING', 'IN_EVALUATION', 'APPROVED', 'REJECTED'].map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => setStatusFilter(s)}
            className={`shrink-0 px-3 py-1.5 rounded-pill text-[11px] font-semibold cursor-pointer ${
              statusFilter === s ? 'bg-ink text-white' : 'bg-surface border border-border text-ink/70'
            }`}
          >
            {s.replace('_', ' ')}
          </button>
        ))}
      </div>


      {loading ? (
        <div className="space-y-3">{[1, 2].map((i) => <div key={i} className="h-24 rounded-card bg-surface border border-border animate-pulse" />)}</div>
      ) : (
        <div className="space-y-3">
          {requests.map((req) => (
            <button
              key={req.id}
              type="button"
              onClick={() => { setSelectedId(req.id); setSheetOpen(true); }}
              className="w-full text-left bg-surface border border-border rounded-card p-4 space-y-1.5 cursor-pointer"
            >
              <div className="flex items-start justify-between">
                <p className="font-heading font-bold text-sm">{req.student_name}</p>
                <span className="text-[11px] px-2 py-0.5 rounded-pill bg-bg font-semibold">{req.status_display}</span>
              </div>
              <p className="text-xs text-ink/55">{req.class_name || 'No class'} · {req.subject}</p>
              <p className="text-xs">
                {req.current_label} → <strong className="text-forest">{req.requested_label}</strong>
              </p>
            </button>
          ))}
        </div>
      )}

      {sheetOpen && selected && (
        <div className="fixed inset-0 z-50 bg-surface p-5 flex flex-col gap-4 overflow-y-auto">
          <div className="flex items-center justify-between">
            <h2 className="font-heading text-lg font-bold">{selected.student_name}</h2>
            <button type="button" onClick={() => setSheetOpen(false)} className="p-2 rounded-pill bg-bg cursor-pointer"><X className="w-5 h-5" /></button>
          </div>
          <p className="text-xs text-ink/70">
            {selected.subject} · {selected.current_label} → <strong>{selected.requested_label}</strong>
          </p>
          <Link
            to={`/papers/custom-eval?requestId=${selected.id}&studentId=${selected.student}&subject=${encodeURIComponent(selected.subject)}&targetTier=${selected.requested_tier}`}
            className="min-h-[44px] rounded-pill bg-ink text-white text-sm font-semibold inline-flex items-center justify-center gap-2"
          >
            <ClipboardPlus className="w-4 h-4" /> Create Custom Exam
          </Link>
          {(selected.status === 'PENDING' || selected.status === 'IN_EVALUATION') && (
            <div className="space-y-3 border-t border-border pt-4">
              <CustomSelect
                value={targetTier}
                onChange={(val) => setTargetTier(Number(val))}
                options={FRIENDLY_TIERS.map((t) => ({ value: String(t.tier), label: `Tier ${t.tier} — ${t.label}` }))}
                triggerClassName="px-3 py-3 text-sm bg-bg/40 min-h-[46px]"
              />
              <input type="number" min={0} max={365} value={cooldownDays} onChange={(e) => setCooldownDays(Math.max(0, Number(e.target.value)))} placeholder="Cooldown days" className="w-full px-3 py-3 rounded-card border border-border bg-bg/40 text-sm" />
              <textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Feedback comment" className="w-full px-3 py-3 rounded-card border border-border bg-bg/40 text-sm" />
              {!selected.can_approve && selected.request_type === 'HIGHER_TIER_CHALLENGE' && (
                <p className="text-xs p-2.5 rounded-card bg-grape/10 text-ink/80">
                  Grade an assigned challenge exam before approving.
                </p>
              )}
              {selected.can_approve ? (
                <button type="button" disabled={submitting} onClick={async () => { if (await approve(selected.id, targetTier, comment)) setSheetOpen(false); }} className="w-full min-h-[44px] rounded-pill bg-forest text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer">
                  <Check className="w-4 h-4" /> Approve
                </button>
              ) : (
                <button
                  type="button"
                  disabled={submitting}
                  onClick={async () => {
                    const outcome = await allowExam(selected);
                    if (outcome === 'CUSTOM') {
                      setSheetOpen(false);
                      navigate(`/papers/custom-eval?requestId=${selected.id}&studentId=${selected.student}&subject=${encodeURIComponent(selected.subject)}&targetTier=${selected.requested_tier}`);
                    } else if (outcome === 'ASSIGNED') {
                      setSheetOpen(false);
                    }
                  }}
                  className="w-full min-h-[44px] rounded-pill bg-forest text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <ClipboardPlus className="w-4 h-4" /> Allow Tier {selected.requested_tier} Exam
                </button>
              )}
              <button type="button" disabled={submitting} onClick={async () => { if (await reject(selected.id, cooldownDays, comment)) setSheetOpen(false); }} className="w-full min-h-[44px] rounded-pill border border-ember text-ember text-sm font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer">
                <XCircle className="w-4 h-4" /> Reject ({cooldownDays}d cooldown)
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
