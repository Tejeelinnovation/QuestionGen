import type { ExamSectionMeta } from '../types';

export interface GroupedExamSection<T> {
  section_code: string;
  title: string;
  instructions: string;
  total_marks: number;
  question_count: number;
  items: Array<{ item: T; globalIndex: number; displayNumber: number; sectionNumber: number }>;
}

/**
 * Group questions/answers into ordered sections using backend `sections` metadata.
 * Gracefully falls back to a single "Section A — Questions" group for legacy attempts.
 */
export function groupByExamSections<
  T extends {
    question_id: number;
    section_code?: string;
    section_question_number?: number;
    global_question_number?: number;
    marks?: number;
    max_marks?: number;
  },
>(items: T[], sectionsMeta?: ExamSectionMeta[] | null): GroupedExamSection<T>[] {
  if (!items || items.length === 0) return [];

  const metaList = (sectionsMeta || []).filter((s) => s && s.section_code);
  if (metaList.length === 0) {
    const totalMarks = items.reduce(
      (sum, it) => sum + Number(it.marks ?? it.max_marks ?? 0),
      0
    );
    return [
      {
        section_code: 'A',
        title: 'All Questions',
        instructions: '',
        total_marks: totalMarks,
        question_count: items.length,
        items: items.map((item, idx) => ({
          item,
          globalIndex: idx,
          displayNumber: item.global_question_number ?? idx + 1,
          sectionNumber: item.section_question_number ?? idx + 1,
        })),
      },
    ];
  }

  const byId = new Map<number, { item: T; globalIndex: number }>();
  items.forEach((item, globalIndex) => {
    byId.set(item.question_id, { item, globalIndex });
  });

  const usedIds = new Set<number>();
  const result: GroupedExamSection<T>[] = [];
  let runningNum = 0;

  for (const sec of metaList) {
    const secItems: GroupedExamSection<T>['items'] = [];
    const orderedIds = Array.isArray(sec.question_ids) ? sec.question_ids : [];

    for (const qid of orderedIds) {
      const hit = byId.get(qid);
      if (hit && !usedIds.has(qid)) {
        usedIds.add(qid);
        runningNum += 1;
        secItems.push({
          item: hit.item,
          globalIndex: hit.globalIndex,
          displayNumber: hit.item.global_question_number ?? runningNum,
          sectionNumber: hit.item.section_question_number ?? secItems.length + 1,
        });
      }
    }

    // Fallback: include any item matching section_code not listed in question_ids
    items.forEach((item, globalIndex) => {
      if (!usedIds.has(item.question_id) && item.section_code === sec.section_code) {
        usedIds.add(item.question_id);
        runningNum += 1;
        secItems.push({
          item,
          globalIndex,
          displayNumber: item.global_question_number ?? runningNum,
          sectionNumber: item.section_question_number ?? secItems.length + 1,
        });
      }
    });

    if (secItems.length > 0) {
      result.push({
        section_code: sec.section_code,
        title: sec.title,
        instructions: sec.instructions || '',
        total_marks:
          sec.total_marks ||
          secItems.reduce((s, e) => s + Number(e.item.marks ?? e.item.max_marks ?? 0), 0),
        question_count: secItems.length,
        items: secItems,
      });
    }
  }

  // Catch any orphaned items so nothing is ever hidden
  const leftover = items
    .map((item, globalIndex) => ({ item, globalIndex }))
    .filter((entry) => !usedIds.has(entry.item.question_id));

  if (leftover.length > 0) {
    result.push({
      section_code: 'OTHER',
      title: 'Additional Questions',
      instructions: '',
      total_marks: leftover.reduce((s, e) => s + Number(e.item.marks ?? e.item.max_marks ?? 0), 0),
      question_count: leftover.length,
      items: leftover.map((entry, idx) => ({
        item: entry.item,
        globalIndex: entry.globalIndex,
        displayNumber: entry.item.global_question_number ?? runningNum + idx + 1,
        sectionNumber: idx + 1,
      })),
    });
  }

  return result;
}

/**
 * Extract clean short tab label from a full section title.
 * e.g., "Section A — Multiple Choice Questions / વિભાગ A — ..." -> "Section A"
 */
export function shortSectionTabLabel(sectionCode: string, title?: string): string {
  if (sectionCode && sectionCode !== 'OTHER') {
    return `Section ${sectionCode}`;
  }
  return title ? title.split('—')[0].split('/')[0].trim() : 'Section';
}

/* ── Zero-Migration Local Storage Persistence for "Mark for Review" & "Visited" ── */

const reviewStorageKey = (attemptId: number) => `qgs_attempt_${attemptId}_review`;
const visitedStorageKey = (attemptId: number) => `qgs_attempt_${attemptId}_visited`;

export function loadReviewFlags(attemptId: number): Set<number> {
  if (!attemptId) return new Set();
  try {
    const raw = window.localStorage.getItem(reviewStorageKey(attemptId));
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed.map(Number).filter(Number.isFinite)) : new Set();
  } catch {
    return new Set();
  }
}

export function saveReviewFlags(attemptId: number, ids: Set<number>): void {
  if (!attemptId) return;
  try {
    window.localStorage.setItem(reviewStorageKey(attemptId), JSON.stringify(Array.from(ids)));
  } catch {
    // Ignore storage quota errors
  }
}

export function loadVisitedFlags(attemptId: number): Set<number> {
  if (!attemptId) return new Set();
  try {
    const raw = window.localStorage.getItem(visitedStorageKey(attemptId));
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed.map(Number).filter(Number.isFinite)) : new Set();
  } catch {
    return new Set();
  }
}

export function saveVisitedFlags(attemptId: number, ids: Set<number>): void {
  if (!attemptId) return;
  try {
    window.localStorage.setItem(visitedStorageKey(attemptId), JSON.stringify(Array.from(ids)));
  } catch {
    // Ignore storage quota errors
  }
}

export function clearExamUiFlags(attemptId: number): void {
  if (!attemptId) return;
  try {
    window.localStorage.removeItem(reviewStorageKey(attemptId));
    window.localStorage.removeItem(visitedStorageKey(attemptId));
  } catch {
    // Ignore
  }
}
