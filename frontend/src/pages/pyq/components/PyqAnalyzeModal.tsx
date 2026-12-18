import React, { useState } from 'react';
import { Sparkles, X, Loader2, AlertCircle, BookOpen, Database } from 'lucide-react';
import { formatFriendlyApiError, pyqApi, type PyqAnalysisReport } from '../../../api/pyq';
import { useToast } from '../../../context/ToastContext';
import { PyqMetadataFields } from './PyqMetadataFields';
import { parseSchoolStandard } from '../../../constants/educationData';

interface PyqAnalyzeModalProps {
  isOpen: boolean;
  isSuperAdmin: boolean;
  defaultBoard?: string;
  defaultStandard?: string;
  defaultSubject?: string;
  existingBoards?: string[];
  existingStandards?: string[];
  existingSubjects?: string[];
  existingMediums?: string[];
  instituteStandards?: string[];
  onClose: () => void;
  onAnalyzed: (report: PyqAnalysisReport) => void;
}

export const PyqAnalyzeModal: React.FC<PyqAnalyzeModalProps> = (props) => {
  if (!props.isOpen) return null;
  return <PyqAnalyzeModalContent {...props} />;
};

const PyqAnalyzeModalContent: React.FC<PyqAnalyzeModalProps> = ({
  isSuperAdmin,
  defaultBoard = 'CBSE',
  defaultStandard = 'Class 10',
  defaultSubject = '',
  existingBoards = [],
  existingStandards = [],
  existingSubjects = [],
  existingMediums = [],
  instituteStandards,
  onClose,
  onAnalyzed,
}) => {
  const toast = useToast();
  const [board, setBoard] = useState(defaultBoard || 'CBSE');
  const [standard, setStandard] = useState<string>(String(defaultStandard || 'Class 10'));
  const [subject, setSubject] = useState(defaultSubject || '');
  const [medium, setMedium] = useState('English');
  const [title, setTitle] = useState('');
  const [includeGlobalStock, setIncludeGlobalStock] = useState(true);
  const [enrichWithTextbook, setEnrichWithTextbook] = useState(true);
  const [publishNow, setPublishNow] = useState(true);
  const [isGlobalReport, setIsGlobalReport] = useState(isSuperAdmin);
  const [isRunning, setIsRunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleAnalyze = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (!board.trim()) {
      setErrorMsg('Please select or enter the education board.');
      return;
    }
    const cleanLevel = standard.trim();
    if (!cleanLevel) {
      setErrorMsg('Please select or enter a Class, Semester, or Exam level.');
      return;
    }
    if (!subject.trim()) {
      setErrorMsg('Subject is required.');
      return;
    }
    const parsedStd = parseSchoolStandard(cleanLevel);
    const normalizedInstitute = (instituteStandards || []).map((x) => x.trim().toLowerCase());
    const canPublishCurrent =
      isSuperAdmin ||
      instituteStandards === undefined ||
      normalizedInstitute.includes(cleanLevel.toLowerCase()) ||
      (parsedStd !== null && normalizedInstitute.includes(`class ${parsedStd}`));

    setIsRunning(true);
    try {
      const report = await pyqApi.analyzePapers({
        board: board.trim() || 'CBSE',
        standard: parsedStd,
        academic_level: parsedStd !== null ? `Class ${parsedStd}` : cleanLevel,
        subject: subject.trim(),
        medium: medium.trim() || 'English',
        title: title.trim() || undefined,
        include_global_stock: includeGlobalStock,
        enrich_with_textbook: enrichWithTextbook,
        is_global: isSuperAdmin && isGlobalReport,
        status: canPublishCurrent && publishNow ? 'PUBLISHED' : 'DRAFT',
      });
      if (report.status === 'DRAFT' && report.publish_blocked_reason) {
        toast.info(report.publish_blocked_reason);
      } else {
        toast.success(`Analyzed ${report.papers_analyzed_count} papers (${report.total_questions_analyzed} questions)!`);
      }
      onAnalyzed(report);
      onClose();
    } catch (err: any) {
      const msg = formatFriendlyApiError(
        err,
        'We could not complete the analysis right now. Please try again in a moment.'
      );
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setIsRunning(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-ink/40 backdrop-blur-xs animate-fade-in">
      <div className="bg-surface border border-border rounded-2xl max-w-lg w-full max-h-[92vh] flex flex-col shadow-float overflow-hidden">
        <div className="p-4 sm:p-5 border-b border-border flex items-center justify-between bg-surface-muted/30">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-forest/10 border border-forest/20 flex items-center justify-center text-forest">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-heading font-bold text-sm text-ink">
                Analyze Past Papers & Generate Notes
              </h3>
              <p className="text-[11px] text-ink/60">
                Computes topic repeat frequency and synthesizes key revision points.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-ink/40 hover:text-ink hover:bg-surface-muted cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleAnalyze} className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
          {errorMsg && (
            <div className="p-3 rounded-card bg-ember/10 border border-ember/25 text-ember text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
          )}

          <PyqMetadataFields
            idPrefix="pyq-analyze"
            board={board}
            onBoardChange={setBoard}
            standard={standard}
            onStandardChange={setStandard}
            subject={subject}
            onSubjectChange={setSubject}
            medium={medium}
            onMediumChange={setMedium}
            existingBoards={existingBoards}
            existingStandards={existingStandards}
            existingSubjects={existingSubjects}
            existingMediums={existingMediums}
            disabled={isRunning}
          />

          <div className="space-y-1">
            <label className="text-[11px] font-heading font-semibold text-ink">
              Report Title (Optional)
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Auto-generated if left blank"
              className="w-full px-3 py-2 rounded-card bg-bg border border-border text-xs focus:border-forest focus:outline-none"
            />
          </div>

          <div className="space-y-2">
            <label className="flex items-center justify-between gap-3 p-3 rounded-card border border-border bg-surface-muted/40 cursor-pointer">
              <div className="flex items-center gap-2">
                <Database className="w-4 h-4 text-forest shrink-0" />
                <div>
                  <span className="block text-xs font-heading font-semibold text-ink">
                    Include Global Board Paper Stock
                  </span>
                  <span className="block text-[10px] text-ink/60">
                    Combine platform-seeded board papers with your school's uploaded papers.
                  </span>
                </div>
              </div>
              <input
                type="checkbox"
                checked={includeGlobalStock}
                onChange={(e) => setIncludeGlobalStock(e.target.checked)}
                className="accent-forest w-4 h-4"
              />
            </label>

            <label className="flex items-center justify-between gap-3 p-3 rounded-card border border-border bg-surface-muted/40 cursor-pointer">
              <div className="flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-ember shrink-0" />
                <div>
                  <span className="block text-xs font-heading font-semibold text-ink">
                    Enrich Notes from Ingested Textbooks
                  </span>
                  <span className="block text-[10px] text-ink/60">
                    Pull full definitions & formulas if matching textbooks are in the system.
                  </span>
                </div>
              </div>
              <input
                type="checkbox"
                checked={enrichWithTextbook}
                onChange={(e) => setEnrichWithTextbook(e.target.checked)}
                className="accent-forest w-4 h-4"
              />
            </label>

            {(() => {
              const cleanLvl = standard.trim();
              const pStd = parseSchoolStandard(cleanLvl);
              const normInst = (instituteStandards || []).map((x) => x.trim().toLowerCase());
              const classAllowed =
                isSuperAdmin ||
                instituteStandards === undefined ||
                (cleanLvl !== '' && normInst.includes(cleanLvl.toLowerCase())) ||
                (pStd !== null && normInst.includes(`class ${pStd}`));
              return (
                <label className={`flex items-center justify-between gap-3 p-3 rounded-card border border-border bg-surface-muted/40 ${classAllowed ? 'cursor-pointer' : 'opacity-75'}`}>
                  <div>
                    <span className="block text-xs font-heading font-semibold text-ink">
                      Publish Immediately to Students
                    </span>
                    <span className="block text-[10px] text-ink/60">
                      {classAllowed
                        ? 'Uncheck to save as Draft so teachers can edit summary notes before publishing.'
                        : `${cleanLvl || 'This level'} is not set up in your institute yet — notes will save as Draft only.`}
                    </span>
                  </div>
                  <input
                    type="checkbox"
                    checked={classAllowed && publishNow}
                    disabled={!classAllowed}
                    onChange={(e) => setPublishNow(e.target.checked)}
                    className="accent-forest w-4 h-4"
                  />
                </label>
              );
            })()}

            {isSuperAdmin && (
              <label className="flex items-center justify-between gap-3 p-3 rounded-card border border-border bg-surface-muted/40 cursor-pointer">
                <div>
                  <span className="block text-xs font-heading font-semibold text-ink">
                    Publish as Global Reference Report
                  </span>
                  <span className="block text-[10px] text-ink/60">
                    Available to all enabled institutions.
                  </span>
                </div>
                <input
                  type="checkbox"
                  checked={isGlobalReport}
                  onChange={(e) => setIsGlobalReport(e.target.checked)}
                  className="accent-forest w-4 h-4"
                />
              </label>
            )}
          </div>

          <div className="pt-3 border-t border-border flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              disabled={isRunning}
              className="px-4 py-2 text-xs font-heading font-semibold rounded-pill border border-border hover:bg-surface-muted cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isRunning}
              className="px-5 py-2 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90 active:scale-95 transition-all cursor-pointer disabled:opacity-50 inline-flex items-center gap-1.5"
            >
              {isRunning ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Analyzing & Generating...</span>
                </>
              ) : (
                <span>Generate Insights & Notes</span>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
