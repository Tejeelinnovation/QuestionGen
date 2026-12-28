import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { attemptsApi } from '../../api/attempts';
import { AIGradeMetaBanner } from '../../components/attempts/AIGradeMetaBanner';
import {
  AttemptQuestionPrompt,
  SolutionKeyReference,
} from '../../components/attempts/AttemptQuestionContent';
import { SectionTabsBar } from '../../components/attempts/SectionTabsBar';
import { QuestionPalette } from '../../components/attempts/QuestionPalette';
import { MathText } from '../../components/ui/MathText';
import { isRtlText } from '../../utils/academicText';
import { useAuth } from '../../auth/AuthContext';
import { useToast } from '../../context/ToastContext';
import {
  useTeacherGradingNavigation,
  type TeacherFilterMode,
} from '../../hooks/useTeacherGradingNavigation';
import type { TeacherAttemptDetail, TeacherAttemptAnswerItem } from '../../types';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { GradeAttemptPageTablet } from '../tablet/attempts/GradeAttemptPageTablet';
import { GradeAttemptPageMobile } from '../mobile/attempts/GradeAttemptPageMobile';
import { SkeletonGradingDesk } from '../../components/ui/skeleton';
import { AlertTriangle, ChevronDown, ChevronUp, FileText } from 'lucide-react';

interface GradeFormState {
  marks: string;
  isCorrect: boolean;
  isEditing: boolean;
  isSaving: boolean;
  error: string | null;
}

const GradeAttemptPageDesktop: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const attemptId = Number(id);
  const { dashboardPath } = useAuth();
  const toast = useToast();

  const [attempt, setAttempt] = useState<TeacherAttemptDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successBanner, setSuccessBanner] = useState<string | null>(null);
  const [gradingState, setGradingState] = useState<Record<number, GradeFormState>>({});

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
          isEditing: !isGraded,
          isSaving: false,
          error: null,
        };
      });
      setGradingState((prev) => ({ ...initialMap, ...prev }));
    } catch (err: any) {
      setErrorMessage(
        err.response?.data?.detail || 'Failed to load attempt details for grading.'
      );
    } finally {
      if (showLoading) setIsLoading(false);
    }
  };

  useEffect(() => {
    if (attemptId) {
      fetchAttempt(true);
    }
  }, [attemptId]);

  const handleGradeChange = (questionId: number, field: 'marks' | 'isCorrect', value: any) => {
    setGradingState((prev) => ({
      ...prev,
      [questionId]: {
        ...prev[questionId],
        [field]: value,
        error: null,
      },
    }));
  };

  const handleToggleEdit = (questionId: number, editState: boolean) => {
    setGradingState((prev) => ({
      ...prev,
      [questionId]: {
        ...prev[questionId],
        isEditing: editState,
        error: null,
      },
    }));
  };

  const handleQuickPreset = (questionId: number, maxMarks: number, preset: 'zero' | 'half' | 'full') => {
    let marksVal = '0';
    let isCorrectVal = false;
    if (preset === 'full') {
      marksVal = String(maxMarks);
      isCorrectVal = true;
    } else if (preset === 'half') {
      marksVal = String(maxMarks / 2);
      isCorrectVal = false;
    }
    setGradingState((prev) => ({
      ...prev,
      [questionId]: {
        ...prev[questionId],
        marks: marksVal,
        isCorrect: isCorrectVal,
        error: null,
      },
    }));
  };

  const handleSaveGrade = async (ans: TeacherAttemptAnswerItem) => {
    const qState = gradingState[ans.question_id];
    if (!qState) return;

    const parsedMarks = parseFloat(qState.marks);
    if (isNaN(parsedMarks) || parsedMarks < 0) {
      setGradingState((prev) => ({
        ...prev,
        [ans.question_id]: {
          ...prev[ans.question_id],
          error: 'Marks must be a valid positive number.',
        },
      }));
      return;
    }

    if (parsedMarks > ans.max_marks) {
      setGradingState((prev) => ({
        ...prev,
        [ans.question_id]: {
          ...prev[ans.question_id],
          error: `Marks cannot exceed max marks (${ans.max_marks}).`,
        },
      }));
      return;
    }

    setGradingState((prev) => ({
      ...prev,
      [ans.question_id]: { ...prev[ans.question_id], isSaving: true, error: null },
    }));
    setSuccessBanner(null);

    try {
      const resp = await attemptsApi.gradeAnswer(attemptId, ans.question_id, {
        marks_awarded: parsedMarks,
        is_correct: qState.isCorrect,
      });

      setAttempt((prev) => {
        if (!prev) return null;
        const updatedAnswers = prev.answers.map((a) => {
          if (a.question_id === ans.question_id) {
            return {
              ...a,
              marks_awarded: resp.marks_awarded,
              is_correct: resp.is_correct,
              needs_grading: false,
              needs_review: false,
              teacher_overridden: true,
              grading_source: 'TEACHER_VERIFIED',
            };
          }
          return a;
        });

        return {
          ...prev,
          score: resp.attempt_score,
          status: resp.attempt_status,
          answers: updatedAnswers,
        };
      });

      setGradingState((prev) => ({
        ...prev,
        [ans.question_id]: {
          ...prev[ans.question_id],
          isEditing: false,
          isSaving: false,
          marks: String(resp.marks_awarded),
          isCorrect: resp.is_correct,
          error: null,
        },
      }));

      const successMsg = `Grade saved for Question #${ans.question_id}: ${resp.marks_awarded} marks.`;
      setSuccessBanner(successMsg);
      toast.success(successMsg);
    } catch (err: any) {
      const errDetail =
        err.response?.data?.marks_awarded ||
        err.response?.data?.detail ||
        'Failed to save grade for this question.';
      const msg = typeof errDetail === 'string' ? errDetail : JSON.stringify(errDetail);
      setGradingState((prev) => ({
        ...prev,
        [ans.question_id]: {
          ...prev[ans.question_id],
          isSaving: false,
          error: msg,
        },
      }));
      toast.error(msg);
    }
  };

  if (isLoading) return <SkeletonGradingDesk />;

  if (errorMessage || !attempt) {
    return (
      <div className="max-w-2xl mx-auto p-6 space-y-4 font-body">
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
          {errorMessage || 'Attempt record not found.'}
        </div>
        <Link to={dashboardPath} className="text-xs font-heading font-semibold text-forest hover:underline">
          ← Return to Dashboard
        </Link>
      </div>
    );
  }

  const isEvaluated = attempt.status === 'EVALUATED';
  const pendingCount = attempt.answers.filter((a) => a.marks_awarded === null).length;

  const filterChips: Array<{ id: TeacherFilterMode; label: string; count: number }> = [
    { id: 'all', label: 'All', count: nav.counts.all },
    { id: 'needs_review', label: 'Needs Review', count: nav.counts.needsReview },
    { id: 'ungraded', label: 'Ungraded', count: nav.counts.ungraded },
    { id: 'overridden', label: 'Overridden', count: nav.counts.overridden },
  ];

  return (
    <div className="max-w-6xl mx-auto pb-20 font-body space-y-5">
      {/* Top Utility Nav */}
      <div className="flex items-center justify-between text-xs">
        <Link
          to={`/deliveries/${attempt.delivery}/results`}
          className="font-heading font-semibold text-forest hover:underline flex items-center gap-1"
        >
          ← Return to Results Roster
        </Link>
        <Link
          to={dashboardPath}
          className="font-heading font-medium text-ink/60 hover:text-ink transition-colors"
        >
          Dashboard
        </Link>
      </div>

      {/* Sticky Running Score & Progress Ticker */}
      <div className="sticky top-20 z-30 bg-surface/95 backdrop-blur-sm border border-border rounded-card p-5 shadow-float space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-heading font-bold text-base text-ink">
                {attempt.paper_title || 'Question Paper'}
              </span>
              <span className={`pill text-[10px] font-semibold ${isEvaluated ? 'pill-forest' : 'pill-grape'}`}>
                {isEvaluated ? 'Evaluated' : 'Pending Grading'}
              </span>
              {attempt.instructions && (
                <button
                  type="button"
                  onClick={() => nav.setShowInstructions((v) => !v)}
                  className="inline-flex items-center gap-1 text-[11px] font-heading font-semibold px-2.5 py-0.5 rounded-pill border border-border bg-bg text-ink/75 hover:text-ink cursor-pointer"
                >
                  <FileText className="w-3 h-3 text-forest" />
                  <span>Paper Instructions</span>
                  {nav.showInstructions ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                </button>
              )}
            </div>

            <div className="text-xs text-ink/60 font-mono">
              Candidate: <strong className="text-ink font-semibold">{attempt.student_username}</strong> (ID #{attempt.student_id})
            </div>
          </div>

          <div className="flex items-center gap-6 self-end sm:self-auto border-t sm:border-t-0 sm:border-l border-border pt-2 sm:pt-0 sm:pl-6">
            <div>
              <div className="text-[10px] font-mono uppercase text-ink/50 mb-0.5">
                Current Score Total
              </div>
              <div className="flex items-baseline gap-1.5">
                <span className="font-heading font-bold text-2xl sm:text-3xl text-forest">
                  {attempt.score !== null ? attempt.score : 0}
                </span>
                <span className="font-heading font-normal text-sm text-ink/40">
                  / {attempt.max_score} Marks
                </span>
              </div>
            </div>

            <div className="text-right">
              <div className="text-[10px] font-mono uppercase text-ink/50 mb-0.5">
                Evaluation Progress
              </div>
              <span className={`pill text-xs font-semibold ${pendingCount > 0 ? 'pill-ember' : 'pill-forest'}`}>
                {pendingCount === 0 ? '✓ Complete' : `${pendingCount} Left to Grade`}
              </span>
            </div>
          </div>
        </div>

        {nav.showInstructions && attempt.instructions && (
          <div className="text-xs text-ink/75 leading-relaxed bg-bg p-3.5 rounded-card border border-border/70 whitespace-pre-line">
            <span className="font-heading font-semibold text-ink block mb-1">
              General Examination Instructions:
            </span>
            {attempt.instructions}
          </div>
        )}
      </div>

      {successBanner && (
        <div className="rounded-card border border-forest/30 bg-forest/10 text-forest p-3.5 text-xs font-semibold flex items-start gap-2">
          <span className="font-bold text-sm">✓</span>
          <span>{successBanner}</span>
        </div>
      )}

      {isEvaluated && (
        <div className="rounded-card border border-forest/30 bg-forest/10 text-forest p-3.5 text-xs font-semibold flex items-center gap-2">
          <span>✓</span>
          <span>All candidate responses evaluated. This attempt is marked as <strong>EVALUATED</strong>.</span>
        </div>
      )}

      {/* Main 2-Column Workspace: Left Sections + Cards, Right Sticky Palette + Filters */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <div className="lg:col-span-8 space-y-5 min-w-0">
          <SectionTabsBar
            sections={nav.sectionTabs}
            activeCode={nav.activeSectionCode}
            onSelect={nav.setActiveSectionCode}
            showAllTab
            allTabLabel={`All Sections (${attempt.answers.length})`}
          />

          {nav.visibleSections.length === 0 ? (
            <div className="rounded-card border border-dashed border-border bg-surface p-10 text-center text-xs text-ink/55 space-y-2">
              <p>No questions match the selected filter in this section.</p>
              <button
                type="button"
                onClick={() => {
                  nav.setFilterMode('all');
                  nav.setActiveSectionCode('ALL');
                }}
                className="text-forest font-heading font-semibold underline cursor-pointer"
              >
                Reset Filters
              </button>
            </div>
          ) : (
            nav.visibleSections.map((sec) => (
              <div key={sec.section_code} className="space-y-4">
                {nav.activeSectionCode === 'ALL' && (
                  <div className="rounded-card border border-border/90 bg-surface-muted/70 px-4 py-2.5 flex flex-col sm:flex-row sm:items-baseline justify-between gap-1">
                    <div className="space-y-0.5">
                      <h2 className="font-heading font-bold text-sm text-ink">{sec.title}</h2>
                      {sec.instructions && (
                        <p className="text-[11px] italic text-ink/65">{sec.instructions}</p>
                      )}
                    </div>
                    <span className="font-mono text-[11px] font-semibold text-ink/60 shrink-0">
                      {sec.question_count} Q • {sec.total_marks} Marks
                    </span>
                  </div>
                )}

                {sec.items.map(({ item: ans, displayNumber }) => {
                  const qState = gradingState[ans.question_id] || {
                    marks: '0',
                    isCorrect: false,
                    isEditing: true,
                    isSaving: false,
                    error: null,
                  };
                  const isObjective = ans.question_type === 'MCQ';
                  const isGraded = ans.marks_awarded !== null;
                  const isPending = !isGraded;
                  const isLowConfidence = Boolean(ans.needs_review || ans.grading_source === 'AI_NEEDS_REVIEW');
                  const isActive = nav.activeQuestionId === ans.question_id;

                  return (
                    <div
                      key={ans.question_id}
                      id={`grade-q-card-${ans.question_id}`}
                      onClick={() => nav.setActiveQuestionId(ans.question_id)}
                      className={`bg-surface border rounded-card p-6 shadow-card space-y-4 transition-all ${
                        isActive ? 'ring-2 ring-ink/20' : ''
                      } ${
                        isLowConfidence
                          ? 'border-ember/60 border-l-4 border-l-ember bg-ember/[0.03]'
                          : isPending
                          ? 'border-ember/40 bg-surface'
                          : 'border-border'
                      }`}
                    >
                      <div className="flex items-center justify-between border-b border-border/70 pb-3">
                        <div className="flex items-center gap-2.5">
                          <span className="font-mono font-bold text-xs bg-bg border border-border px-2.5 py-1 rounded-sm text-ink">
                            Q{displayNumber < 10 ? `0${displayNumber}` : displayNumber}
                          </span>
                          <span className="pill pill-muted text-[10px]">{ans.question_type}</span>
                          <span className="font-mono text-xs text-ink/50">
                            Max: {ans.max_marks} {ans.max_marks === 1 ? 'Mark' : 'Marks'}
                          </span>
                        </div>

                        <div>
                          {isGraded ? (
                            <span className="font-mono text-xs font-bold text-forest bg-forest/10 px-3 py-1 rounded-pill">
                              Awarded: {ans.marks_awarded} / {ans.max_marks} pts
                            </span>
                          ) : (
                            <span className="pill pill-ember text-[10px] font-semibold">
                              Needs Teacher Grading
                            </span>
                          )}
                        </div>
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
                        revealCorrectOption
                      />

                      <div className="bg-bg border-2 border-border/80 rounded-card p-5 space-y-2">
                        <div className="flex items-center justify-between text-[11px] font-mono uppercase tracking-wider text-ink/50">
                          <span>Student's Submitted Response</span>
                          <span className="text-forest font-bold font-heading">Primary Reading Target</span>
                        </div>

                        {ans.student_response ? (
                          <div
                            className={`font-body text-sm sm:text-base font-medium text-ink leading-relaxed break-words [overflow-wrap:anywhere] ${
                              isRtlText(ans.student_response) ? 'text-right' : ''
                            }`}
                            dir={isRtlText(ans.student_response) ? 'rtl' : 'ltr'}
                          >
                            <MathText text={ans.student_response} as="div" dir={isRtlText(ans.student_response) ? 'rtl' : 'ltr'} />
                          </div>
                        ) : (
                          <div className="text-xs italic text-ink/40 font-mono">
                            (No response submitted by candidate)
                          </div>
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
                        <div className="bg-forest/5 border border-forest/20 rounded-card p-3.5 text-xs text-forest space-y-1">
                          <span className="font-mono uppercase text-[10px] tracking-wider font-semibold block">
                            Solution Key Reference:
                          </span>
                          <SolutionKeyReference
                            correctAnswer={ans.correct_answer}
                            correctAnswerEn={ans.correct_answer_en}
                            questionType={ans.question_type}
                            options={ans.options}
                            optionsEn={ans.options_en}
                          />
                        </div>
                      )}

                      {isObjective ? (
                        <div className="pt-2 border-t border-border flex items-center justify-between text-xs text-ink/60 font-mono">
                          <span>Auto-evaluated Objective Question</span>
                          <span className={`font-bold ${ans.is_correct ? 'text-forest' : 'text-ember'}`}>
                            {ans.is_correct ? '✓ Correct Answer' : '✗ Incorrect Answer'} ({ans.marks_awarded} pts)
                          </span>
                        </div>
                      ) : (
                        <div className="pt-3 border-t border-border">
                          {qState.isEditing ? (
                            <div className="bg-surface-muted border border-border rounded-card p-4 space-y-3">
                              <div className="flex flex-wrap items-center justify-between gap-4">
                                <div className="flex items-center gap-3">
                                  <label className="text-xs font-heading font-semibold text-ink uppercase">
                                    Award Marks:
                                  </label>
                                  <input
                                    type="number"
                                    step="0.5"
                                    min="0"
                                    max={ans.max_marks}
                                    value={qState.marks}
                                    onChange={(e) => handleGradeChange(ans.question_id, 'marks', e.target.value)}
                                    disabled={qState.isSaving}
                                    className="w-20 rounded-card border border-border bg-surface px-3 py-1.5 text-sm font-bold text-ink text-center focus:border-forest focus:outline-none"
                                  />
                                  <span className="text-xs font-mono text-ink/50">/ {ans.max_marks} max</span>

                                  <div className="flex items-center gap-1.5 pl-2 border-l border-border">
                                    <button
                                      type="button"
                                      onClick={() => handleQuickPreset(ans.question_id, ans.max_marks, 'zero')}
                                      className="px-2 py-1 text-[10px] font-mono rounded bg-surface border border-border text-ink hover:bg-surface-muted cursor-pointer"
                                    >
                                      0
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => handleQuickPreset(ans.question_id, ans.max_marks, 'half')}
                                      className="px-2 py-1 text-[10px] font-mono rounded bg-surface border border-border text-ink hover:bg-surface-muted cursor-pointer"
                                    >
                                      ½
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => handleQuickPreset(ans.question_id, ans.max_marks, 'full')}
                                      className="px-2 py-1 text-[10px] font-mono rounded bg-forest/10 border border-forest/30 text-forest font-bold hover:bg-forest/20 cursor-pointer"
                                    >
                                      Full ({ans.max_marks})
                                    </button>
                                  </div>
                                </div>

                                <div className="flex items-center gap-4">
                                  <label className="flex items-center gap-2 cursor-pointer text-xs font-heading font-medium text-ink">
                                    <input
                                      type="checkbox"
                                      checked={qState.isCorrect}
                                      onChange={(e) => handleGradeChange(ans.question_id, 'isCorrect', e.target.checked)}
                                      disabled={qState.isSaving}
                                      className="rounded text-forest focus:ring-forest accent-forest"
                                    />
                                    <span>Mark Correct</span>
                                  </label>

                                  <div className="flex items-center gap-2">
                                    {isGraded && (
                                      <button
                                        type="button"
                                        onClick={() => handleToggleEdit(ans.question_id, false)}
                                        disabled={qState.isSaving}
                                        className="px-3 py-1.5 text-xs font-heading font-medium rounded-pill border border-border bg-surface text-ink hover:bg-surface-muted cursor-pointer"
                                      >
                                        Cancel
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() => handleSaveGrade(ans)}
                                      disabled={qState.isSaving}
                                      className="px-5 py-1.5 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90 shadow-sm cursor-pointer disabled:opacity-50"
                                    >
                                      {qState.isSaving ? 'Saving...' : 'Save Grade'}
                                    </button>
                                  </div>
                                </div>
                              </div>

                              {qState.error && (
                                <p className="text-xs text-ember font-medium pt-1">{qState.error}</p>
                              )}
                            </div>
                          ) : (
                            <div className="flex items-center justify-between text-xs py-1">
                              <div className="flex items-center gap-3">
                                <span className="font-mono font-bold text-forest">
                                  Graded: {ans.marks_awarded} / {ans.max_marks} pts
                                </span>
                                <span className={`pill text-[10px] ${ans.is_correct ? 'pill-forest' : 'pill-ember'}`}>
                                  {ans.is_correct ? 'Correct' : 'Partial / Incorrect'}
                                </span>
                              </div>
                              <button
                                type="button"
                                onClick={() => handleToggleEdit(ans.question_id, true)}
                                className="font-heading font-semibold text-xs text-forest hover:underline cursor-pointer"
                              >
                                Edit Grade ✎
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ))
          )}
        </div>

        {/* Sticky Right Grading Navigator */}
        <aside className="lg:col-span-4 lg:sticky lg:top-44 bg-surface border border-border rounded-card p-5 shadow-card space-y-4">
          <QuestionPalette
            groups={nav.paletteGroups}
            variant="teacher"
            title="Grading Navigator"
            onJump={(qid, secCode) => nav.jumpToQuestion(qid, secCode)}
            headerSlot={
              <div className="space-y-2.5">
                {nav.hasNeedsReviewOrUngraded && (
                  <button
                    type="button"
                    onClick={nav.jumpNextNeedsReview}
                    className="w-full py-2.5 px-3 rounded-pill bg-amber-500 text-white text-xs font-heading font-bold hover:bg-amber-600 transition-colors cursor-pointer inline-flex items-center justify-center gap-1.5"
                  >
                    <AlertTriangle className="w-3.5 h-3.5" />
                    <span>Next Needs Review ({nav.needsReviewOrUngradedCount}) →</span>
                  </button>
                )}

                <div className="flex flex-wrap gap-1.5">
                  {filterChips.map((chip) => {
                    const active = nav.filterMode === chip.id;
                    return (
                      <button
                        key={chip.id}
                        type="button"
                        onClick={() => nav.setFilterMode(chip.id)}
                        className={`px-2.5 py-1 rounded-pill text-[10px] font-heading font-semibold border cursor-pointer transition-colors ${
                          active
                            ? 'bg-ink text-white border-ink'
                            : 'bg-bg text-ink/70 border-border hover:border-border-strong'
                        }`}
                      >
                        {chip.label} ({chip.count})
                      </button>
                    );
                  })}
                </div>
              </div>
            }
          />
        </aside>
      </div>

      {/* Footer Navigation */}
      <div className="pt-6 border-t border-border flex items-center justify-between">
        <Link
          to={`/deliveries/${attempt.delivery}/results`}
          className="px-5 py-2.5 text-xs font-heading font-semibold rounded-pill border border-border bg-surface text-ink hover:bg-surface-muted transition-colors"
        >
          ← Return to Results Roster
        </Link>
        <Link
          to={dashboardPath}
          className="text-xs font-heading font-medium text-ink/60 hover:text-ink transition-colors"
        >
          Dashboard
        </Link>
      </div>
    </div>
  );
};

export const GradeAttemptPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') {
    return <GradeAttemptPageMobile key="mobile" />;
  }
  if (breakpoint === 'tablet') {
    return <GradeAttemptPageTablet key="tablet" />;
  }
  return <GradeAttemptPageDesktop key="desktop" />;
};
