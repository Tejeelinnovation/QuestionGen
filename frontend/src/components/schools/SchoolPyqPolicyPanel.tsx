import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Sparkles, Users, GraduationCap, ShieldCheck, ExternalLink, Loader2 } from 'lucide-react';
import { usersApi, type SchoolPyqPolicyResponse } from '../../api/users';
import { useToast } from '../../context/ToastContext';

interface SchoolPyqPolicyPanelProps {
  schoolId: number;
  compact?: boolean;
}

const AUDIENCE_OPTIONS: {
  value: 'NONE' | 'TEACHERS' | 'STUDENTS' | 'BOTH';
  label: string;
  shortLabel: string;
  hint: string;
}[] = [
  { value: 'NONE', label: 'Disabled', shortLabel: 'Off', hint: 'Only School Admin' },
  { value: 'TEACHERS', label: 'Teachers Only', shortLabel: 'Teachers', hint: 'Upload & Publish' },
  { value: 'STUDENTS', label: 'Students Only', shortLabel: 'Students', hint: 'View Notes Only' },
  { value: 'BOTH', label: 'Teachers & Students', shortLabel: 'Both', hint: 'Full Institutional Access' },
];

export const SchoolPyqPolicyPanel: React.FC<SchoolPyqPolicyPanelProps> = ({
  schoolId,
  compact = false,
}) => {
  const toast = useToast();
  const [policy, setPolicy] = useState<SchoolPyqPolicyResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    usersApi
      .getSchoolPyqPolicy(schoolId)
      .then((res) => {
        if (active) setPolicy(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [schoolId]);

  if (loading || !policy || !policy.pyq_analysis_enabled) {
    return null;
  }

  const handleSelectAudience = async (audience: 'NONE' | 'TEACHERS' | 'STUDENTS' | 'BOTH') => {
    if (updating || policy.audience === audience) return;
    setUpdating(true);
    try {
      const updated = await usersApi.setSchoolPyqPolicy(schoolId, audience);
      setPolicy(updated);
      toast.success(`PYQ Insights access updated to: ${AUDIENCE_OPTIONS.find(o => o.value === audience)?.label}`);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to update PYQ access policy.');
    } finally {
      setUpdating(false);
    }
  };

  return (
    <div className="bg-surface border border-border rounded-card p-4 shadow-card space-y-3">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div className="flex items-start gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-forest/10 border border-forest/20 flex items-center justify-center text-forest shrink-0 mt-0.5">
            <Sparkles className="w-4 h-4" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h3 className="font-heading font-bold text-sm text-ink">
                PYQ Trend & Revision Notes Access
              </h3>
              <span className="px-2 py-0.5 rounded-pill bg-lime/40 text-ink font-mono text-[10px] font-bold">
                ENABLED BY SUPER ADMIN
              </span>
            </div>
            <p className="text-[11px] text-ink/65 mt-0.5">
              Choose who in your institution can access Previous Year Paper analysis and revision notes.
            </p>
          </div>
        </div>

        <Link
          to="/pyq-insights"
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-pill bg-forest text-white text-xs font-heading font-semibold hover:bg-forest/90 active:scale-95 transition-all shrink-0 self-start sm:self-auto"
        >
          <span>Open PYQ Workspace</span>
          <ExternalLink className="w-3.5 h-3.5" />
        </Link>
      </div>

      <div className={`grid ${compact ? 'grid-cols-2' : 'grid-cols-2 sm:grid-cols-4'} gap-2`}>
        {AUDIENCE_OPTIONS.map((opt) => {
          const active = policy.audience === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              disabled={updating}
              onClick={() => handleSelectAudience(opt.value)}
              className={`p-2.5 rounded-card border text-left transition-all cursor-pointer active:scale-95 disabled:opacity-60 ${
                active
                  ? 'border-forest bg-forest/10 text-ink shadow-xs'
                  : 'border-border bg-bg hover:bg-surface-muted text-ink/75'
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="font-heading font-bold text-xs">
                  {compact ? opt.shortLabel : opt.label}
                </span>
                {updating && active ? (
                  <Loader2 className="w-3 h-3 animate-spin text-forest" />
                ) : active ? (
                  <ShieldCheck className="w-3.5 h-3.5 text-forest" />
                ) : null}
              </div>
              <span className="block text-[10px] text-ink/55 mt-0.5">{opt.hint}</span>
            </button>
          );
        })}
      </div>

      <div className="flex items-center gap-4 text-[11px] text-ink/60 font-mono pt-0.5 flex-wrap">
        <span className="inline-flex items-center gap-1">
          <Users className="w-3 h-3 text-ember" />
          Teachers ({policy.teacher_count}): {policy.teachers ? 'Can Upload & Publish' : 'Off'}
        </span>
        <span className="inline-flex items-center gap-1">
          <GraduationCap className="w-3 h-3 text-forest" />
          Students ({policy.student_count}): {policy.students ? 'Can View Published Notes' : 'Off'}
        </span>
      </div>
    </div>
  );
};
