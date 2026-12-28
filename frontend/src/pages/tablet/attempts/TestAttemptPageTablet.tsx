import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { attemptsApi } from '../../../api/attempts';
import type { AttemptQuestionItem, AttemptStartResponse, ExamOverviewResponse } from '../../../types';
import { useExamProctoring } from '../../../hooks/useExamProctoring';
import { ProctoringWarningModal } from '../../../components/attempts/ProctoringWarningModal';
import {
  Maximize2,
  ShieldAlert,
  Clock,
  Wifi,
  WifiOff,
  RefreshCw,
  LayoutGrid,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  FileText,
} from 'lucide-react';
import { useExamCountdown } from '../../../hooks/useExamCountdown';
import { ConfirmSubmitModal } from '../../../components/attempts/ConfirmSubmitModal';
import { useOfflineExamSync } from '../../../hooks/useOfflineExamSync';
import { useExamNavigationState } from '../../../hooks/useExamNavigationState';
import { PreExamInstructions } from '../../../components/attempts/PreExamInstructions';
import { SectionTabsBar } from '../../../components/attempts/SectionTabsBar';
import { PaletteOverlay, QuestionPalette } from '../../../components/attempts/QuestionPalette';
import { ExamStimulusBlocks } from '../../../components/attempts/ExamStimulusBlocks';
import { MathText } from '../../../components/ui/MathText';
import { isRtlText } from '../../../utils/academicText';
import { SkeletonExamEnvironment } from '../../../components/ui/skeleton';
import { extractApiErrorMessage } from '../../../utils/errorUtils';

type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

export const TestAttemptPageTablet: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const deliveryId = Number(id);
  const navigate = useNavigate();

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
  const [paletteOpen, setPaletteOpen] = useState(false);

  const nav = useExamNavigationState(attemptData, answers);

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

  const debounceTimers = useRef<Record<number, ReturnType<typeof setTimeout>>>({});

  useEffect(() => {
    return () => {
      Object.values(debounceTimers.current).forEach((timer) => clearTimeout(timer));
    };
  }, []);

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
      if (resData?.attempt_id) {
        clearOfflineCache();
        navigate(`/attempts/${resData.attempt_id}/result`, { replace: true });
        return;
      }
      if (resData?.detail === 'This test has expired.') setIsExpired(true);
      setErrorMessage(extractApiErrorMessage(err, 'Failed to start or resume test attempt.'));
    }
  }, [deliveryId, navigate, clearOfflineCache, getStoredAnswers]);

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

    if (deliveryId) loadInitial();
  }, [deliveryId, navigate, clearOfflineCache, startOrResume]);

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
    if (debounceTimers.current[questionId]) clearTimeout(debounceTimers.current[questionId]);
    debounceTimers.current[questionId] = setTimeout(() => {
      performSave(attemptData.attempt_id, questionId, value);
    }, 600);
  };

  const handleOptionSelect = (questionId: number, optionKey: string) => {
    if (isExpired || isSubmitting || !attemptData) return;
    setAnswers((prev) => ({ ...prev, [questionId]: optionKey }));
    if (debounceTimers.current[questionId]) clearTimeout(debounceTimers.current[questionId]);
    performSave(attemptData.attempt_id, questionId, optionKey);
  };

  const handleClearResponse = (questionId: number) => {
    if (isExpired || isSubmitting || !attemptData) return;
    setAnswers((prev) => ({ ...prev, [questionId]: '' }));
    if (debounceTimers.current[questionId]) clearTimeout(debounceTimers.current[questionId]);
    performSave(attemptData.attempt_id, questionId, '');
  };

  const handleConfirmSubmit = async () => {
    if (!attemptData || isSubmitting || isExpired) return;
    if (!isOnline) {
      setErrorMessage('You are currently offline. Please reconnect to the internet to submit your final assessment.');
      return;
    }
    if (pendingCount > 0) await flushQueue();

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const result = await attemptsApi.submitAttempt(attemptData.attempt_id);
      nav.clearFlags();
      clearOfflineCache();
      navigate(`/attempts/${result.id}/result`);
    } catch (err: any) {
      if (err.response?.data?.detail === 'Attempt has already been submitted.') {
        nav.clearFlags();
        clearOfflineCache();
        navigate(`/attempts/${attemptData.attempt_id}/result`);
        return;
      }
      setErrorMessage(extractApiErrorMessage(err, 'Failed to submit test attempt.'));
      setIsSubmitting(false);
      setShowConfirmModal(false);
    }
  };

  if (isLoading) return <SkeletonExamEnvironment />;

  if (!attemptData && overview) {
    return (
      <PreExamInstructions
        overview={overview}
        isStarting={isStartingExam}
        errorMessage={errorMessage}
        onStart={async () => {
          setIsStartingExam(true);
          try {
            await startOrResume();
          } finally {
            setIsStartingExam(false);
          }
        }}
        onBack={() => navigate('/dashboard/student')}
      />
    );
  }

  if (!attemptData) {
    return (
      <div className="p-6 space-y-5 font-body">
        {errorMessage && (
          <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-5 text-sm font-medium">
            {errorMessage}
          </div>
        )}
        <Link to="/dashboard/student" className="text-sm font-heading font-semibold text-forest hover:underline">
          ← Return to Student Portal
        </Link>
      </div>
    );
  }

  const answeredCount = Object.values(answers).filter((val) => val && val.trim().length > 0).length;
  const totalQuestions = attemptData.questions.length;
  const isFirstOrder = nav.activeOrderIndex === 0;
  const isLastOrder = nav.activeOrderIndex >= nav.orderedEntries.length - 1;

  const renderCard = (q: AttemptQuestionItem, displayNumber: number, showInlineNav: boolean) => {
    const currentAnswer = answers[q.question_id] || '';
    const saveStatus = saveStatuses[q.question_id] || 'idle';
    const isMarked = nav.reviewIds.has(q.question_id);

    return (
      <div
        key={q.question_id}
        className="bg-surface border border-border rounded-card p-6 sm:p-7 shadow-card space-y-5"
      >
        <div className="flex items-center justify-between border-b border-border/70 pb-3.5 gap-2">
          <div className="flex items-center gap-2.5 flex-wrap">
            <span className="font-mono font-bold text-sm bg-forest text-white px-3 py-1 rounded-sm">
              Q{displayNumber < 10 ? `0${displayNumber}` : displayNumber}
            </span>
            <span className="pill pill-muted text-xs">{q.question_type}</span>
            {isMarked && (
              <span className="inline-flex items-center gap-1 text-[11px] font-mono font-semibold px-2 py-0.5 rounded-pill bg-amber-100 text-amber-800 border border-amber-300/60">
                <Bookmark className="w-3 h-3 fill-amber-500 text-amber-600" />
                Review
              </span>
            )}
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <div className="text-xs font-mono">
              {saveStatus === 'saving' && <span className="text-ink/50 animate-pulse">Saving...</span>}
              {saveStatus === 'saved' && <span className="text-forest font-medium">✓ Saved</span>}
              {saveStatus === 'error' && (
                <button
                  type="button"
                  onClick={() => performSave(attemptData.attempt_id, q.question_id, currentAnswer)}
                  className="text-ember underline font-semibold cursor-pointer"
                >
                  ! Retry
                </button>
              )}
            </div>
            <span className="font-mono text-xs font-bold text-forest bg-forest/10 px-3 py-1 rounded-pill">
              {q.marks} {q.marks === 1 ? 'Mark' : 'Marks'}
            </span>
          </div>
        </div>

        <ExamStimulusBlocks caseStudyPassage={q.case_study_passage} diagram={q.diagram} />

        <div className="space-y-1.5">
          <MathText
            text={q.question_text}
            as="div"
            dir={isRtlText(q.question_text) ? 'rtl' : 'ltr'}
            className={`font-body text-base sm:text-lg font-medium text-ink leading-relaxed ${
              isRtlText(q.question_text) ? 'text-right' : ''
            }`}
          />
          {q.question_text_en && q.question_text_en.trim() !== q.question_text.trim() && (
            <MathText
              text={q.question_text_en}
              as="div"
              dir="ltr"
              className="font-body text-sm sm:text-base text-ink/70 leading-relaxed text-left"
            />
          )}
        </div>

        {q.question_type === 'MCQ' && q.options && (
          <div className="space-y-3 pt-1">
            {Object.entries(q.options).map(([key, label]) => {
              const isSelected = currentAnswer.trim().toUpperCase() === key.trim().toUpperCase();
              const enOpt = (q.options_en?.[key] || '').trim();
              const showEnOpt = Boolean(enOpt && enOpt !== String(label).trim());

              return (
                <div
                  key={key}
                  onClick={() => !isExpired && !isSubmitting && handleOptionSelect(q.question_id, key)}
                  className={`min-h-[56px] p-4 sm:p-5 rounded-card border-2 transition-all cursor-pointer flex items-center gap-4 active:scale-[0.99] select-none ${
                    isSelected
                      ? 'bg-forest text-white border-forest shadow-sm'
                      : 'bg-bg text-ink border-border hover:border-border-strong'
                  }`}
                >
                  <div
                    className={`w-9 h-9 rounded-full flex items-center justify-center font-mono font-bold text-sm shrink-0 ${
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
                      className={`text-sm sm:text-base font-medium ${
                        isRtlText(String(label)) ? 'text-right' : ''
                      }`}
                    />
                    {showEnOpt && (
                      <MathText
                        text={enOpt}
                        as="div"
                        dir="ltr"
                        className={`text-xs sm:text-sm text-left ${isSelected ? 'text-white/85' : 'text-ink/65'}`}
                      />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {q.question_type === 'SHORT_ANSWER' && (
          <input
            type="text"
            value={currentAnswer}
            onChange={(e) => handleTextChange(q.question_id, e.target.value)}
            disabled={isExpired || isSubmitting}
            placeholder="Tap to enter your answer..."
            className="w-full min-h-[52px] rounded-card border border-border bg-bg px-4 py-3.5 text-base text-ink placeholder:text-ink/40 focus:bg-surface focus:border-forest focus:outline-none"
          />
        )}

        {q.question_type !== 'MCQ' && q.question_type !== 'SHORT_ANSWER' && (
          <textarea
            rows={6}
            value={currentAnswer}
            onChange={(e) => handleTextChange(q.question_id, e.target.value)}
            disabled={isExpired || isSubmitting}
            placeholder="Provide your complete analytical explanation and solution steps here..."
            className="w-full min-h-[160px] rounded-card border border-border bg-bg p-4 text-base text-ink placeholder:text-ink/40 focus:bg-surface focus:border-forest focus:outline-none leading-relaxed"
          />
        )}

        {/* Touch Action Row */}
        <div className="pt-3 border-t border-border/60 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => nav.toggleReview(q.question_id)}
              className={`min-h-[44px] inline-flex items-center gap-1.5 px-4 rounded-pill text-xs font-heading font-semibold border cursor-pointer ${
                isMarked
                  ? 'bg-amber-500 text-white border-amber-600'
                  : 'bg-surface text-ink/80 border-border hover:border-amber-400'
              }`}
            >
              <Bookmark className={`w-4 h-4 ${isMarked ? 'fill-white' : ''}`} />
              <span>{isMarked ? 'Unmark' : 'Mark for Review'}</span>
            </button>

            {currentAnswer.trim().length > 0 && !isExpired && !isSubmitting && (
              <button
                type="button"
                onClick={() => handleClearResponse(q.question_id)}
                className="min-h-[44px] inline-flex items-center gap-1 px-3.5 rounded-pill text-xs font-heading text-ink/65 border border-border hover:text-ember cursor-pointer"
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
                onClick={nav.goPrev}
                disabled={isFirstOrder}
                className="min-h-[44px] inline-flex items-center gap-1 px-4 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold disabled:opacity-40 cursor-pointer"
              >
                <ChevronLeft className="w-4 h-4" />
                <span>Prev</span>
              </button>

              {!isLastOrder ? (
                <button
                  type="button"
                  onClick={nav.goNext}
                  className="min-h-[44px] inline-flex items-center gap-1 px-5 rounded-pill bg-forest text-white text-xs font-heading font-semibold cursor-pointer shadow-xs"
                >
                  <span>Save & Next</span>
                  <ChevronRight className="w-4 h-4" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowConfirmModal(true)}
                  className="min-h-[44px] inline-flex items-center gap-1 px-5 rounded-pill bg-ember text-white text-xs font-heading font-semibold cursor-pointer"
                >
                  <span>Finish</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="pb-28 font-body space-y-5">
      {securityEnabled && !isFullscreen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-bg/95 backdrop-blur-md">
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
                  ? 'You exited full-screen mode. Return to continue your exam.'
                  : 'Enter full-screen mode before accessing questions.'}
              </p>
            </div>
            <button
              type="button"
              onClick={async () => {
                await requestFullscreen();
                setHasEnteredFullscreen(true);
              }}
              className="w-full py-3.5 px-6 rounded-pill bg-forest text-white font-heading font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
            >
              <Maximize2 className="w-4 h-4" />
              <span>{hasEnteredFullscreen ? 'Return to Full Screen' : 'Enter Full Screen'}</span>
            </button>
          </div>
        </div>
      )}

      {/* Compact Tablet Header */}
      <div className="bg-surface border border-border rounded-card p-5 shadow-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <span className="font-mono text-[10px] uppercase tracking-widest text-ink/50 block">
              {attemptData.paper_title} • Version {attemptData.version_label}
            </span>
            <div className="flex items-center gap-2 mt-1 flex-wrap">
              <span
                className={`pill text-xs font-mono font-bold flex items-center gap-1.5 ${
                  isUrgent
                    ? 'bg-ember/15 text-ember border border-ember/30 animate-pulse'
                    : 'bg-forest/10 text-forest border border-forest/20'
                }`}
              >
                <Clock className="w-3.5 h-3.5" />
                <span>{formattedTime}</span>
              </span>
              <span
                className={`pill text-[11px] font-mono ${
                  !isOnline
                    ? 'bg-ember/15 text-ember border border-ember/30'
                    : 'bg-forest/10 text-forest border border-forest/20'
                }`}
              >
                {!isOnline ? <WifiOff className="w-3.5 h-3.5 inline mr-1" /> : <Wifi className="w-3.5 h-3.5 inline mr-1" />}
                {!isOnline ? 'Offline' : isSyncing || pendingCount > 0 ? `Sync (${pendingCount})` : 'Online'}
              </span>
              {securityEnabled && (
                <span className="pill text-[11px] font-mono bg-forest/10 text-forest border border-forest/20">
                  🛡️ {warningCount > 0 ? `${warningCount}W` : 'Proctored'}
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {attemptData.instructions && (
              <button
                type="button"
                onClick={() => nav.setShowInstructions((v) => !v)}
                className="min-h-[44px] px-3.5 rounded-pill border border-border bg-bg text-xs font-heading font-semibold text-ink/80 inline-flex items-center gap-1.5 cursor-pointer"
              >
                <FileText className="w-4 h-4 text-forest" />
                <span>Rules</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="min-h-[44px] px-4 rounded-pill bg-ink text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer"
            >
              <LayoutGrid className="w-4 h-4" />
              <span>Palette ({answeredCount}/{totalQuestions})</span>
            </button>
          </div>
        </div>

        {nav.showInstructions && attemptData.instructions && (
          <div className="text-xs text-ink/75 leading-relaxed bg-bg p-3.5 rounded-card border border-border/70 whitespace-pre-line">
            {attemptData.instructions}
          </div>
        )}
      </div>

      {!isOnline && (
        <div className="rounded-card border border-amber-500/40 bg-amber-500/10 text-amber-900 p-3.5 text-xs flex items-center justify-between gap-2">
          <span>Answers saved locally. Reconnect to auto-sync.</span>
          <button
            type="button"
            onClick={() => flushQueue()}
            className="px-3 py-1 rounded-pill bg-amber-600 text-white font-semibold cursor-pointer inline-flex items-center gap-1"
          >
            <RefreshCw className="w-3 h-3" /> Retry
          </button>
        </div>
      )}

      {errorMessage && (
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-sm font-medium">
          {errorMessage}
        </div>
      )}

      <SectionTabsBar
        sections={nav.sectionTabs}
        activeCode={nav.activeSectionCode}
        onSelect={nav.selectSection}
        viewMode={nav.viewMode}
        onViewModeChange={nav.setViewMode}
      />

      {nav.viewMode === 'single' && nav.activeEntry ? (
        renderCard(nav.activeEntry.item, nav.activeEntry.displayNumber, true)
      ) : (
        <div className="space-y-5">
          {nav.activeSection?.items.map((entry) => renderCard(entry.item, entry.displayNumber, false))}
        </div>
      )}

      {/* Tablet Sticky Submit Strip */}
      <div className="sticky bottom-4 z-30 bg-surface/95 backdrop-blur-md border border-border rounded-card p-4 shadow-float flex items-center justify-between gap-4">
        <div className="inline-flex items-center gap-2 text-xs text-ink/60">
          <ShieldAlert className="w-4 h-4 text-forest" />
          <span>{answeredCount}/{totalQuestions} answered{nav.reviewCount > 0 ? ` • ${nav.reviewCount} review` : ''}</span>
        </div>
        <button
          type="button"
          id="submit-test-btn"
          onClick={() => setShowConfirmModal(true)}
          disabled={isSubmitting || isExpired}
          className="min-h-[48px] px-7 rounded-pill bg-forest text-white text-sm font-heading font-semibold cursor-pointer disabled:opacity-50"
        >
          {isSubmitting ? 'Submitting...' : 'Submit Final Test ✓'}
        </button>
      </div>

      {/* Tablet Slide-Over Palette Drawer */}
      <PaletteOverlay open={paletteOpen} onClose={() => setPaletteOpen(false)} mode="drawer">
        <QuestionPalette
          groups={nav.paletteGroups}
          variant="exam"
          onJump={(qid, secCode) => {
            nav.jumpToQuestion(qid, secCode);
            setPaletteOpen(false);
          }}
          footerSlot={
            <button
              type="button"
              onClick={() => {
                setPaletteOpen(false);
                setShowConfirmModal(true);
              }}
              className="w-full py-3 rounded-pill bg-forest text-white text-xs font-heading font-bold cursor-pointer"
            >
              Submit Final Test ✓
            </button>
          }
        />
      </PaletteOverlay>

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
