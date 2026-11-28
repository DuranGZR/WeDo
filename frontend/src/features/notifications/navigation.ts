import type { QueryClient } from '@tanstack/react-query';
import * as Linking from 'expo-linking';
import { router } from 'expo-router';

import { queryKeys } from '@/api/query-keys';
import { collaborationApi } from '@/features/collaboration/api';
import { useSpaceStore } from '@/store/space-store';

export function resolveNotificationRoute(data: Record<string, unknown>): string | null {
  const itemId = typeof data.item_id === 'string' ? data.item_id : undefined;
  const listId = typeof data.list_id === 'string' ? data.list_id : undefined;
  const planId = typeof data.plan_id === 'string' ? data.plan_id : undefined;
  const spaceId = typeof data.space_id === 'string' ? data.space_id : undefined;
  const focus = typeof data.focus === 'string' ? data.focus : undefined;
  const type = typeof data.type === 'string' ? data.type : undefined;

  if (itemId) {
    const openComments = focus === 'comments' || type === 'comment_created';
    return openComments ? `/item/${itemId}?focus=comments` : `/item/${itemId}`;
  }
  if (listId) return `/list/${listId}`;
  if (planId) return '/(tabs)/lists?section=plans';
  if (spaceId) return `/space/${spaceId}`;
  return null;
}

export function handleNotificationData(data: Record<string, unknown>) {
  const spaceId = typeof data.space_id === 'string' ? data.space_id : undefined;
  if (spaceId && useSpaceStore.getState().selectedSpaceId !== spaceId) {
    useSpaceStore.getState().setSelectedSpaceId(spaceId);
  }
  const route = resolveNotificationRoute(data);
  if (route) {
    router.push(route as never);
  }
}

export function consumeNotificationTap(
  data: Record<string, unknown>,
  client?: QueryClient,
) {
  const notificationId =
    typeof data.notification_id === 'string' ? data.notification_id : undefined;
  if (notificationId) {
    void collaborationApi
      .readNotification(notificationId)
      .then(() => {
        if (!client) return;
        void client.invalidateQueries({ queryKey: queryKeys.unreadCount });
        void client.invalidateQueries({ queryKey: queryKeys.notifications });
      })
      .catch(() => undefined);
  }
  handleNotificationData(data);
}

export function parseDeepLink(url: string) {
  const parsed = Linking.parse(url);
  return { path: parsed.path, queryParams: parsed.queryParams };
}
