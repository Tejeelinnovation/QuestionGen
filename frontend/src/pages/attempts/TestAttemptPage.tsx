import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { attemptsApi } from '../../api/attempts';
import { useToast } from '../../context/ToastContext';
import type { AttemptQuestionItem, AttemptStartResponse, ExamOverviewResponse } from '../../types';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { useExamProctoring } from '../../hooks/useExamProctoring';
import { ProctoringWarningModal } from '../../components/attempts/ProctoringWarningModal';
import { TestAttemptPageTablet } from '../tablet/attempts/TestAttemptPageTablet';
import { TestAttemptPageMobile } from '../mobile/attempts/TestAttemptPageMobile';
import { SkeletonExamEnvironment } from '../../components/ui/skeleton';
import {
  Maximize2,
  ShieldAlert,
  Clock,
  Wifi,
  WifiOff,
  RefreshCw,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  FileText,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { useExamCountdown } from '../../hooks/useExamCountdown';
import { ConfirmSubmitModal } from '../../components/attempts/ConfirmSubmitModal';
import { useOfflineExamSync } from '../../hooks/useOfflineExamSync';
import { useExamNavigationState } from '../../hooks/useExamNavigationState';
import { PreExamInstructions } from '../../components/attempts/PreExamInstructions';
import { SectionTabsBar } from '../../components/attempts/SectionTabsBar';
import { QuestionPalette } from '../../components/attempts/QuestionPalette';
import { ExamStimulusBlocks } from '../../components/attempts/ExamStimulusBlocks';
import { MathText } from '../../components/ui/MathText';
import { isRtlText } from '../../utils/academicText';
import { extractApiErrorMessage } from '../../utils/errorUtils';

type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

const TestAttemptPageDesktop: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const deliveryId = Number(id);
  const navigate = useNavigate();
  const toast = useToast();

  const [overview, setOverview] = useState<ExamOverviewResponse | null>(null);
  const [isStartingExam, setIsStartingExam] = useState(false);
  const [attemptData, setAttemptData] = useState<AttemptStartResponse | null>(null);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [saveStatuses, setSaveStatuses] = useState<Record<number, SaveStatus>>({});
  const [isLoading, setIsLoading] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isExpired, setIsExpired] = useState(false);
  const [hasEnteredFullscreen, setHasEnteredFullscreen] = useState(false);
  const [showConfirmModal, setShowConfirmModal] = useState(false);

  const nav = useExamNavigationState(attemptData, answers);

  // Offline resilience hook: caches answers in localStorage and auto-syncs on reconnect
  const {
    isOnline,
    pendingCount,
    isSyncing,
    saveAnswer: offlineSaveAnswer,
    flushQueue,
    getStoredAnswers,
    clearOfflineCache,
  } = useOfflineExamSync({
    deliveryId,
    attemptId: attemptData?.attempt_id,
    onAnswerSaved: (qId) => {
      setSaveStatuses((prev) => ({ ...prev, [qId]: 'saved' }));
    },
    onAnswerSaveError: (qId) => {
      setSaveStatuses((prev) => ({ ...prev, [qId]: 'error' }));
    },
  });

  const handleAutoSubmitOnMaxWarnings = useCallback(async () => {
    if (!attemptData || isSubmitting) return;
    setIsSubmitting(true);
    try {
      await attemptsApi.submitAttempt(attemptData.attempt_id);
    } catch {
      // Ignore if already submitted
    } finally {
      nav.clearFlags();
      clearOfflineCache();
      navigate(`/attempts/${attemptData.attempt_id}/result`, { replace: true });
    }
  }, [attemptData, isSubmitting, navigate, clearOfflineCache, nav]);

  // Reverse countdown timer with auto-submit on 00:00
  const { formattedTime, isUrgent } = useExamCountdown({
    startedAt: attemptData?.started_at,
    durationMinutes: attemptData?.duration_minutes ?? 60,
    availableUntil: attemptData?.available_until,
    onTimeExpired: handleAutoSubmitOnMaxWarnings,
  });

  const securityEnabled = attemptData?.exam_security_enabled !== false;
  const {
    warningCount,
    activeWarning,
    dismissWarning,
    isFullscreen,
    requestFullscreen,
  } = useExamProctoring({
    attemptId: attemptData?.attempt_id,
    initialWarningCount: attemptData?.warning_count ?? 0,
    isActive: Boolean(attemptData && !isSubmitting && !isExpired && attemptData.exam_security_enabled !== false),
    hasStarted: hasEnteredFullscreen,
    maxWarnings: 5,
    onMaxWarningsReached: handleAutoSubmitOnMaxWarnings,
  });

  const debounceTimers = useRef<Record<number, ReturnType<typeof setTimeout>>>({});

  useEffect(() => {
    return () => {
      Object.values(debounceTimers.current).forEach((timer) => clearTimeout(timer));
    };
  }, []);

  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      if (attemptData && !isSubmitting && !isExpired) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [attemptData, isSubmitting, isExpired]);

  const startOrResume = useCallback(async () => {
    setErrorMessage(null);
    try {
      const data = await attemptsApi.startOrResumeAttempt(deliveryId);

      if (data.status === 'SUBMITTED' || data.status === 'EVALUATED') {
        clearOfflineCache();
        navigate(`/attempts/${data.attempt_id}/result`, { replace: true });
        return;
      }

      setAttemptData(data);
      setOverview(null);

      const localBackup = getStoredAnswers();
      const initialAnswers: Record<number, string> = {};
      const initialStatuses: Record<number, SaveStatus> = {};
      data.questions.forEach((q) => {
        const val = q.student_response || localBackup[q.question_id] || '';
        initialAnswers[q.question_id] = val;
        initialStatuses[q.question_id] = q.student_response ? 'saved' : val ? 'saving' : 'idle';
      });
      setAnswers(initialAnswers);
      setSaveStatuses(initialStatuses);

      if (data.available_until && new Date() > new Date(data.available_until)) {
        setIsExpired(true);
      }
    } catch (err: any) {
      const resData = err.response?.data;
      const detail = resData?.detail;
      if (resData?.attempt_id) {
        clearOfflineCache();
        navigate(`/attempts/${resData.attempt_id}/result`, { replace: true });
        return;
      }
      if (detail === 'This test has expired.') {
        setIsExpired(true);
      }
      setErrorMessage(
        extractApiErrorMessage(err, 'Failed to start or resume test attempt.')
      );
    }
  }, [deliveryId, navigate, clearOfflineCache, getStoredAnswers]);

  // Step 1: Load read-only exam overview first (does NOT start timer!)
  // Automatically skip instructions if student is resuming an IN_PROGRESS attempt.
  useEffect(() => {
    const loadInitial = async () => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const ov = await attemptsApi.getExamOverview(deliveryId);
        if (
          (ov.existing_attempt_status === 'SUBMITTED' ||
            ov.existing_attempt_status === 'EVALUATED' ||
            ov.is_locked_proctoring) &&
          ov.existing_attempt_id
        ) {
          clearOfflineCache();
          navigate(`/attempts/${ov.existing_attempt_id}/result`, { replace: true });
          return;
        }
        if (ov.existing_attempt_status === 'IN_PROGRESS') {
          await startOrResume();
        } else {
          setOverview(ov);
        }
      } catch (err: any) {
        // Fallback gracefully if overview isn't available for any reason
        const status = err.response?.status;
        if (status === 403 || status === 404 || status === 400) {
          setErrorMessage(extractApiErrorMessage(err, 'Unable to access this examination.'));
        } else {
          await startOrResume();
        }
      } finally {
        setIsLoading(false);
      }
    };

    if (deliveryId) {
      loadInitial();
    }
  }, [deliveryId, navigate, clearOfflineCache, startOrResume]);

  const handleStartFromOverview = async () => {
    setIsStartingExam(true);
    try {
      await startOrResume();
    } finally {
      setIsStartingExam(false);
    }
  };

  const performSave = useCallback(
    async (_attemptId: number, questionId: number, responseText: string) => {
      setSaveStatuses((prev) => ({ ...prev, [questionId]: 'saving' }));
      await offlineSaveAnswer(questionId, responseText);
    },
    [offlineSaveAnswer]
  );

  const handleTextChange = (questionId: number, value: string) => {
    if (isExpired || isSubmitting || !attemptData) return;

    setAnswers((prev) => ({ ...prev, [questionId]: value }));
    setSaveStatuses((prev) => ({ ...prev, [questionId]: 'saving' }));

    if (debounceTimers.current[questionId]) {
      clearTimeout(debounceTimers.current[questionId]);
    }

    debounceTimers.current[questionId] = setTimeout(() => {
      performSave(attemptData.attempt_id, questionId, value);
    }, 600);
  };

  const handleOptionSelect = useCallback(
    (questionId: number, optionKey: string) => {
      if (isExpired || isSubmitting || !attemptData) return;

      setAnswers((prev) => ({ ...prev, [questionId]: optionKey }));

      if (debounceTimers.current[questionId]) {
        clearTimeout(debounceTimers.current[questionId]);
      }

      performSave(attemptData.attempt_id, questionId, optionKey);
    },
    [isExpired, isSubmitting, attemptData, performSave]
  );

  const handleClearResponse = (questionId: number) => {
    if (isExpired || isSubmitting || !attemptData) return;
    setAnswers((prev) => ({ ...prev, [questionId]: '' }));
    if (debounceTimers.current[questionId]) {
      clearTimeout(debounceTimers.current[questionId]);
    }
    performSave(attemptData.attempt_id, questionId, '');
  };

  // Keyboard shortcuts: Alt+Down/Up or Alt+J/K to navigate; 1-4 / A-D to pick MCQ option
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (isExpired || isSubmitting || !attemptData) return;

      const target = e.target as HTMLElement;
      const isInput =
        target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable);

      if (e.altKey && (e.key === 'ArrowDown' || e.key === 'j')) {
        e.preventDefault();
        nav.goNext();
        return;
      }

      if (e.altKey && (e.key === 'ArrowUp' || e.key === 'k')) {
        e.preventDefault();
        nav.goPrev();
        return;
      }

      if (!isInput && nav.activeQuestion) {
        const q = nav.activeQuestion;
        if (q.question_type === 'MCQ' && q.options) {
          const optKeys = Object.keys(q.options);
          const pressed = e.key.toUpperCase();
          let targetKey: string | null = null;
          if (['1', '2', '3', '4'].includes(pressed)) {
            const numIdx = parseInt(pressed, 10) - 1;
            if (numIdx < optKeys.length) targetKey = optKeys[numIdx];
          } else if (optKeys.includes(pressed)) {
            targetKey = pressed;
          }
          if (targetKey) {
            e.preventDefault();
            handleOptionSelect(q.question_id, targetKey);
          }
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [attemptData, nav, isExpired, isSubmitting, handleOptionSelect]);

  const handleConfirmSubmit = async () => {
    if (!attemptData || isSubmitting || isExpired) return;

    if (!isOnline) {
      toast.error('You are currently offline. Please reconnect to the internet to submit your final assessment.');
      return;
    }

    if (pendingCount > 0) {
      toast.info(`Flushing ${pendingCount} offline answer(s) to server before submitting...`);
      await flushQueue();
    }

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const result = await attemptsApi.submitAttempt(attemptData.attempt_id);
      nav.clearFlags();
      clearOfflineCache();
      toast.success('Exam submitted successfully! Generating result analysis...');
      navigate(`/attempts/${result.id}/result`);
    } catch (err: any) {
      const detail = err.response?.data?.detail;
      if (detail === 'Attempt has already been submitted.') {
        nav.clearFlags();
        clearOfflineCache();
        toast.info('Attempt has already been submitted.');
        navigate(`/attempts/${attemptData.attempt_id}/result`);
        return;
      }
      const errDetail = extractApiErrorMessage(err, 'Failed to submit test attempt.');
      setErrorMessage(errDetail);
      toast.error(errDetail);
      setIsSubmitting(false);
      setShowConfirmModal(false);
    }
  };

  if (isLoading) {
    return <SkeletonExamEnvironment />;
  }

  // Pre-Exam Instructions Screen (timer has NOT started yet!)
  if (!attemptData && overview) {
    return (
      <PreExamInstructions
        overview={overview}
        isStarting={isStartingExam}
        errorMessage={errorMessage}
        onStart={handleStartFromOverview}
        onBack={() => navigate('/dashboard/student')}
      />
    );
  }

  if (!attemptData) {
    return (
      <div className="max-w-2xl mx-auto p-6 space-y-4 font-body">
        {errorMessage && (
          <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
            {errorMessage}
          </div>
        )}
        <div>
          <Link
            to="/dashboard/student"
            className="text-xs font-heading font-semibold text-forest hover:underline"
          >
            ← Return to Student Portal
          </Link>
        </div>
      </div>
    );
  }

  const answeredCount = Object.values(answers).filter((val) => val && val.trim().length > 0).length;
  const totalQuestions = attemptData.questions.length;
  const isAllAnswered = answeredCount === totalQuestions && totalQuestions > 0;
  const isFirstOrder = nav.activeOrderIndex === 0;
  const isLastOrder = nav.activeOrderIndex >= nav.orderedEntries.length - 1;

  const renderQuestionCard = (q: AttemptQuestionItem, displayNumber: number, showInlineNav: boolean) => {
    const currentAnswer = answers[q.question_id] || '';
    const saveStatus = saveStatuses[q.question_id] || 'idle';
    const isMarked = nav.reviewIds.has(q.question_id);
    const isActive = nav.activeQuestionId === q.question_id;

    return (
      <div
        key={q.question_id}
        onClick={() => nav.jumpToQuestion(q.question_id)}
        className={`bg-surface border rounded-card p-6 sm:p-7 shadow-card space-y-4 transition-all ${
          isActive ? 'border-forest/50 ring-1 ring-forest/20' : 'border-border'
        }`}
      >
        {/* Question Header Bar */}
        <div className="flex items-center justify-between border-b border-border/70 pb-3 gap-2">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-mono font-bold text-xs px-2.5 py-1 rounded-sm bg-forest text-white">
              Q{displayNumber < 10 ? `0${displayNumber}` : displayNumber}
            </span>
            <span className="pill pill-muted text-[10px]">{q.question_type}</span>
            {isMarked && (
              <span className="inline-flex items-center gap-1 text-[10px] font-mono font-semibold px-2 py-0.5 rounded-pill bg-amber-100 text-amber-800 border border-amber-300/60">
                <Bookmark className="w-3 h-3 fill-amber-500 text-amber-600" />
                Marked for Review
              </span>
            )}
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <div className="text-[11px] font-mono">
              {saveStatus === 'saving' && (
                <span className="text-ink/50 animate-pulse flex items-center gap-1">
                  <span className="inline-block w-1.5 h-1.5 rounded-full bg-forest animate-ping" />
                  Saving...
                </span>
              )}
              {saveStatus === 'saved' && (
                <span className="text-forest font-medium flex items-center gap-1">
                  <span className="inline-block w-1.5 h-1.5 rounded-full bg-forest" />
                  Saved
                </span>
              )}
              {saveStatus === 'error' && (
                <span className="text-ember font-medium flex items-center gap-1.5">
                  <span>! Save error</span>
                  <button
                    type="button"
                    onClick={() => performSave(attemptData.attempt_id, q.question_id, currentAnswer)}
                    className="underline text-ember hover:text-ember/80 font-semibold cursor-pointer"
                  >
                    Retry
                  </button>
                </span>
              )}
            </div>

            <span className="font-mono text-xs font-bold text-forest bg-forest/10 px-2.5 py-0.5 rounded-pill">
              {q.marks} {q.marks === 1 ? 'Mark' : 'Marks'}
            </span>
          </div>
        </div>

        {/* Case Study Passage & Diagram */}
        <ExamStimulusBlocks caseStudyPassage={q.case_study_passage} diagram={q.diagram} />

        {/* Question Prompt (Bilingual Primary + English Companion) */}
        <div className="space-y-1.5">
          <MathText
            text={q.question_text}
            as="div"
            dir={isRtlText(q.question_text) ? 'rtl' : 'ltr'}
            className={`font-body text-base font-medium text-ink leading-relaxed ${
              isRtlText(q.question_text) ? 'text-right' : ''
            }`}
          />
          {q.question_text_en && q.question_text_en.trim() !== q.question_text.trim() && (
            <MathText
              text={q.question_text_en}
              as="div"
              dir="ltr"
              className="font-body text-sm text-ink/70 leading-relaxed text-left"
            />
          )}
        </div>

        {/* MCQ Options */}
        {q.question_type === 'MCQ' && q.options && (
          <div className="space-y-2.5 pt-2">
            {Object.entries(q.options).map(([key, label]) => {
              const isSelected = currentAnswer.trim().toUpperCase() === key.trim().toUpperCase();
              const enOpt = (q.options_en?.[key] || '').trim();
              const showEnOpt = Boolean(enOpt && enOpt !== String(label).trim());

              return (
                <div
                  key={key}
                  onClick={() => !isExpired && !isSubmitting && handleOptionSelect(q.question_id, key)}
                  className={`p-4 rounded-card border-2 transition-all cursor-pointer flex items-center gap-3.5 ${
                    isSelected
                      ? 'bg-forest text-white border-forest shadow-sm'
                      : 'bg-bg text-ink border-border hover:bg-surface-muted hover:border-border-strong'
                  }`}
                >
                  <input
                    type="radio"
                    name={`q_${q.question_id}`}
                    value={key}
                    checked={isSelected}
                    onChange={() => handleOptionSelect(q.question_id, key)}
                    disabled={isExpired || isSubmitting}
                    className="sr-only"
                  />
                  <div
                    className={`w-7 h-7 rounded-full flex items-center justify-center font-mono font-bold text-xs shrink-0 transition-colors ${
                      isSelected ? 'bg-white text-forest' : 'bg-surface border border-border text-ink'
                    }`}
                  >
                    {key}
                  </div>
                  <div className="flex-1 min-w-0 space-y-0.5">
                    <MathText
                      text={String(label)}
                      as="div"
                      dir={isRtlText(String(label)) ? 'rtl' : 'ltr'}
                      className={`text-sm font-medium leading-normal ${
                        isRtlText(String(label)) ? 'text-right' : ''
                      }`}
                    />
                    {showEnOpt && (
                      <MathText
                        text={enOpt}
                        as="div"
                        dir="ltr"
                        className={`text-xs leading-normal text-left ${
                          isSelected ? 'text-white/85' : 'text-ink/65'
                        }`}
                      />
                    )}
                  </div>
                  {isSelected && (
                    <span className="font-mono text-xs font-bold text-lime shrink-0">✓ Selected</span>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* SHORT_ANSWER Input */}
        {q.question_type === 'SHORT_ANSWER' && (
          <div className="pt-2">
            <input
              type="text"
              value={currentAnswer}
              onChange={(e) => handleTextChange(q.question_id, e.target.value)}
              disabled={isExpired || isSubmitting}
              placeholder="Type your answer response here..."
              className="w-full rounded-card border border-border bg-bg px-4 py-3 text-sm text-ink placeholder:text-ink/40 focus:bg-surface focus:border-forest focus:outline-none transition-colors"
            />
          </div>
        )}

        {/* LONG_ANSWER & Other Subjective Inputs */}
        {q.question_type !== 'MCQ' && q.question_type !== 'SHORT_ANSWER' && (
          <div className="pt-2">
            <textarea
              rows={5}
              value={currentAnswer}
              onChange={(e) => handleTextChange(q.question_id, e.target.value)}
              disabled={isExpired || isSubmitting}
              placeholder="Provide your complete analytical explanation and solution steps here..."
              className="w-full rounded-card border border-border bg-bg px-4 py-3 text-sm text-ink placeholder:text-ink/40 focus:bg-surface focus:border-forest focus:outline-none transition-colors leading-relaxed"
            />
          </div>
        )}

        {/* Action Strip (Mark for Review + Clear + Prev/Next in Focus mode) */}
        <div className="pt-3 border-t border-border/60 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                nav.toggleReview(q.question_id);
              }}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-pill text-xs font-heading font-semibold border transition-colors cursor-pointer ${
                isMarked
                  ? 'bg-amber-500 text-white border-amber-600'
                  : 'bg-surface text-ink/75 border-border hover:border-amber-400 hover:text-amber-800'
              }`}
            >
              <Bookmark className={`w-3.5 h-3.5 ${isMarked ? 'fill-white' : ''}`} />
              <span>{isMarked ? 'Unmark Review' : 'Mark for Review'}</span>
            </button>

            {currentAnswer.trim().length > 0 && !isExpired && !isSubmitting && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  handleClearResponse(q.question_id);
                }}
                className="inline-flex items-center gap-1 px-3 py-2 rounded-pill text-xs font-heading font-medium text-ink/60 hover:text-ember hover:bg-ember/5 border border-transparent hover:border-ember/20 transition-colors cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Clear</span>
              </button>
            )}
          </div>

          {showInlineNav && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  nav.goPrev();
                }}
                disabled={isFirstOrder}
                className="inline-flex items-center gap-1 px-4 py-2 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold hover:bg-surface-muted disabled:opacity-40 cursor-pointer"
              >
                <ChevronLeft className="w-4 h-4" />
                <span>Previous</span>
              </button>

              {!isLastOrder ? (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    nav.goNext();
                  }}
                  className="inline-flex items-center gap-1 px-5 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold hover:bg-forest/90 cursor-pointer shadow-xs"
                >
                  <span>Save & Next</span>
                  <ChevronRight className="w-4 h-4" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setShowConfirmModal(true);
                  }}
                  disabled={isSubmitting || isExpired}
                  className="inline-flex items-center gap-1.5 px-5 py-2 rounded-pill bg-ember text-white text-xs font-heading font-semibold hover:bg-ember/90 cursor-pointer shadow-xs disabled:opacity-50"
                >
                  <span>Review & Submit</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="max-w-6xl mx-auto pb-16 font-body space-y-5">
      {/* ── MANDATORY SECURE FULLSCREEN GATE ── */}
      {securityEnabled && !isFullscreen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-bg/95 backdrop-blur-md animate-in fade-in">
          <div className="max-w-md w-full bg-surface border border-forest/30 rounded-2xl p-6 sm:p-8 shadow-2xl text-center space-y-6">
            <div className="w-16 h-16 rounded-full bg-forest/10 border border-forest/20 flex items-center justify-center mx-auto text-forest">
              <Maximize2 className="w-8 h-8" />
            </div>
            <div className="space-y-2">
              <h2 className="font-heading font-bold text-xl text-ink">
                {hasEnteredFullscreen
                  ? 'Assessment Locked: Full Screen Required'
                  : 'Full-Screen Assessment Mode Required'}
              </h2>
              <p className="text-xs text-ink/70 leading-relaxed">
                {hasEnteredFullscreen
                  ? 'You exited full-screen mode. To maintain test integrity, questions are hidden until you return to full-screen view.'
                  : 'This examination is proctored with active anti-cheating controls. You must enter and remain in full-screen mode before accessing questions.'}
              </p>
            </div>
            <div className="rounded-card bg-surface-muted/60 border border-border p-3.5 text-left text-xs font-mono text-ink/75 space-y-2">
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-forest shrink-0" />
                <span>Tab switching & window minimizing recorded</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-forest shrink-0" />
                <span>Clipboard shortcuts & developer tools are blocked</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-ember shrink-0" />
                <span>Exceeding 5 warnings will auto-submit exam</span>
              </div>
            </div>
            <button
              type="button"
              onClick={async () => {
                await requestFullscreen();
                setHasEnteredFullscreen(true);
              }}
              className="w-full py-3.5 px-6 rounded-pill bg-forest text-white font-heading font-semibold text-sm hover:bg-forest/90 shadow-sm transition-all cursor-pointer flex items-center justify-center gap-2"
            >
              <Maximize2 className="w-4 h-4" />
              <span>
                {hasEnteredFullscreen
                  ? 'Return to Full Screen to Continue'
                  : 'Enter Full Screen & Begin Assessment'}
              </span>
            </button>
          </div>
        </div>
      )}

      {/* ── EXAM HEADER ── */}
      <div className="bg-surface border border-border rounded-card p-5 shadow-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <span className="font-mono text-[10px] uppercase tracking-widest text-ink/50 block">
              Active Assessment Session
            </span>
            <h1 className="font-heading font-bold text-xl sm:text-2xl text-ink tracking-tight truncate">
              {attemptData.paper_title}
            </h1>
          </div>

          <div className="flex items-center gap-2 shrink-0 flex-wrap">
            {attemptData.instructions && (
              <button
                type="button"
                onClick={() => nav.setShowInstructions((v) => !v)}
                className="px-3 py-1.5 rounded-pill border border-border bg-bg text-ink/80 hover:text-ink text-xs font-heading font-semibold cursor-pointer inline-flex items-center gap-1.5"
              >
                <FileText className="w-3.5 h-3.5 text-forest" />
                <span>Guidelines</span>
                {nav.showInstructions ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
              </button>
            )}

            <span
              className={`pill text-[11px] font-mono font-semibold flex items-center gap-1.5 ${
                !isOnline
                  ? 'bg-ember/15 text-ember border border-ember/30 animate-pulse'
                  : isSyncing || pendingCount > 0
                  ? 'bg-amber-500/15 text-amber-700 border border-amber-500/30'
                  : 'bg-forest/10 text-forest border border-forest/20'
              }`}
            >
              {!isOnline ? (
                <>
                  <WifiOff className="w-3.5 h-3.5 text-ember" />
                  <span>Offline</span>
                </>
              ) : isSyncing || pendingCount > 0 ? (
                <>
                  <RefreshCw className="w-3.5 h-3.5 animate-spin text-amber-600" />
                  <span>Syncing ({pendingCount})</span>
                </>
              ) : (
                <>
                  <Wifi className="w-3.5 h-3.5 text-forest" />
                  <span>Connected</span>
                </>
              )}
            </span>

            {securityEnabled && (
              <span
                className={`pill text-[11px] font-mono font-semibold ${
                  warningCount > 0
                    ? 'bg-ember/15 text-ember border border-ember/30'
                    : 'bg-forest/10 text-forest border border-forest/20'
                }`}
              >
                🛡️ {warningCount > 0 ? `${warningCount} Warning(s)` : 'Proctored'}
              </span>
            )}

            <span
              className={`pill text-[11px] font-mono font-bold flex items-center gap-1.5 ${
                isUrgent
                  ? 'bg-ember/15 text-ember border border-ember/30 animate-pulse'
                  : 'bg-forest/10 text-forest border border-forest/20'
              }`}
            >
              <Clock className={`w-3.5 h-3.5 ${isUrgent ? 'text-ember' : 'text-forest'}`} />
              <span>{formattedTime}</span>
            </span>

            <span className="pill pill-forest text-[11px] font-semibold">
              Version {attemptData.version_label}
            </span>
          </div>
        </div>

        {nav.showInstructions && attemptData.instructions && (
          <div className="text-xs text-ink/75 leading-relaxed bg-bg p-3.5 rounded-card border border-border/70 whitespace-pre-line">
            <span className="font-heading font-semibold text-ink block mb-1">
              General Candidate Guidelines:
            </span>
            {attemptData.instructions}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between text-[11px] pt-2 border-t border-border/60 gap-2">
          <div className="flex items-center gap-3 font-mono text-ink/65">
            <span>
              Answered: <strong className="text-ink">{answeredCount}/{totalQuestions}</strong>
            </span>
            {nav.reviewCount > 0 && (
              <span className="text-amber-700 font-semibold">
                For Review: {nav.reviewCount}
              </span>
            )}
            <span>
              Total: <strong className="text-forest">{attemptData.total_marks} Marks</strong>
            </span>
          </div>
          <span className="text-[10px] font-mono text-ink/50">
            Shortcuts: <kbd className="px-1.5 py-0.5 bg-bg border rounded">Alt+↓/↑</kbd> Navigate •{' '}
            <kbd className="px-1.5 py-0.5 bg-bg border rounded">1-4 / A-D</kbd> Select MCQ
          </span>
        </div>
      </div>

      {/* Offline / Expired / Error banners */}
      {!isOnline && (
        <div className="rounded-card border border-amber-500/40 bg-amber-500/10 text-amber-900 p-3.5 text-xs font-medium flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <WifiOff className="w-4 h-4 shrink-0 text-amber-600" />
            <span>
              <strong>Offline:</strong> Answers are cached locally and will auto-sync when reconnected.
            </span>
          </div>
          <button
            type="button"
            onClick={() => flushQueue()}
            className="px-3 py-1 rounded-pill bg-amber-600 text-white font-semibold text-xs cursor-pointer shrink-0"
          >
            Retry Sync
          </button>
        </div>
      )}

      {isExpired && (
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3.5 text-xs font-medium">
          The scheduled submission window for this assessment has closed. Further changes are disabled.
        </div>
      )}

      {errorMessage && (
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3.5 text-xs font-medium">
          {errorMessage}
        </div>
      )}

      {/* ── MAIN 2-COLUMN WORKSPACE (LEFT: SECTION + QUESTION, RIGHT: STICKY PALETTE) ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <div className="lg:col-span-8 space-y-4 min-w-0">
          <SectionTabsBar
            sections={nav.sectionTabs}
            activeCode={nav.activeSectionCode}
            onSelect={nav.selectSection}
            viewMode={nav.viewMode}
            onViewModeChange={nav.setViewMode}
          />

          {nav.viewMode === 'single' && nav.activeEntry ? (
            renderQuestionCard(nav.activeEntry.item, nav.activeEntry.displayNumber, true)
          ) : (
            <div className="space-y-4">
              {nav.activeSection?.items.map((entry) =>
                renderQuestionCard(entry.item, entry.displayNumber, false)
              )}
            </div>
          )}
        </div>

        <aside className="lg:col-span-4 lg:sticky lg:top-20 bg-surface border border-border rounded-card p-5 shadow-card space-y-4">
          <QuestionPalette
            groups={nav.paletteGroups}
            variant="exam"
            onJump={(qid, secCode) => nav.jumpToQuestion(qid, secCode)}
            footerSlot={
              <div className="pt-3 border-t border-border/70 space-y-2.5">
                <div className="flex items-center justify-between text-[11px] font-mono text-ink/70">
                  <span>{isAllAnswered ? 'All questions answered' : `${totalQuestions - answeredCount} unanswered`}</span>
                  <span className="font-bold text-forest">
                    {answeredCount}/{totalQuestions}
                  </span>
                </div>
                <button
                  type="button"
                  id="submit-test-btn"
                  onClick={() => setShowConfirmModal(true)}
                  disabled={isSubmitting || isExpired}
                  className="w-full py-3 rounded-pill bg-forest text-white text-xs font-heading font-bold hover:bg-forest/90 transition-all shadow-sm cursor-pointer disabled:opacity-50"
                >
                  {isSubmitting ? 'Submitting...' : 'Submit Final Test ✓'}
                </button>
                <div className="flex items-center justify-center gap-1.5 text-[10px] text-ink/50">
                  <ShieldAlert className="w-3 h-3 text-forest" />
                  <span>Auto-saved • Pausing disabled</span>
                </div>
              </div>
            }
          />
        </aside>
      </div>

      <ConfirmSubmitModal
        isOpen={showConfirmModal}
        onClose={() => setShowConfirmModal(false)}
        onConfirm={handleConfirmSubmit}
        isSubmitting={isSubmitting}
        answeredCount={answeredCount}
        totalQuestions={totalQuestions}
        reviewCount={nav.reviewCount}
        sectionBreakdown={nav.sectionBreakdown}
        formattedTimeRemaining={formattedTime}
        isTimeUrgent={isUrgent}
      />

      <ProctoringWarningModal
        warning={activeWarning}
        totalWarnings={warningCount}
        onDismiss={dismissWarning}
      />
    </div>
  );
};

export const TestAttemptPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') {
    return <TestAttemptPageMobile key="mobile" />;
  }
  if (breakpoint === 'tablet') {
    return <TestAttemptPageTablet key="tablet" />;
  }
  return <TestAttemptPageDesktop key="desktop" />;
};
