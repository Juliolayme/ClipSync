// The Share tab as a person sees it: the real app and the real protocol on the
// stand-in phone, with somebody else in a browser on the other side.
import React from 'react';
import {Alert, AppRegistry, AppState, DeviceEventEmitter, Linking, Share, TextInput} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import notifee from '@notifee/react-native';
import {pick, pickDirectory} from '@react-native-documents/picker';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const ShareServer = require('../jest/share-server');
const {Wire} = ShareServer;
// Registered while the app loads.
const register = jest.spyOn(AppRegistry, 'registerHeadlessTask');
const App = require('../App').default;
const task = register.mock.calls.find(([name]) => name === 'ShareSession')[1];
const {STRINGS, translate} = require('../Strings');
const core = require('../share/share-core');
const listeners = () => AppState.addEventListener.mock.calls.filter(([event]) => event === 'change').map(([, listener]) => listener);
const lasting = listeners(); // of the parts that are not screens

const en = STRINGS.en;
const say = (key, params) => translate('en', key, params);
const HOME = 'https://clip.example.com';
let app;
let server;
let info;

const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
// A line that broke at the wrong moment is made anew after about ten seconds, not after four.
const until = async (condition, what) => {
  for (let i = 0; i < 1500; i++) {
    if (condition()) return;
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)); });
  }
  throw new Error(`Never happened: ${what}. On screen: ${texts().join(' | ')}`);
};
const shows = text => until(() => texts().includes(text), text);
const button = label => app.root.findAll(node => node.props.accessibilityLabel === label && typeof node.props.onPress === 'function')[0]
  ?? app.root.findAll(node => node.props.label === label && typeof node.props.onPress === 'function')[0];
const press = async label => {
  await until(() => button(label), `the button ${label}`);
  await act(async () => { button(label).props.onPress(); });
};
const pressTab = async name => {
  await until(() => texts().includes(en[`tab.${name}`]), `the tab ${name}`);
  const tab = app.root.findAll(node => node.props.accessibilityRole === 'tab' && typeof node.props.onPress === 'function' &&
    node.findAll(child => child.children?.includes?.(en[`tab.${name}`])).length)[0];
  await act(async () => { tab.props.onPress(); });
};
const type = async (label, text) => {
  const box = app.root.findAllByType(TextInput).find(node => node.props.accessibilityLabel === label);
  await act(async () => { box.props.onChangeText(text); });
};
const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 720)); }); // The buttons wait for a moment.
const appState = async state => {
  await act(async () => {
    AppState.currentState = state;
    [...lasting, ...listeners()].forEach(listener => listener(state));
  });
};

beforeEach(async () => {
  phone.storage.clear();
  Object.assign(phone, {secrets: {csrf_token: 'abc'}, files: {}, folders: {}, saved: {}, parts: 0, full: false, held: {}, wire: null, staying: null, pendingShare: null, clipboard: []});
  jest.clearAllMocks();
  AppState.currentState = 'active';
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  jest.spyOn(Share, 'share').mockImplementation(async () => ({}));
  jest.spyOn(Linking, 'openURL').mockImplementation(async () => {});
  server = new ShareServer();
  global.WebSocket = server.WebSocket;
  info = {[HOME]: '{"version":1,"enabled":true,"stunUrl":""}'};
  global.fetch = jest.fn(async url => {
    const where = Object.keys(info).find(address => url === `${address}/share-info`);
    if (where) {
      if (typeof info[where] !== 'string') return info[where];
      return {ok: true, status: 200, url, text: async () => info[where]};
    }
    if (url === `${HOME}/validate-session`) return {ok: true, status: 200, text: async () => 'OK'};
    throw new TypeError('Network request failed');
  });
  phone.write('server_url', HOME);
  phone.write('username', 'an');
  phone.write('file_device_name', 'Lan phone');
  await act(async () => { app = ReactTestRenderer.create(<App />); });
  await shows(en['sync.start']);
});

afterEach(async () => {
  await act(async () => require('../ShareSession').closeSharing());
  await act(async () => { await task()({}); }); // Android starts it a moment after it was asked to.
  await act(async () => app.unmount());
  // Nothing of a file stays in memory.
  await new Promise(resolve => setTimeout(resolve, 2100));
  expect(phone.held).toEqual({});
});

const myCode = async () => {
  await pressTab('share');
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a code');
  return texts().find(text => /^\d{3} \d{3}$/.test(text)).replace(' ', '');
};
const meet = async () => {
  const other = server.somebody('guest', {code: await myCode()});
  await shows(say('pair.askHeading', {name: 'Chrome, Windows'}));
  await until(() => other.state.phase === 'confirming', 'the number on the other side');
  return other;
};
const connect = async () => {
  const other = await meet();
  await settle();
  await press(en['pair.agree']);
  await shows(en['pair.awaitGuestHeading']);
  await act(async () => { other.session.approve(); });
  await until(() => other.state.phase === 'ready', 'the connection');
  await shows(en['pair.wayRelay']);
  return other;
};
const statusThere = (other, status) => until(() => other.transfers.at(-1)?.status === status, `the transfer ${status} there`);

const openAgain = async answer => {
  await act(async () => app.unmount());
  await act(async () => require('../ShareSession').closeSharing());
  info[HOME] = answer;
  await act(async () => { app = ReactTestRenderer.create(<App />); });
  await shows(en['sync.start']);
};

// Trial 3.12.0: Share was off on the server, the tab was missing, and it looked
// as if the app had no Share.
test('a server with Share switched off: the tab is there, says why and what to do, and goes on once it is on', async () => {
  await openAgain('{"version":1,"enabled":false,"stunUrl":""}');
  await pressTab('share');
  await shows(en['shareOff.offTitle']);
  const all = texts().join(' ');
  for (const needed of ['start-server.bat', 'May chu', 'CC_SHARE_ENABLED=true']) expect(all).toContain(needed);
  expect(server.sockets).toHaveLength(0);
  await press(en['shareOff.check']);
  await shows(en['shareOff.offTitle']);
  info[HOME] = '{"version":1,"enabled":true,"stunUrl":""}';
  await press(en['shareOff.check']);
  await shows(en['pair.sendLink']);
});

test('an older server and one that does not answer are not called switched off', async () => {
  await openAgain({ok: false, status: 404, url: `${HOME}/share-info`, text: async () => '{}'});
  await pressTab('share');
  await shows(en['shareOff.olderTitle']);
  expect(texts()).toContain(en['shareOff.olderHome']);
  await openAgain({ok: false, status: 502, url: `${HOME}/share-info`, text: async () => '<html>'});
  await pressTab('share');
  await shows(en['shareOff.silentTitle']);
  expect(server.sockets).toHaveLength(0);
});

test('while the server has not answered nothing is claimed', async () => {
  let answer;
  const slow = new Promise(resolve => { answer = resolve; });
  await openAgain({ok: true, status: 200, url: `${HOME}/share-info`, text: () => slow});
  const claims = () => texts().filter(text => Object.keys(en).some(key => key.startsWith('shareOff.') && key !== 'shareOff.asking' && en[key] === text));
  await pressTab('share');
  expect(claims()).toEqual([]);
  expect(texts()).not.toContain(en['shareOff.asking']); // Not at once, or it would only flash.
  await shows(en['shareOff.asking']);
  expect(claims()).toEqual([]);
  await act(async () => answer('{"version":1,"enabled":true,"stunUrl":""}'));
  await shows(en['pair.sendLink']);
});

test('the link has what a scanner needs, and leaving the tab gives the code up', async () => {
  const code = await myCode();
  expect(server.sockets[0].url).toBe('wss://clip.example.com/sharing');
  await press(en['pair.sendLink']);
  const [{message}] = Share.share.mock.calls[0];
  const link = core.readLink(message);
  expect(link.server).toBe(HOME);
  expect(link.id).toBe(server.rooms[0].id);
  const picture = app.root.findAll(node => node.props.accessibilityLabel === en['pair.qrLabel'])[0];
  expect(picture.props.text ?? message).toBe(message);
  await pressTab('home');
  await until(() => server.rooms.length === 0, 'the end of the code');
  expect(await myCode()).not.toBe(code);
});

test('both see the same number, and a no brings a new code', async () => {
  const other = await meet();
  expect(texts()).toContain(other.state.number);
  expect(phone.staying).toBe(say('pair.staying', {name: 'Chrome, Windows'}));
  // Too fast to have been meant.
  await press(en['pair.refuse']);
  expect(other.state.phase).toBe('confirming');
  await settle();
  await press(en['pair.refuse']);
  await until(() => other.state.phase === 'ended', 'the end there');
  expect(other.state.ending.reason).toBe('rejected');
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a new code');
});

test('a line that breaks while the number is compared in another app changes nothing', async () => {
  const other = await meet();
  const {number} = other.state;
  await appState('background');
  const mine = server.sockets.find(({url}) => url !== 'other');
  await act(async () => { mine.drop(); });
  await until(() => other.state.isAway, 'the other side to hear');
  await shows(en['pair.numberOffline']);
  await appState('active');
  await until(() => !texts().includes(en['pair.numberOffline']) && !other.state.isAway, 'both to go on');
  expect(texts()).toContain(number);
  const theirs = server.sockets.find(({url}) => url === 'other');
  await act(async () => { theirs.drop(); });
  await shows(en['pair.numberAway']);
  await until(() => !texts().includes(en['pair.numberAway']), 'the other one to be back');
  await settle();
  await press(en['pair.agree']);
  await act(async () => { other.session.approve(); });
  await until(() => other.state.phase === 'ready', 'the connection');
  expect(other.state.number).toBe(number);
  expect(other.state.tries).toBe(0);
});

test('leaving the tab does not begin the count anew, only the person does', async () => {
  for (const [tries, notice] of [[1, 'one'], [2, 'other']]) {
    const other = await meet();
    await act(async () => { other.session.leave(); });
    await shows(say(`pair.noticeTries.${notice}`, {count: tries}));
    await pressTab('home');
    await until(() => server.rooms.length === 0, 'the end of the code');
  }
  const other = await meet();
  await act(async () => { other.session.leave(); });
  await shows(en['pair.end.triesHeading']);
  await pressTab('home');
  await pressTab('share');
  await shows(en['pair.end.triesHeading']);
  expect(server.rooms).toHaveLength(0);
  await press(en['pair.newCode']);
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a new code');
});

test('when no line opens the reason comes from the server', async () => {
  server.refuses = true;
  info[HOME] = '{"version":1,"enabled":true,"stunUrl":"","refuses":"often","minutes":2}';
  await pressTab('share');
  await shows(say('pair.tooManyJoins.other', {count: 2}));
});

test('texts and links go both ways, and nothing opens by itself', async () => {
  const other = await connect();
  await act(async () => { other.session.sendText('https://example.org/a'); });
  await shows('https://example.org/a');
  expect(Linking.openURL).not.toHaveBeenCalled();
  await press(say('pair.open', {host: 'example.org'}));
  expect(Linking.openURL).toHaveBeenCalledWith('https://example.org/a');
  await act(async () => { other.session.sendText('see https://example.org/b'); });
  await shows('see https://example.org/b');
  expect(texts().filter(text => text.startsWith('Open '))).toHaveLength(1);
  await type(en['pair.textLabel'], 'Hello');
  await press(en['pair.textSend']);
  await until(() => other.texts.includes('Hello'), 'the text there');
  await shows(`${en['pair.mine']} · ${en['pair.textSeen']}`);
});

const bothWays = async other => {
  const content = Buffer.from(Array.from({length: 150_000}, (_, index) => index % 251));
  const read = async (offset, length) => Uint8Array.from(content.subarray(offset, offset + length));
  await act(async () => { other.session.offer([{name: 'a.bin', size: content.length, type: '', read}]); });
  await shows(en['pair.offerIn']);
  await settle();
  await press(en['pair.accept']);
  await statusThere(other, 'done');
  expect(phone.saved['a.bin'].equals(content)).toBe(true);
  phone.files = {'content://docs/b.bin': new Uint8Array(content)};
  pick.mockResolvedValueOnce([{uri: 'content://docs/b.bin'}]);
  await press(en['pair.pick']);
  await statusThere(other, 'offered');
  await act(async () => { other.session.accept(other.transfers.at(-1).t, other.sink()); });
  await until(() => other.saved.length === 1, 'the file there');
  expect(other.saved[0].equals(content)).toBe(true);
};

test('the phone calls and goes the direct way', async () => {
  const wire = phone.wire = new Wire(phone);
  const code = await myCode();
  const other = server.somebody('guest', {code}, wire);
  await shows(say('pair.askHeading', {name: 'Chrome, Windows'}));
  await settle();
  await press(en['pair.agree']);
  await act(async () => { other.session.approve(); });
  await shows(en['pair.wayDirect']);
  expect(wire.madeByPhone).toBe(true);
  expect(wire.heard).toEqual({candidate: 'candidate:1', sdpMid: '0', sdpMLineIndex: 0});
  await bothWays(other);
  await act(async () => { other.session.leave(); });
  await shows(en['pair.end.leftHeading']);
});

test('the phone is called and goes the direct way', async () => {
  const wire = phone.wire = new Wire(phone);
  await myCode();
  const other = server.somebody('host', undefined, wire);
  await until(() => other.state.phase === 'waiting', 'a code there');
  await press(en['pair.tabEnter']);
  await type(en['pair.enterLabel'], other.state.room.code);
  await press(en['pair.connect']);
  await until(() => other.state.phase === 'asking', 'the question there');
  await act(async () => { other.session.approve(); });
  await shows(en['pair.checkHeading']);
  await settle();
  // Until this phone has said yes as well, the other one learns nothing about its network.
  expect(wire.madeByPhone).toBeUndefined();
  expect(other.state.phase).toBe('asking');
  await press(en['pair.yes']);
  await shows(en['pair.wayDirect']);
  expect(wire.madeByPhone).toBeUndefined();
  await bothWays(other);
});

test('files come only after a yes and are saved', async () => {
  const other = await connect();
  const content = Buffer.alloc(150_000, 7);
  const file = {name: '../a:b.txt', size: content.length, type: '', read: async (offset, length) => Uint8Array.from(content.subarray(offset, offset + length))};
  await act(async () => { other.session.offer([file]); });
  await shows(en['pair.offerIn']);
  await settle();
  expect(phone.saved).toEqual({});
  await press(en['pair.decline']);
  await statusThere(other, 'declined');
  await act(async () => { other.session.offer([file, {...file, name: 'c.txt', size: 0}]); });
  await shows(en['pair.offerIn']);
  await settle();
  await press(en['pair.accept']);
  await statusThere(other, 'done');
  expect(other.transfers.at(-1).kept).toBe(true);
  await shows(say('pair.doneIn', {folder: en['share.downloads']}));
  expect(Object.keys(phone.saved)).toEqual(['a_b.txt', 'c.txt']);
  expect(phone.saved['a_b.txt'].equals(content)).toBe(true);
  expect(phone.parts).toBe(0);
});

test('stopping and a full phone leave no part of a file', async () => {
  const other = await connect();
  let go;
  const slow = {name: 'a.bin', size: 5_000_000, type: '', read: (offset, length) => (offset === 0 ? Promise.resolve(new Uint8Array(length)) : new Promise(resolve => { go = () => resolve(new Uint8Array(length)); }))};
  await act(async () => { other.session.offer([slow]); });
  await shows(en['pair.offerIn']);
  await settle();
  await press(en['pair.accept']);
  await until(() => phone.parts === 1 && go, 'the first part');
  await press(`${en['pair.stop']}: a.bin`);
  await statusThere(other, 'cancelled');
  await shows(en['pair.stoppedMe']);
  await until(() => phone.parts === 0, 'the part to be gone');
  expect(phone.saved).toEqual({});
  phone.full = true;
  await act(async () => { other.session.offer([slow]); });
  await shows(en['pair.offerIn']);
  await settle();
  await press(en['pair.accept']);
  await shows(en['pair.failedSpaceMe']);
  await statusThere(other, 'failed');
  expect(other.transfers.at(-1).reason).toBe('space');
});

test('picked files go out, and the access to them is given back', async () => {
  const other = await connect();
  phone.files = {'content://docs/a.pdf': new Uint8Array(200_000).fill(3)};
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.pdf'}]);
  await press(en['pair.pick']);
  await statusThere(other, 'offered');
  await shows(en['pair.offerOut']);
  await act(async () => { other.session.accept(other.transfers.at(-1).t, other.sink()); });
  await shows(en['pair.doneOutReceived']); // That browser is not sure whether its download was saved.
  expect(other.saved[0].equals(Buffer.alloc(200_000, 3))).toBe(true);
  const {NativeModules} = require('react-native');
  expect(NativeModules.FileSharing.forget).toHaveBeenCalledWith(['content://docs/a.pdf']);
  expect(NativeModules.ShareTools.closeFile).toHaveBeenCalledTimes(1);
});

test('the digits of somebody else lead to them, wrong ones back to the start', async () => {
  await myCode();
  await press(en['pair.tabEnter']);
  await type(en['pair.enterLabel'], '12 34');
  await press(en['pair.connect']);
  await shows(en['pair.enterWrong']);
  await type(en['pair.enterLabel'], '999 999');
  await press(en['pair.connect']);
  await shows(en['pair.noRoom']);
  const other = server.somebody('host');
  await until(() => other.state.phase === 'waiting', 'a code there');
  await press(en['pair.tabEnter']);
  await type(en['pair.enterLabel'], other.state.room.code);
  await press(en['pair.connect']);
  await shows(en['pair.checkHeading']);
  await until(() => other.state.phase === 'asking', 'the question there');
  expect(texts()).toContain(other.state.number);
  await settle();
  await press(en['pair.no']);
  await shows(en['pair.end.unverifiedHeading']);
  await press(en['pair.again']);
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a new code');
  await until(() => other.state.phase === 'waiting', 'a new code there');
  await press(en['pair.tabEnter']);
  await type(en['pair.enterLabel'], other.state.room.code);
  await press(en['pair.connect']);
  await until(() => other.state.phase === 'asking', 'the question there');
  await settle();
  await press(en['pair.yes']);
  await shows(en['pair.awaitHostHeading']);
  await act(async () => { other.session.reject(); });
  await shows(en['pair.end.rejectedHeading']);
  await press(en['pair.again']);
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a new code');
});

test('a code of another server is only used after a yes', async () => {
  await myCode();
  const elsewhere = 'http://192.168.1.5:8080';
  const {takeScanned} = require('../ShareSession');
  const other = server.somebody('host');
  await until(() => other.state.phase === 'waiting', 'a code there');
  const link = core.makeLink(elsewhere, other.state.room.id, other.state.room.secret);
  const asked = () => fetch.mock.calls.filter(([url]) => url.startsWith(elsewhere)).length;
  await act(async () => { expect(takeScanned(link)).toBe('other'); });
  await shows(say('pair.otherText', {server: elsewhere}));
  expect(asked()).toBe(0);
  await press(en['common.cancel']);
  await shows(en['pair.sendLink']);
  expect(asked()).toBe(0);
  await act(async () => { takeScanned(link); });
  await press(en['pair.otherConnect']);
  await shows(en['pair.unreachable']);
  info[elsewhere] = '{"version":1,"enabled":true,"stunUrl":""}';
  await act(async () => { takeScanned(link); });
  await press(en['pair.otherConnect']);
  await shows(en['pair.compareHeading']);
  expect(server.sockets.at(-1).url).toBe('ws://192.168.1.5:8080/sharing');
  await until(() => other.state.phase === 'asking', 'the question there');
  await act(async () => { other.session.approve(); });
  await shows(en['pair.wayRelay']);
});

test('in the background the app keeps running, tells what comes, and stops at the end', async () => {
  const other = await connect();
  const done = jest.fn();
  task()({}).then(done);
  await appState('background');
  await act(async () => { other.session.sendText('Are you there?'); });
  await until(() => notifee.displayNotification.mock.calls.some(([{body}]) => body === en['pair.newText']), 'a notification');
  // Not the message itself: a locked phone shows it to everybody.
  expect(JSON.stringify(notifee.displayNotification.mock.calls)).not.toContain('Are you there?');
  await pressTab('home');
  await appState('active');
  await shows('Are you there?');
  expect(done).not.toHaveBeenCalled();
  await act(async () => { DeviceEventEmitter.emit('SHARE_LEAVE'); });
  await shows(en['pair.end.selfHeading']);
  await until(() => done.mock.calls.length, 'the end of the task');
  await until(() => other.state.phase === 'ended', 'the end there');
  expect(other.state.ending.reason).toBe('left');
});

test('a code that waits behind another app keeps the app running until somebody has come and gone', async () => {
  await myCode();
  const {NativeModules} = require('react-native');
  expect(phone.staying).toBe(null);
  await appState('background');
  expect(phone.staying).toBe(en['pair.stayingAlone']);
  const done = jest.fn();
  task()({}).then(done);
  const other = server.somebody('guest', {code: server.rooms[0].code});
  await until(() => phone.staying === say('pair.staying', {name: 'Chrome, Windows'}), 'the name in the notification');
  await until(() => notifee.displayNotification.mock.calls.some(([{title}]) => title === say('pair.askHeading', {name: 'Chrome, Windows'})), 'the question');
  await act(async () => { other.session.leave(); });
  await until(() => phone.staying === en['pair.stayingAlone'], 'a new code');
  expect(NativeModules.ShareTools.stay.mock.calls.map(([isRunning]) => isRunning)).toEqual([false, true, true]);
  expect(done).not.toHaveBeenCalled();
  await appState('active');
  await until(() => done.mock.calls.length, 'the end of the task');
});

test('a code keeps working when the line to the server breaks behind another app', async () => {
  const code = await myCode();
  await press(en['pair.sendLink']);
  const link = core.readLink(Share.share.mock.calls[0][0].message);
  await appState('background');
  await act(async () => { server.sockets[0].drop(); });
  await shows(en['pair.reconnecting']);
  expect(texts()).toContain(`${code.slice(0, 3)} ${code.slice(3)}`);
  const other = server.somebody('guest', {id: link.id, secret: link.secret});
  await until(() => other.state.isAway, 'the other side to wait');
  await appState('active');
  await shows(say('pair.askHeading', {name: 'Chrome, Windows'}));
  await until(() => other.state.phase === 'confirming', 'the number there');
  expect(texts()).toContain(other.state.number);
  expect(other.state.asks).toBe(false);
});

test('somebody whose Share page is not open is waited for', async () => {
  await myCode();
  const other = server.somebody('host');
  await until(() => other.state.phase === 'waiting', 'a code there');
  const {id, secret} = other.state.room;
  server.lose(server.sockets.at(-1));
  const {takeScanned} = require('../ShareSession');
  await act(async () => { expect(takeScanned(core.makeLink(HOME, id, secret))).toBe('own'); });
  await shows(en['pair.awayHeading']);
  await act(async () => { server.sockets.at(-1).tell({type: 'NO_ROOM', away: true}); });
  await shows(en['pair.away']);
});

test('after three devices that begin and stop, only a tap makes a new code', async () => {
  for (const said of [say('pair.noticeTries', {count: 1}), say('pair.noticeTries', {count: 2}), en['pair.end.triesHeading']]) {
    const other = await meet();
    await act(async () => { other.session.leave(); });
    await shows(said);
  }
  const before = server.sockets.length;
  await settle();
  expect(server.sockets).toHaveLength(before);
  await press(en['pair.newCode']);
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a new code');
});

test('when nothing more goes through the server today, the sentence says so', async () => {
  Object.assign(server, {relayLimit: 0, usedUp: 'day'});
  const other = await meet();
  await settle();
  await press(en['pair.agree']);
  await act(async () => { other.session.approve(); });
  await shows(en['pair.end.dayBody']);
  expect(texts()).toContain(en['pair.end.noRouteHeading']);
});

test('when Android does not allow it, the screen says to keep the app open', async () => {
  const {NativeModules} = require('react-native');
  NativeModules.ShareTools.stay.mockRejectedValue(new Error('NOT_ALLOWED'));
  await connect();
  await shows(en['pair.mustStay']);
  NativeModules.ShareTools.stay.mockResolvedValue(undefined);
});

test('something from another app waits for whoever comes', async () => {
  phone.pendingShare = {type: 'text', content: 'Look at this', origin: 'share', mayAsk: true};
  await act(async () => { DeviceEventEmitter.emit('SHARE_AVAILABLE'); });
  await shows('Look at this');
  expect(texts()).not.toContain(en['pair.toAll']);
  await press(en['pair.toSomeone']);
  await shows(en['pair.waitingTitle']);
  const other = await connect();
  await until(() => other.texts.includes('Look at this'), 'the text there');
  expect(texts()).not.toContain(en['pair.waitingTitle']);
});

/* ---- The network drops ---- */

const mineNow = () => server.rooms[0].host;
const large = () => {
  const content = Buffer.alloc(6_000_000);
  for (let i = 0; i < content.length; i += 4) content.writeUInt32LE((i * 2654435761) % 4294967296, i);
  return content;
};
const sendsLarge = async (other, content, name = 'large.bin') => {
  await act(async () => { other.session.offer([{name, size: content.length, type: '', read: async (offset, length) => Uint8Array.from(content.subarray(offset, offset + length))}]); });
  await shows(en['pair.offerIn']);
  await settle();
};
const picksLarge = async (other, content) => {
  phone.files = {'content://docs/large.bin': content};
  pick.mockResolvedValueOnce([{uri: 'content://docs/large.bin'}]);
  await press(en['pair.pick']);
  await statusThere(other, 'offered');
};

test('a file goes on by itself after the line to the server broke, in both directions', async () => {
  const other = await connect();
  const content = large();
  await sendsLarge(other, content);
  let cuts = 0;
  server.onRelay = bytes => {
    if (cuts === 0 && bytes > 1_500_000) { cuts = 1; server.refuses = true; mineNow().drop(); }
    if (cuts === 1 && bytes > 7_500_000) { cuts = 2; mineNow().drop(); }
  };
  await press(en['pair.accept']);
  await until(() => cuts === 1, 'the first cut');
  await until(() => texts().filter(text => text === en['pair.waitsForNetwork']).length === 2, 'the sentence for the connection and for the file');
  server.refuses = false;
  await statusThere(other, 'done');
  expect(phone.saved['large.bin'].equals(content)).toBe(true);
  expect(phone.parts).toBe(0);
  expect(texts()).not.toContain(en['pair.waitsForNetwork']);

  await picksLarge(other, content);
  await act(async () => { other.session.accept(other.transfers.at(-1).t, other.sink()); });
  await statusThere(other, 'done');
  expect(cuts).toBe(2);
  expect(other.saved[0].equals(content)).toBe(true);
}, 30000);

test('files picked while there is no line go as soon as there is one', async () => {
  const other = await connect();
  server.refuses = true;
  await act(async () => { mineNow().drop(); });
  await shows(en['pair.waitsForNetwork']);
  const content = Buffer.alloc(100_000, 5);
  phone.files = {'content://docs/a.bin': content};
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.bin'}]);
  await press(en['pair.pick']);
  await shows(en['pair.offerOut']);
  expect(other.transfers).toEqual([]);
  server.refuses = false;
  await statusThere(other, 'offered');
  await act(async () => { other.session.accept(other.transfers.at(-1).t, other.sink()); });
  await statusThere(other, 'done');
  expect(other.saved[0].equals(content)).toBe(true);
});

test('a new network is taken at once, without waiting for the old line to die', async () => {
  const other = await connect();
  await sendsLarge(other, large());
  let sockets = 0;
  server.onRelay = bytes => {
    if (sockets || bytes < 1_500_000) return;
    sockets = server.sockets.length;
    setTimeout(() => DeviceEventEmitter.emit('SHARE_NETWORK'), 0);
  };
  await press(en['pair.accept']);
  await statusThere(other, 'done');
  expect(server.sockets.length).toBeGreaterThan(sockets);
  expect(phone.saved['large.bin'].equals(large())).toBe(true);
}, 30000);

test('a file goes on after the direct connection broke, first through the server and then directly', async () => {
  const wire = phone.wire = new Wire(phone);
  const other = server.somebody('guest', {code: await myCode()}, wire);
  await shows(say('pair.askHeading', {name: 'Chrome, Windows'}));
  await settle();
  await press(en['pair.agree']);
  await act(async () => { other.session.approve(); });
  await shows(en['pair.wayDirect']);
  const content = large();
  for (const isBlocked of [false, true]) {
    for (const goesOut of [false, true]) {
      if (goesOut) await picksLarge(other, content);
      else await sendsLarge(other, content);
      const {pair} = wire;
      const {onmessage} = pair.channel;
      const cut = () => { if (wire.pair === pair && !pair.isCut) { wire.isBlocked = isBlocked; wire.cut(); } };
      let records = 0;
      pair.channel.onmessage = event => { onmessage(event); if (goesOut && ++records === 30) cut(); };
      if (goesOut) await act(async () => { other.session.accept(other.transfers.at(-1).t, other.sink()); });
      else {
        const {send} = pair.channel;
        pair.channel.send = data => { send.call(pair.channel, data); if (++records === 30) setTimeout(cut, 5); };
        await press(en['pair.accept']);
      }
      await statusThere(other, 'done');
      expect(pair.isCut).toBe(true);
      expect((goesOut ? other.saved.at(-1) : phone.saved['large.bin']).equals(content)).toBe(true);
      wire.isBlocked = false;
      if (isBlocked) break;
    }
  }
}, 60000);

/* ---- Folders ---- */

// As it is: Babel cannot work on files that are not of this app.
const old = {exports: {}};
new Function('module', require('fs').readFileSync(require('path').join(__dirname, '../../../ClipCascade_Server/web-tests/share-core-3.11.0.js'), 'utf8'))(old);

test('a folder comes with its paths and goes with its paths', async () => {
  const other = await connect();
  const files = [['Ảnh Đà Lạt/Ngày 1/a.txt', 3000], ['Ảnh Đà Lạt/Ngày 1/trống.txt', 0], ['Ảnh Đà Lạt/b.txt', 90_000]]
    .map(([path, size]) => ({path: path.normalize('NFC'), name: path.split('/').pop(), size, type: '', read: async (offset, length) => new Uint8Array(length).fill(size % 251)}));
  await act(async () => { other.session.offer(files, {name: 'Ảnh Đà Lạt', folders: 1}); });
  await shows(say('pair.folderSize.other', {count: 3, size: '93 KB'}));
  expect(texts()).toContain('Ảnh Đà Lạt');
  await settle();
  await press(en['pair.accept']);
  await statusThere(other, 'done');
  await shows(say('pair.doneIn', {folder: `${en['share.downloads']}/Ảnh Đà Lạt (1)`.normalize('NFC')}));
  expect(Object.keys(phone.saved)).toEqual(files.map(({path}) => path));
  expect(files.every(({path, size}) => phone.saved[path].equals(Buffer.alloc(size, size % 251)))).toBe(true);
  await press(en['share.openFolder']);
  expect(require('react-native').NativeModules.FileSharing.openDownloads).toHaveBeenCalled();

  phone.folders = {'content://tree/a': {name: 'Nhạc', leftOut: 2, files: {'Nhạc/a.mp3': new Uint8Array(70_000).fill(1), 'Nhạc/Cũ/b.mp3': new Uint8Array(5).fill(2)}}};
  pickDirectory.mockResolvedValueOnce({uri: 'content://tree/a'});
  await press(en['pair.pickFolder']);
  await shows(say('share.unreadable.other', {count: 2}));
  await statusThere(other, 'offered');
  expect(other.transfers.at(-1).list).toEqual({name: 'Nhạc', count: 2, bytes: 70_005, folders: 1});
  await act(async () => { other.session.accept(other.transfers.at(-1).t, other.sink()); });
  await statusThere(other, 'done');
  expect(other.paths).toEqual(['Nhạc/a.mp3', 'Nhạc/Cũ/b.mp3']);
  expect(other.saved.map(bytes => bytes.length)).toEqual([70_000, 5]);
  expect(pickDirectory).toHaveBeenCalledWith({requestLongTermAccess: false});
});

test('a folder that cannot go is explained', async () => {
  const other = await connect();
  const many = Object.fromEntries(Array.from({length: core.MAX_FOLDER_FILES + 5}, (_, i) => [`a/${i}`, new Uint8Array(1)]));
  phone.folders = {full: {name: 'a', files: many}, empty: {name: 'b', files: {}}};
  pickDirectory.mockResolvedValueOnce({uri: 'full'}).mockResolvedValueOnce({uri: 'empty'}).mockRejectedValueOnce(new Error('no'));
  await press(en['pair.pickFolder']);
  await shows(say('pair.folderTooLarge', {max: 5000}));
  await press(en['pair.pickFolder']);
  await shows(en['pair.folderEmpty']);
  await press(en['pair.pickFolder']);
  await shows(en['share.pickFailed']);
  expect(other.transfers).toEqual([]);
});

test('version 3.11.0 on the other side gets files as before, and no folder', async () => {
  const other = server.somebody('guest', {code: await myCode()}, null, old.exports);
  await shows(say('pair.askHeading', {name: 'Chrome, Windows'}));
  await settle();
  await press(en['pair.agree']);
  await act(async () => { other.session.approve(); });
  await shows(en['pair.wayRelay']);
  await until(() => other.state.phase === 'ready', 'the connection there');
  await bothWays(other);
  await press(en['pair.pickFolder']);
  await shows(say('pair.noFolders', {name: 'Chrome, Windows'}));
  expect(pickDirectory).not.toHaveBeenCalled();
});

test('ending with files on their way asks first', async () => {
  const other = await connect();
  phone.files = {'content://docs/a.pdf': new Uint8Array(10)};
  pick.mockResolvedValueOnce([{uri: 'content://docs/a.pdf'}]);
  await press(en['pair.pick']);
  await statusThere(other, 'offered');
  await press(en['pair.leave']);
  expect(Alert.alert.mock.calls[0][0]).toBe(en['pair.leaveHeading']);
  expect(other.state.phase).toBe('ready');
  await act(async () => { Alert.alert.mock.calls[0][2][1].onPress(); });
  await shows(en['pair.end.selfHeading']);
  await shows(en['pair.failedEnded']);
});

test('without the server the tab says so and offers to try again', async () => {
  server.refuses = true;
  await pressTab('share');
  await shows(en['pair.unreachable']);
  server.refuses = false;
  await press(en['pair.newCode']);
  await until(() => texts().some(text => /^\d{3} \d{3}$/.test(text)), 'a code');
});
