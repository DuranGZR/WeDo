import { useQueryClient } from '@tanstack/react-query';
import * as Notifications from 'expo-notifications';
import { usePathname } from 'expo-router';
import { useCallback, useEffect, useRef } from 'react';
import { Platform } from 'react-native';

import { queryKeys } from '@/api/query-keys';
import { useUnreadNotificationCount } from '@/features/notifications/hooks';
import { consumeNotificationTap } from '@/features/notifications/navigation';
import {
  registerForPushNotifications,
  syncAppBadgeCount,
} from '@/features/notifications/service';
import { useAuthStore } from '@/store/auth-store';
import { useLanguageStore } from '@/store/language-store';

function isAuthPath(pathname: string | null | undefined): boolean {
  if (!pathname) return true;
  return (
    pathname === '/welcome' ||
    pathname.startsWith('/sign-in') ||
    pathname.startsWith('/sign-up') ||
    pathname.startsWith('/verify-email')
  );
}

export function NotificationEffects() {
  const client = useQueryClient();
  const pathname = usePathname();
  const language = useLanguageStore((state) => state.language);
  const accessToken = useAuthStore((state) => state.accessToken);
  const hydrated = useAuthStore((state) => state.hydrated);
  const user = useAuthStore((state) => state.user);
  const pushEnabled = useAuthStore(
    (state) => state.user?.push_notifications_enabled ?? true,
  );
  const unreadQuery = useUnreadNotificationCount();

  const activePathRef = useRef(pathname);
  const pushEnabledRef = useRef(pushEnabled);
  const handledResponseIds = useRef(new Set<string>());
  const pendingTap = useRef<{
    id: string;
    data: Record<string, unknown>;
  } | null>(null);

  useEffect(() => {
    activePathRef.current = pathname;
  }, [pathname]);

  useEffect(() => {
    pushEnabledRef.current = pushEnabled;
  }, [pushEnabled]);

  const flushPendingTap = useCallback(() => {
    const authState = useAuthStore.getState();
    if (!authState.hydrated || !authState.user || !pendingTap.current) return;
    if (isAuthPath(activePathRef.current)) return;
    const target = pendingTap.current;
    pendingTap.current = null;
    consumeNotificationTap(target.data, client);
  }, [client]);

  useEffect(() => {
    if (Platform.OS === 'web') return;
    Notifications.setNotificationHandler({
      handleNotification: async (notification) => {
        const data = (notification.request.content.data ?? {}) as Record<string, unknown>;
        const itemId = typeof data.item_id === 'string' ? data.item_id : undefined;
        const type = typeof data.type === 'string' ? data.type : undefined;
        const viewingTargetChat =
          Boolean(itemId) &&
          type === 'comment_created' &&
          activePathRef.current === `/item/${itemId}`;
        const allowSound = pushEnabledRef.current && !viewingTargetChat;

        return {
          shouldShowBanner: !viewingTargetChat,
          shouldShowList: !viewingTargetChat,
          shouldPlaySound: allowSound,
          shouldSetBadge: true,
        };
      },
    });
  }, []);

  useEffect(() => {
    if (!accessToken || typeof unreadQuery.data !== 'number') return;
    void syncAppBadgeCount(unreadQuery.data);
  }, [accessToken, unreadQuery.data]);

  useEffect(() => {
    if (Platform.OS === 'web') return undefined;

    const recordTap = (response: Notifications.NotificationResponse | null) => {
      if (!response) return;
      const responseId = response.notification.request.identifier;
      if (handledResponseIds.current.has(responseId)) return;
      const rawData = response.notification.request.content.data;
      const data = (rawData && typeof rawData === 'object' ? rawData : {}) as Record<
        string,
        unknown
      >;
      handledResponseIds.current.add(responseId);
      pendingTap.current = { id: responseId, data };
      flushPendingTap();
    };

    const received = Notifications.addNotificationReceivedListener((event) => {
      const data = (event.request.content.data ?? {}) as Record<string, unknown>;
      const itemId = typeof data.item_id === 'string' ? data.item_id : undefined;
      void client.invalidateQueries({ queryKey: queryKeys.unreadCount });
      void client.invalidateQueries({ queryKey: queryKeys.notifications });
      void client.invalidateQueries({ queryKey: ['items'] });
      void client.invalidateQueries({ queryKey: ['lists'] });
      void client.invalidateQueries({ queryKey: ['spaces'] });
      if (itemId) {
        void client.invalidateQueries({ queryKey: queryKeys.item(itemId) });
        void client.invalidateQueries({
          queryKey: ['items', itemId, 'comments'],
        });
      }
    });

    const responseSub = Notifications.addNotificationResponseReceivedListener(
      (response) => {
        recordTap(response);
      },
    );

    void Notifications.getLastNotificationResponseAsync()
      .then((last) => {
        recordTap(last);
      })
      .catch(() => undefined);

    return () => {
      received.remove();
      responseSub.remove();
    };
  }, [client, flushPendingTap]);

  useEffect(() => {
    if (!hydrated || !user) return;
    flushPendingTap();
  }, [flushPendingTap, hydrated, pathname, user]);

  useEffect(() => {
    if (Platform.OS === 'web') return;
    if (!accessToken || !pushEnabled) return;
    void registerForPushNotifications(accessToken).catch(() => undefined);
  }, [accessToken, pushEnabled, language]);

  return null;
}
