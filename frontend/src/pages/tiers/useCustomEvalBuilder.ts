import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  createCustomEvaluationPaper,
  fetchAllTierQuestions,
  uploadCustomDiagram,
  type AllTierQuestionItem,
  type CustomQuestionDraft,
} from '../../api/tierRequests';
import { extractApiErrorMessage as getErrorMessage } from '../../utils/errorUtils';
import { useToast } from '../../context/ToastContext';

export function useCustomEvalBuilder() {
  const toast = useToast();
  const [searchParams] = useSearchParams();
  const requestIdParam = searchParams.get('requestId');
  const studentIdParam = searchParams.get('studentId');
  const subjectParam = searchParams.get('subject') || '';
  const targetTierParam = searchParams.get('targetTier');

  const tierRequestId = requestIdParam ? Number(requestIdParam) : null;
  const studentId = studentIdParam ? Number(studentIdParam) : null;

  const [title, setTitle] = useState(
    subjectParam ? `${subjectParam} Custom Evaluation` : 'Custom Evaluation Paper',
  );
  const [instructions, setInstructions] = useState('Attempt all questions carefully.');
  const [subject, setSubject] = useState(subjectParam);
  const [durationMinutes, setDurationMinutes] = useState(45);
  const [targetTier, setTargetTier] = useState<number | ''>(
    targetTierParam && !Number.isNaN(Number(targetTierParam)) ? Number(targetTierParam) : '',
  );

  // All-tier browser state
  const [bankResults, setBankResults] = useState<AllTierQuestionItem[]>([]);
  const [loadingBank, setLoadingBank] = useState(false);
  const [filterTier, setFilterTier] = useState<number | ''>('');
  const [filterSearch, setFilterSearch] = useState('');
  const [filterType, setFilterType] = useState('');

  // Selected & custom questions
  const [selectedBank, setSelectedBank] = useState<AllTierQuestionItem[]>([]);
  const [customQuestions, setCustomQuestions] = useState<CustomQuestionDraft[]>([]);

  const [uploadingImage, setUploadingImage] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [createdResult, setCreatedResult] = useState<{
    paper_id: number;
    version_id: number;
    total_marks: number;
    question_count: number;
    delivery_id: number | null;
    tier_request_id: number | null;
  } | null>(null);

  const loadBank = useCallback(async () => {
    setLoadingBank(true);
    setError(null);
    try {
      const items = await fetchAllTierQuestions({
        subject: subject || undefined,
        tier: filterTier || undefined,
        question_type: filterType || undefined,
        search: filterSearch || undefined,
        limit: 100,
      });
      setBankResults(items);
    } catch (err) {
      const msg = getErrorMessage(err, 'Could not load questions across tiers.');
      setError(msg);
      toast.error(msg);
    } finally {
      setLoadingBank(false);
    }
  }, [subject, filterTier, filterType, filterSearch, toast]);

  useEffect(() => {
    void loadBank();
  }, [loadBank]);

  const toggleBankQuestion = useCallback((item: AllTierQuestionItem) => {
    setSelectedBank((prev) => {
      const exists = prev.some(
        (q) => q.question_text === item.question_text && q.source === item.source,
      );
      if (exists) {
        return prev.filter(
          (q) => !(q.question_text === item.question_text && q.source === item.source),
        );
      }
      return [...prev, item];
    });
  }, []);

  const addCustomQuestion = useCallback((draft: Omit<CustomQuestionDraft, 'localId'>) => {
    setCustomQuestions((prev) => [
      ...prev,
      { ...draft, localId: `custom_${Date.now()}_${Math.random().toString(36).slice(2, 7)}` },
    ]);
  }, []);

  const removeCustomQuestion = useCallback((localId: string) => {
    setCustomQuestions((prev) => prev.filter((q) => q.localId !== localId));
  }, []);

  const handleDiagramUpload = useCallback(
    async (file: File) => {
      setUploadingImage(true);
      setError(null);
      try {
        return await uploadCustomDiagram(file, subject || 'General');
      } catch (err) {
        const msg = getErrorMessage(err, 'Diagram upload failed.');
        setError(msg);
        toast.error(msg);
        return null;
      } finally {
        setUploadingImage(false);
      }
    },
    [subject, toast],
  );

  const totalMarks = useMemo(() => {
    const bankSum = selectedBank.reduce((acc, q) => acc + Number(q.marks || 0), 0);
    const customSum = customQuestions.reduce((acc, q) => acc + Number(q.marks || 0), 0);
    return Number((bankSum + customSum).toFixed(2));
  }, [selectedBank, customQuestions]);

  const totalCount = selectedBank.length + customQuestions.length;

  const publish = useCallback(async () => {
    if (!title.trim()) {
      const msg = 'Please enter a paper title.';
      setError(msg);
      toast.error(msg);
      return null;
    }
    if (totalCount === 0) {
      const msg = 'Select at least one bank question or add a custom question.';
      setError(msg);
      toast.error(msg);
      return null;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await createCustomEvaluationPaper({
        title: title.trim(),
        instructions,
        subject: subject.trim(),
        duration_minutes: durationMinutes,
        target_tier: targetTier === '' ? null : Number(targetTier),
        bank_questions: selectedBank,
        custom_questions: customQuestions.map(({ localId: _omit, ...rest }) => rest),
        finalize: true,
        deliver_to_student_id: studentId,
        tier_request_id: tierRequestId,
      });
      setCreatedResult(res);
      toast.success(
        res.delivery_id
          ? 'Custom evaluation paper created and sent to student!'
          : 'Custom evaluation paper created!',
      );
      return res;
    } catch (err) {
      const msg = getErrorMessage(err, 'Could not create custom evaluation paper.');
      setError(msg);
      toast.error(msg);
      return null;
    } finally {
      setSubmitting(false);
    }
  }, [
    title,
    instructions,
    subject,
    durationMinutes,
    targetTier,
    selectedBank,
    customQuestions,
    studentId,
    tierRequestId,
    totalCount,
  ]);

  return {
    tierRequestId,
    studentId,
    title,
    setTitle,
    instructions,
    setInstructions,
    subject,
    setSubject,
    durationMinutes,
    setDurationMinutes,
    targetTier,
    setTargetTier,
    bankResults,
    loadingBank,
    filterTier,
    setFilterTier,
    filterSearch,
    setFilterSearch,
    filterType,
    setFilterType,
    selectedBank,
    toggleBankQuestion,
    customQuestions,
    addCustomQuestion,
    removeCustomQuestion,
    handleDiagramUpload,
    uploadingImage,
    totalMarks,
    totalCount,
    submitting,
    error,
    setError,
    createdResult,
    publish,
    reloadBank: loadBank,
  };
}
