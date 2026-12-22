import { useCallback, useEffect, useState } from 'react';
import {
  allowChallengeExam,
  decideTierRequest,
  fetchTierRequests,
  type TierRequest,
} from '../../api/tierRequests';
import { extractApiErrorMessage as getErrorMessage } from '../../utils/errorUtils';
import { useToast } from '../../context/ToastContext';

export function useTeacherRequests() {
  const toast = useToast();
  const [requests, setRequests] = useState<TierRequest[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>('OPEN');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const apiStatus =
        statusFilter === 'OPEN' || statusFilter === 'ALL' ? undefined : statusFilter;
      const data = await fetchTierRequests(apiStatus ? { status: apiStatus } : undefined);
      const filtered =
        statusFilter === 'OPEN'
          ? data.filter((r) => r.status === 'PENDING' || r.status === 'IN_EVALUATION')
          : data;
      setRequests(filtered);
      setSelectedId((prev) =>
        prev && filtered.some((r) => r.id === prev) ? prev : filtered[0]?.id ?? null,
      );
    } catch (err) {
      const msg = getErrorMessage(err, 'Could not load tier requests.');
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, [statusFilter, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  const selected = requests.find((r) => r.id === selectedId) ?? null;

  const approve = useCallback(
    async (id: number, targetTier: number, comment: string) => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        const updated = await decideTierRequest(id, {
          decision: 'APPROVE',
          target_tier: targetTier,
          comment,
        });
        const msg = `Approved! ${updated.student_name} is now ${updated.decision_label} in ${updated.subject}.`;
        setNotice(msg);
        toast.success(msg);
        await load();
        return true;
      } catch (err) {
        const msg = getErrorMessage(err, 'Could not approve request.');
        setError(msg);
        toast.error(msg);
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load, toast],
  );

  const reject = useCallback(
    async (id: number, cooldownDays: number, comment: string) => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        const updated = await decideTierRequest(id, {
          decision: 'REJECT',
          cooldown_days: cooldownDays,
          comment,
        });
        const msg =
          cooldownDays > 0
            ? `Rejected ${updated.student_name}'s request (${cooldownDays}-day cooldown applied).`
            : `Rejected ${updated.student_name}'s request.`;
        setNotice(msg);
        toast.success(msg);
        await load();
        return true;
      } catch (err) {
        const msg = getErrorMessage(err, 'Could not reject request.');
        setError(msg);
        toast.error(msg);
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load, toast],
  );

  const allowExam = useCallback(
    async (req: TierRequest): Promise<'ASSIGNED' | 'CUSTOM' | 'ERROR'> => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        const res = await allowChallengeExam(req.id);
        if (res.needs_custom_paper) {
          toast.info(res.detail || 'No matching tier version on the original paper — opening custom exam builder.');
          return 'CUSTOM';
        }
        toast.success(`Assigned Tier ${req.requested_tier} (${req.requested_label}) exam to ${req.student_name}!`);
        await load();
        return 'ASSIGNED';
      } catch (err) {
        const msg = getErrorMessage(err, 'Could not assign challenge exam.');
        setError(msg);
        toast.error(msg);
        return 'ERROR';
      } finally {
        setSubmitting(false);
      }
    },
    [load, toast],
  );

  return {
    requests,
    selected,
    selectedId,
    setSelectedId,
    statusFilter,
    setStatusFilter,
    loading,
    submitting,
    error,
    notice,
    approve,
    reject,
    allowExam,
    reload: load,
  };
}
