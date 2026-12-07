import React, { useEffect, useMemo, useState } from 'react';
import { X, FileText, Image as ImageIcon, Loader2, AlertCircle, Database, ExternalLink, Trash2 } from 'lucide-react';
import { pyqApi, type PastPaperDocument, type PyqVisualAsset } from '../../../api/pyq';
import { useToast } from '../../../context/ToastContext';
import { MathText } from '../../../components/ui/MathText';

interface PyqPaperDetailModalProps {
  paperId: number | null;
  canManage?: boolean;
  isSuperAdmin?: boolean;
  onVisualDeleted?: () => void;
  onClose: () => void;
}

export const PyqPaperDetailModal: React.FC<PyqPaperDetailModalProps> = ({
  paperId,
  canManage = false,
  isSuperAdmin = false,
  onVisualDeleted,
  onClose,
}) => {
  const toast = useToast();
  const [paper, setPaper] = useState<PastPaperDocument | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<'questions' | 'visuals'>('questions');
  const [zoomedVisual, setZoomedVisual] = useState<PyqVisualAsset | null>(null);
  const [deletingAssetId, setDeletingAssetId] = useState<string | null>(null);

  const handleDeleteVisual = async (assetId: string) => {
    if (!paper) return;
    setDeletingAssetId(assetId);
    try {
      const updated = await pyqApi.deletePaperVisual(paper.id, assetId);
      setPaper(updated);
      if (zoomedVisual?.asset_id === assetId) setZoomedVisual(null);
      toast.success('Removed unwanted visual from paper, Drive & reports.');
      onVisualDeleted?.();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Could not remove visual.');
    } finally {
      setDeletingAssetId(null);
    }
  };

  useEffect(() => {
    if (!paperId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setTab('questions');
    pyqApi
      .getPaperDetail(paperId)
      .then((res) => {
        if (!cancelled) setPaper(res);
      })
      .catch((err: any) => {
        if (!cancelled) setError(err.response?.data?.detail || 'Failed to load extracted paper data.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [paperId]);

  const visualAssets: PyqVisualAsset[] = useMemo(() => {
    const raw = paper?.extraction_metadata?.visual_assets;
    return Array.isArray(raw) ? raw : [];
  }, [paper]);

  const assetById = useMemo(() => {
    const map = new Map<string, PyqVisualAsset>();
    visualAssets.forEach((a) => {
      if (a.asset_id) map.set(a.asset_id, a);
    });
    return map;
  }, [visualAssets]);

  if (!paperId) return null;

  const questions = paper?.questions_json || [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-2 sm:p-4 bg-ink/45 backdrop-blur-xs animate-fade-in">
      <div className="bg-surface border border-border rounded-2xl max-w-3xl w-full max-h-[92vh] flex flex-col shadow-float overflow-hidden">
        {/* Header */}
        <div className="p-4 sm:p-5 border-b border-border flex items-start justify-between gap-3 bg-surface-muted/30">
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill bg-forest/10 border border-forest/20 text-forest font-mono text-[10px] font-bold">
                <Database className="w-3 h-3" />
                {paper?.is_global ? 'Global Stock' : 'School Stock'}
              </span>
              {paper && (
                <span className="font-mono text-[11px] text-ink/65">
                  {paper.board} • Class {paper.standard} • {paper.subject} ({paper.medium}) • {paper.exam_year}
                </span>
              )}
            </div>
            <h3 className="font-heading font-bold text-sm sm:text-base text-ink truncate">
              {paper?.title || `Extracted Paper #${paperId}`}
            </h3>
            {paper && (
              <p className="text-[11px] font-mono text-ink/60">
                {paper.question_count} Questions • {paper.total_marks} Total Marks • {visualAssets.length} Visuals on Drive
                {paper.extraction_metadata?.extractor_mode ? ` • ${paper.extraction_metadata.extractor_mode}` : ''}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-ink/40 hover:text-ink hover:bg-surface-muted cursor-pointer shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Sub-tabs */}
        {!loading && !error && paper && (
          <div className="px-4 sm:px-5 pt-3 pb-2 border-b border-border flex items-center gap-2 bg-surface">
            <button
              type="button"
              onClick={() => setTab('questions')}
              className={`px-3 py-1.5 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer ${
                tab === 'questions' ? 'bg-forest text-white' : 'text-ink/70 hover:bg-surface-muted'
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              <span>Extracted Questions ({questions.length})</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('visuals')}
              className={`px-3 py-1.5 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer ${
                tab === 'visuals' ? 'bg-ink text-white' : 'text-ink/70 hover:bg-surface-muted'
              }`}
            >
              <ImageIcon className="w-3.5 h-3.5" />
              <span>Diagrams &amp; Tables ({visualAssets.length})</span>
            </button>
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-3">
          {loading ? (
            <div className="py-12 flex flex-col items-center justify-center gap-2 text-xs text-ink/60">
              <Loader2 className="w-5 h-5 animate-spin text-forest" />
              <span>Loading extracted JSON questions...</span>
            </div>
          ) : error ? (
            <div className="p-3 rounded-card bg-ember/10 border border-ember/25 text-ember text-xs flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : tab === 'questions' ? (
            questions.length === 0 ? (
              <p className="text-center text-xs text-ink/55 py-8">No questions extracted in this record.</p>
            ) : (
              questions.map((q, idx) => {
                const linkedAssets = (q.visual_refs || [])
                  .map((ref) => assetById.get(ref))
                  .filter((a): a is PyqVisualAsset => Boolean(a && a.url));
                return (
                  <div key={`${q.question_no}-${idx}`} className="p-3.5 rounded-card border border-border bg-bg/60 space-y-2">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono text-xs font-bold text-forest">
                          Q.{q.question_no || idx + 1}
                        </span>
                        <span className="px-2 py-0.5 rounded-pill bg-surface border border-border font-mono text-[10px] text-ink/75">
                          {q.question_type}
                        </span>
                        <span className="px-2 py-0.5 rounded-pill bg-forest/10 text-forest font-mono text-[10px] font-semibold">
                          {q.topic_name}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] font-bold text-ink">
                        {q.marks} M
                      </span>
                    </div>
                    <div className="text-xs sm:text-sm text-ink leading-relaxed whitespace-pre-line">
                      <MathText text={q.question_text} />
                    </div>
                    {q.concept_tag && (
                      <p className="text-[10px] font-mono text-ink/55">
                        Concept: {q.concept_tag}
                      </p>
                    )}
                    {linkedAssets.length > 0 && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                        {linkedAssets.map((va) => (
                          <button
                            key={va.asset_id}
                            type="button"
                            onClick={() => setZoomedVisual(va)}
                            className="p-2 rounded-lg border border-border bg-surface text-left hover:border-forest/50 transition-colors cursor-pointer space-y-1"
                          >
                            <img
                              src={va.url}
                              alt={va.caption}
                              referrerPolicy="no-referrer"
                              className="w-full max-h-36 object-contain rounded bg-white"
                            />
                            <span className="block text-[10px] font-mono text-ink/65 truncate">
                              [{va.type}] {va.caption}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )
          ) : visualAssets.length === 0 ? (
            <div className="py-10 text-center text-xs text-ink/55 border border-dashed border-border rounded-card">
              No cropped diagrams or tables were stored for this paper (or Google Drive credentials were not active during upload).
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {visualAssets.map((va) => (
                <div
                  key={va.asset_id}
                  className="p-3 rounded-card border border-border bg-bg/60 space-y-2 flex flex-col justify-between"
                >
                  {va.url ? (
                    <button
                      type="button"
                      onClick={() => setZoomedVisual(va)}
                      className="block w-full cursor-pointer"
                    >
                      <img
                        src={va.url}
                        alt={va.caption}
                        referrerPolicy="no-referrer"
                        className="w-full h-44 object-contain rounded bg-white border border-border/50"
                      />
                    </button>
                  ) : (
                    <div className="h-32 flex items-center justify-center rounded bg-surface-muted text-[11px] text-ink/50">
                      Preview URL unavailable
                    </div>
                  )}
                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2 font-mono text-[10px] text-ink/60">
                      <span className="uppercase font-bold text-forest">
                        {va.type} • Page {va.page}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {va.question_no && <span>Q.{va.question_no}</span>}
                        {canManage && (!paper?.is_global || isSuperAdmin) && va.asset_id && (
                          <button
                            type="button"
                            disabled={deletingAssetId === va.asset_id}
                            onClick={() => handleDeleteVisual(va.asset_id)}
                            className="p-1 rounded text-ink/40 hover:text-ember hover:bg-ember/10 cursor-pointer disabled:opacity-40"
                            title="Delete unwanted visual"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                    <p className="text-xs font-medium text-ink">{va.caption}</p>
                    {va.url && (
                      <a
                        href={va.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[10px] text-forest hover:underline"
                      >
                        <ExternalLink className="w-3 h-3" />
                        <span>Open in Google Drive</span>
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Lightbox Zoom */}
      {zoomedVisual && (
        <div
          className="fixed inset-0 z-60 bg-ink/80 flex items-center justify-center p-4"
          onClick={() => setZoomedVisual(null)}
        >
          <div
            className="bg-surface rounded-2xl max-w-2xl w-full p-4 space-y-3 shadow-float"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-heading font-bold text-xs text-ink truncate">
                {zoomedVisual.caption}
              </span>
              <button
                type="button"
                onClick={() => setZoomedVisual(null)}
                className="p-1 text-ink/50 hover:text-ink cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <img
              src={zoomedVisual.url}
              alt={zoomedVisual.caption}
              referrerPolicy="no-referrer"
              className="w-full max-h-[70vh] object-contain rounded bg-white"
            />
          </div>
        </div>
      )}
    </div>
  );
};
