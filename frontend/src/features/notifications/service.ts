import AsyncStorage from '@react-native-async-storage/async-storage';
import Constants from 'expo-constants';
import {
  AndroidImportance,
  PermissionStatus,
  getExpoPushTokenAsync,
  getPermissionsAsync,
  requestPermissionsAsync,
  setBadgeCountAsync,
  setNotificationChannelAsync,
} from 'expo-notifications';
import { Platform } from 'react-native';

import { apiClient } from '@/api/client/api-client';
import { currentLanguage, t } from '@/i18n';

export const NOTIFICATION_CHANNELS = [
  {
    id: 'wedo-activity',
    nameKey: 'notifications.channelActivity' as const,
    importance: AndroidImportance.DEFAULT,
    sound: 'wedo_chime.wav',
  },
  {
    id: 'wedo-chat',
    nameKey: 'notifications.channelChat' as const,
    importance: AndroidImportance.HIGH,
    sound: 'wedo_chime.wav',
  },
  {
    id: 'wedo-plans',
    nameKey: 'notifications.channelPlans' as const,
    importance: AndroidImportance.HIGH,
    sound: 'wedo_plan.wav',
  },
  {
    id: 'wedo-reminders',
    nameKey: 'notifications.channelReminders' as const,
    importance: AndroidImportance.MAX,
    sound: 'wedo_plan.wav',
  },
] as const;

export async function ensureNotificationChannels() {
  if (Platform.OS !== 'android') return;
  for (const channel of NOTIFICATION_CHANNELS) {
    await setNotificationChannelAsync(channel.id, {
      name: t(channel.nameKey),
      importance: channel.importance,
      sound: channel.sound,
      vibrationPattern: [0, 180, 90, 180],
      lightColor: '#9E7F60',
    });
  }
}

export async function syncAppBadgeCount(count: number) {
  if (Platform.OS === 'web') return;
  await setBadgeCountAsync(Math.max(0, count)).catch(() => undefined);
}

export async function registerForPushNotifications(accessToken: string) {
  if (Platform.OS === 'web') return false;
  await ensureNotificationChannels();

  const existing = await getPermissionsAsync();
  const permission =
    existing.status === PermissionStatus.GRANTED
      ? existing
      : await requestPermissionsAsync({
          ios: {
            allowAlert: true,
            allowBadge: true,
            allowSound: true,
          },
        });
  if (permission.status !== PermissionStatus.GRANTED) return false;

  const projectId =
    Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
  if (!projectId) return false;

  let deviceId = await AsyncStorage.getItem('wedo.device-id');
  if (!deviceId) {
    deviceId = `device-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    await AsyncStorage.setItem('wedo.device-id', deviceId);
  }
  const token = await getExpoPushTokenAsync({ projectId });
  await apiClient('/api/v1/devices', {
    method: 'POST',
    accessToken,
    body: {
      device_id: deviceId,
      platform: Platform.OS === 'ios' ? 'ios' : 'android',
      push_token: token.data,
      language: currentLanguage(),
    },
  });
  return true;
}
