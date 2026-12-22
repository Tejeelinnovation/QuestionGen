import { apiClient } from './client';

export interface NotificationItem {
  id: number;
  category:
    | 'EXAM'
    | 'RESULT'
    | 'TRACK'
    | 'REQUEST'
    | 'VALIDATION'
    | 'INTEGRITY'
    | 'ASSIGNMENT'
    | 'JOB'
    | 'PYQ'
    | 'SYSTEM';
  category_display: string;
  event_type: string;
  title: string;
  message: string;
  action_url: string;
  target_type: string;
  target_id: string;
  is_read: boolean;
  read_at: string | null;
  created_at: string;
}

export interface NotificationsResponse {
  unread_count: number;
  notifications: NotificationItem[];
}

export const fetchNotifications = async (
  tab: 'all' | 'unread' = 'all',
  limit = 30,
): Promise<NotificationsResponse> => {
  const res = await apiClient.get<NotificationsResponse>('/api/notifications/', {
    params: { tab, limit },
  });
  return res.data;
};

export const fetchUnreadNotificationCount = async (): Promise<number> => {
  const res = await apiClient.get<{ unread_count: number }>('/api/notifications/unread-count/');
  return res.data.unread_count ?? 0;
};

export const markNotificationRead = async (id: number): Promise<number> => {
  const res = await apiClient.post<{ unread_count: number }>(`/api/notifications/${id}/read/`);
  return res.data.unread_count ?? 0;
};

export const markAllNotificationsRead = async (): Promise<void> => {
  await apiClient.post('/api/notifications/mark-all-read/');
};

export const autoReadNotifications = async (payload: {
  target_type?: string;
  target_id?: string;
  action_url?: string;
}): Promise<number> => {
  const res = await apiClient.post<{ unread_count: number }>('/api/notifications/auto-read/', payload);
  return res.data.unread_count ?? 0;
};
