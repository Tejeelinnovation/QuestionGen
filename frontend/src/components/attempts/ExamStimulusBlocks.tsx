import React from 'react';
import { MathText } from '../ui/MathText';
import { cleanAcademicCaption, isRtlText, resolveMediaUrl } from '../../utils/academicText';
import type { AttemptQuestionDiagram } from '../../types';

interface ExamStimulusBlocksProps {
  caseStudyPassage?: string;
  diagram?: AttemptQuestionDiagram | null;
  compact?: boolean;
}

/**
 * Renders Case Study / Comprehension Passages and Attached Diagrams
 * cleanly inside Student Live Online Exams, matching PDF/Print parity.
 */
export const ExamStimulusBlocks: React.FC<ExamStimulusBlocksProps> = ({
  caseStudyPassage,
  diagram,
  compact = false,
}) => {
  const passage = (caseStudyPassage || '').trim();
  const passageRtl = isRtlText(passage);
  const diagramSrc = diagram?.image_url ? resolveMediaUrl(diagram.image_url) : '';
  const caption = cleanAcademicCaption(diagram?.title || diagram?.caption || '');

  if (!passage && !diagramSrc) return null;

  return (
    <div className={compact ? 'space-y-2.5' : 'space-y-3'}>
      {passage && (
        <div
          className={`p-3.5 rounded-card bg-sky-50/90 text-ink/85 italic leading-relaxed break-words [overflow-wrap:anywhere] ${
            compact ? 'text-xs' : 'text-xs sm:text-sm'
          } ${passageRtl ? 'border-r-4 border-sky-600 text-right' : 'border-l-4 border-sky-600 text-left'}`}
          dir={passageRtl ? 'rtl' : 'ltr'}
        >
          <strong className="block not-italic font-heading font-semibold text-sky-900 mb-1 text-[10px] uppercase tracking-wider">
            {passageRtl ? 'مطالعہ عبارت / CASE STUDY PASSAGE:' : 'Case Study / Comprehension Passage:'}
          </strong>
          <MathText text={passage} as="div" dir={passageRtl ? 'rtl' : 'ltr'} />
        </div>
      )}

      {diagramSrc && (
        <div className="py-1.5 flex flex-col items-center justify-center">
          <img
            src={diagramSrc}
            alt={caption || 'Question Diagram'}
            className={`${compact ? 'max-h-52' : 'max-h-72'} max-w-full object-contain border border-border rounded-card bg-white p-2`}
          />
          {caption && (
            <div className="text-[11px] font-mono text-ink/60 mt-1 italic text-center">
              <MathText text={caption} as="span" />
            </div>
          )}
        </div>
      )}
    </div>
  );
};
