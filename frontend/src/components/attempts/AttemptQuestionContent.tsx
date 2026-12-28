import React from 'react';
import { MathText } from '../ui/MathText';
import {
  cleanAcademicCaption,
  isRtlText,
  resolveMediaUrl,
} from '../../utils/academicText';
import type { AttemptQuestionDiagram } from '../../types';

interface AttemptQuestionPromptProps {
  questionText?: string;
  questionTextEn?: string;
  caseStudyPassage?: string;
  diagram?: AttemptQuestionDiagram | null;
  options?: Record<string, string> | null;
  optionsEn?: Record<string, string> | null;
  studentResponse?: string;
  correctAnswer?: string | Record<string, any> | null;
  questionType?: string;
  /** Compact padding/font sizing for mobile cards */
  compact?: boolean;
  /** Highlight which option is correct (only true on teacher view or revealed student results) */
  revealCorrectOption?: boolean;
}

/**
 * Shared academic question stimulus renderer for Grading Pages and Result Pages.
 * Matches PrintablePaperSheet.tsx & pdf_export.py rendering rules across all subjects:
 * - Case study / comprehension passage with RTL awareness
 * - Full MathText (KaTeX + mhchem + sanitizer + Markdown/Match tables + SMILES/cladograms)
 * - Bilingual primary + English companion stem & MCQ options
 * - Extracted/uploaded question diagram with cleaned academic caption
 * - MCQ options grid showing student selection and (when revealed) correct answer
 */
export const AttemptQuestionPrompt: React.FC<AttemptQuestionPromptProps> = ({
  questionText = '',
  questionTextEn,
  caseStudyPassage,
  diagram,
  options,
  optionsEn,
  studentResponse,
  correctAnswer,
  questionType,
  compact = false,
  revealCorrectOption = false,
}) => {
  const passageRtl = isRtlText(caseStudyPassage);
  const questionRtl = isRtlText(questionText);
  const cleanEnStem = (questionTextEn || '').trim();
  const showEnStem = Boolean(cleanEnStem && cleanEnStem !== questionText.trim());
  const caption = cleanAcademicCaption(diagram?.title || diagram?.caption || '');
  const diagramSrc = diagram?.image_url ? resolveMediaUrl(diagram.image_url) : '';

  const isMcq =
    questionType === 'MCQ' ||
    Boolean(options && Object.keys(options).length > 0 && questionType !== 'MATCH');
  const normalizedStudentOpt = (studentResponse || '').trim().toUpperCase().replace(/[().\s]+$/g, '');
  const normalizedCorrectOpt =
    revealCorrectOption && typeof correctAnswer === 'string'
      ? correctAnswer.trim().toUpperCase().replace(/[().\s]+$/g, '')
      : '';

  return (
    <div className={compact ? 'space-y-2.5' : 'space-y-3'}>
      {/* Case Study / Comprehension Passage */}
      {caseStudyPassage && caseStudyPassage.trim() && (
        <div
          className={`p-3 rounded-card bg-sky-50 text-xs text-ink/85 italic leading-relaxed break-words [overflow-wrap:anywhere] ${
            passageRtl ? 'border-r-4 border-sky-600 text-right' : 'border-l-4 border-sky-600 text-left'
          }`}
          dir={passageRtl ? 'rtl' : 'ltr'}
        >
          <strong className="block not-italic font-heading font-semibold text-sky-900 mb-1 text-[10px] uppercase tracking-wider">
            {passageRtl ? 'مطالعہ عبارت / CASE STUDY PASSAGE:' : 'Case Study / Comprehension Passage:'}
          </strong>
          <MathText text={caseStudyPassage} as="div" dir={passageRtl ? 'rtl' : 'ltr'} />
        </div>
      )}

      {/* Question Prompt */}
      <div className="space-y-1">
        <div
          className={`font-body font-medium text-ink leading-relaxed break-words [overflow-wrap:anywhere] ${
            compact ? 'text-xs' : 'text-sm sm:text-base'
          } ${questionRtl ? 'text-right' : ''}`}
          dir={questionRtl ? 'rtl' : 'ltr'}
        >
          <MathText text={questionText} as="div" dir={questionRtl ? 'rtl' : 'ltr'} />
        </div>
        {showEnStem && (
          <div
            className={`font-body text-ink/70 leading-relaxed break-words [overflow-wrap:anywhere] ${
              compact ? 'text-[11px]' : 'text-xs sm:text-sm'
            } text-left`}
            dir="ltr"
          >
            <MathText text={cleanEnStem} as="div" dir="ltr" />
          </div>
        )}
      </div>

      {/* Attached Diagram / Visual Asset */}
      {diagramSrc && (
        <div className="py-1.5 flex flex-col items-center justify-center">
          <img
            src={diagramSrc}
            alt={caption || 'Question Diagram'}
            className={`${compact ? 'max-h-48' : 'max-h-64'} max-w-full object-contain border border-border rounded-card bg-white p-1.5`}
          />
          {caption && (
            <div className="text-[11px] font-mono text-ink/60 mt-1 italic text-center">
              <MathText text={caption} as="span" />
            </div>
          )}
        </div>
      )}

      {/* MCQ Options Grid (mirrors PDF/Print view so teachers & students can read option labels & math) */}
      {isMcq && options && Object.keys(options).length > 0 && (
        <div
          className={`grid grid-cols-1 ${compact ? 'gap-1.5 text-[11px]' : 'sm:grid-cols-2 gap-2 text-xs'} pt-0.5`}
          dir={questionRtl ? 'rtl' : 'ltr'}
        >
          {Object.entries(options)
            .sort(([a], [b]) => a.localeCompare(b))
            .map(([key, val]) => {
              const normKey = key.trim().toUpperCase();
              const isSelected = normalizedStudentOpt === normKey;
              const isCorrectOpt = Boolean(normalizedCorrectOpt && normalizedCorrectOpt === normKey);

              let optStyle = 'bg-bg/50 border-border/70 text-ink/85';
              if (isCorrectOpt) {
                optStyle = 'bg-forest/10 border-forest/40 text-forest font-semibold';
              } else if (isSelected && revealCorrectOption && normalizedCorrectOpt && !isCorrectOpt) {
                optStyle = 'bg-ember/10 border-ember/40 text-ember';
              } else if (isSelected) {
                optStyle = 'bg-surface-muted border-ink/30 text-ink font-semibold';
              }

              const enOpt =
                optionsEn && typeof optionsEn[key] === 'string'
                  ? optionsEn[key].trim()
                  : '';
              const showEnOpt = Boolean(enOpt && enOpt !== String(val ?? '').trim());

              return (
                <div
                  key={key}
                  className={`flex items-baseline gap-1.5 px-2.5 py-1.5 rounded-card border break-words [overflow-wrap:anywhere] ${optStyle} ${
                    questionRtl ? 'flex-row-reverse text-right' : ''
                  }`}
                >
                  <span className="font-mono font-bold shrink-0">({key})</span>
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <MathText text={String(val ?? '')} as="div" />
                    {showEnOpt && (
                      <div className="text-[0.9em] text-ink/65 font-normal text-left" dir="ltr">
                        <MathText text={enOpt} as="div" dir="ltr" />
                      </div>
                    )}
                  </div>
                  {isCorrectOpt && (
                    <span className="text-[10px] font-mono font-bold shrink-0 ml-1">✓</span>
                  )}
                  {isSelected && !isCorrectOpt && (
                    <span className="text-[10px] font-mono shrink-0 opacity-75 ml-1">
                      (Chosen)
                    </span>
                  )}
                </div>
              );
            })}
        </div>
      )}
    </div>
  );
};

interface SolutionKeyReferenceProps {
  correctAnswer: string | Record<string, any>;
  correctAnswerEn?: string;
  questionType?: string;
  options?: Record<string, string> | null;
  optionsEn?: Record<string, string> | null;
  compact?: boolean;
}

/**
 * Renders the model/expected answer using the exact PDF Answer Key rules:
 * - MCQ matching key -> `Option (B) — <MathText option text>`
 * - Bilingual English companion solution underneath when distinct from primary
 * - Dict/object answer (e.g. Match pairs) -> clean readable key → value rows with MathText
 * - Text / LaTeX / Chemistry / Table -> `<MathText as="div" />` (never raw font-mono)
 */
export const SolutionKeyReference: React.FC<SolutionKeyReferenceProps> = ({
  correctAnswer,
  correctAnswerEn,
  questionType,
  options,
  optionsEn,
  compact = false,
}) => {
  const textSize = compact ? 'text-[11px]' : 'text-xs sm:text-sm';

  if (typeof correctAnswer === 'object' && correctAnswer !== null) {
    const entries = Array.isArray(correctAnswer)
      ? correctAnswer.map((v, i) => [String(i + 1), v] as const)
      : Object.entries(correctAnswer);

    return (
      <div className={`space-y-1 text-forest ${textSize} leading-relaxed break-words [overflow-wrap:anywhere]`}>
        {entries.map(([k, v]) => (
          <div key={k} className="flex items-baseline gap-1.5">
            <span className="font-mono font-bold shrink-0">{k} →</span>
            <MathText text={typeof v === 'object' ? JSON.stringify(v) : String(v ?? '')} as="span" />
          </div>
        ))}
      </div>
    );
  }

  const raw = String(correctAnswer).trim();
  const normalizedKey = raw.toUpperCase().replace(/[().\s]+$/g, '');
  const matchedOptionText =
    questionType === 'MCQ' && options
      ? Object.entries(options).find(([k]) => k.trim().toUpperCase() === normalizedKey)?.[1]
      : undefined;

  if (matchedOptionText !== undefined) {
    const matchedOptionEn =
      optionsEn
        ? Object.entries(optionsEn).find(([k]) => k.trim().toUpperCase() === normalizedKey)?.[1]
        : undefined;
    const cleanOptEn = matchedOptionEn ? String(matchedOptionEn).trim() : '';
    const showOptEn = Boolean(cleanOptEn && cleanOptEn !== String(matchedOptionText).trim());

    return (
      <div className={`font-medium text-forest ${textSize} leading-relaxed break-words [overflow-wrap:anywhere] space-y-0.5`}>
        <div>
          <strong className="font-mono mr-1">Option ({normalizedKey})</strong>
          <span className="mr-1">—</span>
          <MathText text={String(matchedOptionText)} as="span" />
        </div>
        {showOptEn && (
          <div className="text-[0.9em] text-ink/70 font-normal text-left" dir="ltr">
            <MathText text={cleanOptEn} as="div" dir="ltr" />
          </div>
        )}
      </div>
    );
  }

  const isRtl = isRtlText(raw);
  const cleanEnAns = (correctAnswerEn || '').trim();
  const showEnAns = Boolean(cleanEnAns && cleanEnAns !== raw);
  return (
    <div className="space-y-1">
      <div
        className={`font-medium text-forest ${textSize} leading-relaxed break-words [overflow-wrap:anywhere] ${
          isRtl ? 'text-right' : ''
        }`}
        dir={isRtl ? 'rtl' : 'ltr'}
      >
        <MathText text={raw} as="div" dir={isRtl ? 'rtl' : 'ltr'} />
      </div>
      {showEnAns && (
        <div
          className={`text-ink/70 font-normal ${compact ? 'text-[10px]' : 'text-xs'} leading-relaxed break-words [overflow-wrap:anywhere] text-left`}
          dir="ltr"
        >
          <MathText text={cleanEnAns} as="div" dir="ltr" />
        </div>
      )}
    </div>
  );
};
