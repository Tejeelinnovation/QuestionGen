import React from 'react';
import { Award, Compass, Flame, Sparkles, TrendingUp } from 'lucide-react';
import { getProficiencyTierInfo } from '../../constants/proficiencyTiers';

interface ProficiencyBadgeProps {
  tier?: number | null;
  label?: string | null;
  /**
   * Only set true in teacher/admin management views to display step order (#8).
   * Student-facing views MUST keep false so students only see motivating words.
   */
  showOrder?: boolean;
  compact?: boolean;
  className?: string;
}

export const ProficiencyBadge: React.FC<ProficiencyBadgeProps> = ({
  tier,
  label,
  showOrder = false,
  compact = false,
  className = '',
}) => {
  const info = getProficiencyTierInfo(tier, label);

  const bandStyle = (() => {
    switch (info.band) {
      case 'advanced':
        return {
          classes: 'bg-forest text-lime border-forest',
          icon: <Award className={compact ? 'w-3 h-3 shrink-0' : 'w-3.5 h-3.5 shrink-0'} />,
        };
      case 'proficient':
        return {
          classes: 'bg-forest/12 text-forest border-forest/30',
          icon: <Sparkles className={compact ? 'w-3 h-3 shrink-0' : 'w-3.5 h-3.5 shrink-0'} />,
        };
      case 'growing':
        return {
          classes: 'bg-grape/12 text-grape border-grape/30',
          icon: <TrendingUp className={compact ? 'w-3 h-3 shrink-0' : 'w-3.5 h-3.5 shrink-0'} />,
        };
      default:
        return {
          classes: 'bg-ember/12 text-ember border-ember/30',
          icon:
            info.tier === 1 ? (
              <Compass className={compact ? 'w-3 h-3 shrink-0' : 'w-3.5 h-3.5 shrink-0'} />
            ) : (
              <Flame className={compact ? 'w-3 h-3 shrink-0' : 'w-3.5 h-3.5 shrink-0'} />
            ),
        };
    }
  })();

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-pill border font-heading font-semibold whitespace-nowrap ${
        compact ? 'px-2 py-0.5 text-[10px]' : 'px-2.5 py-0.5 text-[11px]'
      } ${bandStyle.classes} ${className}`}
      title={info.description}
    >
      {bandStyle.icon}
      <span>{info.label}</span>
      {showOrder && (
        <span className="font-mono text-[9px] opacity-75">
          #{info.tier}
        </span>
      )}
    </span>
  );
};
