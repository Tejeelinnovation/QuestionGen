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
import { useStudentResultSections } from '../../../hooks/useStudentResultSections';
import type { StudentAttemptResult } from '../../../types';
import { Clock, ArrowLeft, FileDown, LayoutGrid, Loader2 } from 'lucide-react';
import { SkeletonScorecard } from '../../../components/ui/skeleton';
import { TierChallengeProgressCard } from '../../../components/users/TierChallengeProgressCard';

export const ResultPageMobile: React.FC = () => {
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
          err.response?.data?.detail || 'Failed to load test attempt results.'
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
      <div className="space-y-4 font-body py-6">
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
          {errorMessage || 'Result report not found.'}
        </div>
        <Link
          to="/dashboard/student"
          className="w-full py-3 px-4 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold flex items-center justify-center"
        >
          ← Return to Student Portal
        </Link>
      </div>
    );
  }

  const isEvaluated = result.status === 'EVALUATED';
  const scoreNum = Number(result.score) || 0;
  const maxScoreNum = Number(result.max_score) || 0;
  const percentage = maxScoreNum > 0 ? Math.round((scoreNum / maxScoreNum) * 100) : 0;

  return (
    <div className="space-y-4 pb-12 font-body">
      <Link to="/dashboard/student" className="inline-flex items-center gap-1 text-xs font-heading font-semibold text-forest hover:underline">
        <ArrowLeft className="w-4 h-4" />
        <span>Back</span>
      </Link>

      <div className="p-4 rounded-card bg-surface border border-border shadow-card space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-0.5 min-w-0">
            <span className="pill pill-forest text-[10px] py-0.5 px-2">Assessment Summary</span>
            <h1 className="font-heading font-bold text-lg text-ink truncate">
              {result.paper_title || `Assessment #${result.id}`}
            </h1>
          </div>
          <span className={`pill text-[10px] py-0.5 px-2 shrink-0 ${isEvaluated ? 'pill-forest' : 'pill-ember'}`}>
            {isEvaluated ? 'Evaluated' : 'Pending'}
          </span>
        </div>

        {isEvaluated ? (
          <>
            <div className="flex items-baseline justify-between pt-2 border-t border-border/50">
              <div className="flex items-baseline gap-1.5">
                <span className="font-heading font-bold text-4xl text-forest tracking-tight">
                  {scoreNum % 1 === 0 ? scoreNum : scoreNum.toFixed(1)}
                </span>
                <span className="font-mono text-sm text-ink/60">/ {maxScoreNum} Marks</span>
              </div>
              <div className="text-right">
                <span className="font-heading font-bold text-2xl text-ink">{percentage}%</span>
                <span className="block text-[10px] text-ink/50 font-mono uppercase">Final Score</span>
              </div>
            </div>

            <div className="pt-2 border-t border-border/50">
              <button
                type="button"
                id="mobile-download-scorecard-btn"
                onClick={handleDownloadScorecard}
                disabled={isDownloading}
                className="w-full py-2.5 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs flex items-center justify-center gap-2 min-h-[44px] cursor-pointer disabled:opacity-60"
              >
                {isDownloading ? <Loader2 className="w-4 h-4 animate-spin shrink-0" /> : <FileDown className="w-4 h-4 shrink-0" />}
                <span>{isDownloading ? 'Compiling PDF...' : 'Download Scorecard (PDF)'}</span>
              </button>
            </div>
          </>
        ) : (
          <div className="p-3 rounded-card bg-surface-muted border border-border text-xs text-ink/70 flex items-center gap-2">
            <Clock className="w-4 h-4 text-ember shrink-0" />
            <span>Submitted on {new Date(result.submitted_at).toLocaleDateString()}. Evaluation in progress.</span>
          </div>
        )}
      </div>

      {isEvaluated && result.progression_outcome?.status && (
        <TierChallengeProgressCard outcome={result.progression_outcome} compact />
      )}

      {isEvaluated && (
        <div className="space-y-3">
          <div className="flex items-center justify-between px-0.5">
            <span className="text-xs font-mono text-ink/60">
              DETAILED RESPONSES ({result.answers?.length || 0})
            </span>
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="px-2.5 py-1 rounded-pill bg-ink text-white text-[10px] font-heading font-semibold inline-flex items-center gap-1 cursor-pointer"
            >
              <LayoutGrid className="w-3 h-3" />
              <span>Navigator</span>
            </button>
          </div>

          <SectionTabsBar
            sections={nav.sectionTabs}
            activeCode={nav.activeSectionCode}
            onSelect={nav.setActiveSectionCode}
            showAllTab
            allTabLabel="All"
            compact
            defaultInstructionsOpen={false}
          />

          {nav.visibleSections.map((sec) => (
            <div key={sec.section_code} className="space-y-3">
              {nav.activeSectionCode === 'ALL' && (
                <div className="rounded-card border border-border/80 bg-surface-muted/70 px-3 py-2">
                  <div className="font-heading font-bold text-xs text-ink">{sec.title}</div>
                  {sec.instructions && <div className="text-[10px] italic text-ink/65 mt-0.5">{sec.instructions}</div>}
                </div>
              )}

              {sec.items.map(({ item: ans, displayNumber }, idx) => {
                const isPartial =
                  ans.marks_awarded !== null &&
                  ans.max_marks > 0 &&
                  ans.marks_awarded > 0 &&
                  ans.marks_awarded < ans.max_marks;
                return (
                  <div
                    key={ans.question_id || idx}
                    id={`result-q-card-${ans.question_id}`}
                    className="p-3.5 rounded-card bg-surface border border-border shadow-xs space-y-2.5"
                  >
                    <div className="flex items-center justify-between text-xs border-b border-border/50 pb-2">
                      <span className="font-mono font-bold text-forest">Question {displayNumber}</span>
                      <div className="flex items-center gap-1.5">
                        {ans.marks_awarded !== null && (
                          <span className="pill pill-muted text-[10px] py-0.5">
                            {ans.marks_awarded} / {ans.max_marks || 1} mks
                          </span>
                        )}
                        {isPartial ? (
                          <span className="pill bg-amber-100 text-amber-800 border border-amber-300/60 text-[10px] py-0.5 px-2">Partial</span>
                        ) : ans.is_correct !== null ? (
                          <span className={`pill text-[10px] py-0.5 px-2 ${ans.is_correct ? 'pill-forest' : 'pill-ember'}`}>
                            {ans.is_correct ? 'Correct' : 'Incorrect'}
                          </span>
                        ) : null}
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
                      compact
                      revealCorrectOption={ans.correct_answer !== undefined && ans.correct_answer !== null}
                    />

                    <div className="p-2.5 rounded-card bg-bg border border-border space-y-1 text-xs">
                      <span className="text-[10px] font-mono text-ink/50 uppercase block">Your Answer:</span>
                      {ans.student_response ? (
                        <div
                          className={`text-ink font-body text-xs leading-relaxed break-words [overflow-wrap:anywhere] ${
                            isRtlText(ans.student_response) ? 'text-right' : ''
                          }`}
                          dir={isRtlText(ans.student_response) ? 'rtl' : 'ltr'}
                        >
                          <MathText text={ans.student_response} as="div" dir={isRtlText(ans.student_response) ? 'rtl' : 'ltr'} />
                        </div>
                      ) : (
                        <div className="text-[11px] italic text-ink/40 font-mono">(No response provided)</div>
                      )}
                    </div>

                    <AIGradeMetaBanner
                      studentView
                      gradingSource={ans.grading_source}
                      aiFeedback={ans.ai_feedback}
                      teacherOverridden={ans.teacher_overridden}
                    />

                    {ans.correct_answer !== undefined && ans.correct_answer !== null && (
                      <div className="p-2.5 rounded-card bg-forest/5 border border-forest/20 space-y-1 text-xs">
                        <span className="text-[10px] font-mono text-forest uppercase font-bold block">
                          Expected / Model Answer:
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
                  </div>
                );
              })}
            </div>
          ))}

          <PaletteOverlay open={paletteOpen} onClose={() => setPaletteOpen(false)} mode="sheet">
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
        </div>
      )}
    </div>
  );
};
