import { apiClient } from './client';

export const FRIENDLY_TIERS: Array<{ tier: number; label: string; description: string }> = [
  { tier: 1, label: 'Starter', description: 'Builds foundational concepts with guided practice.' },
  { tier: 2, label: 'Explorer', description: 'Practices core ideas with straightforward recall.' },
  { tier: 3, label: 'Learner', description: 'Reinforces fundamentals through simple applications.' },
  { tier: 4, label: 'Steady', description: 'Applies core concepts across standard exercises.' },
  { tier: 5, label: 'Focused', description: 'Handles mixed problem patterns with growing confidence.' },
  { tier: 6, label: 'Capable', description: 'Connects multi-concept steps and moderate reasoning.' },
  { tier: 7, label: 'Skilled', description: 'Solves analytical questions independently.' },
  { tier: 8, label: 'Bright', description: 'Tackles complex reasoning and conceptual twists.' },
  { tier: 9, label: 'Scholar', description: 'Excels at multi-step synthesis and rigorous logic.' },
  { tier: 10, label: 'Excellent', description: 'Masters challenge-grade synthesis and edge cases.' },
];

export const CUSTOM_QUESTION_FORMATS = [
  { value: 'MCQ', label: 'Multiple Choice (MCQ)' },
  { value: 'MSQ', label: 'Multiple Select (MSQ)' },
  { value: 'TRUE_FALSE', label: 'True / False' },
  { value: 'ONE_WORD', label: 'One Word' },
  { value: 'FILL_IN_THE_BLANKS', label: 'Fill in the Blanks' },
  { value: 'NUMERICAL', label: 'Numerical' },
  { value: 'MATCH_THE_FOLLOWING', label: 'Match the Following' },
  { value: 'ASSERTION_REASON', label: 'Assertion & Reason' },
  { value: 'DIAGRAM_BASED', label: 'Diagram / Visual Based' },
  { value: 'COMPREHENSION_BASED', label: 'Case Study / Comprehension' },
  { value: 'SHORT_ANSWER', label: 'Short Answer' },
  { value: 'LONG_ANSWER', label: 'Long Answer' },
];

export interface StudentSubjectTier {
  id: number;
  student: number;
  subject: string;
  subject_key: string;
  proficiency_tier: number;
  label: string;
  next_label: string | null;
  tier_locked: boolean;
  tier_streak_up: number;
  tier_streak_down: number;
  tier_exams_since_change: number;
  tier_support_flag: boolean;
  eligible_for_upgrade: boolean;
  eligible_upgrade_reason: string;
  eligible_for_downgrade: boolean;
  eligible_downgrade_reason: string;
  cooldown_until: string | null;
  in_cooldown: boolean;
  assigned_teacher_name: string | null;
  active_request_id: number | null;
  active_request_status: string | null;
  active_request_type: string | null;
  tier_last_changed_at: string | null;
  updated_at: string;
}

export interface TierRequestEvaluationExam {
  delivery_id: number;
  paper_id: number;
  paper_title: string;
  version_id: number;
  version_label: string;
  version_tier: number | null;
  version_tier_label: string | null;
  mode: string;
  status: string;
  attempt_id: number | null;
  attempt_status: string | null;
  score: number | null;
  max_score: number | null;
  percentage: number | null;
}

export interface TierRequest {
  id: number;
  student: number;
  student_name: string;
  student_username: string;
  school: number | null;
  class_section: number | null;
  class_name: string | null;
  subject: string;
  subject_key: string;
  request_type: 'UPGRADE_ELIGIBLE' | 'DOWNGRADE_REVIEW' | 'HIGHER_TIER_CHALLENGE';
  request_type_display: string;
  status: 'PENDING' | 'IN_EVALUATION' | 'APPROVED' | 'REJECTED' | 'CANCELLED';
  status_display: string;
  current_tier: number;
  current_label: string;
  requested_tier: number;
  requested_label: string;
  assigned_teacher: number | null;
  assigned_teacher_name: string | null;
  routing_source: string;
  student_note: string;
  eligibility_snapshot: Record<string, unknown>;
  teacher_decision_tier: number | null;
  decision_label: string | null;
  teacher_comment: string;
  decided_by: number | null;
  decided_by_name: string | null;
  decided_at: string | null;
  cooldown_days: number;
  cooldown_until: string | null;
  evaluation_exams: TierRequestEvaluationExam[];
  has_evaluated_challenge_exam: boolean;
  can_approve: boolean;
  source_paper_has_target_version: boolean;
  created_at: string;
  updated_at: string;
}

export interface AllTierQuestionItem {
  source: 'BANK' | 'PAPER_VERSION';
  paper_version_id?: number;
  question_id: number | null;
  question_text: string;
  question_type: string;
  marks: number;
  difficulty: 'EASY' | 'MEDIUM' | 'HARD';
  learner_level: 'BEGINNER' | 'INTERMEDIATE' | 'ADVANCED';
  proficiency_tier: number | null;
  tier_label: string | null;
  options: Record<string, string> | null;
  correct_answer: string;
  explanation: string;
  subject: string;
  topic_name: string;
  figure_id: string | null;
  diagram_url: string | null;
}

export interface CustomQuestionDraft {
  localId: string;
  question_text: string;
  question_type: string;
  marks: number;
  difficulty: 'EASY' | 'MEDIUM' | 'HARD';
  learner_level: 'BEGINNER' | 'INTERMEDIATE' | 'ADVANCED';
  proficiency_tier?: number | null;
  options?: Record<string, string> | null;
  correct_answer: string;
  explanation: string;
  figure_id: string;
  drive_file_id: string;
  diagram_url: string;
  image_caption: string;
  save_to_bank: boolean;
}

export interface UploadedDiagramResponse {
  figure_id: string;
  drive_file_id: string;
  web_view_link: string;
  image_url: string;
  mime_type: string;
  file_name: string;
  storage: 'google_drive' | 'local';
}

export const fetchMySubjectTiers = async (studentId?: number): Promise<StudentSubjectTier[]> => {
  const res = await apiClient.get<{ subject_tiers: StudentSubjectTier[] }>('/api/users/my-subject-tiers/', {
    params: studentId ? { student_id: studentId } : undefined,
  });
  return res.data.subject_tiers || [];
};

export const assignSubjectTier = async (payload: {
  student_id: number;
  subject: string;
  proficiency_tier: number;
  reason?: string;
}): Promise<StudentSubjectTier> => {
  const res = await apiClient.post<StudentSubjectTier>('/api/users/subject-tiers/assign/', payload);
  return res.data;
};

export const fetchTierRequests = async (params?: {
  status?: string;
  request_type?: string;
  subject?: string;
}): Promise<TierRequest[]> => {
  const res = await apiClient.get<{ requests: TierRequest[] }>('/api/users/tier-requests/', { params });
  return res.data.requests || [];
};

export const fetchTierRequestDetail = async (id: number): Promise<TierRequest> => {
  const res = await apiClient.get<TierRequest>(`/api/users/tier-requests/${id}/`);
  return res.data;
};

export interface CompletedExamOption {
  attempt_id: number;
  delivery_id: number;
  paper_title: string;
  version_label: string;
  status: string;
  score: number | null;
  max_score: number | null;
  submitted_at: string | null;
}

export interface EligibleRequestSubject {
  subject: string;
  subject_key: string;
  current_tier: number;
  current_label: string;
  in_cooldown: boolean;
  cooldown_until: string | null;
  assigned_teacher_name: string | null;
  completed_exams: CompletedExamOption[];
}

export const fetchEligibleRequestSubjects = async (): Promise<EligibleRequestSubject[]> => {
  const res = await apiClient.get<{ subjects: EligibleRequestSubject[] }>(
    '/api/users/tier-requests/eligible-subjects/',
  );
  return res.data.subjects || [];
};

export const createTierRequest = async (payload: {
  subject: string;
  request_type: 'UPGRADE_ELIGIBLE' | 'HIGHER_TIER_CHALLENGE';
  requested_tier?: number;
  requested_label?: string;
  source_attempt_id?: number;
  student_note?: string;
}): Promise<TierRequest> => {
  const res = await apiClient.post<TierRequest>('/api/users/tier-requests/', payload);
  return res.data;
};

export const decideTierRequest = async (
  id: number,
  payload: {
    decision: 'APPROVE' | 'REJECT';
    target_tier?: number;
    comment?: string;
    cooldown_days?: number;
  },
): Promise<TierRequest> => {
  const res = await apiClient.post<TierRequest>(`/api/users/tier-requests/${id}/decide/`, payload);
  return res.data;
};

export const cancelTierRequest = async (id: number): Promise<TierRequest> => {
  const res = await apiClient.post<TierRequest>(`/api/users/tier-requests/${id}/cancel/`);
  return res.data;
};

export const allowChallengeExam = async (
  id: number,
): Promise<{
  needs_custom_paper: boolean;
  delivery_id?: number;
  detail?: string;
  request?: TierRequest;
}> => {
  const res = await apiClient.post(`/api/users/tier-requests/${id}/allow-exam/`);
  return res.data;
};

export const uploadCustomDiagram = async (
  file: File,
  subject?: string,
): Promise<UploadedDiagramResponse> => {
  const form = new FormData();
  form.append('file', file);
  if (subject) form.append('subject', subject);
  const res = await apiClient.post<UploadedDiagramResponse>('/api/papers/custom-diagram-upload/', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
};

export const fetchAllTierQuestions = async (params?: {
  subject?: string;
  tier?: number | '';
  question_type?: string;
  difficulty?: string;
  search?: string;
  limit?: number;
}): Promise<AllTierQuestionItem[]> => {
  const query: Record<string, string | number> = {};
  if (params?.subject) query.subject = params.subject;
  if (params?.tier) query.tier = params.tier;
  if (params?.question_type) query.question_type = params.question_type;
  if (params?.difficulty) query.difficulty = params.difficulty;
  if (params?.search) query.search = params.search;
  if (params?.limit) query.limit = params.limit;
  const res = await apiClient.get<{ questions: AllTierQuestionItem[] }>('/api/papers/all-tier-questions/', {
    params: query,
  });
  return res.data.questions || [];
};

export const createCustomEvaluationPaper = async (payload: {
  title: string;
  instructions?: string;
  subject?: string;
  duration_minutes?: number;
  target_tier?: number | null;
  bank_questions: AllTierQuestionItem[];
  custom_questions: Omit<CustomQuestionDraft, 'localId'>[];
  finalize?: boolean;
  deliver_to_student_id?: number | null;
  tier_request_id?: number | null;
}): Promise<{
  paper_id: number;
  version_id: number;
  version_label: string;
  title: string;
  total_marks: number;
  question_count: number;
  saved_bank_question_ids: number[];
  delivery_id: number | null;
  tier_request_id: number | null;
  tier_request_status: string | null;
}> => {
  const res = await apiClient.post('/api/papers/custom-evaluation-paper/', payload);
  return res.data;
};
