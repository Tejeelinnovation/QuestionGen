import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { FileDown, LayoutGrid, Loader2 } from 'lucide-react';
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
import { useStudentResultSections } from '../../../hooks/useStudentResultSections';
import { getStaggerDelay } from '../../../lib/motion';
import { SkeletonScorecard } from '../../../components/ui/skeleton';
import { TierChallengeProgressCard } from '../../../components/users/TierChallengeProgressCard';
import type { StudentAttemptResult } from '../../../types';

export const ResultPageTablet: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const attemptId = Number(id);

  const [result, setResult] = useState<StudentAttemptResult | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isDownloading, setIsDownloading] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  const nav = useStudentResultSections(result);

  const handleDownloadScorecard = async () => {
    if (!attemptId || isDownloading) return;
    setIsDownloading(true);
    try {
      await attemptsApi.downloadScorecardPdf(attemptId);
    } catch (err: any) {
      console.error('Failed to download scorecard PDF:', err);
    } finally {
      setIsDownloading(false);
    }
  };

  useEffect(() => {
    const fetchResult = async () => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const data = await attemptsApi.getAttemptResult(attemptId);
        setResult(data);
      } catch (err: any) {
        setErrorMessage(
          err.response?.data?.detail || 'Failed to load test attempt results from server.'
        );
      } finally {
        setIsLoading(false);
      }
    };

    if (attemptId) fetchResult();
  }, [attemptId]);

  if (isLoading) return <SkeletonScorecard />;

  if (errorMessage || !result) {
    return (
      <div className="p-6 space-y-4 font-body">
        {errorMessage && (
          <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-5 text-sm font-medium">
            {errorMessage}
          </div>
        )}
        <Link to="/dashboard/student" className="min-h-[48px] inline-flex items-center text-sm font-heading font-semibold text-forest hover:underline">
          ← Return to Student Portal
        </Link>
      </div>
    );
  }

  const isEvaluated = result.status === 'EVALUATED';
  const scoreNum = Number(result.score) || 0;
  const maxScoreNum = Number(result.max_score) || 0;
  const percentage = maxScoreNum > 0 ? ((scoreNum / maxScoreNum) * 100).toFixed(1) : '0.0';

  return (
    <div className="pb-20 font-body space-y-6">
      <div className="flex items-center justify-between border-b border-border pb-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-pill bg-surface border border-border text-xs font-semibold text-forest">
            <span className="w-2 h-2 rounded-full bg-forest" />
            Evaluation Report • Attempt #{result.id}
          </div>
          <h1 className="font-heading font-bold text-2xl sm:text-3xl text-ink tracking-tight">
            {result.paper_title || `Assessment #${result.id}`}
          </h1>
          <p className="text-xs text-ink/60 font-mono">
            Submitted on {result.submitted_at ? new Date(result.submitted_at).toLocaleString() : '-'}
          </p>
        </div>

        <Link
          to="/dashboard/student"
          className="min-h-[44px] px-5 inline-flex items-center text-xs sm:text-sm font-heading font-semibold text-ink/80 rounded-pill border border-border bg-surface hover:bg-surface-muted"
        >
          ← Student Portal
        </Link>
      </div>

      {!isEvaluated ? (
        <div className="bg-surface border border-amber-500/30 rounded-card p-8 shadow-card text-center space-y-5">
          <div className="w-16 h-16 rounded-full bg-amber-500/10 text-amber-600 mx-auto flex items-center justify-center text-3xl">⏳</div>
          <h2 className="font-heading font-bold text-2xl text-ink">Assessment Submitted Successfully</h2>
          <p className="text-xs sm:text-sm text-ink/70 max-w-lg mx-auto">
            Your scores and official solutions will be unlocked once evaluation completes.
          </p>
          <Link to="/dashboard/student" className="inline-flex items-center justify-center px-6 py-2.5 rounded-pill bg-forest text-white font-heading font-semibold text-xs min-h-[44px]">
            Back to Student Portal
          </Link>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-12 gap-5">
            <div className="md:col-span-7 bg-surface border border-border rounded-card p-6 sm:p-7 shadow-card space-y-2">
              <div className="text-xs font-mono uppercase tracking-widest text-ink/50">Total Assessment Score</div>
              <div className="flex items-baseline gap-2.5" id="result-score-display">
                <span className="font-heading font-bold text-5xl sm:text-6xl text-forest tracking-tight">
                  {scoreNum % 1 === 0 ? scoreNum : scoreNum.toFixed(1)}
                </span>
                <span className="font-heading font-normal text-2xl text-ink/40">/ {maxScoreNum}</span>
                <span className="text-xs font-mono font-semibold text-ink/60 pl-1">Marks</span>
              </div>
              <p className="text-xs text-ink/60 font-mono pt-1">Calculated from auto-graded and verified teacher scores</p>
            </div>

            <div className="md:col-span-5 flex flex-col justify-between gap-3">
              <div className="grid grid-cols-2 gap-4">
                <div className="bg-surface border border-border rounded-card p-5 shadow-card">
                  <div className="text-[11px] font-mono uppercase tracking-widest text-ink/50">Percentage</div>
                  <div className="font-heading font-bold text-3xl text-ink mt-2">{percentage}%</div>
                </div>
                <div className="bg-surface border border-border rounded-card p-5 shadow-card">
                  <div className="text-[11px] font-mono uppercase tracking-widest text-ink/50">Status</div>
                  <div className="mt-2"><span className="pill text-xs font-semibold pill-forest">Evaluated</span></div>
                </div>
              </div>

              <button
                type="button"
                id="tablet-download-scorecard-btn"
                onClick={handleDownloadScorecard}
                disabled={isDownloading}
                className="w-full min-h-[44px] px-4 py-2.5 rounded-pill bg-forest text-white font-heading font-semibold text-xs flex items-center justify-center gap-2 cursor-pointer disabled:opacity-60"
              >
                {isDownloading ? <Loader2 className="w-4 h-4 animate-spin shrink-0" /> : <FileDown className="w-4 h-4 shrink-0" />}
                <span>{isDownloading ? 'Compiling PDF...' : 'Download Official Scorecard (PDF)'}</span>
              </button>
            </div>
          </div>

          {result.progression_outcome?.status && (
            <TierChallengeProgressCard outcome={result.progression_outcome} />
          )}

          <div className="space-y-4">
            <div className="flex items-center justify-between border-b border-border/80 pb-3 gap-2">
              <div>
                <h2 className="font-heading font-bold text-xl text-ink">Detailed Question Analysis</h2>
                <p className="text-xs text-ink/60">Review answers, awarded marks, and official solution guides</p>
              </div>
              <button
                type="button"
                onClick={() => setPaletteOpen(true)}
                className="min-h-[42px] px-4 rounded-pill bg-ink text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer shrink-0"
              >
                <LayoutGrid className="w-4 h-4" />
                <span>Navigator</span>
              </button>
            </div>

            <SectionTabsBar
              sections={nav.sectionTabs}
              activeCode={nav.activeSectionCode}
              onSelect={nav.setActiveSectionCode}
              showAllTab
              allTabLabel={`All (${result.answers?.length || 0})`}
            />

            {nav.visibleSections.map((sec) => (
              <div key={sec.section_code} className="space-y-4">
                {nav.activeSectionCode === 'ALL' && (
                  <div className="rounded-card border border-border/90 bg-surface-muted/70 px-4 py-2.5 flex items-baseline justify-between gap-2">
                    <div>
                      <h3 className="font-heading font-bold text-sm text-ink">{sec.title}</h3>
                      {sec.instructions && <p className="text-xs italic text-ink/65">{sec.instructions}</p>}
                    </div>
                    <span className="font-mono text-xs text-ink/60 shrink-0">
                      {sec.question_count} Q • {sec.total_marks} Marks
                    </span>
                  </div>
                )}

                {sec.items.map(({ item: a, displayNumber }, idx) => {
                  const isPartial = a.marks_awarded !== null && a.max_marks > 0 && a.marks_awarded > 0 && a.marks_awarded < a.max_marks;
                  let borderTreatment = 'border-l-4 border-forest';
                  let statusBadge = <span className="pill pill-forest text-[10px] font-semibold">✓ Correct</span>;
                  if (isPartial) {
                    borderTreatment = 'border-l-4 border-amber-500';
                    statusBadge = <span className="pill bg-amber-100 text-amber-800 border border-amber-300/60 text-[10px] font-semibold">Partial</span>;
                  } else if (a.is_correct === false) {
                    borderTreatment = 'border-l-4 border-ember';
                    statusBadge = <span className="pill pill-ember text-[10px] font-semibold">✗ Incorrect</span>;
                  } else if (a.pending_manual_review) {
                    borderTreatment = 'border-l-4 border-grape';
                    statusBadge = <span className="pill pill-grape text-[10px] font-semibold">Pending</span>;
                  }

                  return (
                    <div
                      key={a.question_id || idx}
                      id={`result-q-card-${a.question_id}`}
                      style={getStaggerDelay(idx)}
                      className={`animate-card-enter bg-surface border border-border ${borderTreatment} rounded-card p-5 sm:p-6 shadow-card space-y-3.5`}
                    >
                      <div className="flex items-center justify-between border-b border-border/70 pb-2.5">
                        <div className="flex items-center gap-2.5">
                          <span className="font-mono font-bold text-xs bg-bg border border-border px-2 py-0.5 rounded-sm">
                            Q{displayNumber < 10 ? `0${displayNumber}` : displayNumber}
                          </span>
                          <span className="pill pill-muted text-[10px]">{a.question_type}</span>
                          {statusBadge}
                        </div>
                        <span className="font-mono text-xs font-bold text-forest bg-forest/10 px-2.5 py-0.5 rounded-pill">
                          {a.marks_awarded !== null ? a.marks_awarded : '-'} / {a.max_marks} Marks
                        </span>
                      </div>

                      <AttemptQuestionPrompt
                        questionText={a.question_text || ''}
                        questionTextEn={a.question_text_en}
                        caseStudyPassage={a.case_study_passage}
                        diagram={a.diagram}
                        options={a.options}
                        optionsEn={a.options_en}
                        studentResponse={a.student_response}
                        correctAnswer={a.correct_answer}
                        questionType={a.question_type}
                        revealCorrectOption={a.correct_answer !== undefined && a.correct_answer !== null}
                      />

                      <div className="p-4 rounded-card bg-bg border border-border/80 text-sm space-y-1.5">
                        <span className="font-mono uppercase text-[10px] tracking-wider text-ink/50 block">Your Response:</span>
                        <div
                          className={`font-body text-ink font-medium leading-relaxed break-words [overflow-wrap:anywhere] ${isRtlText(a.student_response) ? 'text-right' : ''}`}
                          dir={isRtlText(a.student_response) ? 'rtl' : 'ltr'}
                        >
                          {a.student_response ? (
                            <MathText text={a.student_response} as="div" dir={isRtlText(a.student_response) ? 'rtl' : 'ltr'} />
                          ) : (
                            <em className="text-ink/40 font-normal">No response submitted</em>
                          )}
                        </div>
                      </div>

                      <AIGradeMetaBanner
                        studentView
                        gradingSource={a.grading_source}
                        aiFeedback={a.ai_feedback}
                        teacherOverridden={a.teacher_overridden}
                      />

                      {a.correct_answer !== undefined && a.correct_answer !== null && (
                        <div className="p-4 rounded-card bg-forest/5 border border-forest/20 text-sm space-y-1.5">
                          <span className="font-mono uppercase text-[10px] tracking-wider text-forest font-semibold block">
                            Official Reference Answer:
                          </span>
                          <SolutionKeyReference
                            correctAnswer={a.correct_answer}
                            correctAnswerEn={a.correct_answer_en}
                            questionType={a.question_type}
                            options={a.options}
                            optionsEn={a.options_en}
                          />
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>

          <PaletteOverlay open={paletteOpen} onClose={() => setPaletteOpen(false)} mode="drawer">
            <QuestionPalette
              groups={nav.paletteGroups}
              variant="result"
              title="Result Navigator"
              onJump={(qid, secCode) => {
                nav.jumpToQuestion(qid, secCode);
                setPaletteOpen(false);
              }}
            />
          </PaletteOverlay>
        </>
      )}
    </div>
  );
};
