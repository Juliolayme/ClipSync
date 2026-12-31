// The Share tab without its screen: one visit from the code to the end, see
// docs/v1/SHARE.md. It lives outside the screens, because two devices stay
// connected while the person looks at another tab or another app.
import {AppRegistry, AppState, DeviceEventEmitter, PermissionsAndroid, Platform} from 'react-native';
import {useSyncExternalStore} from 'react';
import notifee, {AndroidImportance} from '@notifee/react-native';
import {getDataFromAsyncStorage} from './AsyncStorageManagement';
import {getDownloadDirectory} from './DownloadDirectory';
import {forgetFiles, phoneModel} from './FileSharing';
import {t} from './I18n';
import {describeTransfer, isOver, MAX_ITEMS, noticeOf, problemWith, readScanned, readShareInfo, startProblem} from './ShareRules';
import {createPeer, endTransfer, listFolder, openSaver, openSocket, phoneCrypto, sourceOf, startTransfer, stay} from './ShareTools';
import core from './share/share-core';

const ASK_MS = 5000;
const SHOW_MS = 1000; // Progress changes much more often than anybody can read.
const SPEED_MS = 3000;
const IDLE_MS = 30 * 60000; // Nobody uses it, and it keeps the phone awake.
const NOTIFICATION = 'ClipCascade_Share_News';
const PAIRED = ['asking', 'confirming', 'linking', 'ready'];

const NOTHING = {
  support: 'unknown', // whether the server of this account offers it, see readShareInfo()
  silent: false, // it was asked again and gave no answer
  server: '', // where the current code is from
  role: null,
  session: null, // what share-core.js says about itself: {phase, room, number, other, way, ...}
  link: '',
  until: 0,
  notice: null, // above the start: {tone, key, params}
  problem: null, // while connected: {key, params, size}
  other: null, // a scanned code of another server, until the person has decided: {server, join}
  items: [], // the newest first
  waiting: null, // chosen before there was somebody: {files, text}
  mayLeave: true, // whether Android lets the app go on in the background
};
let current = NOTHING;
let own = {server: '', stunUrl: ''};
let session = null;
let crypto = null;
let visible = false; // whether the tab is on screen
let tries = {count: 0}; // how often a connection broke off before both had said yes, until the person starts anew
let nextKey = 1;
const listeners = new Set();

const change = next => {
  current = {...current, ...next};
  listeners.forEach(listener => listener());
};
const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
export const useShare = () => useSyncExternalStore(subscribe, () => current);

const phaseNow = () => current.session?.phase ?? null;
const otherName = () => current.session?.other?.name || t('pair.someone');
const inBackground = () => AppState.currentState === 'background';

/* ---- Whether the server offers it ---- */

const askInfo = async server => {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ASK_MS);
  try {
    const response = await fetch(`${server}/share-info`, {headers: {'Cache-Control': 'no-cache'}, signal: controller.signal});
    return {status: response.status, url: response.url, text: await response.text()};
  } finally {
    clearTimeout(timer);
  }
};
const askServer = async server => readShareInfo(await askInfo(server), server);

let asking = null;
// Asked again each time the app opens. Without an answer it stays as it was.
export const checkSharing = server => {
  if (server !== own.server) {
    closeSharing();
    own = {server, stunUrl: ''};
  }
  const question = askServer(server).catch(() => null).then(info => {
    if (own.server !== server) return;
    if (info) own.stunUrl = info.stunUrl;
    change({support: info?.support ?? current.support, silent: !info});
  });
  asking = question;
  return question;
};

// For content from another app, which may have opened this one a moment ago.
export const canShareByCode = async () => {
  if (current.support === 'unknown') await asking;
  return current.support === 'yes';
};

/* ---- Going on in the background ---- */

const finishers = new Set();
let isStarting = false;
let words = '';

export const isSharing = () => PAIRED.includes(phaseNow());
// Without a gap while somebody comes: in the background Android would not let it start again.
const mustStay = () => isSharing() || (['waiting', 'greeting', 'renewing'].includes(phaseNow()) && inBackground());

// As long as this task runs, Android keeps the app and React Native its timers.
AppRegistry.registerHeadlessTask('ShareSession', () => () => new Promise(resolve => {
  isStarting = false;
  finishers.add(resolve);
  keepRunning();
}));

const keepRunning = () => {
  if (!mustStay()) {
    words = '';
    finishers.forEach(finish => finish());
    finishers.clear();
    return;
  }
  const paired = isSharing();
  const title = paired ? t('pair.staying', {name: otherName()}) : t('pair.stayingAlone');
  const text = t(paired ? 'pair.stayingText' : 'pair.stayingAloneText');
  const isRunning = finishers.size > 0;
  if (isStarting || (isRunning && words === title)) return;
  words = title;
  isStarting = !isRunning;
  stay(isRunning, title, text, t('pair.leave')).then(
    () => { if (!current.mayLeave) change({mayLeave: true}); },
    () => {
      isStarting = false;
      words = '';
      if (current.mayLeave) change({mayLeave: false});
    },
  );
};

let lastUse = 0;
let idleTimer = null;
const endWhenIdle = () => {
  clearTimeout(idleTimer);
  if (!inBackground() || !session) return;
  const left = lastUse + IDLE_MS - Date.now();
  if (left <= 0 && !isBusy()) session.leave();
  else idleTimer = setTimeout(endWhenIdle, Math.max(left, 60000));
};

/* ---- News for somebody who looks at another app ---- */

let hasNews = false;
const tellPerson = async (title, body) => {
  if (!inBackground()) return;
  hasNews = true;
  try {
    const channelId = await notifee.createChannel({
      id: 'ClipCascade_Share_News', name: t('pair.channel'), importance: AndroidImportance.HIGH,
    });
    await notifee.displayNotification({
      id: NOTIFICATION, title, body,
      android: {channelId, smallIcon: 'ic_small_icon', pressAction: {id: 'default', launchActivity: 'default'}},
    });
  } catch (error) {
    console.warn('Could not show a notification about sharing', error);
  }
};

// Asked when the person is about to look at another app. Without it everything
// else works, but nobody hears that somebody has come.
export const askForNotifications = async () => {
  if (Platform.Version < 33) return;
  await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS).catch(() => {});
};

// Whether something waits for an answer or was not seen yet.
export const takeNews = () => {
  const had = hasNews;
  hasNews = false;
  if (had) notifee.cancelNotification(NOTIFICATION).catch(() => {});
  return had;
};

// After a while behind other apps the line to the server may be gone without a word.
const SLEPT_MS = 10000;
let awaySince = 0;

AppState.addEventListener('change', state => {
  if (state !== 'active') awaySince = awaySince || Date.now();
  else {
    if (current.session?.isOffline || current.session?.isBroken || (awaySince && Date.now() - awaySince >= SLEPT_MS)) session?.refresh();
    awaySince = 0;
  }
  lastUse = Date.now();
  endWhenIdle();
  keepRunning();
});
DeviceEventEmitter.addListener('SHARE_LEAVE', () => leaveSharing());
// Another network than before, or one again: whatever used the old one is of no use any more.
DeviceEventEmitter.addListener('SHARE_NETWORK', () => session?.refresh(true));

/* ---- From the code to the end ---- */

const setNotice = (tone, sentence) => change({notice: sentence && {tone, ...sentence}});

let turn = 0; // Goes up with everything that makes an earlier step count no more.

// Leaves without showing an end. Nothing it still says counts.
const drop = () => {
  const before = session;
  session = null;
  before?.leave();
  [...sent.keys()].forEach(release);
  forgetKeys();
};

const begin = async (role, join = null, {server, stunUrl} = own) => {
  turn += 1;
  const mine = turn;
  drop();
  crypto = phoneCrypto();
  change({role, server, session: null, link: '', problem: null, other: null, ...(role === 'guest' ? {notice: null} : {})});
  const name = (await getDataFromAsyncStorage('file_device_name').catch(() => null)) || phoneModel();
  if (mine !== turn) return;
  const started = new core.Session({
    role, join, tries, crypto, device: {name, kind: 'android'},
    askServer: async () => {
      const {status, text} = await askInfo(server);
      return status === 200 ? JSON.parse(text) : null;
    },
    openSocket: () => openSocket(server),
    createPeer: () => createPeer(stunUrl),
    listener: event => { if (session === started) onEvent(event); },
  });
  session = started;
  started.start();
};

// A moment later, because the goodbye still needs them.
const forgetKeys = () => {
  const gone = crypto;
  crypto = null;
  if (gone) setTimeout(gone.forget, 2000);
};

export const hostSharing = () => begin('host');
export const joinSharing = join => begin('guest', join);

// A code of another server, after the person has agreed to go there.
export const joinElsewhere = async () => {
  const {server, join} = current.other;
  turn += 1;
  const mine = turn;
  drop();
  change({other: null, notice: null, role: 'guest', session: {phase: 'connecting'}});
  const info = await askServer(server).catch(() => null);
  if (mine !== turn) return; // Cancelled meanwhile.
  if (info?.support === 'yes') {
    await begin('guest', join, {server, stunUrl: info.stunUrl});
    return;
  }
  setNotice('danger', {key: info ? 'pair.otherOff' : 'pair.unreachable', params: {server}});
  hostSharing();
};
export const refuseElsewhere = () => change({other: null});

// Answers with the kind of code it was, see readScanned().
export const takeScanned = text => {
  const {kind, server, join} = readScanned(text, own.server);
  if (kind === 'own') joinSharing(join);
  if (kind === 'other') change({other: {server, join}, notice: null});
  return kind;
};

// The tab came on screen. A code is only for as long as it stays there.
export const showSharing = () => {
  visible = true;
  if (!session && current.session === null) hostSharing();
};
export const hideSharing = () => {
  visible = false;
  if (['connecting', 'waiting', null].includes(phaseNow()) || (phaseNow() === 'ended' && !current.items.length)) reset();
};

// How often it broke off stays, or leaving the tab for a moment would be enough to begin anew.
const reset = () => {
  turn += 1;
  drop();
  change({...NOTHING, support: current.support, silent: current.silent, waiting: current.waiting, mayLeave: current.mayLeave});
  keepRunning();
};

// Signing out, or another account: nothing of this one stays.
export const closeSharing = () => {
  dropWaiting();
  reset();
  tries = {count: 0};
  own = {server: '', stunUrl: ''};
  change({support: 'unknown'});
};

export const approveSharing = () => session?.approve();
export const rejectSharing = () => {
  change({notice: null});
  session?.reject();
};
export const leaveSharing = () => {
  if (session) session.leave();
  else if (phaseNow()) hostAgain();
};

// Nobody was reached, so there is nothing to show an end for.
const hostAgain = () => {
  if (visible) hostSharing();
  else reset();
};

export const shareAgain = () => {
  if (current.session?.ending?.reason === 'tries') tries = {count: 0}; // Read, and the person wants to go on.
  change({items: [], notice: null});
  hostAgain();
};

/* ---- What share-core.js says ---- */

const onEvent = event => {
  lastUse = Date.now();
  switch (event.type) {
    case 'state': onState(event.state); break;
    case 'text':
      addItem({kind: 'text', mine: false, text: event.text});
      tellPerson(otherName(), t('pair.newText'));
      break;
    case 'seen': case 'unseen': {
      const state = event.type === 'seen' ? 'seen' : 'lost';
      changeItem(item => item.owner === session && item.id === event.id, {state});
      break;
    }
    default: onTransfer(event.transfer);
  }
};

const onState = state => {
  const before = phaseNow();
  const {phase, notice, ending, room} = state;
  if (phase === 'ended') {
    if (ending.error) console.warn('Sharing was stopped:', ending.error.message);
    forgetKeys();
    const problem = startProblem(ending, {role: current.role, other: state.other});
    if ((problem && current.role === 'guest') || (ending.reason === 'self' && state.way === null)) {
      session = null;
      change({session: null});
      if (problem) setNotice('danger', problem);
      hostAgain();
      keepRunning();
      return;
    }
  }
  const next = {session: state};
  // The same room comes again after the line to the server broke. Then nothing changes.
  if (phase === 'waiting' && (before !== 'waiting' || room.id !== current.session.room.id)) {
    next.link = core.makeLink(current.server, room.id, room.secret);
    next.until = Date.now() + room.expiresInSeconds * 1000;
    if (notice) next.notice = {tone: 'info', ...noticeOf(notice, state.tries)};
  }
  if (phase === 'ready' && before !== 'ready') next.notice = null;
  change(next);
  if (phase === 'asking' && before !== 'asking') tellPerson(t('pair.askHeading', {name: otherName()}), t('pair.askOpen'));
  if (phase === 'ready') sendWaiting();
  keepRunning();
};

/* ---- The list ---- */

const addItem = item => change({items: [{key: nextKey++, owner: session, ...item}, ...current.items].slice(0, MAX_ITEMS)});
const changeItem = (is, next) => change({items: current.items.map(item => (is(item) ? {...item, ...next} : item))});
const isBusy = () => current.items.some(({transfer}) => transfer && !isOver(transfer.status));
export const isSharingBusy = isBusy;

const sent = new Map(); // number of a transfer → its files, to give back the access to them
const speeds = new Map(); // number of a transfer → {shownAt, samples}

const release = number => {
  const files = sent.get(number);
  sent.delete(number);
  speeds.delete(number);
  if (!files) return;
  endTransfer(number, files.sources);
  forgetFiles(files.chosen);
};

const onTransfer = transfer => {
  const {t: number, direction, status} = transfer;
  const isIt = item => item.owner === session && item.transfer?.t === number;
  const known = current.items.find(isIt);
  if (!known) {
    addItem({kind: 'files', mine: direction === 'out', transfer, speed: 0, folder: null});
    if (direction === 'in') tellPerson(t('pair.saidOffer', {name: otherName(), what: describeTransfer(transfer, t)}), t('pair.offerOpen'));
    return;
  }
  const now = Date.now();
  const pace = speeds.get(number) ?? {shownAt: 0, samples: []};
  speeds.set(number, pace);
  const isSame = status === 'moving' && known.transfer.status === 'moving' && transfer.isPaused === known.transfer.isPaused &&
    transfer.isTooLarge === known.transfer.isTooLarge;
  if (isSame && now - pace.shownAt < SHOW_MS) return;
  if (transfer.isPaused) pace.samples = [];
  pace.shownAt = now;
  pace.samples.push({now, moved: transfer.moved});
  while (pace.samples.length > 2 && now - pace.samples[0].now > SPEED_MS) pace.samples.shift();
  const [first] = pace.samples;
  const speed = status === 'moving' && !transfer.isPaused && now - first.now >= 1000 ? ((transfer.moved - first.moved) * 1000) / (now - first.now) : 0;
  changeItem(isIt, {transfer, speed});
  if (isOver(status)) {
    release(number);
    sendWaiting();
  }
};

/* ---- Sending ---- */

const attempt = send => {
  try {
    send();
    change({problem: null});
    return true;
  } catch (error) {
    change({problem: problemWith(error, otherName())});
    return false;
  }
};

export const sendText = text => attempt(() => {
  const id = session.sendText(text);
  addItem({kind: 'text', mine: true, text, id, state: 'sent'});
});

const offer = (files, list, chosen) => {
  const sources = files.map(sourceOf);
  const number = session.offer(sources, list);
  startTransfer(number, sources);
  sent.set(number, {sources, chosen});
};
// files: [{uri, name, size}]
export const sendFiles = files => attempt(() => offer(files, null, files));

// Before anybody looks for a folder in vain.
export const takesFolders = () => attempt(() => { if (!session?.can('folders')) throw new core.ShareProblem('noFolders'); });
// Answers with how much could not be read, or null when there is nothing to send.
export const sendFolder = async uri => {
  const to = session;
  const {name, files, leftOut} = await listFolder(uri, core.MAX_FOLDER_FILES);
  if (!files.length) return null;
  if (session === to) attempt(() => offer(files, {name, folders: 1}, []));
  return leftOut;
};

// Something from another app for whoever connects next.
export const sendToSomeone = content => {
  dropWaiting();
  change({waiting: content});
  if (phaseNow() === 'ready') sendWaiting();
};
export const dropWaiting = () => {
  if (!current.waiting) return;
  forgetFiles(current.waiting.files ?? []);
  change({waiting: null});
};
const sendWaiting = () => {
  const {waiting} = current;
  if (!waiting || phaseNow() !== 'ready' || (waiting.files && ['offered', 'moving', 'finishing'].includes(session.sending?.status))) return;
  change({waiting: null});
  if (waiting.files) {
    if (!sendFiles(waiting.files)) forgetFiles(waiting.files);
  } else {
    sendText(waiting.text);
  }
};

/* ---- Receiving ---- */

export const acceptFiles = async number => {
  const from = session;
  const {receiving} = from;
  // Up to Android 9, saving to Downloads needs a permission.
  if (Platform.Version < 29 && !(await getDownloadDirectory())) {
    await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.WRITE_EXTERNAL_STORAGE).catch(() => {});
  }
  const isIt = item => item.owner === from && item.transfer?.t === number;
  let saver;
  try {
    saver = await openSaver(receiving.total, folder => changeItem(isIt, {folder}));
  } catch {
    from.cancel(number);
    return;
  }
  // Meanwhile the other side may have changed its mind.
  if (!from.accept(number, saver)) saver.abort();
};
export const declineFiles = number => session?.decline(number);
export const stopTransfer = number => session?.cancel(number);
