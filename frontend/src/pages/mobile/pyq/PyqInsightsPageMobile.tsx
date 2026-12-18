import React, { useState } from 'react';
import { Sparkles, UploadCloud, Database, Trash2, Lock, Eye } from 'lucide-react';
import { usePyqWorkspace } from '../../pyq/usePyqWorkspace';
import { PyqReportViewer } from '../../pyq/components/PyqReportViewer';
import { PyqBatchUploadModal } from '../../pyq/components/PyqBatchUploadModal';
import { PyqAnalyzeModal } from '../../pyq/components/PyqAnalyzeModal';
import { PyqPaperDetailModal } from '../../pyq/components/PyqPaperDetailModal';
import { SkeletonPage } from '../../../components/ui/skeleton';

export const PyqInsightsPageMobile: React.FC = () => {
  const ws = usePyqWorkspace();
  const [mobileTab, setMobileTab] = useState<'notes' | 'reports' | 'stock'>('notes');
  const [isUploadOpen, setIsUploadOpen] = useState(false);
  const [isAnalyzeOpen, setIsAnalyzeOpen] = useState(false);
  const [previewPaperId, setPreviewPaperId] = useState<number | null>(null);

  if (ws.isLoading) return <SkeletonPage />;

  if (!ws.canView) {
    return (
      <div className="py-12 px-4 text-center space-y-2.5 bg-surface border border-border rounded-card">
        <Lock className="w-6 h-6 text-amber-600 mx-auto" />
        <h2 className="font-heading font-bold text-base text-ink">PYQ Insights Disabled</h2>
        <p className="text-xs text-ink/65">
          Ask your School Admin to enable PYQ Trend & Summary Notes for your account.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4 pb-10">
      <div className="border-b border-border pb-3 space-y-2 print:hidden">
        <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-pill bg-surface border border-border text-[11px] font-semibold text-forest">
          <Sparkles className="w-3 h-3" />
          <span>PYQ Insights • Mobile</span>
        </div>
        <h1 className="font-heading font-bold text-xl text-ink tracking-tight">
          PYQ Trends & Summary Notes
        </h1>
        {ws.canManage && (
          ws.isSuperAdmin ? (
            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                onClick={() => setIsUploadOpen(true)}
                className="py-2 px-3 rounded-pill border border-forest/30 bg-forest/10 text-forest text-xs font-heading font-semibold inline-flex items-center justify-center gap-1.5 min-h-[40px]"
              >
                <UploadCloud className="w-3.5 h-3.5" />
                <span>Upload Papers</span>
              </button>
              <button
                type="button"
                onClick={() => setIsAnalyzeOpen(true)}
                className="py-2 px-3 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center justify-center gap-1.5 min-h-[40px]"
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span>Analyze</span>
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setIsUploadOpen(true)}
              className="w-full py-2.5 px-3 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center justify-center gap-1.5 min-h-[40px]"
            >
              <UploadCloud className="w-3.5 h-3.5" />
              <span>Upload Papers &amp; Get Notes</span>
            </button>
          )
        )}
      </div>

      {/* Mobile Tab Strip */}
      <div className={`grid ${ws.canManage ? 'grid-cols-3' : 'grid-cols-2'} gap-1 p-1 bg-surface-muted rounded-card border border-border print:hidden`}>
        <button
          type="button"
          onClick={() => setMobileTab('notes')}
          className={`py-2 rounded-pill text-[11px] font-heading font-semibold min-h-[36px] ${
            mobileTab === 'notes' ? 'bg-forest text-white shadow-xs' : 'text-ink/65'
          }`}
        >
          Active Notes
        </button>
        <button
          type="button"
          onClick={() => setMobileTab('reports')}
          className={`py-2 rounded-pill text-[11px] font-heading font-semibold min-h-[36px] ${
            mobileTab === 'reports' ? 'bg-ink text-white shadow-xs' : 'text-ink/65'
          }`}
        >
          Reports ({ws.filteredReports.length})
        </button>
        {ws.canManage && (
          <button
            type="button"
            onClick={() => setMobileTab('stock')}
            className={`py-2 rounded-pill text-[11px] font-heading font-semibold min-h-[36px] ${
              mobileTab === 'stock' ? 'bg-ember text-white shadow-xs' : 'text-ink/65'
            }`}
          >
            {ws.isSuperAdmin
              ? `Stock (${ws.filteredPapers.length})`
              : `My Uploads (${ws.myUploadedCount})`}
          </button>
        )}
      </div>

      {mobileTab === 'notes' && (
        ws.isLoadingReport ? (
          <SkeletonPage />
        ) : ws.selectedReport ? (
          <PyqReportViewer
            report={ws.selectedReport}
            canManage={ws.canManage}
            compact
            onToggleStatus={ws.toggleReportStatus}
            onUpdateNote={ws.updateSummaryNote}
            onDownloadDocx={ws.downloadDocx}
            onDeleteReport={ws.deleteReport}
          />
        ) : (
          <div className="bg-surface border border-border rounded-card p-6 text-center text-xs text-ink/60">
            Tap &quot;Reports&quot; to open a summary or analyze past papers.
          </div>
        )
      )}

      {mobileTab === 'reports' && (
        <div className="space-y-2.5">
          {ws.filteredReports.map((rep) => (
            <button
              key={rep.id}
              type="button"
              onClick={() => {
                ws.selectReport(rep.id);
                setMobileTab('notes');
              }}
              className={`w-full p-3.5 rounded-card border text-left ${
                ws.selectedReport?.id === rep.id ? 'border-forest bg-forest/10' : 'border-border bg-surface'
              }`}
            >
              <span className="font-mono text-[10px] font-bold text-forest">
                {rep.board} • {rep.academic_level_display || rep.academic_level || `Class ${rep.standard}`} • {rep.is_global ? 'Global' : 'School'}
              </span>
              <p className="font-heading font-bold text-sm text-ink mt-0.5">{rep.title}</p>
              <p className="text-[11px] font-mono text-ink/60 mt-1">
                {rep.papers_analyzed_count} papers • {rep.total_questions_analyzed} Qs
              </p>
            </button>
          ))}
        </div>
      )}

      {ws.canManage && mobileTab === 'stock' && (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-1 text-[11px]">
            {(['mine', 'all', 'school', 'global'] as const).map((sc) => (
              <button
                key={sc}
                type="button"
                onClick={() => ws.setPaperScopeFilter(sc)}
                className={`px-2.5 py-1 rounded-pill font-heading font-semibold ${
                  ws.paperScopeFilter === sc
                    ? 'bg-ink text-white'
                    : 'bg-surface border border-border text-ink/70'
                }`}
              >
                {sc === 'mine'
                  ? `My Uploads (${ws.myUploadedCount})`
                  : sc === 'all'
                    ? 'All'
                    : sc === 'global'
                      ? 'Global'
                      : 'School'}
              </button>
            ))}
          </div>

          {!ws.isSuperAdmin && ws.canManage && ws.myUploadedCount > 0 && (
            <button
              type="button"
              onClick={() => setIsAnalyzeOpen(true)}
              className="w-full py-2 px-3 rounded-card border border-forest/30 bg-forest/5 text-forest text-xs font-heading font-semibold inline-flex items-center justify-center gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>Generate Notes from Uploaded Papers</span>
            </button>
          )}

          {ws.filteredPapers.length === 0 ? (
            <div className="bg-surface border border-dashed border-border rounded-card p-6 text-center text-xs text-ink/60">
              {ws.paperScopeFilter === 'mine'
                ? 'You have not uploaded any past papers yet.'
                : 'No past papers found in stock.'}
            </div>
          ) : (
            ws.filteredPapers.map((p) => {
              const visualCount = Number(p.extraction_metadata?.visual_count) || 0;
              const uploadedByMe = Boolean(ws.user?.id) && p.uploaded_by === ws.user?.id;
              const uploadedDate = p.created_at ? new Date(p.created_at).toLocaleDateString() : '';
              return (
                <div
                  key={p.id}
                  onClick={() => setPreviewPaperId(p.id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setPreviewPaperId(p.id);
                    }
                  }}
                  className="bg-surface border border-border hover:border-forest/45 rounded-card p-3 flex items-start justify-between gap-2 cursor-pointer transition-colors"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono text-forest">
                      <Database className="w-3 h-3 shrink-0" />
                      <span>
                        {uploadedByMe ? 'Uploaded by You' : p.is_global ? 'Global' : 'School'} • {p.exam_year}
                      </span>
                      {uploadedDate && <span className="text-ink/50">• {uploadedDate}</span>}
                    </div>
                    <p className="font-heading font-bold text-xs text-ink truncate mt-0.5">{p.title}</p>
                    <p className="text-[10px] font-mono text-ink/60">
                      {p.question_count} Qs • {p.total_marks}M
                      {visualCount > 0 ? ` • ${visualCount} Visuals` : ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setPreviewPaperId(p.id);
                      }}
                      className="p-1.5 text-ink/40 hover:text-forest"
                      title="Inspect extracted questions & visuals"
                    >
                      <Eye className="w-4 h-4" />
                    </button>
                    {ws.canManage && (!p.is_global || ws.isSuperAdmin) && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          ws.deletePaper(p.id);
                        }}
                        className="p-1.5 text-ink/40 hover:text-ember"
                        title="Delete paper JSON"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}

      <PyqBatchUploadModal
        isOpen={isUploadOpen}
        isSuperAdmin={ws.isSuperAdmin}
        existingBoards={ws.distinctBoards}
        existingStandards={ws.distinctStandards}
        existingSubjects={ws.distinctSubjects}
        existingMediums={ws.distinctMediums}
        instituteStandards={ws.instituteStandards}
        onClose={() => setIsUploadOpen(false)}
        onUploaded={ws.loadWorkspace}
        onReportGenerated={(rep) => {
          ws.selectReport(rep.id);
          setMobileTab('notes');
        }}
      />

      <PyqAnalyzeModal
        isOpen={isAnalyzeOpen}
        isSuperAdmin={ws.isSuperAdmin}
        defaultBoard={ws.boardFilter !== 'ALL' ? ws.boardFilter : 'CBSE'}
        defaultStandard={ws.standardFilter !== 'ALL' ? ws.standardFilter : 'Class 10'}
        defaultSubject={ws.subjectSearch}
        existingBoards={ws.distinctBoards}
        existingStandards={ws.distinctStandards}
        existingSubjects={ws.distinctSubjects}
        existingMediums={ws.distinctMediums}
        instituteStandards={ws.instituteStandards}
        onClose={() => setIsAnalyzeOpen(false)}
        onAnalyzed={(rep) => {
          ws.loadWorkspace();
          ws.selectReport(rep.id);
          setMobileTab('notes');
        }}
      />

      <PyqPaperDetailModal
        paperId={previewPaperId}
        canManage={ws.canManage}
        isSuperAdmin={ws.isSuperAdmin}
        onVisualDeleted={ws.loadWorkspace}
        onClose={() => setPreviewPaperId(null)}
      />
    </div>
  );
};
