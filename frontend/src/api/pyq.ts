import { apiClient } from './client';

export interface PyqVisualAsset {
  asset_id: string;
  page: number;
  type: string;
  caption: string;
  question_no?: string;
  topic_name?: string;
  drive_file_id?: string;
  url: string;
  width?: number;
  height?: number;
}

export interface PyqVisualAid {
  url: string;
  caption: string;
  type: string;
  exam_year?: number;
  source?: string;
}

export interface PyqQuestionItem {
  question_no: string;
  question_text: string;
  marks: number;
  question_type: string;
  topic_name: string;
  concept_tag: string;
  visual_refs?: string[];
}

export interface PastPaperDocument {
  id: number;
  school: number | null;
  school_name: string | null;
  is_global: boolean;
  uploaded_by: number | null;
  uploaded_by_username: string | null;
  source_type: 'GLOBAL_SEED' | 'SCHOOL_UPLOAD' | 'INTERNAL_PAPER';
  title: string;
  board: string;
  standard: number;
  subject: string;
  medium: string;
  exam_year: number;
  exam_session: string;
  question_count: number;
  total_marks: number;
  extraction_metadata: Record<string, any>;
  created_at: string;
  questions_json?: PyqQuestionItem[];
}

export interface PyqTopicStat {
  topic_name: string;
  years_appeared: number[];
  repeat_years_count: number;
  papers_appeared_count: number;
  question_count: number;
  total_marks: number;
  avg_marks_per_paper: number;
  weightage_percent: number;
  priority: 'HIGH' | 'MEDIUM' | 'LOW';
  format_breakdown: Record<string, number>;
  sample_questions: {
    exam_year: number;
    marks: number;
    question_type: string;
    question_text: string;
    concept_tag?: string;
  }[];
}

export interface PyqRepeatedCluster {
  concept_title: string;
  topic_name: string;
  repeat_count: number;
  years_appeared: number[];
  total_marks: number;
  occurrences: {
    exam_year: number;
    marks: number;
    question_type: string;
    question_text: string;
    visual_urls?: string[];
  }[];
}

export interface PyqSummaryNote {
  topic_name: string;
  priority: 'HIGH' | 'MEDIUM' | 'LOW';
  repeat_years_count: number;
  years_appeared: number[];
  total_marks: number;
  avg_marks_per_paper: number;
  weightage_percent: number;
  textbook_grounded: boolean;
  overview: string;
  key_points: string[];
  must_know_formulas: string[];
  common_question_patterns: string[];
  exam_tips: string[];
  sample_pyqs?: {
    exam_year: number;
    marks: number;
    question_type: string;
    question_text: string;
    visual_urls?: string[];
  }[];
  visual_aids?: PyqVisualAid[];
}

export interface PyqAnalysisReport {
  id: number;
  school: number | null;
  school_name: string | null;
  is_global: boolean;
  created_by: number | null;
  created_by_username: string | null;
  title: string;
  board: string;
  standard: number;
  subject: string;
  medium: string;
  include_global_stock: boolean;
  textbook_enriched: boolean;
  matched_textbook_titles: string[];
  years_covered: number[];
  papers_analyzed_count: number;
  total_questions_analyzed: number;
  status: 'DRAFT' | 'PUBLISHED';
  created_at: string;
  updated_at: string;
  paper_ids?: number[];
  topic_stats_json?: PyqTopicStat[];
  repeated_clusters_json?: PyqRepeatedCluster[];
  summary_notes_json?: PyqSummaryNote[];
}

export interface BatchUploadResult {
  created_count: number;
  skipped_duplicates: string[];
  errors: { filename: string; error: string }[];
  papers: PastPaperDocument[];
}

export const pyqApi = {
  getPapers: async (params?: {
    board?: string;
    standard?: number;
    subject?: string;
    medium?: string;
    scope?: 'all' | 'global' | 'school';
  }): Promise<PastPaperDocument[]> => {
    const query = new URLSearchParams();
    if (params?.board) query.set('board', params.board);
    if (params?.standard) query.set('standard', String(params.standard));
    if (params?.subject) query.set('subject', params.subject);
    if (params?.medium) query.set('medium', params.medium);
    if (params?.scope && params.scope !== 'all') query.set('scope', params.scope);
    const qs = query.toString();
    const res = await apiClient.get<PastPaperDocument[]>(qs ? `/api/pyq/papers/?${qs}` : '/api/pyq/papers/');
    return res.data;
  },

  getPaperDetail: async (id: number): Promise<PastPaperDocument> => {
    const res = await apiClient.get<PastPaperDocument>(`/api/pyq/papers/${id}/`);
    return res.data;
  },

  uploadBatch: async (formData: FormData): Promise<BatchUploadResult> => {
    const res = await apiClient.post<BatchUploadResult>('/api/pyq/papers/upload-batch/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return res.data;
  },

  importPaperVersion: async (payload: {
    paper_version_id: number;
    board: string;
    standard: number;
    subject: string;
    medium: string;
    exam_year: number;
  }): Promise<PastPaperDocument> => {
    const res = await apiClient.post<PastPaperDocument>('/api/pyq/papers/import-version/', payload);
    return res.data;
  },

  deletePaper: async (id: number): Promise<void> => {
    await apiClient.delete(`/api/pyq/papers/${id}/`);
  },

  getReports: async (params?: {
    board?: string;
    standard?: number;
    subject?: string;
  }): Promise<PyqAnalysisReport[]> => {
    const query = new URLSearchParams();
    if (params?.board) query.set('board', params.board);
    if (params?.standard) query.set('standard', String(params.standard));
    if (params?.subject) query.set('subject', params.subject);
    const qs = query.toString();
    const res = await apiClient.get<PyqAnalysisReport[]>(qs ? `/api/pyq/reports/?${qs}` : '/api/pyq/reports/');
    return res.data;
  },

  getReportDetail: async (id: number): Promise<PyqAnalysisReport> => {
    const res = await apiClient.get<PyqAnalysisReport>(`/api/pyq/reports/${id}/`);
    return res.data;
  },

  analyzePapers: async (payload: {
    board: string;
    standard: number;
    subject: string;
    medium: string;
    title?: string;
    paper_ids?: number[];
    include_global_stock?: boolean;
    enrich_with_textbook?: boolean;
    is_global?: boolean;
    status?: 'DRAFT' | 'PUBLISHED';
  }): Promise<PyqAnalysisReport> => {
    const res = await apiClient.post<PyqAnalysisReport>('/api/pyq/reports/analyze/', payload);
    return res.data;
  },

  updateReport: async (
    id: number,
    payload: {
      title?: string;
      status?: 'DRAFT' | 'PUBLISHED';
      summary_notes_json?: PyqSummaryNote[];
    }
  ): Promise<PyqAnalysisReport> => {
    const res = await apiClient.patch<PyqAnalysisReport>(`/api/pyq/reports/${id}/`, payload);
    return res.data;
  },

  deleteReport: async (id: number): Promise<void> => {
    await apiClient.delete(`/api/pyq/reports/${id}/`);
  },

  downloadReportDocx: async (id: number, fallbackTitle = 'PYQ_Summary_Notes'): Promise<void> => {
    const res = await apiClient.get(`/api/pyq/reports/${id}/export-docx/`, {
      responseType: 'blob',
    });
    const headerFilename = res.headers['x-filename'];
    const safeBase = fallbackTitle.replace(/[^a-zA-Z0-9_-]+/g, '_');
    const filename = headerFilename || `${safeBase}_Summary_Notes.docx`;
    const blobUrl = window.URL.createObjectURL(new Blob([res.data]));
    const link = document.createElement('a');
    link.href = blobUrl;
    link.setAttribute('download', filename);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(blobUrl);
  },
};
