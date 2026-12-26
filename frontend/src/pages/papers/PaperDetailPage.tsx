import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { papersApi } from '../../api/papers';
import { useAuth } from '../../auth/AuthContext';
import type { Paper } from '../../types';
import { PaperWorkflowNav } from './components/PaperWorkflowNav';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import { PaperDetailPageTablet } from '../tablet/papers/PaperDetailPageTablet';
import { PaperDetailPageMobile } from '../mobile/papers/PaperDetailPageMobile';
import { SkeletonPaperDetail } from '../../components/ui/skeleton';
import { EditPaperTitleSubjectModal } from './components/EditPaperTitleSubjectModal';
import { TieredVersionsBrowser } from './components/TieredVersionsBrowser';
import { RandomVersionsPanel } from './components/RandomVersionsPanel';
import { BlueprintTierSummary } from '../../components/papers/BlueprintTierSummary';
import { Edit3 } from 'lucide-react';

const PaperDetailPageDesktop: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const paperId = Number(id);
  const { hasCapability, dashboardPath } = useAuth();

  const [paper, setPaper] = useState<Paper | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);

  useEffect(() => {
    const fetchPaper = async () => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const data = await papersApi.getPaper(paperId);
        setPaper(data);
      } catch (err: any) {
        setErrorMessage(
          err.response?.data?.detail || 'Failed to load question paper details.'
        );
      } finally {
        setIsLoading(false);
      }
    };

    if (paperId) {
      fetchPaper();
    }
  }, [paperId]);

  if (isLoading) {
    return <SkeletonPaperDetail />;
  }

  if (errorMessage || !paper) {
    return (
      <div className="space-y-6">
        <PaperWorkflowNav currentStep="version" paperId={paperId} />
        <div className="p-4 space-y-4">
          {errorMessage && (
            <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-4 text-xs font-medium">
              {errorMessage}
            </div>
          )}
          <Link
            to={dashboardPath}
            className="text-xs font-heading font-semibold text-forest hover:underline"
          >
            ← Return to Dashboard
          </Link>
        </div>
      </div>
    );
  }

  const canCreatePaper = hasCapability('CREATE_PAPER');
  const versions = paper.versions || [];

  return (
    <div className="space-y-8">
      {/* Workflow Navigation */}
      <PaperWorkflowNav
        currentStep="version"
        paperId={paperId}
        paperTitle={paper.title}
        chapterTitle={paper.chapter_title}
        preferTieredDelivery={versions.some((v) => Boolean(v.proficiency_tier))}
      />

      {/* Asymmetric 2-Column Layout (Ref 09: Blog Cards Stacked Rhythm) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        
        {/* Left Column: Blueprint Metadata Card & Action (4 cols) */}
        <div className="lg:col-span-4 lg:sticky lg:top-6 space-y-6 min-w-0">
          <div className="bg-surface border border-border rounded-card p-6 shadow-card space-y-5 overflow-hidden">
            <div className="space-y-2 min-w-0">
              <div className="flex items-center justify-between gap-2 flex-wrap mb-1">
                <div className="inline-flex items-center gap-2 px-3 py-1 rounded-pill bg-bg border border-border text-xs font-semibold text-forest">
                  <span className="w-2 h-2 rounded-full bg-forest" />
                  Paper Blueprint #{paper.id}
                </div>
                {canCreatePaper && (
                  <button
                    type="button"
                    onClick={() => setIsEditModalOpen(true)}
                    className="px-2.5 py-1 text-xs font-heading font-semibold rounded-pill border border-border bg-bg text-ink/70 hover:text-ink hover:bg-surface-muted transition-colors inline-flex items-center gap-1 cursor-pointer"
                    title="Modify examination title and academic subject"
                  >
                    <Edit3 className="w-3 h-3 text-forest" />
                    <span>Edit Title / Subject</span>
                  </button>
                )}
              </div>
              <h1 className="font-heading font-bold text-2xl text-ink tracking-tight break-words break-all [overflow-wrap:anywhere]">
                {(paper.title || '').replace(/_/g, ' ')}
              </h1>
              <div className="text-xs text-ink/70 flex items-center gap-1.5 font-medium">
                <span className="w-1.5 h-1.5 rounded-full bg-forest" />
                <span className="break-words">{paper.chapter_title || (paper.chapter ? `Chapter #${paper.chapter}` : (paper.subjects && paper.subjects.length > 0 ? paper.subjects.join(', ') : 'Comprehensive Syllabus'))}</span>
              </div>
            </div>

            {paper.instructions && (
              <div className="p-3.5 bg-bg rounded-card border border-border/80 text-xs text-ink/75 leading-relaxed break-words [overflow-wrap:anywhere]">
                <span className="font-heading font-semibold block text-ink mb-1">
                  Examination Guidelines:
                </span>
                {paper.instructions}
              </div>
            )}

            <div className="grid grid-cols-2 gap-3 pt-1">
              <div className="bg-bg p-3 rounded-card border border-border/70">
                <div className="text-[10px] font-mono uppercase text-ink/50">
                  Total Versions
                </div>
                <div className="font-heading font-bold text-xl text-forest">
                  {versions.length}
                </div>
              </div>
              <div className="bg-bg p-3 rounded-card border border-border/70">
                <div className="text-[10px] font-mono uppercase text-ink/50">
                  Paper Status
                </div>
                <div className="font-heading font-bold text-base text-ink truncate">
                  {paper.status || 'ACTIVE'}
                </div>
              </div>
            </div>

            <BlueprintTierSummary versions={versions} />

            {canCreatePaper && (
              <div className="pt-2 border-t border-border space-y-2.5">
                {!versions.some((v) => Boolean(v.proficiency_tier)) && (
                  <Link
                    to={`/papers/${paperId}/configure`}
                    id="new-version-btn"
                    className="w-full py-2.5 px-4 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90 transition-all shadow-sm flex items-center justify-center gap-2"
                  >
                    <span>+ Configure New Version</span>
                  </Link>
                )}
                {hasCapability('ASSIGN_TEST') && versions.some((v) => Boolean(v.proficiency_tier)) && (
                  <Link
                    to={`/papers/${paperId}/deliver-tiered`}
                    id="tiered-deliver-btn"
                    className="w-full py-2.5 px-4 text-xs font-heading font-semibold rounded-pill bg-ember text-white hover:bg-ember/90 transition-all shadow-sm flex items-center justify-center gap-2"
                  >
                    <span>Assign &amp; Print by Tier →</span>
                  </Link>
                )}
              </div>
            )}
            {hasCapability('ASSIGN_TEST') && versions.length > 0 && !versions.some((v) => Boolean(v.proficiency_tier)) && (
              <RandomVersionsPanel
                paperId={paperId}
                versions={versions}
                onVersionsCreated={() => {
                  papersApi.getPaper(paperId).then(setPaper).catch(() => {});
                }}
              />
            )}
          </div>
        </div>

        {/* Right Column: Stacked Version Cards with Tier & Variant Filtering (8 cols) */}
        <div className="lg:col-span-8 min-w-0">
          <TieredVersionsBrowser
            paperId={paperId}
            versions={versions}
            canCreatePaper={canCreatePaper}
            onPaperUpdated={(updated) => setPaper(updated)}
          />
        </div>

      </div>
      {paper && (
        <EditPaperTitleSubjectModal
          isOpen={isEditModalOpen}
          onClose={() => setIsEditModalOpen(false)}
          paperId={paper.id}
          initialTitle={paper.title}
          initialSubject={paper.subjects && paper.subjects.length > 0 ? paper.subjects[0] : ''}
          onSaved={(newTitle, newSubj) => {
            setPaper((prev) => (prev ? {
              ...prev,
              title: newTitle,
              subjects: newSubj ? [newSubj] : prev.subjects,
            } : null));
          }}
        />
      )}
    </div>
  );
};
export const PaperDetailPage: React.FC = () => {
  const breakpoint = useBreakpoint();
  if (breakpoint === 'mobile') {
    return <PaperDetailPageMobile key="mobile" />;
  }
  if (breakpoint === 'tablet') {
    return <PaperDetailPageTablet key="tablet" />;
  }
  return <PaperDetailPageDesktop key="desktop" />;
};

