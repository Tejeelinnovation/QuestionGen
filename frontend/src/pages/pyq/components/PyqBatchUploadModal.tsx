import React, { useState } from 'react';
import { UploadCloud, X, FileText, Trash2, AlertCircle, CheckCircle2, Loader2, Database, Layers } from 'lucide-react';
import { pyqApi, type BatchUploadResult } from '../../../api/pyq';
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
  onClose: () => void;
  onUploaded: () => void;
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
  onClose,
  onUploaded,
}) => {
  const toast = useToast();
  const [board, setBoard] = useState('CBSE');
  const [standard, setStandard] = useState<string>('10');
  const [subject, setSubject] = useState('');
  const [medium, setMedium] = useState('English');
  const [isGlobal, setIsGlobal] = useState<boolean>(isSuperAdmin);
  const [combineImages, setCombineImages] = useState<boolean>(true);
  const [items, setItems] = useState<QueuedFileItem[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<BatchUploadResult | null>(null);

  if (!isOpen) return null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(e.target.files || []);
    if (!selected.length) return;
    const next = selected.slice(0, 10).map((f) => ({
      file: f,
      year: inferYearFromName(f.name),
    }));
    setItems((prev) => [...prev, ...next].slice(0, 10));
    setResult(null);
    setErrorMsg(null);
    e.target.value = '';
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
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

    const imageCount = items.filter((it) => /\.(jpe?g|png|webp)$/i.test(it.file.name)).length;

    setIsSubmitting(true);
    try {
      const fd = new FormData();
      fd.append('board', board.trim() || 'CBSE');
      fd.append('standard', String(parsedStandard));
      fd.append('subject', subject.trim());
      fd.append('medium', medium.trim() || 'English');
      fd.append('is_global', String(isGlobal && isSuperAdmin));
      fd.append('combine_images', String(imageCount >= 2 && combineImages));
      fd.append('years', JSON.stringify(items.map((it) => it.year)));
      items.forEach((it) => fd.append('files', it.file));

      const res = await pyqApi.uploadBatch(fd);
      setResult(res);
      if (res.created_count > 0) {
        toast.success(`Extracted ${res.created_count} past paper(s) into JSON stock.`);
        onUploaded();
      } else if (res.skipped_duplicates.length > 0) {
        toast.info('Uploaded papers were already present in stock (duplicates skipped).');
      }
      if (res.errors.length === 0 && res.created_count > 0) {
        setItems([]);
      }
    } catch (err: any) {
      const msg = err.response?.data?.detail || 'Failed to extract past papers.';
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setIsSubmitting(false);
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
                Batch Upload Past Year Papers
              </h3>
              <p className="text-[11px] text-ink/60">
                Question JSON saved to DB; diagrams &amp; tables streamed to Google Drive.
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
          {errorMsg && (
            <div className="p-3 rounded-card bg-ember/10 border border-ember/25 text-ember text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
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

          <div className="pt-3 border-t border-border flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="px-4 py-2 text-xs font-heading font-semibold rounded-pill border border-border hover:bg-surface-muted cursor-pointer"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={isSubmitting || items.length === 0}
              className="px-5 py-2 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90 active:scale-95 transition-all cursor-pointer disabled:opacity-50 inline-flex items-center gap-1.5"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Extracting JSON...</span>
                </>
              ) : (
                <span>Extract & Save ({items.length})</span>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
