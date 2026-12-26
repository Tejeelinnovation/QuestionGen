import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { papersApi } from '../../../api/papers';
import { useAuth } from '../../../auth/AuthContext';
import type { Paper } from '../../../types';
import { PaperWorkflowNavTablet } from './components/PaperWorkflowNavTablet';
import { SkeletonPaperDetail } from '../../../components/ui/skeleton';
import { EditPaperTitleSubjectModal } from '../../papers/components/EditPaperTitleSubjectModal';
import { TieredVersionsBrowser } from '../../papers/components/TieredVersionsBrowser';
import { RandomVersionsPanel } from '../../papers/components/RandomVersionsPanel';
import { BlueprintTierSummary } from '../../../components/papers/BlueprintTierSummary';
import { Edit3 } from 'lucide-react';

export const PaperDetailPageTablet: React.FC = () => {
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
      <div className="space-y-6 font-body">
        <PaperWorkflowNavTablet currentStep="version" paperId={paperId} />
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
    <div className="space-y-6 font-body pb-16">
      <PaperWorkflowNavTablet
        currentStep="version"
        paperId={paperId}
        paperTitle={(paper.title || '').replace(/_/g, ' ')}
        chapterTitle={paper.chapter_title}
        preferTieredDelivery={versions.some((v) => Boolean(v.proficiency_tier))}
      />

      {/* ── 2-Column Bento Reflow ── */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-start">
        
        {/* Column 1: Blueprint Overview Card */}
        <div className="bg-surface border border-border rounded-card p-6 shadow-card space-y-4 min-w-0 overflow-hidden">
          <div className="space-y-1.5 min-w-0">
            <div className="flex items-center justify-between gap-2 flex-wrap mb-1">
              <span className="pill pill-forest text-[10px]">
                Blueprint #{paper.id}
              </span>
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
            <h1 className="font-heading font-bold text-2xl text-ink tracking-tight break-words [overflow-wrap:anywhere]">
              {(paper.title || '').replace(/_/g, ' ')}
            </h1>
            <div className="text-xs text-ink/70 flex items-center gap-1.5 font-medium">
              <span className="w-1.5 h-1.5 rounded-full bg-forest" />
              <span className="break-words">{paper.chapter_title || (paper.chapter ? `Chapter #${paper.chapter}` : (paper.subjects && paper.subjects.length > 0 ? paper.subjects.join(', ') : 'Comprehensive Syllabus'))}</span>
            </div>
          </div>

          {paper.instructions && (
            <div className="p-3.5 bg-bg rounded-card border border-border/80 text-xs text-ink/75 leading-relaxed">
              <span className="font-heading font-semibold text-ink block mb-1">
                Examination Guidelines:
              </span>
              {paper.instructions}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3 pt-1">
            <div className="bg-bg p-3 rounded-card border border-border text-center">
              <div className="text-[10px] font-mono uppercase text-ink/50">Versions</div>
              <div className="font-heading font-bold text-xl text-forest">{versions.length}</div>
            </div>
            <div className="bg-bg p-3 rounded-card border border-border text-center">
              <div className="text-[10px] font-mono uppercase text-ink/50">Status</div>
              <div className="font-heading font-bold text-base text-ink">{paper.status || 'ACTIVE'}</div>
            </div>
          </div>

          <BlueprintTierSummary versions={versions} />

          {canCreatePaper && (
            <div className="pt-2 space-y-2.5">
              {!versions.some((v) => Boolean(v.proficiency_tier)) && (
                <Link
                  to={`/papers/${paperId}/configure`}
                  id="new-version-btn"
                  className="w-full py-3 px-4 text-xs font-heading font-semibold rounded-pill bg-forest text-white hover:bg-forest/90 active:scale-95 transition-all shadow-sm flex items-center justify-center gap-2 min-h-[44px]"
                >
                  <span>+ Configure New Version</span>
                </Link>
              )}
              {hasCapability('ASSIGN_TEST') && versions.some((v) => Boolean(v.proficiency_tier)) && (
                <Link
                  to={`/papers/${paperId}/deliver-tiered`}
                  id="tiered-deliver-btn"
                  className="w-full py-3 px-4 text-xs font-heading font-semibold rounded-pill bg-ember text-white hover:bg-ember/90 active:scale-95 transition-all shadow-sm flex items-center justify-center gap-2 min-h-[44px]"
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

        {/* Column 2: Tiered & Paraphrased Versions Browser */}
        <div className="min-w-0">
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
