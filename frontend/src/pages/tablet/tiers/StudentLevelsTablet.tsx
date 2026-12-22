import React, { useState } from 'react';
import { ArrowUpRight, Clock, Send, Sparkles, X } from 'lucide-react';
import { FRIENDLY_TIERS } from '../../../api/tierRequests';
import { CustomSelect } from '../../../components/ui/custom-select';
import { getStaggerDelay, MOTION } from '../../../lib/motion';
import { useStudentLevels } from '../../tiers/useStudentLevels';

export const StudentLevelsTablet: React.FC = () => {
  const {
    subjectTiers,
    eligibleSubjects,
    requests,
    loading,
    submitting,
    error,
    notice,
    setError,
    requestUpgrade,
    requestChallenge,
    cancelRequest,
  } = useStudentLevels();

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [subject, setSubject] = useState('');
  const [attemptId, setAttemptId] = useState<number | ''>('');
  const [targetLabel, setTargetLabel] = useState('Focused');
  const [note, setNote] = useState('');

  const openChallenge = (subj?: string) => {
    const pick =
      eligibleSubjects.find((s) => subj && s.subject.toLowerCase() === subj.toLowerCase()) ||
      eligibleSubjects[0];
    if (pick) {
      setSubject(pick.subject);
      setAttemptId(pick.completed_exams[0]?.attempt_id ?? '');
      const next = FRIENDLY_TIERS.find((t) => t.tier > pick.current_tier);
      setTargetLabel(next?.label ?? 'Excellent');
    } else {
      setSubject('');
      setAttemptId('');
    }
    setNote('');
    setError(null);
    setDrawerOpen(true);
  };

  const selectedEligible = eligibleSubjects.find((s) => s.subject.toLowerCase() === subject.toLowerCase());
  const options = FRIENDLY_TIERS.filter((t) => t.tier > (selectedEligible?.current_tier ?? 1));

  return (
    <div className="px-6 py-6 space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill bg-lime/60 text-ink text-xs font-semibold mb-2">
            <Sparkles className="w-3 h-3" /> My Tracks
          </span>
          <h1 className="font-heading text-3xl font-bold tracking-tight">Subject Tracks</h1>
        </div>
        <button
          type="button"
          onClick={() => openChallenge(eligibleSubjects[0]?.subject)}
          className="px-4 py-3 rounded-pill bg-forest text-white text-sm font-heading font-semibold active:scale-95 transition-transform duration-100 cursor-pointer"
        >
          + Challenge
        </button>
      </div>

      {error && !drawerOpen && <div className="p-3.5 rounded-card bg-ember/10 text-ember text-sm">{error}</div>}
      {notice && <div className="p-3.5 rounded-card bg-forest/10 text-forest text-sm">{notice}</div>}

      {loading ? (
        <div className="grid grid-cols-2 gap-4">
          {[1, 2].map((i) => <div key={i} className="h-40 rounded-card bg-surface border border-border animate-pulse" />)}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-4">
          {subjectTiers.map((st, idx) => (
            <div
              key={st.id}
              style={getStaggerDelay(idx)}
              className={`animate-card-enter bg-surface border border-border rounded-card p-5 space-y-4 ${MOTION.touch.card.className}`}
            >
              <div className="flex items-start justify-between">
                <div>
                  <p className="text-xs font-mono text-ink/50 uppercase">{st.subject}</p>
                  <p className="font-heading text-2xl font-bold">{st.label}</p>
                </div>
                {st.eligible_for_upgrade && (
                  <span className="px-2.5 py-1 rounded-pill bg-lime text-ink text-xs font-semibold">Ready</span>
                )}
              </div>
              {st.in_cooldown && st.cooldown_until && (
                <p className="flex items-center gap-1.5 text-xs text-ember">
                  <Clock className="w-3.5 h-3.5" />
                  Until {new Date(st.cooldown_until).toLocaleDateString()}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                {st.eligible_for_upgrade && !st.active_request_id && !st.in_cooldown && (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void requestUpgrade(st.subject)}
                    className="flex-1 min-h-[44px] px-3 rounded-pill bg-forest text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer"
                  >
                    <Send className="w-3.5 h-3.5" /> Request {st.next_label}
                  </button>
                )}
                {!st.active_request_id && !st.in_cooldown && st.proficiency_tier < 10 && (
                  <button
                    type="button"
                    onClick={() => openChallenge(st.subject)}
                    className="flex-1 min-h-[44px] px-3 rounded-pill border border-border text-ink text-xs font-semibold inline-flex items-center justify-center gap-1 cursor-pointer"
                  >
                    <ArrowUpRight className="w-3.5 h-3.5" /> Challenge
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="space-y-3">
        <h2 className="font-heading text-lg font-bold">Requests</h2>
        <div className="grid grid-cols-2 gap-3">
          {requests.map((req) => (
            <div key={req.id} className="bg-surface border border-border rounded-card p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-sm">{req.subject}</span>
                <span className="text-xs px-2 py-0.5 rounded-pill bg-bg text-ink/70 font-semibold">
                  {req.status_display}
                </span>
              </div>
              <p className="text-xs text-ink/70">
                {req.current_label} → <strong className="text-forest">{req.requested_label}</strong>
              </p>
              {(req.status === 'PENDING' || req.status === 'IN_EVALUATION') && (
                <button
                  type="button"
                  onClick={() => void cancelRequest(req.id)}
                  className="text-xs text-ember font-semibold cursor-pointer"
                >
                  Cancel Request
                </button>
              )}
            </div>
          ))}
        </div>
      </div>

      {drawerOpen && (
        <div className="fixed inset-0 z-50 bg-ink/40 flex justify-end">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!subject || !attemptId) return;
              if (await requestChallenge(subject, targetLabel, note, Number(attemptId))) setDrawerOpen(false);
            }}
            className="w-full max-w-md h-full bg-surface border-l border-border p-6 flex flex-col gap-5 overflow-y-auto"
          >
            <div className="flex items-center justify-between">
              <h3 className="font-heading text-xl font-bold">Challenge Higher Track</h3>
              <button type="button" onClick={() => { setError(null); setDrawerOpen(false); }} className="p-2 rounded-pill hover:bg-bg cursor-pointer">
                <X className="w-5 h-5" />
              </button>
            </div>
            {error && (
              <div className="p-3 rounded-card border border-ember/40 bg-ember/10 text-ember text-xs font-medium">
                {error}
              </div>
            )}
            {eligibleSubjects.length === 0 ? (
              <div className="p-4 rounded-card bg-bg/60 border border-border text-sm text-ink/70">
                Complete an assigned exam first to request a higher track for a subject.
              </div>
            ) : (
              <>
                <CustomSelect
                  required
                  value={subject}
                  onChange={(val) => {
                    setSubject(val);
                    const match = eligibleSubjects.find((s) => s.subject === val);
                    setAttemptId(match?.completed_exams[0]?.attempt_id ?? '');
                    if (match) {
                      const next = FRIENDLY_TIERS.find((t) => t.tier > match.current_tier);
                      setTargetLabel(next?.label ?? 'Excellent');
                    }
                  }}
                  options={eligibleSubjects.map((s) => ({
                    value: s.subject,
                    label: s.assigned_teacher_name ? `${s.subject} — ${s.assigned_teacher_name}` : s.subject,
                  }))}
                  triggerClassName="px-4 py-3 text-sm bg-bg/40 min-h-[46px]"
                />
                {selectedEligible && (
                  <CustomSelect
                    required
                    value={attemptId}
                    onChange={(val) => setAttemptId(val ? Number(val) : '')}
                    options={selectedEligible.completed_exams.map((ex) => ({
                      value: String(ex.attempt_id),
                      label: `${ex.paper_title} (${ex.version_label})`,
                    }))}
                    triggerClassName="px-4 py-3 text-sm bg-bg/40 min-h-[46px]"
                  />
                )}
                <CustomSelect
                  value={targetLabel}
                  onChange={setTargetLabel}
                  searchable={false}
                  options={options.map((t) => ({ value: t.label, label: t.label }))}
                  triggerClassName="px-4 py-3 text-sm bg-bg/40 min-h-[46px]"
                />
                <textarea
                  rows={3}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Optional note for your teacher"
                  className="w-full px-4 py-3 rounded-card border border-border bg-bg/40 text-sm"
                />
                <button
                  type="submit"
                  disabled={submitting || !attemptId}
                  className="mt-auto min-h-[48px] rounded-pill bg-forest text-white font-heading font-semibold cursor-pointer disabled:opacity-50"
                >
                  {submitting ? 'Sending...' : 'Send Challenge Request'}
                </button>
              </>
            )}
          </form>
        </div>
      )}
    </div>
  );
};
