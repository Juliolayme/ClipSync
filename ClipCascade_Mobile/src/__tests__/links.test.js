// Links for people without an account as a person sees them: the real app on the
// stand-in phone, with the native half replaced by the states it would report.
import React from 'react';
import {Alert, AppState, DeviceEventEmitter, NativeModules, Share} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import notifee, {EventType} from '@notifee/react-native';
import {pick} from '@react-native-documents/picker';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');
const {handleDownloadNotification} = require('../DownloadNotifications');

const native = NativeModules.FileSharing;
const en = STRINGS.en;
const say = (key, params) => translate('en', key, params);
const DAY = 86400;
const HOME = 'https://clip.example.org';
const LINKS = {problem: null, local: false, used: 0, limit: 2_147_483_648, most: 1_610_612_736, links: [], inboxes: [], requests: []};
const PC = {id: 'pc-id', name: 'DESKTOP-1', kind: 'windows', folders: true};
const READY = {support: 'yes', connected: true, words: true, devices: [PC], transfers: [], held: {problem: null, devices: []}, links: LINKS};
const withLinks = links => ({...READY, links: {...LINKS, ...links}});
const LINK = {id: 'link-id', own: true, name: 'a.pdf', files: 1, bytes: 2_500_000, until: Date.now() + DAY * 1000, left: null, end: null, removing: false};
const INBOX = {id: 'inbox-id', own: true, until: Date.now() + DAY * 1000, open: true, used: 0, most: 1_000_000_000, waiting: 0, end: null, removing: false};
const ADDRESS = `${HOME}/get#1,AAAAAAAAAAAAAAAAAAAAAA,BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB`;
const UPLOAD = {
  id: 'link-id', kind: 'link', outgoing: true, device: '', name: 'a.pdf', files: 1, folders: 0, finishedFiles: 0, total: 2_500_000, moved: 1_000_000,
  speed: 0, phase: 'moving', outcome: null, way: 'held', folder: null,
};

let app;
let count = 0;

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
// What can be done with a link stands in its sheet.
const row = name => app.root.findAll(node => node.props.title === name && node.props.actions)[0];
const more = async name => { await act(async () => { row(name).props.onMore(); }); };
const report = async state => { await act(async () => { DeviceEventEmitter.emit('FILE_SHARING', JSON.stringify(state)); }); };
const notifications = () => notifee.displayNotification.mock.calls.map(([notification]) => notification);
const pressTab = async name => {
  const tab = app.root.findAll(node => node.props.accessibilityRole === 'tab' && node.props.onPress)
    .find(node => node.findAll(child => child.props.children === en[`tab.${name}`]).length > 0);
  await act(async () => { tab.props.onPress(); });
};
// The screen for sending stays behind the links, with a button of its own.
const goBack = async () => {
  const buttons = app.root.findAll(node => node.props.accessibilityLabel === en['common.back'] && typeof node.props.onPress === 'function');
  await act(async () => { buttons.at(-1).props.onPress(); });
};

const start = async () => {
  phone.write('server_url', HOME);
  phone.write('username', 'an');
  phone.write('wsIsRunning', 'true');
  phone.runId = 'run';
  const beat = setInterval(() => { if (phone.read('echo') === 'ping') phone.write('echo', 'pong'); }, 10);
  await act(async () => { app = ReactTestRenderer.create(<App />); });
  await shows(en['sync.stop']);
  clearInterval(beat);
};

beforeEach(async () => {
  phone.storage.clear();
  Object.assign(phone, {
    language: {override: 'system', language: 'en'}, secrets: {csrf_token: 'abc', hashed_password: 'key'}, clipboard: [],
    files: {'content://docs/a.pdf': new Uint8Array(2_500_000)}, links: {'link-id': ADDRESS, 'inbox-id': ADDRESS.replace('/get', '/give')},
  });
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  jest.spyOn(Share, 'share').mockImplementation(async () => ({}));
  global.fetch = jest.fn(async () => { throw new TypeError('Network request failed'); });
  AppState.currentState = 'active';
  await start();
  count += 1;
});

afterEach(async () => {
  await report({support: 'unknown'});
  await act(async () => app.unmount());
  phone.runId = null;
  AppState.currentState = undefined;
});

const openWithAFile = async state => {
  await report(state);
  await press(en['share.title']);
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.pdf'}]);
  await press(en['share.pick']);
  await shows('a.pdf');
};
const openLinks = async state => {
  await report(state);
  await press(en['share.title']);
  await press(en['links.title']);
};

test('a link is made for the chosen files, and shown when it is there', async () => {
  await openWithAFile(READY);
  await press(en['links.make']);
  await shows(en['links.anybody']);
  expect(texts()).not.toContain(en['links.local']);
  await press(en['links.hour']);
  await press('5');
  await press(en['links.makeNow']);
  expect(native.linkFiles).toHaveBeenCalledWith([{uri: 'content://docs/a.pdf', name: 'a.pdf', size: 2_500_000}], 3600, 5);
  // They belong to the upload now.
  expect(native.forget).not.toHaveBeenCalled();
  await report({...READY, transfers: [UPLOAD]});
  await shows(en['links.rowTitle']);
  await shows(en['share.heldSending']);
  await press(`${en['common.cancel']}: ${en['links.rowTitle']}`);
  expect(native.cancel).toHaveBeenCalledWith('link-id');

  await report({...withLinks({links: [LINK]}), transfers: [{...UPLOAD, moved: 2_500_000, finishedFiles: 1, outcome: 'done'}]});
  await shows(en['links.ready']);
  await press(en['links.show']);
  await shows(ADDRESS);
  expect(app.root.findAll(node => node.props.accessibilityLabel === en['links.qrLabel']).length).toBeGreaterThan(0);
  expect(texts().some(text => text.startsWith('Works until tomorrow at '))).toBe(true);
  await press(en['links.share']);
  expect(Share.share).toHaveBeenCalledWith({message: ADDRESS});
  await press(en['history.copy']);
  expect(phone.clipboard).toEqual([ADDRESS]);
  // Like whatever is copied in the app.
  expect(NativeModules.AppTools.sendClipboard).toHaveBeenCalledWith(true, 'history');
  await shows(en['history.copiedAndSent']);
});

test('without being asked: a day, and as many downloads as anybody wants', async () => {
  await openWithAFile(READY);
  await press(en['links.make']);
  await press(en['links.makeNow']);
  expect(native.linkFiles.mock.calls[0].slice(1)).toEqual([DAY, 0]);
  // The next files begin with the button again.
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.pdf'}]);
  await press(en['share.pick']);
  await shows('a.pdf');
  expect(texts()).not.toContain(en['links.anybody']);
});

test('a server that could read it does not get a copied link', async () => {
  await act(async () => app.unmount());
  phone.write('cipher_enabled', 'false');
  await start();
  await openLinks(withLinks({links: [LINK]}));
  await more('a.pdf');
  await press(en['history.copy']);
  await shows(en['history.copiedNotice']);
  expect(phone.clipboard).toEqual([ADDRESS]);
  expect(NativeModules.AppTools.sendClipboard).not.toHaveBeenCalled();
});

test('why there is no link is said beside the button', async () => {
  await openWithAFile(READY);
  for (const problem of ['server', 'off', 'links', 'plain']) {
    await report(withLinks({problem}));
    await shows(en[`links.problem.${problem}`]);
    expect(button(en['links.make']).props.disabled).toBe(true);
  }
  await report(withLinks({local: true}));
  await press(en['links.make']);
  await shows(en['links.local']);
});

test('the chosen files are still there after a look at the links', async () => {
  await openWithAFile(READY);
  await press(en['links.title']);
  await shows(en['links.none']);
  await goBack();
  await shows('a.pdf');
  expect(native.forget).not.toHaveBeenCalled();
  expect(native.linksSeen).toHaveBeenCalledTimes(1);
});

test('all links with what is left of them, also those of other devices', async () => {
  const other = {...LINK, id: 'other', own: false, name: null, files: null, bytes: 5_000_000, left: 3};
  const ended = {...LINK, id: 'ended', name: 'old.zip', end: 'usedUp'};
  await openLinks(withLinks({links: [LINK, other, ended], inboxes: [{...INBOX, used: 20_000_000}, {...INBOX, id: 'there', own: false, waiting: 2}], used: 1_000_000_000}));
  await shows('1 file, 2.5 MB');
  await shows(en['links.elsewhere']);
  await shows(en['links.ended.usedUp']);
  await shows('20.0 MB of 1.0 GB used');
  await shows(say('links.waitingElsewhere', {count: 2}));
  await shows('The server keeps 1.0 GB of your 2.1 GB.');
  // Only where the secret is, and only while it works.
  await more('a.pdf');
  expect(button(en['history.copy'])).toBeDefined();
  expect(row('a.pdf').props.onPress).toBeDefined();
  await more(en['links.elsewhere']);
  expect(button(en['history.copy'])).toBeUndefined();
  for (const name of [en['links.elsewhere'], 'old.zip']) expect(row(name).props.onPress).toBeUndefined();
  expect(row('old.zip').props.onMore).toBeUndefined();
  await press(en['history.delete']);
  expect(native.removeLink).toHaveBeenCalledWith('other');
  await report(withLinks({links: [LINK, {...other, removing: true}]}));
  await shows(en['links.removing']);

  await press(en['links.removeAll']);
  expect(native.removeAllLinks).not.toHaveBeenCalled();
  const [title, , answers] = Alert.alert.mock.calls.at(-1);
  expect(title).toBe(en['links.removeAllTitle']);
  await act(async () => answers.at(-1).onPress());
  expect(native.removeAllLinks).toHaveBeenCalledTimes(1);
});

test('a receive link with files in it is deleted only after a question', async () => {
  await openLinks(withLinks({inboxes: [{...INBOX, waiting: 1}]}));
  await more(en['links.receiveName']);
  await press(en['history.delete']);
  expect(native.removeLink).not.toHaveBeenCalled();
  expect(Alert.alert.mock.calls.at(-1)[1]).toBe(en['links.removeWaitingText']);
  await act(async () => Alert.alert.mock.calls.at(-1)[2].at(-1).onPress());
  expect(native.removeLink).toHaveBeenCalledWith('inbox-id');
});

test('a receive link is made, or the reason is said', async () => {
  await openLinks(READY);
  await press(en['links.receive']);
  await shows(en['links.receiveAnybody']);
  await shows(en['links.receiveAll'].replace('{size}', '1.6 GB'));
  await press(en['links.week']);
  native.makeReceiveLink.mockRejectedValueOnce(Object.assign(new Error('no'), {code: 'tooMany'}));
  await press(en['links.makeNow']);
  await shows(en['links.receiveProblem.tooMany']);
  expect(native.makeReceiveLink).toHaveBeenLastCalledWith(7 * DAY, 100_000_000);
  await press('1.0 GB');
  native.makeReceiveLink.mockRejectedValueOnce(Object.assign(new Error('no'), {code: 'form'}));
  await press(en['links.makeNow']);
  await shows(en['links.receiveProblem.offline']);
  await report(withLinks({inboxes: [INBOX]}));
  await press(en['links.makeNow']);
  expect(native.makeReceiveLink).toHaveBeenLastCalledWith(7 * DAY, 1_000_000_000);
  await shows(phone.links['inbox-id']);
  await goBack();
  await shows(en['links.receiveText']);
});

const request = () => ({id: `r-${count}`, from: 'Chị Hoa', name: 'Hợp đồng.pdf', files: 2, folders: 0, bytes: 3_000_000});

test('what a stranger has sent waits for a yes or a no', async () => {
  const waits = withLinks({inboxes: [{...INBOX, waiting: 1}], requests: [request()]});
  await report(READY);
  expect(button(en['links.title'])).toBeUndefined();
  await report(waits);
  await shows(say('links.waiting', {count: 1})); // On the home screen already.
  await press(en['share.title']);
  await shows(say('links.waiting', {count: 1}));
  await press(en['links.title']);
  await shows('Hợp đồng.pdf and 1 more file');
  await shows('2 files, 3.0 MB');
  await shows(say('links.requestFrom', {name: 'Chị Hoa'}));
  await shows(en['links.stranger']);
  await press(`${en['pair.accept']}: Hợp đồng.pdf and 1 more file`);
  expect(native.answerRequest).toHaveBeenCalledWith(request().id, true);
  await press(`${en['pair.decline']}: Hợp đồng.pdf and 1 more file`);
  expect(native.answerRequest).toHaveBeenLastCalledWith(request().id, false);
  const coming = {...UPLOAD, id: `in-${count}`, kind: 'inbox', outgoing: false, device: 'Chị Hoa', folder: 'downloads'};
  await report({...withLinks({inboxes: [INBOX]}), transfers: [coming]});
  await shows(say('links.fromVisitor', {name: 'Chị Hoa'}));
  expect(texts()).not.toContain(en['share.heldWhileOff']);
});

test('the notice about it comes once and leads to the links', async () => {
  AppState.currentState = 'background';
  const waits = withLinks({requests: [request()]});
  await report(waits);
  await until(() => notifications().length === 1, 'the notice');
  const [notice] = notifications();
  expect(notice.title).toBe(en['links.noticeTitle']);
  expect(notice.body).toBe(say('links.noticeText', {what: 'Hợp đồng.pdf and 1 more file', size: '3.0 MB'}));
  await report({...waits, transfers: [UPLOAD]});
  await report(withLinks({}));
  await until(() => notifee.cancelNotification.mock.calls.some(([id]) => id === notice.id), 'the notice to go');
  // It could not be saved, so it waits again. That is no news.
  await report(waits);
  await until(() => phone.read('link_requests_told')?.includes(request().id), 'it to be remembered');
  expect(notifications().filter(({id}) => id === notice.id)).toHaveLength(1);

  await pressTab('settings');
  AppState.currentState = 'active';
  await act(async () => { await handleDownloadNotification({type: EventType.PRESS, detail: {notification: notice, pressAction: {id: 'default'}}}); });
  await shows(en['links.requestTitle']);
});

test('the links are also behind the Share tab, whatever the server says about Share', async () => {
  await report(withLinks({links: [LINK]}));
  await pressTab('share');
  await until(() => button(en['links.title']), 'the way there');
  await press(en['links.title']);
  await shows('a.pdf');
  await goBack();
  await until(() => button(en['links.title']), 'the way there again');
});

test('without sync the links say why nothing is there', async () => {
  await openLinks(withLinks({links: [LINK]}));
  phone.write('wsIsRunning', 'false');
  await report({support: 'unknown'});
  await shows(en['links.problem.sync']);
  expect(texts()).not.toContain('a.pdf');
});

test('files from the Share menu wait for a link when there is no device', async () => {
  const {offerSharedFiles} = require('../FileSharing');
  await report({...READY, devices: []});
  await act(async () => { expect(await offerSharedFiles(['content://docs/a.pdf'], jest.fn())).toBe(true); });
  await shows('a.pdf');
  expect(button(en['links.make']).props.disabled).toBe(false);
  await report({...withLinks({problem: 'links'}), devices: []});
  await act(async () => { expect(await offerSharedFiles(['content://docs/a.pdf'], jest.fn())).toBe(false); });
});

test('signing out forgets what opens files from receive links', async () => {
  global.fetch = jest.fn(async () => ({ok: true, status: 200, text: async () => 'OK', json: async () => ({})}));
  await pressTab('settings');
  await press(en['signOut.action']);
  phone.runId = null; // The service has stopped by then.
  await act(async () => { await Alert.alert.mock.calls.at(-1)[2].at(-1).onPress(); });
  await until(() => native.forgetReceiveLinks.mock.calls.length === 1, 'the keys to go');
});
