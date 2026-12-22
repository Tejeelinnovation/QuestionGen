import { useCallback, useEffect, useState } from 'react';
import {
  decideTierRequest,
  fetchTierRequests,
  type TierRequest,
} from '../../api/tierRequests';
import { extractApiErrorMessage as getErrorMessage } from '../../utils/errorUtils';

export function useTeacherRequests() {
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
      setError(getErrorMessage(err, 'Could not load tier requests.'));
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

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
        setNotice(`Approved! ${updated.student_name} is now ${updated.decision_label} in ${updated.subject}.`);
        await load();
        return true;
      } catch (err) {
        setError(getErrorMessage(err, 'Could not approve request.'));
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load],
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
        setNotice(
          cooldownDays > 0
            ? `Rejected ${updated.student_name}'s request (${cooldownDays}-day cooldown applied).`
            : `Rejected ${updated.student_name}'s request.`,
        );
        await load();
        return true;
      } catch (err) {
        setError(getErrorMessage(err, 'Could not reject request.'));
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load],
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
    reload: load,
  };
}
