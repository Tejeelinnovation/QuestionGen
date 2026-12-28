import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { attemptsApi } from '../../../api/attempts';
import type { AttemptQuestionItem, AttemptStartResponse, ExamOverviewResponse } from '../../../types';
import {
  ChevronLeft,
  ChevronRight,
  Send,
  Shield,
  Clock,
  Maximize2,
  Wifi,
  WifiOff,
  RefreshCw,
  LayoutGrid,
  Bookmark,
  RotateCcw,
  FileText,
} from 'lucide-react';
import { SkeletonExamEnvironment } from '../../../components/ui/skeleton';
import { useExamProctoring } from '../../../hooks/useExamProctoring';
import { useExamCountdown } from '../../../hooks/useExamCountdown';
import { ProctoringWarningModal } from '../../../components/attempts/ProctoringWarningModal';
import { ConfirmSubmitModal } from '../../../components/attempts/ConfirmSubmitModal';
import { useOfflineExamSync } from '../../../hooks/useOfflineExamSync';
import { useExamNavigationState } from '../../../hooks/useExamNavigationState';
import { PreExamInstructions } from '../../../components/attempts/PreExamInstructions';
import { SectionTabsBar } from '../../../components/attempts/SectionTabsBar';
import { PaletteOverlay, QuestionPalette } from '../../../components/attempts/QuestionPalette';
import { ExamStimulusBlocks } from '../../../components/attempts/ExamStimulusBlocks';
import { MathText } from '../../../components/ui/MathText';
import { isRtlText } from '../../../utils/academicText';
import { extractApiErrorMessage } from '../../../utils/errorUtils';

type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

export const TestAttemptPageMobile: React.FC = () => {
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
  const [showSubmitModal, setShowSubmitModal] = useState(false);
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

  const { formattedTime, isUrgent } = useExamCountdown({
    startedAt: attemptData?.started_at,
    durationMinutes: attemptData?.duration_minutes ?? 60,
    availableUntil: attemptData?.available_until,
    onTimeExpired: handleAutoSubmitOnMaxWarnings,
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

  const touchStartX = useRef<number | null>(null);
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
      setErrorMessage(extractApiErrorMessage(err, 'Failed to start assessment. Please try again.'));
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

  const handleMcqSelect = (questionId: number, optionKey: string) => {
    if (isExpired || isSubmitting || !attemptData) return;
    setAnswers((prev) => ({ ...prev, [questionId]: optionKey }));
    performSave(attemptData.attempt_id, questionId, optionKey);
  };

  const handleClearResponse = (questionId: number) => {
    if (isExpired || isSubmitting || !attemptData) return;
    setAnswers((prev) => ({ ...prev, [questionId]: '' }));
    if (debounceTimers.current[questionId]) clearTimeout(debounceTimers.current[questionId]);
    performSave(attemptData.attempt_id, questionId, '');
  };

  const handleSubmitAttempt = async () => {
    if (!attemptData || isSubmitting) return;
    if (!isOnline) {
      setErrorMessage('You are currently offline. Please reconnect to submit your assessment.');
      setShowSubmitModal(false);
      return;
    }
    if (pendingCount > 0) await flushQueue();

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      await attemptsApi.submitAttempt(attemptData.attempt_id);
      nav.clearFlags();
      clearOfflineCache();
      navigate(`/attempts/${attemptData.attempt_id}/result`, { replace: true });
    } catch (err: any) {
      setErrorMessage(extractApiErrorMessage(err, 'Failed to submit test attempt.'));
      setShowSubmitModal(false);
      setIsSubmitting(false);
    }
  };

  const handleTouchStart = (e: React.TouchEvent) => {
    if (nav.viewMode !== 'single') return;
    touchStartX.current = e.touches[0].clientX;
  };

  const handleTouchEnd = (e: React.TouchEvent) => {
    if (nav.viewMode !== 'single' || touchStartX.current === null || !attemptData) return;
    const diff = touchStartX.current - e.changedTouches[0].clientX;
    if (Math.abs(diff) > 60) {
      if (diff > 0) nav.goNext();
      else nav.goPrev();
    }
    touchStartX.current = null;
  };

  if (isLoading) return <SkeletonExamEnvironment />;

  if (!attemptData && overview) {
    return (
      <PreExamInstructions
        overview={overview}
        compact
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

  if (errorMessage && !attemptData) {
    return (
      <div className="space-y-4 font-body py-6">
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
          {errorMessage}
        </div>
        <Link
          to="/dashboard/student"
          className="w-full py-3 px-4 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold flex items-center justify-center"
        >
          Return to Student Portal
        </Link>
      </div>
    );
  }

  if (!attemptData || attemptData.questions.length === 0) {
    return (
      <div className="p-6 text-center text-xs text-ink/60 bg-surface border border-border rounded-card space-y-3">
        <p>No questions found for this test.</p>
        <Link to="/dashboard/student" className="text-forest underline font-semibold">
          Return to Dashboard
        </Link>
      </div>
    );
  }

  const totalQuestions = attemptData.questions.length;
  const answeredCount = Object.values(answers).filter((a) => a.trim().length > 0).length;
  const isFirstOrder = nav.activeOrderIndex === 0;
  const isLastOrder = nav.activeOrderIndex >= nav.orderedEntries.length - 1;

  const renderMobileCard = (q: AttemptQuestionItem, displayNumber: number) => {
    const currentAnswer = answers[q.question_id] || '';
    const currentStatus = saveStatuses[q.question_id] || 'idle';
    const isMarked = nav.reviewIds.has(q.question_id);

    return (
      <div
        key={q.question_id}
        className="p-4 rounded-card bg-surface border border-border shadow-card space-y-3.5"
      >
        <div className="flex items-center justify-between gap-2 text-[11px] text-ink/60 border-b border-border/50 pb-2">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="font-mono font-bold text-xs bg-forest text-white px-2 py-0.5 rounded-sm">
              Q{displayNumber}
            </span>
            <span className="font-mono uppercase text-[10px]">{q.question_type}</span>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {currentStatus === 'error' ? (
              <button
                type="button"
                onClick={() => performSave(attemptData.attempt_id, q.question_id, currentAnswer)}
                className="pill bg-ember/15 text-ember border border-ember/30 text-[10px] py-0.5 px-2 font-bold cursor-pointer"
              >
                ! Retry
              </button>
            ) : (
              <span
                className={`pill text-[10px] py-0.5 px-2 ${
                  currentStatus === 'saving'
                    ? 'pill-ember animate-pulse'
                    : currentStatus === 'saved'
                    ? 'pill-forest'
                    : 'pill-muted'
                }`}
              >
                {currentStatus === 'saving' ? 'Saving' : currentStatus === 'saved' ? '✓ Saved' : 'Draft'}
              </span>
            )}
            <span className="font-mono text-[10px] font-bold text-forest bg-forest/10 px-2 py-0.5 rounded-pill">
              {q.marks || 1}m
            </span>
          </div>
        </div>

        <ExamStimulusBlocks compact caseStudyPassage={q.case_study_passage} diagram={q.diagram} />

        <div className="space-y-1">
          <MathText
            text={q.question_text}
            as="h2"
            dir={isRtlText(q.question_text) ? 'rtl' : 'ltr'}
            className={`font-heading font-bold text-sm text-ink leading-relaxed ${
              isRtlText(q.question_text) ? 'text-right' : ''
            }`}
          />
          {q.question_text_en && q.question_text_en.trim() !== q.question_text.trim() && (
            <MathText
              text={q.question_text_en}
              as="div"
              dir="ltr"
              className="font-body text-xs text-ink/70 leading-relaxed text-left"
            />
          )}
        </div>

        {q.question_type === 'MCQ' && q.options ? (
          <div className="space-y-2 pt-1">
            {Object.entries(q.options).map(([key, optText]) => {
              const isSelected = currentAnswer === key;
              const enOpt = (q.options_en?.[key] || '').trim();
              const showEnOpt = Boolean(enOpt && enOpt !== String(optText).trim());
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => handleMcqSelect(q.question_id, key)}
                  className={`w-full p-3.5 rounded-card text-left flex items-center border transition-all active:scale-[0.99] cursor-pointer min-h-[48px] ${
                    isSelected
                      ? 'bg-forest text-white border-forest shadow-xs'
                      : 'bg-surface border-border text-ink'
                  }`}
                >
                  <div className="flex items-center gap-2.5 flex-1 min-w-0">
                    <span
                      className={`w-6 h-6 rounded-pill text-xs font-mono font-bold flex items-center justify-center shrink-0 ${
                        isSelected ? 'bg-white text-forest' : 'bg-surface-muted text-ink/70 border border-border'
                      }`}
                    >
                      {key}
                    </span>
                    <div className="flex-1 min-w-0 space-y-0.5">
                      <MathText
                        text={String(optText)}
                        as="div"
                        dir={isRtlText(String(optText)) ? 'rtl' : 'ltr'}
                        className={`text-xs font-body leading-snug ${
                          isRtlText(String(optText)) ? 'text-right' : ''
                        }`}
                      />
                      {showEnOpt && (
                        <MathText
                          text={enOpt}
                          as="div"
                          dir="ltr"
                          className={`text-[11px] font-body leading-snug text-left ${
                            isSelected ? 'text-white/85' : 'text-ink/65'
                          }`}
                        />
                      )}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        ) : (
          <textarea
            value={currentAnswer}
            onChange={(e) => handleTextChange(q.question_id, e.target.value)}
            placeholder="Compose your response here. Autosaves automatically..."
            rows={5}
            className="w-full p-3 rounded-card bg-surface border border-border text-xs font-body text-ink placeholder:text-ink/30 focus:border-forest focus:outline-none resize-none leading-relaxed"
          />
        )}

        <div className="pt-2 border-t border-border/50 flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => nav.toggleReview(q.question_id)}
            className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-pill text-[11px] font-heading font-semibold border cursor-pointer ${
              isMarked
                ? 'bg-amber-500 text-white border-amber-600'
                : 'bg-bg text-ink/75 border-border'
            }`}
          >
            <Bookmark className={`w-3 h-3 ${isMarked ? 'fill-white' : ''}`} />
            <span>{isMarked ? 'Marked' : 'Review'}</span>
          </button>

          {currentAnswer.trim().length > 0 && !isExpired && !isSubmitting && (
            <button
              type="button"
              onClick={() => handleClearResponse(q.question_id)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-pill text-[11px] font-heading text-ink/60 cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" />
              <span>Clear</span>
            </button>
          )}
        </div>
      </div>
    );
  };

  return (
    <div
      className="space-y-3 pb-24 font-body select-none"
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
    >
      {securityEnabled && !isFullscreen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-bg/95 backdrop-blur-md">
          <div className="max-w-md w-full bg-surface border border-forest/30 rounded-2xl p-6 shadow-2xl text-center space-y-5">
            <div className="w-14 h-14 rounded-full bg-forest/10 border border-forest/20 flex items-center justify-center mx-auto text-forest">
              <Maximize2 className="w-7 h-7" />
            </div>
            <div className="space-y-1.5">
              <h2 className="font-heading font-bold text-lg text-ink">
                {hasEnteredFullscreen
                  ? 'Assessment Locked: Full Screen Required'
                  : 'Full-Screen Assessment Mode Required'}
              </h2>
              <p className="text-xs text-ink/70 leading-relaxed">
                Enter full-screen mode to continue your exam.
              </p>
            </div>
            <button
              type="button"
              onClick={async () => {
                await requestFullscreen();
                setHasEnteredFullscreen(true);
              }}
              className="w-full py-3.5 px-5 rounded-pill bg-forest text-white font-heading font-semibold text-xs flex items-center justify-center gap-2 min-h-[48px] cursor-pointer"
            >
              <Maximize2 className="w-4 h-4" />
              <span>{hasEnteredFullscreen ? 'Return to Full Screen' : 'Enter Full Screen'}</span>
            </button>
          </div>
        </div>
      )}

      {/* Compact 2-tier mobile status header */}
      <div className="p-3 rounded-card bg-surface border border-border shadow-xs space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="font-heading font-bold text-xs text-ink truncate flex-1">
            {attemptData.paper_title || 'Assessment'}
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            <span
              className={`pill text-[10px] py-0.5 px-1.5 font-mono font-semibold flex items-center gap-1 ${
                !isOnline
                  ? 'bg-ember/15 text-ember border border-ember/30'
                  : isSyncing || pendingCount > 0
                  ? 'bg-amber-500/15 text-amber-700 border border-amber-500/30'
                  : 'bg-forest/10 text-forest border border-forest/20'
              }`}
            >
              {!isOnline ? <WifiOff className="w-2.5 h-2.5" /> : <Wifi className="w-2.5 h-2.5" />}
              <span>{!isOnline ? 'Off' : isSyncing || pendingCount > 0 ? pendingCount : 'OK'}</span>
            </span>

            <span
              className={`pill text-[10px] py-0.5 px-2 font-mono font-bold flex items-center gap-1 ${
                isUrgent
                  ? 'bg-ember/15 text-ember border border-ember/30 animate-pulse'
                  : 'bg-forest/10 text-forest border border-forest/20'
              }`}
            >
              <Clock className="w-3 h-3" />
              <span>{formattedTime}</span>
            </span>

            {securityEnabled && (
              <span className="pill text-[10px] py-0.5 px-1.5 bg-forest/10 text-forest border border-forest/20">
                <Shield className="w-3 h-3 inline" /> {warningCount > 0 ? `${warningCount}W` : ''}
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center justify-between gap-2 pt-1.5 border-t border-border/50">
          <span className="font-mono text-[10px] text-ink/70">
            <strong>{answeredCount}/{totalQuestions}</strong> answered
            {nav.reviewCount > 0 ? ` • ${nav.reviewCount} rev` : ''}
          </span>

          <div className="flex items-center gap-1.5">
            {attemptData.instructions && (
              <button
                type="button"
                onClick={() => nav.setShowInstructions((v) => !v)}
                className="px-2.5 py-1 rounded-pill border border-border bg-bg text-[10px] font-heading font-semibold text-ink/75 inline-flex items-center gap-1 cursor-pointer"
              >
                <FileText className="w-3 h-3 text-forest" />
                <span>Rules</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="px-2.5 py-1 rounded-pill bg-ink text-white text-[10px] font-heading font-semibold inline-flex items-center gap-1 cursor-pointer"
            >
              <LayoutGrid className="w-3 h-3" />
              <span>Palette</span>
            </button>
          </div>
        </div>

        {nav.showInstructions && attemptData.instructions && (
          <div className="text-[11px] text-ink/75 leading-relaxed bg-bg p-2.5 rounded-card border border-border/70 whitespace-pre-line">
            {attemptData.instructions}
          </div>
        )}
      </div>

      {!isOnline && (
        <div className="rounded-card border border-amber-500/40 bg-amber-500/10 text-amber-900 p-2.5 text-[11px] flex items-center justify-between gap-2">
          <span>Saved locally. Reconnect to sync.</span>
          <button
            type="button"
            onClick={() => flushQueue()}
            className="px-2 py-0.5 rounded-pill bg-amber-600 text-white font-semibold text-[10px] cursor-pointer inline-flex items-center gap-1"
          >
            <RefreshCw className="w-3 h-3" /> Retry
          </button>
        </div>
      )}

      {errorMessage && (
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3 text-xs font-medium">
          {errorMessage}
        </div>
      )}

      {/* Scrollable Section Tabs + Compact Instructions Banner */}
      <SectionTabsBar
        sections={nav.sectionTabs}
        activeCode={nav.activeSectionCode}
        onSelect={nav.selectSection}
        viewMode={nav.viewMode}
        onViewModeChange={nav.setViewMode}
        compact
        defaultInstructionsOpen={false}
      />

      {/* Focused Question or Section List */}
      {nav.viewMode === 'single' && nav.activeEntry ? (
        renderMobileCard(nav.activeEntry.item, nav.activeEntry.displayNumber)
      ) : (
        <div className="space-y-3">
          {nav.activeSection?.items.map((entry) => renderMobileCard(entry.item, entry.displayNumber))}
        </div>
      )}

      {/* Fixed Bottom Navigation Strip */}
      <div className="fixed bottom-0 inset-x-0 z-30 bg-surface/95 backdrop-blur-md border-t border-border p-3 flex items-center gap-2">
        <button
          type="button"
          onClick={nav.goPrev}
          disabled={isFirstOrder}
          className="flex-1 py-3 px-3 rounded-pill border border-border bg-surface text-ink font-heading font-semibold text-xs disabled:opacity-35 flex items-center justify-center gap-1 min-h-[44px] cursor-pointer"
        >
          <ChevronLeft className="w-4 h-4" />
          <span>Prev</span>
        </button>

        {!isLastOrder ? (
          <button
            type="button"
            id="mobile-next-question-btn"
            onClick={nav.goNext}
            className="flex-1 py-3 px-3 rounded-pill bg-forest text-white font-heading font-semibold text-xs flex items-center justify-center gap-1 min-h-[44px] cursor-pointer"
          >
            <span>Next</span>
            <ChevronRight className="w-4 h-4" />
          </button>
        ) : (
          <button
            type="button"
            id="mobile-submit-modal-btn"
            onClick={() => setShowSubmitModal(true)}
            className="flex-1 py-3 px-3 rounded-pill bg-ember text-white font-heading font-semibold text-xs flex items-center justify-center gap-1.5 min-h-[44px] cursor-pointer"
          >
            <Send className="w-3.5 h-3.5" />
            <span>Submit</span>
          </button>
        )}
      </div>

      {/* Mobile Palette Bottom Sheet */}
      <PaletteOverlay open={paletteOpen} onClose={() => setPaletteOpen(false)} mode="sheet">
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
                setShowSubmitModal(true);
              }}
              className="w-full py-3 rounded-pill bg-forest text-white text-xs font-heading font-bold cursor-pointer"
            >
              Review & Submit ({answeredCount}/{totalQuestions})
            </button>
          }
        />
      </PaletteOverlay>

      <ConfirmSubmitModal
        isOpen={showSubmitModal}
        onClose={() => setShowSubmitModal(false)}
        onConfirm={handleSubmitAttempt}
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
