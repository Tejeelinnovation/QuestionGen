import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { papersApi } from '../../../api/papers';
import type { PaperPrintData } from '../../../types';
import { Printer, ChevronLeft, FileDown, FileText, Download, Edit3 } from 'lucide-react';
import { EditPaperTitleSubjectModal } from '../../papers/components/EditPaperTitleSubjectModal';
import { formatFriendlyVersionName } from '../../../utils/versionLabelUtils';
import { PrintablePaperSheet } from '../../../components/papers/PrintablePaperSheet';
import { PaperWorkflowNavMobile } from './components/PaperWorkflowNavMobile';
import { Skeleton } from '../../../components/ui/skeleton';

export const PrintViewPageMobile: React.FC = () => {
  const { id, versionId } = useParams<{ id: string; versionId: string }>();
  const paperId = Number(id);
  const vId = Number(versionId);

  const [printData, setPrintData] = useState<PaperPrintData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Blank line configuration
  const [linesPerMark, setLinesPerMark] = useState<number>(2);
  const [questionLineOverrides, setQuestionLineOverrides] = useState<Record<number, number>>({});
  const [isExportingDocx, setIsExportingDocx] = useState(false);
  const [isExportingKey, setIsExportingKey] = useState(false);
  const [exportingPdfTarget, setExportingPdfTarget] = useState<'paper' | 'answer-key' | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);

  useEffect(() => {
    const loadPrintData = async () => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const data = await papersApi.getPrintLayout(paperId, vId);
        setPrintData(data);
      } catch (err: any) {
        setErrorMessage(
          err.response?.data?.detail || 'Failed to load printable test sheet.'
        );
      } finally {
        setIsLoading(false);
      }
    };

    if (paperId && vId) {
      loadPrintData();
    }
  }, [paperId, vId]);

  // Set document.title so browser "Save as PDF" defaults to the actual paper name
  useEffect(() => {
    if (printData?.title) {
      const originalTitle = document.title;
      let rawTitle = printData.title.trim();
      if (rawTitle.includes('---') || /\[page\s*\d+\]/i.test(rawTitle)) {
        const subjectPrefix = rawTitle.split(':')[0].trim();
        rawTitle = subjectPrefix && !subjectPrefix.includes('-') ? `${subjectPrefix} Exam Paper` : 'Exam Paper';
      }
      const safeTitle = rawTitle.replace(/[\\/:*?"<>|]/g, ' ');
      const friendly = formatFriendlyVersionName(printData);
      document.title = `${safeTitle}_${friendly.fileSlug}`;

      return () => {
        document.title = originalTitle;
      };
    }
  }, [printData]);


  const handleExportDocx = async (target: 'paper' | 'answer-key' = 'paper') => {
    try {
      if (target === 'answer-key') setIsExportingKey(true);
      else setIsExportingDocx(true);

      await papersApi.exportDocx(paperId, vId, {
        target,
        linesPerMark,
        overrides: questionLineOverrides,
      });
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to generate Microsoft Word (.docx) file.');
    } finally {
      setIsExportingDocx(false);
      setIsExportingKey(false);
    }
  };

  const handleExportPdf = async (target: 'paper' | 'answer-key' = 'paper') => {
    if (exportingPdfTarget !== null) return;
    setExportingPdfTarget(target);
    try {
      await papersApi.exportVersionPdf(paperId, vId, {
        target,
        linesPerMark,
        overrides: questionLineOverrides,
      });
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to generate PDF file.');
    } finally {
      setExportingPdfTarget(null);
    }
  };

  const handleOverrideChange = (questionId: number, lines: number) => {
    setQuestionLineOverrides((prev) => ({
      ...prev,
      [questionId]: lines,
    }));
  };

  if (isLoading) {
    return (
      <div className="space-y-4 font-body py-4" aria-hidden="true">
        <div className="flex items-center justify-between">
          <Skeleton className="h-5 w-36" radius="sm" />
          <Skeleton className="h-8 w-24" radius="pill" />
        </div>
        <div className="bg-surface border border-border rounded-card p-5 shadow-card space-y-4 min-h-[350px]">
          <div className="text-center space-y-2 pb-4 border-b border-border/70">
            <Skeleton className="h-6 w-3/4 mx-auto" radius="sm" />
            <Skeleton className="h-3.5 w-1/2 mx-auto" radius="sm" />
          </div>
          <div className="space-y-3 pt-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="space-y-1.5">
                <Skeleton className="h-3.5 w-full" radius="sm" />
                <Skeleton className="h-3.5 w-4/5" radius="sm" />
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (errorMessage || !printData) {
    return (
      <div className="space-y-4 font-body">
        <Link
          to={`/papers/${paperId}/versions/${vId}`}
          className="inline-flex items-center gap-1 text-xs font-heading font-semibold text-forest hover:underline"
        >
          <ChevronLeft className="w-4 h-4" />
          <span>Back</span>
        </Link>
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3 text-xs font-medium">
          {errorMessage || 'Print data not available.'}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4 font-body pb-12">
      <div className="print:hidden">
        <PaperWorkflowNavMobile
          currentStep="print"
          paperId={paperId}
          paperTitle={printData.title}
          backTo={`/papers/${paperId}/versions/${vId}`}
        />
      </div>

      {/* ── Mobile Non-Printed Control Bar (print:hidden) ── */}
      <div className="print:hidden space-y-3">
        {/* Top Action Row */}
        <div className="flex items-center justify-between gap-2">
          <Link
            to={`/papers/${paperId}/versions/${vId}`}
            className="inline-flex items-center gap-1 text-xs font-heading font-semibold text-forest hover:underline min-h-[40px] px-1"
          >
            <ChevronLeft className="w-4 h-4" />
            <span>Version Detail</span>
          </Link>

          <button
            type="button"
            id="mobile-trigger-print-btn"
            onClick={() => window.print()}
            className="py-2 px-3.5 rounded-pill bg-ink text-white font-heading font-semibold text-xs active:scale-95 transition-all flex items-center gap-1.5 shadow-sm min-h-[40px] cursor-pointer"
          >
            <Printer className="w-3.5 h-3.5" />
            <span>Print / PDF</span>
          </button>
        </div>

        {/* Document Title & Subject Quick Bar */}
        <div className="p-2.5 rounded-card bg-surface border border-border flex items-center justify-between gap-2 text-xs shadow-2xs">
          <div className="min-w-0">
            <span className="font-heading font-semibold text-ink block truncate">
              {printData.title || 'Exam Paper'}
            </span>
            <span className="text-[10px] text-ink/60 font-mono">
              {formatFriendlyVersionName(printData).displayName} • Subject: {printData.subjects && printData.subjects.length > 0 ? printData.subjects[0] : 'General'}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setIsEditModalOpen(true)}
            className="px-2.5 py-1 text-xs font-heading font-semibold rounded-pill border border-border bg-bg text-ink/80 hover:text-ink shrink-0 inline-flex items-center gap-1 cursor-pointer min-h-[34px]"
            title="Modify title and subject"
          >
            <Edit3 className="w-3 h-3 text-forest" />
            <span>Edit</span>
          </button>
        </div>

        {/* Direct PDF Export Buttons */}
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={() => void handleExportPdf('paper')}
            disabled={exportingPdfTarget !== null}
            id="mobile-export-pdf-btn"
            className="py-2 px-3 rounded-card bg-forest text-white active:scale-95 transition-all text-xs font-heading font-semibold flex items-center justify-center gap-1.5 min-h-[42px] disabled:opacity-50 cursor-pointer shadow-xs"
          >
            <FileDown className="w-3.5 h-3.5 shrink-0" />
            <span className="truncate">
              {exportingPdfTarget === 'paper' ? 'Building PDF...' : 'Download PDF'}
            </span>
          </button>

          <button
            type="button"
            onClick={() => void handleExportPdf('answer-key')}
            disabled={exportingPdfTarget !== null}
            id="mobile-export-key-pdf-btn"
            className="py-2 px-3 rounded-card border border-forest/35 bg-forest/10 text-forest active:scale-95 transition-all text-xs font-heading font-semibold flex items-center justify-center gap-1.5 min-h-[42px] disabled:opacity-50 cursor-pointer shadow-xs"
          >
            <Download className="w-3.5 h-3.5 shrink-0" />
            <span className="truncate">
              {exportingPdfTarget === 'answer-key' ? 'Building...' : 'Key PDF'}
            </span>
          </button>
        </div>

        {/* Word (.docx) & Answer Key Export Buttons */}
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={() => handleExportDocx('paper')}
            disabled={isExportingDocx}
            id="mobile-export-docx-btn"
            className="py-2 px-3 rounded-card border border-indigo-200 bg-indigo-50 text-indigo-700 active:scale-95 transition-all text-xs font-heading font-semibold flex items-center justify-center gap-1.5 min-h-[42px] disabled:opacity-50 cursor-pointer shadow-xs"
          >
            <FileText className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
            <span className="truncate">{isExportingDocx ? 'Generating...' : 'Word (.docx)'}</span>
          </button>

          <button
            type="button"
            onClick={() => handleExportDocx('answer-key')}
            disabled={isExportingKey}
            id="mobile-export-key-docx-btn"
            className="py-2 px-3 rounded-card border border-emerald-200 bg-emerald-50 text-emerald-700 active:scale-95 transition-all text-xs font-heading font-semibold flex items-center justify-center gap-1.5 min-h-[42px] disabled:opacity-50 cursor-pointer shadow-xs"
          >
            <Download className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
            <span className="truncate">{isExportingKey ? 'Generating...' : 'Answer Key'}</span>
          </button>
        </div>

        {/* Universal Answer Lines Selector */}
        <div className="p-3 rounded-card bg-surface border border-border text-xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-heading font-bold text-ink text-xs">
              Universal Answer Lines:
            </span>
            {Object.keys(questionLineOverrides).length > 0 && (
              <button
                type="button"
                onClick={() => setQuestionLineOverrides({})}
                className="text-[11px] text-forest underline font-medium cursor-pointer"
              >
                Clear {Object.keys(questionLineOverrides).length} override{Object.keys(questionLineOverrides).length === 1 ? '' : 's'}
              </button>
            )}
          </div>

          <div className="grid grid-cols-6 gap-1 bg-surface-muted/50 p-1 rounded-card border border-border/60">
            {[0, 1, 2, 3, 4, 5].map((count) => (
              <button
                key={count}
                type="button"
                onClick={() => setLinesPerMark(count)}
                className={`py-1.5 text-center text-xs font-medium rounded transition-colors cursor-pointer ${
                  linesPerMark === count
                    ? 'bg-ink text-white font-bold shadow-xs'
                    : 'text-ink/70 hover:bg-surface'
                }`}
              >
                {count === 0 ? '0' : `${count}/m`}
              </button>
            ))}
          </div>
          <p className="text-[10px] text-ink/50 leading-tight">
            Sets lines per mark for written questions. Tap &quot;+&quot; or &quot;−&quot; on any question card below to customize individually.
          </p>
        </div>
      </div>

      {/* ── Formal Printable Examination Paper (Identical across all devices) ── */}
      <PrintablePaperSheet
        printData={printData}
        linesPerMark={linesPerMark}
        questionLineOverrides={questionLineOverrides}
        onOverrideChange={handleOverrideChange}
        interactive={true}
      />
      {printData && (
        <EditPaperTitleSubjectModal
          isOpen={isEditModalOpen}
          onClose={() => setIsEditModalOpen(false)}
          paperId={paperId}
          initialTitle={printData.title}
          initialSubject={printData.subjects && printData.subjects.length > 0 ? printData.subjects[0] : ''}
          onSaved={(newTitle, newSubj) => {
            setPrintData((prev) => (prev ? {
              ...prev,
              title: newTitle,
              subjects: newSubj ? [newSubj] : prev.subjects,
            } : null));
          }}
        />
      )}
    </div>
  );
};
