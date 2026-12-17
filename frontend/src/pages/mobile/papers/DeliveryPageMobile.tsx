import React, { useState, useEffect } from 'react';
import { useParams, useSearchParams, Link } from 'react-router-dom';
import { papersApi } from '../../../api/papers';
import { usersApi } from '../../../api/users';
import { classesApi } from '../../../api/classes';
import type { Delivery, PaperVersion, User, ClassSection } from '../../../types';
import { PaperWorkflowNavMobile } from './components/PaperWorkflowNavMobile';
import { useToast } from '../../../context/ToastContext';
import { extractApiErrorMessage } from '../../../utils/errorUtils';
import { Send, Check, Search, CheckCircle2, GraduationCap, ShieldAlert, Users, Printer } from 'lucide-react';
import { CustomSelect } from '../../../components/ui/custom-select';
import { ScheduleDateTimePicker } from '../../../components/ui/ScheduleDateTimePicker';
import { ProficiencyBadge } from '../../../components/users/ProficiencyBadge';
import { getProficiencyLabel } from '../../../constants/proficiencyTiers';
import { formatFriendlyVersionName } from '../../../utils/versionLabelUtils';
import { SkeletonPaperDetail } from '../../../components/ui/skeleton';

export const DeliveryPageMobile: React.FC = () => {
  const { id, versionId } = useParams<{ id: string; versionId: string }>();
  const [searchParams] = useSearchParams();
  const preselectedClassId = Number(searchParams.get('class_id') || searchParams.get('class_section_id'));
  const paperId = Number(id);
  const vId = Number(versionId);
  const toast = useToast();

  const [version, setVersion] = useState<PaperVersion | null>(null);
  const [students, setStudents] = useState<User[]>([]);
  const [classes, setClasses] = useState<ClassSection[]>([]);
  const [mode, setMode] = useState<'ONLINE' | 'PRINT'>('ONLINE');
  const [assignmentType, setAssignmentType] = useState<'class' | 'individual'>('class');
  const [selectedClassId, setSelectedClassId] = useState<number | ''>('');
  const [classFilter, setClassFilter] = useState<string>('ALL');
  const [selectedStudentIds, setSelectedStudentIds] = useState<number[]>([]);
  const [availableFrom, setAvailableFrom] = useState('');
  const [availableUntil, setAvailableUntil] = useState('');
  const [studentSearch, setStudentSearch] = useState('');

  const [isLoading, setIsLoading] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [createdDelivery, setCreatedDelivery] = useState<Delivery | null>(null);

  useEffect(() => {
    const loadVersionAndStudents = async () => {
      setIsLoading(true);
      try {
        const [vData, studentList, classList] = await Promise.all([
          papersApi.getPaperVersion(paperId, vId),
          usersApi.getAllUsers({ role: 'Student' }),
          classesApi.getClasses(),
        ]);
        setVersion(vData);
        setStudents(studentList);
        setClasses(classList);

        if (classList.length > 0) {
          const activeClassId = (preselectedClassId && classList.some((c) => c.id === preselectedClassId))
            ? preselectedClassId
            : classList[0].id;
          setSelectedClassId(activeClassId);
          const lockedTier = vData?.proficiency_tier;
          const enrolled = studentList
            .filter(
              (s) =>
                s.class_section === activeClassId &&
                (!lockedTier || (s.proficiency_tier || 1) === lockedTier)
            )
            .map((s) => s.id);
          setSelectedStudentIds(enrolled);
        } else {
          setAssignmentType('individual');
        }
      } catch (err: any) {
        toast.error(extractApiErrorMessage(err, 'Failed to load paper version, students or classes list.'));
      } finally {
        setIsLoading(false);
      }
    };

    if (paperId && vId) {
      loadVersionAndStudents();
    }
  }, [paperId, vId]);

  const lockedTier = version?.proficiency_tier ?? null;

  const isTierEligible = (s: User) =>
    !lockedTier || (s.proficiency_tier || 1) === lockedTier;

  const handleClassSelect = (classId: number | '') => {
    setSelectedClassId(classId);
    if (classId) {
      const classStudents = students.filter(
        (s) => s.class_section === Number(classId) && isTierEligible(s)
      );
      setSelectedStudentIds(classStudents.map((s) => s.id));
    } else {
      setSelectedStudentIds([]);
    }
  };

  const handleStudentToggle = (studentId: number) => {
    setSelectedStudentIds((prev) =>
      prev.includes(studentId) ? prev.filter((sId) => sId !== studentId) : [...prev, studentId]
    );
  };

  const filteredStudents = students.filter((s) => {
    if (!isTierEligible(s)) return false;
    if (classFilter !== 'ALL') {
      if (classFilter === 'UNASSIGNED') {
        if (s.class_section) return false;
      } else if (s.class_section !== Number(classFilter)) {
        return false;
      }
    }
    if (!studentSearch.trim()) return true;
    const q = studentSearch.toLowerCase();
    const fullName = `${s.first_name || ''} ${s.last_name || ''}`.toLowerCase();
    return s.username.toLowerCase().includes(q) || fullName.includes(q) || s.email?.toLowerCase().includes(q);
  });

  const handleSelectAllStudents = () => {
    if (selectedStudentIds.length === filteredStudents.length) {
      setSelectedStudentIds([]);
    } else {
      setSelectedStudentIds(filteredStudents.map((s) => s.id));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (mode === 'ONLINE' && selectedStudentIds.length === 0) {
      toast.warning(
        lockedTier
          ? `No students in this selection match tier #${lockedTier} ${getProficiencyLabel(lockedTier)}.`
          : 'Please assign at least one student for online test delivery.'
      );
      return;
    }

    setIsSubmitting(true);
    try {
      const payload: any = {
        mode,
      };
      if (mode === 'ONLINE') {
        if (assignmentType === 'class' && selectedClassId) {
          payload.class_section_id = Number(selectedClassId);
        }
        payload.student_ids = selectedStudentIds;
        if (availableFrom) payload.available_from = new Date(availableFrom).toISOString();
        if (availableUntil) payload.available_until = new Date(availableUntil).toISOString();
      }

      const delivery = await papersApi.deliverVersion(paperId, vId, payload);
      setCreatedDelivery(delivery);
      toast.success(`Delivery #${delivery.id} created successfully for ${mode} exam.`);
    } catch (err: any) {
      toast.error(extractApiErrorMessage(err, 'Failed to schedule delivery.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isLoading) {
    return <SkeletonPaperDetail />;
  }

  return (
    <div className="space-y-4 font-body">
      <PaperWorkflowNavMobile
        currentStep="deliver"
        paperId={paperId}
        paperTitle={version?.paper_title}
        backTo={`/papers/${paperId}/versions/${vId}`}
      />

      {/* Header */}
      <div className="space-y-1">
        <h1 className="font-heading font-bold text-lg text-ink tracking-tight">
          Schedule Test Delivery
        </h1>
        <p className="text-xs text-ink/70">
          Assign {version ? formatFriendlyVersionName(version).displayName : 'this set'} to student cohorts and define test windows.
        </p>
      </div>

      {createdDelivery ? (
        <div className="p-4 rounded-card bg-surface border border-forest/40 shadow-card space-y-3">
          <div className="flex items-center gap-2 text-forest">
            <CheckCircle2 className="w-5 h-5" />
            <h2 className="font-heading font-bold text-sm">
              {createdDelivery.mode === 'ONLINE' ? 'Online Test Deployed!' : 'Print Package Generated!'}
            </h2>
          </div>
          <p className="text-xs text-ink/80 leading-relaxed">
            {createdDelivery.mode === 'ONLINE'
              ? `Test delivery #${createdDelivery.id} is active for ${createdDelivery.assigned_students?.length ?? selectedStudentIds.length} assigned student(s).`
              : `Print delivery #${createdDelivery.id} has been logged for ${version ? formatFriendlyVersionName(version).displayName : `Version ${createdDelivery.version_label}`}.`}
          </p>
          {createdDelivery.target_class_name && (
            <div className="text-xs font-semibold text-forest">
              🎯 Targeted Division: Class {createdDelivery.target_class_name}
            </div>
          )}
          {createdDelivery.mode === 'ONLINE' ? (
            <Link
              to={`/deliveries/${createdDelivery.id}/results`}
              className="w-full py-3 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all shadow-xs flex items-center justify-center gap-2 min-h-[48px]"
            >
              <span>View Results Roster →</span>
            </Link>
          ) : (
            <Link
              to={`/papers/${paperId}/versions/${vId}/print`}
              className="w-full py-3 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all shadow-xs flex items-center justify-center gap-2 min-h-[48px]"
            >
              <Printer className="w-4 h-4 text-lime" />
              <span>Open Restrained Print View ↗</span>
            </Link>
          )}
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          {version?.proficiency_tier && (
            <div className="p-3.5 rounded-card bg-ember/5 border border-ember/30 shadow-xs flex items-center justify-between gap-2">
              <div className="flex items-start gap-2 text-[11px] font-medium text-ink/80">
                <ShieldAlert className="w-3.5 h-3.5 text-ember shrink-0 mt-0.5" />
                <span>
                  Tier-locked to <strong>#{version.proficiency_tier} {getProficiencyLabel(version.proficiency_tier)}</strong>. Want whole-class tier matching?
                </span>
              </div>
              <Link
                to={`/papers/${paperId}/deliver-tiered${selectedClassId ? `?class_id=${selectedClassId}` : ''}`}
                className="px-3 py-1.5 rounded-pill bg-ember text-white font-heading font-semibold text-[11px] shrink-0"
              >
                Tiered Assign →
              </Link>
            </div>
          )}
          {/* Mode Selection */}
          <div className="p-4 rounded-card bg-surface border border-border shadow-xs space-y-2">
            <label className="block text-xs font-heading font-semibold text-ink">
              Delivery Format
            </label>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setMode('ONLINE')}
                className={`py-2.5 px-3 rounded-pill text-xs font-heading font-semibold transition-all min-h-[44px] cursor-pointer ${
                  mode === 'ONLINE'
                    ? 'bg-forest text-white shadow-xs'
                    : 'bg-surface-muted text-ink/70 border border-border'
                }`}
              >
                🌐 Online Assessment
              </button>
              <button
                type="button"
                onClick={() => setMode('PRINT')}
                className={`py-2.5 px-3 rounded-pill text-xs font-heading font-semibold transition-all min-h-[44px] cursor-pointer ${
                  mode === 'PRINT'
                    ? 'bg-ember text-white shadow-xs'
                    : 'bg-surface-muted text-ink/70 border border-border'
                }`}
              >
                🖨️ Physical Print
              </button>
            </div>
          </div>

          {/* Availability Time Windows (Online mode only) */}
          {mode === 'ONLINE' ? (
            <div className="p-4 rounded-card bg-surface border border-border shadow-xs space-y-3">
              <label className="block text-xs font-heading font-semibold text-ink">
                Assessment Time Window (Optional)
              </label>
              <div className="space-y-2 text-xs">
                <div className="space-y-1">
                  <span className="text-ink/60">Available From:</span>
                  <ScheduleDateTimePicker
                    value={availableFrom}
                    onChange={setAvailableFrom}
                    disabled={isSubmitting}
                    placeholder="Available immediately..."
                  />
                </div>
                <div className="space-y-1">
                  <span className="text-ink/60">Available Until:</span>
                  <ScheduleDateTimePicker
                    value={availableUntil}
                    onChange={setAvailableUntil}
                    disabled={isSubmitting}
                    minDateTime={availableFrom}
                    placeholder="No deadline..."
                  />
                </div>
              </div>
            </div>
          ) : (
            <div className="p-4 rounded-card bg-surface border border-border shadow-xs space-y-2">
              <span className="pill pill-ember text-[10px]">Print Delivery</span>
              <h3 className="font-heading font-bold text-sm text-ink">
                Ready for Institutional Printing
              </h3>
              <p className="text-xs text-ink/70 leading-relaxed">
                Logs an official in-person print test session and unlocks the clean printable sheet &amp; PDF exports.
              </p>
            </div>
          )}

          {/* Student Assignment List */}
          {mode === 'ONLINE' && (
            <div className="p-4 rounded-card bg-surface border border-border shadow-xs space-y-3">
              <div className="flex items-center justify-between">
                <label className="text-xs font-heading font-semibold text-ink">
                  Assign Audience ({selectedStudentIds.length} chosen)
                </label>
              </div>

              {/* Strategy Toggle */}
              <div className="grid grid-cols-2 gap-1 p-1 bg-surface-muted rounded-pill border border-border">
                <button
                  type="button"
                  onClick={() => {
                    setAssignmentType('class');
                    if (classes.length > 0 && selectedClassId) {
                      handleClassSelect(selectedClassId);
                    }
                  }}
                  className={`py-1.5 px-2 rounded-pill text-[11px] font-heading font-semibold transition-all flex items-center justify-center gap-1 ${
                    assignmentType === 'class'
                      ? 'bg-forest text-white shadow-xs'
                      : 'text-ink/60 hover:text-ink'
                  }`}
                >
                  <GraduationCap className="w-3 h-3" />
                  <span>By Class</span>
                </button>

                <button
                  type="button"
                  onClick={() => setAssignmentType('individual')}
                  className={`py-1.5 px-2 rounded-pill text-[11px] font-heading font-semibold transition-all flex items-center justify-center gap-1 ${
                    assignmentType === 'individual'
                      ? 'bg-grape text-white shadow-xs'
                      : 'text-ink/60 hover:text-ink'
                  }`}
                >
                  <Users className="w-3 h-3" />
                  <span>Custom</span>
                </button>
              </div>

              {/* Mode 1: Class Section Cards */}
              {assignmentType === 'class' && (
                <div className="space-y-2 max-h-[35vh] overflow-y-auto pr-1">
                  {classes.map((cls) => {
                    const isSelected = selectedClassId === cls.id;
                    const matchingTierCount = lockedTier
                      ? students.filter((s) => s.class_section === cls.id && isTierEligible(s)).length
                      : cls.student_count;
                    return (
                      <button
                        key={cls.id}
                        type="button"
                        onClick={() => handleClassSelect(cls.id)}
                        className={`w-full p-2.5 rounded-card text-left flex items-center justify-between border transition-all active:scale-[0.99] cursor-pointer min-h-[44px] ${
                          isSelected
                            ? 'bg-forest/10 border-forest'
                            : 'bg-surface border-border hover:border-forest/40'
                        }`}
                      >
                        <div>
                          <div className="font-heading font-bold text-xs text-ink">
                            Class {cls.name}
                          </div>
                          <div className="text-[10px] text-ink/60 font-mono">
                            {lockedTier
                              ? `${matchingTierCount} matching #${lockedTier} (${cls.student_count} total)`
                              : `${cls.student_count} / ${cls.max_students} students`}{' '}
                            {cls.class_teacher_name && `• ${cls.class_teacher_name}`}
                          </div>
                        </div>

                        <div
                          className={`w-4 h-4 rounded-sm border shrink-0 flex items-center justify-center ${
                            isSelected
                              ? 'bg-forest border-forest text-white'
                              : 'border-border bg-surface'
                          }`}
                        >
                          {isSelected && <Check className="w-3 h-3 stroke-[3]" />}
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Mode 2: Individual Candidates */}
              {assignmentType === 'individual' && (
                <div className="space-y-2">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                    <div className="relative">
                      <input
                        type="text"
                        value={studentSearch}
                        onChange={(e) => setStudentSearch(e.target.value)}
                        placeholder="Search students..."
                        className="w-full pl-8 pr-3 py-1.5 rounded-card bg-surface-muted border border-border text-xs focus:border-forest focus:outline-none min-h-[36px]"
                      />
                      <Search className="w-3.5 h-3.5 text-ink/40 absolute left-2.5 top-2.5" />
                    </div>

                    <CustomSelect
                      value={classFilter}
                      onChange={(val) => setClassFilter(val)}
                      options={[
                        { value: 'ALL', label: 'All Divisions' },
                        ...classes.map((c) => ({ value: String(c.id), label: `Class ${c.name}` })),
                        { value: 'UNASSIGNED', label: 'Unassigned' },
                      ]}
                      placeholder="Filter division..."
                      triggerClassName="min-h-[36px] bg-surface-muted py-1.5 px-2.5 text-xs"
                      className="w-full"
                    />
                  </div>

                  <div className="flex items-center justify-between text-xs text-ink/60 pt-1">
                    <span>{filteredStudents.length} candidates</span>
                    <button
                      type="button"
                      onClick={handleSelectAllStudents}
                      className="text-xs font-heading font-semibold text-forest hover:underline cursor-pointer"
                    >
                      {selectedStudentIds.length === filteredStudents.length ? 'Deselect' : 'Select All'}
                    </button>
                  </div>

                  <div className="space-y-1.5 max-h-[35vh] overflow-y-auto pr-1">
                    {filteredStudents.length === 0 ? (
                      <div className="p-3 text-center text-xs text-ink/50">
                        No matching students found.
                      </div>
                    ) : (
                      filteredStudents.map((s) => {
                        const isSelected = selectedStudentIds.includes(s.id);
                        return (
                          <button
                            key={s.id}
                            type="button"
                            onClick={() => handleStudentToggle(s.id)}
                            className={`w-full p-2.5 rounded-card text-left flex items-center justify-between border transition-all active:scale-[0.99] cursor-pointer min-h-[44px] ${
                              isSelected
                                ? 'bg-forest/5 border-forest'
                                : 'bg-surface border-border hover:border-forest/40'
                            }`}
                          >
                            <div className="min-w-0 pr-2">
                              <span className="font-heading font-medium text-xs text-ink truncate block">
                                {s.first_name || s.last_name ? `${s.first_name || ''} ${s.last_name || ''}`.trim() : s.username}
                              </span>
                              <div className="flex items-center gap-1.5 text-[10px] text-ink/50 flex-wrap">
                                <ProficiencyBadge
                                  tier={s.proficiency_tier || 1}
                                  label={s.proficiency_label}
                                  showOrder
                                  compact
                                />
                                {s.class_section_name && (
                                  <span className="pill text-[9px] bg-forest/15 text-forest border border-forest/20 py-0 px-1">
                                    Class {s.class_section_name}
                                  </span>
                                )}
                              </div>
                            </div>
                            <div
                              className={`w-4 h-4 rounded-sm border shrink-0 flex items-center justify-center ${
                                isSelected
                                  ? 'bg-forest border-forest text-white'
                                  : 'border-border bg-surface'
                              }`}
                            >
                              {isSelected && <Check className="w-3 h-3 stroke-[3]" />}
                            </div>
                          </button>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Submit */}
          <button
            type="submit"
            id="mobile-submit-delivery"
            disabled={isSubmitting || (mode === 'ONLINE' && selectedStudentIds.length === 0)}
            className="w-full py-3.5 px-4 rounded-pill bg-forest text-white font-heading font-semibold text-xs hover:bg-forest/90 active:scale-95 transition-all shadow-sm flex items-center justify-center gap-2 min-h-[48px] cursor-pointer disabled:opacity-50"
          >
            {isSubmitting ? (
              'Scheduling Delivery...'
            ) : (
              <>
                <Send className="w-4 h-4 text-lime" />
                <span>Publish Test Delivery</span>
              </>
            )}
          </button>
        </form>
      )}
    </div>
  );
};
