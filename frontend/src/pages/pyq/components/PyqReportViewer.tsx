import React, { useState } from 'react';
import {
  BookOpen,
  CheckCircle2,
  Download,
  Edit2,
  ExternalLink,
  Eye,
  EyeOff,
  Flame,
  Image as ImageIcon,
  Layers,
  Lock,
  Printer,
  Repeat,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import type { PyqAnalysisReport, PyqSummaryNote } from '../../../api/pyq';
import { MathText } from '../../../components/ui/MathText';
import { PyqNoteEditModal } from './PyqNoteEditModal';

interface PyqReportViewerProps {
  report: PyqAnalysisReport;
  canManage: boolean;
  compact?: boolean;
  onToggleStatus: (report: PyqAnalysisReport) => void;
  onUpdateNote: (report: PyqAnalysisReport, idx: number, note: PyqSummaryNote) => Promise<void>;
  onDownloadDocx: (report: PyqAnalysisReport) => void;
  onDeleteReport: (reportId: number) => void;
}

type ViewerTab = 'notes' | 'frequency' | 'clusters';

const priorityPillClass = (p: string) => {
  switch (p) {
    case 'HIGH':
      return 'bg-ember/15 text-ember border-ember/30';
    case 'MEDIUM':
      return 'bg-lime/40 text-ink border-ink/20';
    default:
      return 'bg-surface-muted text-ink/70 border-border';
  }
};

export const PyqReportViewer: React.FC<PyqReportViewerProps> = ({
  report,
  canManage,
  compact = false,
  onToggleStatus,
  onUpdateNote,
  onDownloadDocx,
  onDeleteReport,
}) => {
  const [activeTab, setActiveTab] = useState<ViewerTab>('notes');
  const [editingNoteIdx, setEditingNoteIdx] = useState<number | null>(null);
  const [zoomedAid, setZoomedAid] = useState<{ url: string; caption: string } | null>(null);
  const [removingVisualKey, setRemovingVisualKey] = useState<string | null>(null);

  const notes = report.summary_notes_json || [];
  const topicStats = report.topic_stats_json || [];
  const clusters = report.repeated_clusters_json || [];

  const handlePrintPdf = () => {
    if (activeTab !== 'notes') {
      setActiveTab('notes');
      setTimeout(() => window.print(), 150);
      return;
    }
    window.print();
  };

  const handleRemoveVisualAid = async (noteIdx: number, aidIdx: number) => {
    const targetNote = notes[noteIdx];
    if (!targetNote) return;
    const key = `${noteIdx}-${aidIdx}`;
    setRemovingVisualKey(key);
    try {
      const nextAids = (targetNote.visual_aids || []).filter((_, i) => i !== aidIdx);
      await onUpdateNote(report, noteIdx, {
        ...targetNote,
        visual_aids: nextAids,
      });
    } finally {
      setRemovingVisualKey(null);
    }
  };

  return (
    <div className="space-y-5 print:space-y-4">
      {/* ── Print Header (only visible when printing) ── */}
      <style>{`
        @media print {
          @page { size: A4 portrait; margin: 14mm 12mm; }
          body { background: #ffffff !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
          .pyq-print-visual-card { break-inside: avoid; page-break-inside: avoid; }
          .pyq-print-img { display: block !important; max-height: 185px !important; width: auto !important; max-width: 100% !important; margin: 0 auto !important; }
        }
      `}</style>

      {/* ── Report Header Banner ── */}
      <div className="bg-surface border border-border rounded-card p-4 sm:p-5 shadow-card space-y-4 print:border-0 print:shadow-none print:p-0">
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="px-2.5 py-0.5 rounded-pill bg-forest/10 border border-forest/20 text-forest font-mono text-[11px] font-semibold">
                {report.board} • {report.academic_level_display || report.academic_level || `Class ${report.standard}`} • {report.subject} ({report.medium})
              </span>
              {report.textbook_enriched ? (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill bg-lime/45 text-ink font-mono text-[10px] font-bold">
                  <BookOpen className="w-3 h-3" />
                  Textbook-Grounded
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-pill bg-surface-muted border border-border text-ink/70 font-mono text-[10px]">
                  PYQ-Synthesized
                </span>
              )}
              {canManage && (
                <span
                  className={`px-2.5 py-0.5 rounded-pill font-mono text-[10px] font-bold print:hidden ${
                    report.status === 'PUBLISHED'
                      ? 'bg-forest text-white'
                      : 'bg-amber-500/15 text-amber-700 border border-amber-500/30'
                  }`}
                >
                  {report.status}
                </span>
              )}
            </div>

            <h2 className="font-heading font-bold text-xl sm:text-2xl text-ink tracking-tight">
              {report.title}
            </h2>

            <div className="flex items-center gap-3 text-xs text-ink/65 font-mono flex-wrap">
              <span>{report.papers_analyzed_count} Paper(s) Analyzed</span>
              <span>•</span>
              <span>{report.total_questions_analyzed} Questions</span>
              <span>•</span>
              <span>Years: {(report.years_covered || []).join(', ') || '—'}</span>
            </div>

            {report.textbook_enriched && (report.matched_textbook_titles || []).length > 0 && (
              <p className="text-[11px] text-forest font-medium">
                Grounded with: {(report.matched_textbook_titles || []).join(' • ')}
              </p>
            )}

            {canManage && report.status !== 'PUBLISHED' && report.can_publish_to_institute === false && report.publish_blocked_reason && (
              <p className="text-[11px] text-amber-700 bg-amber-500/10 border border-amber-500/25 rounded-card px-2.5 py-1.5 inline-flex items-center gap-1.5 print:hidden">
                <Lock className="w-3.5 h-3.5 shrink-0" />
                <span>{report.publish_blocked_reason}</span>
              </p>
            )}
          </div>

          {/* Action Toolbar */}
          <div className="flex items-center gap-2 flex-wrap print:hidden shrink-0">
            <button
              type="button"
              onClick={handlePrintPdf}
              className="px-3.5 py-2 rounded-pill border border-border bg-bg hover:bg-surface-muted text-ink font-heading font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer active:scale-95 transition-all"
            >
              <Printer className="w-3.5 h-3.5" />
              <span>Print / PDF</span>
            </button>
            <button
              type="button"
              onClick={() => onDownloadDocx(report)}
              className="px-3.5 py-2 rounded-pill bg-forest text-white hover:bg-forest/90 font-heading font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer active:scale-95 transition-all shadow-xs"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Word (.docx)</span>
            </button>
            {canManage && (
              <>
                <button
                  type="button"
                  onClick={() => onToggleStatus(report)}
                  disabled={report.status !== 'PUBLISHED' && report.can_publish_to_institute === false}
                  title={
                    report.status !== 'PUBLISHED' && report.can_publish_to_institute === false
                      ? (report.publish_blocked_reason || `${report.academic_level_display || report.academic_level || `Class ${report.standard}`} is not in your institute yet.`)
                      : undefined
                  }
                  className="px-3.5 py-2 rounded-pill border border-border bg-surface hover:bg-surface-muted text-ink font-heading font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer active:scale-95 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {report.status === 'PUBLISHED' ? (
                    <>
                      <EyeOff className="w-3.5 h-3.5 text-amber-600" />
                      <span>Unpublish</span>
                    </>
                  ) : report.can_publish_to_institute === false ? (
                    <>
                      <Lock className="w-3.5 h-3.5 text-amber-600" />
                      <span>Publish Blocked</span>
                    </>
                  ) : (
                    <>
                      <Eye className="w-3.5 h-3.5 text-forest" />
                      <span>Publish</span>
                    </>
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => onDeleteReport(report.id)}
                  className="p-2 rounded-pill border border-border text-ink/50 hover:text-ember hover:border-ember/40 cursor-pointer"
                  title="Delete Report"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </>
            )}
          </div>
        </div>

        {/* Section Tabs */}
        <div className="flex items-center gap-2 border-t border-border pt-3 overflow-x-auto print:hidden">
          <button
            type="button"
            onClick={() => setActiveTab('notes')}
            className={`px-3.5 py-1.5 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1.5 whitespace-nowrap cursor-pointer transition-all ${
              activeTab === 'notes' ? 'bg-ink text-white' : 'text-ink/70 hover:bg-surface-muted'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Summary Notes ({notes.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('frequency')}
            className={`px-3.5 py-1.5 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1.5 whitespace-nowrap cursor-pointer transition-all ${
              activeTab === 'frequency' ? 'bg-forest text-white' : 'text-ink/70 hover:bg-surface-muted'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            <span>Topic Weightage ({topicStats.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('clusters')}
            className={`px-3.5 py-1.5 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1.5 whitespace-nowrap cursor-pointer transition-all ${
              activeTab === 'clusters' ? 'bg-ember text-white' : 'text-ink/70 hover:bg-surface-muted'
            }`}
          >
            <Repeat className="w-3.5 h-3.5" />
            <span>Repeated Questions ({clusters.length})</span>
          </button>
        </div>
      </div>

      {/* ── TAB 1: SUMMARY NOTES (Always rendered when printing) ── */}
      {(activeTab === 'notes' || typeof window === 'undefined') && (
        <div className="space-y-4">
          {notes.length === 0 ? (
            <div className="bg-surface border border-border rounded-card p-8 text-center text-xs text-ink/60">
              No summary notes generated in this report.
            </div>
          ) : (
            notes.map((note, idx) => (
              <article
                key={`${note.topic_name}-${idx}`}
                className="bg-surface border border-border rounded-card p-4 sm:p-5 shadow-card space-y-3.5 print:shadow-none print:break-inside-auto"
              >
                <div className="flex items-start justify-between gap-3 border-b border-border/70 pb-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-xs font-bold text-forest">
                        #{idx + 1}
                      </span>
                      <h3 className="font-heading font-bold text-base sm:text-lg text-ink">
                        {note.topic_name}
                      </h3>
                      <span
                        className={`px-2 py-0.5 rounded-pill border text-[10px] font-mono font-bold inline-flex items-center gap-1 ${priorityPillClass(
                          note.priority
                        )}`}
                      >
                        {note.priority === 'HIGH' && <Flame className="w-3 h-3" />}
                        {note.priority} PRIORITY
                      </span>
                    </div>
                    <p className="text-[11px] font-mono text-ink/60">
                      Repeated in {note.repeat_years_count} year(s) ({(note.years_appeared || []).join(', ')}) •{' '}
                      {note.total_marks} total marks ({note.weightage_percent}% weightage)
                    </p>
                  </div>

                  {canManage && (
                    <button
                      type="button"
                      onClick={() => setEditingNoteIdx(idx)}
                      className="px-2.5 py-1.5 rounded-pill border border-border text-xs font-heading font-semibold text-ink/70 hover:text-ink hover:bg-surface-muted inline-flex items-center gap-1 cursor-pointer print:hidden shrink-0"
                    >
                      <Edit2 className="w-3 h-3" />
                      {!compact && <span>Edit</span>}
                    </button>
                  )}
                </div>

                {note.overview && (
                  <div className="text-xs sm:text-sm text-ink/85 leading-relaxed">
                    <MathText text={note.overview} />
                  </div>
                )}

                {note.key_points && note.key_points.length > 0 && (
                  <div className="space-y-1.5">
                    <h4 className="font-heading font-bold text-xs uppercase tracking-wider text-forest">
                      Key Points & Definitions
                    </h4>
                    <ul className="space-y-1.5 pl-1">
                      {note.key_points.map((pt, pIdx) => (
                        <li key={pIdx} className="flex items-start gap-2 text-xs sm:text-sm text-ink/90">
                          <CheckCircle2 className="w-3.5 h-3.5 text-forest shrink-0 mt-1" />
                          <div className="min-w-0 flex-1 leading-relaxed">
                            <MathText text={pt} />
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {note.must_know_formulas && note.must_know_formulas.length > 0 && (
                  <div className="p-3 rounded-card bg-bg border border-border space-y-1.5">
                    <h4 className="font-heading font-bold text-xs uppercase tracking-wider text-ember">
                      Must-Know Formulas & Equations
                    </h4>
                    <ul className="space-y-1.5">
                      {note.must_know_formulas.map((fm, fIdx) => (
                        <li key={fIdx} className="text-xs sm:text-sm text-ink">
                          <MathText text={fm} />
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {note.common_question_patterns && note.common_question_patterns.length > 0 && (
                    <div className="p-3 rounded-card bg-surface-muted/50 border border-border/70 space-y-1">
                      <h4 className="font-heading font-bold text-[11px] uppercase tracking-wider text-ink/70">
                        Common Question Patterns
                      </h4>
                      <ul className="space-y-1 list-disc list-inside text-xs text-ink/80">
                        {note.common_question_patterns.map((pat, patIdx) => (
                          <li key={patIdx}>
                            <MathText text={pat} />
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {note.exam_tips && note.exam_tips.length > 0 && (
                    <div className="p-3 rounded-card bg-forest/5 border border-forest/15 space-y-1">
                      <h4 className="font-heading font-bold text-[11px] uppercase tracking-wider text-forest">
                        Exam Scoring Tips
                      </h4>
                      <ul className="space-y-1 list-disc list-inside text-xs text-ink/80">
                        {note.exam_tips.map((tip, tipIdx) => (
                          <li key={tipIdx}>
                            <MathText text={tip} />
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>

                {note.visual_aids && note.visual_aids.length > 0 && (
                  <div className="p-3 rounded-card bg-bg border border-border/80 space-y-2">
                    <h4 className="font-heading font-bold text-[11px] uppercase tracking-wider text-ink/75 flex items-center gap-1.5">
                      <ImageIcon className="w-3.5 h-3.5 text-forest" />
                      Key Diagrams &amp; Reference Tables
                    </h4>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 print:grid-cols-2">
                      {note.visual_aids.map((aid, aIdx) => {
                        const rKey = `${idx}-${aIdx}`;
                        const isRemoving = removingVisualKey === rKey;
                        return (
                          <div
                            key={`${aid.url}-${aIdx}`}
                            onClick={() => setZoomedAid({ url: aid.url, caption: aid.caption || note.topic_name })}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                setZoomedAid({ url: aid.url, caption: aid.caption || note.topic_name });
                              }
                            }}
                            className="pyq-print-visual-card group text-left rounded-lg border border-border bg-surface hover:border-forest/50 transition-colors cursor-pointer"
                          >
                            <div className="h-40 print:h-auto bg-white flex items-center justify-center p-1.5 rounded-t-lg">
                              <img
                                src={aid.url}
                                alt={aid.caption || note.topic_name}
                                referrerPolicy="no-referrer"
                                className="pyq-print-img max-h-full max-w-full object-contain group-hover:scale-[1.02] transition-transform"
                              />
                            </div>
                            <div className="px-2.5 py-1.5 border-t border-border/60 flex items-center justify-between gap-2 text-[11px]">
                              <span className="truncate font-medium text-ink/85">
                                {aid.caption || `${aid.type} visual`}
                              </span>
                              <div className="flex items-center gap-1.5 shrink-0">
                                {aid.exam_year && (
                                  <span className="font-mono text-[10px] text-forest font-bold">
                                    {aid.exam_year}
                                  </span>
                                )}
                                {canManage && (
                                  <button
                                    type="button"
                                    disabled={isRemoving}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleRemoveVisualAid(idx, aIdx);
                                    }}
                                    className="p-1 rounded text-ink/40 hover:text-ember hover:bg-ember/10 print:hidden cursor-pointer disabled:opacity-40"
                                    title="Remove unwanted visual from notes, PDF & Word"
                                  >
                                    <Trash2 className="w-3.5 h-3.5" />
                                  </button>
                                )}
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </article>
            ))
          )}
        </div>
      )}

      {/* ── TAB 2: TOPIC FREQUENCY & WEIGHTAGE ── */}
      {activeTab === 'frequency' && (
        <div className="bg-surface border border-border rounded-card p-4 sm:p-5 shadow-card space-y-3 print:hidden">
          {topicStats.length === 0 ? (
            <p className="text-xs text-ink/60 text-center py-6">No topic statistics available.</p>
          ) : (
            topicStats.map((t, idx) => (
              <div key={`${t.topic_name}-${idx}`} className="p-3 rounded-card border border-border bg-bg/50 space-y-2">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-heading font-bold text-sm text-ink">{t.topic_name}</span>
                    <span className={`px-2 py-0.5 rounded-pill border text-[10px] font-mono font-bold ${priorityPillClass(t.priority)}`}>
                      {t.priority}
                    </span>
                  </div>
                  <span className="font-mono text-xs text-forest font-bold">
                    {t.repeat_years_count}x years • {t.total_marks} marks ({t.weightage_percent}%)
                  </span>
                </div>
                <div className="w-full h-2 rounded-full bg-surface-muted overflow-hidden">
                  <div
                    className="h-full bg-forest rounded-full transition-all"
                    style={{ width: `${Math.min(100, Math.max(4, t.weightage_percent))}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[11px] text-ink/60 font-mono flex-wrap gap-2">
                  <span>Years: {(t.years_appeared || []).join(', ')}</span>
                  <span>
                    {t.question_count} Qs • Avg {t.avg_marks_per_paper} marks/paper
                  </span>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* ── TAB 3: REPEATED QUESTION CLUSTERS ── */}
      {activeTab === 'clusters' && (
        <div className="space-y-3 print:hidden">
          {clusters.length === 0 ? (
            <div className="bg-surface border border-border rounded-card p-8 text-center text-xs text-ink/60">
              No repeated question clusters detected yet (upload 2+ papers from different years for the same subject).
            </div>
          ) : (
            clusters.map((cl, idx) => (
              <div key={`${cl.concept_title}-${idx}`} className="bg-surface border border-border rounded-card p-4 shadow-card space-y-2.5">
                <div className="flex items-start justify-between gap-2 flex-wrap">
                  <div>
                    <h4 className="font-heading font-bold text-sm text-ink">{cl.concept_title}</h4>
                    <p className="text-[11px] text-ink/60 font-mono">
                      Topic: {cl.topic_name} • Repeated {cl.repeat_count} times across {(cl.years_appeared || []).join(', ')}
                    </p>
                  </div>
                  <span className="px-2.5 py-0.5 rounded-pill bg-ember/10 border border-ember/25 text-ember font-mono text-[11px] font-bold">
                    {cl.total_marks} Total Marks
                  </span>
                </div>
                <div className="space-y-2 pt-1">
                  {cl.occurrences.map((occ, oIdx) => (
                    <div key={oIdx} className="p-2.5 rounded-lg bg-bg border border-border/70 text-xs space-y-1">
                      <div className="flex items-center gap-2 font-mono text-[10px] text-ink/60">
                        <span className="font-bold text-forest">{occ.exam_year}</span>
                        <span>•</span>
                        <span>{occ.marks} Marks</span>
                        <span>•</span>
                        <span>{occ.question_type}</span>
                      </div>
                      <div className="text-ink/90">
                        <MathText text={occ.question_text} />
                      </div>
                      {occ.visual_urls && occ.visual_urls.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-1.5">
                          {occ.visual_urls.map((vUrl, vIdx) => (
                            <button
                              key={`${vUrl}-${vIdx}`}
                              type="button"
                              onClick={() =>
                                setZoomedAid({
                                  url: vUrl,
                                  caption: `${cl.concept_title} (${occ.exam_year})`,
                                })
                              }
                              className="w-24 h-16 rounded border border-border bg-surface p-0.5 overflow-hidden hover:border-forest cursor-pointer"
                              title="Click to zoom diagram"
                            >
                              <img
                                src={vUrl}
                                alt={`${cl.concept_title} diagram`}
                                referrerPolicy="no-referrer"
                                className="w-full h-full object-contain"
                              />
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      <PyqNoteEditModal
        note={editingNoteIdx !== null ? notes[editingNoteIdx] || null : null}
        isOpen={editingNoteIdx !== null}
        onClose={() => setEditingNoteIdx(null)}
        onSave={async (updated) => {
          if (editingNoteIdx !== null) {
            await onUpdateNote(report, editingNoteIdx, updated);
          }
        }}
      />

      {zoomedAid && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/75 backdrop-blur-xs"
          onClick={() => setZoomedAid(null)}
        >
          <div
            className="bg-surface border border-border rounded-2xl max-w-4xl w-full max-h-[90vh] flex flex-col overflow-hidden shadow-float"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-3">
              <p className="text-xs font-heading font-bold text-ink truncate">
                {zoomedAid.caption}
              </p>
              <div className="flex items-center gap-2 shrink-0">
                <a
                  href={zoomedAid.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-pill border border-border text-[11px] font-semibold text-ink hover:bg-surface-muted"
                >
                  <ExternalLink className="w-3 h-3" /> Open Drive Image
                </a>
                <button
                  type="button"
                  onClick={() => setZoomedAid(null)}
                  className="p-1 rounded-lg text-ink/50 hover:text-ink hover:bg-surface-muted cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="p-4 overflow-auto flex items-center justify-center bg-bg">
              <img
                src={zoomedAid.url}
                alt={zoomedAid.caption}
                referrerPolicy="no-referrer"
                className="max-h-[75vh] w-auto object-contain rounded"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
