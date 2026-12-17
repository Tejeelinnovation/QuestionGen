import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Loader2,
  Lock,
  ShieldCheck,
  TrendingUp,
  Unlock,
  UserCheck,
  X,
} from 'lucide-react';
import { usersApi } from '../../api/users';
import { useAuth } from '../../auth/AuthContext';
import { useToast } from '../../context/ToastContext';
import { canEditUser } from '../../utils/userPermissions';
import { ProficiencyBadge } from './ProficiencyBadge';
import { PROFICIENCY_TIERS, getProficiencyLabel } from '../../constants/proficiencyTiers';
import type { StudentProgressionHistoryResponse, User } from '../../types';

interface StudentProgressionModalProps {
  studentId: number | null;
  isOpen: boolean;
  canEdit?: boolean;
  onClose: () => void;
  onStudentUpdated?: (updated: User) => void;
}

/**
 * Teacher & School Admin inspection modal for automated tier progression:
 * - Rolling average, Challenge streak (up to 3), Support buffer streak (up to 5)
 * - 1-click Lock / Unlock automated progression
 * - Manual tier override with instant log recording
 * - Chronological timeline of TierProgressionLog & recent evaluated exams
 */
export const StudentProgressionModal: React.FC<StudentProgressionModalProps> = ({
  studentId,
  isOpen,
  canEdit = true,
  onClose,
  onStudentUpdated,
}) => {
  const { user: currentUser } = useAuth();
  const toast = useToast();
  const [data, setData] = useState<StudentProgressionHistoryResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isTogglingLock, setIsTogglingLock] = useState(false);
  const [isSavingTier, setIsSavingTier] = useState(false);
  const [selectedTier, setSelectedTier] = useState<number>(1);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadHistory = async (id: number) => {
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const res = await usersApi.getProgressionHistory(id);
      setData(res);
      setSelectedTier(res.student.proficiency_tier || 1);
    } catch (err: any) {
      setErrorMsg(err?.response?.data?.detail || 'Failed to load progression history.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen && studentId) {
      loadHistory(studentId);
    } else {
      setData(null);
      setErrorMsg(null);
    }
  }, [isOpen, studentId]);

  if (!isOpen || !studentId) return null;

  const student = data?.student;
  const hasEditAccess = Boolean(canEdit && student && canEditUser(currentUser, student));

  const handleToggleLock = async () => {
    if (!student || isTogglingLock) return;
    setIsTogglingLock(true);
    try {
      const updated = await usersApi.toggleTierLock(student.id);
      toast.success(
        updated.tier_locked
          ? `Paused automated tier progression for ${updated.first_name || updated.username}.`
          : `Resumed automated tier progression for ${updated.first_name || updated.username}.`
      );
      onStudentUpdated?.(updated);
      await loadHistory(student.id);
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to toggle progression lock.');
    } finally {
      setIsTogglingLock(false);
    }
  };

  const handleApplyManualTier = async () => {
    if (!student || isSavingTier || selectedTier === (student.proficiency_tier || 1)) return;
    setIsSavingTier(true);
    try {
      const updated = await usersApi.updateUser(student.id, { proficiency_tier: selectedTier });
      toast.success(
        `Updated tier to #${selectedTier} ${getProficiencyLabel(selectedTier)}.`
      );
      onStudentUpdated?.(updated);
      await loadHistory(student.id);
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to update learning tier.');
    } finally {
      setIsSavingTier(false);
    }
  };

  const fullName = student
    ? [student.first_name, student.last_name].filter(Boolean).join(' ') || student.username
    : 'Student';

  return (
    <div
      className="fixed inset-0 z-[9998] bg-ink/45 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4 animate-fade-in"
      role="dialog"
      aria-modal="true"
      aria-label="Student Tier Progression History"
    >
      <div className="bg-surface border border-border rounded-card max-w-2xl w-full max-h-[90vh] overflow-y-auto shadow-modal p-4 sm:p-6 space-y-5 font-body">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-border pb-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-heading font-bold text-lg text-ink truncate">
                {fullName}
              </h3>
              {student && (
                <ProficiencyBadge
                  tier={student.proficiency_tier}
                  label={student.proficiency_label}
                  showOrder
                  compact
                />
              )}
              {student?.tier_locked && (
                <span className="pill pill-muted text-[10px] inline-flex items-center gap-1">
                  <Lock className="w-3 h-3" />
                  <span>Auto-Progression Paused</span>
                </span>
              )}
            </div>
            <p className="text-xs font-mono text-ink/55 truncate">
              @{student?.username || '...'}
              {student?.class_section_name ? ` • ${student.class_section_name}` : ''}
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close Progression Modal"
            className="p-1.5 rounded-full border border-border bg-bg hover:bg-surface-muted text-ink/70 cursor-pointer shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {isLoading && !data ? (
          <div className="py-10 flex flex-col items-center justify-center gap-2 text-xs text-ink/60">
            <Loader2 className="w-5 h-5 animate-spin text-forest" />
            <span>Loading tier progression metrics...</span>
          </div>
        ) : errorMsg ? (
          <div className="p-3 rounded-card bg-ember/10 border border-ember/30 text-ember text-xs">
            {errorMsg}
          </div>
        ) : student ? (
          <>
            {/* Metrics Row */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
              <div className="bg-bg border border-border rounded-card p-3">
                <div className="text-[10px] font-mono uppercase text-ink/55">Rolling Avg</div>
                <div className="font-heading font-bold text-lg text-forest mt-0.5">
                  {data?.rolling_average ?? 0}%
                </div>
              </div>
              <div className="bg-bg border border-border rounded-card p-3">
                <div className="text-[10px] font-mono uppercase text-ink/55">Challenge Streak</div>
                <div className="font-heading font-bold text-lg text-ink mt-0.5">
                  {student.tier_streak_up ?? 0} / 3
                </div>
              </div>
              <div className="bg-bg border border-border rounded-card p-3">
                <div className="text-[10px] font-mono uppercase text-ink/55">Support Streak</div>
                <div
                  className={`font-heading font-bold text-lg mt-0.5 ${
                    student.tier_support_flag ? 'text-ember' : 'text-ink'
                  }`}
                >
                  {student.tier_streak_down ?? 0} / 5
                </div>
              </div>
              <div className="bg-bg border border-border rounded-card p-3">
                <div className="text-[10px] font-mono uppercase text-ink/55">Exams in Tier</div>
                <div className="font-heading font-bold text-lg text-ink mt-0.5">
                  {student.tier_exams_since_change ?? 0}
                </div>
              </div>
            </div>

            {student.tier_support_flag && (
              <div className="p-3 rounded-card bg-ember/10 border border-ember/30 text-xs text-ink flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 text-ember shrink-0 mt-0.5" />
                <div>
                  <strong className="font-heading">Support Buffer Active:</strong> 3+ consecutive
                  scores fell below 40%. Student remains on{' '}
                  <strong>{student.proficiency_label}</strong> unless 2 more low scores occur without recovery.
                </div>
              </div>
            )}

            {/* Teacher Controls: Lock + Manual Override (only for Class Teacher / School Admin) */}
            {hasEditAccess ? (
              <div className="bg-bg border border-border rounded-card p-3.5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs">
                    <span className="font-heading font-bold text-ink block">
                      Teacher Controls
                    </span>
                    <span className="text-[11px] text-ink/60">
                      Freeze automated upgrades/downgrades or manually place this student
                    </span>
                  </div>

                  <button
                    type="button"
                    disabled={isTogglingLock}
                    onClick={() => void handleToggleLock()}
                    className={`px-3 py-1.5 rounded-pill text-xs font-heading font-semibold inline-flex items-center gap-1.5 cursor-pointer border transition-colors min-h-[36px] ${
                      student.tier_locked
                        ? 'bg-forest text-white border-forest hover:bg-forest/90'
                        : 'bg-surface text-ink border-border hover:border-ember hover:text-ember'
                    }`}
                  >
                    {isTogglingLock ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : student.tier_locked ? (
                      <Unlock className="w-3.5 h-3.5 text-lime" />
                    ) : (
                      <Lock className="w-3.5 h-3.5" />
                    )}
                    <span>
                      {student.tier_locked ? 'Resume Auto Progression' : 'Lock Current Tier'}
                    </span>
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border/60">
                  <select
                    aria-label="Manual Tier Selection"
                    value={selectedTier}
                    onChange={(e) => setSelectedTier(Number(e.target.value))}
                    className="flex-1 min-w-[180px] px-3 py-1.5 rounded-card border border-border bg-surface text-xs text-ink focus:border-forest focus:outline-none min-h-[36px]"
                  >
                    {PROFICIENCY_TIERS.map((t) => (
                      <option key={t.tier} value={t.tier}>
                        #{t.tier} {t.label} — {t.description}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={isSavingTier || selectedTier === (student.proficiency_tier || 1)}
                    onClick={() => void handleApplyManualTier()}
                    className="px-4 py-1.5 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 disabled:opacity-45 cursor-pointer min-h-[36px] inline-flex items-center gap-1.5"
                  >
                    {isSavingTier ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <ShieldCheck className="w-3.5 h-3.5 text-lime" />
                    )}
                    <span>Apply Tier</span>
                  </button>
                </div>
              </div>
            ) : (
              <div className="px-3.5 py-2.5 rounded-card bg-surface-muted/70 border border-border text-[11px] text-ink/70 flex items-center justify-between gap-2">
                <span>
                  <strong>Read-Only View:</strong> This student belongs to another class. Only their Class Teacher or School Admin can modify tier settings.
                </span>
              </div>
            )}

            {/* Tier Transition Timeline */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <h4 className="font-heading font-bold text-sm text-ink flex items-center gap-1.5">
                  <TrendingUp className="w-4 h-4 text-forest" />
                  <span>Tier Progression History</span>
                </h4>
                <span className="text-[11px] font-mono text-ink/55">
                  {data?.logs.length || 0} transition(s)
                </span>
              </div>

              {!data?.logs.length ? (
                <div className="p-4 text-center text-xs text-ink/55 bg-bg border border-dashed border-border rounded-card">
                  No automated or manual tier shifts recorded yet.
                </div>
              ) : (
                <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
                  {data.logs.map((log) => {
                    const isUp = log.direction === 'UP';
                    const isDown = log.direction === 'DOWN';
                    return (
                      <div
                        key={log.id}
                        className="p-3 rounded-card bg-bg border border-border text-xs space-y-1"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="inline-flex items-center gap-1.5 font-heading font-bold text-ink">
                            {isUp ? (
                              <ArrowUpRight className="w-4 h-4 text-forest" />
                            ) : isDown ? (
                              <ArrowDownRight className="w-4 h-4 text-ember" />
                            ) : (
                              <UserCheck className="w-4 h-4 text-grape" />
                            )}
                            <span>
                              #{log.from_tier} {log.from_label} → #{log.to_tier} {log.to_label}
                            </span>
                          </div>
                          <span className="text-[10px] font-mono text-ink/50">
                            {new Date(log.created_at).toLocaleDateString()}
                          </span>
                        </div>
                        <p className="text-[11px] text-ink/75">{log.reason}</p>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Recent Evaluated Exams */}
            {data && data.recent_attempts.length > 0 && (
              <div className="space-y-2 pt-2 border-t border-border">
                <h4 className="font-heading font-bold text-sm text-ink flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 text-forest" />
                  <span>Recent Evaluated Exams</span>
                </h4>
                <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                  {data.recent_attempts.map((a) => (
                    <div
                      key={a.id}
                      className="px-3 py-2 rounded-card bg-bg border border-border flex items-center justify-between gap-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-heading font-semibold text-ink truncate">
                          {a.paper_title || `Attempt #${a.id}`}
                        </div>
                        <div className="text-[10px] font-mono text-ink/55">
                          {a.version_label} • {a.score}/{a.max_score} marks
                          {a.warning_count > 0 ? ` • ${a.warning_count} warnings` : ''}
                        </div>
                      </div>
                      <span
                        className={`pill text-[10px] shrink-0 ${
                          a.percentage >= 82
                            ? 'pill-forest'
                            : a.percentage < 40
                            ? 'pill-ember'
                            : 'pill-muted'
                        }`}
                      >
                        {a.percentage}%
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
};
