import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { deliveriesApi } from '../../../api/deliveries';
import { attemptsApi } from '../../../api/attempts';
import { useAuth } from '../../../auth/AuthContext';
import { ProficiencyBadge } from '../../../components/users/ProficiencyBadge';
import { TierChallengeProgressCard } from '../../../components/users/TierChallengeProgressCard';
import type { Delivery } from '../../../types';
import { getStaggerDelay, MOTION } from '../../../lib/motion';
import { BookOpen, Clock, ArrowRight, Award, FileDown, Loader2 } from 'lucide-react';
import { SkeletonDeliveriesList } from '../../../components/ui/skeleton';

export const StudentDashboardMobile: React.FC = () => {
  const { user } = useAuth();
  const [deliveries, setDeliveries] = useState<Delivery[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<number | null>(null);

  const handleDownloadPdf = async (attemptId: number) => {
    if (downloadingId !== null) return;
    setDownloadingId(attemptId);
    try {
      await attemptsApi.downloadScorecardPdf(attemptId);
    } catch (err: any) {
      console.error('Failed to download scorecard PDF:', err);
    } finally {
      setDownloadingId(null);
    }
  };

  useEffect(() => {
    const fetchDeliveries = async () => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const data = await deliveriesApi.getDeliveries();
        setDeliveries(data);
      } catch (err: any) {
        setErrorMessage(
          err.response?.data?.detail || 'Failed to load assigned tests.'
        );
      } finally {
        setIsLoading(false);
      }
    };

    fetchDeliveries();
  }, []);

  const completedCount = deliveries.filter(
    (d) => d.my_attempt && (d.my_attempt.status === 'SUBMITTED' || d.my_attempt.status === 'EVALUATED')
  ).length;

  const pendingCount = deliveries.length - completedCount;

  return (
    <div className="space-y-5 font-body">
      {/* ── Top Header ── */}
      <div className="space-y-1.5 border-b border-border pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-pill bg-surface border border-border text-[11px] font-semibold text-ink">
            <BookOpen className="w-3 h-3 text-forest" />
            Student Testing Desk
          </div>
          {user && (
            <ProficiencyBadge
              tier={user.proficiency_tier}
              label={user.proficiency_label}
              compact
            />
          )}
        </div>
        <h1 className="font-heading font-bold text-2xl text-ink tracking-tight">
          Assigned Assessments
        </h1>
        <p className="text-xs text-ink/70">
          Complete your online examinations and review instant test score reports.
        </p>
      </div>

      {errorMessage && (
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3 text-xs font-medium">
          {errorMessage}
        </div>
      )}

      {/* ── Prominent Headline Stat Block ── */}
      <div className="p-4 rounded-card bg-surface border border-border shadow-card space-y-3">
        <div className="flex items-baseline justify-between">
          <div className="flex items-baseline gap-2">
            <span className="font-heading font-bold text-4xl text-forest tracking-tight">
              {pendingCount}
            </span>
            <span className="font-heading font-semibold text-sm text-ink/80">
              Assessment{pendingCount === 1 ? '' : 's'} Ready
            </span>
          </div>
          <span className="pill pill-lime text-xs">
            {completedCount} Completed
          </span>
        </div>

        <div className="pt-2 border-t border-border/60 text-xs text-ink/60">
          Total Assigned Tests: {deliveries.length}
        </div>
      </div>

      {user && <TierChallengeProgressCard user={user} compact />}

      {/* ── Main Delivery Cards List ── */}
      <div className="space-y-3">
        {isLoading ? (
          <SkeletonDeliveriesList count={2} />
        ) : errorMessage ? (
          <div className="p-3 text-xs text-ember bg-ember/10 border border-ember/20 rounded-card font-medium">
            {errorMessage}
          </div>
        ) : deliveries.length === 0 ? (
          <div className="p-6 text-center text-xs text-ink/60 bg-surface border border-border rounded-card">
            No tests assigned to you at this time. Check back later!
          </div>
        ) : (
          deliveries.map((d, idx) => {
            const myAttempt = d.my_attempt;
            const isEvaluated = myAttempt && myAttempt.status === 'EVALUATED';
            const isSubmitted = myAttempt && myAttempt.status === 'SUBMITTED';
            const isInProgress = myAttempt && myAttempt.status === 'IN_PROGRESS';

            let statusPillText = 'Ready to Take';
            let statusPillClass = 'pill-ember';

            if (isEvaluated) {
              statusPillText = `Evaluated (${myAttempt.score}/${myAttempt.max_score})`;
              statusPillClass = 'pill-forest';
            } else if (isSubmitted) {
              statusPillText = 'Under Evaluation';
              statusPillClass = 'pill-ember';
            } else if (isInProgress) {
              statusPillText = 'In Progress';
              statusPillClass = 'pill-ember';
            }

            return (
              <div
                key={d.id}
                style={getStaggerDelay(idx, true)}
                className={`animate-card-enter p-4 rounded-card bg-surface border border-border shadow-xs space-y-3 ${MOTION.touch.card.className}`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="space-y-0.5">
                    <h3 className="font-heading font-bold text-sm text-ink">
                      {d.paper_title || `Assessment #${d.id}`}
                    </h3>
                    <div className="text-[11px] text-ink/60 font-mono">
                      Version: {d.version_label || 'v1.0'} • Mode: {d.mode}
                    </div>
                  </div>
                  <span
                    className={`pill text-[10px] py-0.5 px-2 shrink-0 ${statusPillClass}`}
                  >
                    {statusPillText}
                  </span>
                </div>

                {d.available_until && (
                  <div className="text-[11px] text-ink/60 flex items-center gap-1">
                    <Clock className="w-3 h-3 text-ink/40" />
                    <span>Due: {new Date(d.available_until).toLocaleDateString()}</span>
                  </div>
                )}

                <div className="pt-2 border-t border-border/50">
                  {isEvaluated ? (
                    <div className="grid grid-cols-2 gap-2">
                      <Link
                        to={`/attempts/${myAttempt.id}/result`}
                        id={`view-result-btn-${d.id}`}
                        className="py-2.5 px-3 rounded-pill border border-border bg-surface-muted text-forest font-heading font-semibold text-xs hover:bg-forest hover:text-white active:scale-95 transition-all flex items-center justify-center gap-1.5 min-h-[44px]"
                      >
                        <Award className="w-3.5 h-3.5 shrink-0" />
                        <span>Review</span>
                      </Link>
                      <button
                        type="button"
                        id={`mobile-download-pdf-btn-${d.id}`}
                        onClick={() => handleDownloadPdf(myAttempt.id)}
                        disabled={downloadingId === myAttempt.id}
                        className="py-2.5 px-3 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all shadow-xs flex items-center justify-center gap-1.5 min-h-[44px] cursor-pointer disabled:opacity-50"
                      >
                        {downloadingId === myAttempt.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                        ) : (
                          <FileDown className="w-3.5 h-3.5 shrink-0" />
                        )}
                        <span>Scorecard</span>
                      </button>
                    </div>
                  ) : isSubmitted ? (
                    <div className="w-full py-2.5 px-4 rounded-pill bg-amber-500/10 border border-amber-500/20 text-amber-600 dark:text-amber-400 font-heading font-semibold text-xs flex items-center justify-center gap-1.5 min-h-[44px]">
                      <Clock className="w-3.5 h-3.5" />
                      <span>Evaluation In Progress</span>
                    </div>
                  ) : isInProgress ? (
                    <Link
                      to={`/deliveries/${d.id}/attempt`}
                      id={`resume-test-btn-${d.id}`}
                      className="w-full py-3 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all flex items-center justify-center gap-1.5 min-h-[48px] shadow-xs"
                    >
                      <span>Resume Assessment</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </Link>
                  ) : (
                    <Link
                      to={`/deliveries/${d.id}/attempt`}
                      id={`start-test-btn-${d.id}`}
                      className="w-full py-3 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all flex items-center justify-center gap-1.5 min-h-[48px] shadow-xs"
                    >
                      <span>Start Assessment</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </Link>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
