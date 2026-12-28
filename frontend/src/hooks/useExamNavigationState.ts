import { useCallback, useEffect, useMemo, useState } from 'react';
import type { AttemptQuestionItem, AttemptStartResponse } from '../types';
import type { SectionTabItem } from '../components/attempts/SectionTabsBar';
import type { PaletteItemStatus, PaletteSectionGroup } from '../components/attempts/QuestionPalette';
import type { SubmitSectionSummaryItem } from '../components/attempts/ConfirmSubmitModal';
import {
  clearExamUiFlags,
  groupByExamSections,
  loadReviewFlags,
  loadVisitedFlags,
  saveReviewFlags,
  saveVisitedFlags,
} from '../utils/examSections';

/**
 * Shared client-side section navigation, Focus/Section-List mode, Mark for Review,
 * and Visited state for Student Live Online Exams (Desktop, Tablet, Mobile).
 * Zero backend migrations — review & visited flags persist per attempt in localStorage.
 */
export function useExamNavigationState(
  attemptData: AttemptStartResponse | null,
  answers: Record<number, string>
) {
  const [activeSectionCode, setActiveSectionCode] = useState<string>('A');
  const [activeQuestionId, setActiveQuestionId] = useState<number | null>(null);
  const [viewMode, setViewMode] = useState<'single' | 'list'>('single');
  const [reviewIds, setReviewIds] = useState<Set<number>>(new Set());
  const [visitedIds, setVisitedIds] = useState<Set<number>>(new Set());
  const [showInstructions, setShowInstructions] = useState(false);

  const sections = useMemo(
    () => groupByExamSections(attemptData?.questions || [], attemptData?.sections),
    [attemptData]
  );

  // Ordered flat list matching section order so Prev / Next flows seamlessly across A -> B -> C
  const orderedEntries = useMemo(() => {
    return sections.flatMap((sec) =>
      sec.items.map((entry) => ({
        ...entry,
        sectionCode: sec.section_code,
        sectionTitle: sec.title,
      }))
    );
  }, [sections]);

  // Initialize state when attempt loads
  useEffect(() => {
    if (!attemptData) return;
    const savedReview = loadReviewFlags(attemptData.attempt_id);
    const savedVisited = loadVisitedFlags(attemptData.attempt_id);

    const first = orderedEntries[0];
    if (first) {
      setActiveSectionCode((prev) =>
        sections.some((s) => s.section_code === prev) ? prev : first.sectionCode
      );
      setActiveQuestionId((prev) =>
        prev !== null && orderedEntries.some((e) => e.item.question_id === prev)
          ? prev
          : first.item.question_id
      );
      if (!savedVisited.has(first.item.question_id)) {
        savedVisited.add(first.item.question_id);
        saveVisitedFlags(attemptData.attempt_id, savedVisited);
      }
    }
    setReviewIds(savedReview);
    setVisitedIds(savedVisited);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptData?.attempt_id, sections.length]);

  const markVisited = useCallback(
    (questionId: number) => {
      if (!attemptData) return;
      setVisitedIds((prev) => {
        if (prev.has(questionId)) return prev;
        const next = new Set(prev);
        next.add(questionId);
        saveVisitedFlags(attemptData.attempt_id, next);
        return next;
      });
    },
    [attemptData]
  );

  const toggleReview = useCallback(
    (questionId: number) => {
      if (!attemptData) return;
      setReviewIds((prev) => {
        const next = new Set(prev);
        if (next.has(questionId)) {
          next.delete(questionId);
        } else {
          next.add(questionId);
        }
        saveReviewFlags(attemptData.attempt_id, next);
        return next;
      });
    },
    [attemptData]
  );

  const clearFlags = useCallback(() => {
    if (attemptData) {
      clearExamUiFlags(attemptData.attempt_id);
    }
    setReviewIds(new Set());
    setVisitedIds(new Set());
  }, [attemptData]);

  const activeOrderIndex = useMemo(() => {
    if (activeQuestionId === null) return 0;
    const idx = orderedEntries.findIndex((e) => e.item.question_id === activeQuestionId);
    return idx >= 0 ? idx : 0;
  }, [orderedEntries, activeQuestionId]);

  const activeEntry = orderedEntries[activeOrderIndex] || null;
  const activeQuestion: AttemptQuestionItem | null = activeEntry ? activeEntry.item : null;

  const activeSection = useMemo(
    () => sections.find((s) => s.section_code === activeSectionCode) || sections[0] || null,
    [sections, activeSectionCode]
  );

  const jumpToQuestion = useCallback(
    (questionId: number, sectionCode?: string) => {
      const hit = orderedEntries.find((e) => e.item.question_id === questionId);
      if (hit) {
        setActiveQuestionId(questionId);
        setActiveSectionCode(sectionCode || hit.sectionCode);
        markVisited(questionId);
      }
    },
    [orderedEntries, markVisited]
  );

  const selectSection = useCallback(
    (code: string) => {
      const sec = sections.find((s) => s.section_code === code);
      if (!sec) return;
      setActiveSectionCode(code);
      if (sec.items.length > 0) {
        const firstId = sec.items[0].item.question_id;
        setActiveQuestionId(firstId);
        markVisited(firstId);
      }
    },
    [sections, markVisited]
  );

  const goNext = useCallback(() => {
    if (activeOrderIndex < orderedEntries.length - 1) {
      const next = orderedEntries[activeOrderIndex + 1];
      setActiveQuestionId(next.item.question_id);
      setActiveSectionCode(next.sectionCode);
      markVisited(next.item.question_id);
    }
  }, [activeOrderIndex, orderedEntries, markVisited]);

  const goPrev = useCallback(() => {
    if (activeOrderIndex > 0) {
      const prev = orderedEntries[activeOrderIndex - 1];
      setActiveQuestionId(prev.item.question_id);
      setActiveSectionCode(prev.sectionCode);
      markVisited(prev.item.question_id);
    }
  }, [activeOrderIndex, orderedEntries, markVisited]);

  const sectionTabs: SectionTabItem[] = useMemo(() => {
    return sections.map((sec) => {
      const answered = sec.items.filter(
        (e) => (answers[e.item.question_id] || '').trim().length > 0
      ).length;
      const rev = sec.items.filter((e) => reviewIds.has(e.item.question_id)).length;
      return {
        code: sec.section_code,
        title: sec.title,
        instructions: sec.instructions,
        totalMarks: sec.total_marks,
        count: sec.question_count,
        badgeText: `${answered}/${sec.question_count}`,
        alertCount: rev > 0 ? rev : undefined,
      };
    });
  }, [sections, answers, reviewIds]);

  const paletteGroups: PaletteSectionGroup[] = useMemo(() => {
    return sections.map((sec) => ({
      sectionCode: sec.section_code,
      title: sec.title,
      items: sec.items.map((e) => {
        const qid = e.item.question_id;
        const isAns = (answers[qid] || '').trim().length > 0;
        const isRev = reviewIds.has(qid);
        const isVis = visitedIds.has(qid);
        let status: PaletteItemStatus = 'not_visited';
        if (isAns && isRev) status = 'answered_review';
        else if (isRev) status = 'review';
        else if (isAns) status = 'answered';
        else if (isVis) status = 'visited_unanswered';
        return {
          questionId: qid,
          displayNumber: e.displayNumber,
          status,
          active: activeQuestionId === qid,
        };
      }),
    }));
  }, [sections, answers, reviewIds, visitedIds, activeQuestionId]);

  const sectionBreakdown: SubmitSectionSummaryItem[] = useMemo(() => {
    return sections.map((sec) => ({
      sectionCode: sec.section_code,
      title: sec.title,
      answered: sec.items.filter((e) => (answers[e.item.question_id] || '').trim().length > 0).length,
      review: sec.items.filter((e) => reviewIds.has(e.item.question_id)).length,
      total: sec.question_count,
    }));
  }, [sections, answers, reviewIds]);

  return {
    sections,
    orderedEntries,
    activeSectionCode,
    activeSection,
    activeQuestionId,
    activeOrderIndex,
    activeEntry,
    activeQuestion,
    viewMode,
    setViewMode,
    reviewIds,
    reviewCount: reviewIds.size,
    showInstructions,
    setShowInstructions,
    sectionTabs,
    paletteGroups,
    sectionBreakdown,
    jumpToQuestion,
    selectSection,
    toggleReview,
    goNext,
    goPrev,
    clearFlags,
  };
}
