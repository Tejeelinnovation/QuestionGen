import { useCallback, useEffect, useState } from 'react';
import {
  cancelTierRequest,
  createTierRequest,
  fetchEligibleRequestSubjects,
  fetchMySubjectTiers,
  fetchTierRequests,
  type EligibleRequestSubject,
  type StudentSubjectTier,
  type TierRequest,
} from '../../api/tierRequests';
import { extractApiErrorMessage as getErrorMessage } from '../../utils/errorUtils';
import { useToast } from '../../context/ToastContext';

export function useStudentLevels() {
  const toast = useToast();
  const [subjectTiers, setSubjectTiers] = useState<StudentSubjectTier[]>([]);
  const [eligibleSubjects, setEligibleSubjects] = useState<EligibleRequestSubject[]>([]);
  const [requests, setRequests] = useState<TierRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [tiersData, eligibleData, reqData] = await Promise.all([
        fetchMySubjectTiers(),
        fetchEligibleRequestSubjects(),
        fetchTierRequests(),
      ]);
      setSubjectTiers(tiersData);
      setEligibleSubjects(eligibleData);
      setRequests(reqData);
    } catch (err) {
      const msg = getErrorMessage(err, 'Could not load your progress tracks.');
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void load();
  }, [load]);

  const requestUpgrade = useCallback(
    async (subject: string, note = '', sourceAttemptId?: number) => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        await createTierRequest({
          subject,
          request_type: 'UPGRADE_ELIGIBLE',
          source_attempt_id: sourceAttemptId,
          student_note: note,
        });
        const msg = `Upgrade request sent to your teacher for ${subject}.`;
        setNotice(msg);
        toast.success(msg);
        await load();
        return true;
      } catch (err) {
        const msg = getErrorMessage(err, 'Could not send upgrade request.');
        setError(msg);
        toast.error(msg);
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load, toast],
  );

  const requestChallenge = useCallback(
    async (subject: string, requestedLabel: string, note = '', sourceAttemptId?: number) => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        await createTierRequest({
          subject,
          request_type: 'HIGHER_TIER_CHALLENGE',
          requested_label: requestedLabel,
          source_attempt_id: sourceAttemptId,
          student_note: note,
        });
        const msg = `Challenge request for ${requestedLabel} (${subject}) sent to your teacher.`;
        setNotice(msg);
        toast.success(msg);
        await load();
        return true;
      } catch (err) {
        const msg = getErrorMessage(err, 'Could not submit challenge request.');
        setError(msg);
        toast.error(msg);
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load, toast],
  );

  const cancelRequest = useCallback(
    async (id: number) => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        await cancelTierRequest(id);
        setNotice('Request cancelled.');
        toast.success('Request cancelled.');
        await load();
      } catch (err) {
        const msg = getErrorMessage(err, 'Could not cancel request.');
        setError(msg);
        toast.error(msg);
      } finally {
        setSubmitting(false);
      }
    },
    [load, toast],
  );

  return {
    subjectTiers,
    eligibleSubjects,
    requests,
    loading,
    submitting,
    error,
    notice,
    setError,
    setNotice,
    requestUpgrade,
    requestChallenge,
    cancelRequest,
    reload: load,
  };
}
