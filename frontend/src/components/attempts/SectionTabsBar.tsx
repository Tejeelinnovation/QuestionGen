import React, { useState } from 'react';
import { ChevronDown, ChevronUp, Info, LayoutList, Square } from 'lucide-react';
import { shortSectionTabLabel } from '../../utils/examSections';

export interface SectionTabItem {
  code: string;
  title: string;
  instructions?: string;
  totalMarks: number;
  count: number;
  badgeText?: string;
  alertCount?: number;
}

interface SectionTabsBarProps {
  sections: SectionTabItem[];
  activeCode: string;
  onSelect: (code: string) => void;
  /** Optional "All Sections" tab (ideal for Teacher Grading & Results) */
  showAllTab?: boolean;
  allTabLabel?: string;
  /** Optional view mode toggle ("Focused" single question vs "List" full section) */
  viewMode?: 'single' | 'list';
  onViewModeChange?: (mode: 'single' | 'list') => void;
  compact?: boolean;
  /** Start with section instructions expanded or collapsed */
  defaultInstructionsOpen?: boolean;
}

export const SectionTabsBar: React.FC<SectionTabsBarProps> = ({
  sections,
  activeCode,
  onSelect,
  showAllTab = false,
  allTabLabel = 'All Sections',
  viewMode,
  onViewModeChange,
  compact = false,
  defaultInstructionsOpen = true,
}) => {
  const [instOpen, setInstOpen] = useState(defaultInstructionsOpen);
  const activeSection = sections.find((s) => s.code === activeCode) || null;

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 max-w-full scrollbar-thin">
          {showAllTab && (
            <button
              type="button"
              onClick={() => onSelect('ALL')}
              className={`shrink-0 rounded-pill font-heading font-semibold transition-all cursor-pointer border ${
                compact ? 'px-3 py-1.5 text-[11px]' : 'px-3.5 py-2 text-xs'
              } ${
                activeCode === 'ALL'
                  ? 'bg-ink text-white border-ink shadow-xs'
                  : 'bg-surface text-ink/75 border-border hover:border-border-strong hover:text-ink'
              }`}
            >
              {allTabLabel}
            </button>
          )}

          {sections.map((sec) => {
            const isActive = activeCode === sec.code;
            const shortLabel = shortSectionTabLabel(sec.code, sec.title);
            return (
              <button
                key={sec.code}
                type="button"
                onClick={() => onSelect(sec.code)}
                className={`shrink-0 rounded-pill font-heading font-semibold transition-all cursor-pointer border flex items-center gap-1.5 ${
                  compact ? 'px-3 py-1.5 text-[11px]' : 'px-3.5 py-2 text-xs'
                } ${
                  isActive
                    ? 'bg-forest text-white border-forest shadow-xs'
                    : 'bg-surface text-ink/80 border-border hover:border-forest/40 hover:text-ink'
                }`}
                title={sec.title}
              >
                <span>{shortLabel}</span>
                {sec.badgeText && (
                  <span
                    className={`font-mono text-[10px] px-1.5 py-0.5 rounded-pill ${
                      isActive
                        ? 'bg-white/20 text-white'
                        : 'bg-surface-muted text-ink/60'
                    }`}
                  >
                    {sec.badgeText}
                  </span>
                )}
                {sec.alertCount && sec.alertCount > 0 ? (
                  <span
                    className={`font-mono text-[10px] font-bold px-1.5 py-0.5 rounded-pill ${
                      isActive ? 'bg-amber-300 text-ink' : 'bg-amber-100 text-amber-800 border border-amber-300/60'
                    }`}
                  >
                    {sec.alertCount}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>

        {viewMode && onViewModeChange && (
          <div className="inline-flex items-center rounded-pill border border-border bg-surface p-0.5 shrink-0">
            <button
              type="button"
              onClick={() => onViewModeChange('single')}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-pill text-[11px] font-heading font-semibold cursor-pointer transition-colors ${
                viewMode === 'single' ? 'bg-forest text-white' : 'text-ink/65 hover:text-ink'
              }`}
              title="One question at a time"
            >
              <Square className="w-3 h-3" />
              <span className={compact ? 'hidden sm:inline' : ''}>Focus</span>
            </button>
            <button
              type="button"
              onClick={() => onViewModeChange('list')}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-pill text-[11px] font-heading font-semibold cursor-pointer transition-colors ${
                viewMode === 'list' ? 'bg-forest text-white' : 'text-ink/65 hover:text-ink'
              }`}
              title="Show full section"
            >
              <LayoutList className="w-3 h-3" />
              <span className={compact ? 'hidden sm:inline' : ''}>Section List</span>
            </button>
          </div>
        )}
      </div>

      {/* Active Section Banner & Collapsible Instructions */}
      {activeSection && (
        <div className="rounded-card border border-border/90 bg-surface-muted/60 px-3.5 py-2.5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0 space-y-0.5">
              <div className={`font-heading font-bold text-ink break-words [overflow-wrap:anywhere] ${compact ? 'text-xs' : 'text-xs sm:text-sm'}`}>
                {activeSection.title}
              </div>
              <div className="text-[10px] sm:text-[11px] font-mono text-ink/60">
                {activeSection.count} {activeSection.count === 1 ? 'Question' : 'Questions'} • {activeSection.totalMarks}{' '}
                {activeSection.totalMarks === 1 ? 'Mark' : 'Marks'}
              </div>
            </div>

            {activeSection.instructions && (
              <button
                type="button"
                onClick={() => setInstOpen((v) => !v)}
                className="shrink-0 inline-flex items-center gap-1 text-[10px] font-mono font-semibold text-forest hover:underline cursor-pointer py-0.5"
              >
                <Info className="w-3 h-3" />
                <span>{instOpen ? 'Hide' : 'Instructions'}</span>
                {instOpen ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
              </button>
            )}
          </div>

          {activeSection.instructions && instOpen && (
            <p className="mt-1.5 pt-1.5 border-t border-border/60 text-[11px] sm:text-xs italic text-ink/75 leading-relaxed">
              {activeSection.instructions}
            </p>
          )}
        </div>
      )}
    </div>
  );
};
