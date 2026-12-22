import React, { useState, useRef } from 'react';
import { UploadCloud, FileText, CheckCircle2, AlertCircle, X, Sparkles } from 'lucide-react';
import { createIngestionJob, type IngestionJobDetail } from '../../api/ingestion';
import { SearchableSelect } from '../../components/ui/searchable-select';
import { CustomSelect } from '../../components/ui/custom-select';
import {
  ACADEMIC_LEVEL_OPTIONS,
  ALL_EDUCATION_BOARDS,
  parseSchoolStandard,
} from '../../constants/educationData';

interface UploadDocumentModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: (job: IngestionJobDetail) => void;
}

export const UploadDocumentModal: React.FC<UploadDocumentModalProps> = ({
  isOpen,
  onClose,
  onSuccess,
}) => {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [subject, setSubject] = useState('');
  const [academicLevel, setAcademicLevel] = useState<string>('');
  const [board, setBoard] = useState('');
  const [documentKind, setDocumentKind] = useState<string>('AUTO');
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);

  // Reset form whenever modal opens or closes
  React.useEffect(() => {
    if (isOpen) {
      setFile(null);
      setTitle('');
      setSubject('');
      setAcademicLevel('');
      setBoard('');
      setDocumentKind('AUTO');
      setError(null);
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const selected = e.target.files[0];
      if (!selected.name.toLowerCase().endsWith('.pdf')) {
        setError('Please upload a valid PDF document.');
        return;
      }
      setFile(selected);
      setError(null);
      // Automatically update the title to the newly chosen file name
      const cleanTitle = selected.name.replace(/\.[^/.]+$/, '').replace(/_/g, ' ');
      setTitle(cleanTitle);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setError('Please select a PDF file to upload.');
      return;
    }
    if (!title.trim()) {
      setError('Please enter a title for the document.');
      return;
    }

    setIsUploading(true);
    setError(null);

    const formData = new FormData();
    formData.append('source_file', file);
    formData.append('title', title.trim());
    if (subject.trim()) {
      formData.append('subject', subject.trim());
    }
    if (academicLevel.trim()) {
      formData.append('academic_level', academicLevel.trim());
      const parsedStd = parseSchoolStandard(academicLevel);
      if (parsedStd !== null) {
        formData.append('standard', String(parsedStd));
      }
    }
    if (board) {
      formData.append('board', board);
    }
    if (documentKind && documentKind !== 'AUTO') {
      formData.append('document_kind', documentKind);
    }

    const isMobile = window.innerWidth < 768;
    const isTablet = window.innerWidth >= 768 && window.innerWidth < 1024;
    const clientDevice = isMobile ? 'Mobile' : isTablet ? 'Tablet' : 'Desktop';
    formData.append('client_device', clientDevice);

    try {
      const job = await createIngestionJob(formData);
      setIsUploading(false);
      onSuccess(job);
      onClose();
    } catch (err: any) {
      setIsUploading(false);
      setError(err?.response?.data?.detail || err?.message || 'Failed to upload document.');
    }
  };

  const isNonEducational = ['NEWSPAPER', 'MAGAZINE', 'OTHER'].includes(documentKind);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-3 sm:p-4 overflow-y-auto">
      <div className="relative w-full max-w-xl bg-surface border border-border rounded-xl sm:rounded-2xl shadow-2xl p-4 sm:p-8 animate-in fade-in zoom-in-95 duration-200 my-auto">
        <button
          onClick={onClose}
          disabled={isUploading}
          className="absolute top-3.5 right-3.5 sm:top-5 sm:right-5 p-1 text-ink/40 hover:text-ink transition-colors cursor-pointer"
          aria-label="Close"
        >
          <X className="w-5 h-5" />
        </button>

        <div className="flex items-center gap-3 mb-5 pr-8">
          <div className="w-9 h-9 sm:w-10 sm:h-10 rounded-xl bg-forest/10 border border-forest/20 flex items-center justify-center text-forest shrink-0">
            <UploadCloud className="w-4 h-4 sm:w-5 sm:h-5" />
          </div>
          <div className="min-w-0">
            <h2 className="text-base sm:text-lg font-heading font-bold text-ink truncate">Upload Document for Dataset</h2>
            <p className="text-[11px] sm:text-xs text-ink/60 line-clamp-1">
              Extract multi-column text, formulas in LaTeX, and diagrams for AI training.
            </p>
          </div>
        </div>

        {error && (
          <div className="mb-5 p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* File Drag & Drop Zone */}
          <div
            onClick={() => fileInputRef.current?.click()}
            className={`border-2 border-dashed rounded-xl p-5 text-center cursor-pointer transition-all ${
              file
                ? 'border-forest bg-forest/5'
                : 'border-border hover:border-forest/40 hover:bg-surface-muted'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf"
              onChange={handleFileChange}
              className="hidden"
            />
            {file ? (
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <FileText className="w-7 h-7 text-forest shrink-0" />
                  <div className="text-left truncate">
                    <p className="text-sm font-heading font-bold text-ink truncate">{file.name}</p>
                    <p className="text-xs text-ink/50">{(file.size / (1024 * 1024)).toFixed(2)} MB</p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      if (fileInputRef.current) {
                        fileInputRef.current.value = '';
                        fileInputRef.current.click();
                      }
                    }}
                    className="px-2.5 py-1 text-xs rounded-lg border border-border bg-surface hover:bg-surface-muted text-ink/70 font-semibold"
                  >
                    Change File
                  </button>
                  <CheckCircle2 className="w-5 h-5 text-forest" />
                </div>
              </div>
            ) : (
              <div className="space-y-1">
                <UploadCloud className="w-8 h-8 text-ink/40 mx-auto" />
                <p className="text-xs font-heading font-semibold text-ink">Click to select PDF or drag and drop</p>
                <p className="text-[11px] text-ink/50">Supports Textbooks, Papers, Newspapers, and Notes up to 100MB</p>
              </div>
            )}
          </div>

          {/* Title */}
          <div>
            <label className="block text-xs font-heading font-semibold text-ink/80 mb-1">
              Document Title *
            </label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. NCERT Class 10 Mathematics or The Times of India"
              className="w-full px-3.5 py-2 text-xs rounded-xl border border-border bg-surface text-ink focus:outline-none focus:border-forest"
            />
          </div>

          {/* Document Kind & Board */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-heading font-semibold text-ink/80 mb-1">
                Document Type
              </label>
              <CustomSelect
                value={documentKind}
                onChange={setDocumentKind}
                searchable={false}
                triggerClassName="px-3 py-2 text-xs rounded-xl"
                options={[
                  { value: 'AUTO', label: '✨ Auto-Detect (Recommended)' },
                  { value: 'TEXTBOOK', label: 'Textbook (Full Book / Digital)' },
                  { value: 'SINGLE_CHAPTER', label: 'Single Chapter' },
                  { value: 'WORKSHEET_OR_EXAM', label: 'Worksheet or Exam Paper' },
                  { value: 'NOTES', label: 'Notes / Handwritten (OCR Track)' },
                  { value: 'NEWSPAPER', label: 'Newspaper' },
                  { value: 'MAGAZINE', label: 'Magazine' },
                  { value: 'OTHER', label: 'Other Material' },
                ]}
              />
            </div>

            <div>
              <SearchableSelect
                id="upload-board"
                label="Board / University / Exam Body"
                value={board}
                onChange={setBoard}
                options={ALL_EDUCATION_BOARDS}
                placeholder="Not Specified (Optional)"
                searchPlaceholder="Search board, university, or type custom..."
                required={false}
                allowCustom={true}
              />
            </div>
          </div>

          {/* Non-educational warning banner */}
          {isNonEducational && (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-[11px] flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-amber-600 mt-0.5" />
              <span>
                <strong>Notice:</strong> Non-educational document type selected ({documentKind}). Full dataset extraction and layout structuring will proceed normally, but automated curriculum question generation may not find standard curricular exercises.
              </span>
            </div>
          )}

          {/* Subject & Standard */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-heading font-semibold text-ink/80 mb-1">
                Subject
              </label>
              <input
                type="text"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                placeholder="e.g. Mathematics, Science (Optional)"
                className="w-full px-3.5 py-2 text-xs rounded-xl border border-border bg-surface text-ink focus:outline-none focus:border-forest"
              />
            </div>

            <div>
              <SearchableSelect
                id="upload-academic-level"
                label="Class / Semester / Batch Level"
                value={academicLevel}
                onChange={setAcademicLevel}
                options={ACADEMIC_LEVEL_OPTIONS}
                placeholder="Not Specified (Optional)"
                searchPlaceholder="Class 1-12, Sem 1-8, JEE, or custom..."
                required={false}
                allowCustom={true}
              />
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex flex-col-reverse xs:flex-row xs:items-center justify-end gap-2.5 pt-4 border-t border-border">
            <button
              type="button"
              onClick={onClose}
              disabled={isUploading}
              className="w-full xs:w-auto px-4 py-2.5 text-xs font-heading font-semibold text-ink/70 hover:text-ink rounded-xl border border-border hover:bg-surface-muted transition-colors cursor-pointer text-center"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isUploading || !file}
              className="w-full xs:w-auto px-5 py-2.5 text-xs font-heading font-bold text-white bg-forest hover:bg-forest/90 rounded-xl transition-all shadow-sm flex items-center justify-center gap-2 disabled:opacity-50 cursor-pointer"
            >
              {isUploading ? (
                <>
                  <div className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  <span>Uploading & Initializing...</span>
                </>
              ) : (
                <>
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Upload & Scan PDF</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
