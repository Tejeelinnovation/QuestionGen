import React, { useState } from 'react';
import { Award, ArrowUpRight, Clock, Send, Sparkles, X } from 'lucide-react';
import { FRIENDLY_TIERS } from '../../api/tierRequests';
import { getStaggerDelay, MOTION } from '../../lib/motion';
import { useStudentLevels } from './useStudentLevels';

export const StudentLevelsDesktop: React.FC = () => {
  const {
    subjectTiers,
    requests,
    loading,
    submitting,
    error,
    notice,
    requestUpgrade,
    requestChallenge,
    cancelRequest,
  } = useStudentLevels();

  const [challengeOpen, setChallengeOpen] = useState(false);
  const [challengeSubject, setChallengeSubject] = useState('');
  const [challengeLabel, setChallengeLabel] = useState('Focused');
  const [challengeNote, setChallengeNote] = useState('');

  const openChallengeFor = (subject: string, currentTier: number) => {
    setChallengeSubject(subject);
    const next = FRIENDLY_TIERS.find((t) => t.tier > currentTier);
    setChallengeLabel(next?.label ?? 'Excellent');
    setChallengeNote('');
    setChallengeOpen(true);
  };

  const currentObj = subjectTiers.find(
    (s) => s.subject.toLowerCase() === challengeSubject.trim().toLowerCase(),
  );
  const availableTargets = FRIENDLY_TIERS.filter(
    (t) => t.tier > (currentObj?.proficiency_tier ?? 1),
  );

  const handleChallengeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challengeSubject.trim()) return;
    const ok = await requestChallenge(challengeSubject.trim(), challengeLabel, challengeNote);
    if (ok) setChallengeOpen(false);
  };

  return (
    <div className="max-w-7xl mx-auto px-6 py-8 space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-pill bg-lime/60 text-ink text-xs font-heading font-semibold mb-3">
            <Sparkles className="w-3.5 h-3.5" />
            My Progress Tracks
          </span>
          <h1 className="font-heading text-4xl font-bold tracking-tight text-ink">
            Subject Tracks & Requests
          </h1>
          <p className="text-ink/60 mt-1 max-w-2xl">
            Every subject moves at its own pace. When you are ready for the next track, send a
            request to your teacher for review — or challenge a higher track directly.
          </p>
        </div>
        <button
          type="button"
          onClick={() => openChallengeFor(subjectTiers[0]?.subject || '', subjectTiers[0]?.proficiency_tier || 1)}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-pill bg-forest text-white font-heading font-semibold text-sm active:scale-95 transition-transform duration-100 cursor-pointer"
        >
          <ArrowUpRight className="w-4 h-4" />
          Challenge a Higher Track
        </button>
      </div>

      {error && (
        <div className="p-4 rounded-card border border-ember/40 bg-ember/10 text-ember text-sm font-medium">
          {error}
        </div>
      )}
      {notice && (
        <div className="p-4 rounded-card border border-forest/30 bg-forest/10 text-forest text-sm font-medium">
          {notice}
        </div>
      )}

      {loading ? (
        <div className="grid grid-cols-3 gap-5">
          {[1, 2, 3].map((n) => (
            <div key={n} className="h-44 rounded-card bg-surface border border-border animate-pulse" />
          ))}
        </div>
      ) : subjectTiers.length === 0 ? (
        <div className="p-10 rounded-lg border border-border bg-surface text-center space-y-3">
          <Award className="w-10 h-10 text-forest mx-auto" />
          <h2 className="font-heading text-xl font-bold">No subject tracks yet</h2>
          <p className="text-sm text-ink/60 max-w-md mx-auto">
            Complete a single-subject exam to see your track here, or send a challenge request to your teacher.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          {subjectTiers.map((st, idx) => (
            <div
              key={st.id}
              style={getStaggerDelay(idx)}
              className={`animate-card-enter bg-surface border border-border rounded-card p-6 flex flex-col justify-between gap-5 ${MOTION.hoverLift.className} ${MOTION.touch.card.className}`}
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-xs font-mono uppercase tracking-wider text-ink/50">
                      {st.subject}
                    </p>
                    <h2 className="font-heading text-2xl font-bold text-ink mt-0.5">{st.label}</h2>
                  </div>
                  {st.eligible_for_upgrade && (
                    <span className="px-2.5 py-1 rounded-pill bg-lime text-ink text-xs font-heading font-semibold">
                      Ready!
                    </span>
                  )}
                </div>

                {st.assigned_teacher_name && (
                  <p className="text-xs text-ink/55">Teacher: {st.assigned_teacher_name}</p>
                )}

                {st.in_cooldown && st.cooldown_until && (
                  <div className="flex items-center gap-2 text-xs px-3 py-2 rounded-sm bg-ember/10 text-ember">
                    <Clock className="w-3.5 h-3.5 shrink-0" />
                    Next request available {new Date(st.cooldown_until).toLocaleDateString()}
                  </div>
                )}

                {st.eligible_for_upgrade && !st.active_request_id && (
                  <p className="text-sm text-forest font-medium">
                    You have earned the chance to request {st.next_label}!
                  </p>
                )}
                {st.active_request_id && (
                  <span className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-pill bg-grape/15 text-grape font-semibold">
                    Request {st.active_request_status?.replace('_', ' ')}
                  </span>
                )}
              </div>

              <div className="flex flex-wrap gap-2 pt-2 border-t border-border">
                {st.eligible_for_upgrade && !st.active_request_id && !st.in_cooldown && (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void requestUpgrade(st.subject)}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold active:scale-95 transition-transform duration-100 disabled:opacity-50 cursor-pointer"
                  >
                    <Send className="w-3.5 h-3.5" />
                    Request {st.next_label}
                  </button>
                )}
                {!st.active_request_id && !st.in_cooldown && st.proficiency_tier < 10 && (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => openChallengeFor(st.subject, st.proficiency_tier)}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-pill border border-border text-ink text-xs font-heading font-semibold hover:bg-bg active:scale-95 transition-transform duration-100 disabled:opacity-50 cursor-pointer"
                  >
                    <ArrowUpRight className="w-3.5 h-3.5" />
                    Challenge Higher Track
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Request History */}
      <section className="bg-surface border border-border rounded-lg overflow-hidden">
        <div className="px-6 py-4 border-b border-border flex items-center justify-between">
          <h2 className="font-heading text-lg font-bold">My Requests</h2>
          <span className="text-xs font-mono text-ink/50">{requests.length} total</span>
        </div>
        {requests.length === 0 ? (
          <div className="p-8 text-center text-sm text-ink/50">No requests submitted yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-bg/60 text-left text-xs uppercase tracking-wider text-ink/55">
                <tr>
                  <th className="px-6 py-3">Subject</th>
                  <th className="px-6 py-3">Type</th>
                  <th className="px-6 py-3">Track</th>
                  <th className="px-6 py-3">Status</th>
                  <th className="px-6 py-3">Teacher Note</th>
                  <th className="px-6 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {requests.map((req) => (
                  <tr key={req.id} className="hover:bg-bg/40">
                    <td className="px-6 py-4 font-semibold">{req.subject}</td>
                    <td className="px-6 py-4 text-ink/70">{req.request_type_display}</td>
                    <td className="px-6 py-4">
                      {req.current_label} → <span className="font-semibold text-forest">{req.requested_label}</span>
                    </td>
                    <td className="px-6 py-4">
                      <span
                        className={`px-2.5 py-1 rounded-pill text-xs font-semibold ${
                          req.status === 'APPROVED'
                            ? 'bg-forest/15 text-forest'
                            : req.status === 'REJECTED'
                              ? 'bg-ember/15 text-ember'
                              : req.status === 'IN_EVALUATION'
                                ? 'bg-grape/15 text-grape'
                                : 'bg-bg text-ink/70'
                        }`}
                      >
                        {req.status_display}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-ink/60 max-w-xs truncate">
                      {req.teacher_comment || (req.cooldown_until ? `Cooldown until ${new Date(req.cooldown_until).toLocaleDateString()}` : '—')}
                    </td>
                    <td className="px-6 py-4 text-right">
                      {(req.status === 'PENDING' || req.status === 'IN_EVALUATION') && (
                        <button
                          type="button"
                          disabled={submitting}
                          onClick={() => void cancelRequest(req.id)}
                          className="text-xs font-semibold text-ember hover:underline cursor-pointer"
                        >
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Challenge Modal */}
      {challengeOpen && (
        <div className="fixed inset-0 z-50 bg-ink/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleChallengeSubmit}
            className="w-full max-w-md bg-surface rounded-lg border border-border p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <h3 className="font-heading text-xl font-bold">Challenge a Higher Track</h3>
              <button
                type="button"
                onClick={() => setChallengeOpen(false)}
                className="p-1.5 rounded-pill hover:bg-bg cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-3">
              <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                Subject
                <input
                  required
                  value={challengeSubject}
                  onChange={(e) => setChallengeSubject(e.target.value)}
                  placeholder="e.g. Mathematics"
                  className="mt-1 w-full px-3.5 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink focus:outline-none focus:border-forest"
                />
              </label>
              <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                Target Track
                <select
                  value={challengeLabel}
                  onChange={(e) => setChallengeLabel(e.target.value)}
                  className="mt-1 w-full px-3.5 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink focus:outline-none focus:border-forest"
                >
                  {availableTargets.map((t) => (
                    <option key={t.tier} value={t.label}>
                      {t.label} — {t.description}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                Message for your teacher (optional)
                <textarea
                  rows={3}
                  value={challengeNote}
                  onChange={(e) => setChallengeNote(e.target.value)}
                  placeholder="Tell your teacher why you are ready for this challenge."
                  className="mt-1 w-full px-3.5 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink focus:outline-none focus:border-forest"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setChallengeOpen(false)}
                className="px-4 py-2 rounded-pill border border-border text-sm font-semibold cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-5 py-2 rounded-pill bg-forest text-white text-sm font-heading font-semibold active:scale-95 transition-transform duration-100 disabled:opacity-50 cursor-pointer"
              >
                {submitting ? 'Sending...' : 'Send Request'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
