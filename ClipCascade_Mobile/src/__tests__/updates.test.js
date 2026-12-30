/**
 * Whether a newer version is out: what may come back, when the app asks, and
 * what people see and say. The page is the stand-in from jest/version-page.js.
 *
 * @format
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import * as ReactNative from 'react-native';
import ReactTestRenderer, {act} from 'react-test-renderer';

const {AccessibilityInfo, AppState, Linking} = ReactNative;
const phone = require('../jest/phone');
const page = require('../jest/version-page');
const {STRINGS, translate} = require('../Strings');

const [en, vi] = [STRINGS.en, STRINGS.vi];
const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;
let now;
let versions; // what APP_VERSION says
let notifee;

// The app after a start: a runtime of its own, with what the phone has kept.
const started = () => {
  let updates;
  jest.isolateModules(() => {
    jest.doMock('../AppVersion', () => ({APP_VERSION: versions}));
    // The same phone for every start.
    jest.doMock('react-native', () => ReactNative);
    jest.doMock('../jest/phone', () => phone);
    updates = require('../UpdateChecker');
    notifee = require('@notifee/react-native').default;
  });
  updates.seen = [];
  return updates;
};
const watch = updates => {
  const stop = updates.subscribeToUpdates(state => updates.seen.push(state));
  return stop;
};
const last = updates => updates.seen.at(-1);

beforeEach(() => {
  now = 1800000000000;
  versions = '3.12.0';
  phone.storage.clear();
  phone.language = {override: 'system', language: 'en'};
  page.reset();
  AppState.currentState = 'active';
  jest.clearAllMocks();
  jest.spyOn(Date, 'now').mockImplementation(() => now);
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(AccessibilityInfo, 'getRecommendedTimeoutMillis').mockImplementation(async () => 5000);
  jest.spyOn(Linking, 'openURL').mockImplementation(async () => {});
});
afterEach(() => jest.restoreAllMocks());

test('every shared case', async () => {
  const vectors = JSON.parse(fs.readFileSync(
    [path.join(__dirname, '../../../docs/v1/update_vectors.json'), process.env.UPDATE_VECTORS].find(file => file && fs.existsSync(file)), 'utf8'));
  versions = vectors.current;
  expect(vectors.cases.length).toBeGreaterThan(25);
  for (const one of vectors.cases) {
    const updates = started();
    watch(updates);
    page.answer = {body: one.body.replace('KEY', 'android')};
    await updates.checkNow();
    const {result, newer, version, notes} = last(updates);
    const shown = language => notes[language] ?? Object.values(notes)[0];
    expect([one.what, result, newer, version, shown('vi'), shown('en')]).toEqual(one.latest === null
      ? [one.what, 'failed', false, '', undefined, undefined]
      : [one.what, one.newer ? 'new' : 'latest', one.newer, one.latest, one.vi, one.en]);
  }
});

test('the question goes to this project and says nothing about the person', async () => {
  page.says('3.13.0');
  await started().checkForUpdates();
  expect(page.asked).toEqual([{
    method: 'GET', url: 'https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json',
    body: undefined, headers: [], cookies: false,
  }]);
});

test('an answer from elsewhere, an error or a too large one counts as none', async () => {
  const body = JSON.stringify({android: '9.0.0'});
  const spaces = ' '.repeat(16 * 1024);
  for (const answer of [
    {body, url: 'https://example.org/version.json'}, {body, url: page.ADDRESS.replace('https', 'http')}, {body, url: undefined, status: 200, url2: 1},
    {body, status: 404}, {body, status: 500}, {body, status: 206},
    {body, headers: {'content-length': '65537'}}, {parts: [body, spaces, spaces, spaces, spaces]}, {parts: Array(1000).fill(spaces)},
  ]) {
    const updates = started();
    watch(updates);
    page.answer = answer.url2 ? {body, url: null} : answer;
    await updates.checkNow();
    expect(last(updates)).toMatchObject({result: 'failed', newer: false, offered: false});
  }
  expect(page.aborted).toBeGreaterThan(5);
  expect(page.parts).toBeLessThan(20); // Of more than a thousand.
  const updates = started();
  watch(updates);
  page.answer = {parts: [body, spaces, spaces, spaces], headers: {'content-length': '49172'}};
  await updates.checkNow();
  expect(last(updates).result).toBe('new');
});

test('an answer that never ends is given up after ten seconds', async () => {
  jest.useFakeTimers();
  try {
    const updates = started();
    watch(updates);
    page.answer = {body: '{}', wait: new Promise(() => {})};
    const checking = updates.checkNow();
    await jest.advanceTimersByTimeAsync(9000);
    expect(last(updates).result).toBe('checking');
    await jest.advanceTimersByTimeAsync(1500);
    await checking;
    expect(last(updates).result).toBe('failed');
    expect(page.aborted).toBe(1);
  } finally {
    jest.useRealTimers();
  }
});

test('a very long note is cut by whole signs', () => {
  const {cleanNote} = started();
  expect(cleanNote('đ'.repeat(300))).toBe('đ'.repeat(300));
  expect(cleanNote('đ'.repeat(301))).toBe(`${'đ'.repeat(299)}…`);
  expect(cleanNote('😀'.repeat(50000))).toBe(`${'😀'.repeat(299)}…`);
});

test('asks once after the start, once a day, and an hour after a failure', async () => {
  const updates = started();
  page.says('3.12.0');
  for (let i = 0; i < 100; i++) { // The sync service calls every second.
    await updates.checkForUpdates();
    now += 1000;
  }
  expect(page.asked.length).toBe(1);
  now += DAY - 200000;
  await updates.checkForUpdates();
  expect(page.asked.length).toBe(1);
  page.answer = null;
  now += 200000;
  await updates.checkForUpdates();
  expect(page.asked.length).toBe(2);
  now += HOUR - 1000;
  await updates.checkForUpdates();
  expect(page.asked.length).toBe(2);
  now += 60000;
  await updates.checkForUpdates();
  expect(page.asked.length).toBe(3);
  now -= 30 * DAY; // The clock was wrong, and was put right.
  await updates.checkForUpdates();
  expect(page.asked.length).toBe(4);
});

test('turned off, nothing is asked, except by hand', async () => {
  phone.write('update_notifications', 'false');
  page.says('3.13.0');
  const updates = started();
  watch(updates);
  await updates.checkForUpdates();
  now += 2 * DAY;
  await updates.checkForUpdates();
  expect(page.asked).toEqual([]);
  await updates.checkNow();
  expect(last(updates)).toMatchObject({result: 'new', newer: true, offered: false});
  AppState.currentState = 'background';
  now += 60000;
  await updates.checkForUpdates();
  expect(notifee.displayNotification).not.toHaveBeenCalled();
  AppState.currentState = 'active';
  await updates.setUpdatesWanted(true);
  expect(last(updates).offered).toBe(true);
  await updates.setUpdatesWanted(false);
  expect(last(updates).offered).toBe(false);
  expect(notifee.cancelNotification).toHaveBeenCalledWith('ClipCascade_Update');
});

test('two questions at once are one', async () => {
  const updates = started();
  page.says('3.13.0');
  await Promise.all([updates.checkForUpdates(), updates.checkNow(), updates.checkNow()]);
  expect(page.asked.length).toBe(1);
});

test('in the background a quiet notification, once for each version', async () => {
  AppState.currentState = 'background';
  page.says('3.13.0');
  await started().checkForUpdates();
  expect(notifee.displayNotification).toHaveBeenCalledTimes(1);
  expect(notifee.displayNotification.mock.calls[0][0]).toMatchObject({title: 'ClipCascade 3.13.0 is out', body: en['update.notification']});
  expect(notifee.createChannel.mock.calls[0][0].importance).toBe(2);
  now += 3 * DAY;
  await started().checkForUpdates();
  expect(notifee.displayNotification).not.toHaveBeenCalledTimes(2);
  page.says('3.14.0');
  now += DAY;
  const updates = started();
  await updates.checkForUpdates();
  expect(notifee.displayNotification.mock.calls.at(-1)[0].title).toBe('ClipCascade 3.14.0 is out');
});

test('not told while notifications are off, then told', async () => {
  AppState.currentState = 'background';
  page.says('3.13.0');
  const updates = started();
  notifee.getNotificationSettings.mockResolvedValueOnce({authorizationStatus: 0});
  await updates.checkForUpdates();
  expect(notifee.displayNotification).not.toHaveBeenCalled();
  now += 60000;
  await updates.checkForUpdates();
  expect(notifee.displayNotification).toHaveBeenCalledTimes(1);
  expect(page.asked.length).toBe(1);
});

test('"later" is a day later, also after a restart', async () => {
  page.says('3.13.0');
  const first = started();
  watch(first);
  await first.checkForUpdates();
  expect(last(first).offered).toBe(true);
  await first.remindLater();
  expect(last(first).offered).toBe(false);
  now += DAY - 60000;
  const second = started();
  watch(second);
  await second.checkForUpdates();
  expect(last(second)).toMatchObject({result: 'new', offered: false});
  AppState.currentState = 'background';
  now += 120000;
  await second.checkForUpdates();
  expect(last(second).offered).toBe(true);
  expect(notifee.displayNotification).toHaveBeenCalledTimes(1);
});

test('a skipped version stays silent, also after a restart, until the next one', async () => {
  page.says('3.13.0');
  const first = started();
  watch(first);
  await first.checkForUpdates();
  await first.skipUpdate();
  now += 90 * DAY;
  const second = started();
  watch(second);
  await second.checkForUpdates();
  expect(last(second)).toMatchObject({newer: true, offered: false});
  page.says('3.13.1');
  const third = started();
  watch(third);
  await third.checkForUpdates();
  expect(last(third).offered).toBe(true);
});

test('what was kept can say anything', async () => {
  for (const saved of ['x', 5, [], {version: '3.13.0', state: 7}, {version: '3.13.0', state: 'later'}, {version: '3.13.0', state: 'later', until: 1e300}]) {
    phone.write('update_choice', saved);
    page.says('3.13.0');
    const updates = started();
    watch(updates);
    await updates.checkForUpdates();
    expect(last(updates).offered).toBe(true);
  }
  phone.storage.set('update_choice', '{');
  const updates = started();
  watch(updates);
  await updates.checkForUpdates();
  expect(last(updates).offered).toBe(true);
});

test('a failure keeps what was found', async () => {
  page.says('3.13.0');
  const updates = started();
  watch(updates);
  await updates.checkNow();
  page.answer = null;
  await updates.checkNow();
  expect(last(updates)).toMatchObject({result: 'failed', newer: true, version: '3.13.0', offered: true});
});

describe('on the screens', () => {
  let app;
  const texts = () => app.root.findAll(node => typeof node.type === 'string')
    .flatMap(node => node.children.filter(child => typeof child === 'string'));
  const settle = () => act(async () => { for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve)); });
  const press = async label => {
    const button = app.root.findAll(node => node.props.accessibilityRole === 'button' && typeof node.type === 'string'
      && node.findAll(child => child.children?.includes?.(label)).length);
    if (!button.length) throw new Error(`No button ${label}: ${texts().join(' | ')}`);
    await act(async () => button[0].props.onClick({nativeEvent: {}, persist() {}, stopPropagation() {}}));
    await settle();
  };
  const open = async language => {
    phone.language = {override: language, language};
    phone.write('server_url', 'http://192.168.1.10:8080');
    phone.write('username', 'an');
    phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
    global.fetch = jest.fn(async () => { throw new TypeError('Network request failed'); });
    const App = require('../App').default;
    await act(async () => { app = ReactTestRenderer.create(<App />); });
    for (let i = 0; i < 100 && !texts().includes(STRINGS[language]['tab.settings']); i++) await settle();
    await settle();
  };
  const tab = async (language, name) => {
    const node = app.root.findAll(one => one.props.accessibilityRole === 'tab' && typeof one.type === 'string'
      && one.findAll(child => child.children?.includes?.(STRINGS[language][`tab.${name}`])).length)[0];
    await act(async () => node.props.onClick({nativeEvent: {}, persist() {}, stopPropagation() {}}));
    await settle();
  };
  afterEach(() => act(async () => app.unmount()));

  // One runtime for the app, so each language has a version of its own.
  test.each([['en', '99.0.0'], ['vi', '99.1.0']])('the first tab and the settings (%s)', async (language, version) => {
    page.says(version, {notes: {vi: 'Gửi cả thư mục.', en: 'Send whole folders.'}});
    await open(language);
    const say = (key, values) => translate(language, key, values);
    if (!texts().includes(say('update.title', {version}))) {
      await tab(language, 'settings');
      await press(say('update.check'));
      expect(texts()).toContain(say('update.title', {version}));
      await tab(language, 'home');
    }
    expect(texts()).toEqual(expect.arrayContaining([
      say('update.title', {version}), language === 'vi' ? 'Gửi cả thư mục.' : 'Send whole folders.', say('update.later'), say('update.skip')]));
    await press(say('update.open'));
    expect(Linking.openURL).toHaveBeenLastCalledWith('https://github.com/Juliolayme/ClipSync/releases/latest');
    Linking.openURL.mockRejectedValueOnce(new Error('no browser'));
    await press(say('update.open'));
    expect(texts()).toContain(say('update.openFailed'));
    await press(say('update.skip'));
    expect(texts()).not.toContain(say('update.title', {version}));
    expect(phone.read('update_choice')).toMatchObject({version, state: 'skipped'});

    await tab(language, 'settings');
    expect(texts()).toEqual(expect.arrayContaining([say('settings.notifyUpdates'), say('settings.notifyUpdatesHelp'), say('update.title', {version})]));
    page.answer = null;
    await press(say('update.check'));
    expect(texts()).toContain(say('update.title', {version}));
    page.says('1.0.0');
    await press(say('update.check'));
    expect(texts()).toContain(say('update.latest'));
    page.answer = null;
    await press(say('update.check'));
    expect(texts()).toContain(say('update.failed'));
  });
});

test('no address of the original project leads to versions or downloads', () => {
  const root = path.join(__dirname, '..');
  const files = ['.', 'screens', 'components', 'share'].flatMap(folder => fs.readdirSync(path.join(root, folder))
    .filter(name => name.endsWith('.js')).map(name => path.join(root, folder, name)));
  for (const file of files) {
    const text = fs.readFileSync(file, 'utf8');
    expect([file, /Sathvik-Rao\/ClipCascade\/(?:main\/version|releases|blob)/.test(text)]).toEqual([file, false]);
  }
  expect(vi['update.title']).toContain('{version}');
});
