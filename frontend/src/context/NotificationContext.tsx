import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  autoReadNotifications,
  fetchNotifications,
  fetchUnreadNotificationCount,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationItem,
} from '../api/notifications';
import { useAuth } from '../auth/AuthContext';

interface NotificationContextValue {
  enabled: boolean;
  unreadCount: number;
  notifications: NotificationItem[];
  loading: boolean;
  activeTab: 'all' | 'unread';
  setActiveTab: (tab: 'all' | 'unread') => void;
  refreshList: (tab?: 'all' | 'unread') => Promise<void>;
  refreshCount: () => Promise<void>;
  markRead: (id: number) => Promise<void>;
  markAllRead: () => Promise<void>;
  autoReadForPath: (pathname: string) => Promise<void>;
}

const NotificationContext = createContext<NotificationContextValue | null>(null);

const POLL_INTERVAL_MS = 30_000;

function matchPathToAutoRead(pathname: string): { target_type?: string; target_id?: string; action_url?: string } | null {
  if (/^\/tier-requests(\/|$)/.test(pathname)) {
    return { target_type: 'tier_request', action_url: '/tier-requests' };
  }
  if (/^\/my-levels(\/|$)/.test(pathname)) {
    return { action_url: '/my-levels' };
  }
  const attemptMatch = pathname.match(/^\/attempts\/(\d+)\/(grade|result)(\/|$)/);
  if (attemptMatch) {
    return { target_type: 'attempt', target_id: attemptMatch[1], action_url: pathname };
  }
  const deliveryMatch = pathname.match(/^\/deliveries\/(\d+)\/(attempt|results)(\/|$)/);
  if (deliveryMatch) {
    return { target_type: 'delivery', target_id: deliveryMatch[1], action_url: pathname };
  }
  if (/^\/qbm\/validation-queue(\/|$)/.test(pathname)) {
    return { action_url: '/qbm/validation-queue' };
  }
  if (/^\/qbm\/my-submissions(\/|$)/.test(pathname)) {
    return { action_url: '/qbm/my-submissions' };
  }
  if (/^\/pyq-insights(\/|$)/.test(pathname)) {
    return { action_url: '/pyq-insights' };
  }
  return null;
}

export const NotificationProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, hasCapability } = useAuth();
  const isSuperAdmin =
    !user || user.role_label === 'Super Admin' || hasCapability('CREATE_SCHOOL');
  const enabled = Boolean(user) && !isSuperAdmin;

  const [unreadCount, setUnreadCount] = useState(0);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeTab, setActiveTab] = useState<'all' | 'unread'>('all');

  const refreshCount = useCallback(async () => {
    if (!enabled) return;
    try {
      const count = await fetchUnreadNotificationCount();
      setUnreadCount(count);
    } catch {
      // Silent background poll failure
    }
  }, [enabled]);

  const refreshList = useCallback(
    async (tabOverride?: 'all' | 'unread') => {
      if (!enabled) return;
      const tab = tabOverride ?? activeTab;
      setLoading(true);
      try {
        const res = await fetchNotifications(tab, 30);
        setUnreadCount(res.unread_count);
        setNotifications(res.notifications);
      } catch {
        // Silent failure
      } finally {
        setLoading(false);
      }
    },
    [enabled, activeTab],
  );

  const markRead = useCallback(
    async (id: number) => {
      if (!enabled) return;
      setNotifications((prev) =>
        prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)),
      );
      try {
        const nextCount = await markNotificationRead(id);
        setUnreadCount(nextCount);
        if (activeTab === 'unread') {
          setNotifications((prev) => prev.filter((n) => n.id !== id));
        }
      } catch {
        await refreshList();
      }
    },
    [enabled, activeTab, refreshList],
  );

  const markAllRead = useCallback(async () => {
    if (!enabled) return;
    try {
      await markAllNotificationsRead();
      setUnreadCount(0);
      setNotifications((prev) =>
        activeTab === 'unread' ? [] : prev.map((n) => ({ ...n, is_read: true })),
      );
    } catch {
      await refreshList();
    }
  }, [enabled, activeTab, refreshList]);

  const autoReadForPath = useCallback(
    async (pathname: string) => {
      if (!enabled) return;
      const rule = matchPathToAutoRead(pathname);
      if (!rule) return;
      try {
        const nextCount = await autoReadNotifications(rule);
        setUnreadCount(nextCount);
      } catch {
        // Silent
      }
    },
    [enabled],
  );

  // Initial fetch + 30s polling + window focus refresh (disabled for Super Admin)
  useEffect(() => {
    if (!enabled) {
      setUnreadCount(0);
      setNotifications([]);
      return;
    }
    void refreshCount();
    const id = window.setInterval(() => {
      void refreshCount();
    }, POLL_INTERVAL_MS);
    const onFocus = () => void refreshCount();
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(id);
      window.removeEventListener('focus', onFocus);
    };
  }, [enabled, refreshCount]);

  return (
    <NotificationContext.Provider
      value={{
        enabled,
        unreadCount,
        notifications,
        loading,
        activeTab,
        setActiveTab,
        refreshList,
        refreshCount,
        markRead,
        markAllRead,
        autoReadForPath,
      }}
    >
      {children}
    </NotificationContext.Provider>
  );
};

export const useNotifications = (): NotificationContextValue => {
  const ctx = useContext(NotificationContext);
  if (!ctx) {
    throw new Error('useNotifications must be used within NotificationProvider');
  }
  return ctx;
};
