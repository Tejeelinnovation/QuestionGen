import React from 'react';
import { AlertTriangle, Lock, TrendingUp } from 'lucide-react';
import type { User } from '../../types';

interface StudentProgressionStatusChipsProps {
  student: User;
  compact?: boolean;
}

/**
 * Compact inline progression telemetry badges for Teacher/School Admin rosters:
 * - Locked automation indicator
 * - Positive Friendly Challenge streak ("1/3", "2/3")
 * - Early Support Flag ("Needs Support")
 */
export const StudentProgressionStatusChips: React.FC<StudentProgressionStatusChipsProps> = ({
  student,
  compact = false,
}) => {
  const streakUp = student.tier_streak_up ?? 0;
  const isLocked = Boolean(student.tier_locked);
  const supportFlag = Boolean(student.tier_support_flag);

  if (!isLocked && streakUp <= 0 && !supportFlag) {
    return null;
  }

  return (
    <div className="inline-flex items-center gap-1 flex-wrap">
      {isLocked && (
        <span
          title="Automated tier progression is paused (locked by teacher)"
          className={`inline-flex items-center gap-0.5 rounded-pill border border-border bg-surface-muted text-ink/75 font-mono font-semibold ${
            compact ? 'px-1.5 py-0 text-[9px]' : 'px-2 py-0.5 text-[10px]'
          }`}
        >
          <Lock className="w-2.5 h-2.5" />
          <span>Locked</span>
        </span>
      )}

      {!isLocked && streakUp > 0 && (student.proficiency_tier || 1) < 10 && (
        <span
          title={`${streakUp}/3 strong evaluated exams toward next Friendly Challenge milestone`}
          className={`inline-flex items-center gap-0.5 rounded-pill border border-forest/30 bg-forest/10 text-forest font-mono font-semibold ${
            compact ? 'px-1.5 py-0 text-[9px]' : 'px-2 py-0.5 text-[10px]'
          }`}
        >
          <TrendingUp className="w-2.5 h-2.5" />
          <span>{streakUp}/3</span>
        </span>
      )}

      {!isLocked && supportFlag && (
        <span
          title="3+ consecutive low scores — early support buffer active before any tier adjustment"
          className={`inline-flex items-center gap-0.5 rounded-pill border border-ember/35 bg-ember/10 text-ember font-mono font-semibold ${
            compact ? 'px-1.5 py-0 text-[9px]' : 'px-2 py-0.5 text-[10px]'
          }`}
        >
          <AlertTriangle className="w-2.5 h-2.5" />
          <span>Support</span>
        </span>
      )}
    </div>
  );
};
