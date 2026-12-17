import React from 'react';

export const ANSWER_LINE_OPTIONS: ReadonlyArray<{ value: number; label: string; title: string }> = [
  { value: 0, label: 'Compact', title: '0 blank writing lines (compact exam sheet)' },
  { value: 1, label: '1/mk', title: '1 writing line per mark' },
  { value: 2, label: '2/mk', title: '2 writing lines per mark (standard)' },
  { value: 3, label: '3/mk', title: '3 writing lines per mark (spacious)' },
  { value: 4, label: '4/mk', title: '4 writing lines per mark (extra wide)' },
];

interface AnswerLinesSelectorProps {
  value: number;
  onChange: (lines: number) => void;
  variant?: 'light' | 'dark';
  compact?: boolean;
}

/**
 * Shared Answer Lines (lines-per-mark) selector for PDF/ZIP downloads.
 * Lets teachers pick spacing once (matching max difficulty) for any export.
 */
export const AnswerLinesSelector: React.FC<AnswerLinesSelectorProps> = ({
  value,
  onChange,
  variant = 'light',
  compact = false,
}) => {
  const isDark = variant === 'dark';

  return (
    <div
      className={`inline-flex items-center gap-1.5 flex-wrap ${
        compact ? 'text-[10px]' : 'text-[11px]'
      }`}
      title="Blank answer lines per mark for PDF downloads (set once for max difficulty)"
    >
      <span
        className={`font-mono uppercase tracking-wider ${
          isDark ? 'text-white/75' : 'text-ink/60'
        } ${compact ? 'text-[9px]' : 'text-[10px]'}`}
      >
        PDF Lines:
      </span>
      <div
        className={`inline-flex items-center rounded-pill overflow-hidden border ${
          isDark
            ? 'border-white/25 bg-white/10'
            : 'border-border bg-surface'
        }`}
      >
        {ANSWER_LINE_OPTIONS.map((opt) => {
          const active = value === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              title={opt.title}
              onClick={() => onChange(opt.value)}
              className={`px-2 py-1 font-heading font-semibold transition-colors cursor-pointer ${
                compact ? 'text-[10px]' : 'text-[11px]'
              } ${
                active
                  ? isDark
                    ? 'bg-lime text-ink'
                    : 'bg-forest text-white'
                  : isDark
                  ? 'text-white/80 hover:bg-white/10'
                  : 'text-ink/70 hover:bg-surface-muted'
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );
};
