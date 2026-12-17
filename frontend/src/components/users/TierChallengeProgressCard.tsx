import React from 'react';
import { Award, Lock, Sparkles, TrendingUp } from 'lucide-react';
import { ProficiencyBadge } from './ProficiencyBadge';
import { getProficiencyLabel } from '../../constants/proficiencyTiers';
import type { ProgressionOutcome, User } from '../../types';

interface TierChallengeProgressCardProps {
  user?: User | null;
  outcome?: ProgressionOutcome | null;
  compact?: boolean;
}

/**
 * Student-facing "Friendly Challenge" milestone & progress widget.
 * Deliberately uses positive, motivating non-numeric track names (never "Level" or "Tier 3").
 */
export const TierChallengeProgressCard: React.FC<TierChallengeProgressCardProps> = ({
  user,
  outcome,
  compact = false,
}) => {
  const currentTier = outcome?.to_tier || user?.proficiency_tier || 1;
  const currentLabel = outcome?.to_label || user?.proficiency_label || getProficiencyLabel(currentTier);
  const nextLabel = outcome?.next_tier_label ?? user?.next_proficiency_label ?? (currentTier < 10 ? getProficiencyLabel(currentTier + 1) : null);

  const streakUp = outcome ? outcome.streak_up : (user?.tier_streak_up ?? 0);
  const streakNeeded = outcome?.streak_needed_up || 3;
  const isLocked = outcome?.status === 'LOCKED' || Boolean(user?.tier_locked);

  const latestEv = user?.latest_progression_event;
  const recentAutoUpgrade =
    outcome?.direction === 'UP' ||
    (latestEv &&
      latestEv.direction === 'UP' &&
      streakUp === 0 &&
      latestEv.created_at &&
      Date.now() - new Date(latestEv.created_at).getTime() < 14 * 24 * 60 * 60 * 1000);

  const pctFilled = Math.min(100, Math.round((streakUp / Math.max(1, streakNeeded)) * 100));

  if (recentAutoUpgrade) {
    return (
      <div
        className={`rounded-card bg-forest text-white border border-forest shadow-card ${
          compact ? 'p-3.5 space-y-2' : 'p-5 space-y-2.5'
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex items-center gap-2">
            <span className="w-7 h-7 rounded-full bg-lime text-ink flex items-center justify-center shrink-0">
              <Award className="w-4 h-4" />
            </span>
            <div>
              <div className="text-[10px] font-mono uppercase tracking-wider text-lime font-semibold">
                Friendly Challenge Unlocked
              </div>
              <div className="font-heading font-bold text-sm sm:text-base text-white">
                Welcome to the {currentLabel} Track!
              </div>
            </div>
          </div>
          <ProficiencyBadge tier={currentTier} label={currentLabel} compact={compact} />
        </div>
        <p className="text-xs text-white/85 leading-relaxed">
          {outcome?.message ||
            latestEv?.reason ||
            `Your consistent high scores proved you're ready for ${currentLabel} challenges.`}
        </p>
      </div>
    );
  }

  return (
    <div
      className={`rounded-card bg-surface border border-border shadow-card ${
        compact ? 'p-3.5 space-y-2' : 'p-4 sm:p-5 space-y-3'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          {isLocked ? (
            <Lock className="w-4 h-4 text-ink/55 shrink-0" />
          ) : (
            <Sparkles className="w-4 h-4 text-forest shrink-0" />
          )}
          <div className="min-w-0">
            <div className="font-heading font-bold text-xs sm:text-sm text-ink flex items-center gap-1.5 flex-wrap">
              <span>Friendly Challenge Milestone</span>
              <ProficiencyBadge tier={currentTier} label={currentLabel} compact />
            </div>
            <p className="text-[11px] text-ink/65 mt-0.5">
              {isLocked
                ? 'Your current track is guided directly by your teacher.'
                : outcome?.status === 'PROCTORING_HOLD'
                ? 'Stay focused on exam tabs so strong scores count toward your milestone streak.'
                : currentTier >= 10
                ? 'You have reached the highest mastery milestone — keep shining!'
                : streakUp > 0 && nextLabel
                ? `${streakUp} of ${streakNeeded} consecutive strong exams done — ${Math.max(1, streakNeeded - streakUp)} more to unlock ${nextLabel}!`
                : nextLabel
                ? `Score steadily (82%+) across ${streakNeeded} exams to unlock ${nextLabel} challenges.`
                : 'Keep building momentum across your upcoming assessments!'}
            </p>
          </div>
        </div>

        {!isLocked && currentTier < 10 && (
          <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-pill bg-bg border border-border text-[11px] font-mono text-ink/80 shrink-0">
            <TrendingUp className="w-3.5 h-3.5 text-forest" />
            <span>
              <strong>{streakUp}</strong> / {streakNeeded} streak
            </span>
          </div>
        )}
      </div>

      {!isLocked && currentTier < 10 && (
        <div className="space-y-1">
          <div className="w-full h-2 rounded-pill bg-surface-muted overflow-hidden border border-border/60">
            <div
              className="h-full bg-forest transition-all duration-300"
              style={{ width: `${Math.max(streakUp > 0 ? 12 : 4, pctFilled)}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
};
