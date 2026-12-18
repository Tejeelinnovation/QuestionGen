import React, { useState } from 'react';
import {
  Sparkles,
  UploadCloud,
  Search,
  Database,
  Trash2,
  FileText,
  RefreshCw,
  AlertCircle,
  Lock,
  Eye,
} from 'lucide-react';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { PyqInsightsPageTablet } from '../tablet/pyq/PyqInsightsPageTablet';
import { PyqInsightsPageMobile } from '../mobile/pyq/PyqInsightsPageMobile';
import { usePyqWorkspace } from './usePyqWorkspace';
import { PyqReportViewer } from './components/PyqReportViewer';
import { PyqBatchUploadModal } from './components/PyqBatchUploadModal';
import { PyqAnalyzeModal } from './components/PyqAnalyzeModal';
import { PyqPaperDetailModal } from './components/PyqPaperDetailModal';
import { SkeletonPage } from '../../components/ui/skeleton';

const PyqInsightsPageDesktop: React.FC = () => {
  const ws = usePyqWorkspace();
  const [sidebarTab, setSidebarTab] = useState<'reports' | 'stock'>('reports');
  const [isUploadOpen, setIsUploadOpen] = useState(false);
  const [isAnalyzeOpen, setIsAnalyzeOpen] = useState(false);
  const [previewPaperId, setPreviewPaperId] = useState<number | null>(null);

  if (ws.isLoading) {
    return <SkeletonPage />;
  }

  if (!ws.canView) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="max-w-md w-full bg-surface border border-border rounded-2xl p-8 text-center space-y-3 shadow-card">
          <div className="w-12 h-12 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-600 flex items-center justify-center mx-auto">
            <Lock className="w-6 h-6" />
          </div>
          <h2 className="font-heading font-bold text-lg text-ink">PYQ Insights Disabled</h2>
          <p className="text-xs text-ink/65 leading-relaxed">
            Previous Year Paper analysis is not enabled for your institution or account yet. Contact your School Admin or Super Admin.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* ── Top Header ── */}
      <div className="border-b border-border pb-5 flex flex-col xl:flex-row xl:items-end justify-between gap-4 print:hidden">
        <div className="space-y-1.5">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-pill bg-surface border border-border text-xs font-semibold text-forest">
            <Sparkles className="w-3.5 h-3.5 text-forest" />
            <span>PYQ Trend & Revision Notes Studio</span>
          </div>
          <h1 className="font-heading font-bold text-3xl text-ink tracking-tight">
            Previous Year Question Insights
          </h1>
          <p className="text-sm text-ink/70 max-w-2xl">
            Spot repeating topics, marks weightage, and high-yield revision summary notes across Global Board Stock and your school&apos;s uploaded past papers.
          </p>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap">
          <button
            type="button"
            onClick={ws.loadWorkspace}
            className="px-3.5 py-2 rounded-pill border border-border bg-surface text-xs font-heading font-semibold text-ink hover:bg-surface-muted inline-flex items-center gap-1.5 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Refresh</span>
          </button>
          {ws.canManage && (
            ws.isSuperAdmin ? (
              <>
                <button
                  type="button"
                  onClick={() => setIsUploadOpen(true)}
                  className="px-4 py-2 rounded-pill border border-forest/30 bg-forest/10 text-forest hover:bg-forest hover:text-white text-xs font-heading font-semibold inline-flex items-center gap-1.5 transition-all cursor-pointer active:scale-95"
                >
                  <UploadCloud className="w-3.5 h-3.5" />
                  <span>Upload Past Papers</span>
                </button>
                <button
                  type="button"
                  onClick={() => setIsAnalyzeOpen(true)}
                  className="px-4 py-2 rounded-pill bg-forest text-white hover:bg-forest/90 text-xs font-heading font-semibold inline-flex items-center gap-1.5 transition-all shadow-xs cursor-pointer active:scale-95"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Analyze &amp; Generate Notes</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => setIsUploadOpen(true)}
                className="px-4 py-2 rounded-pill bg-forest text-white hover:bg-forest/90 text-xs font-heading font-semibold inline-flex items-center gap-1.5 transition-all shadow-xs cursor-pointer active:scale-95"
              >
                <UploadCloud className="w-3.5 h-3.5" />
                <span>Upload Papers &amp; Get Notes</span>
              </button>
            )
          )}
        </div>
      </div>

      {ws.errorMessage && (
        <div className="p-4 rounded-card bg-ember/10 border border-ember/25 text-ember text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{ws.errorMessage}</span>
        </div>
      )}

      {/* ── Bento Layout: Left Selector (4 cols) + Right Report Viewer (8 cols) ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <aside className="lg:col-span-4 bg-surface border border-border rounded-card p-4 shadow-card space-y-4 print:hidden">
          {/* Filters */}
          <div className="space-y-2.5">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-ink/40 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={ws.subjectSearch}
                onChange={(e) => ws.setSubjectSearch(e.target.value)}
                placeholder="Search subject or title..."
                className="w-full pl-8 pr-3 py-2 rounded-card bg-bg border border-border text-xs focus:border-forest focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <select
                value={ws.boardFilter}
                onChange={(e) => ws.setBoardFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded-card bg-bg border border-border text-xs focus:border-forest focus:outline-none"
              >
                <option value="ALL">All Boards</option>
                {ws.distinctBoards.map((b) => (
                  <option key={b} value={b}>{b}</option>
                ))}
              </select>

              <select
                value={ws.standardFilter}
                onChange={(e) => ws.setStandardFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded-card bg-bg border border-border text-xs focus:border-forest focus:outline-none"
              >
                <option value="ALL">All Levels</option>
                {ws.distinctStandards.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>
          </div>

          {/* Sidebar Tabs */}
          {ws.canManage ? (
            <div className="grid grid-cols-2 gap-1 p-1 rounded-card bg-surface-muted border border-border">
              <button
                type="button"
                onClick={() => setSidebarTab('reports')}
                className={`py-1.5 rounded-pill text-xs font-heading font-semibold transition-all cursor-pointer ${
                  sidebarTab === 'reports' ? 'bg-ink text-white shadow-xs' : 'text-ink/65 hover:text-ink'
                }`}
              >
                Summary Reports ({ws.filteredReports.length})
              </button>
              <button
                type="button"
                onClick={() => setSidebarTab('stock')}
                className={`py-1.5 rounded-pill text-xs font-heading font-semibold transition-all cursor-pointer ${
                  sidebarTab === 'stock' ? 'bg-forest text-white shadow-xs' : 'text-ink/65 hover:text-ink'
                }`}
              >
                {ws.isSuperAdmin
                  ? `Paper Stock (${ws.filteredPapers.length})`
                  : `My Uploads (${ws.myUploadedCount})`}
              </button>
            </div>
          ) : (
            <div className="px-3 py-2 rounded-card bg-surface-muted border border-border text-xs font-heading font-semibold text-ink">
              Published Revision Notes ({ws.filteredReports.length})
            </div>
          )}

          {(!ws.canManage || sidebarTab === 'reports') ? (
            <div className="space-y-2 max-h-[60vh] overflow-y-auto pr-1">
              {ws.filteredReports.length === 0 ? (
                <div className="p-6 text-center text-xs text-ink/55 border border-dashed border-border rounded-card">
                  No revision reports yet. {ws.canManage ? 'Upload papers or click "Analyze & Generate Notes".' : 'Check back once teachers publish notes.'}
                </div>
              ) : (
                ws.filteredReports.map((rep) => {
                  const active = ws.selectedReport?.id === rep.id;
                  return (
                    <button
                      key={rep.id}
                      type="button"
                      onClick={() => ws.selectReport(rep.id)}
                      className={`w-full text-left p-3 rounded-card border transition-all cursor-pointer ${
                        active
                          ? 'border-forest bg-forest/10 shadow-xs'
                          : 'border-border bg-bg/50 hover:bg-surface-muted'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="font-mono text-[10px] font-bold text-forest">
                          {rep.board} • {rep.academic_level_display || rep.academic_level || `Class ${rep.standard}`}
                        </span>
                        <span className="font-mono text-[10px] text-ink/50">
                          {rep.is_global ? 'Global' : 'School'}
                        </span>
                      </div>
                      <p className="font-heading font-bold text-xs text-ink line-clamp-2">
                        {rep.title}
                      </p>
                      <p className="text-[10px] font-mono text-ink/60 mt-1">
                        {rep.papers_analyzed_count} papers • {rep.total_questions_analyzed} Qs
                      </p>
                    </button>
                  );
                })
              )}
            </div>
          ) : (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center gap-1 text-[11px]">
                {(['mine', 'all', 'school', 'global'] as const).map((sc) => (
                  <button
                    key={sc}
                    type="button"
                    onClick={() => ws.setPaperScopeFilter(sc)}
                    className={`px-2.5 py-1 rounded-pill font-heading font-semibold cursor-pointer ${
                      ws.paperScopeFilter === sc
                        ? 'bg-ink text-white'
                        : 'bg-bg border border-border text-ink/65'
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
                  className="w-full py-1.5 px-3 rounded-card border border-forest/30 bg-forest/5 hover:bg-forest/10 text-forest text-[11px] font-heading font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <Sparkles className="w-3 h-3" />
                  <span>Generate Notes from Uploaded Papers</span>
                </button>
              )}

              <div className="space-y-2 max-h-[55vh] overflow-y-auto pr-1">
                {ws.filteredPapers.length === 0 ? (
                  <div className="p-6 text-center text-xs text-ink/55 border border-dashed border-border rounded-card">
                    {ws.paperScopeFilter === 'mine'
                      ? 'You have not uploaded any past papers yet for current filters.'
                      : 'No past papers found in stock for current filters.'}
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
                        className="p-2.5 rounded-card border border-border bg-bg/60 hover:border-forest/45 flex items-start justify-between gap-2 text-xs cursor-pointer transition-colors"
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-ink/60">
                            <Database className="w-3 h-3 text-forest shrink-0" />
                            <span>{uploadedByMe ? 'Uploaded by You' : p.is_global ? 'Global Stock' : 'School Stock'}</span>
                            <span>•</span>
                            <span className="font-bold text-ink">{p.exam_year}</span>
                            {uploadedDate && <span>• {uploadedDate}</span>}
                          </div>
                          <p className="font-heading font-bold text-ink truncate mt-0.5">{p.title}</p>
                          <p className="text-[10px] font-mono text-ink/55">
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
                            className="p-1 text-ink/40 hover:text-forest cursor-pointer"
                            title="Inspect extracted questions & visuals"
                          >
                            <Eye className="w-3.5 h-3.5" />
                          </button>
                          {ws.canManage && (!p.is_global || ws.isSuperAdmin) && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                ws.deletePaper(p.id);
                              }}
                              className="p-1 text-ink/40 hover:text-ember cursor-pointer"
                              title="Delete paper JSON"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </aside>

        {/* Main Detail Workspace */}
        <section className="lg:col-span-8">
          {ws.isLoadingReport ? (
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
            <div className="bg-surface border-2 border-dashed border-border rounded-card p-10 text-center space-y-3">
              <FileText className="w-8 h-8 text-forest mx-auto" />
              <h3 className="font-heading font-bold text-lg text-ink">
                Select or Generate a PYQ Revision Report
              </h3>
              <p className="text-xs text-ink/65 max-w-md mx-auto">
                {ws.isSuperAdmin
                  ? 'Upload 2–10 past-year papers into Global Stock or analyze existing papers to generate topic repeat frequency and summary notes.'
                  : 'Upload your past-year papers or photos to get structured topic repeat analysis, diagrams, and exam summary notes automatically.'}
              </p>
              {ws.canManage && (
                <div className="flex items-center justify-center gap-2 pt-2">
                  {ws.isSuperAdmin ? (
                    <>
                      <button
                        type="button"
                        onClick={() => setIsUploadOpen(true)}
                        className="px-4 py-2 rounded-pill border border-forest/30 bg-forest/10 text-forest text-xs font-heading font-semibold cursor-pointer"
                      >
                        Upload Past Papers
                      </button>
                      <button
                        type="button"
                        onClick={() => setIsAnalyzeOpen(true)}
                        className="px-4 py-2 rounded-pill bg-forest text-white text-xs font-heading font-semibold cursor-pointer"
                      >
                        Analyze &amp; Generate Notes
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setIsUploadOpen(true)}
                      className="px-5 py-2.5 rounded-pill bg-forest text-white text-xs font-heading font-semibold cursor-pointer inline-flex items-center gap-1.5"
                    >
                      <UploadCloud className="w-3.5 h-3.5" />
                      <span>Upload Papers &amp; Get Notes</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </section>
      </div>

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

export const PyqInsightsPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') return <PyqInsightsPageMobile />;
  if (breakpoint === 'tablet') return <PyqInsightsPageTablet />;
  return <PyqInsightsPageDesktop />;
};
