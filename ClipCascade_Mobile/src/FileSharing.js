// Sending files straight to one of the person's devices. The work is done in
// android/app/src/main/java/com/clipcascade/files; this file keeps its latest
// state for the screens, passes commands on and shows the notifications.
import {AppState, DeviceEventEmitter, NativeModules} from 'react-native';
import {useSyncExternalStore} from 'react';
import notifee from '@notifee/react-native';
import {pick} from '@react-native-documents/picker';
import {getDataFromAsyncStorage} from './AsyncStorageManagement';
import {downloadDirectoryLabel} from './DownloadDirectory';
import {isMoving, isOver, percent, transferStatus, transferTitle} from './FileSharingRules';
import {currentLanguage, t} from './I18n';

const native = NativeModules.FileSharing;
const NOTHING = {support: 'unknown', connected: false, devices: [], transfers: []};
const SETTLE_MS = 2000;

const parse = json => {
  try {
    return {...NOTHING, ...JSON.parse(json)};
  } catch {
    return NOTHING;
  }
};

// `shared` holds what came from another app until the person chooses where it
// goes: {uris, sendAsBefore} or {text, sendAsBefore}.
let current = {...parse(native?.getStateSync()), shared: null};
const listeners = new Set();

const change = next => {
  current = {...current, ...next};
  listeners.forEach(listener => listener(current));
};

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export const useFileSharing = () => useSyncExternalStore(subscribe, () => current);

// Those that ended while the app was open. They stay at the top of the screen
// until the person leaves the app.
const justEnded = new Set();
const mark = transfers => transfers.map(transfer => ({...transfer, justEnded: justEnded.has(transfer.id)}));

const update = state => {
  const known = new Map(current.transfers.map(transfer => [transfer.id, isOver(transfer)]));
  for (const {id, outcome} of state.transfers) {
    if (outcome && known.get(id) !== true && AppState.currentState === 'active') justEnded.add(id);
  }
  change({...state, transfers: mark(state.transfers)});
};

AppState.addEventListener('change', state => {
  if (state !== 'background' || !justEnded.size) return;
  justEnded.clear();
  change({transfers: mark(current.transfers)});
});

/* Notifications */

const DOWNLOADS = 'downloads'; // AndroidStorage.kt
export const folderLabel = folder =>
  (!folder || folder === DOWNLOADS ? t('share.downloads') : downloadDirectoryLabel(folder));

// How each transfer was last shown. Those from before this screen opened stay as they are.
const shown = new Map(current.transfers.map(transfer => [transfer.id, 'over']));

const show = (transfer, {over = false, openFolder = false} = {}) => {
  const status = transferStatus(transfer, t, currentLanguage(), folderLabel);
  return notifee.displayNotification({
    id: `ClipCascade_File_${transfer.id}`,
    title: transferTitle(transfer, t),
    body: openFolder ? `${status} ${t('files.openFolder')}` : status,
    data: openFolder ? {downloadDirectory: transfer.folder, downloadId: transfer.id} : {},
    android: {
      channelId: 'ClipCascade_Progress',
      smallIcon: 'ic_small_icon',
      onlyAlertOnce: true,
      ongoing: !over,
      progress: over ? undefined : {max: 100, current: percent(transfer)},
      pressAction: {id: openFolder ? 'open-download-folder' : 'default', launchActivity: 'default'},
    },
  });
};

const notify = async transfer => {
  const before = shown.get(transfer.id);
  if (before === 'over') return;
  if (!isOver(transfer)) {
    const now = Date.now();
    if (transfer.outgoing || !isMoving(transfer) || now - (before || 0) < 1000) return;
    shown.set(transfer.id, now);
    await show(transfer);
    return;
  }
  shown.set(transfer.id, 'over');
  // The person sees on the screen how sending went, or has ended it themselves.
  const known = transfer.outgoing ? AppState.currentState === 'active' : false;
  const unwanted = !transfer.outgoing && transfer.outcome === 'done' &&
    (await getDataFromAsyncStorage('download_notifications')) === 'false';
  if (known || unwanted || ['cancelled', 'stopped'].includes(transfer.outcome)) {
    await notifee.cancelNotification(`ClipCascade_File_${transfer.id}`);
    return;
  }
  await show(transfer, {over: true, openFolder: !transfer.outgoing && transfer.finishedFiles > 0});
};

let latest = '';
DeviceEventEmitter.addListener('FILE_SHARING', json => {
  if (json === latest) return;
  latest = json;
  update(parse(json));
  for (const id of [...shown.keys()]) {
    if (!current.transfers.some(transfer => transfer.id === id)) shown.delete(id);
  }
  for (const transfer of current.transfers) {
    // Files arrive whether or not notifications can be shown.
    notify(transfer).catch(error => console.warn('Could not show a file notification', error));
  }
});

/* For the sync service */

export const startFileSharing = () => native?.start();
export const stopFileSharing = async () => {
  change({shared: null});
  await native?.stop();
};

const settled = () => new Promise(resolve => {
  let timer;
  const check = () => {
    if (current.support !== 'no' && !current.connected) return false;
    clearTimeout(timer);
    listeners.delete(check);
    resolve();
    return true;
  };
  if (!native || check()) {
    resolve();
    return;
  }
  listeners.add(check);
  timer = setTimeout(() => {
    listeners.delete(check);
    resolve();
  }, SETTLE_MS);
});

// Files from another app's Share menu. False when no device can take them
// directly, so that they go the usual way.
export const offerSharedFiles = async (uris, sendAsBefore) => {
  // The app may have been opened by the share itself.
  await settled();
  if (current.support !== 'yes' || !current.devices.length) return false;
  change({shared: {uris, sendAsBefore}});
  return true;
};

// From another app's Share menu: {type, content}. Without `sendAsBefore` there
// is no sync that could send it to all devices.
export const offerContent = ({type, content}, sendAsBefore = null) =>
  change({shared: {...(type === 'text' ? {text: content} : {uris: [].concat(content)}), sendAsBefore}});

/* For the screens */

export const takeShared = () => {
  const {shared} = current;
  if (shared) change({shared: null});
  return shared;
};

// [{uri, name, size}]; size is -1 for a file that cannot be read.
export const describeFiles = async uris => JSON.parse(await native.describe(uris));

export const pickFiles = async () => {
  // Access that lasts until the file is sent, also when the app was closed meanwhile.
  const files = await pick({mode: 'open', allowMultiSelection: true, requestLongTermAccess: true});
  return describeFiles(files.map(file => file.uri));
};

export const forgetFiles = files => {
  if (files.length) native.forget(files.map(file => file.uri));
};

export const sendFiles = (deviceId, files) => native.send(deviceId, files);
export const cancelTransfer = id => native.cancel(id);
export const dismissTransfer = id => {
  // When sync is stopped, only this list still has it.
  change({transfers: current.transfers.filter(transfer => transfer.id !== id)});
  native.dismiss(id);
  notifee.cancelNotification(`ClipCascade_File_${id}`).catch(() => {});
};

export const openReceivedFolder = folder =>
  (!folder || folder === DOWNLOADS ? native.openDownloads() : NativeModules.NativeBridgeModule.openDownloadDirectory(folder));

export const phoneModel = () => native?.getModelSync() ?? '';
export const deviceNameChanged = () => native?.rename();
