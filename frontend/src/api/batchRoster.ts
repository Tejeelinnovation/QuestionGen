import { apiClient } from './client';

export interface GroupedDeliveryCard {
  group_key: string;
  batch_id: string | null;
  primary_delivery_id: number;
  paper_id: number;
  paper_title: string;
  mode: string;
  status: string;
  class_name: string;
  created_at: string;
  available_until: string | null;
  is_tiered: boolean;
  is_random_versions: boolean;
  delivery_count: number;
  track_count: number;
  set_count: number;
  track_labels: string[];
  total_marks: number;
  total_students_assigned: number;
  submitted_count: number;
  evaluated_count: number;
  needs_review_count: number;
  failed_grading_jobs_count: number;
}

export interface BatchRosterRow {
  student_id: number;
  student_username: string;
  full_name: string;
  roll_number: string;
  delivery_id: number;
  version_id: number;
  version_label: string;
  proficiency_tier: number | null;
  track_key: string;
  track_label: string;
  set_label: string;
  attempt_id: number | null;
  status: string;
  score: number | null;
  max_score: number;
  percentage: number | null;
  objective_marks: number;
  descriptive_marks: number;
  deductions: number;
  submitted_at: string | null;
  ungraded_count: number;
  needs_review_count: number;
  failed_grading_jobs: number;
}

export interface BatchRosterGroup {
  key: string;
  label: string;
  proficiency_tier: number | null;
  sets: string[];
  assigned: number;
  submitted: number;
  evaluated: number;
  needs_review: number;
  ungraded: number;
  rows: BatchRosterRow[];
}

export interface BatchResultsRoster {
  batch_id: string | null;
  paper_id: number;
  paper_title: string;
  is_tiered: boolean;
  delivery_mode: string;
  delivery_count: number;
  primary_delivery_id: number;
  class_name: string;
  total_marks: number;
  summary: {
    total_students_assigned: number;
    attempts_count: number;
    submitted_count: number;
    evaluated_count: number;
    not_started_count: number;
    needs_review_count: number;
    ungraded_count: number;
    failed_grading_jobs_count: number;
  };
  available_tracks: Array<{ key: string; label: string; proficiency_tier: number | null }>;
  available_sets: string[];
  groups: BatchRosterGroup[];
  rows: BatchRosterRow[];
}

export interface BatchRosterQuery {
  tier?: string;
  set?: string;
  status?: string;
  needs_review?: boolean;
  search?: string;
  sort?: 'roll_number' | 'name' | 'score' | 'track';
}

export const batchRosterApi = {
  getGroupedDeliveries: async (): Promise<GroupedDeliveryCard[]> => {
    const res = await apiClient.get<GroupedDeliveryCard[]>('/api/deliveries/grouped/');
    return res.data;
  },

  getBatchResults: async (batchId: string, query: BatchRosterQuery = {}): Promise<BatchResultsRoster> => {
    const params = new URLSearchParams();
    if (query.tier) params.set('tier', query.tier);
    if (query.set) params.set('set', query.set);
    if (query.status && query.status !== 'ALL') params.set('status', query.status);
    if (query.needs_review) params.set('needs_review', '1');
    if (query.search) params.set('search', query.search);
    if (query.sort) params.set('sort', query.sort);
    const qs = params.toString();
    const res = await apiClient.get<BatchResultsRoster>(
      `/api/deliveries/batch/${batchId}/results/${qs ? `?${qs}` : ''}`
    );
    return res.data;
  },

  exportBatchGradebook: async (
    batchId: string,
    sort: 'roll_number' | 'name' | 'score' | 'track' = 'roll_number'
  ): Promise<void> => {
    const response = await apiClient.get(
      `/api/deliveries/batch/${batchId}/export-gradebook/?sort=${sort}`,
      { responseType: 'blob' }
    );
    const disposition = response.headers['content-disposition'];
    let filename = `Gradebook_Combined.xlsx`;
    if (disposition && disposition.includes('filename=')) {
      const match = disposition.match(/filename="?([^";]+)"?/);
      if (match && match[1]) filename = match[1];
    }
    const blob = new Blob([response.data], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
  },

  createRandomVersions: async (
    paperId: number,
    payload: {
      source_version_id?: number;
      count: number;
      method?: 'shuffle' | 'paraphrased';
      shuffle_options?: boolean;
      auto_finalize?: boolean;
    }
  ): Promise<{
    paper_id: number;
    method: 'shuffle' | 'paraphrased';
    paraphrase_fallback?: boolean;
    count: number;
    versions: Array<{ id: number; version_label: string; status: string; total_marks: number }>;
  }> => {
    const res = await apiClient.post(`/api/papers/${paperId}/create-random-versions/`, payload);
    return res.data;
  },

  deliverRandomVersions: async (
    paperId: number,
    payload: {
      class_section_id?: number;
      student_ids?: number[];
      version_ids?: number[];
      mode?: 'ONLINE' | 'PRINT';
      available_from?: string | null;
      available_until?: string | null;
    }
  ): Promise<{
    batch_id: string;
    paper_id: number;
    paper_title: string;
    total_students_assigned: number;
    version_count: number;
    deliveries: Array<{ delivery_id: number; version_id: number; version_label: string; assigned_count: number }>;
  }> => {
    const res = await apiClient.post(`/api/papers/${paperId}/deliver-random-versions/`, payload);
    return res.data;
  },
};
