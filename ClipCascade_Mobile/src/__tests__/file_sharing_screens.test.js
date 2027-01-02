// Sending files as a person sees it: the real app on the stand-in phone, with
// the native half replaced by the states it would report.
import React from 'react';
import {Alert, AppState, DeviceEventEmitter, NativeModules, TextInput} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import notifee, {EventType} from '@notifee/react-native';
import {pick, pickDirectory} from '@react-native-documents/picker';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');
const {handleDownloadNotification} = require('../DownloadNotifications');
const leaveTheApp = AppState.addEventListener.mock.calls.filter(([event]) => event === 'change').map(([, listener]) => listener);

const native = NativeModules.FileSharing;
const en = STRINGS.en;
const PC = {id: 'pc-id', name: 'DESKTOP-1', kind: 'windows', folders: true};
const LAPTOP = {id: 'laptop-id', name: '', kind: 'other'};
const READY = {support: 'yes', connected: true, words: true, devices: [PC], transfers: []};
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

test('the first tab leads to the devices, also when another page of the settings was left open', async () => {
  const pressTab = async name => {
    const tab = app.root.findAll(node => node.props.accessibilityRole === 'tab' && node.props.onPress)
      .find(node => node.findAll(child => child.props.children === en[`tab.${name}`]).length > 0);
    await act(async () => { tab.props.onPress(); });
  };
  await report(READY);
  await pressTab('settings');
  await press(en['licences.title']);
  await shows(en['licences.intro']);
  await pressTab('home');
  await press(`${en['home.allDevices']}: ${en['devices.title']}`);
  await shows(en['devices.intro']);
  expect(texts()).not.toContain(en['licences.intro']);
});

test('whoever was signed out finds one button in full colour, to sign in again', async () => {
  const inColour = () => app.root.findAll(node => node.type === 'ClipPane' && node.props.kind === 'accent')
    .flatMap(pane => pane.findAll(node => typeof node.type === 'string').flatMap(node => node.children.filter(child => typeof child === 'string')));
  await report(READY);
  expect(inColour()).toContain(en['send.action']);
  phone.write('wsStatusMessage', '❌ discovery failed (401)');
  phone.write('wsConnected', 'false');
  await shows(en['sync.signInAgain']);
  expect(inColour()).toEqual([en['sync.signInAgain']]);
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

const PHOTOS = 'content://docs/tree/photos';
const pickAFolder = async (label = en['share.pickFolder']) => {
  pickDirectory.mockResolvedValueOnce({uri: PHOTOS, bookmarkStatus: 'success'});
  await press(label);
};

test('pick a folder, watch it being counted, send it', async () => {
  let counted;
  phone.folders = {[PHOTOS]: {name: 'Ảnh Đà Lạt', size: 50_000_000, files: 1234, leftOut: 2}};
  await report(READY);
  await press(en['share.title']);
  native.countFolder.mockImplementationOnce(uri => new Promise(resolve => {
    counted = () => resolve(JSON.stringify({uri, ...phone.folders[uri]}));
  }));
  await pickAFolder();
  await shows(en['share.counting']);
  await act(async () => { DeviceEventEmitter.emit('FOLDER_COUNT', 800); });
  await shows('800 files so far…');
  expect(button(en['share.pick']).props.disabled).toBe(true);
  await act(async () => counted());
  await shows('Ảnh Đà Lạt');
  await shows('1234 files, 50.0 MB');
  await shows('2 items in this folder cannot be read and are left out.');
  // The ways that cannot take a folder are not offered.
  expect(button(en['pair.toSomeone'])).toBeUndefined();
  await press('Send to DESKTOP-1 (Windows)');
  expect(native.sendFolder).toHaveBeenCalledWith(PC.id, PHOTOS);
  expect(native.forget).not.toHaveBeenCalledWith([PHOTOS]);
  await shows(en['share.pickFirst']);
  const going = {...SENDING, name: 'Ảnh Đà Lạt', folders: 1, files: 1234, finishedFiles: 100};
  await report({...READY, transfers: [going]});
  await shows('100 / 1234 files · 2.5 MB of 10.0 MB · 1.0 MB/s');
  await shows('Ảnh Đà Lạt');
});

test('counting can be stopped, and what is wrong with a folder is said', async () => {
  await report(READY);
  await press(en['share.title']);
  let stopped;
  native.countFolder.mockImplementationOnce(() => new Promise((_, reject) => {
    stopped = () => reject(Object.assign(new Error('stopped'), {code: 'STOPPED'}));
  }));
  await pickAFolder();
  await shows(en['share.counting']);
  await press(en['common.cancel']);
  expect(native.stopCounting).toHaveBeenCalled();
  await act(async () => stopped());
  await shows(en['share.filesText']);
  expect(native.forget).toHaveBeenLastCalledWith([PHOTOS]);

  for (const [folder, sentence] of [
    [Object.assign(new Error(), {code: 'TOO_MANY'}), 'share.folderTooMany'], [Object.assign(new Error(), {code: 'UNREADABLE'}), 'share.folderFailed'],
    [{name: 'x', size: 0, files: 0, leftOut: 0}, 'share.folderEmpty'],
  ]) {
    phone.folders = {[PHOTOS]: folder};
    await pickAFolder();
    await shows(en[sentence]);
    expect(button('Send to DESKTOP-1 (Windows)').props.disabled).toBe(true);
  }
  // Files take the place of a folder, and give the access back.
  phone.folders = {[PHOTOS]: {name: 'x', size: 10, files: 1, leftOut: 0}};
  await pickAFolder();
  await shows('1 file, 1 KB');
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.pdf'}]);
  await press(en['share.pick']);
  await shows('a.pdf');
  expect(native.forget).toHaveBeenLastCalledWith([PHOTOS]);
});

test('a folder for a device or a server that is too old is explained', async () => {
  const old = {...LAPTOP, name: 'OLD', folders: false};
  phone.folders = {[PHOTOS]: {name: 'x', size: 10, files: 2, leftOut: 0}};
  await report({...READY, devices: [PC, old]});
  await press(en['share.title']);
  await pickAFolder();
  await shows(translate('en', 'share.folderNeedsDevice', {device: 'OLD'}));
  expect(button('Send to OLD').props.disabled).toBe(true);
  expect(button('Send to DESKTOP-1 (Windows)').props.disabled).toBe(false);
  await report({...READY, words: false, devices: [{...PC, folders: false}]});
  await shows(en['share.folderNeedsServer']);
  expect(button('Send to DESKTOP-1 (Windows)').props.disabled).toBe(true);
});

test('without a network it stays on top, says so in both directions, and goes on', async () => {
  AppState.currentState = 'active';
  const out = {...SENDING, id: `out-${number}`};
  const coming = {...COMING, id: `in-${number}`, device: 'LAPTOP'};
  await report({...READY, transfers: [out, coming]});
  await until(() => notifications().length === 1, 'only what comes has a notification');
  const waits = {phase: 'paused', secondsLeft: 540, speed: 0};
  await report({...READY, connected: false, devices: [], transfers: [{...out, ...waits}, {...coming, ...waits}]});
  expect(texts().filter(text => text === en['share.phase.paused'])).toHaveLength(2);
  await shows('It waits for up to 9 more minutes and keeps what has arrived.');
  expect(app.root.findAll(node => typeof node.type === 'string' && node.props.accessibilityRole === 'progressbar')).toHaveLength(2);
  // At once, although the last notification is less than a second old.
  await until(() => notifications().length === 3, 'both to say it');
  for (const notification of notifications().slice(1)) {
    expect(notification.body).toBe(`${en['share.phase.paused']}. It waits for up to 9 more minutes and keeps what has arrived.`);
    expect(notification.android.ongoing).toBe(true);
  }
  await press(en['share.title']);
  await shows(en['share.phase.paused']);
  await press(`${en['common.cancel']}: From LAPTOP`);
  expect(native.cancel).toHaveBeenCalledWith(coming.id);
  await report({...READY, transfers: [out, {...coming, outcome: 'cancelled'}]});
  await until(() => notifications().at(-1).body === '2.5 MB of 10.0 MB · 1.0 MB/s', 'the notification to go on');
  await report({...READY, transfers: [{...out, outcome: 'notBack'}, {...coming, outcome: 'cancelled'}]});
  await shows(en['share.end.notBack']);
  await until(() => notifee.cancelNotification.mock.calls.some(([id]) => id.endsWith(out.id)), 'it to go away, the screen shows it');
});

test('a received folder opens itself', async () => {
  const done = {...COMING, name: 'Ảnh', folders: 1, files: 3, finishedFiles: 3, outcome: 'done'};
  await report({...READY, transfers: [{...done, id: `f-${number}`, folder: 'downloads/Ảnh (1)'}]});
  await shows('3 files saved to Downloads/ClipCascade/Ảnh (1).');
  await press(en['share.openFolder']);
  expect(native.openFolder).toHaveBeenLastCalledWith('downloads/Ảnh (1)');
  const inside = 'content://com.android.externalstorage.documents/tree/primary%3APhim/document/primary%3APhim%2F%E1%BA%A2nh';
  await report({...READY, transfers: [{...done, id: `g-${number}`, folder: inside}]});
  await shows('3 files saved to Phone storage/Phim/Ảnh.');
  await press(en['share.openFolder']);
  expect(native.openFolder).toHaveBeenLastCalledWith(inside);
  // Chosen in the list of downloads, which knows its folders by path or by number.
  const downloads = 'content://com.android.providers.downloads.documents/tree/';
  await report({...READY, transfers: [
    {...done, id: `h-${number}`, folder: `${downloads}raw%3A%2Fstorage%2Femulated%2F0%2FDownload%2FPhim`}, {...done, id: `i-${number}`, folder: `${downloads}msd%3A31`},
  ]});
  await shows('3 files saved to Phone storage/Download/Phim.');
  await shows(`3 files saved to ${en['settings.folderChosen']}.`);
  expect(native.openDownloads).not.toHaveBeenCalled();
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
  above('From FIRST', en['send.action']);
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

/* Devices that are off, docs/v1/HELD.md */

const OFF = {id: 'off-id', name: 'Máy của Lan', kind: 'android', held: true};
const held = (devices, problem = null) => ({...READY, devices: [], held: {problem, devices}});

test('files wait on the server for a device that is off', async () => {
  phone.folders = {[PHOTOS]: {name: 'Ảnh', size: 10, files: 2, leftOut: 0}};
  await report({...held([OFF]), devices: [PC]});
  await press(en['share.title']);
  expect(native.lookAtHeld).toHaveBeenCalled();
  await shows(en['share.offTitle']);
  await shows(translate('en', 'share.offText', {device: 'Máy của Lan'}));
  const all = texts();
  expect(all.indexOf('Send to DESKTOP-1 (Windows)')).toBeLessThan(all.indexOf(en['share.offTitle']));
  expect(button('Send to Máy của Lan (Android)').props.disabled).toBe(true);
  pick.mockResolvedValueOnce([{uri: 'content://docs/b.txt'}]);
  await press(en['share.pick']);
  await shows('b.txt');
  await press('Send to Máy của Lan (Android)');
  expect(native.hold).toHaveBeenCalledWith(OFF.id, [{uri: 'content://docs/b.txt', name: 'b.txt', size: 10}]);
  expect(native.send).not.toHaveBeenCalled();
  await pickAFolder();
  await shows('Ảnh');
  await press('Send to Máy của Lan (Android)');
  expect(native.holdFolder).toHaveBeenCalledWith(OFF.id, PHOTOS);
  expect(native.forget).not.toHaveBeenCalledWith([PHOTOS]);
});

test('nobody is here, but somebody who is off can get something', async () => {
  await report(held([OFF]));
  await press(en['share.title']);
  await shows(en['share.pickFirst']);
  expect(texts()).not.toContain(en['share.aloneTitle']);
  // With nobody who can, both are said.
  await report(held([{...OFF, held: false}, {...OFF, id: 'other', name: '', kind: 'computer', held: false}]));
  await shows(translate('en', 'share.offNeedsUpdate', {device: 'Máy của Lan'}));
  // As on the page with the devices.
  await shows(translate('en', 'share.offNeedsUpdate', {device: en['devices.unnamed.computer']}));
  expect(button(`Send to ${en['devices.unnamed.computer']}`).props.disabled).toBe(true);
  expect(button('Send to Máy của Lan (Android)').props.disabled).toBe(true);
  await report(held([{...OFF, held: false}]));
  await shows(en['share.aloneTitle']);
  expect(texts()).toContain(en['share.offTitle']);
});

test('old logins of the same machine show only when somebody asks for them', async () => {
  const used = Date.now() - 1000;
  const old = {...OFF, id: 'old-id', old: true, lastUsedAt: new Date(2020, 0, 31, 9, 5).getTime()};
  const count = label => texts().filter(text => text === label).length;
  await report(held([{...OFF, old: false, lastUsedAt: used}, old]));
  await press(en['share.title']);
  await shows('Send to Máy của Lan (Android)');
  expect(count('Send to Máy của Lan (Android)')).toBe(1);
  await press('Show everything that is off (2)');
  expect(count('Send to Máy của Lan (Android)')).toBe(2);
  await shows('Last used on 31/01/2020 at 09:05');
  expect(texts()).not.toContain('Show everything that is off (2)');
});

test('with nothing but old logins nobody is here', async () => {
  const {offerSharedFiles} = require('../FileSharing');
  await report(held([{...OFF, old: true}]));
  await act(async () => { expect(await offerSharedFiles(['content://docs/b.txt'], jest.fn())).toBe(false); });
  await press(en['share.title']);
  await shows(en['share.aloneTitle']);
  await press('Show everything that is off (1)');
  await shows('Send to Máy của Lan (Android)');
});

test('the server is asked only while somebody looks at the screen', async () => {
  await report(held([OFF]));
  AppState.addEventListener.mockClear();
  await press(en['share.title']);
  await shows(en['share.offTitle']);
  const [, look] = AppState.addEventListener.mock.calls.filter(([event]) => event === 'change').pop();
  native.lookAtHeld.mockClear();
  AppState.currentState = 'background';
  look('background');
  expect(native.lookAtHeld).not.toHaveBeenCalled();
  AppState.currentState = 'active';
  look('active');
  expect(native.lookAtHeld).toHaveBeenCalledTimes(1);
});

test('why nothing can wait on the server is said, and only then', async () => {
  await openWithFiles();
  for (const problem of ['server', 'off', 'encryption']) {
    await report(held([OFF], problem));
    await shows(en[`share.offProblem.${problem}`]);
    expect(button('Send to Máy của Lan (Android)').props.disabled).toBe(true);
    expect(texts()).not.toContain(translate('en', 'share.offText', {device: 'Máy của Lan'}));
    await report(held([], problem));
    await shows(en[`share.offProblem.${problem}`]);
    await report({...held([], problem), devices: [PC]});
    expect(texts()).not.toContain(en['share.offTitle']);
  }
  await report({...READY, devices: [], held: null});
  await shows(en['share.aloneTitle']);
  expect(texts()).not.toContain(en['share.offTitle']);
});

const WAITS = {
  ...SENDING, device: 'Máy của Lan', way: 'held', phase: 'held', hoursLeft: 24, moved: 10_000_000, speed: 0, used: 0, limit: 2_147_483_648,
};

test('what the server keeps is shown until it is over, and can be taken back', async () => {
  AppState.currentState = 'active';
  const waits = {...WAITS, id: `held-${number}`, since: 1};
  await report({...held([OFF]), transfers: [{...waits, phase: 'moving'}]});
  await shows(en['share.heldSending']);
  await report({...held([OFF]), transfers: [{...waits, since: 2}, {...COMING, id: `in-${number}`, since: 1}]});
  await shows('Waiting for Máy của Lan to come on. 24 h left.');
  // The newer one on top, whoever does the work.
  expect(texts().indexOf('To Máy của Lan')).toBeLessThan(texts().indexOf('From DESKTOP-1'));
  expect(texts()).not.toContain(en['share.heldSending']);
  await press(`${en['share.heldCancel']}: To Máy của Lan`);
  expect(native.cancel).toHaveBeenCalledWith(waits.id);
  await report({...held([OFF]), transfers: [{...waits, phase: 'cancelling'}]});
  await shows(en['share.phase.cancelling']);
  expect(button(`${en['share.heldCancel']}: To Máy của Lan`)).toBeUndefined();
  expect(button(`${en['common.cancel']}: To Máy của Lan`)).toBeUndefined();
  await report({...held([OFF]), transfers: [{...waits, outcome: 'heldFull', used: 2_000_000_000}]});
  await shows(translate('en', 'share.end.heldFull', {used: '2.0 GB', limit: '2.1 GB'}));
  expect(notifications().filter(({id}) => id.endsWith(waits.id))).toEqual([]);
});

test('somebody who has left the app hears what became of it', async () => {
  AppState.currentState = 'background';
  const waits = {...WAITS, id: `held-${number}`};
  await report({...held([OFF]), transfers: [{...waits, phase: 'paused', secondsLeft: 540}]});
  await until(() => notifications().length === 1, 'the word that it waits');
  // Once all of it is on the server there is nothing to watch.
  await report({...held([OFF]), transfers: [waits]});
  await until(() => notifee.cancelNotification.mock.calls.length === 1, 'the notification to go');
  await report({...held([OFF]), transfers: [{...waits, outcome: 'done', finishedFiles: 2}]});
  await until(() => notifications().length === 2, 'the end');
  expect(notifications()[1].body).toBe('Máy của Lan has received it.');
});

test('what was sent while this phone was off says so', async () => {
  const coming = {...COMING, id: `held-${number}`, way: 'held'};
  await report({...held([]), transfers: [coming]});
  await shows(en['share.heldWhileOff']);
  await until(() => notifications().length === 1, 'the progress');
  expect(notifications()[0].body).toBe('2.5 MB of 10.0 MB · 1.0 MB/s');
  await report({...held([]), transfers: [{...coming, phase: 'blocked'}]});
  await shows(en['share.phase.blocked']);
  await until(() => notifee.cancelNotification.mock.calls.length === 1, 'the progress to go');
  await report({...held([]), transfers: [{...coming, outcome: 'heldNoSpace'}]});
  await until(() => notifications().length === 2, 'the problem');
  // Later there is room, and it is not over after all.
  await report({...held([]), transfers: [coming]});
  await until(() => notifications().length === 3, 'the progress again');
  await report({...held([]), transfers: [{...coming, outcome: 'done', finishedFiles: 2}]});
  await until(() => notifications().length === 4, 'the end');
  expect(notifications()[3].body)
    .toBe(`${en['share.heldWhileOff']}. 2 files saved to Downloads/ClipCascade. ${en['files.openFolder']}`);
  expect(texts()).toContain(en['share.heldWhileOff']);
});

test('the server is asked again when files may come', async () => {
  const {saveDevicePreference} = require('../DevicePreferences');
  native.lookAtHeld.mockClear();
  await act(async () => { DeviceEventEmitter.emit('SYNC_PAUSE'); });
  expect(native.lookAtHeld).toHaveBeenCalledTimes(1);
  await act(async () => { await saveDevicePreference('receive_files', 'true'); });
  expect(native.lookAtHeld).toHaveBeenCalledTimes(2);
  await act(async () => { await saveDevicePreference('send_clipboard', 'true'); });
  expect(native.lookAtHeld).toHaveBeenCalledTimes(2);
});

test('files from the Share menu also wait for somebody who is off', async () => {
  const {offerSharedFiles} = require('../FileSharing');
  await report({...READY, devices: [], held: null});
  // The app was opened by the share itself, and the server has not answered yet.
  let offered;
  await act(async () => { offered = offerSharedFiles(['content://docs/b.txt'], jest.fn()); });
  await report(held([OFF]));
  await act(async () => { expect(await offered).toBe(true); });
  await shows('b.txt');
  expect(button('Send to Máy của Lan (Android)').props.disabled).toBe(false);
  // Nobody can get them this way, so they go the usual one.
  await report(held([OFF], 'off'));
  await act(async () => { expect(await offerSharedFiles(['content://docs/b.txt'], jest.fn())).toBe(false); });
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
