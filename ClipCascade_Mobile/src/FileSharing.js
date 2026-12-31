// Sending files straight to one of the person's devices. The work is done in
// android/app/src/main/java/com/clipcascade/files; this file keeps its latest
// state for the screens, passes commands on and shows the notifications.
import {AppState, DeviceEventEmitter, NativeModules} from 'react-native';
import {useEffect, useSyncExternalStore} from 'react';
import notifee from '@notifee/react-native';
import {pick, pickDirectory} from '@react-native-documents/picker';
import {getDataFromAsyncStorage} from './AsyncStorageManagement';
import {downloadDirectoryLabel} from './DownloadDirectory';
import {onPreferenceSaved} from './DevicePreferences';
import {devicesState, isMoving, isOver, isWaiting, percent, transferStatus, transferTitle, transferWay, waitingTime} from './FileSharingRules';
import {currentLanguage, t} from './I18n';
import {linkProblem} from './LinkRules';
import {onPauseChanged} from './Pause';

const native = NativeModules.FileSharing;
const NOTHING = {
  support: 'unknown', connected: false, self: null, seals: false, words: false, otherKey: false, devices: [], transfers: [],
  held: null, // {problem, devices}, the devices that are off, once the server has told them
  links: null, // of the account, and what came through them, see LinkRules.js
};
const SETTLE_MS = 2000;
const LOOK_MS = 10000;

const parse = json => {
  try {
    const state = {...NOTHING, ...JSON.parse(json)};
    return {...state, transfers: [...state.transfers].sort((one, other) => (one.since ?? 0) - (other.since ?? 0))};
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

// For PinSync.js and Links.js.
export const onSharingChanged = subscribe;

/* For pinned items, PinSync.js: the devices, and a way to say something to them that the server cannot read. */

export const connectedDevices = () => {
  const {connected, self, seals, devices} = current;
  return {self: connected && seals ? self : null, devices: devices.filter(device => device.pins).map(device => device.id)};
};
export const onPinMessage = listener => DeviceEventEmitter.addListener('PINS', ({from, body}) => listener(from, JSON.parse(body)));
export const sendPinMessage = (deviceId, body) => native.sendPins(deviceId, JSON.stringify(body));

export const useFileSharing = () => useSyncExternalStore(subscribe, () => current);

// Those that ended while the app was open. They stay at the top of the screen
// until the person leaves the app.
const justEnded = new Set();
const mark = transfers => transfers.map(transfer => ({...transfer, justEnded: justEnded.has(transfer.id)}));

const update = state => {
  const known = new Map(current.transfers.map(transfer => [transfer.id, isOver(transfer)]));
  for (const {id, outcome} of state.transfers) {
    if (!outcome && known.get(id)) shown.delete(id); // It could not be saved, and is tried again.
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
export const folderLabel = folder => {
  if (!folder || folder === DOWNLOADS) return t('share.downloads');
  if (folder.startsWith(`${DOWNLOADS}/`)) return `${t('share.downloads')}${folder.slice(DOWNLOADS.length)}`;
  // A folder inside of the chosen one is named like a chosen one.
  const [tree, inside] = folder.split('/document/');
  return downloadDirectoryLabel(inside ? `${tree.slice(0, tree.indexOf('/tree/'))}/tree/${inside}` : folder);
};

// How each transfer was last shown: 'over', or {at, waits}. Those from before this screen opened stay as they are.
const shown = new Map(current.transfers.map(transfer => [transfer.id, 'over']));

const show = (transfer, {over = false, openFolder = false} = {}) => {
  const way = over ? transferWay(transfer, t) : '';
  const status = [way, transferStatus(transfer, t, currentLanguage(), folderLabel), waitingTime(transfer, t)].filter(Boolean).join('. ');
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
    const at = Date.now();
    const waits = isWaiting(transfer);
    if (!waits && !isMoving(transfer)) {
      // All of it is on the server, or nothing may come for now.
      if (shown.delete(transfer.id)) await notifee.cancelNotification(`ClipCascade_File_${transfer.id}`);
      return;
    }
    // Sending starts in front of the person. Only when it has to wait they may have left, and want to know how it goes on.
    if (transfer.outgoing && !waits && !before) return;
    if (before && before.waits === waits && at - before.at < 1000) return;
    shown.set(transfer.id, {at, waits});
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
    if (current.support !== 'no' && !(current.connected && (current.devices.length || current.held))) return false;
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
// directly, now or when it comes on, and no link can be made for them either, so
// that they go the usual way.
export const offerSharedFiles = async (uris, sendAsBefore) => {
  // The app may have been opened by the share itself.
  await settled();
  if (current.support !== 'yes' || (devicesState(current) !== 'ready' && linkProblem(current, true))) return false;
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

// {uri, name, size, files, leftOut}, where `files` is their number. `onCount`
// hears how many there are so far. Fails with the code TOO_MANY or STOPPED.
export const pickFolder = async onCount => {
  const {uri} = await pickDirectory({requestLongTermAccess: true});
  const counting = DeviceEventEmitter.addListener('FOLDER_COUNT', onCount);
  try {
    onCount(0);
    return JSON.parse(await native.countFolder(uri));
  } catch (error) {
    native.forget([uri]);
    throw Object.assign(error, {uri});
  } finally {
    counting.remove();
  }
};
export const stopCounting = () => native.stopCounting();

export const forgetFiles = files => {
  if (files.length) native.forget(files.map(file => file.uri));
};

export const sendFiles = (deviceId, files) => native.send(deviceId, files);
export const sendFolder = (deviceId, folder) => native.sendFolder(deviceId, folder.uri);

/* For a device that is off, docs/v1/HELD.md: the server keeps the files until then. */

export const holdFiles = (deviceId, files) => native.hold(deviceId, files);
export const holdFolder = (deviceId, folder) => native.holdFolder(deviceId, folder.uri);
export const lookAtHeld = () => native?.lookAtHeld();

// While a screen shows it. Nobody says when a device goes off that shares only its
// clipboard, or when somebody has used a link. Sync keeps the screens running in the
// background too, where nobody looks at them.
export const useFreshHeld = () => useEffect(() => {
  const look = () => { if (AppState.currentState === 'active') lookAtHeld(); };
  lookAtHeld();
  const timer = setInterval(look, LOOK_MS);
  const coming = AppState.addEventListener('change', look);
  return () => {
    clearInterval(timer);
    coming.remove();
  };
}, []);

// Files may come now, or no longer.
onPauseChanged(lookAtHeld);
onPreferenceSaved(field => { if (field === 'receive_files') lookAtHeld(); });

export const cancelTransfer = id => native.cancel(id);
export const dismissTransfer = id => {
  // When sync is stopped, only this list still has it.
  change({transfers: current.transfers.filter(transfer => transfer.id !== id)});
  native.dismiss(id);
  notifee.cancelNotification(`ClipCascade_File_${id}`).catch(() => {});
};

export const openReceivedFolder = folder =>
  (!folder || folder === DOWNLOADS ? native.openDownloads() : native.openFolder(folder));

export const phoneModel = () => native?.getModelSync() ?? '';
export const deviceNameChanged = () => native?.rename();
