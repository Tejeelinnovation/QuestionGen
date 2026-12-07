import React, { useRef, useState } from 'react';
import { UploadCloud, X, FileText, Trash2, AlertCircle, CheckCircle2, Loader2, Database, Layers, Square, Sparkles } from 'lucide-react';
import { formatFriendlyApiError, pyqApi, type BatchUploadResult, type PastPaperDocument, type PyqAnalysisReport } from '../../../api/pyq';
import { useToast } from '../../../context/ToastContext';
import { PyqMetadataFields } from './PyqMetadataFields';
import { parseStandardValue } from '../../../constants/educationData';

interface PyqBatchUploadModalProps {
  isOpen: boolean;
  isSuperAdmin: boolean;
  existingBoards?: string[];
  existingStandards?: number[];
  existingSubjects?: string[];
  existingMediums?: string[];
  instituteStandards?: number[];
  onClose: () => void;
  onUploaded: () => void;
  onReportGenerated?: (report: PyqAnalysisReport) => void;
}

interface QueuedFileItem {
  file: File;
  year: number;
}

const inferYearFromName = (name: string): number => {
  const m = name.match(/(20[0-2]\d|199\d)/);
  return m ? parseInt(m[1], 10) : 2024;
};

export const PyqBatchUploadModal: React.FC<PyqBatchUploadModalProps> = ({
  isOpen,
  isSuperAdmin,
  existingBoards = [],
  existingStandards = [],
  existingSubjects = [],
  existingMediums = [],
  instituteStandards,
  onClose,
  onUploaded,
  onReportGenerated,
}) => {
  const toast = useToast();
  const isAutoNotesFlow = !isSuperAdmin;
  const [board, setBoard] = useState('CBSE');
  const [standard, setStandard] = useState<string>('10');
  const [subject, setSubject] = useState('');
  const [medium, setMedium] = useState('English');
  const [isGlobal, setIsGlobal] = useState<boolean>(isSuperAdmin);
  const [includeGlobalStock, setIncludeGlobalStock] = useState<boolean>(true);
  const [enrichWithTextbook, setEnrichWithTextbook] = useState<boolean>(true);
  const [publishNow, setPublishNow] = useState<boolean>(true);
  const [combineImages, setCombineImages] = useState<boolean>(true);
  const [items, setItems] = useState<QueuedFileItem[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [progressLabel, setProgressLabel] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<BatchUploadResult | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  if (!isOpen) return null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(e.target.files || []);
    if (!selected.length) return;
    const oversized = selected.filter((f) => f.size > 25 * 1024 * 1024);
    const valid = selected.filter((f) => f.size <= 25 * 1024 * 1024);

    if (valid.length > 0) {
      const next = valid.slice(0, 10).map((f) => ({
        file: f,
        year: inferYearFromName(f.name),
      }));
      setItems((prev) => [...prev, ...next].slice(0, 10));
    }
    setResult(null);
    setErrorMsg(
      oversized.length > 0
        ? `${oversized.map((f) => f.name).join(', ')} exceeds the 25 MB size limit. Please compress or split before uploading.`
        : null
    );
    e.target.value = '';
  };

  const handleStopUpload = () => {
    abortControllerRef.current?.abort();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setResult(null);
    if (!board.trim()) {
      setErrorMsg('Please select or enter the education board.');
      return;
    }
    const parsedStandard = parseStandardValue(standard);
    if (parsedStandard === null) {
      setErrorMsg('Please select a valid Class / Std number (e.g. 8, 9, 10, 11, 12).');
      return;
    }
    if (!subject.trim()) {
      setErrorMsg('Please select or enter the subject name (e.g. Science, Physics, Mathematics).');
      return;
    }
    if (items.length === 0) {
      setErrorMsg('Please select 1 to 10 past-year PDF, DOCX, TXT, or photo files.');
      return;
    }

    const canPublishThisClass =
      isSuperAdmin ||
      instituteStandards === undefined ||
      instituteStandards.includes(parsedStandard);

    const imageCount = items.filter((it) => /\.(jpe?g|png|webp)$/i.test(it.file.name)).length;
    const shouldCombinePhotos = imageCount >= 2 && combineImages;

    const buildFormData = (batchItems: QueuedFileItem[], combineFlag: boolean) => {
      const fd = new FormData();
      fd.append('board', board.trim() || 'CBSE');
      fd.append('standard', String(parsedStandard));
      fd.append('subject', subject.trim());
      fd.append('medium', medium.trim() || 'English');
      fd.append('is_global', String(isGlobal && isSuperAdmin));
      fd.append('combine_images', String(combineFlag));
      fd.append('years', JSON.stringify(batchItems.map((it) => it.year)));
      batchItems.forEach((it) => fd.append('files', it.file));
      return fd;
    };

    setIsSubmitting(true);
    const controller = new AbortController();
    abortControllerRef.current = controller;

    let totalCreated = 0;
    const allSkippedDupes: string[] = [];
    const allErrors: { filename: string; error: string }[] = [];
    const allPapers: PastPaperDocument[] = [];
    const finishedIndices = new Set<number>();

    const batches: { indices: number[]; batchItems: QueuedFileItem[]; combineFlag: boolean }[] = shouldCombinePhotos
      ? [{ indices: items.map((_, i) => i), batchItems: items, combineFlag: true }]
      : items.map((it, idx) => ({ indices: [idx], batchItems: [it], combineFlag: false }));

    let generatedReport: PyqAnalysisReport | null = null;
    let uploadFailed = false;

    try {
      for (let bIdx = 0; bIdx < batches.length; bIdx++) {
        const batch = batches[bIdx];
        const stepPrefix = isAutoNotesFlow ? 'Step 1/2 — ' : '';
        const currentLabel = batch.combineFlag
          ? `${stepPrefix}Combining ${batch.batchItems.length} photos into 1 paper...`
          : `${stepPrefix}Processing file ${bIdx + 1} of ${batches.length}: ${batch.batchItems[0].file.name}`;
        setProgressLabel(currentLabel);

        const res = await pyqApi.uploadBatch(
          buildFormData(batch.batchItems, batch.combineFlag),
          controller.signal
        );

        totalCreated += res.created_count || 0;
        allSkippedDupes.push(...(res.skipped_duplicates || []));
        allPapers.push(...(res.papers || []));

        if (res.errors && res.errors.length > 0) {
          uploadFailed = true;
          allErrors.push(...res.errors);
          setErrorMsg(
            res.halt_reason ||
              `${res.errors[0].filename}: ${res.errors[0].error}`
          );
          break;
        }

        batch.indices.forEach((i) => finishedIndices.add(i));
        if (res.aborted_early) {
          uploadFailed = true;
          setErrorMsg(res.halt_reason || 'Processing stopped early due to a service error.');
          break;
        }
      }

      if (
        isAutoNotesFlow &&
        !uploadFailed &&
        allErrors.length === 0 &&
        (totalCreated > 0 || allSkippedDupes.length > 0)
      ) {
        setProgressLabel('Step 2/2 — Generating Summary Notes & Topic Analysis...');
        generatedReport = await pyqApi.analyzePapers(
          {
            board: board.trim() || 'CBSE',
            standard: parsedStandard,
            subject: subject.trim(),
            medium: medium.trim() || 'English',
            include_global_stock: includeGlobalStock,
            enrich_with_textbook: enrichWithTextbook,
            is_global: false,
            status: canPublishThisClass && publishNow ? 'PUBLISHED' : 'DRAFT',
          },
          controller.signal
        );
      }
    } catch (err: any) {
      uploadFailed = true;
      const friendly = formatFriendlyApiError(
        err,
        isAutoNotesFlow && totalCreated > 0
          ? 'Your papers were saved to My Uploads, but summary notes generation could not finish right now. Please try again in a moment.'
          : 'We could not process the remaining paper(s). Please try again in a moment.'
      );
      const serverErrors = err?.response?.data?.errors;
      if (Array.isArray(serverErrors) && serverErrors.length > 0) {
        allErrors.push(...serverErrors);
      }
      setErrorMsg(friendly);
      toast.error(friendly);
    } finally {
      abortControllerRef.current = null;
      setProgressLabel(null);
      setIsSubmitting(false);

      const summary: BatchUploadResult = {
        created_count: totalCreated,
        skipped_duplicates: allSkippedDupes,
        errors: allErrors,
        papers: allPapers,
      };
      if (totalCreated > 0 || allSkippedDupes.length > 0 || allErrors.length > 0) {
        setResult(summary);
      }

      if (finishedIndices.size > 0) {
        setItems((prev) => prev.filter((_, idx) => !finishedIndices.has(idx)));
      }
      if (generatedReport) {
        if (generatedReport.status === 'DRAFT' && generatedReport.publish_blocked_reason) {
          toast.info(generatedReport.publish_blocked_reason);
        } else {
          toast.success(
            `Saved papers & generated Summary Notes (${generatedReport.total_questions_analyzed} questions analyzed)!`
          );
        }
        onUploaded();
        onReportGenerated?.(generatedReport);
        onClose();
      } else if (totalCreated > 0) {
        toast.success(`Saved ${totalCreated} past paper(s) into stock.`);
        onUploaded();
      } else if (allSkippedDupes.length > 0 && allErrors.length === 0) {
        toast.info('Uploaded papers were already present in stock (duplicates skipped).');
      }
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-ink/40 backdrop-blur-xs animate-fade-in">
      <div className="bg-surface border border-border rounded-2xl max-w-xl w-full max-h-[92vh] flex flex-col shadow-float overflow-hidden">
        <div className="p-4 sm:p-5 border-b border-border flex items-center justify-between bg-surface-muted/30">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-forest/10 border border-forest/20 flex items-center justify-center text-forest">
              <UploadCloud className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-heading font-bold text-sm text-ink">
                {isAutoNotesFlow ? 'Upload Past Papers & Get Summary Notes' : 'Batch Upload Past Year Papers'}
              </h3>
              <p className="text-[11px] text-ink/60">
                {isAutoNotesFlow
                  ? 'Upload 1–10 papers or photos — we extract questions, diagrams, and generate your revision notes automatically.'
                  : 'Question JSON saved to DB; diagrams & tables streamed to Google Drive.'}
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

        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
          {progressLabel && (
            <div className="p-3 rounded-card bg-forest/10 border border-forest/25 text-forest text-xs flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Loader2 className="w-4 h-4 shrink-0 animate-spin" />
                <span className="font-medium truncate">{progressLabel}</span>
              </div>
              <button
                type="button"
                onClick={handleStopUpload}
                className="px-2.5 py-1 rounded-pill border border-ember/40 bg-surface text-ember text-[11px] font-heading font-semibold hover:bg-ember/10 inline-flex items-center gap-1 shrink-0 cursor-pointer"
              >
                <Square className="w-2.5 h-2.5 fill-current" />
                <span>Stop</span>
              </button>
            </div>
          )}

          {errorMsg && (
            <div className="p-3.5 rounded-card bg-ember/10 border border-ember/30 text-ember text-xs space-y-1">
              <div className="flex items-center gap-1.5 font-heading font-bold">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>Upload Stopped — Attention Needed</span>
              </div>
              <p className="text-ink/85 leading-relaxed">{errorMsg}</p>
              {items.length > 0 && !isSubmitting && (
                <p className="text-[11px] text-ink/65">
                  {items.length} remaining file(s) were kept in the queue so you can retry without re-selecting them.
                </p>
              )}
            </div>
          )}

          {result && (
            <div className="p-3 rounded-card bg-forest/10 border border-forest/25 text-xs space-y-1">
              <div className="flex items-center gap-1.5 font-heading font-bold text-forest">
                <CheckCircle2 className="w-4 h-4" />
                <span>
                  Extracted: {result.created_count} • Visuals Saved:{' '}
                  {(result.papers || []).reduce(
                    (acc, p) => acc + (Number(p.extraction_metadata?.visual_count) || 0),
                    0
                  )}{' '}
                  • Duplicates Skipped: {result.skipped_duplicates.length} • Errors: {result.errors.length}
                </span>
              </div>
              {result.errors.map((er, i) => (
                <p key={i} className="text-ember text-[11px]">
                  {er.filename}: {er.error}
                </p>
              ))}
            </div>
          )}

          <PyqMetadataFields
            idPrefix="pyq-upload"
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
            disabled={isSubmitting}
          />

          {isSuperAdmin && (
            <label className="flex items-center justify-between gap-3 p-3 rounded-card border border-border bg-surface-muted/40 cursor-pointer">
              <div className="flex items-center gap-2">
                <Database className="w-4 h-4 text-forest" />
                <div>
                  <span className="block text-xs font-heading font-bold text-ink">
                    Save to Global Board Stock
                  </span>
                  <span className="block text-[10px] text-ink/60">
                    Visible to all institutions enabled for PYQ Analysis.
                  </span>
                </div>
              </div>
              <input
                type="checkbox"
                checked={isGlobal}
                onChange={(e) => setIsGlobal(e.target.checked)}
                className="accent-forest w-4 h-4"
              />
            </label>
          )}

          <label className="block border-2 border-dashed border-border hover:border-forest/60 rounded-card p-5 text-center cursor-pointer bg-bg/60 transition-colors">
            <UploadCloud className="w-6 h-6 text-forest mx-auto mb-1.5" />
            <span className="block font-heading font-bold text-xs text-ink">
              Select up to 10 Past Papers (PDF / DOCX / TXT / Photos)
            </span>
            <span className="block text-[11px] text-ink/55 mt-0.5">
              Supports digital PDFs, scanned PDFs, &amp; mobile photos (.jpg, .png, .webp). Years auto-detect from filenames.
            </span>
            <input
              type="file"
              multiple
              accept=".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp"
              onChange={handleFileChange}
              className="hidden"
            />
          </label>

          {items.filter((it) => /\.(jpe?g|png|webp)$/i.test(it.file.name)).length >= 2 && (
            <label className="flex items-center justify-between gap-3 p-3 rounded-card border border-forest/30 bg-forest/5 cursor-pointer">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-forest shrink-0" />
                <div>
                  <span className="block text-xs font-heading font-bold text-ink">
                    Combine photos into 1 multi-page paper
                  </span>
                  <span className="block text-[10px] text-ink/60">
                    Recommended when uploading multiple page photos of the same exam paper.
                  </span>
                </div>
              </div>
              <input
                type="checkbox"
                checked={combineImages}
                onChange={(e) => setCombineImages(e.target.checked)}
                className="accent-forest w-4 h-4 shrink-0"
              />
            </label>
          )}

          {items.length > 0 && (
              <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
              {items.map((it, idx) => (
                <div
                  key={`${it.file.name}-${idx}`}
                  className="flex items-center justify-between gap-2 p-2.5 rounded-card border border-border bg-surface text-xs"
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <FileText className="w-4 h-4 text-forest shrink-0" />
                    <span className="truncate font-medium text-ink">{it.file.name}</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <input
                      type="number"
                      min={1990}
                      max={2030}
                      value={it.year}
                      onChange={(e) => {
                        const y = parseInt(e.target.value, 10) || 2024;
                        setItems((prev) =>
                          prev.map((row, rIdx) => (rIdx === idx ? { ...row, year: y } : row))
                        );
                      }}
                      className="w-20 px-2 py-1 rounded border border-border bg-bg font-mono text-xs text-center"
                      aria-label="Exam Year"
                    />
                    <button
                      type="button"
                      onClick={() => setItems((prev) => prev.filter((_, rIdx) => rIdx !== idx))}
                      className="p-1 text-ink/40 hover:text-ember cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {isAutoNotesFlow && (
            <div className="space-y-2 pt-1 border-t border-border/70">
              <p className="text-[11px] font-heading font-semibold text-ink/75 flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-forest" />
                Summary Notes Output Options
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-[11px]">
                <label className="flex items-center gap-2 p-2 rounded-card border border-border bg-bg/60 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={includeGlobalStock}
                    onChange={(e) => setIncludeGlobalStock(e.target.checked)}
                    className="accent-forest w-3.5 h-3.5 shrink-0"
                  />
                  <span className="font-medium text-ink">Include Global Stock</span>
                </label>
                <label className="flex items-center gap-2 p-2 rounded-card border border-border bg-bg/60 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={enrichWithTextbook}
                    onChange={(e) => setEnrichWithTextbook(e.target.checked)}
                    className="accent-forest w-3.5 h-3.5 shrink-0"
                  />
                  <span className="font-medium text-ink">Textbook Enrich</span>
                </label>
                <label
                  className={`flex items-center gap-2 p-2 rounded-card border border-border bg-bg/60 ${
                    instituteStandards === undefined ||
                    (() => {
                      const s = parseStandardValue(standard);
                      return s !== null && instituteStandards.includes(s);
                    })()
                      ? 'cursor-pointer'
                      : 'opacity-70'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={
                      publishNow &&
                      (instituteStandards === undefined ||
                        (() => {
                          const s = parseStandardValue(standard);
                          return s !== null && instituteStandards.includes(s);
                        })())
                    }
                    disabled={
                      instituteStandards !== undefined &&
                      (() => {
                        const s = parseStandardValue(standard);
                        return s === null || !instituteStandards.includes(s);
                      })()
                    }
                    onChange={(e) => setPublishNow(e.target.checked)}
                    className="accent-forest w-3.5 h-3.5 shrink-0"
                  />
                  <span className="font-medium text-ink">
                    {instituteStandards !== undefined &&
                    (() => {
                      const s = parseStandardValue(standard);
                      return s !== null && !instituteStandards.includes(s);
                    })()
                      ? 'Draft Only (Class not in institute)'
                      : 'Publish Notes Now'}
                  </span>
                </label>
              </div>
            </div>
          )}

          <div className="pt-3 border-t border-border flex items-center justify-end gap-2">
            {isSubmitting ? (
              <button
                type="button"
                onClick={handleStopUpload}
                className="px-4 py-2 text-xs font-heading font-semibold rounded-pill border border-ember/40 text-ember hover:bg-ember/10 cursor-pointer inline-flex items-center gap-1.5"
              >
                <Square className="w-3 h-3 fill-current" />
                <span>Stop Upload</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 text-xs font-heading font-semibold rounded-pill border border-border hover:bg-surface-muted cursor-pointer"
              >
                Close
              </button>
            )}
            <button
              type="submit"
              disabled={isSubmitting || items.length === 0}
              className="px-5 py-2 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90 active:scale-95 transition-all cursor-pointer disabled:opacity-50 inline-flex items-center gap-1.5"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>{isAutoNotesFlow ? 'Working...' : 'Processing...'}</span>
                </>
              ) : (
                <span>
                  {isAutoNotesFlow
                    ? `Upload & Generate Notes (${items.length})`
                    : `Extract & Save (${items.length})`}
                </span>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
