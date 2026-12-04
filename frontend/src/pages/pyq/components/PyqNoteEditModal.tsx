import React, { useState, useEffect } from 'react';
import { X, Save, Loader2 } from 'lucide-react';
import type { PyqSummaryNote } from '../../../api/pyq';

interface PyqNoteEditModalProps {
  note: PyqSummaryNote | null;
  isOpen: boolean;
  onClose: () => void;
  onSave: (updated: PyqSummaryNote) => Promise<void>;
}

export const PyqNoteEditModal: React.FC<PyqNoteEditModalProps> = ({
  note,
  isOpen,
  onClose,
  onSave,
}) => {
  const [overview, setOverview] = useState('');
  const [keyPointsText, setKeyPointsText] = useState('');
  const [formulasText, setFormulasText] = useState('');
  const [tipsText, setTipsText] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (note && isOpen) {
      setOverview(note.overview || '');
      setKeyPointsText((note.key_points || []).join('\n'));
      setFormulasText((note.must_know_formulas || []).join('\n'));
      setTipsText((note.exam_tips || []).join('\n'));
    }
  }, [note, isOpen]);

  if (!isOpen || !note) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await onSave({
        ...note,
        overview: overview.trim(),
        key_points: keyPointsText.split('\n').map((s) => s.trim()).filter(Boolean),
        must_know_formulas: formulasText.split('\n').map((s) => s.trim()).filter(Boolean),
        exam_tips: tipsText.split('\n').map((s) => s.trim()).filter(Boolean),
      });
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-ink/40 backdrop-blur-xs">
      <div className="bg-surface border border-border rounded-2xl max-w-xl w-full max-h-[90vh] flex flex-col shadow-float overflow-hidden">
        <div className="p-4 border-b border-border flex items-center justify-between bg-surface-muted/30">
          <h3 className="font-heading font-bold text-sm text-ink truncate">
            Edit Summary Note: {note.topic_name}
          </h3>
          <button type="button" onClick={onClose} className="p-1.5 text-ink/40 hover:text-ink cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-4 space-y-3.5 text-xs">
          <div className="space-y-1">
            <label className="font-heading font-semibold text-ink">Overview</label>
            <textarea
              rows={2}
              value={overview}
              onChange={(e) => setOverview(e.target.value)}
              className="w-full px-3 py-2 rounded-card bg-bg border border-border focus:border-forest focus:outline-none"
            />
          </div>
          <div className="space-y-1">
            <label className="font-heading font-semibold text-ink">Key Points (one per line)</label>
            <textarea
              rows={5}
              value={keyPointsText}
              onChange={(e) => setKeyPointsText(e.target.value)}
              className="w-full px-3 py-2 rounded-card bg-bg border border-border focus:border-forest focus:outline-none font-body"
            />
          </div>
          <div className="space-y-1">
            <label className="font-heading font-semibold text-ink">Must-Know Formulas / Equations (one per line, LaTeX supported)</label>
            <textarea
              rows={3}
              value={formulasText}
              onChange={(e) => setFormulasText(e.target.value)}
              className="w-full px-3 py-2 rounded-card bg-bg border border-border focus:border-forest focus:outline-none font-mono"
            />
          </div>
          <div className="space-y-1">
            <label className="font-heading font-semibold text-ink">Exam Tips (one per line)</label>
            <textarea
              rows={3}
              value={tipsText}
              onChange={(e) => setTipsText(e.target.value)}
              className="w-full px-3 py-2 rounded-card bg-bg border border-border focus:border-forest focus:outline-none"
            />
          </div>
          <div className="pt-3 border-t border-border flex justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-pill border border-border font-heading font-semibold hover:bg-surface-muted cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="px-5 py-2 rounded-pill bg-forest text-white font-heading font-semibold hover:bg-forest/90 inline-flex items-center gap-1.5 cursor-pointer"
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>Save Notes</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
