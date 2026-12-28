import React from 'react';
import { X } from 'lucide-react';
import { shortSectionTabLabel } from '../../utils/examSections';

export type PaletteItemStatus =
  | 'answered'
  | 'review'
  | 'answered_review'
  | 'visited_unanswered'
  | 'not_visited'
  | 'graded'
  | 'needs_review'
  | 'ungraded'
  | 'overridden'
  | 'correct'
  | 'incorrect'
  | 'partial'
  | 'pending';

export interface PaletteItem {
  questionId: number;
  displayNumber: number;
  status: PaletteItemStatus;
  active?: boolean;
}

export interface PaletteSectionGroup {
  sectionCode: string;
  title: string;
  items: PaletteItem[];
}

interface QuestionPaletteProps {
  groups: PaletteSectionGroup[];
  onJump: (questionId: number, sectionCode: string) => void;
  variant?: 'exam' | 'teacher' | 'result';
  /** Optional header slot (e.g., Teacher filter pills or Next Needs Review button) */
  headerSlot?: React.ReactNode;
  /** Optional footer slot (e.g., Submit button in rail) */
  footerSlot?: React.ReactNode;
  title?: string;
}

const STATUS_STYLES: Record<PaletteItemStatus, string> = {
  answered: 'bg-forest text-white border-forest',
  review: 'bg-amber-500 text-white border-amber-600',
  answered_review: 'bg-forest text-white border-amber-500 ring-2 ring-amber-400',
  visited_unanswered: 'bg-ember/15 text-ember border-ember/40',
  not_visited: 'bg-bg text-ink/70 border-border hover:border-border-strong',
  graded: 'bg-forest/15 text-forest border-forest/30',
  needs_review: 'bg-amber-100 text-amber-900 border-amber-400 font-bold',
  ungraded: 'bg-ember/15 text-ember border-ember/40',
  overridden: 'bg-grape/15 text-grape border-grape/40',
  correct: 'bg-forest text-white border-forest',
  incorrect: 'bg-ember text-white border-ember',
  partial: 'bg-amber-500 text-white border-amber-600',
  pending: 'bg-surface-muted text-ink/60 border-border',
};

const LEGEND_BY_VARIANT: Record<'exam' | 'teacher' | 'result', Array<{ label: string; cls: string }>> = {
  exam: [
    { label: 'Answered', cls: 'bg-forest border-forest' },
    { label: 'For Review', cls: 'bg-amber-500 border-amber-600' },
    { label: 'Ans + Review', cls: 'bg-forest border-amber-500 ring-1 ring-amber-400' },
    { label: 'Skipped', cls: 'bg-ember/20 border-ember/50' },
    { label: 'Not Visited', cls: 'bg-bg border-border' },
  ],
  teacher: [
    { label: 'Graded', cls: 'bg-forest/20 border-forest/40' },
    { label: 'Needs Review', cls: 'bg-amber-200 border-amber-500' },
    { label: 'Ungraded', cls: 'bg-ember/20 border-ember/50' },
    { label: 'Overridden', cls: 'bg-grape/20 border-grape/40' },
  ],
  result: [
    { label: 'Correct', cls: 'bg-forest border-forest' },
    { label: 'Partial', cls: 'bg-amber-500 border-amber-600' },
    { label: 'Incorrect', cls: 'bg-ember border-ember' },
    { label: 'Pending', cls: 'bg-surface-muted border-border' },
  ],
};

export const QuestionPalette: React.FC<QuestionPaletteProps> = ({
  groups,
  onJump,
  variant = 'exam',
  headerSlot,
  footerSlot,
  title = 'Question Palette',
}) => {
  const legend = LEGEND_BY_VARIANT[variant];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between border-b border-border/70 pb-2">
        <h3 className="font-heading font-bold text-sm text-ink">{title}</h3>
        <span className="font-mono text-[10px] text-ink/50">
          {groups.reduce((sum, g) => sum + g.items.length, 0)} Q
        </span>
      </div>

      {headerSlot}

      <div className="space-y-4 max-h-[55vh] overflow-y-auto pr-1">
        {groups.map((group) => (
          <div key={group.sectionCode} className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] uppercase tracking-wider font-bold text-ink/65">
                {shortSectionTabLabel(group.sectionCode, group.title)}
              </span>
              <span className="font-mono text-[10px] text-ink/45">
                {group.items.length}
              </span>
            </div>

            <div className="grid grid-cols-5 gap-1.5">
              {group.items.map((it) => (
                <button
                  key={it.questionId}
                  type="button"
                  onClick={() => onJump(it.questionId, group.sectionCode)}
                  className={`relative h-9 rounded-card border text-xs font-mono font-semibold transition-all cursor-pointer flex items-center justify-center ${
                    STATUS_STYLES[it.status]
                  } ${it.active ? 'ring-2 ring-ink ring-offset-1 ring-offset-surface scale-[1.03]' : 'hover:opacity-90'}`}
                  title={`Question ${it.displayNumber}`}
                >
                  {it.displayNumber}
                  {it.status === 'answered_review' && (
                    <span className="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-amber-400 border border-white" />
                  )}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* Compact Color Legend */}
      <div className="grid grid-cols-2 gap-x-2 gap-y-1.5 pt-2 border-t border-border/70">
        {legend.map((entry) => (
          <div key={entry.label} className="flex items-center gap-1.5 text-[10px] text-ink/70">
            <span className={`w-3 h-3 rounded-sm border shrink-0 ${entry.cls}`} />
            <span className="truncate">{entry.label}</span>
          </div>
        ))}
      </div>

      {footerSlot}
    </div>
  );
};

interface PaletteOverlayProps {
  open: boolean;
  onClose: () => void;
  mode: 'drawer' | 'sheet';
  children: React.ReactNode;
}

/** Slide-over drawer (Tablet) or bottom sheet (Mobile) wrapper for QuestionPalette */
export const PaletteOverlay: React.FC<PaletteOverlayProps> = ({
  open,
  onClose,
  mode,
  children,
}) => {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex" role="dialog" aria-modal="true">
      <div
        className="fixed inset-0 bg-ink/40 backdrop-blur-[1px]"
        onClick={onClose}
      />

      {mode === 'drawer' ? (
        <div className="relative ml-auto h-full w-80 max-w-[90vw] bg-surface border-l border-border shadow-float p-5 overflow-y-auto z-10">
          <div className="flex justify-end mb-2">
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-pill border border-border text-ink/70 hover:text-ink cursor-pointer"
              aria-label="Close palette"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          {children}
        </div>
      ) : (
        <div className="relative mt-auto w-full max-h-[82vh] bg-surface border-t border-border rounded-t-2xl shadow-float p-4 overflow-y-auto z-10 space-y-2">
          <div className="flex items-center justify-center pb-1">
            <div className="w-10 h-1 rounded-full bg-border-strong" />
          </div>
          <div className="flex justify-end -mt-6">
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-pill border border-border text-ink/70 cursor-pointer"
              aria-label="Close palette"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          {children}
        </div>
      )}
    </div>
  );
};
