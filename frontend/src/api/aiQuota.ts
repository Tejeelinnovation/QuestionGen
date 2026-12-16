import { apiClient } from './client';

export interface AIQuotaModelEntry {
  model_name: string;
  display_name: string;
  priority_rank: number;
  tier_label: string;
  is_primary_configured: boolean;
  is_active_now: boolean;
  status: 'ACTIVE' | 'COOLDOWN' | 'RATE_LIMITED' | 'EXHAUSTED' | 'STANDBY' | 'UNCONFIGURED' | string;
  cooldown_remaining_sec: number;
  rpm_used: number;
  rpm_limit: number;
  rpm_remaining: number;
  rpm_remaining_pct: number;
  rpm_reset_in_seconds: number;
  rpd_used: number;
  tracked_calls_today: number;
  baseline_used_offset: number;
  rpd_limit: number;
  rpd_remaining: number;
  rpd_remaining_pct: number;
  tpm_limit: number;
  requests_succeeded: number;
  requests_rate_limited: number;
  requests_errored: number;
  prompt_tokens: number;
  output_tokens: number;
  total_tokens: number;
  last_called_at: string | null;
  last_feature: string;
  last_error: string;
}

export interface AIQuotaSwitchEvent {
  from_model: string;
  to_model: string;
  reason: string;
  feature: string;
  timestamp: string;
}

export interface AIQuotaFeatureBreakdown {
  key: string;
  label: string;
  calls_today: number;
}

export interface AIQuotaGroqModelEntry {
  model_name: string;
  display_name: string;
  priority_rank: number;
  is_active_now: boolean;
  status: 'ACTIVE' | 'COOLDOWN' | 'RATE_LIMITED' | 'EXHAUSTED' | 'STANDBY' | 'UNCONFIGURED' | string;
  cooldown_remaining_sec: number;
  rpm_used: number;
  rpm_limit: number;
  rpm_remaining_pct: number;
  rpm_reset_in_seconds: number;
  tpm_used: number;
  tpm_limit: number;
  tpm_remaining_pct: number;
  tpm_reset_in_seconds: number;
  rpd_used: number;
  rpd_limit: number;
  rpd_remaining: number;
  rpd_remaining_pct: number;
  total_tokens: number;
  tpd_limit: number;
  tpd_remaining: number;
  tpd_remaining_pct: number;
  last_called_at: string | null;
  last_error: string;
}

export interface AIQuotaSnapshot {
  configured: boolean;
  health_status: 'HEALTHY' | 'SWITCHED' | 'CRITICAL' | 'UNCONFIGURED' | string;
  configured_primary_model: string;
  active_model: string;
  active_model_display: string;
  last_switch: AIQuotaSwitchEvent | null;
  quota_date_pt: string;
  pt_now: string;
  daily_reset_in_seconds: number;
  summary: {
    active_rpm_used: number;
    active_rpm_limit: number;
    active_rpm_remaining_pct: number;
    active_rpm_reset_in_seconds: number;
    active_rpd_used: number;
    active_rpd_limit: number;
    active_rpd_remaining: number;
    active_rpd_remaining_pct: number;
    aggregate_rpd_used: number;
    aggregate_rpd_limit: number;
    aggregate_rpd_remaining: number;
    aggregate_remaining_pct: number;
    total_calls_today: number;
    total_succeeded_today: number;
    total_rate_limited_today: number;
    total_tokens_today: number;
    last_call_at: string | null;
    last_feature: string;
  };
  models: AIQuotaModelEntry[];
  feature_breakdown: AIQuotaFeatureBreakdown[];
  groq?: {
    configured: boolean;
    status: 'ACTIVE' | 'SWITCHED' | 'COOLDOWN' | 'RATE_LIMITED' | 'EXHAUSTED' | 'UNCONFIGURED' | string;
    active_model: string;
    active_model_display: string;
    fallback_mode: 'groq_parallel' | 'dual_gemini' | string;
    last_switch?: AIQuotaSwitchEvent | null;
    calls_today: number;
    requests_succeeded: number;
    requests_rate_limited: number;
    rpm_used: number;
    rpm_limit: number;
    tpm_used?: number;
    tpm_limit: number;
    rpd_limit: number;
    rpd_remaining?: number;
    rpd_remaining_pct: number;
    tpd_limit: number;
    tpd_remaining?: number;
    total_tokens_today: number;
    tpd_remaining_pct: number;
    cooldown_remaining_sec: number;
    last_called_at: string | null;
    last_error: string;
    models?: AIQuotaGroqModelEntry[];
  };
  tracking_note: string;
}

export interface UpdateAIQuotaPayload {
  action?: 'reset_cooldowns' | 'reset_today';
  model_name?: string;
  rpm_limit?: number;
  rpd_limit?: number;
  tpm_limit?: number;
  baseline_used_offset?: number;
}

export const aiQuotaApi = {
  getQuota: async (): Promise<AIQuotaSnapshot> => {
    const response = await apiClient.get<AIQuotaSnapshot>('/api/ai-quota/');
    return response.data;
  },

  updateQuota: async (payload: UpdateAIQuotaPayload): Promise<AIQuotaSnapshot> => {
    const response = await apiClient.patch<AIQuotaSnapshot>('/api/ai-quota/', payload);
    return response.data;
  },
};
