import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { papersApi } from '../../api/papers';
import type { PaperPrintData } from '../../types';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { PrintViewPageTablet } from '../tablet/papers/PrintViewPageTablet';
import { PrintViewPageMobile } from '../mobile/papers/PrintViewPageMobile';

import { PrintablePaperSheet } from '../../components/papers/PrintablePaperSheet';
import { PaperWorkflowNav } from './components/PaperWorkflowNav';

import { FileDown, FileText, Download, Printer, Edit3 } from 'lucide-react';
import { EditPaperTitleSubjectModal } from './components/EditPaperTitleSubjectModal';
import { formatFriendlyVersionName } from '../../utils/versionLabelUtils';
import { Skeleton } from '../../components/ui/skeleton';

const PrintViewPageDesktop: React.FC = () => {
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
          err.response?.data?.detail || 'Failed to generate printable test layout from server.'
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


  const handlePrint = () => {
    window.print();
  };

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
      <div className="max-w-4xl mx-auto py-8 space-y-6 font-body" aria-hidden="true">
        <div className="flex items-center justify-between">
          <Skeleton className="h-5 w-44" radius="sm" />
          <div className="flex gap-2">
            <Skeleton className="h-9 w-28" radius="pill" />
            <Skeleton className="h-9 w-28" radius="pill" />
          </div>
        </div>
        <div className="bg-surface border border-border rounded-card p-8 sm:p-12 shadow-card space-y-6 min-h-[500px]">
          <div className="text-center space-y-2 pb-6 border-b border-border/70">
            <Skeleton className="h-7 w-2/3 mx-auto" radius="sm" />
            <Skeleton className="h-4 w-1/3 mx-auto" radius="sm" />
          </div>
          <div className="space-y-4 pt-4">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="space-y-2">
                <Skeleton className="h-4 w-full" radius="sm" />
                <Skeleton className="h-4 w-5/6" radius="sm" />
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (errorMessage || !printData) {
    return (
      <div className="max-w-4xl mx-auto p-6 space-y-4 font-body">
        {errorMessage && (
          <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
            {errorMessage}
          </div>
        )}
        <Link
          to={`/papers/${paperId}/versions/${vId}`}
          className="text-xs font-heading font-semibold text-forest hover:underline"
        >
          ← Back to Version Detail
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 font-body">
      <div className="print:hidden">
        <PaperWorkflowNav
          currentStep="print"
          paperId={paperId}
          paperTitle={printData.title}
          versionId={vId}
          versionLabel={formatFriendlyVersionName(printData).displayName}
          preferTieredDelivery={Boolean(printData.proficiency_tier)}
        />
      </div>

      {/* ── NON-PRINTED CONTROL BAR (Document-forward framing, print:hidden) ── */}
      <div className="print:hidden bg-surface border border-border rounded-card p-4 sm:p-5 shadow-card space-y-4">
        <div className="flex flex-col gap-3.5">
          <div className="space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="w-2 h-2 rounded-full bg-forest shrink-0" />
              <span className="font-heading font-bold text-base text-ink">
                Official Examination Document
              </span>
              <span className="font-mono text-xs text-ink/55">
                • {formatFriendlyVersionName(printData).displayName}
              </span>
              <button
                type="button"
                onClick={() => setIsEditModalOpen(true)}
                className="ml-1 px-2.5 py-0.5 text-[11px] font-heading font-semibold rounded-pill border border-border bg-bg text-ink/75 hover:text-ink hover:bg-surface-muted transition-colors inline-flex items-center gap-1 cursor-pointer"
                title="Modify examination title or subject before printing/exporting"
              >
                <Edit3 className="w-3 h-3 text-forest" />
                <span>Edit Title / Subject</span>
              </button>
            </div>
            <p className="text-xs text-ink/60">
              Configure blank writing lines and download board-formatted PDF, Word (.docx), or print directly.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border/60">
            <Link
              to={`/papers/${paperId}/versions/${vId}`}
              className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill border border-border bg-bg text-ink/80 hover:text-ink hover:bg-surface-muted transition-colors"
            >
              ← Version Detail
            </Link>

            <Link
              to={`/papers/${paperId}`}
              className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill border border-border bg-bg text-ink/80 hover:border-forest hover:text-forest transition-colors"
            >
              All Versions
            </Link>

            {/* Download Paper PDF */}
            <button
              onClick={() => void handleExportPdf('paper')}
              disabled={exportingPdfTarget !== null}
              id="export-pdf-btn"
              className="px-3.5 py-1.5 text-xs font-heading font-semibold rounded-pill border border-forest bg-forest text-white hover:bg-forest/90 transition-all shadow-xs cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
              title="Download question paper directly as A4 PDF"
            >
              <FileDown className="w-3.5 h-3.5" />
              <span>{exportingPdfTarget === 'paper' ? 'Building PDF...' : 'Download PDF'}</span>
            </button>

            {/* Download Answer Key PDF */}
            <button
              onClick={() => void handleExportPdf('answer-key')}
              disabled={exportingPdfTarget !== null}
              id="export-answer-key-pdf-btn"
              className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill border border-forest/35 bg-forest/10 text-forest hover:bg-forest/15 transition-all shadow-xs cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
              title="Download answer key directly as A4 PDF"
            >
              <Download className="w-3.5 h-3.5" />
              <span>{exportingPdfTarget === 'answer-key' ? 'Building Key...' : 'Key PDF'}</span>
            </button>

            {/* Export Word (.docx) */}
            <button
              onClick={() => handleExportDocx('paper')}
              disabled={isExportingDocx}
              id="export-docx-btn"
              className="px-3.5 py-1.5 text-xs font-heading font-semibold rounded-pill border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition-all shadow-xs cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
              title="Download editable Microsoft Word document with writing lines"
            >
              <FileText className="w-3.5 h-3.5 text-indigo-600" />
              <span>{isExportingDocx ? 'Generating Word...' : 'Download Word (.docx)'}</span>
            </button>

            {/* Export Answer Key (.docx) */}
            <button
              onClick={() => handleExportDocx('answer-key')}
              disabled={isExportingKey}
              id="export-answer-key-docx-btn"
              className="px-3 py-1.5 text-xs font-heading font-semibold rounded-pill border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 transition-all shadow-xs cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
              title="Download teacher solution scheme Word document"
            >
              <Download className="w-3.5 h-3.5 text-emerald-600" />
              <span>{isExportingKey ? 'Generating Key...' : 'Answer Key (.docx)'}</span>
            </button>

            {/* Print / Save PDF */}
            <button
              onClick={handlePrint}
              id="trigger-print-btn"
              className="px-4 py-1.5 text-xs font-heading font-semibold rounded-pill bg-ink text-white hover:bg-ink/90 transition-all shadow-sm cursor-pointer flex items-center gap-1.5"
            >
              <Printer className="w-3.5 h-3.5" />
              <span>Print / PDF</span>
            </button>
          </div>
        </div>

        {/* Universal Blank Lines Control Row */}
        <div className="pt-3 border-t border-border flex flex-wrap items-center justify-between gap-3 text-xs bg-bg/50 p-2.5 rounded-card">
          <div className="flex items-center gap-2">
            <span className="font-heading font-semibold text-ink">Universal Answer Lines:</span>
            <div className="flex items-center border border-border rounded-pill overflow-hidden bg-surface shadow-xs">
              {[0, 1, 2, 3, 4, 5].map((count) => (
                <button
                  key={count}
                  type="button"
                  onClick={() => setLinesPerMark(count)}
                  className={`px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                    linesPerMark === count
                      ? 'bg-ink text-white font-bold'
                      : 'text-ink/70 hover:bg-surface-muted'
                  }`}
                >
                  {count === 0 ? 'Compact (0)' : `${count} / mk`}
                </button>
              ))}
            </div>
            <span className="text-[11px] text-ink/50 font-mono hidden sm:inline">
              (Lines per mark for descriptive questions; MCQs default to 0)
            </span>
          </div>

          {Object.keys(questionLineOverrides).length > 0 && (
            <div className="flex items-center gap-2 text-xs">
              <span className="bg-forest/10 text-forest font-semibold px-2 py-0.5 rounded-pill border border-forest/20 text-[11px]">
                {Object.keys(questionLineOverrides).length} custom override{Object.keys(questionLineOverrides).length === 1 ? '' : 's'}
              </span>
              <button
                type="button"
                onClick={() => setQuestionLineOverrides({})}
                className="text-[11px] text-ink/60 hover:text-ink underline cursor-pointer"
              >
                Clear all overrides
              </button>
            </div>
          )}
        </div>
      </div>

      {/* ── PRINTABLE SHEET: HIGH CONTRAST, FORMAL RESTRAINT ── */}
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

export const PrintViewPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') {
    return <PrintViewPageMobile key="mobile" />;
  }
  if (breakpoint === 'tablet') {
    return <PrintViewPageTablet key="tablet" />;
  }
  return <PrintViewPageDesktop key="desktop" />;
};

