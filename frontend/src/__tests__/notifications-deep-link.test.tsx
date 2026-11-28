import fs from 'node:fs';
import path from 'node:path';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, waitFor } from '@testing-library/react-native';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { Platform } from 'react-native';

import { apiClient } from '@/api/client/api-client';
import appConfig from '../../app.config';
import { collaborationApi } from '@/features/collaboration/api';
import {
  consumeNotificationTap,
  handleNotificationData,
  resolveNotificationRoute,
} from '@/features/notifications/navigation';
import {
  NOTIFICATION_CHANNELS,
  registerForPushNotifications,
} from '@/features/notifications/service';
import { i18n } from '@/i18n';
import { NotificationEffects } from '@/providers/notification-effects';
import { useAuthStore } from '@/store/auth-store';
import { useSpaceStore } from '@/store/space-store';

let mockPathname = '/(tabs)';

jest.mock('expo-router', () => ({
  router: { push: jest.fn(), replace: jest.fn() },
  usePathname: () => mockPathname,
}));
jest.mock('expo-constants', () => ({
  __esModule: true,
  default: { expoConfig: { extra: { eas: { projectId: 'eas-test-id' } } } },
}));
jest.mock('expo-notifications', () => ({
  AndroidImportance: { DEFAULT: 5, HIGH: 6, MAX: 7 },
  PermissionStatus: { GRANTED: 'granted' },
  setNotificationChannelAsync: jest.fn().mockResolvedValue(undefined),
  setNotificationHandler: jest.fn(),
  setBadgeCountAsync: jest.fn().mockResolvedValue(undefined),
  getPermissionsAsync: jest.fn().mockResolvedValue({ status: 'granted' }),
  requestPermissionsAsync: jest.fn().mockResolvedValue({ status: 'granted' }),
  getExpoPushTokenAsync: jest.fn().mockResolvedValue({ data: 'ExponentPushToken[jest]' }),
  addNotificationReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
  addNotificationResponseReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
  getLastNotificationResponseAsync: jest.fn().mockResolvedValue(null),
}));
jest.mock('@/api/client/api-client', () => ({
  apiClient: jest.fn().mockResolvedValue({}),
}));
jest.mock('@/features/collaboration/api', () => ({
  collaborationApi: {
    unreadCount: jest.fn().mockResolvedValue({ count: 3 }),
    readNotification: jest.fn().mockResolvedValue(undefined),
  },
}));

describe('Notifications sounds, channels, and expanded deep links', () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    mockPathname = '/(tabs)';
    useSpaceStore.setState({ selectedSpaceId: 'space-old' });
    useAuthStore.setState({
      hydrated: true,
      accessToken: null,
      user: null,
    });
    await i18n.changeLanguage('tr');
  });

  it('embeds selected Silk chime and Calm plan WAV assets in app.config.ts', () => {
    const soundsDir = path.resolve(__dirname, '../../assets/sounds');
    expect(fs.existsSync(path.join(soundsDir, 'wedo_chime.wav'))).toBe(true);
    expect(fs.existsSync(path.join(soundsDir, 'wedo_plan.wav'))).toBe(true);

    const plugin = appConfig.plugins?.find(
      (entry) => Array.isArray(entry) && entry[0] === 'expo-notifications',
    ) as [string, { defaultChannel?: string; sounds?: string[] }] | undefined;

    expect(plugin?.[1].defaultChannel).toBe('wedo-activity');
    expect(plugin?.[1].sounds).toEqual([
      './assets/sounds/wedo_chime.wav',
      './assets/sounds/wedo_plan.wav',
    ]);
  });

  it('resolves routes for comments, items, lists, plans tab, and spaces', () => {
    expect(resolveNotificationRoute({ item_id: 'i-1', type: 'comment_created' })).toBe(
      '/item/i-1?focus=comments',
    );
    expect(resolveNotificationRoute({ item_id: 'i-2', focus: 'comments' })).toBe(
      '/item/i-2?focus=comments',
    );
    expect(resolveNotificationRoute({ item_id: 'i-3', type: 'item_completed' })).toBe(
      '/item/i-3',
    );
    expect(resolveNotificationRoute({ list_id: 'l-9', space_id: 's-1' })).toBe(
      '/list/l-9',
    );
    expect(resolveNotificationRoute({ plan_id: 'p-4', space_id: 's-1' })).toBe(
      '/(tabs)/lists?section=plans',
    );
    expect(resolveNotificationRoute({ space_id: 's-1' })).toBe('/space/s-1');

    handleNotificationData({ list_id: 'l-9', space_id: 's-99' });
    expect(useSpaceStore.getState().selectedSpaceId).toBe('s-99');
    expect(router.push).toHaveBeenCalledWith('/list/l-9');

    const client = new QueryClient();
    consumeNotificationTap(
      {
        notification_id: 'n-7',
        item_id: 'i-5',
        type: 'comment_created',
        space_id: 's-55',
      },
      client,
    );
    expect(collaborationApi.readNotification).toHaveBeenCalledWith('n-7');
    expect(router.push).toHaveBeenCalledWith('/item/i-5?focus=comments');
  });

  it('creates Android channels with wedo_chime.wav and wedo_plan.wav and registers device', async () => {
    const originalOs = Platform.OS;
    Object.defineProperty(Platform, 'OS', { value: 'android' });
    try {
      const ok = await registerForPushNotifications('jwt-token-1');
      expect(ok).toBe(true);
      const chatCh = NOTIFICATION_CHANNELS.find((c) => c.id === 'wedo-chat')!;
      const plansCh = NOTIFICATION_CHANNELS.find((c) => c.id === 'wedo-plans')!;
      const remCh = NOTIFICATION_CHANNELS.find((c) => c.id === 'wedo-reminders')!;

      expect(Notifications.setNotificationChannelAsync).toHaveBeenCalledWith(
        'wedo-chat',
        expect.objectContaining({
          name: 'Yorumlar ve Sohbet',
          sound: 'wedo_chime.wav',
          importance: chatCh.importance,
        }),
      );
      expect(Notifications.setNotificationChannelAsync).toHaveBeenCalledWith(
        'wedo-plans',
        expect.objectContaining({
          name: 'Ortak Planlar',
          sound: 'wedo_plan.wav',
          importance: plansCh.importance,
        }),
      );
      expect(Notifications.setNotificationChannelAsync).toHaveBeenCalledWith(
        'wedo-reminders',
        expect.objectContaining({
          name: 'Plan Hatırlatıcıları',
          sound: 'wedo_plan.wav',
          importance: remCh.importance,
        }),
      );
      expect(apiClient).toHaveBeenCalledWith(
        '/api/v1/devices',
        expect.objectContaining({
          method: 'POST',
          accessToken: 'jwt-token-1',
        }),
      );
    } finally {
      Object.defineProperty(Platform, 'OS', { value: originalOs });
    }
  });

  it('configures foreground banner suppression in active chat and routes cold-start taps', async () => {
    mockPathname = '/item/item-open';
    useAuthStore.setState({
      hydrated: true,
      accessToken: 'jwt-token-2',
      user: {
        id: 'u1',
        display_name: 'İpek',
        email: 'ipek@example.com',
        preferred_language: 'tr',
        notify_partner_activity: true,
        push_notifications_enabled: true,
      } as never,
    });
    jest.mocked(Notifications.getLastNotificationResponseAsync).mockResolvedValueOnce({
      notification: {
        request: {
          identifier: 'cold-1',
          content: {
            data: {
              type: 'comment_created',
              item_id: 'item-cold',
              space_id: 'space-new',
              notification_id: 'notif-cold',
            },
          },
        },
      },
    } as never);

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    });
    const ui = render(
      <QueryClientProvider client={client}>
        <NotificationEffects />
      </QueryClientProvider>,
    );

    expect(Notifications.setNotificationHandler).toHaveBeenCalled();
    const handler = jest.mocked(Notifications.setNotificationHandler).mock.calls[0]?.[0];
    expect(handler).toBeDefined();

    const suppressed = await handler!.handleNotification({
      request: {
        content: { data: { type: 'comment_created', item_id: 'item-open' } },
      },
    } as never);
    expect(suppressed).toEqual({
      shouldShowBanner: false,
      shouldShowList: false,
      shouldPlaySound: false,
      shouldSetBadge: true,
    });

    const active = await handler!.handleNotification({
      request: {
        content: { data: { type: 'plan_reminder', item_id: 'item-other' } },
      },
    } as never);
    expect(active).toEqual({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: true,
    });

    await waitFor(() => {
      expect(router.push).toHaveBeenCalledWith('/item/item-cold?focus=comments');
    });
    expect(collaborationApi.readNotification).toHaveBeenCalledWith('notif-cold');
    ui.unmount();
    client.clear();
  });
});
