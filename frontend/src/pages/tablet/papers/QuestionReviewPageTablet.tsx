import React, { useState, useEffect } from 'react';
import { useParams, useNavigate, useLocation, Link } from 'react-router-dom';
import { papersApi } from '../../../api/papers';
import type { QuestionPreview, Paper } from '../../../types';
import { PaperWorkflowNavTablet } from './components/PaperWorkflowNavTablet';
import { QuestionReplaceModal } from '../../../components/papers/QuestionReplaceModal';
import { MathText } from '../../../components/ui/MathText';
import { isRtlText } from '../../../utils/academicText';
import { API_BASE_URL } from '../../../api/client';
import { Layers } from 'lucide-react';
import { organizeQuestionsIntoSections } from '../../../utils/paperSectionUtils';

const resolveImageUrl = (url?: string): string => {
  if (!url) return '';
  if (url.startsWith('http://') || url.startsWith('https://') || url.startsWith('data:')) {
    return url;
  }
  return `${API_BASE_URL}${url.startsWith('/') ? '' : '/'}${url}`;
};
import { useToast } from '../../../context/ToastContext';
import { extractApiErrorMessage } from '../../../utils/errorUtils';

export const QuestionReviewPageTablet: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const paperId = Number(id);
  const navigate = useNavigate();
  const location = useLocation();
  const toast = useToast();

  const [paper, setPaper] = useState<Paper | null>(null);
  const [questions, setQuestions] = useState<QuestionPreview[]>([]);
  const [constraints, setConstraints] = useState<Record<string, any>>({});
  const [isSaving, setIsSaving] = useState(false);
  const [replacingQuestion, setReplacingQuestion] = useState<{ question: QuestionPreview; index: number } | null>(null);
  const [activeSectionId, setActiveSectionId] = useState<string>('all');

  useEffect(() => {
    const loadPaper = async () => {
      try {
        const pData = await papersApi.getPaper(paperId);
        setPaper(pData);
      } catch (err) {
        console.error('Failed to load paper context:', err);
      }
    };
    if (paperId) {
      loadPaper();
    }
  }, [paperId]);

  useEffect(() => {
    const extractQuestions = (val: any): QuestionPreview[] => {
      if (!val) return [];
      if (Array.isArray(val)) return val;
      if (Array.isArray(val.questions)) return val.questions;
      return [];
    };

    const state = location.state as {
      questions?: any;
      constraints?: Record<string, any>;
    } | null;

    if (state?.questions) {
      setQuestions(extractQuestions(state.questions));
      setConstraints(state.constraints || {});
      return;
    }

    const stored = sessionStorage.getItem(`paper_${paperId}_review`);
    if (stored) {
      try {
        const parsed = JSON.parse(stored);
        if (parsed.questions) {
          setQuestions(extractQuestions(parsed.questions));
          setConstraints(parsed.constraints || {});
          return;
        }
      } catch (err) {
        console.error('Failed to parse cached review questions:', err);
      }
    }
  }, [paperId, location.state]);

  const handleRemoveQuestion = (questionId: number) => {
    setQuestions((prev) => {
      const next = prev.filter((q) => q.id !== questionId);
      sessionStorage.setItem(
        `paper_${paperId}_review`,
        JSON.stringify({ questions: next, constraints })
      );
      return next;
    });
  };

  const handleReplaceQuestion = (replacement: QuestionPreview, targetIndex?: number) => {
    setQuestions((prev) => {
      let next: QuestionPreview[];
      if (targetIndex !== undefined && targetIndex >= 0 && targetIndex < prev.length) {
        next = [...prev];
        next[targetIndex] = replacement;
      } else {
        const idx = prev.findIndex((item) => item.id === replacingQuestion?.question.id);
        if (idx !== -1) {
          next = [...prev];
          next[idx] = replacement;
        } else {
          next = [...prev, replacement];
        }
      }
      sessionStorage.setItem(
        `paper_${paperId}_review`,
        JSON.stringify({ questions: next, constraints })
      );
      return next;
    });
  };

  const handleMoveUp = (index: number) => {
    if (index === 0) return;
    setQuestions((prev) => {
      const copy = [...prev];
      const temp = copy[index - 1];
      copy[index - 1] = copy[index];
      copy[index] = temp;
      sessionStorage.setItem(
        `paper_${paperId}_review`,
        JSON.stringify({ questions: copy, constraints })
      );
      return copy;
    });
  };

  const handleMoveDown = (index: number) => {
    if (index === questions.length - 1) return;
    setQuestions((prev) => {
      const copy = [...prev];
      const temp = copy[index + 1];
      copy[index + 1] = copy[index];
      copy[index] = temp;
      sessionStorage.setItem(
        `paper_${paperId}_review`,
        JSON.stringify({ questions: copy, constraints })
      );
      return copy;
    });
  };

  const runningTotalMarks = questions.reduce(
    (sum, q) => sum + (parseFloat(String(q.marks)) || 0),
    0
  );

  const sections = organizeQuestionsIntoSections(questions);
  const visibleSections = activeSectionId === 'all'
    ? sections
    : sections.filter((s) => s.id === activeSectionId);

  const handleSaveAsVersion = async () => {
    if (questions.length === 0) {
      toast.warning('Please select at least one question before creating a version.');
      return;
    }

    setIsSaving(true);
    try {
      const updatedConstraints = {
        ...constraints,
        ...(constraints.total_marks !== undefined && constraints.total_marks !== null
          ? { total_marks: runningTotalMarks }
          : {}),
      };

      const isPdfMode = paper?.specifications?.source_mode === 'pdf';
      const versionPayload = isPdfMode
        ? {
            questions_data: questions,
            constraints_used: updatedConstraints,
          }
        : {
            question_ids: questions.map((q) => q.id),
            constraints_used: updatedConstraints,
          };

      const newVersion = await papersApi.createVersion(paperId, versionPayload);

      toast.success(`Exam Version ${newVersion.version_label} created successfully!`);
      sessionStorage.removeItem(`paper_${paperId}_review`);
      navigate(`/papers/${paperId}/versions/${newVersion.id}`);
    } catch (err: any) {
      toast.error(extractApiErrorMessage(err, 'Failed to save questions as a new version.'));
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="space-y-6 font-body pb-16">
      <PaperWorkflowNavTablet
        currentStep="review"
        paperId={paperId}
        paperTitle={paper?.title}
        chapterTitle={paper?.chapter_title}
      />

      {/* Header section */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-border pb-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-pill bg-surface border border-border text-xs font-semibold text-forest">
            <span className="w-2 h-2 rounded-full bg-forest" />
            Stage 03 • Candidate Review
          </div>
          <h1 className="font-heading font-bold text-2xl sm:text-3xl text-ink tracking-tight">
            Curate Examination
          </h1>
          <p className="text-ink/70 text-xs max-w-xl">
            Reorder presentation order, remove questions, and lock into an immutable version snapshot.
          </p>
        </div>

        <Link
          to={`/papers/${paperId}/configure`}
          className="px-4 py-2 rounded-pill border border-border bg-surface text-ink text-xs font-heading font-semibold hover:bg-surface-muted min-h-[44px] flex items-center shrink-0"
        >
          ← Filters
        </Link>
      </div>

      {constraints.total_marks !== undefined &&
        constraints.total_marks !== null &&
        Number(constraints.total_marks) !== runningTotalMarks && (
          <div
            id="quota-sync-info"
            className="rounded-card border border-forest/30 bg-forest/5 text-forest p-3 text-xs font-medium"
          >
            Target was <strong>{constraints.total_marks} marks</strong>. Curated selection totals{' '}
            <strong>{runningTotalMarks} marks</strong> (will finalize at {runningTotalMarks} marks).
          </div>
        )}

      {/* ── Running Total Metrics Banner ── */}
      <div className="bg-surface border border-border rounded-card p-5 shadow-card flex items-center justify-between gap-4">
        <div className="flex items-center gap-8">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-widest text-ink/50">
              Total Marks
            </div>
            <div className="font-heading font-bold text-3xl text-forest">
              {runningTotalMarks % 1 === 0 ? runningTotalMarks : runningTotalMarks.toFixed(1)}
            </div>
          </div>
          <div className="border-l border-border pl-8">
            <div className="text-[10px] font-mono uppercase tracking-widest text-ink/50">
              Questions
            </div>
            <div className="font-heading font-bold text-3xl text-ink">
              {questions.length}
            </div>
          </div>
        </div>

        <button
          onClick={handleSaveAsVersion}
          id="save-version-btn"
          disabled={isSaving || questions.length === 0}
          className="px-6 py-3 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all shadow-sm cursor-pointer disabled:opacity-50 min-h-[44px] flex items-center gap-2"
        >
          <span>{isSaving ? 'Saving...' : 'Save as Formal Version'}</span>
          <span>→</span>
        </button>
      </div>

      {/* ── Section Navigator Strip ── */}
      {sections.length > 0 && (
        <div className="bg-surface border border-border rounded-card p-3.5 shadow-card space-y-2.5">
          <div className="flex items-center justify-between text-xs font-heading font-semibold text-ink border-b border-border/70 pb-2">
            <div className="flex items-center gap-2">
              <Layers className="w-4 h-4 text-forest" />
              <span>Examination Sections</span>
            </div>
            <span className="text-[10px] font-mono text-ink/60 bg-bg px-2 py-0.5 rounded border border-border">
              {sections.length} Sections
            </span>
          </div>

          <div className="flex items-center gap-2 overflow-x-auto pb-1 scrollbar-thin">
            <button
              type="button"
              onClick={() => setActiveSectionId('all')}
              className={`px-3 py-1.5 rounded-pill text-xs font-heading font-semibold transition-all shrink-0 cursor-pointer ${
                activeSectionId === 'all'
                  ? 'bg-forest text-white'
                  : 'bg-bg text-ink/70 hover:text-ink border border-border'
              }`}
            >
              All Sections ({questions.length} Qs • {runningTotalMarks}M)
            </button>

            {sections.map((sec) => (
              <button
                key={sec.id}
                type="button"
                onClick={() => setActiveSectionId(sec.id)}
                className={`px-3 py-1.5 rounded-pill text-xs font-heading font-semibold transition-all shrink-0 cursor-pointer flex items-center gap-1.5 ${
                  activeSectionId === sec.id
                    ? 'bg-forest text-white'
                    : 'bg-bg text-ink/70 hover:text-ink border border-border'
                }`}
              >
                <span>Sec {sec.letter}</span>
                <span className="text-[10px] opacity-75">
                  ({sec.questionCount} Qs • {sec.totalMarks}M)
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* ── Sectioned Candidate Questions ── */}
      <div className="space-y-6">
        {visibleSections.map((sec) => (
          <div key={sec.id} className="space-y-3">
            {/* Section Header Banner */}
            <div className="bg-surface border-2 border-forest/30 rounded-card p-3.5 sm:p-4 shadow-card space-y-1 relative overflow-hidden">
              <div className="absolute top-0 left-0 w-1.5 h-full bg-forest" />
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span className="px-2.5 py-0.5 bg-forest text-white font-heading font-bold text-xs uppercase rounded-sm">
                    SECTION {sec.letter}
                  </span>
                  <h2 className="font-heading font-bold text-sm sm:text-base text-ink">
                    {sec.title}
                  </h2>
                </div>
                <div className="text-xs font-mono font-semibold text-ink/70">
                  {sec.questionCount} Qs • {sec.marksPerQuestion}M each ({sec.totalMarks}M)
                </div>
              </div>
              {sec.guideline && (
                <p className="text-[11px] text-ink/70 font-body italic pt-1 border-t border-border/50">
                  {sec.guideline}
                </p>
              )}
            </div>

            {/* Questions List */}
            <div className="space-y-3">
              {sec.items.map((item) => {
                const q = item.question;
                const globalIdx = item.globalIndex;

                return (
                  <div
                    key={q.id}
                    className="bg-surface border border-border rounded-card p-4 sm:p-5 shadow-card space-y-3"
                  >
                    {/* Sequence & Controls Header */}
                    <div className="flex items-center justify-between border-b border-border pb-3 flex-wrap gap-2">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono font-bold text-xs bg-forest/10 border border-forest/30 text-forest px-2.5 py-1 rounded-sm">
                          Q{item.displayNumber < 10 ? `0${item.displayNumber}` : item.displayNumber}
                        </span>
                        <span className="text-[10px] font-mono text-ink/50">
                          (Sec {sec.letter} • #{item.sectionIndex})
                        </span>
                        <span className="pill pill-forest text-[10px]">
                          {q.question_type}
                        </span>
                        <span className="pill pill-muted text-[10px]">
                          {q.difficulty}
                        </span>
                        <span className="font-mono text-xs font-bold text-forest ml-1">
                          [{q.marks} {q.marks === 1 ? 'Mark' : 'Marks'}]
                        </span>
                      </div>

                      {/* Touch Reorder & Remove Controls */}
                      <div className="flex items-center gap-1.5 bg-bg p-1 rounded-pill border border-border">
                        <button
                          type="button"
                          onClick={() => handleMoveUp(globalIdx)}
                          disabled={globalIdx === 0 || isSaving}
                          className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill hover:bg-surface disabled:opacity-30 cursor-pointer min-h-[36px] flex items-center"
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          onClick={() => handleMoveDown(globalIdx)}
                          disabled={globalIdx === questions.length - 1 || isSaving}
                          className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill hover:bg-surface disabled:opacity-30 cursor-pointer min-h-[36px] flex items-center"
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          onClick={() => setReplacingQuestion({ question: q, index: globalIdx })}
                          disabled={isSaving}
                          title="Replace question"
                          className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill text-forest hover:bg-forest/10 cursor-pointer min-h-[36px] flex items-center gap-1"
                        >
                          <span>🔄 Replace</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleRemoveQuestion(q.id)}
                          disabled={isSaving}
                          className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill text-ember hover:bg-ember/10 cursor-pointer min-h-[36px] flex items-center"
                        >
                          Remove
                        </button>
                      </div>
                    </div>

                    <div className="space-y-1">
                      <div
                        className={`font-body text-sm font-medium text-ink leading-relaxed ${isRtlText(q.question_text) ? 'text-right' : ''}`}
                        dir={isRtlText(q.question_text) ? 'rtl' : 'ltr'}
                      >
                        <MathText text={q.question_text || ''} as="div" />
                      </div>
                      {q.question_text_en && q.question_text_en.trim() !== (q.question_text || '').trim() && (
                        <div className="font-body text-xs text-ink/70 leading-relaxed text-left" dir="ltr">
                          <MathText text={q.question_text_en} as="div" dir="ltr" />
                        </div>
                      )}
                    </div>

                    {/* Attached Diagram / Visual Figure */}
                    {q.diagram && q.diagram.image_url && (
                      <div className="p-3 bg-bg border border-border/80 rounded-card flex items-center gap-3">
                        <img
                          src={resolveImageUrl(q.diagram.image_url)}
                          alt={q.diagram.caption || 'Question Diagram'}
                          className="w-16 h-16 object-contain rounded bg-surface border border-border/60 p-1 flex-shrink-0"
                          onError={(e) => {
                            const currentSrc = (e.currentTarget as HTMLImageElement).src;
                            if (!currentSrc.includes(':8000') && q.diagram?.image_url?.startsWith('/')) {
                              (e.currentTarget as HTMLImageElement).src = `http://127.0.0.1:8000${q.diagram.image_url}`;
                            }
                          }}
                        />
                        <div className="text-xs space-y-0.5">
                          <span className="font-heading font-semibold text-ink block">
                            {q.diagram.title || q.diagram.caption || 'Attached Diagram Figure'}
                          </span>
                          {q.diagram.caption && (
                            <span className="font-mono text-[10px] text-ink/60">
                              {q.diagram.caption}
                            </span>
                          )}
                        </div>
                      </div>
                    )}

                    {q.options && Object.keys(q.options).length > 0 && (
                      <div className="grid grid-cols-2 gap-2 pt-1">
                        {Object.entries(q.options).map(([optKey, optVal]) => {
                          const enOpt = (q.options_en?.[optKey] || '').trim();
                          const showEnOpt = Boolean(enOpt && enOpt !== String(optVal).trim());
                          return (
                            <div key={optKey} className="p-2.5 rounded-card border border-border/80 bg-bg text-xs flex items-baseline gap-2">
                              <span className="font-mono font-bold text-forest shrink-0">({optKey})</span>
                              <div className="min-w-0 flex-1 space-y-0.5">
                                <MathText text={optVal} as="div" dir={isRtlText(optVal) ? 'rtl' : 'ltr'} className={`text-ink/80 ${isRtlText(optVal) ? 'text-right' : ''}`} />
                                {showEnOpt && (
                                  <MathText text={enOpt} as="div" dir="ltr" className="text-[11px] text-ink/65 text-left" />
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}

        {questions.length === 0 && (
          <div
            id="tablet-empty-review-state"
            className="bg-surface border-2 border-dashed border-border rounded-card p-10 text-center space-y-3"
          >
            <div className="text-3xl">📝</div>
            <h3 className="font-heading font-bold text-lg text-ink">
              All candidate questions have been removed
            </h3>
            <p className="text-xs text-ink/65 max-w-md mx-auto">
              You can re-query the question bank with different constraint parameters or topic coverage.
            </p>
            <Link
              to={`/papers/${paperId}/configure`}
              className="inline-flex items-center justify-center gap-1.5 px-6 py-2.5 rounded-pill bg-forest text-white text-xs font-heading font-semibold hover:bg-forest/90 transition-colors min-h-[44px]"
            >
              <span>Reconfigure Questions</span>
              <span>→</span>
            </Link>
          </div>
        )}
      </div>

      {/* Question Replace Modal */}
      <QuestionReplaceModal
        isOpen={Boolean(replacingQuestion)}
        onClose={() => setReplacingQuestion(null)}
        targetQuestion={replacingQuestion?.question || null}
        targetIndex={replacingQuestion?.index}
        existingQuestionIds={questions.map((q) => q.id)}
        onSelectReplacement={handleReplaceQuestion}
      />
    </div>
  );
};
