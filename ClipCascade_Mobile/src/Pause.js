// Pausing sync on this phone. Whether it is paused, and until when, is kept on
// the native side (AndroidSyncPause.kt), which also keeps the clipboard unread
// meanwhile. Ask in the moment it matters: a pause can run out at any time.
import {AppState, DeviceEventEmitter, NativeModules} from 'react-native';
import {useEffect, useSyncExternalStore} from 'react';

const native = NativeModules.SyncPause;

export const PAUSE_MINUTES = [5, 15, 30];

export const isPaused = () => native.isPausedSync();

// {paused, left: milliseconds or -1 without an end, until: '14:35' or '',
//  kept, lost: how many items came meanwhile and are, or are not, in the history}
export const readPause = () => JSON.parse(native.getStateSync());

// 0 minutes: until somebody ends it.
export const pauseSync = minutes => native.start(minutes);
export const resumeSync = () => native.end();

// Something came from another device while sync is paused.
export const countArrival = kept => native.arrived(kept === true)
  .catch(() => { console.warn('Could not count what came during the pause'); });
export const forgetArrivals = () => native.forgetArrived().catch(() => {});

export const onPauseChanged = listener => DeviceEventEmitter.addListener('SYNC_PAUSE', listener);

// The button in the notification of the sync service, also while no screen is open.
export const RESUME_ACTION = 'resume-sync';
export const handlePauseNotification = async ({detail}) => {
  if (detail?.pressAction?.id === RESUME_ACTION) await resumeSync();
};

/* For the screens: the same, with the minutes left as people say them. */

const describe = ({paused, left, until, kept, lost}) =>
  ({paused, open: left < 0, minutes: Math.ceil(left / 60000), lastMinute: left >= 0 && left < 60000, until, kept, lost});

let shown = describe(readPause());
const listeners = new Set();
const refresh = () => {
  const next = describe(readPause());
  if (Object.keys(next).every(key => next[key] === shown[key])) return;
  shown = next;
  listeners.forEach(listener => listener());
};
onPauseChanged(refresh);

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export function usePause() {
  const pause = useSyncExternalStore(subscribe, () => shown);
  useEffect(() => {
    refresh();
    const timer = setInterval(() => { if (AppState.currentState !== 'background') refresh(); }, 1000);
    const state = AppState.addEventListener('change', refresh);
    return () => {
      clearInterval(timer);
      state.remove();
    };
  }, []);
  return pause;
}
