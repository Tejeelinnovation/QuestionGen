import React, { useState } from 'react';
import { Clock, BookOpen, CheckCircle2, FileText, ArrowRight, ShieldCheck, Globe2 } from 'lucide-react';
import type { ExamOverviewResponse } from '../../types';

interface PreExamInstructionsProps {
  overview: ExamOverviewResponse;
  isStarting: boolean;
  errorMessage?: string | null;
  onStart: () => void;
  onBack: () => void;
  compact?: boolean;
}

/**
 * Shown BEFORE calling GET /api/deliveries/{id}/start/ so the countdown timer
 * only begins once the student finishes reading the rules & section breakdown.
 */
export const PreExamInstructions: React.FC<PreExamInstructionsProps> = ({
  overview,
  isStarting,
  errorMessage,
  onStart,
  onBack,
  compact = false,
}) => {
  const [acknowledged, setAcknowledged] = useState(false);

  const instructionLines = (overview.instructions || '')
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean);

  return (
    <div className={`${compact ? 'px-3 py-4 space-y-4' : 'max-w-3xl mx-auto px-4 py-8 space-y-6'}`}>
      <div className={`bg-surface border border-border rounded-card shadow-card ${compact ? 'p-4 space-y-4' : 'p-6 sm:p-8 space-y-6'}`}>
        {/* Header */}
        <div className="space-y-2 border-b border-border/80 pb-4">
          {overview.school_name && (
            <div className="text-[10px] font-mono uppercase tracking-widest text-ink/55 font-semibold">
              {overview.school_name}
            </div>
          )}
          <h1 className={`font-heading font-bold text-ink leading-tight ${compact ? 'text-lg' : 'text-2xl sm:text-3xl'}`}>
            {overview.paper_title}
          </h1>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <span className="pill pill-forest text-[11px] font-semibold">
              {overview.friendly_label || `Version ${overview.version_label}`}
            </span>
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill text-[11px] font-mono font-semibold bg-bg border border-border text-ink/80">
              <Clock className="w-3 h-3 text-forest" />
              {overview.duration_minutes} mins
            </span>
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill text-[11px] font-mono font-semibold bg-bg border border-border text-ink/80">
              <FileText className="w-3 h-3 text-forest" />
              {overview.total_questions} Q • {overview.total_marks} Marks
            </span>
            {overview.medium_label && (
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill text-[11px] font-mono bg-bg border border-border text-ink/70">
                <Globe2 className="w-3 h-3 text-forest" />
                {overview.medium_label}
              </span>
            )}
          </div>
        </div>

        {/* Section Breakdown Table */}
        {overview.sections && overview.sections.length > 0 && (
          <div className="space-y-2.5">
            <div className="flex items-center gap-2 text-xs font-heading font-bold uppercase tracking-wider text-ink/75">
              <BookOpen className="w-4 h-4 text-forest" />
              <span>Paper Structure & Sections</span>
            </div>

            <div className="overflow-x-auto rounded-card border border-border">
              <table className="w-full text-left border-collapse text-xs">
                <thead className="bg-surface-muted/80 text-ink/70 font-mono text-[10px] uppercase">
                  <tr>
                    <th className="py-2 px-3">Section</th>
                    <th className="py-2 px-3 text-center">Questions</th>
                    <th className="py-2 px-3 text-right">Marks</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {overview.sections.map((sec) => (
                    <tr key={sec.section_code} className="bg-surface">
                      <td className="py-2.5 px-3 align-top">
                        <div className="font-heading font-semibold text-ink break-words [overflow-wrap:anywhere]">
                          {sec.title}
                        </div>
                        {sec.instructions && (
                          <div className="text-[11px] italic text-ink/60 mt-0.5">
                            {sec.instructions}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-center font-mono text-ink/80 align-top">
                        {sec.question_count}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono font-semibold text-forest align-top">
                        {sec.total_marks}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* General Instructions */}
        <div className="space-y-2 rounded-card bg-bg border border-border/80 p-4">
          <div className="flex items-center justify-between">
            <h2 className="font-heading font-bold text-xs uppercase tracking-wider text-ink">
              General Instructions
            </h2>
            {overview.default_instructions_used && (
              <span className="text-[10px] font-mono text-ink/45">Standard Guidelines</span>
            )}
          </div>
          <ul className="space-y-1.5 text-xs text-ink/80 leading-relaxed list-disc pl-5">
            {instructionLines.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
          <p className="pt-2 text-[11px] text-ink/60 border-t border-border/60">
            Your countdown timer (<strong>{overview.duration_minutes} minutes</strong>) will start
            only after you click <strong>Start Exam</strong> below. You can move freely between
            sections at any time.
          </p>
        </div>

        {/* Palette Legend Quick Peek */}
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink/70">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-sm bg-forest border border-forest" /> Answered
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-sm bg-amber-500 border border-amber-600" /> Marked for Review
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-sm bg-ember/20 border border-ember/50" /> Skipped
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-sm bg-bg border border-border" /> Not Visited
          </span>
        </div>

        {errorMessage && (
          <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3 text-xs font-medium">
            {errorMessage}
          </div>
        )}

        {/* Acknowledgement + Action Buttons */}
        <div className="space-y-4 pt-2 border-t border-border/80">
          <label className="flex items-start gap-2.5 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-forest rounded cursor-pointer"
            />
            <span className="text-xs text-ink/85 leading-relaxed">
              I have read and understood the examination instructions and section structure. I am ready to begin.
            </span>
          </label>

          <div className={`flex ${compact ? 'flex-col-reverse gap-2' : 'items-center justify-between gap-3'}`}>
            <button
              type="button"
              onClick={onBack}
              disabled={isStarting}
              className={`rounded-pill border border-border bg-surface text-ink/80 font-heading font-semibold hover:bg-surface-muted transition-colors cursor-pointer ${
                compact ? 'w-full py-2.5 text-xs' : 'px-5 py-2.5 text-xs'
              }`}
            >
              Back to Dashboard
            </button>

            <button
              type="button"
              onClick={onStart}
              disabled={!acknowledged || isStarting}
              className={`inline-flex items-center justify-center gap-2 rounded-pill bg-forest text-white font-heading font-bold shadow-xs hover:bg-forest/90 disabled:opacity-45 disabled:cursor-not-allowed transition-all cursor-pointer ${
                compact ? 'w-full py-3 text-sm' : 'px-7 py-3 text-sm'
              }`}
            >
              {isStarting ? (
                <>
                  <CheckCircle2 className="w-4 h-4 animate-pulse" />
                  <span>Starting Exam...</span>
                </>
              ) : (
                <>
                  <ShieldCheck className="w-4 h-4" />
                  <span>Start Exam</span>
                  <ArrowRight className="w-4 h-4" />
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
