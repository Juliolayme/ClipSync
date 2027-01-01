// Pausing sync: the real sync service on the stand-in phone, in both ways to
// connect. What the native side leaves unread is checked on the emulator.
import {DeviceEventEmitter, NativeModules} from 'react-native';
import notifee from '@notifee/react-native';

const phone = require('../jest/phone');
const binary = require('../BinaryProtocol');
const {STRINGS} = require('../Strings');
const {handlePauseNotification, pauseSync, resumeSync} = require('../Pause');

let mockClient;
jest.mock('@stomp/stompjs', () => ({
  Client: class {
    constructor(options) { Object.assign(this, options, {connected: false, published: []}); }
    activate() { mockClient = this; }
    open() {
      this.webSocketFactory();
      this.connected = true;
      return this.onConnect();
    }
    subscribe(destination, receive) { this.receive = receive; }
    publish(message) { this.published.push(message); }
    async deactivate() { this.connected = false; }
  },
}));
let mockFlush = async () => {};
jest.mock('../StompSocket', () => ({
  StompSocket: class { readyState = 1; flush() { return mockFlush(); } },
}));
// One other device, which starts the direct connection.
let mockChannel;
jest.mock('react-native-webrtc', () => ({
  RTCPeerConnection: class {
    signalingState = 'stable';
    connectionState = 'new';
    async createDataChannel() {
      mockChannel = {readyState: 'open', bufferedAmount: 0, sent: [], send(data) { this.sent.push(data); }, close() {}};
      return mockChannel;
    }
    async createOffer() { return {}; }
    async setLocalDescription() {}
    close() {}
  },
}));

const startService = require('../StartForegroundService');
const {clearHistory} = require('../ClipboardHistory');

const en = STRINGS.en;
let running;
let revision = 0;


const until = async (condition, what) => {
  for (let i = 0; i < 200; i++) {
    const value = condition();
    if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 20));
  }
  throw new Error(`Never happened: ${what}. Status: ${phone.read('wsStatusMessage')}, ${phone.read('p2pStatusMessage')}`);
};
const settle = (time = 200) => new Promise(resolve => setTimeout(resolve, time));

const start = async mode => {
  const answers = {
    '/server-mode': {mode},
    '/max-size': {maxsize: 1000000},
    '/stun-url': {url: ''},
    '/clipbinary/recipients': {format: binary.FORMAT, recipients: [{id: 'phone', binary: true}, {id: 'pc', binary: true}]},
  };
  global.fetch = jest.fn(async url => {
    const body = answers[url.replace('http://192.168.1.10:8080', '')];
    return {ok: !!body, status: body ? 200 : 404, json: async () => body};
  });
  notifee.displayNotification.mockClear();
  notifee.registerForegroundService.mockImplementation(run => {
    notifee.displayNotification.mockImplementationOnce(async () => { running = run({}); });
  });
  expect(await startService()).toEqual([true, expect.any(String)]);
};
const stop = async () => {
  phone.write('wsIsRunning', 'false');
  await running;
};

const copied = (content, type = 'text') => {
  revision += 1;
  DeviceEventEmitter.emit('onClipboardChange', {content, type, sensitive: false, clipboardRevision: String(revision), clipboardEcho: false});
};
const tapSend = async (content, type = 'text', extra = {}) => {
  const requestId = `send-${++revision}`;
  phone.pendingShare = {
    content, type, sensitive: false, origin: 'clipboard', requestId, clipboardBaselineRevision: String(revision), expired: false, ...extra,
  };
  DeviceEventEmitter.emit('SHARE_AVAILABLE');
  return until(() => phone.finishedSends[requestId], `an answer for ${requestId}`);
};
const frame = async (content, type = 'text', more = {}) =>
  binary.encodeFrame(await binary.encodeContent(content, type, null), type, {contentSizeBytes: content.length ?? 1, ...more}, false);
const history = () => JSON.parse(phone.history.index ?? '{"entries":[]}').entries;
const inHistory = text => until(() => history().find(entry => entry.text === text), `${text} in the history`);
// Encryption is off in these tests, which is said there as well.
const UNPROTECTED = `. ${en['account.notEncrypted']}`;
const syncNotification = () => notifee.displayNotification.mock.calls.map(([notification]) => notification)
  .filter(({id}) => id === 'ClipCascade_Sync').at(-1);

beforeEach(async () => {
  phone.storage.clear();
  phone.finishedSends = {};
  phone.pause = {end: 0, kept: 0, lost: 0};
  phone.clipboard = [];
  mockFlush = async () => {};
  await clearHistory();
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('cipher_enabled', 'false');
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  mockClient = null;
  mockChannel = null;
});

describe.each(['P2S', 'P2P'])('%s', mode => {
  let socket;
  const connect = async () => {
    await start(mode);
    if (mode === 'P2S') {
      await until(() => mockClient, 'the first connection attempt');
      await mockClient.open();
      return;
    }
    await until(() => socket, 'the connection to the server');
    await socket.onopen();
    await socket.onmessage({data: JSON.stringify({type: 'ASSIGNED_ID', peerId: 'a'})});
    await socket.onmessage({data: JSON.stringify({type: 'PEER_LIST', peers: ['a', 'b']})});
    await until(() => mockChannel?.onmessage, 'the direct connection');
    await mockChannel.onmessage({data: JSON.stringify({
      _cc_keepalive: true, capabilities: {version: 1, transferFormats: ['ccb1'], maxReceiveContentSizeBytes: null},
    })});
  };
  const receive = async (content, type) => {
    const data = await frame(content, type,
      mode === 'P2P' ? {id: `item-${++revision}`, isFragmented: false, index: 0, totalFragments: 1} : {});
    if (mode === 'P2S') return mockClient.receive({headers: {'content-type': binary.CONTENT_TYPE}, isBinaryBody: true, binaryBody: data});
    return mockChannel.onmessage({data: data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength)});
  };
  const sent = () => (mode === 'P2S' ? mockClient.published.map(message => message.binaryBody)
    : mockChannel.sent.filter(data => typeof data !== 'string').map(data => new Uint8Array(data)))
    .map(data => binary.decodeFrame(data)).map(({type, payload}) => (type === 'text' ? new TextDecoder().decode(payload) : type)).join();

  beforeEach(() => {
    socket = null;
    global.WebSocket = class {
      static OPEN = 1;
      readyState = 1;
      constructor() { socket = this; }
      send() {}
      close() {}
    };
  });
  afterEach(stop);

  test('nothing goes out by itself, and what a person sends goes', async () => {
    await connect();
    await pauseSync(5);
    copied('copied while paused');
    await settle();
    expect(sent()).toBe('');
    expect(history()).toEqual([]);

    expect(await tapSend('sent with a tap')).toBe('sent');
    expect(sent()).toContain('sent with a tap');
    await inHistory('sent with a tap');

    await resumeSync();
    copied('copied afterwards');
    await until(() => sent().includes('copied afterwards'), 'sending goes on');
    expect(sent()).not.toContain('copied while paused');
  });

  test('what arrives goes to the history with its mark and not to the clipboard', async () => {
    await connect();
    await receive('before');
    await until(() => phone.clipboard.includes('before'), 'the clipboard');
    await pauseSync(0);
    await receive('first');
    await receive('second');
    expect((await inHistory('second')).whilePaused).toBe(true);
    expect((await inHistory('first')).whilePaused).toBe(true);
    expect((await inHistory('before')).whilePaused).toBeUndefined();
    await until(() => phone.pause.kept === 2, 'both to be counted');
    expect(phone.clipboard).toEqual(['before']);
    await until(() => syncNotification().body === `${en['notify.paused']}. 2 items came while paused${UNPROTECTED}`, 'the notification');

    await resumeSync();
    await settle(1100);
    // The clipboard holds something else, so the same text is news again.
    await receive('second');
    await until(() => phone.clipboard.at(-1) === 'second', 'the clipboard after the pause');
    await until(() => !history().find(entry => entry.text === 'second').whilePaused, 'the mark to go');
    expect(phone.pause.lost).toBe(0);
  });

  test('with the history off the number is still told', async () => {
    phone.write('history_enabled', 'false');
    await connect();
    await pauseSync(5);
    await receive('not kept');
    await until(() => phone.pause.lost === 1, 'it to be counted');
    expect(phone.pause.kept).toBe(0);
    expect(phone.clipboard).toEqual([]);
    expect(history()).toEqual([]);
  });

  test('an app that was closed is still paused when its service starts again', async () => {
    phone.pause = {end: Date.now() + 60000, kept: 1, lost: 0};
    await connect();
    expect(notifee.displayNotification.mock.calls[0][0]).toMatchObject({
      body: `Paused until 14:35. 1 item came while paused${UNPROTECTED}`, android: {asForegroundService: true, actions: [{title: en['pause.resume']}]},
    });
    copied('copied after the start');
    await receive('from elsewhere');
    await inHistory('from elsewhere');
    expect(sent()).toBe('');
    expect(phone.clipboard).toEqual([]);
  });

  test('something that arrives does not stop what a person sends, nor the other way round', async () => {
    phone.files = {'content://big': new Uint8Array(200000).fill(7)};
    await connect();
    await pauseSync(5);
    const sending = tapSend('content://big', 'image');
    const arriving = [];
    for (let i = 0; i < 10; i++) {
      arriving.push(receive(`item ${i}`));
      await settle(5);
    }
    expect(await sending).toBe('sent');
    await Promise.all(arriving);
    await until(() => phone.pause.kept + phone.pause.lost === 10, 'all ten to be counted');
    expect(phone.pause.lost).toBe(0);
    expect(history().filter(entry => entry.whilePaused)).toHaveLength(10);
  });

  test('files that wait to be saved stay until other files come', async () => {
    await connect();
    await pauseSync(5);
    await receive({'a.txt': new Uint8Array([1])}, 'files');
    await until(() => phone.read('filesAvailableToDownload') === 'true', 'the file');
    await receive('a text');
    await inHistory('a text');
    await tapSend('sent with a tap');
    expect(phone.read('filesAvailableToDownload')).toBe('true');
    expect(phone.pause).toMatchObject({kept: 1, lost: 0});
    await receive({'b.txt': new Uint8Array([1])}, 'files');
    await until(() => phone.pause.lost === 1, 'the first file to be counted as lost');
  });

  if (mode === 'P2P') {
    test('a phone that was signed out elsewhere leaves the direct connections', async () => {
      await connect();
      const close = jest.spyOn(mockChannel, 'close');
      // The server shows its sign-in page now.
      global.fetch = jest.fn(async (url, {redirect} = {}) => (redirect === 'manual'
        ? {status: 302, headers: {get: () => 'http://192.168.1.10:8080/login'}, text: async () => ''}
        : {ok: true, status: 200, json: async () => JSON.parse('<!DOCTYPE html>')}));
      const wait = setTimeout;
      const soon = jest.spyOn(global, 'setTimeout').mockImplementation((run, time) => wait(run, Math.min(time, 50)));
      await socket.onclose({code: 1008, reason: 'Session revoked'});
      await until(() => close.mock.calls.length, 'the direct connection to be closed');
      soon.mockRestore();
      copied('copied after the sign-out');
      await settle();
      expect(sent()).toBe('');
      await until(() => phone.read('p2pStatusMessage')?.includes('Peers: 0'), 'the screen to say so');
    });
  }
});

test('something copied just before the pause does not go out during it', async () => {
  await start('P2S');
  await until(() => mockClient, 'the first connection attempt');
  await mockClient.open();
  let go;
  mockFlush = () => new Promise(resolve => { go = resolve; });
  copied('on its way');
  await until(() => go, 'the send to begin');
  await pauseSync(5);
  mockFlush = async () => {};
  go();
  await settle();
  expect(mockClient.published).toEqual([]);
  await stop();
});

test('the notification follows the pause and its button ends it', async () => {
  await start('P2S');
  await until(() => mockClient, 'the first connection attempt');
  await mockClient.open();
  expect(notifee.displayNotification.mock.calls[0][0]).toMatchObject({body: en['notify.syncOn'] + UNPROTECTED, android: {actions: []}});
  await pauseSync(15);
  await until(() => syncNotification().body === `Paused until 14:35${UNPROTECTED}`, 'the pause');
  // Changed in place: another start of the service is not allowed from the background.
  expect(syncNotification().android.asForegroundService).toBeUndefined();
  const [action] = syncNotification().android.actions;
  await handlePauseNotification({detail: {pressAction: {id: 'default'}}});
  expect(NativeModules.SyncPause.isPausedSync()).toBe(true);
  await handlePauseNotification({detail: action});
  expect(NativeModules.SyncPause.isPausedSync()).toBe(false);
  await until(() => syncNotification().body === en['notify.syncOn'] + UNPROTECTED, 'the end of the pause');
  // One that runs out, with nobody there.
  await pauseSync(0);
  await until(() => syncNotification().body === en['notify.paused'] + UNPROTECTED, 'the pause');
  phone.pause.end = 0;
  await until(() => syncNotification().body === en['notify.syncOn'] + UNPROTECTED, 'the end by itself');
  await stop();
  notifee.displayNotification.mockClear();
  await pauseSync(5);
  await settle();
  expect(syncNotification()).toBeUndefined();
});
