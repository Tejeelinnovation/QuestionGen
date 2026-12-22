import React, { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Bell, CheckCheck, X } from 'lucide-react';
import { useNotifications } from '../../context/NotificationContext';
import { useBreakpoint } from '../../hooks/useBreakpoint';
import type { NotificationItem } from '../../api/notifications';

function relativeTime(iso: string): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return 'Just now';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function categoryStyle(cat: NotificationItem['category']): string {
  switch (cat) {
    case 'EXAM':
      return 'bg-forest/15 text-forest';
    case 'RESULT':
      return 'bg-lime/70 text-ink';
    case 'TRACK':
      return 'bg-grape/15 text-grape';
    case 'REQUEST':
      return 'bg-ember/15 text-ember';
    case 'INTEGRITY':
      return 'bg-red-100 text-red-700';
    default:
      return 'bg-bg text-ink/70';
  }
}

export const NotificationBell: React.FC = () => {
  const {
    enabled,
    unreadCount,
    notifications,
    loading,
    activeTab,
    setActiveTab,
    refreshList,
    markRead,
    markAllRead,
    autoReadForPath,
  } = useNotifications();
  const breakpoint = useBreakpoint();
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  // Smart auto-read when user directly opens a related page without clicking bell
  useEffect(() => {
    if (!enabled) return;
    void autoReadForPath(location.pathname);
  }, [enabled, location.pathname, autoReadForPath]);

  // Close popover on outside click (Desktop)
  useEffect(() => {
    if (!open || breakpoint !== 'desktop') return;
    const onDown = (e: MouseEvent | TouchEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('touchstart', onDown);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('touchstart', onDown);
    };
  }, [open, breakpoint]);

  // Completely hidden for Super Admin
  if (!enabled) return null;

  const handleToggle = () => {
    const next = !open;
    setOpen(next);
    if (next) void refreshList(activeTab);
  };

  const handleTab = (tab: 'all' | 'unread') => {
    setActiveTab(tab);
    void refreshList(tab);
  };

  const handleItemClick = async (item: NotificationItem) => {
    if (!item.is_read) {
      await markRead(item.id);
    }
    setOpen(false);
    if (item.action_url) {
      navigate(item.action_url);
    }
  };

  const panelBody = (
    <div className="flex flex-col h-full">
      <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <h3 className="font-heading font-bold text-sm text-ink">Notifications</h3>
          {unreadCount > 0 && (
            <span className="px-2 py-0.5 rounded-pill bg-ember text-white text-[10px] font-bold">
              {unreadCount > 99 ? '99+' : unreadCount}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          {unreadCount > 0 && (
            <button
              type="button"
              onClick={() => void markAllRead()}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-pill text-[11px] font-semibold text-forest hover:bg-forest/10 cursor-pointer"
            >
              <CheckCheck className="w-3.5 h-3.5" />
              Mark all read
            </button>
          )}
          {breakpoint !== 'desktop' && (
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="p-1.5 rounded-pill hover:bg-bg cursor-pointer"
              aria-label="Close notifications"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="px-4 py-2 border-b border-border flex gap-1.5 shrink-0">
        {(['all', 'unread'] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => handleTab(t)}
            className={`px-3 py-1 rounded-pill text-xs font-heading font-semibold cursor-pointer transition-colors ${
              activeTab === t ? 'bg-ink text-white' : 'bg-bg text-ink/70 hover:text-ink'
            }`}
          >
            {t === 'all' ? 'All' : `Unread${unreadCount > 0 ? ` (${unreadCount})` : ''}`}
          </button>
        ))}
      </div>

      {/* List */}
      <div className="overflow-y-auto flex-1 divide-y divide-border/50">
        {loading ? (
          <div className="p-6 text-center text-xs text-ink/50">Loading notifications...</div>
        ) : notifications.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Bell className="w-7 h-7 text-ink/25 mx-auto" />
            <p className="text-xs font-medium text-ink/55">
              {activeTab === 'unread' ? "You're all caught up!" : 'No notifications yet.'}
            </p>
          </div>
        ) : (
          notifications.map((n) => (
            <button
              key={n.id}
              type="button"
              onClick={() => void handleItemClick(n)}
              className={`w-full text-left px-4 py-3 flex items-start gap-3 hover:bg-bg/60 transition-colors cursor-pointer ${
                !n.is_read ? 'bg-forest/[0.04]' : ''
              }`}
            >
              <span
                className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${
                  !n.is_read ? 'bg-ember' : 'bg-transparent'
                }`}
              />
              <div className="flex-1 min-w-0 space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className={`px-2 py-0.5 rounded-pill text-[10px] font-semibold ${categoryStyle(n.category)}`}>
                    {n.category_display}
                  </span>
                  <span className="text-[10px] font-mono text-ink/45 shrink-0">
                    {relativeTime(n.created_at)}
                  </span>
                </div>
                <p className={`text-xs leading-snug ${!n.is_read ? 'font-bold text-ink' : 'font-medium text-ink/80'}`}>
                  {n.title}
                </p>
                {n.message && (
                  <p className="text-[11px] text-ink/60 line-clamp-2">{n.message}</p>
                )}
              </div>
            </button>
          ))
        )}
      </div>
    </div>
  );

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={handleToggle}
        aria-label="Notifications"
        className="relative w-9 h-9 rounded-pill border border-border bg-surface hover:bg-bg flex items-center justify-center text-ink active:scale-95 transition-transform duration-100 cursor-pointer"
      >
        <Bell className="w-4 h-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-pill bg-ember text-white text-[10px] font-bold flex items-center justify-center leading-none shadow-xs">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {/* Desktop: Anchored Popover */}
      {open && breakpoint === 'desktop' && (
        <div className="absolute right-0 top-full mt-2 w-[380px] max-h-[520px] rounded-lg border border-border bg-surface shadow-float z-50 overflow-hidden flex flex-col">
          {panelBody}
        </div>
      )}

      {/* Tablet: Slide-over Drawer */}
      {open && breakpoint === 'tablet' && (
        <div className="fixed inset-0 z-50 bg-ink/40 flex justify-end" onClick={() => setOpen(false)}>
          <div
            className="w-full max-w-md h-full bg-surface border-l border-border shadow-float flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {panelBody}
          </div>
        </div>
      )}

      {/* Mobile: Full-Screen Sheet */}
      {open && breakpoint === 'mobile' && (
        <div className="fixed inset-0 z-50 bg-surface flex flex-col">
          {panelBody}
        </div>
      )}
    </div>
  );
};
