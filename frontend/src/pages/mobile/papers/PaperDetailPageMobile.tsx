import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { papersApi } from '../../../api/papers';
import { useAuth } from '../../../auth/AuthContext';
import type { Paper } from '../../../types';
import { PaperWorkflowNavMobile } from './components/PaperWorkflowNavMobile';
import { FilePlus, Edit3 } from 'lucide-react';
import { EditPaperTitleSubjectModal } from '../../papers/components/EditPaperTitleSubjectModal';
import { TieredVersionsBrowser } from '../../papers/components/TieredVersionsBrowser';
import { RandomVersionsPanel } from '../../papers/components/RandomVersionsPanel';
import { BlueprintTierSummary } from '../../../components/papers/BlueprintTierSummary';
import { SkeletonPaperDetail } from '../../../components/ui/skeleton';

export const PaperDetailPageMobile: React.FC = () => {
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
      <div className="space-y-4 font-body">
        <PaperWorkflowNavMobile currentStep="version" paperId={paperId} backTo={dashboardPath} />
        <div className="rounded-card border border-ember/30 bg-ember/10 text-ember p-3 text-xs font-medium">
          {errorMessage || 'Paper not found.'}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4 font-body">
      <PaperWorkflowNavMobile
        currentStep="version"
        paperId={paperId}
        paperTitle={(paper.title || '').replace(/_/g, ' ')}
        backTo={dashboardPath}
      />

      {/* Overview Card */}
      <div className="p-4 rounded-card bg-surface border border-border shadow-xs space-y-2.5">
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-0.5 min-w-0">
            <h1 className="font-heading font-bold text-lg text-ink break-words [overflow-wrap:anywhere]">
              {(paper.title || '').replace(/_/g, ' ')}
            </h1>
            <div className="text-xs text-ink/60 font-mono">
              {paper.chapter_title || (paper.chapter ? `Chapter #${paper.chapter}` : (paper.subjects && paper.subjects.length > 0 ? paper.subjects.join(', ') : 'Comprehensive Syllabus'))}
            </div>
          </div>
          <span
            className={`pill text-[10px] py-0.5 px-2 shrink-0 ${
              paper.status === 'FINALIZED' ? 'pill-forest' : 'pill-muted'
            }`}
          >
            {paper.status || 'Draft'}
          </span>
        </div>

        {paper.instructions && (
          <div className="pt-2 border-t border-border/50 text-xs text-ink/75 leading-relaxed">
            <span className="font-heading font-semibold text-ink block mb-0.5">Instructions:</span>
            {paper.instructions}
          </div>
        )}

        <div className="flex items-center justify-between pt-2 border-t border-border/50">
          <div className="text-[11px] text-ink/50 font-mono">
            Blueprint #{paper.id}
          </div>
          {hasCapability('CREATE_PAPER') && (
            <button
              type="button"
              onClick={() => setIsEditModalOpen(true)}
              className="px-2.5 py-1 text-xs font-heading font-semibold rounded-pill border border-border bg-bg text-ink/80 hover:text-ink transition-colors inline-flex items-center gap-1 cursor-pointer min-h-[36px]"
            >
              <Edit3 className="w-3 h-3 text-forest" />
              <span>Edit Title / Subject</span>
            </button>
          )}
        </div>

        <BlueprintTierSummary versions={paper.versions || []} />
      </div>

      {/* Action: Configure New Version + Smart Tiered Delivery */}
      {hasCapability('CREATE_PAPER') && (
        <div className="space-y-2">
          {!(paper.versions || []).some((v) => Boolean(v.proficiency_tier)) && (
            <Link
              to={`/papers/${paperId}/configure`}
              className="w-full py-3 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all shadow-xs flex items-center justify-center gap-2 min-h-[48px] cursor-pointer"
            >
              <FilePlus className="w-4 h-4" />
              <span>Configure New Version</span>
            </Link>
          )}
          {hasCapability('ASSIGN_TEST') && (paper.versions || []).some((v) => Boolean(v.proficiency_tier)) && (
            <Link
              to={`/papers/${paperId}/deliver-tiered`}
              className="w-full py-3 px-4 rounded-pill bg-ember text-white font-heading font-semibold text-xs hover:bg-ember/90 active:scale-95 transition-all shadow-xs flex items-center justify-center gap-2 min-h-[48px] cursor-pointer"
            >
              <span>Assign &amp; Print by Tier →</span>
            </Link>
          )}
        </div>
      )}

      {hasCapability('ASSIGN_TEST') && (paper.versions || []).length > 0 && !(paper.versions || []).some((v) => Boolean(v.proficiency_tier)) && (
        <RandomVersionsPanel
          paperId={paperId}
          versions={paper.versions || []}
          onVersionsCreated={() => {
            papersApi.getPaper(paperId).then(setPaper).catch(() => {});
          }}
        />
      )}

      {/* Versions List Feed */}
      <TieredVersionsBrowser
        paperId={paperId}
        versions={paper.versions || []}
        canCreatePaper={hasCapability('CREATE_PAPER')}
        onPaperUpdated={(updated) => setPaper(updated)}
      />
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
