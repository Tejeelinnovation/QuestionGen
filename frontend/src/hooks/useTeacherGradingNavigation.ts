import { useCallback, useMemo, useState } from 'react';
import type { TeacherAttemptAnswerItem, TeacherAttemptDetail } from '../types';
import type { SectionTabItem } from '../components/attempts/SectionTabsBar';
import type { PaletteItemStatus, PaletteSectionGroup } from '../components/attempts/QuestionPalette';
import { groupByExamSections } from '../utils/examSections';

export type TeacherFilterMode = 'all' | 'needs_review' | 'ungraded' | 'overridden';

function classifyTeacherAnswer(ans: TeacherAttemptAnswerItem): PaletteItemStatus {
  if (ans.needs_review || ans.grading_source === 'AI_NEEDS_REVIEW') return 'needs_review';
  if (ans.marks_awarded === null) return 'ungraded';
  if (ans.teacher_overridden) return 'overridden';
  return 'graded';
}

export function useTeacherGradingNavigation(attempt: TeacherAttemptDetail | null) {
  const [activeSectionCode, setActiveSectionCode] = useState<string>('ALL');
  const [filterMode, setFilterMode] = useState<TeacherFilterMode>('all');
  const [activeQuestionId, setActiveQuestionId] = useState<number | null>(null);
  const [showInstructions, setShowInstructions] = useState(false);

  const sections = useMemo(
    () => groupByExamSections(attempt?.answers || [], attempt?.sections),
    [attempt]
  );

  const counts = useMemo(() => {
    const all = attempt?.answers || [];
    let needsReview = 0;
    let ungraded = 0;
    let overridden = 0;
    for (const ans of all) {
      if (ans.needs_review || ans.grading_source === 'AI_NEEDS_REVIEW') needsReview += 1;
      if (ans.marks_awarded === null) ungraded += 1;
      if (ans.teacher_overridden) overridden += 1;
    }
    return { all: all.length, needsReview, ungraded, overridden };
  }, [attempt]);

  const matchesFilter = useCallback(
    (ans: TeacherAttemptAnswerItem): boolean => {
      if (filterMode === 'needs_review') {
        return Boolean(ans.needs_review || ans.grading_source === 'AI_NEEDS_REVIEW');
      }
      if (filterMode === 'ungraded') return ans.marks_awarded === null;
      if (filterMode === 'overridden') return Boolean(ans.teacher_overridden);
      return true;
    },
    [filterMode]
  );

  const visibleSections = useMemo(() => {
    return sections
      .filter((sec) => activeSectionCode === 'ALL' || sec.section_code === activeSectionCode)
      .map((sec) => ({
        ...sec,
        items: sec.items.filter((entry) => matchesFilter(entry.item)),
      }))
      .filter((sec) => sec.items.length > 0);
  }, [sections, activeSectionCode, matchesFilter]);

  const sectionTabs: SectionTabItem[] = useMemo(() => {
    return sections.map((sec) => {
      const flagged = sec.items.filter(
        (e) =>
          e.item.needs_review ||
          e.item.grading_source === 'AI_NEEDS_REVIEW' ||
          e.item.marks_awarded === null
      ).length;
      const graded = sec.items.filter((e) => e.item.marks_awarded !== null).length;
      return {
        code: sec.section_code,
        title: sec.title,
        instructions: sec.instructions,
        totalMarks: sec.total_marks,
        count: sec.question_count,
        badgeText: `${graded}/${sec.question_count}`,
        alertCount: flagged > 0 ? flagged : undefined,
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
        status: classifyTeacherAnswer(e.item),
        active: activeQuestionId === e.item.question_id,
      })),
    }));
  }, [sections, activeQuestionId]);

  const orderedNeedsReview = useMemo(() => {
    return sections.flatMap((sec) =>
      sec.items
        .filter(
          (e) =>
            e.item.needs_review ||
            e.item.grading_source === 'AI_NEEDS_REVIEW' ||
            e.item.marks_awarded === null
        )
        .map((e) => ({ questionId: e.item.question_id, sectionCode: sec.section_code }))
    );
  }, [sections]);

  const scrollToCard = (questionId: number) => {
    window.setTimeout(() => {
      const el = document.getElementById(`grade-q-card-${questionId}`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }, 60);
  };

  const jumpToQuestion = useCallback(
    (questionId: number, sectionCode?: string) => {
      setFilterMode('all');
      if (activeSectionCode !== 'ALL' && sectionCode && sectionCode !== activeSectionCode) {
        setActiveSectionCode(sectionCode);
      }
      setActiveQuestionId(questionId);
      scrollToCard(questionId);
    },
    [activeSectionCode]
  );

  const jumpNextNeedsReview = useCallback(() => {
    if (orderedNeedsReview.length === 0) return;
    const curIdx = orderedNeedsReview.findIndex((it) => it.questionId === activeQuestionId);
    const next = orderedNeedsReview[(curIdx + 1) % orderedNeedsReview.length];
    jumpToQuestion(next.questionId, next.sectionCode);
  }, [orderedNeedsReview, activeQuestionId, jumpToQuestion]);

  return {
    sections,
    visibleSections,
    activeSectionCode,
    setActiveSectionCode,
    filterMode,
    setFilterMode,
    activeQuestionId,
    setActiveQuestionId,
    showInstructions,
    setShowInstructions,
    counts,
    sectionTabs,
    paletteGroups,
    hasNeedsReviewOrUngraded: orderedNeedsReview.length > 0,
    needsReviewOrUngradedCount: orderedNeedsReview.length,
    jumpToQuestion,
    jumpNextNeedsReview,
  };
}
