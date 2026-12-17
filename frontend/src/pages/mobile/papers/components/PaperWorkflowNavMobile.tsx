import React from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronLeft, Home, Layers } from 'lucide-react';
import { useAuth } from '../../../../auth/AuthContext';

export type WorkflowStep = 'setup' | 'configure' | 'review' | 'version' | 'deliver' | 'print';

interface StepMeta {
  stepNumber: number;
  totalSteps: number;
  label: string;
}

const STEP_META: Record<WorkflowStep, StepMeta> = {
  setup: { stepNumber: 1, totalSteps: 5, label: 'Paper Blueprint' },
  configure: { stepNumber: 2, totalSteps: 5, label: 'Question Criteria' },
  review: { stepNumber: 3, totalSteps: 5, label: 'Review & Reorder' },
  version: { stepNumber: 4, totalSteps: 5, label: 'Version Finalize' },
  deliver: { stepNumber: 5, totalSteps: 5, label: 'Schedule Delivery' },
  print: { stepNumber: 5, totalSteps: 5, label: 'Print Summary' },
};

interface PaperWorkflowNavMobileProps {
  currentStep: WorkflowStep;
  paperId?: number;
  paperTitle?: string;
  backTo?: string;
}

export const PaperWorkflowNavMobile: React.FC<PaperWorkflowNavMobileProps> = ({
  currentStep,
  paperId,
  paperTitle,
  backTo,
}) => {
  const navigate = useNavigate();
  const { dashboardPath } = useAuth();
  const meta = STEP_META[currentStep];

  const handleBack = () => {
    if (backTo) {
      navigate(backTo);
    } else {
      navigate(-1);
    }
  };

  return (
    <div className="pb-3 border-b border-border space-y-1.5 font-body">
      <div className="flex items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleBack}
            className="inline-flex items-center gap-1 font-heading font-semibold text-forest active:scale-95 transition-transform cursor-pointer py-1"
          >
            <ChevronLeft className="w-4 h-4" />
            <span>Back</span>
          </button>
          {paperId && (
            <Link
              to={`/papers/${paperId}`}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill border border-forest/30 bg-forest/10 text-forest font-heading font-semibold text-[11px]"
            >
              <Layers className="w-3 h-3" />
              <span>All Sets</span>
            </Link>
          )}
          <Link
            to={dashboardPath}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill border border-border bg-surface text-ink/75 font-heading font-semibold text-[11px]"
            aria-label="Go to Main Dashboard"
          >
            <Home className="w-3 h-3" />
            <span>Home</span>
          </Link>
        </div>

        <span className="font-mono text-[11px] text-ink/60 bg-surface px-2.5 py-0.5 rounded-pill border border-border shrink-0">
          Step {meta.stepNumber} of {meta.totalSteps}
        </span>
      </div>

      <div className="flex items-baseline justify-between gap-2">
        <h2 className="font-heading font-bold text-sm text-ink truncate">
          {meta.label}
        </h2>
        {paperTitle && (
          <span className="text-[11px] text-ink/60 truncate max-w-[150px]" title={paperTitle}>
            {paperTitle.replace(/_/g, ' ')}
          </span>
        )}
      </div>
    </div>
  );
};
