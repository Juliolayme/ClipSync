// Current app language. The phone decides it (res/values*/strings.xml), so the
// screens, the notifications and the native windows always agree.
import {DeviceEventEmitter, NativeModules} from 'react-native';
import {useCallback, useSyncExternalStore} from 'react';
import {translate} from './Strings';

const read = () => {
  try {
    const {override, language} = JSON.parse(NativeModules.AppTools.getLanguageSync());
    return {override, language: language === 'vi' ? 'vi' : 'en'};
  } catch {
    return {override: 'system', language: 'en'};
  }
};

let current = read();
const listeners = new Set();

const refresh = () => {
  const next = read();
  if (next.language === current.language && next.override === current.override) return;
  current = next;
  listeners.forEach(listener => listener());
};

DeviceEventEmitter.addListener('LANGUAGE_CHANGED', refresh);

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

// For code outside the screens, such as notifications.
export const t = (key, params) => translate(current.language, key, params);

export const useLanguage = () => useSyncExternalStore(subscribe, () => current);

export const useT = () => {
  const {language} = useLanguage();
  return useCallback((key, params) => translate(language, key, params), [language]);
};

// 'system' | 'en' | 'vi'
export const setLanguage = async override => {
  await NativeModules.AppTools.setLanguage(override);
  refresh();
};
