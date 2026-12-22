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

export function useStudentLevels() {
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
      setError(getErrorMessage(err, 'Could not load your progress tracks.'));
    } finally {
      setLoading(false);
    }
  }, []);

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
        setNotice(`Upgrade request sent to your teacher for ${subject}.`);
        await load();
        return true;
      } catch (err) {
        setError(getErrorMessage(err, 'Could not send upgrade request.'));
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load],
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
        setNotice(`Challenge request for ${requestedLabel} (${subject}) sent to your teacher.`);
        await load();
        return true;
      } catch (err) {
        setError(getErrorMessage(err, 'Could not submit challenge request.'));
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [load],
  );

  const cancelRequest = useCallback(
    async (id: number) => {
      setSubmitting(true);
      setError(null);
      setNotice(null);
      try {
        await cancelTierRequest(id);
        setNotice('Request cancelled.');
        await load();
      } catch (err) {
        setError(getErrorMessage(err, 'Could not cancel request.'));
      } finally {
        setSubmitting(false);
      }
    },
    [load],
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
