// A copy that was not sent because it may be sensitive, when the person has chosen that
// (docs/v1/GROUP5.md). It is said once, without a sound: on the Home screen and in the
// lasting notification, until something else takes its place. Never what was copied.
// The service and the screens run in one JavaScript runtime, so this is kept in memory only.
import {useSyncExternalStore} from 'react';
import {kindOf} from './ClipboardHistory';
import {isClipboardSyncEnabled, readSensitiveMode} from './DevicePreferences';

const SHOWN_MS = 10 * 60 * 1000;

let heldBack = null; // {kind, timer}
const listeners = new Set();
const change = next => {
  if (heldBack === next) return;
  clearTimeout(heldBack?.timer);
  heldBack = next;
  listeners.forEach(listener => listener());
};

export const readHeldBack = () => heldBack?.kind ?? null;
export const forgetHeldBack = () => change(null);

// Whether this text must not go out unless the person says so.
export const mustAsk = async text => {
  const kind = await kindOf(text);
  return kind && (await readSensitiveMode()) === 'block' ? kind : null;
};

// For what was copied in another app. True when it stays here.
export const holdBack = async text => {
  const kind = await mustAsk(text);
  // With sending switched off nobody expects it to go anywhere.
  if (kind && await isClipboardSyncEnabled('send_clipboard')) change({kind, timer: setTimeout(forgetHeldBack, SHOWN_MS)});
  return !!kind;
};

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
export const useHeldBack = () => useSyncExternalStore(subscribe, readHeldBack);
