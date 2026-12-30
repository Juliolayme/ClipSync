// Whether a newer version is out (docs/v1/NEXT3.md, section 5). The question
// carries nothing about the person. Nothing is downloaded or installed here:
// people get a page to open.
import {AppState, Linking} from 'react-native';
import notifee, {AndroidImportance} from '@notifee/react-native';
import {getDataFromAsyncStorage, setDataInAsyncStorage} from './AsyncStorageManagement';
import {APP_VERSION} from './AppVersion';
import {t} from './I18n';

// This project's own versions and downloads. Never the original project's:
// its app is signed with another key and cannot replace this one.
const VERSION_URL = 'https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json';
const RELEASE_URL = 'https://github.com/Juliolayme/ClipSync/releases/latest';

export const UPDATE_NOTIFICATION_ID = 'ClipCascade_Update';
export const DAY = 24 * 60 * 60 * 1000;
export const RETRY = 60 * 60 * 1000;
const TIME_LIMIT = 10000;
const MAX_ANSWER = 64 * 1024;
const MAX_NOTE = 300;
const LOOK_AGAIN = 30000; // The sync service calls every second.

const BLANKS = /[\u0000-\u0020\u007f-\u00a0\u2028\u2029]+/g;
// Signs nobody sees that can turn the text around or hide a part of it.
const HIDDEN = /[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]/g;

export const parseVersion = value => {
  if (typeof value !== 'string' || !/^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$/.test(value.trim())) {
    throw new Error('no usable version');
  }
  return value.trim().split('.').map(Number);
};

export const isNewerVersion = (latest, current) => {
  const [remote, installed] = [parseVersion(latest), parseVersion(current)];
  const different = remote.findIndex((number, index) => number !== installed[index]);
  return different >= 0 && remote[different] > installed[different];
};

export const cleanNote = value => {
  if (typeof value !== 'string') return '';
  // By whole signs, and without halves of them.
  const signs = Array.from(value.slice(0, 20 * MAX_NOTE).replace(BLANKS, ' ').replace(HIDDEN, ''))
    .filter(sign => !(sign.length === 1 && sign >= '\ud800' && sign <= '\udfff'));
  const text = signs.join('').trim();
  const kept = Array.from(text);
  return kept.length <= MAX_NOTE ? text : `${kept.slice(0, MAX_NOTE - 1).join('').trimEnd()}…`;
};

// {version, notes} from the text of version.json. No other field is looked at.
export const readAnswer = text => {
  const content = JSON.parse(text);
  if (content === null || typeof content !== 'object' || Array.isArray(content)) throw new Error('no object');
  parseVersion(content.android);
  const notes = {};
  for (const language of ['vi', 'en']) {
    const note = cleanNote(content.notes?.[language]);
    if (note) notes[language] = note;
  }
  return {version: content.android.trim(), notes};
};

// Not fetch(): it hands over an answer only once all of it is in memory, so it
// could not hang up on one that is too large.
const ask = () => new Promise((resolve, reject) => {
  const request = new XMLHttpRequest();
  let timer = null;
  const stop = reason => {
    clearTimeout(timer);
    reject(new Error(reason));
    request.abort();
  };
  timer = setTimeout(() => stop('took too long'), TIME_LIMIT);
  request.onreadystatechange = () => {
    if (request.readyState !== 2) return; // The first lines are here.
    if (request.status !== 200) stop(`HTTP ${request.status}`);
    else if (Number(request.getResponseHeader('content-length')) > MAX_ANSWER) stop('too large');
  };
  request.onprogress = () => {
    // Android follows a redirect by itself. What comes from elsewhere does not count.
    // React Native fills in the address only after it has reported the first lines.
    if (request.responseURL !== VERSION_URL) stop('came from another address');
    // The event's own count does not grow on Android, so the text is measured.
    else if (request.responseText.length > MAX_ANSWER) stop('too large');
  };
  request.onerror = () => stop('no answer');
  request.onload = () => {
    clearTimeout(timer);
    if (request.status !== 200 || request.responseURL !== VERSION_URL || request.responseText.length > MAX_ANSWER) {
      reject(new Error('not usable'));
    } else {
      resolve(request.responseText);
    }
  };
  request.open('GET', VERSION_URL);
  request.withCredentials = false; // No cookies.
  request.timeout = TIME_LIMIT;
  request.send();
});

// One checker for each JavaScript runtime, shared by the screens and the sync service.
// result: null, 'checking', 'new', 'latest' or 'failed', for the last question.
// newer and version stay from the last good answer. offered: to be shown on the first tab.
const NOTHING = {result: null, newer: false, version: '', notes: {}, offered: false};
let state = NOTHING;
let choice = null; // What the person said about a version: {version, state, until}
let wanted = true;
let loading = null;
let nextCheckAt = 0;
let nextLookAt = 0;
let inFlight = null;
let telling = false;
let focused = true;
const listeners = new Set();

export const subscribeToUpdates = listener => {
  listeners.add(listener);
  listener(state);
  return () => listeners.delete(listener);
};

const load = () => {
  loading = loading || Promise.all([getDataFromAsyncStorage('update_choice'), getDataFromAsyncStorage('update_notifications')])
    .then(([saved, notifications]) => {
      choice = saved;
      wanted = notifications !== 'false';
    })
    .catch(() => {}); // Something unreadable counts as nothing.
  return loading;
};

const chosen = () => (choice && choice.version === state.version ? choice : {});

const isOffered = () => {
  if (!state.newer || !wanted) return false;
  const {state: said, until} = chosen();
  const left = Number(until) - Date.now();
  return said !== 'skipped' && !(said === 'later' && left > 0 && left <= DAY);
};

const publish = changes => {
  const next = {...state, ...changes};
  const same = Object.keys(next).every(key => next[key] === state[key]);
  state = next;
  const offered = isOffered();
  if (same && offered === state.offered) return;
  state = {...state, offered};
  listeners.forEach(listener => listener(state));
};

const choose = async (said, until = 0) => {
  choice = {version: state.version, state: said, until};
  publish({});
  await setDataInAsyncStorage('update_choice', choice).catch(() => {}); // At least until the app ends.
};

const endNotice = () => notifee.cancelNotification(UPDATE_NOTIFICATION_ID).catch(() => {});

export const remindLater = async () => {
  await choose('later', Date.now() + DAY);
  await endNotice();
};

export const skipUpdate = async () => {
  await choose('skipped');
  await endNotice();
};

export const openDownloadPage = () => Linking.openURL(RELEASE_URL);

// Once for each version, and again a day after "later". While the app is on
// screen its first tab says it; otherwise a notification does.
export const presentUpdate = async () => {
  await load();
  publish({}); // "Later" may be over.
  if (!state.offered || chosen().state === 'told' || telling) return;
  telling = true;
  try {
    if (!(listeners.size && AppState.currentState === 'active' && focused)) {
      // Not told while notifications are off.
      if ((await notifee.getNotificationSettings()).authorizationStatus < 1) return;
      const channelId = await notifee.createChannel({
        id: 'clipcascade_updates', name: t('update.channel'), importance: AndroidImportance.LOW,
      });
      if ((await notifee.getChannel(channelId))?.blocked) return;
      if (!state.offered) return; // Turned off or skipped meanwhile.
      await notifee.displayNotification({
        id: UPDATE_NOTIFICATION_ID,
        title: t('update.title', {version: state.version}),
        body: t('update.notification'),
        android: {channelId, smallIcon: 'ic_small_icon', pressAction: {id: 'default'}},
      });
    }
    await choose('told');
  } catch (error) {
    console.warn('Could not tell about a new version:', error);
  } finally {
    telling = false;
  }
};

export const setUpdateFocused = value => {
  focused = value;
};

const check = () => {
  inFlight = inFlight || (async () => {
    await load();
    publish({result: 'checking'});
    try {
      const {version, notes} = readAnswer(await ask());
      const newer = isNewerVersion(version, APP_VERSION);
      nextCheckAt = Date.now() + DAY;
      publish({result: newer ? 'new' : 'latest', newer, version, notes});
    } catch (error) {
      // The last good answer stays. What a stranger sent does not go into the log.
      nextCheckAt = Date.now() + RETRY;
      publish({result: 'failed'});
    }
    await presentUpdate();
  })().finally(() => { inFlight = null; });
  return inFlight;
};

// Once after the start and once a day. Not at all when it is turned off.
export const checkForUpdates = async () => {
  if (inFlight) return;
  const now = Date.now();
  if (nextLookAt - now > 0 && nextLookAt - now <= LOOK_AGAIN) return;
  nextLookAt = now + LOOK_AGAIN;
  await load();
  const left = nextCheckAt - now;
  // Also when the clock was put back.
  if (wanted && !(left > 0 && left <= DAY)) await check();
  else await presentUpdate();
};

// The person asks, also with the setting off.
export const checkNow = () => check();

export const setUpdatesWanted = async value => {
  await load();
  wanted = value;
  nextLookAt = 0;
  publish({});
  if (value) await checkForUpdates();
  else await endNotice();
};
