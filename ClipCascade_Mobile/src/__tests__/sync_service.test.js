// The real sync service on the stand-in phone, with a stand-in connection:
// what leaves the phone, and what the person who tapped Send is told.
import {DeviceEventEmitter} from 'react-native';
import notifee from '@notifee/react-native';

const phone = require('../jest/phone');
const binary = require('../BinaryProtocol');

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
jest.mock('../StompSocket', () => ({
  StompSocket: class { readyState = 1; async flush() {} },
}));

const startService = require('../StartForegroundService');

const IMAGE = 'content://photos/1';
let running;
let revision = 0;

const until = async (condition, what) => {
  for (let i = 0; i < 150; i++) {
    const value = condition();
    if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 20));
  }
  throw new Error(`Never happened: ${what}. Status: ${phone.read('wsStatusMessage')}`);
};
const settle = () => new Promise(resolve => setTimeout(resolve, 200));

const start = async () => {
  notifee.registerForegroundService.mockImplementation(run => {
    notifee.displayNotification.mockImplementationOnce(async () => { running = run({}); });
  });
  expect(await startService()).toEqual([true, expect.any(String)]);
};

const copied = (content, type = 'text', extra = {}) => {
  revision += 1;
  DeviceEventEmitter.emit('onClipboardChange', {
    content, type, sensitive: false, clipboardRevision: String(revision), clipboardEcho: false, ...extra,
  });
};

// What QuickSend.kt does after a tap on Send.
const tapSend = async (content, type = 'text', extra = {}) => {
  const requestId = `send-${++revision}`;
  phone.pendingShare = {
    content, type, sensitive: false, origin: 'clipboard', requestId, clipboardBaselineRevision: String(revision), expired: false, ...extra,
  };
  DeviceEventEmitter.emit('SHARE_AVAILABLE');
  return until(() => phone.finishedSends[requestId], `an answer for ${requestId}`);
};

const sent = () => mockClient.published.map(message => {
  const {type, payload} = binary.decodeFrame(message.binaryBody);
  return type === 'text' ? new TextDecoder().decode(payload.slice(-1000)) : type;
});

beforeEach(async () => {
  phone.storage.clear();
  phone.finishedSends = {};
  phone.history.index = null;
  phone.files = {[IMAGE]: new Uint8Array([1, 2, 3, revision])};
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('cipher_enabled', 'false');
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  const answers = {
    '/server-mode': {mode: 'P2S'},
    '/max-size': {maxsize: 1000000},
    '/clipbinary/recipients': {format: binary.FORMAT, recipients: [{id: 'phone', binary: true}, {id: 'pc', binary: true}]},
  };
  global.fetch = jest.fn(async url => {
    const body = answers[url.replace('http://192.168.1.10:8080', '')];
    return {ok: !!body, status: body ? 200 : 404, json: async () => body};
  });
  mockClient = null;
  await start();
  await until(() => mockClient, 'the first connection attempt');
  await mockClient.open();
});

afterEach(async () => {
  phone.write('wsIsRunning', 'false');
  await running;
});

test('a copy is sent by itself, one marked as private is not', async () => {
  copied('my password', 'text', {sensitive: true});
  await settle();
  expect(mockClient.published).toEqual([]);
  expect(phone.history.index).toBeNull();

  copied('an ordinary note');
  await until(() => mockClient.published.length, 'the note to be sent');
  expect(sent().join()).toContain('an ordinary note');
  await until(() => phone.history.index, 'the note in the history');
  expect(sent().join()).not.toContain('my password');
  expect(phone.history.index).not.toContain('my password');
});

test('private content goes out after a yes and stays out of the history', async () => {
  expect(await tapSend('my password', 'text', {sensitive: true})).toBe('sent');
  await settle();
  expect(phone.history.index).toBeNull();
});

test.each([
  ['image', IMAGE, 'enable_image_sharing'],
  ['files', [IMAGE], 'enable_file_sharing'],
])('turning off %s takes effect while sync is running', async (type, content, setting) => {
  expect(await tapSend(content, type)).toBe('sent');
  expect(mockClient.published).toHaveLength(1);

  phone.write(setting, 'false');
  expect(await tapSend(content, type)).toBe('typeOff');
  copied(content, type);
  await settle();
  expect(mockClient.published).toHaveLength(1);
  expect(await tapSend('text still works')).toBe('sent');

  phone.write(setting, 'true');
  expect(await tapSend(content, type)).toBe('sent');
  expect(mockClient.published).toHaveLength(3);
});

test('turning off sending answers with its own reason', async () => {
  phone.write('send_clipboard', 'false');
  expect(await tapSend('hello')).toBe('sendOff');
  expect(mockClient.published).toEqual([]);
});

test('a lost connection is reported at once', async () => {
  mockClient.connected = false;
  await mockClient.onWebSocketClose({code: 1006, reason: ''});
  expect(phone.read('wsConnected')).toBe('lost');
  expect(await tapSend('hello')).toBe('notConnected');
});

describe('files shared from another app', () => {
  const {NativeModules} = require('react-native');
  const {takeShared} = require('../FileSharing');
  const share = () => {
    phone.pendingShare = {
      content: [IMAGE], type: 'files', sensitive: false, origin: 'share', requestId: null, clipboardBaselineRevision: String(++revision), expired: false,
    };
    DeviceEventEmitter.emit('SHARE_AVAILABLE');
  };
  const state = value => DeviceEventEmitter.emit('FILE_SHARING', JSON.stringify(value));

  afterEach(() => state({support: 'unknown'}));

  test('wait for a device to be chosen when there is one, and can still go to all', async () => {
    state({support: 'yes', connected: true, devices: [{id: '1', name: 'PC', kind: 'windows'}]});
    share();
    await settle();
    expect(mockClient.published).toEqual([]);
    const shared = takeShared();
    expect(shared.uris).toEqual([IMAGE]);
    await shared.sendAsBefore();
    expect(sent()).toEqual(['files']);
    expect(takeShared()).toBeNull();
  });

  test.each([
    ['an older server', {support: 'no'}],
    ['nobody else is there', {support: 'yes', connected: true, devices: []}],
    ['no answer yet', {support: 'unknown'}],
  ])('go the usual way: %s', async (name, value) => {
    state(value);
    share();
    await until(() => mockClient.published.length, 'the files to be sent');
    expect(sent()).toEqual(['files']);
    expect(takeShared()).toBeNull();
  });

  test('the service starts and stops file sharing', async () => {
    expect(NativeModules.FileSharing.start).toHaveBeenCalled();
    NativeModules.FileSharing.stop.mockClear();
    phone.write('wsIsRunning', 'false');
    await running;
    expect(NativeModules.FileSharing.stop).toHaveBeenCalledTimes(1);
  });
});

test('files that cannot be saved are explained in the language of the app', async () => {
  const {STRINGS} = require('../Strings');
  const {NativeModules} = require('react-native');
  NativeModules.NativeBridgeModule.saveBase64Files = async () => {
    throw Object.assign(new Error('Failed to save files: Permission denial: writing com.android.providers'), {code: 'FOLDER_NO_ACCESS'});
  };
  const raw = await binary.encodeContent({'a.txt': new Uint8Array([1])}, 'files', null);
  mockClient.receive({
    headers: {'content-type': binary.CONTENT_TYPE}, isBinaryBody: true, binaryBody: binary.encodeFrame(raw, 'files', {contentSizeBytes: 1}, false),
  });
  await until(() => phone.read('filesAvailableToDownload') === 'true', 'the file to arrive');
  phone.write('dirPath', 'content://folder');
  phone.write('downloadFiles', 'true');
  const status = await until(() => /Not everything/.test(phone.read('fileDownloadStatus')) && phone.read('fileDownloadStatus'), 'the failure');
  expect(status).toContain(STRINGS.en['settings.folderNoAccess']);
  expect(status).not.toMatch(/Permission denial|Failed to save/);
});
