// The real sync service with an account that has its own key (docs/v1/KEYS.md, sections 5 and 6), against a second
// device made of jest/account-key.js: what leaves the phone, what it takes, and when it stops.
import {DeviceEventEmitter, NativeModules} from 'react-native';
import notifee from '@notifee/react-native';

const crypto = require('crypto');
const phone = require('../jest/phone');
const binary = require('../BinaryProtocol');
const {Line, b64u, keyIdOf} = require('../jest/account-key');
const {STRINGS: {en}} = require('../Strings');

let mockClient;
let mockSockets;
let mockPeer;
let mockChannel;
jest.mock('@stomp/stompjs', () => ({
  Client: class {
    constructor(options) { Object.assign(this, options, {connected: false, published: []}); }
    activate() { mockClient = this; }
    async open() {
      await this.beforeConnect();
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
  StompSocket: class { readyState = 1; constructor() { mockSockets.push(this); } async flush() {} close() { this.closed = true; } },
}));
jest.mock('react-native-webrtc', () => ({
  RTCPeerConnection: class {
    connectionState = 'connected';
    iceConnectionState = 'connected';
    signalingState = 'stable';
    createDataChannel() {
      mockChannel = {readyState: 'open', bufferedAmount: 0, sent: [], send(message) { this.sent.push(message); }, close() { this.readyState = 'closed'; }};
      return mockChannel;
    }
    constructor() { mockPeer = this; }
    async createOffer() { return {}; }
    async createAnswer() { return {}; }
    async setRemoteDescription() {}
    async setLocalDescription() {}
    close() {}
  },
  RTCIceCandidate: class {},
  RTCSessionDescription: class {},
}));

const startService = require('../StartForegroundService');

const HOME = 'http://192.168.1.10:8080';
const KEY = crypto.randomBytes(32);
const KEY_ID = b64u(keyIdOf(KEY));
let running;
let other;
let protection;
let recipients;
let signaling;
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
    '/server-mode': () => ({mode}), '/max-size': () => ({maxsize: 1000000}), '/stun-url': () => ({url: ''}),
    '/account-protection': () => protection,
    '/clipbinary/recipients': () => ({format: binary.FORMAT, recipients}),
  };
  global.fetch = jest.fn(async url => {
    const body = answers[url.replace(HOME, '')]?.();
    const text = typeof body === 'string' ? body : JSON.stringify(body);
    return {ok: !!body, status: body ? 200 : 404, text: async () => text, json: async () => JSON.parse(text)};
  });
  global.WebSocket = class {
    static OPEN = 1;
    readyState = 1;
    constructor(url) { signaling = this; this.url = url; }
    send() {}
    close() {}
  };
  notifee.registerForegroundService.mockImplementation(run => {
    notifee.displayNotification.mockImplementationOnce(async () => { running = run({}); });
  });
  expect(await startService()).toEqual([true, expect.any(String)]);
};

const copied = content => {
  revision += 1;
  DeviceEventEmitter.emit('onClipboardChange', {content, type: 'text', sensitive: false, clipboardRevision: String(revision), clipboardEcho: false});
};
const tapSend = async (content, type = 'text') => {
  const requestId = `send-${++revision}`;
  phone.pendingShare = {content, type, sensitive: false, origin: 'clipboard', requestId, clipboardBaselineRevision: String(revision), expired: false};
  DeviceEventEmitter.emit('SHARE_AVAILABLE');
  return until(() => phone.finishedSends[requestId], `an answer for ${requestId}`);
};

// What the other device makes of a frame, and what it sends.
const read = data => {
  const {type, encrypted, sealed, payload, metadata} = binary.decodeFrame(data);
  expect({encrypted, sealed}).toEqual({encrypted: true, sealed: 2});
  return {type, payload: Buffer.from(payload), metadata};
};
const contentOf = async (type, packet, from = other) => {
  const content = await binary.decodeContent(from.open(type, packet), type, null, null, true, null, 524288);
  return content;
};
const packetFor = async (content, {name = phoneName(), type = 'text', from = other} = {}) =>
  from.seal(type, [name], Buffer.from(await binary.encodeContent(content, type, null, undefined, undefined, null, 524288)));
const frameOf = (packet, more = {}, type = 'text') =>
  binary.pack({type, metadata: {contentSizeBytes: 5, ...more}, encrypted: true, sealed: 2}, packet);
let phoneName;

beforeEach(() => {
  phone.storage.clear();
  phone.secrets = {accountKey: b64u(KEY), accountKeyId: KEY_ID, csrf_token: 'abc', hashed_password: '', password: ''};
  phone.finishedSends = {};
  phone.history.index = null;
  phone.clipboard = [];
  phone.runId = null;
  phone.files = {'content://photos/1': new Uint8Array([1, 2, 3])};
  phone.write('server_url', HOME);
  phone.write('username', 'lan');
  phone.write('cipher_enabled', 'false'); // Of an account before. It must not matter.
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(console, 'info').mockImplementation(() => {});
  other = new Line(KEY);
  protection = {v: 2, keyId: KEY_ID};
  mockClient = null;
  mockChannel = null;
  mockSockets = [];
  signaling = null;
});
afterEach(async () => {
  phone.write('wsIsRunning', 'false');
  await running;
  expect(NativeModules.AccountKey.lines.size).toBe(0);
});

describe('through the server', () => {
  const connect = async () => {
    await start('P2S');
    await until(() => mockClient, 'the first connection attempt');
    await mockClient.open();
    phoneName = () => mockClient.connectHeaders['x-clipcascade-session'];
    recipients = [{id: 'phone', binary: true, session: phoneName()}, {id: 'pc', binary: true, session: other.name}, {id: 'page', binary: true}];
  };
  const receive = (data, type = binary.CONTENT_TYPE) => mockClient.receive({
    headers: {'content-type': type}, isBinaryBody: type === binary.CONTENT_TYPE, binaryBody: data, body: data,
  });

  test('what is copied goes sealed to the devices with a name, whatever the switch says', async () => {
    await connect();
    expect(phoneName()).toMatch(/^[\w-]{22}$/);
    copied('mật khẩu Wi-Fi');
    const [message] = await until(() => mockClient.published.length && mockClient.published, 'the text to be sent');
    expect(message.destination).toBe('/app/clipbinary');
    expect(message.headers['x-clipcascade-recipients']).toBe('pc');
    const {type, payload, metadata} = read(message.binaryBody);
    expect([type, metadata]).toEqual(['text', {contentSizeBytes: Buffer.byteLength('mật khẩu Wi-Fi')}]);
    expect(Buffer.from(message.binaryBody).includes('Wi-Fi')).toBe(false);
    expect(await contentOf(type, payload)).toBe('mật khẩu Wi-Fi');
    expect(await tapSend('content://photos/1', 'image')).toBe('sent');
    expect(await tapSend(['content://photos/1'], 'files')).toBe('sent');
    const [, image, files] = mockClient.published.map(({binaryBody}) => read(binaryBody));
    expect([...(await contentOf('image', image.payload))]).toEqual([1, 2, 3]);
    expect([...(await contentOf('files', files.payload))['1']]).toEqual([1, 2, 3]);
  });

  test('nobody with a name is there', async () => {
    await connect();
    recipients = recipients.filter(({id}) => id !== 'pc');
    expect(await tapSend('hello')).toBe('noDevice');
    expect(mockClient.published).toEqual([]);
  });

  test('takes a packet once, and nothing readable, older, changed or for somebody else', async () => {
    await connect();
    const first = await packetFor('first');
    const second = await packetFor('second');
    await receive(frameOf(second));
    expect(phone.clipboard).toEqual(['second']);
    await receive(frameOf(second));
    await receive(frameOf(first)); // An older text never replaces a newer one.
    const plain = await binary.encodeContent('readable', 'text', null);
    await receive(binary.encodeFrame(plain, 'text', {contentSizeBytes: 8}, false));
    await receive(binary.encodeFrame(plain, 'text', {contentSizeBytes: 8}, true));
    await receive(JSON.stringify({payload: 'readable', type: 'text', metadata: {}}), 'application/json');
    await receive(new Uint8Array([1, 2, 3]));
    await receive(frameOf(await packetFor('shown as an image'), {}, 'image'));
    await receive(frameOf(await packetFor('for another device', {name: b64u(crypto.randomBytes(16))})));
    const changed = await packetFor('changed');
    changed[changed.length - 1] ^= 1;
    await receive(frameOf(changed));
    expect(phone.clipboard).toEqual(['second']);
    expect(phone.read('wsStatusMessage')).toBe('✅ Connected');
    expect(phone.read('otherKey')).toBe('false');
    await receive(frameOf(await packetFor('third')));
    expect(phone.clipboard).toEqual(['second', 'third']);
    expect(console.info.mock.calls.flat().join()).not.toMatch(/readable|second/);
  });

  test('a packet from before is worth nothing on a new connection', async () => {
    await connect();
    const packet = await packetFor('from before');
    const before = phoneName();
    mockClient.connected = false;
    await mockClient.onWebSocketClose({code: 1006, reason: ''});
    await mockClient.open();
    expect(phoneName()).not.toBe(before);
    await receive(frameOf(packet));
    expect(phone.clipboard).toEqual([]);
    expect(NativeModules.AccountKey.lines.size).toBe(1);
  });

  test('another key is told once for each connection', async () => {
    await connect();
    const stranger = new Line(crypto.randomBytes(32));
    await receive(frameOf(await packetFor('unreadable', {from: stranger})));
    expect(phone.read('otherKey')).toBe('true');
    phone.write('otherKey', 'false');
    await receive(frameOf(await packetFor('unreadable', {from: stranger})));
    expect(phone.read('otherKey')).toBe('false');
    expect(phone.clipboard).toEqual([]);
  });

  test('numbers leave in order, also when one takes longer than the next', async () => {
    await connect();
    const bridge = NativeModules.NativeBridgeModule;
    const {finishClipboardCipher} = bridge;
    let slow = true;
    bridge.finishClipboardCipher = async id => {
      if (slow) { slow = false; await settle(300); }
      return finishClipboardCipher(id);
    };
    copied('one');
    await settle(100);
    copied('two');
    await settle(800);
    bridge.finishClipboardCipher = finishClipboardCipher;
    const packets = mockClient.published.map(({binaryBody}) => read(binaryBody).payload);
    const numbers = packets.map(packet => Number(packet.readBigUInt64BE(26)));
    expect(numbers).toEqual([...numbers].sort((a, b) => a - b));
    expect(await contentOf('text', packets.at(-1))).toBe('two');
  });

  test('a full table of numbers leads to a new connection', async () => {
    await connect();
    NativeModules.AccountKey.isLineFullSync = () => true;
    await receive(frameOf(await packetFor('hello')));
    NativeModules.AccountKey.isLineFullSync = () => false;
    expect(phone.clipboard).toEqual(['hello']);
    expect(mockSockets.at(-1).closed).toBe(true);
  });
});

describe('when the login is not what the server knows', () => {
  const notification = () => notifee.displayNotification.mock.calls.map(([value]) => value).filter(({id}) => id === 'ClipCascade_Sync').at(-1);
  test.each([
    ['another key', () => ({v: 2, keyId: 'Nwix7FSfz74'}), 'The key of the account has changed', 'accountChanged', true],
    ['no key yet', () => ({v: 2, keyId: null}), 'The key of the account has changed', 'accountChanged', true],
    ['the older way', () => ({v: 1, keyId: null}), 'The key of the account has changed', 'accountChanged', true],
    ['an older server', () => null, 'does not know the key of the account', 'olderServer', false],
  ])('%s: nothing connects, and that is said', async (name, answer, status, kind, ends) => {
    protection = answer();
    NativeModules.FileSharing.start.mockClear();
    await start('P2S');
    await until(() => phone.read('wsStatusMessage')?.includes(status), 'the reason');
    expect(mockClient).toBeNull();
    expect(NativeModules.FileSharing.start).not.toHaveBeenCalled();
    expect(NativeModules.FileSharing.stop).toHaveBeenCalled();
    expect(phone.secrets.accountKey).toBe(ends ? '' : b64u(KEY));
    expect(phone.secrets.accountKeyId).toBe(KEY_ID);
    await until(() => notification().body === en[`sync.detail.${kind}`], 'the notification');
  });

  test('an answer that says nothing changes nothing', async () => {
    protection = '<html>Hotel</html>';
    await start('P2S');
    await until(() => phone.read('wsStatusMessage')?.includes('Network request failed'), 'the reason');
    expect(phone.secrets.accountKey).toBe(b64u(KEY));
    expect(mockClient).toBeNull();
  });

  test('without knowing which kind of account it is, nothing starts', async () => {
    NativeModules.NativeBridgeModule.readProtectedValue.mockRejectedValueOnce(new Error('Not now'));
    global.fetch = jest.fn();
    expect(await startService()).toEqual([false, expect.any(Error)]);
    expect(phone.runId).toBeNull();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test('a login of the older way stops as well once the account has moved', async () => {
    phone.secrets = {csrf_token: 'abc', hashed_password: 'key', password: '', accountKeyId: ''};
    await start('P2S');
    await until(() => phone.read('wsStatusMessage')?.includes('The key of the account has changed'), 'the reason');
    expect(mockClient).toBeNull();
  });

  test('a login without its key asks for a sign-in although the server knows the key', async () => {
    phone.secrets.accountKey = '';
    await start('P2S');
    await until(() => phone.read('wsStatusMessage')?.includes('The key of the account has changed'), 'the reason');
  });
});

describe('directly', () => {
  const connect = async (name = other.name) => {
    await start('P2P');
    await until(() => signaling, 'the connection to the server');
    await signaling.onopen();
    await signaling.onmessage({data: JSON.stringify({type: 'ASSIGNED_ID', peerId: 'a'})});
    await signaling.onmessage({data: JSON.stringify({type: 'PEER_LIST', peers: ['a', 'b']})});
    await until(() => mockChannel, 'the direct connection');
    const hello = JSON.parse(mockChannel.sent[0]);
    expect(hello._cc_keepalive).toBe(true);
    phoneName = () => hello.session;
    expect(phoneName()).toMatch(/^[\w-]{22}$/);
    if (name) say(name);
  };
  const say = session => mockChannel.onmessage({data: JSON.stringify({
    _cc_keepalive: true, capabilities: {version: 1, transferFormats: ['ccb1'], receiveLimitBytes: null}, session,
  })});
  const sentPacket = () => {
    const parts = mockChannel.sent.filter(message => typeof message !== 'string').map(read);
    parts.forEach(({metadata}, index) => expect([metadata.index, metadata.totalFragments]).toEqual([index, parts.length]));
    return {type: parts[0]?.type, packet: Buffer.concat(parts.map(({payload}) => payload)), parts: parts.length};
  };
  const receive = packet => {
    const id = crypto.randomUUID();
    const parts = binary.fragments(packet);
    return Promise.all(parts.map((part, index) => mockChannel.onmessage({data: frameOf(part, {
      id, contentSizeBytes: packet.length, isFragmented: parts.length > 1, index, totalFragments: parts.length, combinedRawPayloadSizeInBytes: 1,
    }).buffer})));
  };

  test('one packet in pieces, both ways', async () => {
    await connect();
    const long = 'Đường Nguyễn Huệ '.repeat(5000);
    expect(await tapSend(long)).toBe('sent');
    const {type, packet, parts} = sentPacket();
    expect(parts).toBeGreaterThan(5);
    expect(await contentOf(type, packet)).toBe(long);
    await receive(await packetFor('short'));
    const other5000 = 'lụa '.repeat(9000);
    const second = await packetFor(other5000);
    await receive(second);
    await until(() => phone.clipboard.length === 2, 'both texts');
    expect(phone.clipboard).toEqual(['short', other5000]);
    await receive(second);
    await receive(await packetFor('for another device', {name: b64u(crypto.randomBytes(16))}));
    mockChannel.onmessage({data: JSON.stringify({payload: 'readable', type: 'text', metadata: {id: 'x', isFragmented: false, index: 0, totalFragments: 1}})});
    await settle();
    expect(phone.clipboard).toHaveLength(2);
  });

  test('waits for the name of a device, and leaves out one that never says it', async () => {
    await connect(null);
    copied('hello');
    await settle(300);
    expect(sentPacket().parts).toBe(0);
    say(other.name);
    await until(() => sentPacket().parts, 'the text to be sent');
    expect(await contentOf('text', sentPacket().packet)).toBe('hello');
  });

  test('a name that comes before the channel is there counts as well', async () => {
    await start('P2P');
    await until(() => signaling, 'the connection to the server');
    await signaling.onopen();
    await signaling.onmessage({data: JSON.stringify({type: 'ASSIGNED_ID', peerId: 'b'})});
    await signaling.onmessage({data: JSON.stringify({type: 'PEER_LIST', peers: ['a', 'b']})});
    await signaling.onmessage({data: JSON.stringify({type: 'OFFER', fromPeerId: 'a', toPeerId: 'b', offer: {type: 'offer', sdp: ''}})});
    await until(() => mockPeer?.ondatachannel, 'the connection to the other device');
    const {DeviceEventEmitter} = require('react-native');
    const hello = JSON.stringify({_cc_keepalive: true, capabilities: {version: 1, transferFormats: ['ccb1'], receiveLimitBytes: null}, session: other.name});
    DeviceEventEmitter.emit('dataChannelReceiveMessage', {reactTag: 'another', type: 'text', data: hello.replace(other.name, 'A'.repeat(22))});
    DeviceEventEmitter.emit('dataChannelReceiveMessage', {reactTag: 'this', type: 'text', data: hello});
    const channel = mockPeer.createDataChannel();
    channel._reactTag = 'this';
    await mockPeer.ondatachannel({channel});
    await channel.onopen();
    phoneName = () => JSON.parse(channel.sent[0]).session;
    expect(await tapSend('hello')).toBe('sent');
    expect(await contentOf('text', sentPacket().packet)).toBe('hello');
  });

  test('nobody has a name', async () => {
    await connect(null);
    expect(await tapSend('hello')).toBe('noDevice');
    expect(sentPacket().parts).toBe(0);
  });

  test('a key that was changed closes the direct connections at once and then goes', async () => {
    await connect();
    protection = {v: 2, keyId: null};
    let hadKey;
    const {close} = mockChannel;
    mockChannel.close = function closeAndLook() { hadKey = phone.secrets.accountKey; close.call(this); };
    signaling.onclose({code: 1008, reason: 'Session revoked'});
    await until(() => mockChannel.readyState === 'closed', 'the end of the direct connection');
    expect(hadKey).toBe(b64u(KEY));
    await until(() => phone.secrets.accountKey === '', 'the key to be gone');
    copied('after that');
    await settle();
    expect(sentPacket().parts).toBe(0);
  });

  test('a new connection to the server has a new name', async () => {
    await connect();
    const before = phoneName();
    signaling.onclose({code: 1008, reason: 'Session revoked'}); // The account itself is fine.
    const first = signaling;
    await until(() => signaling !== first, 'the new connection');
    mockChannel = null;
    await signaling.onopen();
    await signaling.onmessage({data: JSON.stringify({type: 'ASSIGNED_ID', peerId: 'a'})});
    await signaling.onmessage({data: JSON.stringify({type: 'PEER_LIST', peers: ['a', 'b']})});
    await until(() => mockChannel, 'the direct connection');
    expect(JSON.parse(mockChannel.sent[0]).session).not.toBe(before);
    expect(NativeModules.AccountKey.lines.size).toBe(1);
  });
});
