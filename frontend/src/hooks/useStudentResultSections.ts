import { useCallback, useMemo, useState } from 'react';
import type { StudentAttemptResult, StudentResultAnswerItem } from '../types';
import type { SectionTabItem } from '../components/attempts/SectionTabsBar';
import type { PaletteItemStatus, PaletteSectionGroup } from '../components/attempts/QuestionPalette';
import { groupByExamSections } from '../utils/examSections';

function classifyResultAnswer(ans: StudentResultAnswerItem): PaletteItemStatus {
  if (ans.pending_manual_review && ans.marks_awarded === null) return 'pending';
  if (ans.is_correct === true) return 'correct';
  if (
    ans.marks_awarded !== null &&
    ans.max_marks > 0 &&
    ans.marks_awarded > 0 &&
    ans.marks_awarded < ans.max_marks
  ) {
    return 'partial';
  }
  if (ans.is_correct === false) return 'incorrect';
  return 'pending';
}

export function useStudentResultSections(result: StudentAttemptResult | null) {
  const [activeSectionCode, setActiveSectionCode] = useState<string>('ALL');
  const [activeQuestionId, setActiveQuestionId] = useState<number | null>(null);

  const sections = useMemo(
    () => groupByExamSections(result?.answers || [], result?.sections),
    [result]
  );

  const visibleSections = useMemo(
    () => sections.filter((sec) => activeSectionCode === 'ALL' || sec.section_code === activeSectionCode),
    [sections, activeSectionCode]
  );

  const sectionTabs: SectionTabItem[] = useMemo(() => {
    return sections.map((sec) => {
      const earned = sec.items.reduce((sum, e) => sum + (Number(e.item.marks_awarded) || 0), 0);
      return {
        code: sec.section_code,
        title: sec.title,
        instructions: sec.instructions,
        totalMarks: sec.total_marks,
        count: sec.question_count,
        badgeText: `${earned % 1 === 0 ? earned : earned.toFixed(1)}/${sec.total_marks}`,
      };
    });
  }, [sections]);

  const paletteGroups: PaletteSectionGroup[] = useMemo(() => {
    return sections.map((sec) => ({
      sectionCode: sec.section_code,
      title: sec.title,
      items: sec.items.map((e) => ({
        questionId: e.item.question_id,
        displayNumber: e.displayNumber,
        status: classifyResultAnswer(e.item),
        active: activeQuestionId === e.item.question_id,
      })),
    }));
  }, [sections, activeQuestionId]);

  const jumpToQuestion = useCallback(
    (questionId: number, sectionCode?: string) => {
      if (activeSectionCode !== 'ALL' && sectionCode && sectionCode !== activeSectionCode) {
        setActiveSectionCode(sectionCode);
      }
      setActiveQuestionId(questionId);
      window.setTimeout(() => {
        const el = document.getElementById(`result-q-card-${questionId}`);
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 60);
    },
    [activeSectionCode]
  );

  return {
    sections,
    visibleSections,
    activeSectionCode,
    setActiveSectionCode,
    sectionTabs,
    paletteGroups,
    jumpToQuestion,
  };
}
