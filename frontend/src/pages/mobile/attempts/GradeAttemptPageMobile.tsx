import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { attemptsApi } from '../../../api/attempts';
import { AIGradeMetaBanner } from '../../../components/attempts/AIGradeMetaBanner';
import {
  AttemptQuestionPrompt,
  SolutionKeyReference,
} from '../../../components/attempts/AttemptQuestionContent';
import { SectionTabsBar } from '../../../components/attempts/SectionTabsBar';
import { PaletteOverlay, QuestionPalette } from '../../../components/attempts/QuestionPalette';
import { MathText } from '../../../components/ui/MathText';
import { isRtlText } from '../../../utils/academicText';
import { useAuth } from '../../../auth/AuthContext';
import {
  useTeacherGradingNavigation,
  type TeacherFilterMode,
} from '../../../hooks/useTeacherGradingNavigation';
import type { TeacherAttemptDetail } from '../../../types';
import {
  ArrowLeft,
  CheckCircle2,
  Save,
  Check,
  X,
  AlertTriangle,
  FileText,
  LayoutGrid,
} from 'lucide-react';
import { SkeletonGradingDesk } from '../../../components/ui/skeleton';

interface GradeFormState {
  marks: string;
  isCorrect: boolean;
  feedback: string;
  isSaving: boolean;
  isSaved: boolean;
  error: string | null;
}

export const GradeAttemptPageMobile: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const attemptId = Number(id);
  const { dashboardPath } = useAuth();

  const [attempt, setAttempt] = useState<TeacherAttemptDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successBanner, setSuccessBanner] = useState<string | null>(null);
  const [gradingState, setGradingState] = useState<Record<number, GradeFormState>>({});
  const [paletteOpen, setPaletteOpen] = useState(false);

  const nav = useTeacherGradingNavigation(attempt);

  const fetchAttempt = async (showLoading = true) => {
    if (showLoading) setIsLoading(true);
    setErrorMessage(null);
    try {
      const data = await attemptsApi.getTeacherAttemptDetail(attemptId);
      setAttempt(data);

      const initialMap: Record<number, GradeFormState> = {};
      data.answers.forEach((ans) => {
        const isGraded = ans.marks_awarded !== null;
        initialMap[ans.question_id] = {
          marks: ans.marks_awarded !== null ? String(ans.marks_awarded) : '0',
          isCorrect: ans.is_correct ?? false,
          feedback: '',
          isSaving: false,
          isSaved: isGraded,
          error: null,
        };
      });
      setGradingState(initialMap);
    } catch (err: any) {
      setErrorMessage(
        err.response?.data?.detail || 'Failed to load attempt details for grading.'
      );
    } finally {
      if (showLoading) setIsLoading(false);
    }
  };

  useEffect(() => {
    if (attemptId) fetchAttempt(true);
  }, [attemptId]);

  const handleFieldChange = (
    questionId: number,
    field: 'marks' | 'isCorrect' | 'feedback',
    val: any
  ) => {
    setGradingState((prev) => ({
      ...prev,
      [questionId]: { ...prev[questionId], [field]: val, isSaved: false },
    }));
  };

  const handleSaveQuestionGrade = async (questionId: number, maxMarks: number) => {
    const state = gradingState[questionId];
    if (!state) return;

    const numMarks = parseFloat(state.marks);
    if (isNaN(numMarks) || numMarks < 0 || numMarks > maxMarks) {
      setGradingState((prev) => ({
        ...prev,
        [questionId]: { ...prev[questionId], error: `Marks must be between 0 and ${maxMarks}` },
      }));
      return;
    }

    setGradingState((prev) => ({
      ...prev,
      [questionId]: { ...prev[questionId], isSaving: true, error: null },
    }));

    try {
      const resp = await attemptsApi.gradeAnswer(attemptId, questionId, {
        marks_awarded: numMarks,
        is_correct: state.isCorrect,
      });

      setAttempt((prev) => {
        if (!prev) return null;
        return {
          ...prev,
          score: resp.attempt_score,
          status: resp.attempt_status,
          answers: prev.answers.map((a) =>
            a.question_id === questionId
              ? {
                  ...a,
                  marks_awarded: resp.marks_awarded,
                  is_correct: resp.is_correct,
                  needs_grading: false,
                  needs_review: false,
                  teacher_overridden: true,
                  grading_source: 'TEACHER_VERIFIED',
                }
              : a
          ),
        };
      });

      setGradingState((prev) => ({
        ...prev,
        [questionId]: {
          ...prev[questionId],
          marks: String(resp.marks_awarded),
          isCorrect: resp.is_correct,
          isSaving: false,
          isSaved: true,
          error: null,
        },
      }));
      setSuccessBanner(`Saved grade for Question #${questionId}`);
      setTimeout(() => setSuccessBanner(null), 3000);
    } catch (err: any) {
      const detail =
        err.response?.data?.detail ||
        err.response?.data?.non_field_errors?.[0] ||
        'Failed to save question grade.';
      setGradingState((prev) => ({
        ...prev,
        [questionId]: { ...prev[questionId], isSaving: false, error: detail },
      }));
    }
  };

  if (isLoading) return <SkeletonGradingDesk />;

  if (errorMessage || !attempt) {
    return (
      <div className="space-y-4 font-body py-6">
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
          {errorMessage || 'Attempt not found.'}
        </div>
        <Link
          to={dashboardPath}
          className="w-full py-3 px-4 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold flex items-center justify-center"
        >
          ← Return to Dashboard
        </Link>
      </div>
    );
  }

  const filterChips: Array<{ id: TeacherFilterMode; label: string; count: number }> = [
    { id: 'all', label: 'All', count: nav.counts.all },
    { id: 'needs_review', label: 'Review', count: nav.counts.needsReview },
    { id: 'ungraded', label: 'Ungraded', count: nav.counts.ungraded },
    { id: 'overridden', label: 'Edited', count: nav.counts.overridden },
  ];

  return (
    <div className="space-y-3.5 pb-16 font-body">
      <Link
        to={`/deliveries/${attempt.delivery}/results`}
        className="inline-flex items-center gap-1 text-xs font-heading font-semibold text-forest hover:underline"
      >
        <ArrowLeft className="w-4 h-4" />
        <span>Return to Results Roster</span>
      </Link>

      {/* Headline Card */}
      <div className="p-4 rounded-card bg-surface border border-border shadow-card space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-0.5 min-w-0">
            <span className="pill pill-forest text-[10px] py-0.5 px-2">Grading Portal</span>
            <h1 className="font-heading font-bold text-base text-ink truncate">
              {attempt.student_username}'s Attempt
            </h1>
            <div className="text-[11px] text-ink/60 font-mono truncate">{attempt.paper_title}</div>
          </div>
          <span
            className={`pill text-[10px] py-0.5 px-2 shrink-0 ${
              attempt.status === 'EVALUATED' ? 'pill-forest' : 'pill-ember'
            }`}
          >
            {attempt.status}
          </span>
        </div>

        <div className="flex items-center justify-between pt-2 border-t border-border/50 gap-2">
          <span className="font-heading font-bold text-sm text-forest">
            {attempt.score} / {attempt.max_score} Marks
          </span>

          <div className="flex items-center gap-1.5">
            {attempt.instructions && (
              <button
                type="button"
                onClick={() => nav.setShowInstructions((v) => !v)}
                className="px-2.5 py-1.5 rounded-pill border border-border bg-bg text-[10px] font-heading font-semibold text-ink/80 inline-flex items-center gap-1 cursor-pointer"
              >
                <FileText className="w-3 h-3 text-forest" />
                <span>Rules</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="px-2.5 py-1.5 rounded-pill bg-ink text-white text-[10px] font-heading font-semibold inline-flex items-center gap-1 cursor-pointer"
            >
              <LayoutGrid className="w-3 h-3" />
              <span>Palette</span>
            </button>
          </div>
        </div>

        {nav.showInstructions && attempt.instructions && (
          <div className="text-[11px] text-ink/75 leading-relaxed bg-bg p-2.5 rounded-card border border-border/70 whitespace-pre-line">
            {attempt.instructions}
          </div>
        )}
      </div>

      {nav.hasNeedsReviewOrUngraded && (
        <button
          type="button"
          onClick={nav.jumpNextNeedsReview}
          className="w-full py-2.5 px-3 rounded-pill bg-amber-500 text-white text-xs font-heading font-bold inline-flex items-center justify-center gap-1.5 cursor-pointer"
        >
          <AlertTriangle className="w-3.5 h-3.5" />
          <span>Next Needs Review ({nav.needsReviewOrUngradedCount}) →</span>
        </button>
      )}

      {successBanner && (
        <div className="rounded-card border border-forest/30 bg-forest/10 text-forest p-3 text-xs font-medium flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" />
          <span>{successBanner}</span>
        </div>
      )}

      {/* Section Tabs + Compact Filters */}
      <SectionTabsBar
        sections={nav.sectionTabs}
        activeCode={nav.activeSectionCode}
        onSelect={nav.setActiveSectionCode}
        showAllTab
        allTabLabel="All"
        compact
        defaultInstructionsOpen={false}
      />

      <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
        {filterChips.map((chip) => {
          const active = nav.filterMode === chip.id;
          return (
            <button
              key={chip.id}
              type="button"
              onClick={() => nav.setFilterMode(chip.id)}
              className={`shrink-0 px-2.5 py-1 rounded-pill text-[10px] font-heading font-semibold border cursor-pointer ${
                active ? 'bg-ink text-white border-ink' : 'bg-surface text-ink/70 border-border'
              }`}
            >
              {chip.label} ({chip.count})
            </button>
          );
        })}
      </div>

      {/* Question Grading Feed */}
      <div className="space-y-4">
        {nav.visibleSections.length === 0 ? (
          <div className="rounded-card border border-dashed border-border bg-surface p-8 text-center text-xs text-ink/55 space-y-2">
            <p>No questions match this filter.</p>
            <button
              type="button"
              onClick={() => {
                nav.setFilterMode('all');
                nav.setActiveSectionCode('ALL');
              }}
              className="text-forest font-semibold underline cursor-pointer"
            >
              Reset
            </button>
          </div>
        ) : (
          nav.visibleSections.map((sec) => (
            <div key={sec.section_code} className="space-y-3">
              {nav.activeSectionCode === 'ALL' && (
                <div className="rounded-card border border-border/80 bg-surface-muted/70 px-3 py-2">
                  <div className="font-heading font-bold text-xs text-ink">{sec.title}</div>
                  {sec.instructions && (
                    <div className="text-[10px] italic text-ink/65 mt-0.5">{sec.instructions}</div>
                  )}
                </div>
              )}

              {sec.items.map(({ item: ans, displayNumber }) => {
                const state = gradingState[ans.question_id] || {
                  marks: '0',
                  isCorrect: false,
                  feedback: '',
                  isSaving: false,
                  isSaved: false,
                  error: null,
                };
                const maxMarks = ans.max_marks || 1;
                const isLowConfidence = Boolean(ans.needs_review || ans.grading_source === 'AI_NEEDS_REVIEW');

                return (
                  <div
                    key={ans.question_id}
                    id={`grade-q-card-${ans.question_id}`}
                    className={`p-4 rounded-card bg-surface border shadow-xs space-y-3 ${
                      isLowConfidence
                        ? 'border-ember/60 border-l-4 border-l-ember bg-ember/[0.03]'
                        : 'border-border'
                    }`}
                  >
                    <div className="flex items-center justify-between border-b border-border/50 pb-2 text-xs">
                      <span className="font-mono font-bold text-forest">Question {displayNumber}</span>
                      <span className="pill pill-muted text-[10px] py-0.5">Max: {maxMarks} marks</span>
                    </div>

                    <AttemptQuestionPrompt
                      questionText={ans.question_text || ''}
                      questionTextEn={ans.question_text_en}
                      caseStudyPassage={ans.case_study_passage}
                      diagram={ans.diagram}
                      options={ans.options}
                      optionsEn={ans.options_en}
                      studentResponse={ans.student_response}
                      correctAnswer={ans.correct_answer}
                      questionType={ans.question_type}
                      compact
                      revealCorrectOption
                    />

                    <div className="p-2.5 rounded-card bg-bg border border-border space-y-1 text-xs">
                      <span className="text-[10px] font-mono text-ink/50 uppercase block">
                        Student's Submitted Answer:
                      </span>
                      {ans.student_response ? (
                        <div
                          className={`font-body text-xs text-ink leading-relaxed break-words [overflow-wrap:anywhere] ${
                            isRtlText(ans.student_response) ? 'text-right' : ''
                          }`}
                          dir={isRtlText(ans.student_response) ? 'rtl' : 'ltr'}
                        >
                          <MathText text={ans.student_response} as="div" dir={isRtlText(ans.student_response) ? 'rtl' : 'ltr'} />
                        </div>
                      ) : (
                        <div className="text-[11px] italic text-ink/40 font-mono">(No response recorded)</div>
                      )}
                    </div>

                    <AIGradeMetaBanner
                      gradingSource={ans.grading_source}
                      aiConfidence={ans.ai_confidence}
                      aiMarksSuggested={ans.ai_marks_suggested}
                      aiFeedback={ans.ai_feedback}
                      rubricBreakdown={ans.rubric_breakdown}
                      teacherOverridden={ans.teacher_overridden}
                    />

                    {ans.correct_answer !== undefined && ans.correct_answer !== null && (
                      <div className="p-2.5 rounded-card bg-forest/5 border border-forest/20 space-y-1 text-xs">
                        <span className="text-[10px] font-mono text-forest uppercase font-bold block">
                          Model / Expected Answer:
                        </span>
                        <SolutionKeyReference
                          correctAnswer={ans.correct_answer}
                          correctAnswerEn={ans.correct_answer_en}
                          questionType={ans.question_type}
                          options={ans.options}
                          optionsEn={ans.options_en}
                          compact
                        />
                      </div>
                    )}

                    <div className="p-3 rounded-card bg-surface-muted border border-border space-y-3">
                      {state.error && <div className="text-[11px] text-ember font-medium">{state.error}</div>}
                      <div className="grid grid-cols-2 gap-2">
                        <div className="space-y-1">
                          <label className="text-[11px] font-heading font-semibold text-ink block">Awarded Marks</label>
                          <input
                            type="number"
                            step="0.5"
                            min="0"
                            max={maxMarks}
                            value={state.marks}
                            onChange={(e) => handleFieldChange(ans.question_id, 'marks', e.target.value)}
                            className="w-full px-3 py-2 rounded-card bg-surface border border-border text-xs font-mono font-bold focus:border-forest focus:outline-none min-h-[40px]"
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="text-[11px] font-heading font-semibold text-ink block">Accuracy</label>
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => handleFieldChange(ans.question_id, 'isCorrect', true)}
                              className={`flex-1 py-2 rounded-card text-xs font-heading font-semibold flex items-center justify-center gap-1 min-h-[40px] cursor-pointer ${
                                state.isCorrect ? 'bg-forest text-white' : 'bg-surface border border-border text-ink/60'
                              }`}
                            >
                              <Check className="w-3.5 h-3.5" />
                              <span>Right</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => handleFieldChange(ans.question_id, 'isCorrect', false)}
                              className={`flex-1 py-2 rounded-card text-xs font-heading font-semibold flex items-center justify-center gap-1 min-h-[40px] cursor-pointer ${
                                !state.isCorrect ? 'bg-ember text-white' : 'bg-surface border border-border text-ink/60'
                              }`}
                            >
                              <X className="w-3.5 h-3.5" />
                              <span>Wrong</span>
                            </button>
                          </div>
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => handleSaveQuestionGrade(ans.question_id, maxMarks)}
                        disabled={state.isSaving}
                        className={`w-full py-2.5 px-3 rounded-pill font-heading font-semibold text-xs flex items-center justify-center gap-1.5 min-h-[42px] cursor-pointer ${
                          state.isSaved ? 'bg-forest/15 text-forest border border-forest/30' : 'bg-forest text-white shadow-xs'
                        }`}
                      >
                        <Save className="w-3.5 h-3.5" />
                        <span>{state.isSaving ? 'Saving...' : state.isSaved ? '✓ Grade Saved' : 'Save Question Score'}</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>

      {/* Mobile Grading Palette Bottom Sheet */}
      <PaletteOverlay open={paletteOpen} onClose={() => setPaletteOpen(false)} mode="sheet">
        <QuestionPalette
          groups={nav.paletteGroups}
          variant="teacher"
          title="Grading Navigator"
          onJump={(qid, secCode) => {
            nav.jumpToQuestion(qid, secCode);
            setPaletteOpen(false);
          }}
        />
      </PaletteOverlay>
    </div>
  );
};
