import React, { useState } from 'react';
import { ImagePlus, Plus, Trash2 } from 'lucide-react';
import {
  CUSTOM_QUESTION_FORMATS,
  type CustomQuestionDraft,
  type UploadedDiagramResponse,
} from '../../api/tierRequests';
import { CustomSelect } from '../../components/ui/custom-select';

interface Props {
  uploadingImage: boolean;
  onUploadDiagram: (file: File) => Promise<UploadedDiagramResponse | null>;
  onAdd: (draft: Omit<CustomQuestionDraft, 'localId'>) => void;
}

export const CustomQuestionEditorForm: React.FC<Props> = ({
  uploadingImage,
  onUploadDiagram,
  onAdd,
}) => {
  const [questionText, setQuestionText] = useState('');
  const [questionType, setQuestionType] = useState('SHORT_ANSWER');
  const [marks, setMarks] = useState<number>(2);
  const [difficulty, setDifficulty] = useState<'EASY' | 'MEDIUM' | 'HARD'>('MEDIUM');
  const [correctAnswer, setCorrectAnswer] = useState('');
  const [explanation, setExplanation] = useState('');
  const [optA, setOptA] = useState('');
  const [optB, setOptB] = useState('');
  const [optC, setOptC] = useState('');
  const [optD, setOptD] = useState('');
  const [imageCaption, setImageCaption] = useState('');
  const [saveToBank, setSaveToBank] = useState(false);
  const [diagram, setDiagram] = useState<UploadedDiagramResponse | null>(null);

  const needsOptions = questionType === 'MCQ' || questionType === 'MSQ' || questionType === 'ASSERTION_REASON';

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const uploaded = await onUploadDiagram(file);
    if (uploaded) setDiagram(uploaded);
    e.target.value = '';
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!questionText.trim()) return;
    const options: Record<string, string> | null = needsOptions
      ? { A: optA.trim(), B: optB.trim(), C: optC.trim(), D: optD.trim() }
      : questionType === 'TRUE_FALSE'
        ? { A: 'True', B: 'False' }
        : null;

    onAdd({
      question_text: questionText.trim(),
      question_type: questionType,
      marks: Number(marks) || 1,
      difficulty,
      learner_level: difficulty === 'EASY' ? 'BEGINNER' : difficulty === 'HARD' ? 'ADVANCED' : 'INTERMEDIATE',
      options,
      correct_answer: correctAnswer.trim(),
      explanation: explanation.trim(),
      figure_id: diagram?.figure_id || '',
      drive_file_id: diagram?.drive_file_id || '',
      diagram_url: diagram?.image_url || '',
      image_caption: imageCaption.trim(),
      save_to_bank: saveToBank,
    });

    setQuestionText('');
    setCorrectAnswer('');
    setExplanation('');
    setOptA('');
    setOptB('');
    setOptC('');
    setOptD('');
    setImageCaption('');
    setDiagram(null);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
          Format
          <div className="mt-1">
            <CustomSelect
              value={questionType}
              onChange={setQuestionType}
              options={CUSTOM_QUESTION_FORMATS}
              triggerClassName="px-3 py-2.5 text-sm bg-bg/40"
            />
          </div>
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
          Marks
          <input
            type="number"
            step="0.25"
            min="0.25"
            value={marks}
            onChange={(e) => setMarks(Number(e.target.value))}
            className="mt-1 w-full px-3 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink"
          />
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
          Difficulty
          <div className="mt-1">
            <CustomSelect
              value={difficulty}
              onChange={(val) => setDifficulty(val as 'EASY' | 'MEDIUM' | 'HARD')}
              searchable={false}
              options={[
                { value: 'EASY', label: 'Easy' },
                { value: 'MEDIUM', label: 'Medium' },
                { value: 'HARD', label: 'Hard' },
              ]}
              triggerClassName="px-3 py-2.5 text-sm bg-bg/40"
            />
          </div>
        </label>
      </div>

      <label className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
        Question Text
        <textarea
          required
          rows={3}
          value={questionText}
          onChange={(e) => setQuestionText(e.target.value)}
          placeholder="Write your custom question here..."
          className="mt-1 w-full px-3.5 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink"
        />
      </label>

      {needsOptions && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {[
            ['A', optA, setOptA],
            ['B', optB, setOptB],
            ['C', optC, setOptC],
            ['D', optD, setOptD],
          ].map(([key, val, setter]) => (
            <input
              key={key as string}
              value={val as string}
              onChange={(e) => (setter as React.Dispatch<React.SetStateAction<string>>)(e.target.value)}
              placeholder={`Option ${key}`}
              className="px-3 py-2 rounded-card border border-border bg-bg/40 text-sm text-ink"
            />
          ))}
        </div>
      )}

      {/* Diagram / Visual Upload */}
      <div className="p-3.5 rounded-card border border-dashed border-border bg-bg/30 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-semibold text-ink/70 flex items-center gap-1.5">
            <ImagePlus className="w-4 h-4 text-forest" />
            Diagram / Visual Attachment (saved to Google Drive)
          </span>
          <label className="px-3 py-1.5 rounded-pill border border-border bg-surface text-xs font-semibold hover:bg-bg cursor-pointer">
            {uploadingImage ? 'Uploading...' : diagram ? 'Replace Image' : 'Upload Image'}
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp,image/svg+xml"
              className="hidden"
              disabled={uploadingImage}
              onChange={handleFileChange}
            />
          </label>
        </div>
        {diagram && (
          <div className="flex items-center gap-3">
            <img
              src={diagram.image_url}
              alt="Uploaded diagram preview"
              className="w-16 h-16 object-contain rounded-sm border border-border bg-surface"
            />
            <div className="flex-1 min-w-0">
              <p className="text-xs font-mono truncate text-ink/70">{diagram.file_name}</p>
              <p className="text-[11px] text-forest font-semibold">
                Stored in: {diagram.storage === 'google_drive' ? 'Google Drive' : 'Local Media (fallback)'}
              </p>
              <input
                value={imageCaption}
                onChange={(e) => setImageCaption(e.target.value)}
                placeholder="Caption (optional)"
                className="mt-1 w-full px-2.5 py-1 rounded-sm border border-border bg-surface text-xs"
              />
            </div>
            <button
              type="button"
              onClick={() => setDiagram(null)}
              className="p-1.5 text-ember hover:bg-ember/10 rounded-pill cursor-pointer"
              aria-label="Remove diagram"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <input
          value={correctAnswer}
          onChange={(e) => setCorrectAnswer(e.target.value)}
          placeholder={needsOptions ? 'Correct option (e.g. A)' : 'Answer / rubric (optional)'}
          className="px-3 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink"
        />
        <input
          value={explanation}
          onChange={(e) => setExplanation(e.target.value)}
          placeholder="Solution note / hint (optional)"
          className="px-3 py-2.5 rounded-card border border-border bg-bg/40 text-sm text-ink"
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <label className="inline-flex items-center gap-2 text-xs font-medium text-ink/80 cursor-pointer">
          <input
            type="checkbox"
            checked={saveToBank}
            onChange={(e) => setSaveToBank(e.target.checked)}
            className="rounded border-border accent-forest"
          />
          Also save this question to the Question Bank
        </label>
        <button
          type="submit"
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-pill bg-ink text-white text-xs font-heading font-semibold active:scale-95 transition-transform duration-100 cursor-pointer"
        >
          <Plus className="w-3.5 h-3.5" />
          Add Question to Paper
        </button>
      </div>
    </form>
  );
};
