import React from 'react';
import { getQuotaStrokeColorClass } from './quotaHelpers';

interface AIQuotaRingProps {
  remainingPct: number;
  size?: number;
  strokeWidth?: number;
  onDark?: boolean;
  label?: string;
}

export const AIQuotaRing: React.FC<AIQuotaRingProps> = ({
  remainingPct,
  size = 36,
  strokeWidth = 3.5,
  onDark = false,
  label,
}) => {
  const clamped = Math.max(0, Math.min(100, remainingPct));
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (clamped / 100) * circumference;
  const strokeToneClass = getQuotaStrokeColorClass(clamped, onDark);
  const trackToneClass = onDark ? 'text-white/20' : 'text-border';

  return (
    <div
      className="relative inline-flex items-center justify-center shrink-0"
      style={{ width: size, height: size }}
      aria-label={label || `${Math.round(clamped)}% remaining`}
      title={label || `${Math.round(clamped)}% left`}
    >
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="currentColor"
          strokeWidth={strokeWidth}
          className={trackToneClass}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="currentColor"
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          className={`${strokeToneClass} transition-all duration-300 ease-out`}
        />
      </svg>
    </div>
  );
};
