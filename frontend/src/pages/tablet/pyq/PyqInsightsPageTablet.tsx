import React, { useState } from 'react';
import { Sparkles, UploadCloud, Search, Database, Trash2, RefreshCw, Lock, Eye } from 'lucide-react';
import { usePyqWorkspace } from '../../pyq/usePyqWorkspace';
import { PyqReportViewer } from '../../pyq/components/PyqReportViewer';
import { PyqBatchUploadModal } from '../../pyq/components/PyqBatchUploadModal';
import { PyqAnalyzeModal } from '../../pyq/components/PyqAnalyzeModal';
import { PyqPaperDetailModal } from '../../pyq/components/PyqPaperDetailModal';
import { SkeletonPage } from '../../../components/ui/skeleton';

export const PyqInsightsPageTablet: React.FC = () => {
  const ws = usePyqWorkspace();
  const [activeTab, setActiveTab] = useState<'viewer' | 'reports' | 'stock'>('viewer');
  const [isUploadOpen, setIsUploadOpen] = useState(false);
  const [isAnalyzeOpen, setIsAnalyzeOpen] = useState(false);
  const [previewPaperId, setPreviewPaperId] = useState<number | null>(null);

  if (ws.isLoading) return <SkeletonPage />;

  if (!ws.canView) {
    return (
      <div className="min-h-[55vh] flex items-center justify-center">
        <div className="max-w-md w-full bg-surface border border-border rounded-2xl p-6 text-center space-y-2.5">
          <Lock className="w-7 h-7 text-amber-600 mx-auto" />
          <h2 className="font-heading font-bold text-base text-ink">PYQ Insights Disabled</h2>
          <p className="text-xs text-ink/65">
            Contact your School Admin or Super Admin to enable PYQ Trend & Revision Notes.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="border-b border-border pb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 print:hidden">
        <div>
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-pill bg-surface border border-border text-[11px] font-semibold text-forest mb-1">
            <Sparkles className="w-3 h-3" />
            <span>PYQ Insights • Tablet</span>
          </div>
          <h1 className="font-heading font-bold text-2xl text-ink tracking-tight">
            Past Paper Trends & Notes
          </h1>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={ws.loadWorkspace}
            className="px-3.5 py-2 rounded-pill border border-border bg-surface text-xs font-heading font-semibold cursor-pointer min-h-[40px]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
          {ws.canManage && (
            ws.isSuperAdmin ? (
              <>
                <button
                  type="button"
                  onClick={() => setIsUploadOpen(true)}
                  className="px-4 py-2 rounded-pill border border-forest/30 bg-forest/10 text-forest text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer min-h-[40px]"
                >
                  <UploadCloud className="w-3.5 h-3.5" />
                  <span>Upload Papers</span>
                </button>
                <button
                  type="button"
                  onClick={() => setIsAnalyzeOpen(true)}
                  className="px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer min-h-[40px]"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Analyze</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => setIsUploadOpen(true)}
                className="px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer min-h-[40px]"
              >
                <UploadCloud className="w-3.5 h-3.5" />
                <span>Upload Papers &amp; Get Notes</span>
              </button>
            )
          )}
        </div>
      </div>

      {/* Tablet Segmented Switcher */}
      <div className="flex items-center gap-2 border-b border-border pb-2 overflow-x-auto print:hidden">
        <button
          type="button"
          onClick={() => setActiveTab('viewer')}
          className={`px-4 py-2 rounded-pill text-xs font-heading font-semibold min-h-[40px] cursor-pointer ${
            activeTab === 'viewer' ? 'bg-forest text-white' : 'text-ink/70 hover:bg-surface-muted'
          }`}
        >
          Active Report
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('reports')}
          className={`px-4 py-2 rounded-pill text-xs font-heading font-semibold min-h-[40px] cursor-pointer ${
            activeTab === 'reports' ? 'bg-ink text-white' : 'text-ink/70 hover:bg-surface-muted'
          }`}
        >
          {ws.canManage ? `All Reports (${ws.filteredReports.length})` : `Revision Notes (${ws.filteredReports.length})`}
        </button>
        {ws.canManage && (
          <button
            type="button"
            onClick={() => setActiveTab('stock')}
            className={`px-4 py-2 rounded-pill text-xs font-heading font-semibold min-h-[40px] cursor-pointer ${
              activeTab === 'stock' ? 'bg-ember text-white' : 'text-ink/70 hover:bg-surface-muted'
            }`}
          >
            {ws.isSuperAdmin
              ? `Paper Stock (${ws.filteredPapers.length})`
              : `My Uploads (${ws.myUploadedCount})`}
          </button>
        )}
      </div>

      {activeTab === 'viewer' && (
        ws.isLoadingReport ? (
          <SkeletonPage />
        ) : ws.selectedReport ? (
          <PyqReportViewer
            report={ws.selectedReport}
            canManage={ws.canManage}
            onToggleStatus={ws.toggleReportStatus}
            onUpdateNote={ws.updateSummaryNote}
            onDownloadDocx={ws.downloadDocx}
            onDeleteReport={ws.deleteReport}
          />
        ) : (
          <div className="bg-surface border border-border rounded-card p-8 text-center text-xs text-ink/60">
            Select a report from &quot;All Reports&quot; or analyze uploaded past papers.
          </div>
        )
      )}

      {activeTab === 'reports' && (
        <div className="space-y-4">
          <div className="grid grid-cols-3 gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-ink/40 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={ws.subjectSearch}
                onChange={(e) => ws.setSubjectSearch(e.target.value)}
                placeholder="Search subject..."
                className="w-full pl-8 pr-3 py-2 rounded-card bg-surface border border-border text-xs"
              />
            </div>
            <select
              value={ws.boardFilter}
              onChange={(e) => ws.setBoardFilter(e.target.value)}
              className="px-3 py-2 rounded-card bg-surface border border-border text-xs"
            >
              <option value="ALL">All Boards</option>
              {ws.distinctBoards.map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
            <select
              value={ws.standardFilter}
              onChange={(e) => ws.setStandardFilter(e.target.value)}
              className="px-3 py-2 rounded-card bg-surface border border-border text-xs"
            >
              <option value="ALL">All Levels</option>
              {ws.distinctStandards.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            {ws.filteredReports.map((rep) => (
              <button
                key={rep.id}
                type="button"
                onClick={() => {
                  ws.selectReport(rep.id);
                  setActiveTab('viewer');
                }}
                className={`p-4 rounded-card border text-left transition-all cursor-pointer ${
                  ws.selectedReport?.id === rep.id
                    ? 'border-forest bg-forest/10'
                    : 'border-border bg-surface hover:bg-surface-muted'
                }`}
              >
                <span className="font-mono text-[10px] font-bold text-forest">
                  {rep.board} • {rep.academic_level_display || rep.academic_level || `Class ${rep.standard}`} • {rep.is_global ? 'Global' : 'School'}
                </span>
                <p className="font-heading font-bold text-sm text-ink mt-1">{rep.title}</p>
                <p className="text-[11px] font-mono text-ink/60 mt-1">
                  {rep.papers_analyzed_count} papers • {rep.total_questions_analyzed} Qs
                </p>
              </button>
            ))}
          </div>
        </div>
      )}

      {ws.canManage && activeTab === 'stock' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {(['mine', 'all', 'school', 'global'] as const).map((sc) => (
                <button
                  key={sc}
                  type="button"
                  onClick={() => ws.setPaperScopeFilter(sc)}
                  className={`px-3 py-1.5 rounded-pill font-heading font-semibold cursor-pointer ${
                    ws.paperScopeFilter === sc
                      ? 'bg-ink text-white'
                      : 'bg-surface border border-border text-ink/70'
                  }`}
                >
                  {sc === 'mine'
                    ? `My Uploads (${ws.myUploadedCount})`
                    : sc === 'all'
                      ? 'All Stock'
                      : sc === 'global'
                        ? 'Global'
                        : 'Institution'}
                </button>
              ))}
            </div>
            {!ws.isSuperAdmin && ws.canManage && ws.myUploadedCount > 0 && (
              <button
                type="button"
                onClick={() => setIsAnalyzeOpen(true)}
                className="px-3.5 py-1.5 rounded-pill border border-forest/30 bg-forest/10 text-forest text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer"
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span>Generate Notes from Uploaded Papers</span>
              </button>
            )}
          </div>

          {ws.filteredPapers.length === 0 ? (
            <div className="bg-surface border border-dashed border-border rounded-card p-8 text-center text-xs text-ink/60">
              {ws.paperScopeFilter === 'mine'
                ? 'You have not uploaded any past papers yet.'
                : 'No past papers found in stock.'}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              {ws.filteredPapers.map((p) => {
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
                    className="bg-surface border border-border hover:border-forest/45 rounded-card p-3.5 flex items-start justify-between gap-2 cursor-pointer transition-colors"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono text-forest">
                        <Database className="w-3 h-3 shrink-0" />
                        <span>
                          {uploadedByMe ? 'Uploaded by You' : p.is_global ? 'Global Stock' : 'School Stock'} • {p.exam_year}
                        </span>
                        {uploadedDate && <span className="text-ink/50">• {uploadedDate}</span>}
                      </div>
                      <p className="font-heading font-bold text-xs text-ink truncate mt-1">{p.title}</p>
                      <p className="text-[11px] font-mono text-ink/60 mt-0.5">
                        {p.question_count} Qs • {p.total_marks}M • {p.medium}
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
                        className="p-1.5 text-ink/40 hover:text-forest cursor-pointer"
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
                          className="p-1.5 text-ink/40 hover:text-ember cursor-pointer"
                          title="Delete paper JSON"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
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
          setActiveTab('viewer');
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
          setActiveTab('viewer');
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
