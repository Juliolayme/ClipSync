// Sending files as a person sees it: the real app on the stand-in phone, with
// the native half replaced by the states it would report.
import React from 'react';
import {Alert, AppState, DeviceEventEmitter, NativeModules, TextInput} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import notifee, {EventType} from '@notifee/react-native';
import {pick} from '@react-native-documents/picker';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');
const {handleDownloadNotification} = require('../DownloadNotifications');
const leaveTheApp = AppState.addEventListener.mock.calls.filter(([event]) => event === 'change').map(([, listener]) => listener);

const native = NativeModules.FileSharing;
const en = STRINGS.en;
const PC = {id: 'pc-id', name: 'DESKTOP-1', kind: 'windows'};
const LAPTOP = {id: 'laptop-id', name: '', kind: 'other'};
const READY = {support: 'yes', connected: true, devices: [PC], transfers: []};
const SENDING = {
  id: 'out', outgoing: true, device: 'DESKTOP-1', name: 'a.pdf', files: 2, finishedFiles: 0, total: 10_000_000, moved: 2_500_000,
  speed: 1_000_000, phase: 'moving', outcome: null, way: 'tcp', folder: null,
};
const COMING = {...SENDING, id: 'in', outgoing: false, folder: 'downloads'};

let app;
let number = 0;

const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
const until = async (condition, what) => {
  for (let i = 0; i < 100; i++) {
    if (condition()) return;
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
  }
  throw new Error(`Never happened: ${what}. On screen: ${texts().join(' | ')}`);
};
const shows = text => until(() => texts().includes(text), text);
const button = label => app.root.findAll(node =>
  node.props.accessibilityLabel === label && typeof node.props.onPress === 'function')[0]
  ?? app.root.findAll(node => node.props.label === label && typeof node.props.onPress === 'function')[0];
const press = async label => { await act(async () => { button(label).props.onPress(); }); };
const report = async state => { await act(async () => { DeviceEventEmitter.emit('FILE_SHARING', JSON.stringify(state)); }); };
const notifications = () => notifee.displayNotification.mock.calls.map(([notification]) => notification);

beforeEach(async () => {
  phone.storage.clear();
  phone.language = {override: 'system', language: 'en'};
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  phone.files = {'content://docs/a.pdf': new Uint8Array(2_500_000), 'content://docs/b.txt': new Uint8Array(10)};
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  global.fetch = jest.fn(async () => { throw new TypeError('Network request failed'); });
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  // A sync service that is already running and answers.
  phone.write('wsIsRunning', 'true');
  phone.runId = 'run';
  const beat = setInterval(() => { if (phone.read('echo') === 'ping') phone.write('echo', 'pong'); }, 10);
  await act(async () => { app = ReactTestRenderer.create(<App />); });
  await shows(en['sync.stop']);
  clearInterval(beat);
  number += 1;
});

afterEach(async () => {
  await report({support: 'unknown'});
  await act(async () => app.unmount());
  phone.runId = null;
  AppState.currentState = undefined;
});

const openWithFiles = async (uris = Object.keys(phone.files)) => {
  await report(READY);
  await press(en['share.title']);
  pick.mockResolvedValueOnce(uris.map(uri => ({uri})));
  await press(en['share.pick']);
};

test('an older server hides the feature and Settings says why', async () => {
  await report({support: 'no'});
  expect(texts()).not.toContain(en['share.homeTitle']);
  expect(button(en['share.title'])).toBeUndefined();
  await act(async () => { app.root.findAll(node => node.props.accessibilityRole === 'tab' && node.props.onPress).at(-1).props.onPress(); });
  await shows(en['settings.sharingOldServer']);
  expect(texts()).not.toContain(en['settings.receiveFiles']);
});

test('pick files, pick a device, watch, cancel', async () => {
  await openWithFiles();
  await shows('a.pdf');
  expect(pick).toHaveBeenCalledWith({mode: 'open', allowMultiSelection: true, requestLongTermAccess: true});
  await shows('2 files, 2.5 MB');
  await press('Send to DESKTOP-1 (Windows)');
  expect(native.send).toHaveBeenCalledWith(PC.id, [
    {uri: 'content://docs/a.pdf', name: 'a.pdf', size: 2_500_000}, {uri: 'content://docs/b.txt', name: 'b.txt', size: 10},
  ]);
  await report({...READY, transfers: [SENDING]});
  await shows('2.5 MB of 10.0 MB · 1.0 MB/s');
  await shows('a.pdf and 1 more file');
  const bar = app.root.findAll(node => node.props.accessibilityRole === 'progressbar')[0];
  expect(bar.props.accessibilityValue).toEqual({min: 0, max: 100, now: 25});
  await press(`${en['common.cancel']}: To DESKTOP-1`);
  expect(native.cancel).toHaveBeenCalledWith('out');

  await report({...READY, transfers: [{...SENDING, outcome: 'cancelledThere'}]});
  await shows(en['share.end.cancelledThere']);
  await press(`${en['share.hide']}: To DESKTOP-1`);
  expect(native.dismiss).toHaveBeenCalledWith('out');
  expect(texts()).not.toContain(en['share.end.cancelledThere']);
});

test('nothing can be sent before files are chosen, and unreadable ones are named', async () => {
  await report(READY);
  await press(en['share.title']);
  await shows(en['share.pickFirst']);
  expect(button('Send to DESKTOP-1 (Windows)').props.disabled).toBe(true);
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.pdf'}, {uri: 'content://docs/gone'}]);
  await press(en['share.pick']);
  await shows('1 file, 2.5 MB');
  await shows(en['share.unreadable.one']);

  // Closing the picker again changes nothing; leaving gives the access back.
  pick.mockRejectedValueOnce(Object.assign(new Error('cancelled'), {code: 'OPERATION_CANCELED'}));
  await press(en['share.pickOthers']);
  await shows('1 file, 2.5 MB');
  expect(texts()).not.toContain(en['share.pickFailed']);
  await press(en['common.back']);
  await shows(en['share.homeText']);
  expect(native.forget).toHaveBeenLastCalledWith(['content://docs/a.pdf']);
});

test('an empty list of devices says what to do, and fills by itself', async () => {
  await report({...READY, devices: []});
  await press(en['share.title']);
  await shows(en['share.aloneText']);
  await report({...READY, connected: false, devices: []});
  await shows(en['share.connecting']);
  await report({...READY, devices: [PC, LAPTOP]});
  await until(() => button('Send to DESKTOP-1 (Windows)') && button('Send to another device'), 'both devices');
});

test('what is on its way stands above everything else on both screens', async () => {
  const above = (first, second) => {
    const all = texts();
    expect(all).toContain(first);
    expect(all.indexOf(first)).toBeLessThan(all.indexOf(second));
  };
  AppState.currentState = 'active';
  const first = {...COMING, id: `first-${number}`, device: 'FIRST'};
  const second = {...COMING, id: `second-${number}`, device: 'SECOND'};
  await report({...READY, transfers: [first, second]});
  above('From SECOND', 'From FIRST');
  above('From FIRST', en['send.title']);
  await press(en['share.title']);
  await shows(en['share.pickFirst']);
  above('From FIRST', en['share.filesTitle']);
  await press(`${en['common.cancel']}: From FIRST`);
  expect(native.cancel).toHaveBeenCalledWith(first.id);

  // The end shows where the progress was, whichever ends first.
  await report({...READY, transfers: [{...first, outcome: 'lost'}, second]});
  above(en['share.end.lost'], en['share.filesTitle']);
  // Later it makes room.
  await act(async () => leaveTheApp.forEach(listener => listener('background')));
  above(en['share.deviceTitle'], 'From FIRST');
  above('From SECOND', en['share.filesTitle']);
  // What ends while nobody looks has a notification instead.
  AppState.currentState = 'background';
  await report({...READY, transfers: [{...first, outcome: 'lost'}, {...second, outcome: 'done', finishedFiles: 2}]});
  above(en['share.deviceTitle'], 'From SECOND');
  await press(`${en['share.hide']}: From SECOND`);
  above(en['share.deviceTitle'], 'From FIRST');
});

test('files from the Share menu open the screen, with the old way as a choice', async () => {
  const {offerSharedFiles} = require('../FileSharing');
  const sendAsBefore = jest.fn();
  await report(READY);
  await act(async () => { expect(await offerSharedFiles(['content://docs/b.txt'], sendAsBefore)).toBe(true); });
  await shows('b.txt');
  expect(button('Send to DESKTOP-1 (Windows)').props.disabled).toBe(false);
  await press(en['share.asBefore']);
  expect(sendAsBefore).toHaveBeenCalledTimes(1);
  await shows(en['share.homeText']);
  expect(native.send).not.toHaveBeenCalled();
});

test('incoming files show their progress and end with a way to the folder', async () => {
  const coming = {...COMING, id: `in-${number}`};
  await report({...READY, transfers: [{...coming, phase: 'connecting'}]});
  expect(notifications()).toEqual([]);
  await report({...READY, transfers: [coming]});
  await shows('From DESKTOP-1');
  await until(() => notifications().length === 1, 'a notification');
  expect(notifications()[0]).toMatchObject({title: 'From DESKTOP-1', android: {ongoing: true, progress: {max: 100, current: 25}}});
  // Not for every small step.
  await report({...READY, transfers: [{...coming, moved: 3_000_000}]});
  expect(notifications()).toHaveLength(1);

  await report({...READY, transfers: [{...coming, moved: 10_000_000, finishedFiles: 2, outcome: 'done'}]});
  await shows('2 files saved to Downloads/ClipCascade.');
  await until(() => notifications().length === 2, 'the last notification');
  const last = notifications()[1];
  expect(last.id).toBe(notifications()[0].id);
  expect(last.body).toBe(`2 files saved to Downloads/ClipCascade. ${en['files.openFolder']}`);
  expect(last.android.ongoing).toBe(false);
  await handleDownloadNotification({type: EventType.PRESS, detail: {notification: last, pressAction: last.android.pressAction}});
  expect(native.openDownloads).toHaveBeenCalledTimes(1);
  await press(en['share.openFolder']);
  expect(native.openDownloads).toHaveBeenCalledTimes(2);

  // The same state again is no news.
  await report({...READY, transfers: [{...coming, moved: 10_000_000, finishedFiles: 2, outcome: 'done'}]});
  expect(notifications()).toHaveLength(2);
});

test('saved files are not announced when that is switched off, problems are', async () => {
  phone.write('download_notifications', 'false');
  await report({...READY, transfers: [{...COMING, id: `x-${number}`, outcome: 'done', finishedFiles: 2}]});
  await until(() => notifee.cancelNotification.mock.calls.length > 0, 'the progress to go away');
  expect(notifications()).toEqual([]);
  await report({...READY, transfers: [{...COMING, id: `y-${number}`, outcome: 'noSpace'}]});
  await until(() => notifications().length === 1, 'the problem');
  expect(notifications()[0].body).toBe(en['share.end.noSpace']);
});

test('the name of the phone and receiving can be changed in Settings', async () => {
  await report(READY);
  await act(async () => { app.root.findAll(node => node.props.accessibilityRole === 'tab' && node.props.onPress).at(-1).props.onPress(); });
  await shows(en['settings.receiveFiles']);
  await shows(translate('en', 'settings.receivedFolder', {folder: 'Downloads/ClipCascade'}));
  const field = () => app.root.findAllByType(TextInput).find(node => node.props.accessibilityLabel === en['settings.deviceName']);
  expect(field().props.placeholder).toBe('Pixel 5');
  await act(async () => field().props.onChangeText('  Máy của Lan '));
  await act(async () => { field().props.onEndEditing(); });
  await until(() => native.rename.mock.calls.length > 0, 'the new name');
  expect(phone.read('file_device_name')).toBe('Máy của Lan');

  const toggle = app.root.findAll(node => node.props.accessibilityRole === 'switch' && node.props.accessibilityLabel === en['settings.receiveFiles'])[0];
  expect(toggle.props.accessibilityState.checked).toBe(true);
  await act(async () => { toggle.props.onPress(); });
  await until(() => phone.read('receive_files') === 'false', 'the switch to be saved');
});
